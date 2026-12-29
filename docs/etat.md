# État de validation

## Vérifié

- Montage FFmpeg à l'image près, transitions, sous-titres, H.264 et H.265, MP4 et MOV (Linux, encodage par processeur).
- Voix légères de secours en français, relues par Whisper.
- Bascule quand VoxCPM2 tombe en panne, reprise d'une seule phrase, même enregistrement de référence pour toutes les phrases, arrêt immédiat : testés avec un faux processus vocal qui parle le même protocole.
- Bibliothèque VoxCPM réelle, avec un minuscule modèle aux poids aléatoires : le branchement fonctionne. Cela ne dit rien de la qualité.
- Les six recettes ComfyUI (images, personnages, deux vidéos, musique, bruitages) sont acceptées par ComfyUI 0.50.0. Elles n'ont pas été exécutées avec les vrais modèles.
- Interface : actions principales essayées dans Chromium.

## Pas encore vérifié

- VoxCPM2 sur la RTX 3060 : vitesse, mémoire et qualité du français. L'interface affiche « Non validé » tant que la mesure n'a pas été faite sur l'ordinateur.
- Qwen3-TTS avec ses vrais poids.
- Qualité du scénario écrit par Gemma 4, recherche Wikipédia.
- Images, vidéos, musique et bruitages générés avec les vrais modèles.
- Encodage par la carte graphique (NVENC).

## Limites connues

- Wan 2.2 14B calcule en 832 × 480 : les plans vidéo sont agrandis à l'export. L'export 4K est aussi un agrandissement.
- Les temps de calcul affichés pour la vidéo viennent d'un test publié par un tiers sur RTX 3060.
- Les voix légères n'ont ni émotion ni clonage.
- La vérification des faits repose sur Wikipédia : une relecture humaine reste nécessaire.
- La musique « nappe » et les ambiances sont calculées par le logiciel, sans IA.
- L'installateur n'est pas signé.
