"""Fausses plateformes pour les tests : un vrai serveur HTTP qui tient les mêmes règles que les API officielles
(morceaux dans l'ordre, reprise, jetons expirés, confirmation différée). Il ne dit rien du comportement réel d'un compte."""
import http.server
import json
import re
import threading
from urllib.parse import parse_qs, urlsplit


class Faux:
    def __init__(self):
        self.log, self.recu, self.coupe, self.videos, self.panne, self.expire = [], {}, 0, {}, 0, False
        self.vues, self.scopes = 1000, "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/yt-analytics.readonly"
        self.tiktok, self.ig, self.tours, self.prive = "PROCESSING_UPLOAD", "IN_PROGRESS", 0, False
        moi = self

        class H(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def out(self, o=None, code=200, **h):
                b = b"" if o is None else json.dumps(o).encode()
                self.send_response(code)
                for k, v in h.items():
                    self.send_header(k.replace("_", "-"), v)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def any(self):
                u = urlsplit(self.path)
                n = self.headers.get("Content-Length")
                if n is None and self.headers.get("Transfer-Encoding"):
                    body = b""
                    while size := int(self.rfile.readline(), 16):
                        body += self.rfile.read(size)
                        self.rfile.readline()
                    self.rfile.readline()
                else:
                    body = self.rfile.read(int(n or 0))
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                moi.log.append((self.command, u.path, q, body if len(body) < 5000 else len(body)))
                if moi.panne:
                    moi.panne -= 1
                    return self.out({"error": {"message": "panne"}}, 503)
                moi.route(self, self.command, u.path, q, body)
            do_GET = do_POST = do_PUT = any

            def log_message(self, *_):
                pass
        self.s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.s.server_port}"
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def route(self, h, m, path, q, body):
        auth = h.headers.get("Authorization", "")
        form = {k: v[0] for k, v in parse_qs(body.decode("latin1")).items()} if m == "POST" and "form" in h.headers.get("Content-Type", "") else {}
        # --- Google ---
        if path == "/g/token":
            if self.expire:
                return h.out({"error": "invalid_grant"}, 400)
            if form["grant_type"] == "authorization_code" and not form.get("code_verifier"):
                return h.out({"error": "invalid_request"}, 400)
            return h.out({"access_token": "neuf", "refresh_token": "long", "expires_in": 3600, "scope": self.scopes})
        if path.startswith("/yt") and auth == "Bearer vieux":
            return h.out({"error": {"message": "expiré", "errors": [{"reason": "authError"}]}}, 401)
        if path == "/yt/channels":
            return h.out({"items": [{"id": "UC1", "snippet": {"title": "Ma chaîne", "thumbnails": {"default": {"url": "https://exemple.test/a.jpg"}}}, "statistics": {"subscriberCount": "120"}}]})
        if path == "/ytup/videos":
            self.meta = json.loads(body)
            self.total = int(h.headers["X-Upload-Content-Length"])
            self.recu["yt"] = b""
            return h.out(None, 200, Location=self.url + "/ytsession")
        if path == "/ytsession":
            r, have = h.headers["Content-Range"], self.recu["yt"]
            if r.startswith("bytes */"):
                return h.out(None, 308, **({"Range": f"bytes=0-{len(have) - 1}"} if have else {}))
            a = int(re.match(r"bytes (\d+)-", r)[1])
            if a != len(have):
                return h.out({"error": {"message": "décalage"}}, 400)
            if self.coupe and len(have) >= self.coupe:
                self.coupe = 0
                return h.out({"error": {"message": "coupure"}}, 503)
            self.recu["yt"] += body
            if len(self.recu["yt"]) < self.total:
                return h.out(None, 308, Range=f"bytes=0-{len(self.recu['yt']) - 1}")
            self.videos["vid1"] = self.meta["status"]
            return h.out({"id": "vid1"})
        if path == "/ytup/thumbnails/set":
            self.recu["mini"] = body
            return h.out({"items": []})
        if path == "/yt/videos" and m == "PUT":
            self.videos["vid1"] = json.loads(body)["status"]
            return h.out({})
        if path == "/yt/videos":
            if "statistics" in q["part"]:
                return h.out({"items": [{"id": "vid1", "snippet": {"tags": ["Titanic", "naufrage"]}, "statistics": {"viewCount": str(self.vues), "likeCount": "50", "commentCount": "6"}}]})
            self.tours += 1
            st = dict(self.videos["vid1"])
            if self.prive:
                st["privacyStatus"] = "private"
            return h.out({"items": [{"id": "vid1", "status": {**st, "uploadStatus": "processed" if self.tours > 1 else "uploaded"}}]})
        if path == "/yt/search":
            return h.out({"items": [{"id": {"videoId": "vid1"}}], "pageInfo": {"totalResults": 40}})
        if path == "/yt/commentThreads":
            return h.out({"items": [{"snippet": {"topLevelComment": {"id": f"c{k}", "snippet": {"textDisplay": f"Pourquoi le sujet {k} ?", "likeCount": k}}}} for k in range(6)]})
        if path == "/yta":
            if q.get("dimensions"):
                return h.out({"columnHeaders": [{"name": "elapsedVideoTimeRatio"}, {"name": "audienceWatchRatio"}], "rows": [[.01, 1.0], [.5, .6], [1, .4]]})
            return h.out({"columnHeaders": [{"name": n} for n in q["metrics"].split(",")], "rows": [[800, 21.5, 71.0, 9, 4]]})
        # --- TikTok ---
        ok = lambda d: h.out({"data": d, "error": {"code": "ok"}})
        if path == "/tt/oauth/token/":
            return h.out({"access_token": "tt", "refresh_token": "ttr", "expires_in": 86400, "scope": "user.info.basic,user.info.stats,video.upload,video.publish,video.list", "open_id": "o1"})
        if path == "/tt/user/info/":
            return ok({"user": {"open_id": "o1", "display_name": "NICO", "avatar_url": "https://exemple.test/t.jpg", "follower_count": 42}})
        if path == "/tt/post/publish/creator_info/query/":
            return ok({"privacy_level_options": ["SELF_ONLY"], "max_video_post_duration_sec": 600, "comment_disabled": False})
        if path in ("/tt/post/publish/inbox/video/init/", "/tt/post/publish/video/init/"):
            self.tt = json.loads(body)["source_info"]
            i = self.tt
            if i["total_chunk_count"] != max(1, i["video_size"] // i["chunk_size"]):
                return h.out({"error": {"code": "invalid_param", "message": "morceaux"}}, 400)
            self.recu["tt"] = b""
            return ok({"publish_id": "p1", "upload_url": self.url + "/ttput"})
        if path == "/ttput":
            a, b, t = map(int, re.match(r"bytes (\d+)-(\d+)/(\d+)", h.headers["Content-Range"]).groups())
            if a != len(self.recu["tt"]) or b - a + 1 != len(body):
                return h.out(None, 416)
            self.recu["tt"] += body
            return h.out(None, 201 if len(self.recu["tt"]) == t else 206)
        if path == "/tt/post/publish/status/fetch/":
            return ok({"status": self.tiktok, **({"publicaly_available_post_id": [777]} if self.tiktok == "PUBLISH_COMPLETE" and not self.prive else {})})
        if path == "/tt/video/query/":
            return ok({"videos": [{"id": "777", "share_url": "https://www.tiktok.com/@n/video/777?x=1", "view_count": 300, "like_count": 20, "comment_count": 2, "share_count": 1}]})
        # --- Meta ---
        if path == "/fb/oauth/access_token":
            return h.out({"access_token": "long60"})
        if path == "/fb/debug_token":
            return h.out({"data": {"scopes": "pages_show_list pages_read_engagement pages_manage_posts instagram_basic instagram_content_publish".split()}})
        if path == "/fb/me/accounts":
            return h.out({"data": [{"id": "PG", "name": "Ma page", "access_token": "page", "instagram_business_account": {"id": "IG", "username": "nico"}}]})
        if path in ("/fb/PG", "/fb/IG"):
            return h.out({"name": "Ma page", "username": "nico", "followers_count": 10})
        if path == "/fb/IG/media" and m == "POST":
            self.igmeta = json.loads(body)
            self.recu["ig"] = b""
            return h.out({"id": "BOX", "uri": "x"})
        if path in ("/ru/ig-api-upload/BOX", "/ru/video-upload/v25.0/FBV"):
            k = "ig" if "BOX" in path else "fb"
            if int(h.headers["offset"]) != len(self.recu[k]) or int(h.headers["file_size"]) != len(self.recu[k]) + len(body):
                return h.out({"error": {"message": "OffsetInvalidError"}}, 400)
            self.recu[k] += body
            return h.out({"success": True})
        if path == "/fb/BOX":
            return h.out({"id": "BOX", "status_code": self.ig, "status": "trop court" if self.ig == "ERROR" else "", "video_status": {"uploading_phase": {"bytes_transferred": len(self.recu["ig"])}}})
        if path == "/fb/IG/media_publish":
            self.videos["ig"] = self.videos.get("ig", 0) + 1
            self.ig = "PUBLISHED"
            return h.out({"id": "MEDIA"})
        if path == "/fb/IG/media":
            return h.out({"data": [{"id": "MEDIA", "permalink": "https://www.instagram.com/reel/x/"}]})
        if path == "/fb/MEDIA":
            return h.out({"permalink": "https://www.instagram.com/reel/x/"})
        if path == "/fb/MEDIA/insights":
            return h.out({"data": [{"name": n, "values": [{"value": v}]} for n, v in (("views", 90), ("likes", 9), ("saved", 3), ("ig_reels_avg_watch_time", 1000))]})
        if path == "/fb/PG/video_reels":
            p = q or json.loads(body)
            if p["upload_phase"] == "start":
                self.recu["fb"] = b""
                return h.out({"video_id": "FBV", "upload_url": "x"})
            self.videos["fb"] = p
            return h.out({"success": True})
        if path == "/fb/FBV":
            if q["fields"] == "status":
                return h.out({"status": {"video_status": "ready", "uploading_phase": {"status": "complete", "bytes_transfered": len(self.recu["fb"])}, "publishing_phase": {"status": "complete" if "fb" in self.videos else "not_started"}}})
            return h.out({"permalink_url": "/reel/1/"})
        if path == "/fb/FBV/video_insights":
            return h.out({"data": [{"name": "fb_reels_total_plays", "values": [{"value": 70}]}, {"name": "post_video_likes_by_reaction_type", "values": [{"value": {"REACTION_LIKE": 5, "REACTION_LOVE": 2}}]}, {"name": "post_video_avg_time_watched", "values": [{"value": 1500}]}]})
        h.out({"error": {"message": f"inconnu {m} {path}"}}, 404)
