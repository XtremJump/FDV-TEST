"""Un seul gros modèle à la fois sur la carte graphique : avant d'en utiliser un, on libère les autres."""
import threading

_lock = threading.RLock()
current = None


def use(what):
    """what : llm | voice | comfy | cpu (cpu ne touche à rien)."""
    global current
    if what in ("cpu", current):
        return
    with _lock:
        from .engines import comfy, llm
        from .engines.voice import engines as voice
        if what != "llm":
            llm.release()
        if what != "voice":
            voice.release_gpu()
        if what != "comfy":
            comfy.release()
        current = what


def release_all():
    global current
    use(None)
    current = None
