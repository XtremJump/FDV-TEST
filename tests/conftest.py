import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["FDV_HOME"] = tempfile.mkdtemp(prefix="fdv-test-")

import pytest  # noqa: E402

from fdv import config, db, gpu  # noqa: E402
from fdv.engines.voice import ear, engines  # noqa: E402


@pytest.fixture(autouse=True)
def maison(tmp_path, monkeypatch):
    """Chaque test a ses propres dossiers et sa propre base."""
    db.close()
    for k, v in {"HOME": tmp_path, "PROJECTS": tmp_path / "projets", "RUNTIME": tmp_path / "moteurs", "VOICES": tmp_path / "voix", "LOGS": tmp_path / "journaux"}.items():
        monkeypatch.setattr(config, k, v)
    config.ensure_dirs()
    config.save({"exports_dir": str(tmp_path / "exports")})
    yield tmp_path
    engines.release_gpu()
    db.close()


@pytest.fixture
def moteurs(maison, monkeypatch):
    """VoxCPM2 remplacé par un faux processus (même protocole), voix légères par un son : on teste la bascule, pas la qualité."""
    journal = maison / "demandes.jsonl"
    monkeypatch.setenv("FAUX_JOURNAL", str(journal))
    monkeypatch.setattr(engines.VOXCPM, "available", lambda: (True, ""))
    monkeypatch.setattr(engines.VOXCPM, "command", lambda: [sys.executable, "-u", str(ROOT / "tests" / "faux_moteur.py")])
    monkeypatch.setattr(engines.QWEN, "available", lambda: (False, "absent"))
    monkeypatch.setattr(engines.LIGHT, "available", lambda: (True, ""))
    monkeypatch.setattr(gpu, "use", lambda *_: None)
    monkeypatch.setattr(ear, "available", lambda: False)

    def leger(text, out, **_):
        import numpy as np
        import soundfile as sf
        sf.write(out, .3 * np.sin(np.arange(24000) / 20), 48000)
        return {"ok": True, "sr": 48000, "seconds": .5, "took": .01, "rtf": .02, "vram_mb": None, "device": "cpu"}
    monkeypatch.setattr(engines.LIGHT, "speak", leger)

    class M:
        def mode(self, m):
            engines.VOXCPM.stop()
            monkeypatch.setenv("FAUX_MODE", m)

        def demandes(self):
            return [json.loads(x) for x in journal.read_text("utf-8").splitlines()] if journal.exists() else []
    m = M()
    m.mode("ok")
    return m
