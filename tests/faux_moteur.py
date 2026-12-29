"""Faux processus vocal pour les tests : même protocole que worker.py, mais il ne produit qu'un son de test.
MODE : ok | oom:N (mémoire pleine à la demande N) | mort:N (s'arrête à la demande N) | lent | muet (ne démarre pas)"""
import json
import os
import sys
import time

import numpy as np
import soundfile as sf

sys.stdin.reconfigure(encoding="utf-8")   # Windows lirait sinon en cp1252
mode, _, at = os.environ.get("FAUX_MODE", "ok").partition(":")
say = lambda **k: print(json.dumps(k), flush=True)
if mode == "muet":
    say(ready=False, error="poids illisibles")
    sys.exit()
say(ready=True, device="test")
with open(os.environ["FAUX_JOURNAL"], "a", encoding="utf-8") as log:
    for n, line in enumerate(sys.stdin, 1):
        r = json.loads(line)
        log.write(json.dumps(r) + "\n")
        log.flush()
        if mode == "lent":
            time.sleep(60)
        if at and n >= int(at):
            if mode == "mort":
                sys.exit(3)
            say(id=r["id"], ok=False, oom=True, error="CUDA out of memory")
            continue
        d = .4 + .03 * len(r["text"].split())
        sf.write(r["out"], .3 * np.sin(np.arange(int(48000 * d)) * (200 + r["seed"] % 50) / 7600), 48000, subtype="PCM_24")
        say(id=r["id"], ok=True, sr=48000, seconds=d, took=.01, rtf=.02, vram_mb=100)
