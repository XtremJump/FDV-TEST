"""YouTube, par l'API officielle : envoi qui reprend après une coupure, horaire confié à YouTube, miniature, statistiques et rétention.
Depuis le 2 novembre 2026, une application non vérifiée peut publier en public (journal des modifications de l'API)."""
import base64
import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .base import Later, Platform, Reconnect, Refused, caption, number, read_part, secret

API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
PART = 8 * 1024 * 1024
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl", "https://www.googleapis.com/auth/yt-analytics.readonly"]
_iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class YouTube(Platform):
    id, name = "youtube", "YouTube"
    keys = (("client_id", "ID client", True), ("client_secret", "Code secret du client", True))
    limits = {"seconds": 12 * 3600, "title": 100, "text": 4900, "tags": 12}
    console = "https://console.cloud.google.com/auth/overview"
    gives = ("views", "likes", "comments", "shares", "watch", "completion", "followers")
    steps = ("Ouvre la console Google Cloud avec le compte Google de ta chaîne et crée un projet.",
             "Dans « API et services », active « YouTube Data API v3 » et « YouTube Analytics API ».",
             "Dans « Google Auth Platform », crée l'application. Si le type d'utilisateur « Personnel » est proposé, prends-le : seul ton compte pourra l'utiliser et la connexion n'expire pas tous les 7 jours. Sinon, choisis « Externe » et ajoute-toi comme utilisateur test.",
             "Dans « Clients », crée un client OAuth de type « Application de bureau ».",
             "Colle ici l'ID client et le code secret, puis clique sur « Connecter ».")
    note = "Gratuit : 100 envois par jour. Une vidéo verticale de 3 minutes au plus devient un Short."

    def auth_url(self, back, state, verifier):
        ch = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return AUTH + "?" + urlencode({"client_id": self.app()["client_id"], "redirect_uri": back, "response_type": "code", "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent",
                                       "state": state, "code_challenge": ch, "code_challenge_method": "S256"})

    def exchange(self, code, back, verifier):
        a = self.app()
        r = self.call("POST", TOKEN, data={"client_id": a["client_id"], "client_secret": a["client_secret"], "code": code, "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": back}).json()
        if not set(SCOPES) <= set(r.get("scope", "").split()):
            raise Refused("Il manque des autorisations : recommence et coche toutes les cases sur la page de Google.")
        t = {"access": r["access_token"], "refresh": r.get("refresh_token"), "until": time.time() + r.get("expires_in", 3600)}
        got = self.call("GET", API + "/channels", params={"part": "snippet,statistics", "mine": "true"}, headers={"Authorization": "Bearer " + t["access"]}).json().get("items", [])
        if not got:
            raise Refused("Ce compte Google n'a pas de chaîne YouTube.")
        return [{"external": c["id"], "name": c["snippet"]["title"], "picture": c["snippet"]["thumbnails"]["default"]["url"], "tokens": t, "options": {"visibility": "public", "platform_clock": True}} for c in got]

    def refresh(self, acc, t):
        a = self.app()
        if not t.get("refresh"):
            raise Reconnect("Reconnecte ta chaîne YouTube.")
        try:
            r = httpx.post(TOKEN, data={"client_id": a.get("client_id"), "client_secret": a.get("client_secret"), "refresh_token": t["refresh"], "grant_type": "refresh_token"}, timeout=30)
        except httpx.HTTPError as e:
            raise Later(f"Google ne répond pas ({type(e).__name__})")
        if r.status_code >= 500:
            raise Later("Google ne répond pas")
        if r.status_code != 200:
            raise Reconnect("Google n'accepte plus l'autorisation de cette chaîne. Reconnecte-la. Si cela revient chaque semaine, ton application Google est en mode « Test ».")
        t = {**t, "access": r.json()["access_token"], "until": time.time() + r.json().get("expires_in", 3600)}
        secret.put(acc["id"], **t)
        return t

    def _h(self, acc):
        return {"Authorization": "Bearer " + self.token(acc)}

    def fail(self, r):
        try:
            why = {e.get("reason") for e in r.json()["error"].get("errors", [])}
        except (ValueError, KeyError, TypeError, AttributeError):
            why = set()
        if why & {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}:
            raise Later("Quota YouTube du jour atteint", 4 * 3600)
        if "uploadLimitExceeded" in why:
            raise Later("YouTube limite le nombre de vidéos de ta chaîne aujourd'hui", 12 * 3600)
        super().fail(r)

    def profile(self, acc):
        c = self.call("GET", API + "/channels", params={"part": "snippet,statistics", "id": acc["external"]}, headers=self._h(acc)).json()["items"][0]
        s = c["statistics"]
        return {"name": c["snippet"]["title"], "picture": c["snippet"]["thumbnails"]["default"]["url"], "followers": None if s.get("hiddenSubscriberCount") else number(s.get("subscriberCount"))}

    def publish(self, acc, post, keep):
        p, f, h = dict(post["progress"] or {}), Path(post["file"]), self._h(acc)
        size = f.stat().st_size
        o = {**(acc["options"] or {}), **(post["options"] or {})}
        if not post["external"]:
            if not p.get("session"):
                vis = o.get("visibility", "public")
                later = post["at"] and post["at"] > time.time() + 900 and vis == "public"
                st = {"privacyStatus": "private" if later else vis, "selfDeclaredMadeForKids": bool(o.get("kids")), "containsSyntheticMedia": True, **({"publishAt": _iso(post["at"])} if later else {})}
                body = {"snippet": {"title": post["title"][:100].replace("<", "").replace(">", ""), "description": caption(post, 4900).replace("<", "").replace(">", ""), "tags": [t.lstrip("#") for t in post["hashtags"] or []][:12],
                                    "categoryId": o.get("category", "27"), "defaultLanguage": "fr", "defaultAudioLanguage": "fr"}, "status": st}
                r = self.call("POST", UPLOAD + "/videos", params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": "true"}, json=body,
                              headers={**h, "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
                p = {"session": r.headers["location"], "sent": 0, "clock": later}
                keep(progress=p)
            else:      # reprise : c'est YouTube qui dit combien il a déjà reçu
                r = self.call("PUT", p["session"], headers={"Content-Length": "0", "Content-Range": f"bytes */{size}"}, ok=(200, 201, 308, 404, 410))
                if r.status_code in (404, 410):
                    keep(progress={})
                    raise Later("L'envoi a expiré, il recommence", 5)
                if r.status_code in (200, 201):
                    p["done"] = r.json()["id"]
                else:
                    p["sent"] = int(r.headers["range"].split("-")[1]) + 1 if r.headers.get("range") else 0
            while not p.get("done"):
                part = read_part(f, p["sent"], PART)
                r = self.call("PUT", p["session"], content=part, headers={"Content-Range": f"bytes {p['sent']}-{p['sent'] + len(part) - 1}/{size}"}, ok=(200, 201, 308))
                if r.status_code == 308:
                    p["sent"] = int(r.headers["range"].split("-")[1]) + 1 if r.headers.get("range") else 0
                    keep(progress=p, fraction=p["sent"] / size)
                else:
                    p["done"] = r.json()["id"]
            post["external"] = p["done"]
            keep(external=p["done"], url=f"https://youtu.be/{p['done']}", progress=p)
        warn = ""
        if post["thumb"] and Path(post["thumb"]).exists() and not p.get("thumb"):
            try:
                self.call("POST", UPLOAD + "/thumbnails/set", params={"videoId": post["external"]}, content=Path(post["thumb"]).read_bytes(), headers={**self._h(acc), "Content-Type": "image/jpeg"})
            except (Refused, Later) as e:      # la vidéo est en ligne : une miniature refusée ne doit pas la renvoyer
                warn = f"Miniature refusée : {e}. YouTube demande souvent de valider ton numéro de téléphone."
            p["thumb"] = True
            keep(progress=p)
        return {"status": "traitement", "error": warn}

    def check(self, acc, post):
        got = self.call("GET", API + "/videos", params={"part": "status,processingDetails", "id": post["external"]}, headers=self._h(acc)).json().get("items", [])
        if not got:
            return {"status": "echec", "error": "YouTube ne trouve plus cette vidéo : elle a été supprimée."}
        s = got[0]["status"]
        if s.get("uploadStatus") in ("failed", "rejected", "deleted"):
            return {"status": "echec", "error": f"YouTube a refusé la vidéo : {s.get('rejectionReason') or s.get('failureReason') or s['uploadStatus']}"}
        want = {**(acc["options"] or {}), **(post["options"] or {})}.get("visibility", "public")
        if s.get("privacyStatus") == "private" and s.get("publishAt"):
            return {"status": "chez_plateforme"}
        if s.get("uploadStatus") != "processed":
            return {"status": "traitement"}
        if s.get("privacyStatus") != want:
            return {"status": "privee", "error": "YouTube a gardé la vidéo privée. Ouvre-la dans YouTube Studio pour voir pourquoi."}
        return {"status": "publiee"} if want == "public" else {"status": "privee", "error": ""}

    def cancel(self, acc, post):
        """Annule un horaire déjà confié à YouTube : la vidéo reste sur la chaîne, privée."""
        self.call("PUT", API + "/videos", params={"part": "status"}, json={"id": post["external"], "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}, headers=self._h(acc))

    def stats(self, acc, post):
        got = self.call("GET", API + "/videos", params={"part": "statistics", "id": post["external"]}, headers=self._h(acc)).json().get("items", [])
        if not got:
            raise Refused("Vidéo introuvable sur YouTube")
        s = got[0]["statistics"]
        out = {"views": number(s.get("viewCount")), "likes": number(s.get("likeCount")), "comments": number(s.get("commentCount"))}
        # Rétention et abonnements arrivent un à trois jours plus tard, par l'autre API.
        day = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
        span = {"ids": "channel==MINE", "startDate": day((post["published"] or time.time()) - 86400), "endDate": day(time.time()), "filters": f"video=={post['external']}"}
        try:
            d = self.call("GET", ANALYTICS, params={**span, "metrics": "engagedViews,averageViewDuration,averageViewPercentage,shares,subscribersGained"}, headers=self._h(acc)).json()
            row = dict(zip([c["name"] for c in d.get("columnHeaders", [])], (d.get("rows") or [[]])[0]))
            if row.get("engagedViews"):
                out |= {"watch": number(row.get("averageViewDuration")), "completion": (number(row.get("averageViewPercentage")) or 0) / 100, "shares": number(row.get("shares")), "followers": number(row.get("subscribersGained"))}
                d = self.call("GET", ANALYTICS, params={**span, "dimensions": "elapsedVideoTimeRatio", "metrics": "audienceWatchRatio"}, headers=self._h(acc)).json()
                out["curve"] = [[round(a, 2), round(b, 3)] for a, b in d.get("rows") or []]
        except (Refused, Later):
            pass
        return out

    def comments(self, acc, post):
        d = self.call("GET", API + "/commentThreads", params={"part": "snippet", "videoId": post["external"], "maxResults": 50, "order": "relevance", "textFormat": "plainText"}, headers=self._h(acc)).json()
        top = [i["snippet"]["topLevelComment"] for i in d.get("items", [])]
        return [{"id": c["id"], "text": c["snippet"]["textDisplay"][:500], "likes": c["snippet"].get("likeCount", 0)} for c in top]

    def search(self, acc, words, days=30) -> dict:
        """Concurrence observable : vidéos récentes sur le même sujet. 100 recherches gratuites par jour."""
        r = self.call("GET", API + "/search", params={"part": "snippet", "q": words, "type": "video", "order": "viewCount", "maxResults": 10, "relevanceLanguage": "fr", "publishedAfter": _iso(time.time() - days * 86400)}, headers=self._h(acc)).json()
        ids = [i["id"]["videoId"] for i in r.get("items", [])]
        rows = self.call("GET", API + "/videos", params={"part": "statistics,snippet", "id": ",".join(ids)}, headers=self._h(acc)).json().get("items", []) if ids else []
        return {"count": r.get("pageInfo", {}).get("totalResults", len(ids)), "views": [number(x["statistics"].get("viewCount")) or 0 for x in rows], "tags": [t for x in rows for t in x["snippet"].get("tags", [])]}

    def revoke(self, acc):
        t = secret.get(acc["id"])
        try:
            httpx.post(REVOKE, data={"token": t.get("refresh") or t.get("access")}, timeout=15)
        except httpx.HTTPError:
            pass
