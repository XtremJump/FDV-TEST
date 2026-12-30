"""Démarrage : python -m fdv [--navigateur] [--port 7865] [--serveur]
Sans fenêtre : --verifier contrôle l'installation, --installer ffmpeg,voxcpm,voxcpm2 installe des moteurs ou des modèles."""
import argparse
import atexit
import os
import socket
import sys
import threading
import time
import webbrowser

import httpx
import uvicorn

from . import components, config, jobs
from .engines import comfy
from .engines.voice import engines as voice


def free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def install(ids) -> int:
    """Installe des moteurs ou télécharge des modèles en affichant la progression. Relancer reprend."""
    from . import downloads, registry  # noqa: F401
    known = {c["id"] for c in components.COMPONENTS}
    bad = 0
    for i in ids:
        done = components.installed(i) if i in known else i in registry.BY_ID and registry.pack_installed(i)
        if done:
            print(f"{i} : déjà installé", flush=True)
            continue
        j = jobs.submit("install", component=i) if i in known else jobs.submit("download", pack=i)
        t = threading.Thread(target=jobs.execute, args=(j,), daemon=True)
        t.start()
        last = ""
        while t.is_alive():
            t.join(3)
            s = jobs.get(j["id"])
            line = f"{i} : {s['progress']:.0%} {s['message']}"
            if line != last:
                print(line, flush=True)
                last = line
        s = jobs.get(j["id"])
        print(f"{i} : {'installé' if s['status'] == 'done' else 'ÉCHEC ' + s['error']}", flush=True)
        bad += s["status"] != "done"
    return bad


def check() -> int:
    """Contrôle réel de l'installation : chaque outil est exécuté, pas seulement cherché."""
    import subprocess
    import tempfile
    from pathlib import Path

    from . import audio, hardware
    bad = 0

    def row(name, ok, detail="", need=True):
        nonlocal bad
        print(f"[{'ok' if ok else 'ABSENT' if need else 'non'}] {name}" + (f" : {detail}" if detail else ""), flush=True)
        bad += bool(need and not ok)
    g = hardware.gpu()
    row("Carte NVIDIA", g, f"{g['name']}, {g['vram_total']} Mo, pilote {g['driver']}" if g else "images et vidéos IA indisponibles sans elle", need=False)
    try:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "essai.mp4"
            audio.ffmpeg(["-f", "lavfi", "-i", "testsrc=s=320x180:d=0.5", "-c:v", "libx264", f])
            row("FFmpeg", subprocess.run([config.tool("ffprobe"), "-v", "error", str(f)], **config.NO_WINDOW).returncode == 0)
    except (OSError, RuntimeError) as e:
        row("FFmpeg", False, str(e)[:200])
    row("Encodage par la carte graphique", hardware.nvenc(), need=False)
    try:
        import sherpa_onnx
        row("Voix légères", True, getattr(sherpa_onnx, "__version__", ""))
    except ImportError as e:
        row("Voix légères", False, str(e))
    if config.WINDOWS:
        try:
            import webview  # noqa: F401
            row("Fenêtre", True)
        except ImportError as e:
            row("Fenêtre", False, str(e))
    from .server import WEB, app  # noqa: F401
    row("Interface", (WEB / "index.html").exists())
    return bad


def follow(url):
    """Fenêtre ouverte sur un logiciel déjà lancé : elle se ferme avec lui, sinon elle bloquerait une mise à jour."""
    lost = 0
    while lost < 2:
        time.sleep(.6)
        try:
            httpx.get(url + "/api/pilote/ping", timeout=5)
            lost = 0
        except httpx.HTTPError:
            lost += 1
    os._exit(0)


def window(url, guest=False) -> bool:
    """Affiche la fenêtre jusqu'à sa fermeture. Faux si elle est indisponible."""
    try:
        import webview
        if guest:
            threading.Thread(target=follow, args=(url,), daemon=True).start()
        webview.settings["ALLOW_DOWNLOADS"] = True   # export WAV et vidéo
        webview.create_window("FDV Studio", url, width=1500, height=940, min_size=(1080, 700), background_color="#151517")
        webview.start(private_mode=False, storage_path=str(config.HOME / "fenetre"))
        return True
    except Exception as e:   # WebView2 absent : le navigateur fait aussi bien
        print("Fenêtre indisponible, ouverture du navigateur :", e)
        return False


def main():
    if sys.stdout is None or sys.stderr is None:   # lancé par pythonw : pas de console, tout va au journal
        config.LOGS.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(config.LOGS / "studio.log", "w", encoding="utf-8", buffering=1)
    else:
        for f in (sys.stdout, sys.stderr):
            f.reconfigure(encoding="utf-8", errors="replace")
    a = argparse.ArgumentParser(prog="fdv")
    a.add_argument("--port", type=int, default=7865)
    a.add_argument("--navigateur", action="store_true", help="ouvre l'interface dans le navigateur")
    a.add_argument("--fond", action="store_true", help="démarre fenêtre fermée, avec Windows")
    a.add_argument("--serveur", action="store_true", help="n'ouvre aucune fenêtre")
    a.add_argument("--verifier", action="store_true", help="contrôle l'installation puis quitte")
    a.add_argument("--installer", default="", help="moteurs ou modèles à installer, séparés par des virgules")
    o = a.parse_args()
    if o.verifier or o.installer:
        config.ensure_dirs()
        bad = install([x.strip() for x in o.installer.split(",") if x.strip()]) if o.installer else 0
        bad += check() if o.verifier else 0
        components.stop_ollama()
        sys.stdout.flush()
        os._exit(1 if bad else 0)
    url = f"http://127.0.0.1:{o.port}"
    if not free(o.port):
        try:
            if httpx.get(url + "/api/options", timeout=3).status_code == 200:   # déjà ouvert, peut-être en arrière-plan : on montre sa fenêtre
                if not o.fond and (o.navigateur or not window(url, guest=True)):
                    webbrowser.open(url)
                return
        except httpx.HTTPError:
            pass
        while not free(o.port):
            o.port += 1
        url = f"http://127.0.0.1:{o.port}"
    config.ensure_dirs()
    from .autopilot import engine, notify, startup
    from .server import app
    jobs.start()
    engine.begin()
    components.start_ollama()
    atexit.register(comfy.stop)
    atexit.register(components.stop_ollama)
    atexit.register(voice.release_gpu)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=o.port, log_level="warning"))
    if o.serveur:
        print("FDV Studio :", url, flush=True)
        srv.run()
        return
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(.05)
    if o.fond or not o.navigateur and window(url):
        startup.touched = 0
        time.sleep(3)
        if not o.fond and startup.stay():
            notify.send("info", "Le travail continue fenêtre fermée", "Rouvre FDV Studio depuis le bureau. Pour tout arrêter : page Réglages de l'Autopilot, « Quitter complètement ».")
        while startup.stay() and not srv.should_exit:      # Autopilot en marche ou publication prévue
            time.sleep(2)
        srv.should_exit = True
        return
    webbrowser.open(url)
    try:
        while not srv.should_exit and not startup.quitting:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
