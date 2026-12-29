# État de validation

## Vérifié

- Montage FFmpeg à l'image près, transitions, sous-titres, H.264 et H.265, MP4 et MOV (Linux, encodage par processeur).
- Voix légères de secours en français, relues par Whisper.
- Bascule quand VoxCPM2 tombe en panne, reprise d'une seule phrase, même enregistrement de référence pour toutes les phrases, arrêt immédiat : testés avec un faux processus vocal qui parle le même protocole.
- Bibliothèque VoxCPM réelle, avec un minuscule modèle aux poids aléatoires : le branchement fonctionne. Cela ne dit rien de la qualité.
- Les six recettes ComfyUI (images, personnages, deux vidéos, musique, bruitages) sont acceptées par ComfyUI 0.50.0. Seule la musique (ACE-Step) a été générée avec le vrai modèle : 50 secondes en 458 secondes, sur processeur avec 16 Go de mémoire et les options ComfyUI « --bf16-unet --cache-none ».
- Interface : actions principales essayées dans Chromium.

- VoxCPM2 avec ses vrais poids, sur processeur : cinq textes documentaires français, 3,8 % de mots mal compris à la réécoute par Whisper, ressemblance de 0,81 en moyenne et 0,59 au minimum. Environ 5 secondes de calcul par seconde de voix sans carte graphique.
- Scénario : Gemma 4 12B (serveur compatible OpenAI, sur processeur) écrit un documentaire de 30 secondes à partir de cinq articles de Wikipédia.
- Installateur, démarrage, mise à jour et installation du moteur VoxCPM2 sur Windows (machines de GitHub, sans carte NVIDIA).

- VoxCPM2 sur une RTX 3060 12 Go, Windows 11, pilote 621.01 (29 décembre 2026) : 2,7 % de mots mal compris sur cinq textes, 2,48 secondes de calcul par seconde de voix (essais de la voix de référence compris), 6 080 Mo de mémoire graphique, ressemblance de 0,749 au minimum et 0,849 en moyenne.

## Pas encore vérifié

- Qwen3-TTS avec ses vrais poids.
- Gemma 4 par Ollama sous Windows, et les scénarios de plusieurs minutes.
- Images, vidéos et bruitages générés avec les vrais modèles, et musique sur la RTX 3060.
- Encodage par la carte graphique (NVENC).

## Limites connues

- Wan 2.2 14B calcule en 832 × 480 : les plans vidéo sont agrandis à l'export. L'export 4K est aussi un agrandissement.
- Les temps de calcul affichés pour la vidéo viennent d'un test publié par un tiers sur RTX 3060.
- Les voix légères n'ont ni émotion ni clonage.
- La vérification des faits repose sur Wikipédia : une relecture humaine reste nécessaire.
- La musique « nappe » et les ambiances sont calculées par le logiciel, sans IA.
- L'installateur n'est pas signé.
