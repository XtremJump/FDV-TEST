"""Scénario : comprendre la demande, bâtir le plan, écrire les plans un à un, relire et vérifier les faits."""
import re

from ..db import new_id
from ..jobs import UserError
from . import cinema, demande, fiction, llm, verite
from .synth import AMBIENCES
from .voice.textfr import normalize, sentences
from .voice.voices import EMOTIONS

WORDS_PER_SECOND = 2.35
TALK_WORDS = 2.9
SHOT_SECONDS = 6.5
MOMENTS = {"continu": ("Tout le plan", None), "debut": ("Au début", 0.0), "milieu": ("Au milieu", .45), "fin": ("À la fin", .8)}

TYPES = {
    "documentaire-histoire": ("Documentaire historique", True, "documentaire historique immersif, chronologique, avec reconstitutions"),
    "documentaire-animalier": ("Documentaire animalier", True, "documentaire animalier contemplatif, comportement et milieu de vie"),
    "documentaire-science": ("Documentaire scientifique", True, "vulgarisation scientifique claire, une idée par plan"),
    "reportage": ("Reportage", True, "reportage de terrain, concret et rythmé"),
    "espace": ("Espace et astronomie", True, "voyage spatial contemplatif et exact : distances, échelles, matières et lumières conformes aux connaissances actuelles"),
    "mystere": ("Mystère", True, "enquête à suspense progressif : une question, des indices, des silences ; sépare toujours le fait établi de l'hypothèse"),
    "actualite": ("Actualité", True, "sujet d'actualité factuel et neutre ; n'invente ni citation ni événement"),
    "educatif": ("Vidéo éducative", True, "cours vivant : accroche, explication, exemple, récapitulatif"),
    "explicatif": ("Vidéo explicative", True, "explication pas à pas, exemples simples"),
    "film": ("Film cinématographique", False, "séquence de cinéma, montrer plutôt que dire"),
    "court-metrage": ("Court-métrage", False, "court-métrage avec début, tension et chute"),
    "histoire": ("Histoire fictive", False, "conte ou récit raconté par un narrateur"),
    "storytelling": ("Storytelling", False, "récit à la première personne ou au présent, accroche forte et révélation finale"),
    "horreur": ("Histoire effrayante", False, "tension progressive, silences, chute inquiétante, sans gore"),
    "humour": ("Vidéo humoristique", False, "ton drôle, situations absurdes, chute courte"),
    "tiktok": ("Vidéo TikTok", False, "accroche en moins de 2 secondes, phrases très courtes, une surprise toutes les 5 secondes, fin qui boucle"),
    "automobile": ("Vidéo automobile", False, "mise en valeur du véhicule, matières, vitesse, sensations"),
    "immobilier": ("Vidéo immobilière", False, "visite fluide pièce par pièce, lumière et volumes"),
    "tourisme": ("Vidéo touristique", True, "invitation au voyage, lieux emblématiques et conseils"),
    "publicite": ("Publicité", False, "problème, solution, bénéfice, appel à l'action ; aucune promesse mensongère"),
    "commercial": ("Vidéo commerciale", False, "présentation d'une offre, claire et crédible"),
    "gaming": ("Vidéo gaming", False, "ton de créateur gaming, énergique"),
    "musical": ("Vidéo musicale", False, "clip porté par l'image et la musique ; narration vide ou très rare"),
}
# Aucun nom de matériel (caméra, objectif) : le générateur d'images le dessinerait dans la scène.
STYLES = {
    "photorealiste": ("Photoréaliste", "photorealistic, natural skin texture, true-to-life materials, realistic light and shadows, fine detail"),
    "cinema": ("Cinéma", "cinematic film still, dramatic motivated lighting, shallow depth of field, subtle film grain"),
    "documentaire": ("Documentaire nature", "award-winning wildlife photograph, natural light, softly blurred background, crisp detail"),
    "archive": ("Archive ancienne", "vintage archival photograph, faded tones, film grain, period-accurate"),
    "noir-blanc": ("Noir et blanc", "black and white fine art photography, high contrast, rich shadows"),
    "peinture": ("Peinture à l'huile", "classical oil painting, visible brush strokes, chiaroscuro"),
    "animation": ("Animation 3D", "high quality 3D animated film render, expressive characters, soft global illumination"),
    "bd": ("Bande dessinée", "franco-belgian comic book illustration, clean line art, flat colours"),
    "science-fiction": ("Science-fiction", "epic science fiction film still, volumetric light, intricate production design"),
}
CAMERAS = {"fixe": ("Fixe", "static shot, fixed framing"), "zoom_avant": ("Zoom avant", "slow push in"), "zoom_arriere": ("Zoom arrière", "slow pull back"),
           "travelling_avant": ("Travelling avant", "smooth dolly forward"), "pano_gauche": ("Panoramique gauche", "slow pan to the left"),
           "pano_droite": ("Panoramique droite", "slow pan to the right"), "haut": ("Montée", "camera slowly tilts up"), "bas": ("Descente", "camera slowly tilts down"),
           "epaule": ("Caméra à l'épaule", "subtle handheld camera movement"), "aerien": ("Survol aérien", "slow aerial flyover"),
           "travelling_arriere": ("Travelling arrière", "smooth dolly backward"), "travelling_lateral": ("Travelling latéral", "smooth sideways tracking shot with parallax"),
           "orbite": ("Rotation autour du sujet", "slow orbit around the subject"), "mise_au_point": ("Mise au point progressive", "static framing, slow rack focus from foreground to subject")}
# Ce qui sépare une vraie prise de vue d'un rendu de synthèse, dit positivement : les moteurs rapides ignorent les interdictions.
REAL = "unposed candid moment, true-to-scale proportions, irregular natural textures with dirt and wear, soft highlight roll-off, muted true colours"
REAL_STYLES = {"photorealiste", "cinema", "documentaire", "archive", "noir-blanc"}
SHOTS = {"plan_large": ("Plan large", "wide establishing shot"), "plan_moyen": ("Plan moyen", "medium shot"), "gros_plan": ("Gros plan", "close-up"),
         "tres_gros_plan": ("Très gros plan", "extreme close-up macro"), "contre_plongee": ("Contre-plongée", "low angle shot"),
         "plongee": ("Plongée", "high angle shot"), "aerien": ("Vue aérienne", "aerial view from above"), "epaule": ("Par-dessus l'épaule", "over-the-shoulder shot"),
         "subjectif": ("Vue subjective", "first-person point of view")}
TRANSITIONS = {"coupe": "Coupe franche", "fondu": "Fondu enchaîné", "noir": "Fondu au noir", "blanc": "Fondu au blanc", "glisse": "Glissement",
               "zoom": "Zoom", "cercle": "Ouverture en cercle", "flou": "Flou de mouvement", "pixels": "Pixels"}


def _obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _arr(item, lo=None, hi=None):
    return {"type": "array", "items": item} | ({"minItems": lo} if lo else {}) | ({"maxItems": hi} if hi else {})


S, I = {"type": "string"}, {"type": "integer"}


def _enum(keys):
    return {"type": "string", "enum": list(keys)}


def new_scene(**kw):
    return {"id": new_id(), "chapter": "", "title": "", "narration": "", "voice": None, "emotion": "neutre", "speed": None, "line_opts": {},
            "visual": "", "motion_prompt": "", "shot": "plan_large", "camera": "zoom_avant", "light": "", "nature": "fiction", "sources": [], "checks": [],
            "characters": [], "place": "", "dialogue": [], "ambience": "aucune", "sfx": "", "sounds": [], "fix": "", "transition": "coupe", "motion": "auto", "tail": 0.0, "clip_speed": 1.0,
            "duration": 5.0, "seed": 1, "volume": 1.0, "ambience_volume": 1.0, "grade": None, "assets": {}} | kw


_GEAR = re.compile(r"\b(shot|filmed|captured) (on|with)\b|\b(lens|lenses|cameras?|tripod|dslr|drone|arri|imax)\b|\b\d+ ?mm\b", re.I)


def _no_gear(text, strict=True) -> str:
    """Retire les mentions de matériel de tournage. strict=False garde les caméras qui font partie du sujet."""
    if strict:
        return ", ".join(p.strip() for p in re.split(r"[,;]", text) if p.strip() and not _GEAR.search(p))
    return re.sub(r",?\s*\b(shot|filmed|captured) (on|with) [^,.;]*(camera|lens|film|\d+ ?mm)[^,.;]*|,\s*[^,.;]*\b(\d+ ?mm|anamorphic|telephoto)\b[^,.;]*", "", text, flags=re.I)


def _brief_look(look) -> str:
    """En gros plan, le décor n'est qu'un fond : décrit en entier, il prend la place du sujet."""
    return ", ".join(re.split(r"[,.;:]\s+", look)[:2])


def _era(text) -> str:
    """Époque courte, jamais coupée au milieu d'un mot."""
    text = (text or "").strip()
    return text if len(text) <= 60 else re.split(r"[,;(]", text[:60])[0].strip() if re.search(r"[,;(]", text[:60]) else text[:60].rsplit(" ", 1)[0]


def compose_prompt(doc, sc) -> str:
    """Description complète envoyée au générateur d'images. Personnages et décor y sont répétés mot pour mot d'un plan à l'autre : c'est la mémoire visuelle."""
    kind = doc["brief"]["style"]
    style = STYLES.get(kind, STYLES["photorealiste"])[1]
    people = {c["id"]: c for c in doc["script"].get("characters", [])}
    who = "; ".join(f"{people[c]['name']}: {people[c]['look']}" for c in sc["characters"] if c in people)
    place = next((p for p in doc["script"].get("places", []) if p["id"] == sc.get("place")), None)
    zone = next(iter((doc["script"].get("intent") or {}).get("climats") or []), None)
    # Sans rappel du climat, le générateur dessine par défaut une savane autour d'une hutte.
    epoch = _era((doc["script"].get("intent") or {}).get("epoque"))
    around = place and _no_gear(_brief_look(place["look"]) if sc["shot"] in cinema.CLOSE else place["look"], False).strip().rstrip(".") or ""      # en gros plan, la fin du décor est coupée, et l'époque avec
    dated = f"Period: {epoch}, clothes and objects of that time" if epoch and "Period:" not in around else ""
    # Les gens sans fiche n'avaient aucune tenue : un enfant gaulois sortait en sweat à capuche.
    worn = str((doc["script"].get("intent") or {}).get("tenues") or "").strip().rstrip(".")
    dated = ". ".join(x for x in (dated, worn and epoch and not who and peopled(sc) and "People wear " + worn) if x)
    nature = cinema.NATURE.get(next(iter(cinema.zones(sc, place, [zone] if zone else [])), ""), "")
    bits = [SHOTS.get(sc["shot"], ("", ""))[1], _no_gear(sc["visual"], False).strip().rstrip("."), who, around and "Location: " + around, dated, nature,
            _no_gear(sc["light"]) or place and _no_gear(place.get("light", "")), _no_gear(doc["script"].get("look", "")), cinema.DEPTH.get(sc["shot"], "") if kind in REAL_STYLES else "",
            style, REAL if kind in REAL_STYLES else "", sc.get("fix", "").strip().rstrip(".")]
    return ". ".join(b.strip().rstrip(".") for b in bits if b) + ". No text, no watermark, no logo."


def motion_prompt(sc) -> str:
    return ". ".join(b for b in (sc["visual"].strip().rstrip("."), sc["motion_prompt"].strip().rstrip("."), CAMERAS.get(sc["camera"], ("", ""))[1],
                               "natural realistic motion at real-life speed, bodies and objects keep their exact shape and size") if b)


# --- découpage sans IA ---
def from_text(brief) -> tuple[dict, list]:
    """L'utilisateur fournit sa narration : on la découpe en plans. Ne demande aucun modèle."""
    text = brief["source_text"].strip()
    if not text:
        raise UserError("Colle d'abord le texte de ta narration.")
    first = text.split("\n")[0].strip()
    title = first.lstrip("# ") if len(first) < 80 and not first.endswith((".", "!", "?")) else " ".join(text.split()[:7])
    if first.lstrip("# ") == title:
        text = text[len(first):].strip() or text
    cams, shots, scenes = ["zoom_avant", "pano_droite", "zoom_arriere", "pano_gauche", "travelling_avant", "haut"], ["plan_large", "plan_moyen", "gros_plan"], []
    target = SHOT_SECONDS * WORDS_PER_SECOND
    for par in [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]:
        chunk = []
        phr = sentences(par)
        for i, s in enumerate(phr):
            chunk.append(s)
            if len(" ".join(chunk).split()) >= target or i == len(phr) - 1:
                k = len(scenes)
                joined = " ".join(chunk)
                scenes.append(new_scene(narration=joined, visual=joined, camera=cams[k % 6], shot=shots[k % 3], seed=k + 1,
                                        nature="a_verifier", transition="fondu" if i == len(phr) - 1 else "coupe"))
                chunk = []
    cinema.direct(scenes)
    return {"title": title, "synopsis": "", "look": "", "music": "", "characters": [], "places": [], "facts": []}, scenes


# --- écriture par le modèle ---
def _system(brief):
    label, _, tone = TYPES.get(brief["type"], TYPES["documentaire-histoire"])
    factual = verite.factual(brief)
    return (f"Tu es scénariste et réalisateur professionnel. Tu prépares une vidéo : {label} ({tone}). "
            "La narration est en français impeccable, naturelle à l'oral, avec des phrases courtes et variées, sans clichés ni répétitions. "
            "Écris comme un grand narrateur parle : sujet, verbe, complément, mots courants, images fortes. Vérifie chaque genre et chaque accord. "
            "Évite les tournures de manuel, les participes présents en fin de phrase, les adverbes en -ment et le jargon ; un mot savant est expliqué ou remplacé. "
            "Les descriptions visuelles sont en anglais, concrètes : sujet, action, décor, époque, matières, lumière. "
            "Chaque description se suffit à elle-même : ne dis jamais « the same » ni « previous ». "
            "Décris seulement ce qui existe dans la scène, jamais le tournage : ni caméra, ni objectif, ni équipe, ni pellicule. "
            "Montre le sujet vivant et en action. Squelettes, fossiles ou musée seulement si la narration parle de fouilles ou de restes. "
            "Décris un phénomène par ce qu'il est, sans image toute faite : un impact d'astéroïde est une boule de feu à l'horizon et un rideau de roches projetées, jamais un « mushroom cloud ». "
            "L'image montre l'état final de l'action : si une lumière devient blanche, elle est déjà blanche. Le mouvement ne change jamais une couleur, un éclairage ni un corps, et une ombre projetée reste immobile pendant que la flamme palpite. "
            "Ne demande jamais de texte écrit dans l'image. Respecte la réalité de l'époque et du lieu : vêtements, architecture, espèces, objets. "
            + ("Tu t'appuies sur les sources fournies et n'inventes ni chiffre, ni date, ni citation. " if factual else "")
            + (f"Nous sommes le {verite.today()}. " + verite.RULES if brief.get("truth") == "vrai" else ""))


def _wants_talk(brief) -> bool:
    return bool(re.search(r"\bdialogu|\bconversation|\bse disput|\bse parlent|\bdiscutent|\br[ée]pliques?\b|\bpersonnages? (?:qui )?parl", brief["prompt"], re.I))


def talks(brief) -> bool:
    """Des personnages parlent-ils à l'image ? Jamais dans un sujet factuel, sauf demande expresse."""
    if brief.get("truth") == "vrai":
        return False      # faire parler une personne réelle, ce serait inventer ses mots
    return _wants_talk(brief) or brief["type"] in ("film", "court-metrage")


def shot_seconds(brief) -> float:
    """Un plan animé reste net environ 5 secondes : les qualités hautes découpent plus court, au lieu de prolonger un plan qui se dégrade."""
    return 5.0 if brief.get("quality") in ("cinema", "ultra") else SHOT_SECONDS


def write(brief, sources, ctx) -> tuple[dict, list]:
    total = max(10, int(brief["duration"]))
    system, factual, true, notes = _system(brief), verite.factual(brief), brief.get("truth") == "vrai", []
    found = verite.facts(brief, sources, ctx) if true else []
    src = "" if true else verite.text(sources)
    ctx.progress(.08, "Compréhension de la demande")
    intent = demande.analyse(brief, src, ctx)       # sinon les détails des sources passent pour des exigences
    sheet, spoken = demande.brief_text(intent), talks(brief)
    story = fiction.bible(system, brief, sheet, ctx, round(total / shot_seconds(brief))) if brief.get("truth") == "invente" else None
    if story:
        sheet += "\n\nProjet de l'histoire, à suivre exactement :\n" + fiction.text(story)
    acts = verite.outline(system, brief, found, max(1, round(total / shot_seconds(brief))), ctx, sheet) if true else []
    if acts:
        found = verite.reserve(found, acts)
        src = verite.sheet(found, sources)
        if brief.get("_scene"):
            sheet += "\n\n" + verite.SCENE
            src = ""             # le modèle récite les faits tant qu'il les a sous les yeux
        sheet += "\n\nDéroulé du récit, à suivre :\n" + verite.beats(acts)
    ctx.progress(.12, "Construction du plan")
    n_ch = max(1, min(12, round(total / 45)))
    plan = llm.ask_json(system, f"""Demande de l'utilisateur :
« {brief['prompt']} »

Durée totale : {total} secondes. Format d'image : {brief['format']}.
{'Sources :' if src else 'Aucune source disponible.'}
{src}

Fiche de la demande, à respecter point par point :
{sheet}
{_given(brief)}
Prépare le plan en {n_ch} partie(s) : la première accroche, la dernière conclut. Les durées (seconds) font {total} au total.
« title » : un vrai titre de film, 2 à 6 mots, évocateur, sans le type de vidéo (« documentaire », « immersif »…) et sans recopier la demande. Jamais une formule qui rappelle un slogan politique ou une idéologie.
« look » : identité visuelle commune en anglais (palette, lumière, texture), sans sujet précis ni matériel de tournage, 20 mots maximum.
« music » : musique instrumentale en anglais, sous forme d'étiquettes (genre, instruments, ambiance, tempo).
« characters » : seulement les personnages récurrents, avec une description physique précise et stable en anglais (âge, origine, teint, forme du visage, yeux, couleur et coupe des cheveux, barbe, carrure, tenue). Rien n'est laissé au hasard : le générateur choisirait autre chose à chaque plan. Les membres d'une même famille partagent l'origine, le teint, les yeux et la couleur des cheveux, et se distinguent par l'âge, la coupe, la barbe et la tenue. Liste vide sinon.
« places » : les décors qui reviennent dans plusieurs plans, avec une description fixe en anglais. Commence par la région réelle et son climat, avec ses plantes et son sol (« temperate oak forest of northern Gaul, damp green meadows »), puis : relief, végétation ou architecture, matières, couleurs, objets repères ; « light » : heure et météo ; « inside » : vrai pour un intérieur. Un décor est un seul endroit : l'intérieur d'une hutte et le village autour sont deux décors.
{'Météo, lune, lumière, mer, matières et objets des décors : ce que disent les sources, jamais le contraire. Ce qu’elles ne disent pas reste simple et neutre : pas de forme de maison, par exemple, si aucune source ne la donne.' + chr(10) if true else ''}« hour » : le moment de la journée commun à toute la vidéo ; « variable » seulement si le récit traverse plusieurs moments ou plusieurs jours. « facts » : les faits essentiels, chacun avec l'identifiant de sa source (vide si aucune).""",
                        _obj(title=S, synopsis=S, look=S, music=S, hour=_enum([*HOURS, "variable"]), characters=_arr(_obj(name=S, look=S, voice=_enum(["homme", "femme", "homme âgé", "femme âgée", "jeune homme", "jeune femme"])), hi=5),
                             places=_arr(_obj(name=S, look=S, light=S, inside={"type": "boolean"}), hi=6),
                             chapters=_arr(_obj(title=S, summary=S, seconds=I), n_ch, n_ch), facts=_arr(_obj(text=S, source=S), hi=14)), check=ctx.check)
    ids = {s["id"] for s in sources}
    chars = [{"id": new_id(), "name": c["name"], "look": c["look"], "voice": v} for c, v in zip(plan["characters"], cast([_gender(c["voice"], c["look"]) for c in plan["characters"]], brief["voice"]))]
    when = _era(intent.get("epoque"))       # sans l'époque, une ferme de 1920 reçoit une baie vitrée et un robinet moderne
    places = [{"id": new_id(), **p, "look": p["look"].strip().rstrip(".") + (f". Period: {when}, only objects and fittings of that time" if when else "")} for p in plan["places"]]
    # Personnages et décors choisis d'avance dans la bibliothèque : ils gardent leur image et leur voix.
    chars, places = [_merge(kept, new) for kept, new in ((brief.get("_characters") or [], chars), (brief.get("_places") or [], places))]
    script = {"title": plan["title"].strip(), "synopsis": plan["synopsis"], "look": plan["look"], "music": plan["music"], "characters": chars, "places": places, "intent": intent,
              "facts": [{"text": f["text"], "source": f["source"].strip("[] ") if f["source"].strip("[] ") in ids else ""} for f in plan["facts"]]}
    scale = total / max(1, sum(max(1, c["seconds"]) for c in plan["chapters"]))
    names, spots, scenes, told = {c["name"].lower(): c["id"] for c in chars}, {p["name"].lower(): p["id"] for p in places}, [], ""
    talk = {"dialogue": _arr(_obj(who=S, text=S, emotion=_enum(EMOTIONS)), hi=4)} if spoken and chars else {}
    shot_schema = _obj(title=S, narration=S, emotion=_enum(EMOTIONS), visual=S, motion=S, shot=_enum(SHOTS), camera=_enum(CAMERAS), light=S,
                       nature=_enum(["fait", "reconstitution", "fiction"]), sources=_arr(S, hi=3), characters=_arr(S, hi=3), place=S, ambience=_enum(AMBIENCES),
                       sounds=_arr(_obj(what=S, when=_enum(MOMENTS)), hi=3), transition=_enum(TRANSITIONS), **talk)
    if acts:      # la durée de chaque partie suit le nombre de faits : tous seront racontés, une seule fois
        n = len(plan["chapters"])
        cuts = [len(acts) * i // n for i in range(n + 1)]
    for k, ch in enumerate(plan["chapters"]):
        left = max(5, ch["seconds"] * scale)
        batches = max(1, round(left / 45))
        for b in range(batches):
            ctx.progress(.2 + .6 * (k + b / batches) / len(plan["chapters"]), f"Écriture : {ch['title']}")
            sec = left / batches
            count = max(1, round(sec / shot_seconds(brief)))
            mine = []
            if acts:
                part = acts[cuts[k]:cuts[k + 1]]
                mine = part[len(part) * b // batches:len(part) * (b + 1) // batches]
                if not mine:
                    continue
                count, sec = len(mine), total * len(mine) / len(acts)
            words = int(sec * (TALK_WORDS if talk else WORDS_PER_SECOND) * .92)       # une réplique se dit plus vite qu'une narration
            ask = f"""Titre : {script['title']}. Plan : {' / '.join(c['title'] for c in plan['chapters'])}.
Personnages : {'; '.join(c['name'] + ' (' + c['look'] + ')' for c in chars) or 'aucun'}.
Décors : {'; '.join(p['name'] + ' (' + p['look'] + ', ' + p['light'] + ')' for p in places) or 'aucun'}.
{sheet}
{'Sources :' + chr(10) + src if src else ''}
Narration déjà écrite (ne la répète pas) : « {told[-900:] or 'rien, c’est le début'} »

Écris {count} plans pour la partie « {ch['title']} » ({ch['summary']}){f', volet {b + 1} sur {batches}' if batches > 1 else ''}.
{'Chaque plan raconte SES faits, et rien d’autre :' + chr(10) + verite.beats(mine) if mine else ''}
{fiction.part(story, k * batches + b, len(plan['chapters']) * batches) if story else ''}
{'Total des paroles, dialogues et narration réunis' if talk else 'Total de narration'} : environ {words} mots, soit {max(4, words // count)} mots par plan{', sauf si le genre demande peu de paroles' if brief['type'] in ('musical', 'film') else ''}.
« motion » : ce qui bouge dans l'image, en anglais, un seul mouvement simple. « light » : la lumière, en anglais.
« place » : le nom exact d'un des décors ci-dessus, ou vide. « characters » : les noms exacts des personnages visibles.
« sounds » : les bruits des actions visibles, en anglais, concrets et isolés (« heavy footsteps on wet mud »), avec leur moment dans le plan. Liste vide si rien ne fait de bruit. Jamais de musique ni de voix.
« nature » : « fait » si la narration affirme quelque chose d'attesté par une source (donne alors son identifiant dans sources), « reconstitution » si la scène est imaginée d'après l'époque, « fiction » sinon.
« emotion » : le ton du narrateur, pas ce que ressentent les personnages. Dans un documentaire ou un reportage : le plus souvent « neutre », parfois « grave », « mysterieux » ou « emerveille ». Garde le même ton sur plusieurs plans.
« ambience » : le fond sonore réel du lieu montré ({', '.join(f'{k} = {v}' for k, v in AMBIENCES.items())}). « aucune » si rien ne convient.
{TALK if talk else ''}« visual » : précise le nombre exact de sujets (« one single adult », « a group of five ») et où chacun se trouve. Une seule action, simple et possible. Les vêtements d'un personnage sont déjà dans sa fiche : n'en décris pas d'autres. Le cadrage se dit seulement dans « shot », pas ici. Une seule scène continue, jamais d'écran partagé ni de montage de plusieurs images.
« transition » mène au plan suivant : le plus souvent « coupe », « fondu » entre deux idées, « noir » en fin de partie. Varie les cadrages et les mouvements. Chaque plan montre un sujet différent (un paysage, un visage, un geste, un objet, un animal) : le décor étant déjà décrit, ne le répète pas dans « visual »."""
            res = llm.ask_json(system, ask, _obj(shots=_arr(shot_schema, count, count)), check=ctx.check)["shots"]
            got = _spoken(res)
            if got < words * .85 and brief["type"] not in ("musical", "film"):
                again = llm.ask_json(system, ask + f"\n\nTa version précédente était trop courte ({got} mots). Développe {'les dialogues' if talk else 'la narration'} jusqu'à {words} mots.",
                                     _obj(shots=_arr(shot_schema, count, count)), check=ctx.check)["shots"]
                if _spoken(again) > got:
                    res = again
            said = sum(bool(s.get("dialogue")) for s in res)
            if talk and _wants_talk(brief) and said < count * 2 / 3:      # le narrateur racontait la dispute à la place des personnages
                again = llm.ask_json(system, ask + f"\n\nTa version précédente n'avait que {said} plan(s) dialogué(s) sur {count}. Il en faut au moins {-(-count * 2 // 3)} : les personnages se répondent, et chaque réplique fait avancer la scène. Le narrateur ne raconte ni un cri ni un geste.",
                                     _obj(shots=_arr(shot_schema, count, count)), check=ctx.check)["shots"]
                if sum(bool(s.get("dialogue")) for s in again) > said:
                    res = again
            for n, s in enumerate(res):
                srcs = [x.strip("[] ") for x in s["sources"] if x.strip("[] ") in ids]
                sc = new_scene(chapter=ch["title"], title=s["title"], narration=s["narration"].strip(), emotion="neutre" if factual else s["emotion"], visual=s["visual"],
                               motion_prompt=s["motion"], shot=s["shot"], camera=s["camera"], light=s["light"], sources=srcs, ambience=s["ambience"], sounds=s["sounds"],
                               place=spots.get(s["place"].strip().lower(), ""), dialogue=[{"who": names[x["who"].lower()], "text": x["text"].strip(), "emotion": x["emotion"]}
                                                                                         for x in s.get("dialogue", []) if x["who"].lower() in names and re.search(r"[^\W\d_]", x["text"])],
                               transition=s["transition"], characters=[names[c.lower()] for c in s["characters"] if c.lower() in names],
                               nature={"fait": "source" if srcs else "a_verifier", "reconstitution": "reconstitution", "fiction": "a_verifier" if factual else "fiction"}[s["nature"]],
                               seed=len(scenes) + 1)
                if mine and mine[n].get("phrase"):
                    sc["details"] = [{k: f[k] for k in ("text", "quote", "source")} for f in mine[n]["faits"]]
                    sc["narration"] = mine[n]["phrase"]          # reconstitution : le geste décidé dans le déroulé, pas un cours
                elif mine:
                    sc["planned"] = [f["text"] for f in mine[n]["faits"]]      # secours si la phrase du scénariste ne tient pas
                scenes.append(sc)
                told += " " + sc["narration"]
    for sc in scenes:
        _framing(sc)
    if not factual:
        _hush(scenes)
    clear = not story or fiction.understood(system, story, scenes, chars, ctx, 0 if brief["type"] in ("musical", "film") else int(total * WORDS_PER_SECOND * .92))
    if story:
        if brief["type"] not in ("musical", "film"):
            fiction.condense(system, story, scenes, chars, int(total * WORDS_PER_SECOND * .95), ctx)
            fiction.speak(system, brief, story, scenes, chars, ctx)
        fiction.close(story, scenes)
    _polish(brief, scenes, ctx)
    if factual:
        _review(system, brief, scenes, src, ctx)
        for sc in scenes:
            sc["checks"] = unsupported_numbers(sc["narration"], sources) + verite.period_errors(sc["narration"])
        _review_sets(system, brief, chars, places, verite.sheet(found, sources) if acts else src, ctx)
    if acts:
        src = verite.sheet(found, sources)
    if true:
        _cover(system, intent, scenes, ctx)
        scenes, notes = verite.finish(system, script, scenes, sources, found, brief, ctx)
        script["facts"] = [{"text": f["text"], "source": f["source"]} for f in found]
    if story:
        script["story"] = story
        notes = ([] if clear else ["Un spectateur risque de ne pas comprendre : " + " ; ".join(x.strip().rstrip(".") for x in story.pop("flou", [])) + ". Relis ces plans avant de continuer."]) + [f"À relire, contradiction possible. {x}" for x in fiction.check(system, story, scenes, chars, ctx)]
    if not true:
        _cover(system, intent, scenes, ctx)
        scenes = _short(scenes)
    if story or true:
        for sc in scenes:
            sc["moved"] = True          # chaque image est relue avec SA phrase
    verite.match_images(system, scenes, ctx, "\n".join(x for x in [src if true else "\n".join(story["regles"] + story["lieux"]) if story else ""] + [f"Fiche de {c['name']} : {c['look']}" for c in chars] if x))
    for sc in scenes:
        _framing(sc)
    called = {c["id"]: c["name"] for c in chars}
    for sc in scenes:      # dernier filet, quelle que soit l'étape qui a écrit la ligne
        for k in ("narration", "visual", "motion_prompt"):
            sc[k] = fiction.bare(sc[k])
        for l in sc["dialogue"]:
            l["text"] = re.sub(r"\s*(?:\.\.\.|…)\s*—\s*$", "...", fiction.bare(l["text"], called.get(l["who"], "")))
        sc["sounds"] = no_voice(sc["sounds"])
    for sc in scenes:
        _still_empty(sc)
    if not factual:
        _quotes(scenes, chars)
    _seen(scenes, chars)
    _same_hour(scenes)
    _one_hour(plan.get("hour", "variable"), places, scenes)
    _no_bolt(brief, script, scenes)
    if not factual:
        _title(system, script, scenes, ctx)
    scenes = _short(_one_speaker(scenes, chars))
    if true:
        verite.sky(found, sources, [(sc, ("visual", "light", "motion_prompt")) for sc in scenes] + [(p, ("look", "light")) for p in places] + [(script, ("look",))])
    for sc in scenes:
        verite.dot([sc])
        for x, k in [(sc, "narration")] + [(l, "text") for l in sc["dialogue"]]:      # sans point, la voix enchaîne sur la phrase suivante
            if re.search(r"\w$", x[k].strip()):
                x[k] = x[k].strip() + "."
        for k in ("moved", "twin", "planned", "must", "details"):
            sc.pop(k, None)
    cinema.direct(scenes, places)
    script["notes"] = notes
    return script, scenes


def _given(brief) -> str:
    """Éléments repris de la bibliothèque, à utiliser sous leur nom exact."""
    rows = [f"{n} : {x['name']} ({x['look']})" for k, n in (("_characters", "Personnage imposé"), ("_places", "Décor imposé")) for x in brief.get(k) or []]
    return "\nÀ utiliser sous leur nom exact :\n" + "\n".join(rows) + "\n" if rows else ""


def _merge(kept, new):
    have = {x["name"].lower() for x in kept}
    return list(kept) + [x for x in new if x["name"].lower() not in have]


def _short(scenes):
    """Un plan trop long pour une seule prise est coupé entre deux phrases, avec un autre cadrage : c'est un vrai montage, et l'image ne se dégrade pas."""
    out = []
    for s in scenes:
        parts = sentences(s["narration"])
        if s["dialogue"] or len(parts) < 2 or len(s["narration"].split()) / WORDS_PER_SECOND <= 6.5:
            out.append(s)
            continue
        m = min(range(1, len(parts)), key=lambda k: abs(len(" ".join(parts[:k])) - len(" ".join(parts[k:]))))
        out.append({**s, "narration": " ".join(parts[:m]), "transition": "coupe", "moved": True})
        out.append({**s, "id": new_id(), "assets": {}, "moved": True, "twin": True, "narration": " ".join(parts[m:]), "sounds": [x for x in s["sounds"] if x["when"] == "continu"],
                    "shot": "plan_moyen" if s["shot"] in cinema.WIDE else "plan_large"})
    for k, s in enumerate(out):
        s["seed"] = k + 1
    return out


def _spoken(shots) -> int:
    return sum(len(s["narration"].split()) + sum(len(l["text"].split()) for l in s.get("dialogue") or []) for s in shots)


_FRAMES = [(r"extreme close[- ]?up|macro", "tres_gros_plan"), (r"close[- ]?up", "gros_plan"), (r"over[- ]the[- ]shoulder", "epaule"), (r"aerial|drone|bird'?s[- ]eye", "aerien"),
           (r"high[- ]angle", "plongee"), (r"low[- ]angle", "contre_plongee"), (r"(?:medium|mid)(?: (?=shot|view))", "plan_moyen"), (r"(?:wide|establishing|long)(?: (?=shot|view))", "plan_large")]


def _framing(s):
    """Le modèle écrit parfois « Close-up on… » dans l'image et choisit un autre cadrage à côté. L'image fait foi, et le cadrage n'est dit qu'une fois."""
    for pat, shot in _FRAMES:
        m = re.match(rf"\s*(?:an? )?(?:{pat})\s*(?:shot|view)?\s*(?:(?:on|of|showing)\b|[:,.])\s*", s["visual"], re.I)
        if m and len(s["visual"]) - m.end() > 15:
            rest = s["visual"][m.end():]
            s["shot"], s["visual"] = shot, rest[0].upper() + rest[1:]
            return


_WHO = r"\b(?:m[ae]n|wom[ae]n|child(?:ren)?|boys?|girls?|people|persons?|figures?|crowds?|soldiers?|warriors?|legionar\w+|riders?|villagers?|farmers?|artisans?|craftsm[ae]n|peasants?|kings?|queens?|brothers?|hands?|face|he|she|his|her)\b"


def peopled(s) -> bool:
    # « empty of people », « no soldiers » : cité pour dire qu'il n'y a personne.
    seen = re.sub(r"\b(?:no|without|empty of|devoid of|free of|not a single)\s+(?:\w+\s+){0,2}?(?:people|persons?|m[ae]n|wom[ae]n|figures?|crowds?|soldiers?|human \w+)\b", "", s["visual"], flags=re.I)
    return bool(s["characters"] or re.search(_WHO, seen, re.I))


def _still_empty(s):
    """Un mouvement qui parle de gens absents de l'image les fait surgir de nulle part dans le plan animé."""
    if re.search(_WHO, s["motion_prompt"], re.I) and not peopled(s):
        s["motion_prompt"] = "Mist, light and vegetation move gently in the wind"


def _hush(scenes):
    """Fiction : quand un personnage parle, le narrateur se tait. Sinon les voix se marchent dessus et les lèvres ne peuvent pas suivre."""
    for s in scenes:
        if s["dialogue"]:
            s["narration"] = ""


def _alone(visual, who, others) -> str:
    """Retire de l'image les phrases qui parlent d'un autre personnage ou du groupe : répétées à côté d'un nouveau cadrage, elles font dessiner chacun deux fois."""
    group = r"\b(?:two|both|each other|one another|together|brothers|sisters|couple|pair|they|their)\b"
    names = "|".join(re.escape(n) for n in others if n)
    keep = [t for t in re.split(r"(?<=[.!?])\s+", visual.strip()) if t and not re.search(group, t, re.I) and not re.search(_KIN, t, re.I) and not (names and re.search(rf"\b(?:{names})\b", t))]
    return " ".join(keep) or f"{who} speaks, face clearly visible, looking at someone out of frame"


FACES = {"chaleureux": "warm gentle smile", "enthousiaste": "lively, bright eyes", "grave": "serious, solemn face", "triste": "sad, eyes close to tears", "tendu": "tense jaw, worried eyes", "mysterieux": "intense, guarded look",
         "emerveille": "amazed, wide eyes", "colere": "angry, clenched jaw, hard stare, no smile", "peur": "frightened, short breath", "ironique": "faint ironic smile", "chuchote": "leaning in, whispering"}


def acting(s) -> str:
    """Jeu de l'acteur : sans lui, le personnage finit une réplique dramatique avec un sourire."""
    return next((FACES[l["emotion"]] for l in s.get("dialogue") or [] if l.get("emotion") in FACES), "")


_KIN = r"\b(?:(?:his|her|the) (?:\w+ )?(?:brother|sister|father|mother|son|daughter|wife|husband|friend|rival|sibling|companion)|the other (?:man|woman|one|brother|sister))\b"


def _seen(scenes, chars):
    """Un personnage nommé dans l'image y est visible : sans son portrait, le générateur dessine un inconnu à sa place."""
    for s in scenes:
        for c in chars:
            if c["id"] not in s["characters"] and len(s["characters"]) < 3 and re.search(rf"\b{re.escape(c['name'])}\b", s["visual"]):
                s["characters"] = s["characters"] + [c["id"]]
        # « The woman steps back » : l'héroïne sans son prénom deviendrait une autre femme.
        she, he = (re.search(rf"\b(?:the|this) (?:\w+ )?(?:{w})\b", s["visual"], re.I) for w in ("woman|girl|heroine|lady", "man|boy|hero"))
        same = [c for c in chars if (she and _gender("homme", c.get("look", "")) == "femme") or (he and _gender("femme", c.get("look", "")) == "homme")]
        if not s["characters"] and len(same) == 1:
            s["characters"] = [same[0]["id"]]
        if len(chars) == 2 and len(s["characters"]) == 1 and re.search(_KIN, s["visual"], re.I):      # « He looks down at his brother » : l'autre, sans son prénom
            s["characters"] = s["characters"] + [c["id"] for c in chars if c["id"] not in s["characters"]]


HOURS = {"nuit": ("night, dark outside", r"\b(?:sun(?:light|lit|ny|rise|set|beams?)?|daylight|midday|noon|morning|afternoon|dawn|dusk|golden hour|blue sky|bright day|daytime)\b"),
         "aube": ("early dawn, low soft light", r"\b(?:midday|noon|afternoon|sunset|dusk|night|moonlight|moonlit|midnight)\b"),
         "jour": ("daytime", r"\b(?:night|moonlight|moonlit|midnight|dawn|dusk)\b"),
         "crepuscule": ("dusk, last light of the day", r"\b(?:midday|noon|morning|dawn|sunrise|midnight)\b")}


def _one_hour(hour, places, scenes):
    """Une histoire qui se passe la nuit y reste : un phare dessiné en plein jour, puis dans la tempête nocturne, casse la continuité."""
    if hour not in HOURS and len(scenes) <= 12:
        # Le modèle répond parfois « variable » pour une seule nuit de tempête : si la plupart des lumières le disent, c'est la nuit.
        dark = [bool(re.search(r"\b(?:night|moonlight|moonlit|midnight)\b", f"{x.get('light', '')} {x.get('visual', '')}", re.I)) for x in [*places, *scenes]]
        hour = "nuit" if sum(dark) * 2 > len(dark) else hour
    if hour not in HOURS:
        return
    say, wrong = HOURS[hour]
    for x in [*places, *scenes]:
        keep = [c for c in re.split(r"[,;]\s*", x.get("light") or "") if c.strip() and not re.search(wrong, c, re.I)]
        x["light"] = ", ".join([say] + [c for c in keep if c.lower() not in say])


def _same_hour(scenes):
    """Une conversation au même endroit garde sa lumière : sinon il fait nuit sur l'un et plein jour sur l'autre."""
    for a, b in zip(scenes, scenes[1:]):
        if a.get("place") and a["place"] == b.get("place") and (a["dialogue"] or b["dialogue"]) and a["light"]:
            b["light"] = a["light"]
            if a["ambience"] != "aucune":      # même pièce, même pluie derrière la fenêtre d'une réplique à l'autre
                b["ambience"] = a["ambience"]
            have = {x["what"].lower() for x in b["sounds"]}
            b["sounds"] = (b["sounds"] + [dict(x) for x in a["sounds"] if x["when"] == "continu" and x["what"].lower() not in have])[:4]


_BOLT = r"(?:(?:an?|the|sudden|bright|distant|occasional|brief|harsh|flickering|strong) )*(?:(?:flash(?:es)?|bolts?|streaks?|strikes?|glow) of lightning|lightning(?: (?:flash(?:es)?|bolts?|strikes?|strike|streaks?|glow))?)"


def _calm_sky(text) -> str:
    out = []
    for t in re.split(r"(?<=[.!?;])\s+", text):
        if not re.search(_BOLT, t, re.I):
            out.append(t)
            continue
        keep, lit = [], 0
        for c in re.split(r",\s*", t.rstrip(".!?;")):
            bolt = re.search(_BOLT, c, re.I)
            if bolt and (re.search(_WHO, c, re.I) or re.search(r"\b(?!(?:Lightning|Flash|Bright|Sudden|Distant|Heavy|Brief|Strong|Outside|The|An?)\b)[A-Z][a-z]+", c)):
                keep.append(re.sub(_BOLT, "pale light" if re.search("illuminat|light(?:s|ing) up|cast", c, re.I) else "heavy rain", c, flags=re.I))      # la proposition parle aussi de quelqu'un
            elif bolt:
                lit = 1
            elif lit == 1 and re.match(r"(?:and )?\w+ing\b", c) or lit == 2 and len(c.split()) <= 3:
                lit = 2      # « …, illuminating the kitchen with a cold, blue light » part avec l'éclair
            else:
                lit = 0
                keep.append(c)
        out.append((", ".join(keep) or "Heavy rain outside") + ".")
    return " ".join(out).strip()


def _no_bolt(brief, script, scenes):
    """Un éclair peint dans une image reste allumé pendant tout le plan. L'orage se voit à la pluie et s'entend au tonnerre."""
    if re.search(r"\béclairs?\b|\bfoudre\b", brief["prompt"], re.I):
        return
    for x, k in [(p, k) for p in script["places"] for k in ("look", "light")] + [(s, k) for s in scenes for k in ("visual", "light", "motion_prompt")] + [(script, "look")]:
        x[k] = _calm_sky(x.get(k) or "")


_SLOGANS = r"\bsang\b.*\b(?:terre|sol|race)\b|\b(?:terre|sol|race)\b.*\bsang\b|travail,? famille|travail rend libre|un peuple,? un|espace vital|solution finale|\breich\b|suprématie|grand remplacement"


def _title(system, script, scenes, ctx):
    """Un titre qui rappelle un slogan de haine est refusé, même si le modèle n'y voit qu'une belle formule."""
    said = " ".join(s["narration"] + " ".join(l["text"] for l in s["dialogue"]) for s in scenes)[:900]
    for _ in range(3):
        if not re.search(_SLOGANS, script["title"], re.I):
            return
        script["title"] = llm.ask_json(system, f"Récit : {said}\n\nLe titre « {script['title']} » est refusé : il rappelle un slogan politique. Donne un autre titre de film, 2 à 6 mots, tiré d'un objet, d'un lieu ou d'un geste du récit. Sans les mots « sang », « terre », « sol » ni « race ».", _obj(title=S), check=ctx.check)["title"].strip()
    if re.search(_SLOGANS, script["title"], re.I):
        script["title"] = next((p["name"] for p in script["places"] if p["name"]), "Sans titre")


def _one_speaker(scenes, chars=()):
    """Champ, contrechamp : un plan par personnage qui parle. Les lèvres se synchronisent alors sans confusion, et le montage est celui d'un vrai dialogue."""
    out, name = [], {c["id"]: c["name"] for c in chars}
    for s in scenes:
        runs = []
        for l in s["dialogue"]:
            if runs and runs[-1][0]["who"] == l["who"]:
                runs[-1].append(l)
            else:
                runs.append([l])
        if len(runs) < 2:
            if runs and len(s["characters"]) == 2 and runs[0][0]["who"] in s["characters"]:
                # Deux visages de face : les deux bouches bougeraient. Celui qui écoute est montré de dos, en amorce.
                who = runs[0][0]["who"]
                other = next(c for c in s["characters"] if c != who)
                s["shot"] = "epaule"
                s["visual"] = f"{name.get(who, 'The speaker')} faces the camera and speaks. {name.get(other, 'The listener')} listens, seen only from behind, out of focus in the foreground. Exactly two people. " + _alone(s["visual"], name.get(who, "The speaker"), [name.get(other)])
            elif runs and s["characters"] == [runs[0][0]["who"]]:
                who = runs[0][0]["who"]
                s["shot"] = "gros_plan"
                s["visual"] = _alone(s["visual"], name.get(who, "The speaker"), [n for c, n in name.items() if c != who]).rstrip(". ") + ". Three-quarter view of the face, mouth clearly visible"
            out.append(s)
            continue
        for k, run in enumerate(runs):
            who = run[0]["who"]
            out.append({**s, "id": new_id(), "assets": {}, "narration": s["narration"] if not k else "", "dialogue": run, "characters": [who], "shot": "gros_plan" if k % 2 else "plan_moyen", "camera": "fixe",
                        "sounds": s["sounds"] if not k else [], "transition": s["transition"] if k == len(runs) - 1 else "coupe",
                        "motion_prompt": "the person speaks naturally", "visual": _alone(s["visual"], name.get(who, "The speaker"), [n for c, n in name.items() if c != who]) if not k else f"{name.get(who, 'One single person')} speaks, alone in the frame, face clearly visible, looking just past the camera at someone unseen, in the same room at the same moment"})
    for k, s in enumerate(out):
        s["seed"] = k + 1
    return out


TALK = """« dialogue » : ce que disent les personnages à l'image, phrases courtes et parlées, avec hésitations ou silences (« ... ») quand la situation le veut. Un seul personnage parle à la fois.
Une phrase coupée par l'autre finit par « — ». Le personnage qui parle est dans « characters », visible de face ou de trois quarts. Un plan dialogué a une narration vide : l'image et les voix suffisent.
Si la demande montre des gens qui se parlent, au moins deux plans sur trois sont dialogués, chacun répond à l'autre, la première réplique nomme ce qui les oppose ou les réunit (un héritage, un départ, un secret), et la narration ne commente pas ce qu'on voit déjà.
"""
_CAST = {"homme": ["homme-documentaire", "homme-dynamique", "homme-grave"], "femme": ["femme", "femme-documentaire", "journaliste"], "homme âgé": ["homme-conteur", "homme-grave"],
         "femme âgée": ["femme-conteuse", "femme-grave"], "jeune homme": ["homme-jeune", "homme-dynamique"], "jeune femme": ["femme-jeune", "tiktok"]}


def _gender(kind, look) -> str:
    """Le portrait fait foi : le modèle a donné une voix d'homme à une gardienne de phare."""
    she, he = (re.search(p, look, re.I) for p in (r"\b(?:wom[ae]n|female|girl|lady|mother|daughter|sister)\b", r"\b(?:m[ae]n|male|boy|gentleman|father|son|brother)\b"))
    if bool(she) == bool(he) or bool(she) == ("femme" in kind):
        return kind
    return kind.replace("femme", "homme").replace("âgée", "âgé") if he else {"homme": "femme", "homme âgé": "femme âgée", "jeune homme": "jeune femme"}[kind]


def _quotes(scenes, chars):
    """Paroles citées dans la narration (« Elle murmure : « Qui es-tu ? » ») : le personnage visible les dit lui-même, avec sa voix et ses lèvres."""
    ids = {c["id"] for c in chars}
    for k, s in enumerate(scenes):
        said = re.search(r":\s*«\s*([^»]+?)\s*»\s*$", s["narration"])
        if not said or s["dialogue"] or len(s["characters"]) != 1 or s["characters"][0] not in ids:
            continue
        before = " ".join(sentences(s["narration"][:said.start()])[:-1])      # ce qui précède la réplique passe au plan d'avant ; sans plan d'avant, rien ne change
        if before and (not k or scenes[k - 1]["dialogue"]):
            continue
        if before:
            scenes[k - 1]["narration"] = f"{scenes[k - 1]['narration']} {before}".strip()
        s["dialogue"], s["narration"] = [{"who": s["characters"][0], "text": said[1], "emotion": s["emotion"]}], ""


def cast(kinds, narrator) -> list[str]:
    """Une voix différente par personnage, jamais celle du narrateur tant qu'il en reste."""
    taken, out = {narrator}, []
    for k in kinds:
        same = [v for x in _CAST if ("femme" in x) == ("femme" in k) for v in _CAST[x]]
        v = next((v for v in _CAST.get(k, []) + same if v not in taken), _CAST.get(k, _CAST["homme"])[0])
        taken.add(v)
        out.append(v)
    return out


def _cover(system, intent, scenes, ctx):
    """Chaque exigence de la demande doit se retrouver dans un plan. Celle qui manque est ajoutée à l'image du plan le plus adapté."""
    needs = intent.get("exigences") or []
    if not needs or not scenes:
        return
    ctx.progress(.98, "Vérification des exigences")
    r = llm.ask_json(system, "Plans :\n" + "\n".join(f"{k}. NARRATION : {s['narration']} | IMAGE : {s['visual']}" for k, s in enumerate(scenes)) + "\n\nExigences de la demande :\n"
                     + "\n".join(f"{k}. {x}" for k, x in enumerate(needs)) + """

Pour chaque exigence qui concerne l'image et qu'AUCUN plan ne montre : le numéro du plan le mieux placé pour la montrer et son image réécrite en anglais, qui garde le sujet d'origine.
Ignore ce qui concerne la durée, la voix, la musique, les sons ou le style. Liste vide si tout est montré.""",
                     _obj(missing=_arr(_obj(need=I, index=I, visual=S), hi=len(needs))), temperature=.2, check=ctx.check)
    for m in r["missing"]:
        if 0 <= m["index"] < len(scenes) and 0 <= m["need"] < len(needs) and len(m["visual"].strip()) > 20:
            s, new = scenes[m["index"]], m["visual"].strip()
            key = lambda t: {w[:5] for w in re.findall(r"[a-z]{4,}", t.lower())}
            # Une réécriture qui perd l'action (« The scene takes place in 1920 ») s'ajoute à l'image au lieu de la remplacer.
            s["visual"] = new if len(key(s["visual"]) & key(new)) >= .5 * len(key(s["visual"])) else s["visual"].strip().rstrip(".") + ". " + new
            scenes[m["index"]]["corrected"] = f"Ajouté pour respecter la demande : {needs[m['need']]}"


def _polish(brief, scenes, ctx):
    """Relecture de la langue seule, à voix haute : genres, accords, tournures. Un texte dont les nombres changent reste tel quel."""
    rows = [(x, k, who) for s in scenes for x, k, who in [(s, "narration", "NARRATEUR")] + [(l, "text", "PERSONNAGE") for l in s["dialogue"]] if x[k]]
    for i in range(0, len(rows), 12):
        part = rows[i:i + 12]
        ctx.progress(.8, "Relecture du français")
        r = llm.ask_json("Tu es correcteur et directeur de narration. Ta langue maternelle est le français. Tu relis des textes destinés à être lus à voix haute.",
                         "Voici les paroles d'une vidéo, dans l'ordre :\n" + "\n".join(f"{n}. {who} : {x[k]}" for n, (x, k, who) in enumerate(part)) + f"""

Rends les {len(part)} textes dans le même ordre, sans le nom de celui qui parle. Corrige les genres, les accords et la syntaxe. Reformule ce qui sonne traduit, scolaire ou difficile à dire.
Un personnage garde son langage parlé, ses hésitations (« ... ») et ses phrases coupées (« — »).
Le récit doit s'enchaîner. Garde le sens, les faits, les nombres et à peu près la longueur. Un texte déjà bon reste identique.""",
                         _obj(texts=_arr(S, len(part), len(part))), temperature=.3, check=ctx.check)
        for (x, k, _), new in zip(part, r["texts"]):
            old, new = x[k], re.sub(r"^(?:NARRATEUR|PERSONNAGE)\s*:\s*", "", new.strip())
            if new and re.findall(r"\d+", old) == re.findall(r"\d+", new) and .6 < len(new) / len(old) < 1.6:
                x[k] = new


def _review(system, brief, scenes, src, ctx):
    """Seconde lecture : le modèle cherche anachronismes et affirmations sans appui, plan par plan."""
    size = 10
    for i in range(0, len(scenes), size):
        part = scenes[i:i + size]
        ctx.progress(.82 + .16 * i / len(scenes), "Relecture : cohérence et anachronismes")
        listing = "\n".join(f"{k}. NARRATION : {s['narration']} | IMAGE : {s['visual']}" for k, s in enumerate(part))
        r = llm.ask_json(system, f"""Relis ces plans d'une vidéo sur : « {brief['prompt'][:400]} ».
{'Sources :' + chr(10) + src if src else ''}

{listing}

Signale uniquement les vraies erreurs : anachronisme, fait contredit par les sources, chiffre inventé, espèce ou objet impossible, image sans rapport, mauvaise échelle, action physiquement impossible.
Pour chacune : le numéro du plan, le problème en une phrase, la narration corrigée (français, même longueur), l'image corrigée (anglais) et le mouvement corrigé (« motion », anglais, sans rien ni personne qui ne soit pas dans l'image). Liste vide si tout est juste.""",
                         _obj(errors=_arr(_obj(index=I, problem=S, narration=S, visual=S, motion=S), hi=size)), temperature=.2, check=ctx.check)
        for e in r["errors"]:
            if 0 <= e["index"] < len(part) and e["narration"].strip():
                s = part[e["index"]]
                s["sounds_old"] = e["visual"].strip() not in ("", s["visual"].strip())
                s["narration"], s["visual"] = e["narration"].strip(), e["visual"].strip() or s["visual"]
                s["motion_prompt"] = e.get("motion", "").strip() or s["motion_prompt"]
                s["corrected"] = e["problem"]


def _review_sets(system, brief, chars, places, src, ctx):
    """Décors et personnages sont recopiés dans chaque image : une erreur de traduction ou d'époque s'y répète partout."""
    rows = [x for x in chars + places if not x.get("kept") and x["look"].strip()]
    if not rows:
        return
    r = llm.ask_json(system, f"""Sujet : « {brief['prompt'][:400]} ».
{'Sources :' + chr(10) + src if src else ''}

Descriptions en anglais, recopiées dans chaque image de la vidéo :
{chr(10).join(f"{k}. {x['name']} : {x['look']}" + (f" Lumière : {x['light']}" if x.get('light') else '') for k, x in enumerate(rows))}

Cherche les vraies erreurs : âge d'une personne réelle qui n'est pas celui qu'elle avait au moment des faits, mot français mal traduit (« cratère », le vase grec, n'est pas un trou), objet, vêtement, plante ou bâtiment d'une autre époque ou d'un autre lieu, chose impossible, météo, lune, lumière ou matière que les sources démentent. Si deux sources se contredisent, suis celle qui raconte l'événement lui-même, et ne mets ni brouillard ni lune en cas de doute.
Pour chacune : le numéro et la description entière corrigée, en anglais, et « light », la lumière et la météo corrigées pour un décor (vide pour un personnage). Liste vide si tout est juste.""",
                     _obj(errors=_arr(_obj(index=I, look=S, light=S), hi=len(rows))), temperature=.2, check=ctx.check)
    for e in r["errors"]:
        if 0 <= e["index"] < len(rows) and len(e["look"].strip()) > 15:
            rows[e["index"]]["look"] = e["look"].split(" Lumière :")[0].strip()
            if rows[e["index"]].get("light") and e.get("light", "").strip():
                rows[e["index"]]["light"] = e["light"].strip()


def no_voice(sounds) -> list:
    """Une voix générée comme un bruit ajouterait un inconnu dans la scène."""
    return [x for x in sounds if not re.search(r"\bvoices?\b|whisper|\bspee(?:ch|k)|\bspeaking|\btalking|\bsinging|narrat", x["what"], re.I)]


def motions_for(scenes, brief, check=None) -> list[str]:
    """Mouvement d'après l'image seule : celui de l'ancienne image parlerait de choses qui n'y sont plus."""
    return llm.ask_json(_system(brief), "Voici ce que montrent des plans :\n" + "\n".join(f"{k}. {s['visual']}" for k, s in enumerate(scenes)) + f"""

Pour chacun des {len(scenes)} plans, dans le même ordre : ce qui bouge dans cette image, en anglais, un seul mouvement simple et lent, avec seulement ce qui y est décrit.""",
                        _obj(motions=_arr(S, len(scenes), len(scenes))), temperature=.2, check=check)["motions"]


def sounds_for(scenes, brief, check=None) -> list[dict]:
    """Ambiance et bruits d'après l'image seule, dans l'ordre des plans."""
    out = []
    for i in range(0, len(scenes), 10):
        part = scenes[i:i + 10]
        out += llm.ask_json(_system(brief), "Voici ce que montrent des plans :\n" + "\n".join(f"{k}. {s['visual']} {s['motion_prompt']}" + (f" | NARRATION : {s['narration']}" if s['narration'] else "") for k, s in enumerate(part)) + f"""

Pour chacun des {len(part)} plans, dans le même ordre, d'après l'image et la narration (une tempête dite s'entend). N'ajoute aucune source de bruit qui n'y est pas.
« ambience » : le fond sonore réel du lieu montré ({', '.join(f'{k} = {v}' for k, v in AMBIENCES.items())}). « aucune » si rien ne convient.
« sounds » : les bruits des actions visibles, en anglais, concrets et isolés, avec leur moment dans le plan. Liste vide si rien ne fait de bruit. Jamais de musique ni de voix.""",
                            _obj(shots=_arr(_obj(ambience=_enum(AMBIENCES), sounds=_arr(_obj(what=S, when=_enum(MOMENTS)), hi=3)), len(part), len(part))), temperature=.2, check=check)["shots"]
    return out


def _rounded(x, text, known) -> bool:
    """« Près de 1 500 » est juste quand la source dit 1 496, « plus de 1 400 » aussi."""
    num = lambda n: float(n.replace(",", "."))
    m = re.search(rf"\b(pr[èe]s de|environ|autour de|quelque|presque|à peu près|plus de|moins de)\s+{re.escape(x)}(?![\d,])", text, re.I)
    if not m or num(x) < 20:
        return False
    word = m[1].lower()
    lo, hi = {"plus de": (1, 1.1), "moins de": (.9, 1)}.get(word, (.96, 1.04))
    return any(lo * num(x) <= num(k) <= hi * num(x) for k in known)


def unsupported_numbers(text, sources) -> list[str]:
    """Nombres de la narration absents des sources : contrôle simple, sans IA, donc sans complaisance."""
    clean = lambda t: re.sub(r"(?<=\d)[\s\u00a0\u202f.](?=\d{3})", "", t)
    known = set(re.findall(r"\d+(?:,\d+)?", clean(" ".join(s["text"] for s in sources)).replace(".", ",")))
    spoken = normalize(" ".join(s["text"] for s in sources)).lower() if sources else ""
    out = []
    for x in re.findall(r"\d+(?:,\d+)?", clean(text)):
        if x not in known and normalize(x) not in spoken and not _rounded(x, clean(text), known):
            out.append(f"« {x} » n'apparaît dans aucune source.")
    return out


def queries(brief, ctx) -> list[str]:
    r = llm.ask_json("Tu prépares une recherche documentaire sur Wikipédia.", f"""Demande : « {brief['prompt']} »
Donne 2 à 4 recherches courtes (titres d'articles probables, en français) pour vérifier les faits.""", _obj(queries=_arr(S, 1, 4)), temperature=.2, check=ctx.check)
    return [q for q in r["queries"] if q.strip()][:4]


def rewrite(doc, sc, instruction, ctx) -> dict:
    """Réécrit un seul plan selon une consigne libre."""
    r = llm.ask_json(_system(doc["brief"]), f"""Vidéo : {doc['script']['title']}. Plan actuel :
Narration : {sc['narration']}
Image : {sc['visual']}

Consigne de l'utilisateur : « {instruction} »
Réécris ce plan. Garde ce que la consigne ne demande pas de changer.""", _obj(narration=S, visual=S, motion=S), check=ctx.check)
    return {"narration": r["narration"].strip(), "visual": r["visual"].strip(), "motion_prompt": r["motion"].strip()}
