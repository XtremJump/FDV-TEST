# FDV Studio

Logiciel Windows gratuit qui transforme une demande écrite en vidéo : scénario, voix française, images, plans animés, musique, sous-titres et montage. Tout tourne sur ton ordinateur, sans compte, sans crédit et sans filigrane.

**État : version 0.2, en cours de validation.** Les parties testées et celles qui ne le sont pas encore sont listées dans [docs/etat.md](docs/etat.md).

## Installer

1. Télécharge `FDV-Studio-Installation.exe` (onglet Actions, dernière vérification réussie, « Artifacts »), ou lance `installer\install.ps1`.
2. Ouvre **FDV Studio** depuis le bureau.
3. Dans **Moteurs IA**, clique sur **Tout installer**. Compte environ 92 Go de téléchargement et 115 Go sur le disque.

Il faut Windows 10 ou 11 en 64 bits, une carte NVIDIA de 12 Go (pilote 580 ou plus récent) et 32 Go de mémoire vive. Windows peut afficher un avertissement SmartScreen, car l'installateur n'est pas signé.

## Moteurs

| Rôle | Moteur | Licence |
|---|---|---|
| Voix principale | VoxCPM2 | Apache 2.0 |
| Voix de secours, même timbre | Qwen3-TTS 1.7B (facultatif) | Apache 2.0 |
| Voix de secours sans carte graphique | Kokoro, Piper UPMC | Apache 2.0, CC BY-SA 4.0 |
| Scénario et contrôle des images | Gemma 4 12B, par Ollama | Apache 2.0 |
| Images | Z-Image Turbo, ou MOSS-Image (facultatif) | Apache 2.0 |
| Personnages constants | FLUX.2 klein 4B | Apache 2.0 |
| Vidéo | Wan 2.2 14B en Q4, 5B, ou 14B complet sur une carte de 24 Go | Apache 2.0 |
| Netteté et fluidité | RelayVSR ×2, RIFE 4.26 | Apache 2.0, MIT |
| Lèvres synchronisées | InfiniteTalk (facultatif) | Apache 2.0 |
| Musique | ACE-Step 1.5 Turbo | MIT |
| Bruitages | Stable Audio 3 Small SFX | Stability Community : gratuit sous 1 M$ de revenus annuels |
| Montage | FFmpeg | GPL 3 |

## Histoire vraie ou histoire inventée

- **Histoire vraie** (histoire, actualité, science…). Le logiciel cherche d'abord : tes liens, Wikipédia, les flux de six médias, GDELT, Europe PMC et arXiv, sans clé ni compte. Il relève des faits avec leur citation exacte, choisit lesquels raconter, écrit, puis vérifie chaque phrase contre les sources. Une phrase sans preuve est corrigée ou retirée. Sans source, il refuse d'écrire. Les preuves se lisent sous chaque plan, et un texte modifié à la main peut être vérifié de nouveau. Les images restent des reconstitutions faites par l'IA.
- **Histoire inventée**. Les règles du monde, les personnages, les causes et la fin sont décidés avant le texte. Un « spectateur » qui découvre l'histoire dit ensuite ce qu'il n'a pas compris, puis les contradictions sont corrigées.

## Moteur de réalisme

1. **Comprendre.** Ce qui est écrit noir sur blanc (durée, format, voix, style) règle les options tout de suite. Une fiche (époque, lieu, météo, exigences, erreurs à éviter) guide ensuite le scénario, les images et le contrôle.
2. **Mettre en scène.** Des règles corrigent les cadrages répétés, les mouvements impossibles et les effets de diaporama. Personnages et décors gardent la même description et la même image de référence.
3. **Essayer et choisir.** Chaque image est tirée plusieurs fois selon la qualité (1, 2, 3 ou 4 essais). Gemma 4 les regarde, note les défauts et compare les meilleures. Seules les images ratées sont refaites, avec une correction ciblée.
4. **Tourner.** Un plan animé raté est refait, puis remplacé par son image en mouvement s'il reste mauvais. Les plans gardés passent par RelayVSR et RIFE.
5. **Dire.** Un paragraphe est lu d'une traite pour garder la mélodie et les respirations, puis relu phrase par phrase. Chaque ton est enregistré une fois avec la même voix. Chaque personnage a la sienne.
6. **Mixer.** Les bruits tombent sur l'action. L'écart entre la voix et le fond est mesuré à chaque phrase, et le fond baissé s'il gêne.
7. **Contrôler.** Le rapport de qualité donne les défauts restants, les corrections faites et ce qui n'a pas pu être vérifié.

## Carte graphique louée (facultatif)

Désactivée par défaut. Dans **Réglages**, FDV Studio prépare un script à lancer sur une machine Linux avec carte NVIDIA, protégé par un mot de passe créé sur ton PC. Le logiciel ne loue rien et ne crée aucun compte. La page **Moteurs IA** montre, tâche par tâche, les modèles compatibles avec la carte utilisée.

## Organisation

```
backend/fdv/            logiciel (FastAPI, SQLite, file de tâches)
  engines/              moteurs remplaçables : llm, comfy, render, synth, research
    demande.py          compréhension de la demande
    enquete.py          recherche des sources (histoire vraie)
    verite.py           faits, preuves et vérification phrase par phrase
    fiction.py          construction et cohérence des histoires inventées
    cinema.py           règles de mise en scène
    controle.py         contrôle des images, des plans et de la vidéo finale
  library.py            personnages, décors et styles réutilisables
  remote.py             carte louée et choix des moteurs par tâche
  engines/voice/        VoxCPM2, Qwen3-TTS, voix légères, narrateur, relecture automatique
  registry.py           catalogue des modèles : ajouter un modèle commence ici
  web/                  interface compilée
frontend/               sources de l'interface (React)
installer/              installation, mise à jour, fabrication du .exe
tests/                  tests automatiques
```

Les projets, voix et modèles sont dans `%LOCALAPPDATA%\FDVStudio`, ou sur le disque le plus libre si le disque système n'a pas 145 Go. L'emplacement est écrit dans `donnees.txt`. Une mise à jour n'y touche pas.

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
