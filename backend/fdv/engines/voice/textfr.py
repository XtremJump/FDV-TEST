"""Préparation du français pour la synthèse vocale : découpage en phrases, chiffres, abréviations."""
import re
import unicodedata

from num2words import num2words

_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_ABBR = [(r"\bM\.(?=\s+[A-ZÉÈ])", "Monsieur"), (r"\bMme\b", "Madame"), (r"\bMlle\b", "Mademoiselle"),
         (r"\bDr\b\.?", "Docteur"), (r"\bSte\b\.?(?=[\s-][A-Z])", "Sainte"), (r"\bSt\b\.?(?=[\s-][A-Z])", "Saint"),
         (r"\betc\.", "et cetera"), (r"\bav\.\s*J\.?-?\s*C\.?", "avant Jésus-Christ"),
         (r"\bapr?\.\s*J\.?-?\s*C\.?", "après Jésus-Christ"), (r"\bn°\s*", "numéro ")]
_UNITS = [(r"km/h", "kilomètres heure"), (r"km²", "kilomètres carrés"), (r"m²", "mètres carrés"), (r"m³", "mètres cubes"),
          (r"km", "kilomètres"), (r"cm", "centimètres"), (r"mm", "millimètres"), (r"kg", "kilos"), (r"°C", "degrés"),
          (r"%", "pour cent"), (r"€", "euros"), (r"\$", "dollars"), (r"m", "mètres"), (r"g", "grammes"), (r"t", "tonnes")]


def roman(s: str) -> int:
    t = 0
    for a, b in zip(s, s[1:] + " "):
        v = _ROMAN[a]
        t += -v if b != " " and _ROMAN[b] > v else v
    return t


def _number(m):
    raw = re.sub(r"[\s\u00a0\u202f]", "", m.group(0))
    if "," in raw:
        whole, dec = raw.split(",")
        zeros = len(dec) - len(dec.lstrip("0"))
        tail = " ".join(["zéro"] * zeros + ([num2words(int(dec), lang="fr")] if dec.strip("0") else []))
        return f"{num2words(int(whole), lang='fr')} virgule {tail}"
    return num2words(int(raw), lang="fr")


def normalize(text: str, pronunciations: dict | None = None) -> str:
    """Écrit en toutes lettres ce qu'une voix lit souvent mal."""
    t = unicodedata.normalize("NFC", text).replace("’", "'").replace("…", "...")
    for k, v in (pronunciations or {}).items():
        if k.strip():
            t = re.sub(rf"(?<!\w){re.escape(k)}(?!\w)", lambda _: v, t, flags=re.I)
    t = re.sub(r"[«»“”\"*_#]", "", t)
    for p, r in _ABBR:
        t = re.sub(p, r, t)
    # XIVe siècle, Louis XIV, François Ier
    t = re.sub(r"\b([IVXLCDM]+)(?:e|ème|ᵉ)(?=\s+(?:siècle|millénaire|République|arrondissement|dynastie))",
               lambda m: num2words(roman(m[1]), lang="fr", to="ordinal"), t)
    t = re.sub(r"\bIer(?=\s+(?:siècle|millénaire|arrondissement))", "premier", t)
    t = re.sub(r"(?<=[a-zéèç]\s)Ier\b", "premier", t)
    t = re.sub(r"(?<=[a-zéèç]\s)([IVX]{2,})\b", lambda m: num2words(roman(m[1]), lang="fr"), t)
    t = re.sub(r"\b1er\b", "premier", t)
    t = re.sub(r"\b1(?:ère|re)\b", "première", t)
    t = re.sub(r"\b(\d+)(?:e|ème)\b", lambda m: num2words(int(m[1]), lang="fr", to="ordinal"), t)
    t = re.sub(r"\b(\d{1,2})\s*h\s*(\d{2})\b", r"\1 heures \2", t)
    t = re.sub(r"\b(\d{1,2})\s*h\b", r"\1 heures", t)
    for u, w in _UNITS:
        end = r"(?![\w/²³])" if u[-1].isalpha() else ""
        t = re.sub(rf"(?<=\d)[\s\u00a0\u202f]*{u}{end}", " " + w, t)
    t = re.sub(r"(?<![\w.])\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?(?!\d)|\d+(?:,\d+)?", _number, t)
    return re.sub(r"\s+", " ", t).strip()


def sentences(text: str, limit: int = 260) -> list[str]:
    """Découpe en phrases ; une phrase trop longue est coupée à une virgule, jamais au milieu d'un mot."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    protected = re.sub(r"\b(M|Mme|Dr|St|Ste|av|apr|ap|J|C|etc)\.(?=\s*(?:[A-ZÉ]|J|-))", lambda m: m[1] + "\x00", text)
    parts = re.split(r"(?<=[.!?…])[\s»\"]+(?=[«\"A-ZÉÈÀÇÎÔ0-9—-])", protected)
    out = []
    for p in (x.replace("\x00", ".").strip() for x in parts):
        while len(p) > limit:
            cut = max(p.rfind(c, 40, limit) for c in (",", ";", ":"))
            if cut < 0:
                cut = p.rfind(" ", 40, limit)
            if cut < 0:
                break
            out.append(p[:cut + 1].strip())
            p = p[cut + 1:].strip()
        if p:
            out.append(p)
    return out


def pause_after(sentence: str) -> float:
    s = sentence.rstrip(" »\"")
    if s.endswith(("...", "…")):
        return 0.6
    if s.endswith(("!", "?")):
        return 0.42
    return 0.18 if s.endswith((",", ";", ":")) else 0.36


def _words(t: str) -> list[str]:
    t = normalize(t).lower().replace("-", " ").replace("œ", "oe")
    t = "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")
    return re.findall(r"[a-z]+", t)


# Petits mots dont la confusion s'entend : genre ou nombre faux. Ceux qui se prononcent pareil ont la même valeur.
_SMALL = {w: w for w in "un une le la les du des ce mon ma mes ton ta tes son sa".split()} | {"cet": "cet", "cette": "cet", "ces": "ces", "ses": "ces", "au": "o", "aux": "o"}


def _sound(w: str) -> str:
    """Réduit une forme à ce qui s'entend : pluriels et terminaisons muettes disparaissent."""
    if w in _SMALL:
        return _SMALL[w]
    if len(w) > 3:
        w = re.sub(r"(?:er|ez|ee)$", "e", re.sub(r"(?<=[a-z]{3})ent$", "e", re.sub(r"[sx]$", "", w)))
        w = re.sub(r"(?<=[lru])e$", "", w)          # seul / seule, noir / noire
    return w


def _align(expected: str, heard: str):
    """Distance entre mots, avec les couples (attendu, entendu) qui diffèrent."""
    a, b = [_sound(w) for w in _words(expected)], [_sound(w) for w in _words(heard)]
    rows = [list(range(len(b) + 1))]
    for i, x in enumerate(a, 1):
        r = [i]
        for j, y in enumerate(b, 1):
            r.append(min(rows[-1][j] + 1, r[j - 1] + 1, rows[-1][j - 1] + (x != y)))
        rows.append(r)
    i, j, diff = len(a), len(b), []
    while i and j:
        if rows[i][j] == rows[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            i, j = i - 1, j - 1
            if a[i] != b[j]:
                diff.append((a[i], b[j]))
        elif rows[i][j] == rows[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return rows[-1][-1], len(a), diff[::-1]


def error_rate(expected: str, heard: str) -> float:
    """Taux d'erreur sur les mots, sans tenir compte des accents, des accords inaudibles ni de l'écriture des nombres."""
    n, total, _ = _align(expected, heard)
    return n / total if total else 0.0


def slips(expected: str, heard: str) -> list[tuple[str, str]]:
    """Fautes de genre ou de nombre entendues : « une astéroïde » pour « un astéroïde », « géante » pour « géant »."""
    return [(x, y) for x, y in _align(expected, heard)[2]
            if x in _SMALL and y in _SMALL or x + "e" == y and x[-1] in "tdng" or y + "e" == x and y[-1] in "tdng"]
