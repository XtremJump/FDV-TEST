"""Mise en scène : règles de cadrage, de profondeur de champ et de mouvement appliquées après l'écriture.
Le modèle propose, ces règles corrigent : pas de raccord répété, pas de mouvement impossible, pas d'agitation inutile."""
import re

WIDE, CLOSE = {"plan_large", "aerien", "plongee"}, {"gros_plan", "tres_gros_plan", "epaule"}
# Rendu optique attendu, sans jamais nommer de matériel : le générateur d'images le dessinerait.
DEPTH = {"plan_large": "deep focus from foreground to horizon, layered depth", "aerien": "deep focus, atmospheric haze in the distance", "plongee": "deep focus",
         "plan_moyen": "subject sharp, background gently soft", "contre_plongee": "subject sharp against the sky", "subjectif": "natural eye-level perspective",
         "gros_plan": "very shallow depth of field, creamy soft background", "tres_gros_plan": "razor-thin depth of field, fine surface detail", "epaule": "foreground shoulder blurred, subject sharp"}
# Mouvements possibles selon le cadrage, du plus naturel au moins naturel.
MOVES = {"plan_large": ["travelling_avant", "zoom_avant", "pano_droite", "travelling_lateral", "aerien", "fixe", "zoom_arriere", "pano_gauche", "travelling_arriere", "haut", "bas"],
         "aerien": ["aerien", "travelling_avant", "zoom_arriere", "pano_droite", "pano_gauche"],
         "plongee": ["zoom_avant", "aerien", "fixe", "bas"], "contre_plongee": ["haut", "zoom_avant", "fixe", "travelling_avant"],
         "plan_moyen": ["zoom_avant", "travelling_lateral", "epaule", "travelling_avant", "fixe", "orbite", "travelling_arriere", "pano_droite", "pano_gauche", "mise_au_point"],
         "gros_plan": ["zoom_avant", "fixe", "mise_au_point", "epaule", "travelling_lateral"], "tres_gros_plan": ["fixe", "zoom_avant", "mise_au_point"],
         "epaule": ["fixe", "epaule", "zoom_avant", "mise_au_point"], "subjectif": ["epaule", "travelling_avant", "fixe"]}


NATURE = {"tempere": "temperate European landscape, oak and beech trees, damp green grass, dark brown soil", "mediterraneen": "mediterranean landscape, olive trees and dry scrub, pale limestone",
          "continental_froid": "cold continental landscape, birch and fir trees", "montagne": "high mountain landscape, bare rock and alpine meadow", "polaire": "polar landscape, ice and tundra",
          "desert": "desert landscape, sand and bare rock", "savane": "African savanna landscape, dry yellow grass, acacia trees", "tropical": "tropical landscape, lush dense vegetation"}


_OUT = r"\b(outdoors?|outside|exterior|forests?|trees?|woods?land|meadows?|fields?|palisades?|villages?|streets?|hills?|mountains?|rivers?|sea|beach|sky|horizon|landscape|plains|(?:open|grassy|vast|flat|dusty|wide|snowy|green) plain|valley|courtyard)\b"
_IN = r"\b(indoors?|interior|rooms?|kitchen|bedroom|corridor|hallway|cellar|cave|(?:great|dining|entrance|banquet|town) hall|saloon|cabin interior|(?:ship's|first-class|third-class) cabin|inside (?:a|an|the|of)\b.{0,60}?(?:hut|house|hall|room|tent|cabin|building|workshop|cave|ship|liner|vessel|hull|submarine))\b"


def indoors(s, place=None) -> bool:
    """Ce plan est-il en intérieur ? L'image décrite décide : un même décor mêle parfois la forêt, la palissade et le foyer d'une hutte."""
    look = s.get("visual", "")
    out, inn = re.search(_OUT, look, re.I), re.search(_IN, look, re.I)
    if bool(out) != bool(inn):
        return bool(inn)
    return bool((place or {}).get("inside")) and not re.search(_OUT, place.get("look", ""), re.I)


_SEA = r"\b(ocean|open sea|at sea|sea|ships?|liner|steamships?|lifeboats?|icebergs?|underwater|hull|seabed|ship's deck|crashing waves|waves crash\w*|lighthouse)\b"
_SPACE = r"\b(outer space|spacecraft|spaceships?|space station|from orbit|in orbit|galax(?:y|ies)|nebula|lunar surface|surface of (?:mars|the moon))\b"
_LAND = r"\b(forests?|trees?|woods?land|meadows?|fields?|villages?|hills?|mountains?|rivers?|lakes?|beach|shores?|coast|cliffs?|harbou?r|port|docks?|quay|island|lighthouse|rocky|valley|plains|(?:open|grassy|vast|flat|dusty|wide|snowy|green) plain|street)\b"


def zones(s, place, climats) -> list:
    """Climats admis pour ce plan. Sans ce tri, l'image d'un paquebot en haute mer recevait des chênes et de l'herbe."""
    if indoors(s, place):
        return []
    for look in (s.get("visual", ""), (place or {}).get("look", "")):
        if re.search(_SPACE, look, re.I):
            return ["espace"]
        land = re.search(_LAND, look, re.I)
        if re.search(_SEA, look, re.I):
            return ["mer", *climats] if land else ["mer"]
        if land:
            break
    return list(climats)


def at_sea(s, place=None):
    """Ni grillons ni vagues sur le sable en haute mer, ni rumeur de ville dans un phare."""
    where = f"{s.get('visual', '')} {(place or {}).get('look', '')} {(place or {}).get('name', '')}"
    if s.get("ambience") == "ville" and not re.search(r"\b(cit(?:y|ies)|towns?|streets?|traffic|urban|markets?|squares?|avenue|boulevard|downtown|skyline|villes?|rues?|marchés?|places?)\b", where, re.I):
        s["ambience"] = "aucune" if indoors(s, place) else "vent"
    if s.get("ambience") in ("nuit", "ville", "mer") and zones(s, place, ["terre"]) == ["mer"]:
        s["ambience"] = "sousmarin" if re.search(r"\b(underwater|seabed|sunken)\b", s.get("visual", ""), re.I) else "large"


def lamp_is_no_fire(scenes):
    """Une lampe à huile ne crépite pas comme un incendie. Si la tempête a été dite, c'est elle qu'on entend dans la même pièce."""
    storm = any(re.search(r"\btempête|\borage|\bpluie|\baverse", x.get("narration", ""), re.I) for x in scenes)
    for s in scenes:
        if not re.search(r"\b(lamp|lantern|candle|wick)s?\b", s.get("visual", ""), re.I) or re.search(r"\b(fireplace|hearth|campfire|bonfire|blaze|burning (?!lamp|candle|lantern|wick)|stove|fire)\b", s["visual"], re.I):
            continue
        s["sounds"] = [x for x in s.get("sounds") or [] if not re.search(r"crackl|roaring (?:fire|flame)", x["what"], re.I)]
        if s.get("ambience") == "feu":
            s["ambience"] = "pluie" if storm else "aucune"


def direct(scenes, places=()):
    """Corrige cadrages, mouvements et transitions sur place. Renvoie les corrections, en clair."""
    notes, spots = [], {p["id"]: p for p in places}
    lamp_is_no_fire(scenes)
    for i, s in enumerate(scenes):
        prev, before = scenes[i - 1] if i else None, (s["shot"], s["camera"], s["transition"])
        inside = indoors(s, spots.get(s.get("place")))
        at_sea(s, spots.get(s.get("place")))
        if inside and s["shot"] == "aerien":
            s["shot"] = "plan_large"                       # pas de vue aérienne dans une pièce
        if s.get("dialogue") and s["shot"] in WIDE and any(d.get("who") for d in s["dialogue"]):
            s["shot"] = "plan_moyen"                       # on voit les lèvres de celui qui parle
        if not s.get("dialogue") and s["shot"] not in WIDE and not re.search(r"\b(?:look\w*|gaz\w*|star(?:es|ing)|watch\w*|horizon|walk\w*|leav\w*|silhouettes?)\b", s.get("visual", ""), re.I):
            # Un geste de près vu de dos ne montre rien : ni le visage, ni les mains.
            s["visual"] = re.sub(r",?\s*\b(?:(?:seen|viewed|shown|shot|filmed)\s+)?from (?:behind|the back)\b", "", s.get("visual", ""), flags=re.I).strip()
        if prev and s["shot"] == prev["shot"] and (i < 2 or scenes[i - 2]["shot"] == s["shot"] or s.get("place") and s.get("place") == prev.get("place")):
            # Même cadre deux fois au même endroit : le raccord saute aux yeux. On change nettement de taille de plan, mais jamais celui où l'on doit voir parler.
            if s.get("dialogue") and s["shot"] in CLOSE and not prev.get("dialogue"):
                prev["shot"] = "plan_moyen"
            elif s.get("dialogue") and s["shot"] in CLOSE and s.get("characters") == prev.get("characters"):
                s["shot"] = "plan_moyen"
            elif not (s.get("dialogue") and s["shot"] in CLOSE):
                s["shot"] = "plan_moyen" if s["shot"] in WIDE | CLOSE else "gros_plan" if s.get("characters") else "plan_large"
        ok = MOVES.get(s["shot"], MOVES["plan_moyen"])
        if s.get("dialogue"):
            ok = [m for m in ("fixe", "zoom_avant", "epaule") if m in ok or m == "fixe"]
        if inside:
            ok = [m for m in ok if m != "aerien"]
        if s["camera"] not in ok or prev and s["camera"] == prev["camera"] != "fixe":
            s["camera"] = next((m for m in ok if not prev or m != prev["camera"]), ok[0])
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        if nxt and s["transition"] in ("zoom", "cercle", "pixels", "glisse"):
            s["transition"] = "coupe"                      # effets de diaporama : jamais dans un film
        if nxt and s["transition"] != "coupe" and s.get("place") and s.get("place") == nxt.get("place") and s.get("chapter") == nxt.get("chapter"):
            s["transition"] = "coupe"                      # un fondu annonce un changement de lieu ou de temps
        if before != (s["shot"], s["camera"], s["transition"]):
            notes.append(i)
    return notes
