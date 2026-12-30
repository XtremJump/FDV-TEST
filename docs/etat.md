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

- Moteur de réalisme 0.2.0, avec les vrais modèles mais sur processeur (29 décembre 2026) :
  - Contrôle des images par Gemma 4 sur quatre images : repère une peau trop lisse, un membre fusionné et des frettes de travers. Un tricératops à deux têtes, fabriqué pour l'essai, n'était pas vu en comparant deux images ; il l'est depuis que le modèle décrit chaque corps d'un bout à l'autre, mais comme « corps fusionnés ».
  - VoxCPM2 : tons « grave » et « mystérieux » enregistrés une fois, ressemblance de 0,72 et 0,82 avec la voix de départ, huit phrases relues sans faute. Trois phrases lues d'une traite et séparées correctement.
  - RelayVSR ×2 et RIFE : 33 images traitées en 90,6 s et 3 s sur processeur.
  - Carte louée : envoi, calcul et retour avec un vrai ComfyUI protégé par mot de passe, sur la même machine. Sans mot de passe, tout est refusé.
- Reprises, replis, mixage, rapport et bibliothèque : tests automatiques avec des générateurs de remplacement.
- Deuxième version du même documentaire : 23,6 s, 5 plans animés sur 5, narration retranscrite sans faute depuis la vidéo finale.
- Les 15 voix fournies, créées par VoxCPM2 sur ce PC : au plus 8 % d'écart à la relecture, hauteur conforme au genre annoncé.

- Moteur de réalisme 0.2.0 sur ce même PC (30 décembre 2026), trois vidéos de 30 secondes en qualité Cinéma, « un village gaulois à l'aube, la veille de l'arrivée des légions romaines » :
  - Environ 59 min par vidéo : image 17 s (11,8 Go de mémoire graphique), plan animé de 5 s 6 min (11,1 Go), RelayVSR et RIFE 21 à 26 s par plan (7,5 Go), bruitage 6 à 7 s, musique 16 s, contrôle 10 s par image et 12 s par prise.
  - Première vidéo : 3 plans animés sur 6. Deuxième : 6 sur 6, avec des soldats modernes dans un plan. Contrôle corrigé, plan refait : 6 sur 6, 29,6 s.
  - Contrôle des prises, sur trois passages : 15 bonnes sur 15 gardées, 9 mauvaises sur 9 refusées. Images : 2 bonnes refusées à tort sur 21, aucune mauvaise gardée.
  - Restent visibles : une palissade qui ressemble à une clôture de jardin, un feu à l'entrée d'une hutte, un décor peu varié.
- Dialogue avec lèvres synchronisées par InfiniteTalk sur ce même PC (30 décembre 2026), deux frères dans une cuisine, 4 plans, 19,9 s :
  - 1 h 20 en tout, dont 8 min 50 par morceau de 2,9 s de plan parlé. Mémoire graphique 11,4 Go, mémoire vive libre 1,3 à 1,7 Go au plus bas : rien de lourd ne doit tourner à côté.
  - Lien mesuré entre bouche et voix : 0,68, contre 0,08 au hasard. Décalage dû au montage : 25 ms au plus. Répliques retranscrites sans faute.
  - Visages fidèles à leur portrait dans les quatre plans (FLUX.2 klein). Une image ratée, une personne sans tête visible, n'a pas été vue par le contrôle et a été refaite à la main.
- Modes « Histoire vraie » et « Histoire inventée » sur ce même PC (30 décembre 2026) :
  - Titanic (vraie) : vidéo complète bonne, après correction à la main de 3 phrases et de 5 images. Au dernier essai du scénario, 11 citations sur 11 retrouvées mot pour mot dans les pages lues, mais un brouillard inventé et des redites. Corrigé depuis, pas encore repassé sur le PC.
  - Phare (inventée) : vidéo complète de 38 s bonne, après correction à la main de 6 plans. Dernier scénario presque bon : même heure et même époque partout.
  - Village gaulois (vraie) : 30,9 s en 1 h 24, narration bonne sans retouche. Titre, décors et tenues corrigés à la main, dernier plan redessiné quatre fois : le contrôle avait laissé passer des vitres et un sweat à capuche. Contrôle et consignes corrigés depuis, pas encore repassés sur le PC.
  - Contrôle des prises : chute de glace acceptée 4 fois sur 4, passant fantôme refusé 4 fois sur 4. Des images fausses passent encore parfois : hélices sur un pont, interrupteur moderne, faisceau partant du milieu d'une tour.

## Pas encore vérifié

- MOSS-Image et Wan 2.2 14B complet avec leurs vrais poids : ComfyUI accepte leurs recettes, sans plus.
- Machine louée chez un hébergeur.

- Qwen3-TTS avec ses vrais poids.
- Scénarios de plusieurs minutes.
- Wan 2.2 5B.
- Vidéos de plusieurs minutes d'un bout à l'autre.

## Limites connues

- Le contrôle par l'IA laisse passer certains défauts et en signale parfois de faux : il réduit les ratés, il ne remplace pas l'œil.
- Une RTX 3060 ne donne pas une vidéo impossible à distinguer d'un tournage sur tous les plans.
- La relecture automatique repère les mots faux et les fautes de genre, pas l'accent ni le manque de naturel : il faut écouter.
- Wan 2.2 14B calcule en 832 × 480 : les plans vidéo sont doublés par RelayVSR, puis agrandis à l'export. L'export 4K est aussi un agrandissement.
- Mémoire vive pendant les plans vidéo, sur 32 Go : 0,1 à 0,9 Go libres au plus bas avant la 0.1.6, 5,2 Go depuis (« --cache-none »), avec le même temps de calcul de 6 min 10 s. Stable sur dix plans à la suite.
- Les voix légères n'ont ni émotion ni clonage.
- La vérification des faits repose sur Wikipédia : une relecture humaine reste nécessaire.
- La musique « nappe » et les ambiances sont calculées par le logiciel, sans IA.
- L'installateur n'est pas signé.
