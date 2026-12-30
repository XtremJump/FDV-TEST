"""Facebook et Instagram, par l'API Graph officielle. Une seule connexion donne la Page et le compte Instagram professionnel qui lui est relié.
L'envoi direct d'un fichier vers Instagram n'existe que par cette voie : il n'y a donc besoin d'aucun hébergement."""
import time
from pathlib import Path

from .base import Later, Platform, Reconnect, Refused, caption, number, secret

V = "v25.0"
GRAPH = f"https://graph.facebook.com/{V}"
VIDEO = f"https://graph-video.facebook.com/{V}"
RUPLOAD = "https://rupload.facebook.com"
NEED = {"pages_show_list", "pages_read_engagement", "pages_manage_posts"}
NEED_IG = {"instagram_basic", "instagram_content_publish"}


class Meta(Platform):
    """Partie commune : clés, connexion par jeton, erreurs."""
    login = "jeton"
    keys = (("app_id", "ID de l'application", True), ("app_secret", "Clé secrète", True))
    console = "https://developers.facebook.com/apps/"
    steps = ("Il te faut une Page Facebook. Pour Instagram, passe ton compte en « Professionnel » (gratuit) et relie-le à cette Page.",
             "Crée une application sur Meta for Developers, avec les cas d'usage « Gérer une Page » et « Gérer du contenu Instagram ».",
             "Publie l'application : Paramètres, Général, adresse d'une page de confidentialité, puis « Publier ». Sans cela, tes vidéos ne sont visibles que par toi. Aucun examen n'est demandé pour tes propres comptes.",
             "Ouvre l'« Explorateur de l'API Graph », choisis ton application, coche pages_show_list, pages_read_engagement, pages_manage_posts, pages_read_user_content, read_insights, instagram_basic, instagram_content_publish, instagram_manage_insights et instagram_manage_comments, puis « Generate Access Token ».",
             "Colle ici l'ID, la clé secrète et ce jeton. Le logiciel l'échange aussitôt contre une autorisation durable.")

    def app(self):
        return secret.get("app:meta")

    def reason(self, r):
        try:
            e = r.json().get("error") or r.json().get("debug_info") or {}
            return f"{self.name} : {e.get('error_user_msg') or e.get('message') or r.status_code}"
        except (ValueError, AttributeError):
            return f"{self.name} a répondu {r.status_code}"

    def fail(self, r):
        try:
            e = r.json().get("error") or {}
        except (ValueError, AttributeError):
            e = {}
        code = e.get("code")
        if code in (190, 102, 10) or code and 200 <= code < 300:
            raise Reconnect(self.reason(r))
        if code in (1, 2, 4, 17, 32, 341, 613) or e.get("is_transient"):
            raise Later(self.reason(r), 3600 if code in (4, 17, 32, 613) else 0)
        super().fail(r)

    def link(self, token) -> list[dict]:
        """Jeton de l'Explorateur → jeton de 60 jours → jetons de Page, qui n'expirent pas."""
        a = self.app()
        long = self.call("GET", GRAPH + "/oauth/access_token", params={"grant_type": "fb_exchange_token", "client_id": a["app_id"], "client_secret": a["app_secret"], "fb_exchange_token": token}).json()["access_token"]
        info = self.call("GET", GRAPH + "/debug_token", params={"input_token": long, "access_token": f"{a['app_id']}|{a['app_secret']}"}).json()["data"]
        have = set(info.get("scopes", []))
        if not NEED <= have:
            raise Refused(f"Il manque des autorisations dans l'Explorateur : {', '.join(sorted(NEED - have))}.")
        pages = self.call("GET", GRAPH + "/me/accounts", params={"fields": "id,name,access_token,picture{url},instagram_business_account{id,username,profile_picture_url}", "access_token": long, "limit": 50}).json().get("data", [])
        if not pages:
            raise Refused("Aucune Page Facebook trouvée pour ce compte.")
        out = []
        for p in pages:
            t = {"access": p["access_token"], "user": long, "scope": sorted(have)}
            out.append({"platform": "facebook", "external": p["id"], "name": p["name"], "picture": ((p.get("picture") or {}).get("data") or {}).get("url", ""), "tokens": t, "options": {}})
            ig = p.get("instagram_business_account")
            if ig and NEED_IG <= have:
                out.append({"platform": "instagram", "external": ig["id"], "name": "@" + ig.get("username", "instagram"), "picture": ig.get("profile_picture_url", ""), "tokens": t, "options": {"feed": True}})
        return out


class Facebook(Meta):
    id, name = "facebook", "Facebook"
    limits = {"seconds": 4 * 3600, "title": 200, "text": 2000, "tags": 4}
    gives = ("views", "likes", "watch", "completion", "followers")
    note = "Une vidéo verticale de 3 à 90 secondes part en Reel, les autres en vidéo de Page. Trente Reels par jour au plus."

    def profile(self, acc):
        d = self.call("GET", f"{GRAPH}/{acc['external']}", params={"fields": "name,followers_count,picture{url}", "access_token": self.token(acc)}).json()
        return {"name": d.get("name"), "picture": ((d.get("picture") or {}).get("data") or {}).get("url"), "followers": number(d.get("followers_count"))}

    @staticmethod
    def reel(post) -> bool:
        return bool(post.get("tall")) and 3 <= (post.get("seconds") or 0) <= 90

    def publish(self, acc, post, keep):
        p, f, tok = dict(post["progress"] or {}), Path(post["file"]), self.token(acc)
        size = f.stat().st_size
        if p.get("finished"):
            return {"status": "traitement"}
        if self.reel(post):
            if not post["external"]:
                r = self.call("POST", f"{GRAPH}/{acc['external']}/video_reels", json={"upload_phase": "start", "access_token": tok}).json()
                post["external"] = r["video_id"]
                keep(external=r["video_id"], progress={"kind": "reel"})
                at = 0
            else:
                st = self._state(post, tok)
                at = int(number((st.get("uploading_phase") or {}).get("bytes_transferred") or (st.get("uploading_phase") or {}).get("bytes_transfered")) or 0)
            if at < size:
                self._send(f"{RUPLOAD}/video-upload/{V}/{post['external']}", tok, f, at, size, keep)
            self.call("POST", f"{GRAPH}/{acc['external']}/video_reels", params={"upload_phase": "finish", "video_id": post["external"], "video_state": "PUBLISHED", "description": caption(post, 2000), "title": post["title"][:200], "access_token": tok})
        else:
            user, a = secret.get(acc["id"]).get("user"), self.app()
            if not p.get("session"):
                p["session"] = self.call("POST", f"{GRAPH}/{a['app_id']}/uploads", params={"file_name": "video.mp4", "file_length": size, "file_type": "video/mp4", "access_token": user}).json()["id"]
                keep(progress=p)
                at = 0
            elif not p.get("handle"):
                at = int(self.call("GET", f"{GRAPH}/{p['session']}", headers={"Authorization": "OAuth " + user}).json().get("file_offset", 0))
            if not p.get("handle"):
                p["handle"] = self._send(f"{GRAPH}/{p['session']}", user, f, at, size, keep, name="file_offset")["h"]
                keep(progress=p)
            r = self.call("POST", f"{VIDEO}/{acc['external']}/videos", data={"access_token": tok, "title": post["title"][:200], "description": caption(post, 2000), "fbuploader_video_file_chunk": p["handle"]}).json()
            post["external"] = r["id"]
            keep(external=r["id"])
        keep(progress={**p, "finished": True})
        return {"status": "traitement"}

    def _send(self, url, tok, f, at, size, keep, name="offset"):
        def body():
            sent = at
            with open(f, "rb") as h:
                h.seek(at)
                while b := h.read(1 << 20):
                    yield b
                    sent += len(b)
                    keep(fraction=sent / size)
        head = {"Authorization": "OAuth " + tok, name: str(at), "Content-Type": "application/octet-stream", "Content-Length": str(size - at)} | ({"file_size": str(size)} if name == "offset" else {})
        return self.call("POST", url, content=body(), headers=head).json()

    def _state(self, post, tok):
        return self.call("GET", f"{GRAPH}/{post['external']}", params={"fields": "status", "access_token": tok}).json().get("status") or {}

    def check(self, acc, post):
        tok = self.token(acc)
        s = self._state(post, tok)
        for k in ("uploading_phase", "processing_phase", "publishing_phase"):
            e = (s.get(k) or {}).get("error") or ((s.get(k) or {}).get("errors") or [None])[0]
            if (s.get(k) or {}).get("status") == "error" or e:
                return {"status": "echec", "error": f"Facebook a refusé la vidéo : {(e or {}).get('message', k)}"}
        if s.get("video_status") == "error":
            return {"status": "echec", "error": "Facebook n'a pas pu traiter la vidéo."}
        done = (s.get("publishing_phase") or {}).get("status") == "complete" or s.get("video_status") == "ready" and not s.get("publishing_phase")
        if not done:
            return {"status": "traitement"}
        d = self.call("GET", f"{GRAPH}/{post['external']}", params={"fields": "permalink_url", "access_token": tok}).json()
        u = d.get("permalink_url", "")
        return {"status": "publiee", "url": u if u.startswith("http") else "https://www.facebook.com" + u}

    def stats(self, acc, post):
        d = self.call("GET", f"{GRAPH}/{post['external']}/video_insights", params={"access_token": self.token(acc)}).json().get("data", [])
        v = {x["name"]: (x.get("values") or [{}])[0].get("value") for x in d}
        n = lambda *k: next((number(v[i]) for i in k if number(v.get(i)) is not None), None)
        act, like = v.get("post_video_social_actions"), v.get("post_video_likes_by_reaction_type")
        watch = n("post_video_avg_time_watched", "total_video_avg_time_watched")
        out = {"views": n("fb_reels_total_plays", "blue_reels_play_count", "total_video_views"), "watch": watch / 1000 if watch else None, "followers": n("post_video_followers"),
               "likes": sum(like.values()) if isinstance(like, dict) else number(like)}
        if isinstance(act, dict):
            low = {k.lower(): number(x) for k, x in act.items()}
            out |= {"comments": low.get("comment"), "shares": low.get("share")}
        return out

    def comments(self, acc, post):
        d = self.call("GET", f"{GRAPH}/{post['external']}/comments", params={"fields": "id,message,like_count", "limit": 50, "access_token": self.token(acc)}).json()
        return [{"id": c["id"], "text": c.get("message", "")[:500], "likes": c.get("like_count", 0)} for c in d.get("data", [])]


class Instagram(Meta):
    id, name = "instagram", "Instagram"
    limits = {"seconds": 900, "title": 0, "text": 2150, "tags": 5}
    gives = ("views", "likes", "comments", "shares", "saves", "watch", "completion")
    note = "Les vidéos partent en Reels. Instagram ne dit pas combien d'abonnés viennent de chaque vidéo."

    def profile(self, acc):
        d = self.call("GET", f"{GRAPH}/{acc['external']}", params={"fields": "username,followers_count,profile_picture_url", "access_token": self.token(acc)}).json()
        return {"name": "@" + d.get("username", ""), "picture": d.get("profile_picture_url"), "followers": number(d.get("followers_count"))}

    def _state(self, box, tok):
        return self.call("GET", f"{GRAPH}/{box}", params={"fields": "id,status,status_code,video_status", "access_token": tok}).json()

    def publish(self, acc, post, keep):
        p, f, tok = dict(post["progress"] or {}), Path(post["file"]), self.token(acc)
        size = f.stat().st_size
        if not p.get("box") or p.get("made", 0) < time.time() - 23 * 3600:      # un envoi préparé expire au bout de 24 heures
            o = {**(acc["options"] or {}), **(post["options"] or {})}
            r = self.call("POST", f"{GRAPH}/{acc['external']}/media", params={"upload_type": "resumable"}, headers={"Authorization": "Bearer " + tok},
                          json={"media_type": "REELS", "caption": caption(post, 2150), "share_to_feed": bool(o.get("feed", True)), "thumb_offset": int(o.get("cover_ms", 0))}).json()
            p = {"box": r["id"], "made": time.time()}
            keep(progress=p)
            at = 0
        else:
            at = int(number(((self._state(p["box"], tok).get("video_status") or {}).get("uploading_phase") or {}).get("bytes_transferred")) or 0)
        if not p.get("sent"):
            if at < size:
                Facebook._send(self, f"{RUPLOAD}/ig-api-upload/{p['box']}", tok, f, at, size, keep)
            p["sent"] = True
            keep(progress=p)
        return {"status": "traitement"}

    def check(self, acc, post):
        """Instagram publie en deux temps : la vidéo est d'abord préparée, puis mise en ligne quand elle est prête."""
        p, tok = dict(post["progress"] or {}), self.token(acc)
        if not post["external"]:
            s = self._state(p["box"], tok)
            code = s.get("status_code")
            if code in ("ERROR", "EXPIRED"):
                return {"status": "echec", "error": f"Instagram a refusé la vidéo : {s.get('status') or code}"}
            if code == "PUBLISHED":      # la réponse à la mise en ligne s'était perdue : on retrouve la vidéo au lieu de la publier deux fois
                got = self.call("GET", f"{GRAPH}/{acc['external']}/media", params={"fields": "id,permalink,timestamp", "limit": 1, "access_token": tok}).json().get("data", [])
                return {"status": "publiee", "external": got[0]["id"], "url": got[0].get("permalink", "")} if got else {"status": "traitement"}
            if code != "FINISHED":
                return {"status": "traitement"}
            mid = self.call("POST", f"{GRAPH}/{acc['external']}/media_publish", params={"creation_id": p["box"], "access_token": tok}).json()["id"]
            store_url = ""
            try:
                store_url = self.call("GET", f"{GRAPH}/{mid}", params={"fields": "permalink", "access_token": tok}).json().get("permalink", "")
            except (Later, Refused):
                pass
            return {"status": "publiee", "external": mid, "url": store_url}
        d = self.call("GET", f"{GRAPH}/{post['external']}", params={"fields": "permalink", "access_token": tok}).json()
        return {"status": "publiee", "url": d.get("permalink", "")}

    def stats(self, acc, post):
        d = self.call("GET", f"{GRAPH}/{post['external']}/insights", params={"metric": "views,likes,comments,shares,saved,reach,ig_reels_avg_watch_time", "access_token": self.token(acc)}).json().get("data", [])
        v = {x["name"]: number((x.get("values") or [{}])[0].get("value")) for x in d}
        return {"views": v.get("views"), "likes": v.get("likes"), "comments": v.get("comments"), "shares": v.get("shares"), "saves": v.get("saved"), "watch": v["ig_reels_avg_watch_time"] / 1000 if v.get("ig_reels_avg_watch_time") else None, "reach": v.get("reach")}

    def comments(self, acc, post):
        d = self.call("GET", f"{GRAPH}/{post['external']}/comments", params={"fields": "id,text,like_count", "limit": 50, "access_token": self.token(acc)}).json()
        return [{"id": c["id"], "text": c.get("text", "")[:500], "likes": c.get("like_count", 0)} for c in d.get("data", [])]
