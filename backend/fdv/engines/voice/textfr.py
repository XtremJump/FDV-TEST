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


def error_rate(expected: str, heard: str) -> float:
    """Taux d'erreur sur les mots, sans tenir compte des accents ni de l'écriture des nombres."""
    a, b = _words(expected), _words(heard)
    if not a:
        return 0.0
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            # Les accords inaudibles (percute / percutent, kilomètre / kilomètres) ne sont pas des erreurs de voix.
            same = x == y or (len(x) > 3 and x.rstrip("sxent") == y.rstrip("sxent"))
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (not same))
    return row[-1] / len(a)
