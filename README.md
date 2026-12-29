# FDV Studio

Logiciel Windows gratuit qui transforme une demande écrite en vidéo : scénario, voix française, images, plans animés, musique, sous-titres et montage. Tout tourne sur ton ordinateur, sans compte, sans crédit et sans filigrane.

**État : version 0.1, en cours de validation.** Les parties testées et celles qui ne le sont pas encore sont listées dans [docs/etat.md](docs/etat.md).

## Installer

1. Télécharge `FDV-Studio-Installation.exe` (onglet Actions, dernière vérification réussie, « Artifacts »), ou lance `installer\install.ps1`.
2. Ouvre **FDV Studio** depuis le bureau.
3. Dans **Moteurs IA**, clique sur **Tout installer**. Compte environ 80 Go de téléchargement et 100 Go sur le disque.

Il faut Windows 10 ou 11 en 64 bits, une carte NVIDIA de 12 Go (pilote 580 ou plus récent) et 32 Go de mémoire vive. Windows peut afficher un avertissement SmartScreen, car l'installateur n'est pas signé.

## Moteurs

| Rôle | Moteur | Licence |
|---|---|---|
| Voix principale | VoxCPM2 | Apache 2.0 |
| Voix de secours, même timbre | Qwen3-TTS 1.7B (facultatif) | Apache 2.0 |
| Voix de secours sans carte graphique | Kokoro, Piper UPMC | Apache 2.0, CC BY-SA 4.0 |
| Scénario | Gemma 4 12B, par Ollama | Apache 2.0 |
| Images | Z-Image Turbo | Apache 2.0 |
| Personnages constants | FLUX.2 klein 4B (facultatif) | Apache 2.0 |
| Vidéo | Wan 2.2 14B en Q4, ou 5B | Apache 2.0 |
| Musique | ACE-Step 1.5 Turbo | MIT |
| Bruitages | Stable Audio 3 Small SFX (facultatif) | Stability Community : gratuit sous 1 M$ de revenus annuels |
| Montage | FFmpeg | GPL 3 |

## Organisation

```
backend/fdv/            logiciel (FastAPI, SQLite, file de tâches)
  engines/              moteurs remplaçables : llm, comfy, render, synth, research
  engines/voice/        VoxCPM2, Qwen3-TTS, voix légères, narrateur, relecture automatique
  registry.py           catalogue des modèles : ajouter un modèle commence ici
  web/                  interface compilée
frontend/               sources de l'interface (React)
installer/              installation, mise à jour, fabrication du .exe
tests/                  tests automatiques
```

Les projets, voix et modèles sont dans `%LOCALAPPDATA%\FDVStudio`, ou sur le disque le plus libre si le disque système n'a pas 130 Go. L'emplacement est écrit dans `donnees.txt`. Une mise à jour n'y touche pas.

## Développer

```
pip install -r backend/requirements.txt pytest pytest-xdist
python -m pytest tests -n 4
cd frontend && npm ci && npm run build
cd backend && python -m fdv --navigateur
```

`python -m fdv --verifier` contrôle l'installation. `python -m fdv --installer voxcpm,voxcpm2` installe un moteur ou un modèle sans l'interface.

## Règles d'usage

Une voix ne peut être clonée qu'avec l'accord explicite de son propriétaire ; l'accord est daté et gardé avec la voix. Les voix sont synthétiques. Une vidéo réaliste créée par IA doit être signalée au moment de la publier.
