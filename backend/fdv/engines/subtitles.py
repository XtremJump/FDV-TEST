"""Sous-titres calés sur la voix : ASS (incrustés) et SRT (fichier à part)."""
import re

from .voice.textfr import normalize

STYLES = {"aucun": "Aucun", "classique": "Classique", "mobile": "Mobile, mot à mot", "impact": "Impact, un mot en couleur"}


def words_of(line, offset):
    """Répartit les mots d'une phrase dans sa durée, au prorata de ce qui est vraiment prononcé (« 1789 » dure plus que « le »)."""
    ws = line["text"].replace("\u00a0", " ").split()
    out = []
    for w in ws:   # la ponctuation double reste collée au mot précédent
        if out and w in ("!", "?", ":", ";", "»"):
            out[-1] += "\u00a0" + w
        elif out and out[-1].endswith("«"):
            out[-1] += "\u00a0" + w
        elif out and re.fullmatch(r"\d{3}\D*", w) and re.search(r"(^|\D)\d{1,3}(\u00a0\d{3})*$", out[-1]):
            out[-1] += "\u00a0" + w   # « 170 000 » est un seul nombre
        else:
            out.append(w)
    cost = [len(normalize(w)) + 1.6 + (2.5 if w[-1] in ",;:" else 0) for w in out]
    t, k, res = line["start"] + offset, (line["end"] - line["start"]) / max(1, sum(cost)), []
    for w, c in zip(out, cost):
        res.append((w, t, t + c * k))
        t += c * k
    return res


def chunks(lines, limit):
    """Groupes de mots lisibles d'un coup d'œil, de longueurs équilibrées : jamais un mot orphelin en fin de phrase."""
    out = []
    size = lambda ws: len(" ".join(x[0] for x in ws))
    for off, line in lines:
        ws = words_of(line, off)
        goal = size(ws) / max(1, -(-size(ws) // limit))
        cur = []
        for i, w in enumerate(ws):
            if cur and size(cur + [w]) > limit:
                out.append(cur)
                cur = []
            cur.append(w)
            rest = size(ws[i + 1:])
            if rest and (size(cur) >= goal * .92 or w[0][-1] in ",;:" and size(cur) > goal * .55) and rest > min(8, limit * .4):
                out.append(cur)
                cur = []
        if cur:
            out.append(cur)
    return out


def _t(s):
    s = max(0, s)
    return f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}"


def _esc(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def _two_lines(t, limit):
    if len(t) <= limit:
        return t
    mid = min((abs(i - len(t) / 2), i) for i, c in enumerate(t) if c == " ")[1] if " " in t else None
    return t[:mid] + "\\N" + t[mid + 1:] if mid else t


def ass(lines, style, w, h, *, title=None, outro=None, total=0.0, high=False) -> str:
    """lines : [(début du plan, phrase)]. title et outro : cartons (texte, début, fin)."""
    tall = h > w
    u = min(w, h) / 1080
    sizes = {"classique": 66 if not tall else 72, "mobile": 112 if tall else 88, "impact": 132 if tall else 104}
    margin = int(h * (.24 if tall else .075))
    side = int(w * .07)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: classique,Poppins SemiBold,{sizes['classique'] * u:.0f},&H00FFFFFF,&H00FFFFFF,&H64000000,&H96000000,0,0,0,0,100,100,0,0,1,{2.6 * u:.1f},{1.6 * u:.1f},2,{side},{side},{margin},1
Style: mobile,Poppins ExtraBold,{sizes['mobile'] * u:.0f},&H00FFFFFF,&H00FFFFFF,&H00101010,&H78000000,0,0,0,0,100,100,0,0,1,{5.5 * u:.1f},{2 * u:.1f},2,{side},{side},{margin},1
Style: impact,Anton,{sizes['impact'] * u:.0f},&H00FFFFFF,&H00FFFFFF,&H00101010,&H78000000,0,0,0,0,100,100,1,0,1,{6 * u:.1f},{2 * u:.1f},2,{side},{side},{margin},1
Style: titre,Poppins ExtraBold,{(132 if tall else 136) * u:.0f},&H00FFFFFF,&H00FFFFFF,&H50000000,&H78000000,0,0,0,0,100,100,-0.5,0,1,{1.5 * u:.1f},{4 * u:.1f},5,{side},{side},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for card in (title, outro):
        if card and card[0]:
            up = f"{{\\an8}}" if high and card is title else ""
            ev.append(f"Dialogue: 2,{_t(card[1])},{_t(card[2])},titre,,0,0,{int(h * .13) if up else 0},,{up}{{\\fad(500,600)}}{_esc(card[0])}")
    if style in ("classique", "mobile", "impact"):
        limit = {"classique": 76 if not tall else 52, "mobile": 20, "impact": 15}[style]
        cs = chunks(lines, limit)
        for i, c in enumerate(cs):
            a, b = c[0][1], c[-1][2]
            nxt = cs[i + 1][0][1] if i + 1 < len(cs) else total or b + 1
            b = min(b + .25, nxt) if nxt > b else b
            if style == "classique":
                ev.append(f"Dialogue: 0,{_t(a)},{_t(b)},classique,,0,0,0,,{_two_lines(_esc(' '.join(x[0] for x in c)), limit // 2 + 4)}")
                continue
            colour = "&H37C8FF&" if style == "mobile" else "&H3BFFD2&"
            for k, (_, s, _e) in enumerate(c):
                end = c[k + 1][1] if k + 1 < len(c) else b
                txt = " ".join((f"{{\\c{colour}}}{_esc(x[0])}{{\\r}}" if j == k else _esc(x[0])) for j, x in enumerate(c))
                txt = txt.upper().replace("\\C&H", "\\c&H").replace("\\R}", "\\r}") if style == "impact" else txt
                ev.append(f"Dialogue: 0,{_t(max(s, 0))},{_t(end)},{style},,0,0,0,,{txt}")
    return head + "\n".join(ev) + "\n"


def srt(lines) -> str:
    f = lambda s: f"{int(s // 3600):02d}:{int(s % 3600 // 60):02d}:{int(s % 60):02d},{int(s * 1000 % 1000):03d}"
    out = []
    for i, c in enumerate(chunks(lines, 76), 1):
        out.append(f"{i}\n{f(c[0][1])} --> {f(c[-1][2])}\n{' '.join(x[0] for x in c)}\n")
    return "\n".join(out)
