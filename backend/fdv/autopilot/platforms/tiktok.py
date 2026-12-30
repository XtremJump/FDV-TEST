"""TikTok, par l'API officielle « Content Posting ». Deux façons d'envoyer :
- brouillon : la vidéo arrive dans la boîte de réception de l'application TikTok, l'utilisateur la publie d'un geste ;
- directe : TikTok n'accepte que « moi uniquement » tant que l'application n'a pas passé son audit, et ses règles refusent les outils réservés à ses propres comptes."""
import hashlib
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx

from .base import Later, Platform, Reconnect, Refused, caption, number, read_part, secret

AUTH = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com/v2"
MB = 1024 * 1024
SCOPES = "user.info.basic,user.info.stats,video.upload,video.publish,video.list"
DIRECT = "video.publish"


class TikTok(Platform):
    id, name = "tiktok", "TikTok"
    keys = (("client_key", "Client key", True), ("client_secret", "Client secret", True))
    limits = {"seconds": 600, "title": 0, "text": 2150, "tags": 5}
    console = "https://developers.tiktok.com/apps/"
    gives = ("views", "likes", "comments", "shares")
    steps = ("Crée une application sur le site TikTok for Developers, avec les produits « Login Kit » et « Content Posting API ».",
             "Crée un « Sandbox » dans cette application et ajoute ton compte TikTok comme utilisateur cible : il sert à un usage personnel sans attendre d'examen.",
             "Coche les autorisations user.info.basic, user.info.stats, video.upload, video.publish et video.list.",
             "Dans Login Kit, plateforme « Desktop », ajoute l'adresse de retour affichée ci-dessous.",
             "Colle ici le Client key et le Client secret du Sandbox, puis clique sur « Connecter ».")
    note = "TikTok ne laisse pas un outil personnel publier en public tout seul : la vidéo arrive en brouillon dans ton application TikTok, tu colles le texte et tu appuies sur Publier. Il ne donne ni temps de visionnage ni rétention."

    def auth_url(self, back, state, verifier):
        return AUTH + "?" + urlencode({"client_key": self.app()["client_key"], "response_type": "code", "scope": SCOPES, "redirect_uri": back, "state": state,
                                       "code_challenge": hashlib.sha256(verifier.encode()).hexdigest(), "code_challenge_method": "S256"})      # TikTok veut l'empreinte en hexadécimal

    def _token(self, **kw):
        a = self.app()
        try:
            r = httpx.post(API + "/oauth/token/", data={"client_key": a.get("client_key"), "client_secret": a.get("client_secret"), **kw}, timeout=30)
        except httpx.HTTPError as e:
            raise Later(f"TikTok ne répond pas ({type(e).__name__})")
        if r.status_code >= 500:
            raise Later("TikTok ne répond pas")
        d = r.json()
        if not d.get("access_token"):
            raise Reconnect(f"TikTok refuse la connexion : {d.get('error_description') or d.get('error') or r.status_code}")
        return {"access": d["access_token"], "refresh": d["refresh_token"], "until": time.time() + d.get("expires_in", 86400), "scope": d.get("scope", ""), "open_id": d.get("open_id")}

    def exchange(self, code, back, verifier):
        t = self._token(code=code, grant_type="authorization_code", redirect_uri=back, code_verifier=verifier)
        if "video.upload" not in t["scope"]:
            raise Refused("L'autorisation d'envoyer des vidéos manque : recommence et accepte tout.")
        u = self._user(t["access"], t["scope"])
        return [{"external": t["open_id"], "name": u.get("display_name", "TikTok"), "picture": u.get("avatar_url", ""), "tokens": t, "options": {"mode": "brouillon"}}]

    def _user(self, access, scope):
        fields = "open_id,display_name,avatar_url" + (",follower_count" if "user.info.stats" in scope else "")
        return self.data(self.call("GET", API + "/user/info/", params={"fields": fields}, headers={"Authorization": "Bearer " + access}))["user"]

    def data(self, r):
        """TikTok peut répondre 200 avec une erreur à l'intérieur."""
        d = r.json()
        if (d.get("error") or {}).get("code", "ok") != "ok":
            self.fail(r)
        return d.get("data") or {}

    def fail(self, r):
        try:
            code = (r.json().get("error") or {}).get("code", "")
        except (ValueError, AttributeError):
            code = ""
        if code in ("access_token_invalid", "scope_not_authorized"):
            raise Reconnect("TikTok n'accepte plus l'autorisation de ce compte.")
        if code in ("spam_risk_too_many_posts", "spam_risk_too_many_pending_share", "reached_active_user_cap"):
            raise Later({"spam_risk_too_many_pending_share": "Cinq brouillons attendent déjà dans TikTok : publie-les ou attends demain"}.get(code, "TikTok limite le nombre d'envois du jour"), 6 * 3600)
        if code == "rate_limit_exceeded":
            raise Later("TikTok demande de ralentir", 90)
        if code == "unaudited_client_can_only_post_to_private_accounts":
            raise Refused("TikTok n'autorise la publication directe que sur un compte privé. Choisis « brouillon » pour ce compte.")
        super().fail(r)

    def refresh(self, acc, t):
        t = {**t, **self._token(grant_type="refresh_token", refresh_token=t.get("refresh"))}
        secret.put(acc["id"], **t)
        return t

    def _h(self, acc):
        return {"Authorization": "Bearer " + self.token(acc)}

    def profile(self, acc):
        u = self._user(self.token(acc), secret.get(acc["id"]).get("scope", ""))
        return {"name": u.get("display_name"), "picture": u.get("avatar_url"), "followers": number(u.get("follower_count"))}

    def publish(self, acc, post, keep):
        f, p = Path(post["file"]), dict(post["progress"] or {})
        if p.get("sent_all"):
            return {"status": "traitement"}
        size, o = f.stat().st_size, {**(acc["options"] or {}), **(post["options"] or {})}
        # Un morceau de 5 à 64 Mo, le dernier absorbe le reste. En dessous de 64 Mo, tout part d'un coup.
        chunk = size if size <= 64 * MB else 32 * MB
        n = max(1, size // chunk)
        src = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": n}
        if o.get("mode") == "directe":
            info = self.data(self.call("POST", API + "/post/publish/creator_info/query/", json={}, headers=self._h(acc)))
            levels, want = info.get("privacy_level_options", []), o.get("visibility", "SELF_ONLY")
            if want not in levels:
                raise Refused(f"TikTok ne propose pas cette visibilité pour ton compte. Choix possibles : {', '.join(levels)}.")
            if post.get("seconds") and info.get("max_video_post_duration_sec") and post["seconds"] > info["max_video_post_duration_sec"]:
                raise Refused(f"Ton compte TikTok accepte {info['max_video_post_duration_sec']} secondes au plus.")
            body = {"post_info": {"title": caption(post, 2150), "privacy_level": want, "disable_comment": bool(info.get("comment_disabled")), "disable_duet": True, "disable_stitch": True, "is_aigc": True, "brand_content_toggle": False}, "source_info": src}
            url = API + "/post/publish/video/init/"
        else:
            body, url = {"source_info": src}, API + "/post/publish/inbox/video/init/"
        d = self.data(self.call("POST", url, json=body, headers=self._h(acc)))
        p = {"publish_id": d["publish_id"], "mode": o.get("mode", "brouillon")}
        keep(progress=p)
        for k in range(n):
            a = k * chunk
            part = read_part(f, a, size - a if k == n - 1 else chunk)
            self.call("PUT", d["upload_url"], content=part, headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {a}-{a + len(part) - 1}/{size}"}, ok=(200, 201, 206))
            keep(fraction=(a + len(part)) / size)
        p["sent_all"] = True
        keep(progress=p)
        return {"status": "traitement"}

    def check(self, acc, post):
        p = post["progress"] or {}
        d = self.data(self.call("POST", API + "/post/publish/status/fetch/", json={"publish_id": p.get("publish_id")}, headers=self._h(acc)))
        s, ids = d.get("status"), d.get("publicaly_available_post_id") or d.get("publicly_available_post_id") or []
        if s == "FAILED":
            return {"status": "echec", "error": f"TikTok a refusé la vidéo : {d.get('fail_reason', 'raison inconnue')}"}
        if s == "SEND_TO_USER_INBOX":
            return {"status": "a_finir"}
        if s == "PUBLISH_COMPLETE":
            if ids:
                return {"status": "publiee", "external": str(ids[0]), "url": self._link(acc, str(ids[0]))}
            # Sans numéro, la vidéo n'est pas visible du public : on ne dit pas qu'elle l'est.
            return {"status": "privee", "error": "TikTok a bien reçu la vidéo, mais elle n'est pas publique (visibilité privée, ou contrôle en cours)."}
        return {"status": "traitement"}

    def _link(self, acc, vid):
        try:
            return self._query(acc, [vid], "id,share_url")[0].get("share_url", "").split("?")[0]
        except (Later, Reconnect, Refused, IndexError):
            return ""

    def _query(self, acc, ids, fields):
        return self.data(self.call("POST", API + "/video/query/", params={"fields": fields}, json={"filters": {"video_ids": ids}}, headers=self._h(acc))).get("videos", [])

    def stats(self, acc, post):
        got = self._query(acc, [post["external"]], "id,view_count,like_count,comment_count,share_count")
        if not got:
            raise Refused("Vidéo introuvable sur TikTok")
        v = got[0]
        return {"views": number(v.get("view_count")), "likes": number(v.get("like_count")), "comments": number(v.get("comment_count")), "shares": number(v.get("share_count"))}

    def revoke(self, acc):
        a = self.app()
        try:
            httpx.post(API + "/oauth/revoke/", data={"client_key": a.get("client_key"), "client_secret": a.get("client_secret"), "token": secret.get(acc["id"]).get("access")}, timeout=15)
        except httpx.HTTPError:
            pass
