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

- Première vidéo complète sur ce même PC (29 décembre 2026) : « La fin des dinosaures », 28,6 s, 1080 × 1920, 25 min 6 s en tout. Scénario 50 s, voix 110 s, images 16 à 22 s chacune, plans animés 6 min par morceau (3 morceaux pour 2 plans), musique 16,5 s, montage et export 33,7 s. Jusqu'à 11,8 Go de mémoire graphique. Défauts constatés : matériel de tournage dessiné dans les images, corrigé en 0.1.3 ; faute de genre dans la voix (« une astéroïde ») avec le ton « grave », traitée en 0.1.4 par une relecture plus stricte et un ton neutre pour les documentaires.

## Pas encore vérifié

- Qwen3-TTS avec ses vrais poids.
- Scénarios de plusieurs minutes.
- Bruitages générés avec le vrai modèle, FLUX.2 klein (personnages) et Wan 2.2 5B.
- Vidéos de plusieurs minutes d'un bout à l'autre.

## Limites connues

- La relecture automatique repère les mots faux et les fautes de genre, pas l'accent ni le manque de naturel : il faut écouter.
- Wan 2.2 14B calcule en 832 × 480 : les plans vidéo sont agrandis à l'export. L'export 4K est aussi un agrandissement.
- Pendant les plans vidéo, la mémoire vive libre est descendue à 0,9 Go sur 32 : il faut fermer les gros logiciels avant de générer.
- Les voix légères n'ont ni émotion ni clonage.
- La vérification des faits repose sur Wikipédia : une relecture humaine reste nécessaire.
- La musique « nappe » et les ambiances sont calculées par le logiciel, sans IA.
- L'installateur n'est pas signé.
