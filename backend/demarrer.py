"""Point d'entrée du démarrage avec Windows : le logiciel s'ouvre sans dépendre du dossier courant."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fdv.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
