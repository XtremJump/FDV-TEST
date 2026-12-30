"""Ce que chaque plateforme sait faire, avec les mêmes noms partout. Ajouter une plateforme : un fichier de plus, et une ligne dans __init__.py."""
import time

import httpx

from ...jobs import UserError
from .. import secret, store

TIMEOUT = httpx.Timeout(60, connect=15, write=300, read=300)


class Later(Exception):
    """Échec passager : à réessayer après `wait` secondes."""

    def __init__(self, text, wait=0):
        super().__init__(text)
        self.wait = wait


class Reconnect(Exception):
    """L'autorisation n'est plus valable : seul l'utilisateur peut la redonner."""


class Refused(Exception):
    """La plateforme refuse cette vidéo : réessayer telle quelle ne servirait à rien."""


class Platform:
    id = name = ""
    keys = ()                 # ce que l'utilisateur doit coller : (id, libellé, secret ?)
    login = "navigateur"      # navigateur | jeton
    limits = {}               # {secondes, titre, texte, hashtags}
    steps = ()                # marche à suivre, montrée dans l'interface
    console = ""              # page officielle où créer l'application
    gives = ()                # statistiques réellement fournies
    note = ""

    # --- clés de l'application ---
    def app(self) -> dict:
        return secret.get(f"app:{self.id}")

    def configured(self) -> bool:
        a = self.app()
        return all(a.get(k) for k, _, need in self.keys if need != "option")

    # --- appels ---
    def call(self, method, url, *, ok=(200, 201, 204), **kw):
        """Un appel à l'API. Les erreurs sont rangées en trois familles : passagère, autorisation, refus."""
        try:
            r = httpx.request(method, url, timeout=TIMEOUT, **kw)
        except httpx.HTTPError as e:
            raise Later(f"{self.name} ne répond pas ({type(e).__name__})")
        if r.status_code in ok:
            return r
        self.fail(r)

    def fail(self, r):
        wait = r.headers.get("retry-after", "")
        text = self.reason(r)
        if r.status_code == 401:
            raise Reconnect(text)
        if r.status_code == 429 or r.status_code >= 500:
            raise Later(text, int(wait) if wait.isdigit() else 0)
        raise Refused(text)

    def reason(self, r) -> str:
        try:
            e = r.json().get("error") or {}
            return f"{self.name} : {e.get('message') or e.get('code') or r.status_code}" if isinstance(e, dict) else f"{self.name} : {r.json().get('error_description') or e}"
        except (ValueError, AttributeError):
            return f"{self.name} a répondu {r.status_code}"

    # --- jetons ---
    def token(self, acc) -> str:
        t = secret.get(acc["id"])
        if not t.get("access"):
            raise Reconnect(f"Le compte {acc['name']} n'est plus connecté.")
        if t.get("until") and t["until"] < time.time() + 300:
            t = self.refresh(acc, t)
        return t["access"]

    def refresh(self, acc, t) -> dict:
        raise Reconnect("L'autorisation a expiré.")

    # --- à écrire par plateforme ---
    def auth_url(self, back, state, verifier) -> str: ...
    def exchange(self, code, back, verifier) -> list[dict]: ...      # comptes trouvés : {external, name, picture, tokens, options}
    def profile(self, acc) -> dict: ...                              # {name, picture, followers}
    def publish(self, acc, post, keep) -> dict: ...                  # avance l'envoi ; keep(dict) garde l'état pour reprendre
    def check(self, acc, post) -> dict: ...                          # {status, url, external, error}
    def stats(self, acc, post) -> dict: ...

    def comments(self, acc, post) -> list[dict]:
        return []

    def revoke(self, acc):
        pass


def read_part(path, start, size) -> bytes:
    with open(path, "rb") as f:
        f.seek(start)
        return f.read(size)


def number(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def caption(post, limit) -> str:
    """Texte et hashtags ensemble, jamais coupés au milieu d'un hashtag."""
    tags = [t for t in post["hashtags"] or []]
    text = (post["text"] or "").strip()
    while tags and len(text) + 2 + len(" ".join(tags)) > limit:
        tags.pop()
    room = limit - (len(" ".join(tags)) + 2 if tags else 0)
    return (text[:room].rstrip() + ("\n\n" + " ".join(tags) if tags else "")).strip()


__all__ = ["Platform", "Later", "Reconnect", "Refused", "UserError", "read_part", "number", "caption", "secret", "store"]
