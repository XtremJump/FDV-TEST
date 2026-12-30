"""Modèle de langage local : Ollama par défaut, ou tout serveur compatible OpenAI (LM Studio, llama.cpp)."""
import json
import re
import time

import httpx

from .. import config
from ..jobs import UserError

_tags = (0.0, [])


def _s():
    return config.load()


def models() -> list[str]:
    """Modèles présents (gardé 5 s en mémoire)."""
    global _tags
    if time.time() - _tags[0] < 5:
        return _tags[1]
    s, res = _s(), []
    try:
        if s["llm_provider"] == "ollama":
            res = [m["name"] for m in httpx.get(s["llm_url"] + "/api/tags", timeout=2).json().get("models", [])]
        else:
            res = [m["id"] for m in httpx.get(s["llm_url"].rstrip("/") + "/v1/models", timeout=2).json().get("data", [])]
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    _tags = (time.time(), res)
    return res


def reachable() -> bool:
    try:
        return httpx.get(_s()["llm_url"], timeout=1.5).status_code < 500
    except httpx.HTTPError:
        return False


def has_model(name) -> bool:
    return any(m == name or m.split(":latest")[0] == name for m in models())


def available():
    s = _s()
    if not has_model(s["llm_model"]):
        if not reachable():
            return False, "Le moteur de scénario (Ollama) n'est pas démarré ou pas installé."
        return False, f"Le modèle de scénario « {s['llm_model']} » n'est pas téléchargé (page Moteurs IA)."
    return True, ""


def release():
    s = _s()
    if s["llm_provider"] != "ollama":
        return   # les autres serveurs gèrent eux-mêmes leur mémoire
    try:
        for m in httpx.get(s["llm_url"] + "/api/ps", timeout=1.5).json().get("models", []):
            if m["name"].removesuffix(":latest") == s["llm_model"].removesuffix(":latest"):   # jamais le modèle d'un autre logiciel
                httpx.post(s["llm_url"] + "/api/generate", json={"model": m["name"], "keep_alive": 0}, timeout=20)
    except (httpx.HTTPError, ValueError):
        pass


def ask_json(system: str, user: str, schema: dict, *, temperature=.7, check=None, images=(), limit=6000, silent=None) -> dict:
    """Réponse JSON conforme au schéma. limit : jetons de réponse au plus. silent : ce qui est rendu si la réponse est coupée, au lieu de recommencer. images : vues JPEG en base64, pour un modèle qui voit. Deux nouvelles tentatives si le modèle produit un JSON coupé."""
    from .. import gpu
    ok, why = available()
    if not ok:
        raise UserError(why)
    gpu.use("llm")
    s = _s()
    ask = {"role": "user", "content": user}
    if images and s["llm_provider"] == "ollama":
        ask["images"] = list(images)
    elif images:
        ask["content"] = [{"type": "text", "text": user}] + [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for b in images]
    msgs = [{"role": "system", "content": system}, ask]
    err = None
    for attempt in range(3):
        text = ""
        try:
            if s["llm_provider"] == "ollama":
                url = s["llm_url"] + "/api/chat"
                body = {"model": s["llm_model"], "messages": msgs, "format": schema, "stream": True, "think": False,
                        "keep_alive": "10m", "options": {"temperature": temperature, "num_ctx": 12288, "num_predict": limit}}
            else:
                url = s["llm_url"].rstrip("/") + "/v1/chat/completions"
                body = {"model": s["llm_model"], "messages": msgs, "temperature": temperature, "stream": True, "max_tokens": limit,
                        "response_format": {"type": "json_schema", "json_schema": {"name": "reponse", "strict": True, "schema": schema}}}
            with httpx.stream("POST", url, json=body, timeout=httpx.Timeout(600, connect=10)) as r:
                if r.status_code >= 400:
                    raise UserError(f"Le moteur de scénario a refusé la demande : {r.read().decode('utf-8', 'replace')[:300]}")
                for line in r.iter_lines():
                    if check:
                        check()
                    line = line.removeprefix("data: ").strip()
                    if not line or line == "[DONE]" or line.startswith(":"):      # « : » = simple signe de vie du serveur
                        continue
                    d = json.loads(line)
                    if s["llm_provider"] == "ollama":
                        if d.get("error"):
                            raise UserError(f"Ollama : {d['error']}")
                        text += d.get("message", {}).get("content", "")
                    else:
                        text += ((d.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0) if m else text)
        except ValueError as e:
            if silent is not None:
                return dict(silent)
            err = e
            temperature = max(.2, temperature - .25)
        except httpx.HTTPError as e:
            raise UserError(f"Le moteur de scénario ne répond pas ({type(e).__name__}).")
    raise UserError(f"Le modèle de scénario n'a pas donné de réponse exploitable ({err}).")
