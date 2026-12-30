"""Comprendre la demande. D'abord ce qui est dit noir sur blanc (durée, format, voix…), par des règles : le résultat est certain et immédiat.
Ensuite l'interprétation (époque, lieu, météo, exigences, erreurs à éviter), par le modèle de langage, une fois les sources lues."""
import re
import unicodedata

from . import llm

_NUM = {"une": 1, "un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "dix": 10, "douze": 12, "quinze": 15, "vingt": 20, "trente": 30,
        "quarante-cinq": 45, "soixante": 60}
_N = r"(\d+(?:[.,]\d+)?|" + "|".join(sorted(_NUM, key=len, reverse=True)) + r")"
_WORK = r"(?:videos?|documentaires?|films?|reportages?|clips?|shorts?|reels?|tiktoks?|histoires?|publicites?|pubs?|court-metrages?|narration|duree|dure|durer|durera)"
_SPACE = r"\b(espace|planetes?|etoiles?|galaxies?|trous? noirs?|astronom\w+|jupiter|saturne|mars|venus|neptune|uranus|pluton|lune|soleil|cosmos|univers|nebuleuses?|comete|supernova|astronautes?)\b"
_PAST = (r"\b(histoire de|historique|antique|antiquite|medieval\w*|moyen age|moyen-age|empire|empereur|roi|reine|guerre|revolution|napoleon|rome|romain\w*|egypt\w*|viking\w*|gaulois\w*|"
         r"dinosaures?|prehist\w*|cretace|jurassique|siecle|renaissance|chevaliers?|pharaons?|titanic|disparition des)\b")
_ANIMAL = r"\b(animal|animaux|animalier|faune|lions?|loups?|requins?|baleines?|oiseaux|insectes?|ours|savane|tigres?|elephants?|aigles?|dauphins?)\b"
_SCI = r"\b(scien\w+|physique|chimie|biologie|cerveau|adn|atome\w*|virus|volcans?|climat|quantique|gravite|corps humain|cellules?)\b"
_MYST = r"\b(mystere\w*|mysterieu\w+|enigme\w*|inexplique\w*|paranormal\w*|legende|triangle des bermudes|affaire criminelle|true crime)\b"


def plain(t):
    t = unicodedata.normalize("NFD", t.lower().replace("’", "'").replace("œ", "oe"))
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _value(x):
    return _NUM[x] if x in _NUM else float(x.replace(",", "."))


def seconds(t):
    """Durée demandée, seulement quand elle qualifie la vidéo : « les 10 secondes après l'impact » n'est pas une consigne."""
    for lead in (_WORK + r"[^.!?\n]{0,60}?\b(?:de|d'|en|fait|environ|:)\s*(?:environ\s+)?", r"\b(?:duree|dure|durer|durera)\s*(?:totale\s*)?(?::|=|de|d')?\s*(?:environ\s+)?"):
        m = re.search(lead + _N + r"[\s-]*(heures?|h|minutes?|min|mn|m|secondes?|sec|s)\b(?:\s*(?:et\s+)?(\d{1,2}|demie)(?:\s*(?:secondes?|sec|s))?\b)?", t)
        if m:
            n, u, more = _value(m[1]), m[2][0], m[3]
            total = n * {"h": 3600, "m": 60, "s": 1}[u]
            if more and u == "m":
                total += 30 if more == "demie" else int(more)
            if 5 <= total <= 3600:
                return round(total)
    m = re.match(r"\s*" + _N + r"\s*(minutes?|min|secondes?|s)\b", t)
    return round(_value(m[1]) * (60 if m[2][0] == "m" else 1)) if m and 5 <= _value(m[1]) * (60 if m[2][0] == "m" else 1) <= 3600 else None


def _kind(t):
    has = lambda p: re.search(p, t)
    if has(r"\bpublicite|\bpub\b|\bspot\b"):
        return "publicite"
    if has(r"\bcourts?[- ]metrages?"):
        return "court-metrage"
    if has(_MYST):
        return "mystere"
    if has(r"\b(horreur|effrayant\w*|qui fait peur|terrifiant\w*)\b"):
        return "horreur"
    if has(r"\breportage\b"):
        return "reportage"
    if has(r"\b(actualites?|journal televise|flash info|\binfos?\b)\b"):
        return "actualite"
    if has(_SPACE) and not has(r"\b(espace de|soleil couchant|coucher de soleil)\b"):
        return "espace"
    if has(r"\bdocumentaires?\b") or has(r"\b(raconte|explique)\b"):
        for p, k in ((_PAST, "documentaire-histoire"), (_ANIMAL, "documentaire-animalier"), (_SCI, "documentaire-science")):
            if has(p):
                return k
        return "documentaire-histoire" if has(r"\bdocumentaires?\b") else None
    return "film" if has(r"\bfilm\b|cinematographique") and not has(r"\bscenes cinematographiques\b") else None


def explicit(prompt: str) -> dict:
    """Réglages que la demande impose clairement : {clé du brief: valeur}. Rien n'est deviné."""
    t = plain(prompt)
    out = {}
    has = lambda p: re.search(p, t)
    if d := seconds(t):
        out["duration"] = d
    if has(r"\b(histoire inventee|inventee?s?|invente (?:une|moi)|imagine (?:une|moi)|imaginaire|fictive?|fiction)\b") and not has(r"\bscience[- ]fiction\b|\bpas (?:une )?(?:fiction|invente)|\brien d'invente|\bn'invente"):
        out["truth"] = "invente"
    elif has(r"\b(histoire vraie|histoires vraies|faits? reels?|vraie histoire|vraies histoires|vrais faits|100 ?% vrai|que du vrai|actualites?|n'invente rien)\b"):
        out["truth"] = "vrai"
    if has(r"\b(carre|1:1)\b"):
        out["format"] = "1:1"
    elif has(r"\b(21:9|cinemascope)\b"):
        out["format"] = "21:9"
    elif has(r"\b(tiktok|shorts?|reels?|vertical\w*|9:16)\b"):
        out["format"] = "9:16"
    elif has(r"\b(youtube|horizontal\w*|16:9|paysage 16)\b"):
        out["format"] = "16:9"
    if k := _kind(t):
        out["type"] = k
    who = r"(?:voix|narrat\w+|narre\w*|raconte\w*|commentaire|lu\w*)"
    man = has(who + r"[^.\n]{0,45}\b(masculin\w*|homme|d'homme|mec)\b") or has(r"\b(narrateur|conteur)\b")
    woman = has(who + r"[^.\n]{0,45}\b(feminin\w*|femme|de femme)\b") or has(r"\b(narratrice|conteuse)\b")
    kind = out.get("type", "")
    if bool(man) != bool(woman):
        deep, young = has(r"\bvoix[^.\n]{0,30}\b(grave|profonde)\b"), has(r"\bvoix[^.\n]{0,30}\bjeune\b")
        if man:
            out["voice"] = "homme-grave" if deep else "homme-jeune" if young else "homme-mystere" if kind in ("mystere", "horreur") else "homme-documentaire"
        else:
            out["voice"] = "femme-grave" if deep else "femme-jeune" if young else "journaliste" if kind == "actualite" else "femme-documentaire"
    for p, s in ((r"\b(photo-?realis\w+|ultra-?realis\w+|hyper-?realis\w+|realiste)\b", "photorealiste"), (r"\bnoir et blanc\b", "noir-blanc"), (r"\b(dessin anime|animation 3d|pixar)\b", "animation"),
                 (r"\b(bande dessinee|\bbd\b)", "bd"), (r"\bpeinture\b", "peinture"), (r"\b(images? d'archives?|archives?)\b", "archive")):
        if has(p):
            out["style"] = s
            break
    if has(r"\bsans (?:aucune )?musique\b"):
        out["music"] = "aucune"
    if has(r"\bsans (?:aucun )?sous[- ]titres?\b"):
        out["subtitles"] = "aucun"
    return out


FIELDS = {"sujet": "Sujet", "epoque": "Époque", "lieu": "Lieu", "environnement": "Environnement", "personnages": "Personnages", "vetements": "Vêtements", "objets": "Objets", "meteo": "Météo",
          "eclairage": "Éclairage", "ambiance": "Ambiance", "emotions": "Émotions", "mouvements": "Mouvements", "camera": "Caméra"}


def analyse(brief, src, ctx) -> dict:
    """Fiche d'interprétation, montrée à l'utilisateur et suivie par l'écriture, les images et le contrôle."""
    from .controle import CLIMATES
    from .script import S, TYPES, _arr, _enum, _obj
    r = llm.ask_json("Tu es premier assistant réalisateur et documentaliste. Tu dépouilles une demande de vidéo avec précision, sans la déformer.", f"""Demande :
« {brief['prompt']} »
Type : {TYPES.get(brief['type'], ('',))[0]}. Durée : {brief['duration']} secondes.
{'Sources :' + chr(10) + src if src else ''}

Remplis la fiche en français, en quelques mots par champ. Ce que la demande ne dit pas, choisis-le de façon cohérente avec l'époque, le lieu et les connaissances scientifiques. Si aucun pays n'est dit ni évident, l'histoire se passe en France, avec des maisons, des objets et des prénoms de là-bas.
« exigences » : chaque chose expressément demandée qui doit se voir ou s'entendre, une par ligne, sans rien ajouter.
« erreurs_a_eviter » : 4 à 8 erreurs visuelles précises et probables pour CE sujet (anachronisme, espèce d'une autre époque, mauvaise échelle, phénomène impossible), en anglais, sous forme de groupes nominaux courts.
« tenues » : en anglais, 40 mots au plus, ce que portent les gens ordinaires de cette époque et de ce lieu : hommes, femmes, enfants, combattants s'il y en a. Coupe, matière, couleurs, coiffure, chaussures, seulement des vêtements attestés, décrits par ce qu'on voit. Vide s'il n'y a personne.
« climats » : le ou les climats où se passent les extérieurs, le principal d'abord (le nord de la Gaule est « tempere »). Un seul si le lieu est unique. Liste vide si tout est en intérieur.
« choix » : si un mot de la demande a plusieurs sens, le sens retenu. Liste vide sinon.""",
                     _obj(**{k: S for k in FIELDS}, tenues=S, exigences=_arr(S, hi=12), erreurs_a_eviter=_arr(S, hi=8), choix=_arr(S, hi=4), climats=_arr(_enum(CLIMATES), hi=3)), temperature=.2, check=ctx.check)
    return {k: v.strip() if isinstance(v, str) else [x.strip() for x in v if x.strip()] for k, v in r.items()}


def brief_text(intent) -> str:
    """La fiche telle qu'elle est donnée au scénariste."""
    if not intent:
        return ""
    t = "\n".join(f"{n} : {intent[k]}" for k, n in FIELDS.items() if intent.get(k))
    if intent.get("exigences"):
        t += "\nÀ montrer ou à faire entendre absolument : " + " ; ".join(intent["exigences"])
    if intent.get("erreurs_a_eviter"):
        t += "\nErreurs interdites : " + " ; ".join(intent["erreurs_a_eviter"])
    return t
