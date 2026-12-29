"""FDV Studio : création de vidéos par IA, en local et gratuitement."""
from pathlib import Path

_V = Path(__file__).resolve().parents[2] / "VERSION"
__version__ = _V.read_text().strip() if _V.exists() else "0.0.0"
