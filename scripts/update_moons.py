"""Redraws the moon calendar in the profile README from real GitHub contributions.

Runs once a day from .github/workflows/moons.yml. Needs only Python's standard library.

    python3 scripts/update_moons.py                     fetch from GitHub (needs GITHUB_TOKEN)
    python3 scripts/update_moons.py --data days.json    draw from a saved file instead

What it changes:
    assets/moons-dark.svg, assets/moons-light.svg            the calendar
    assets/card-moons-dark.svg, assets/card-moons-light.svg  the same on its own background
    README.md                                       the contribution total, and the header
    assets/header-moonlit.svg                       only on nights when a full moon is in Ophiuchus

Star positions in the header come from d3-celestial (BSD-3-Clause).
Lettering: Cormorant Upright and EB Garamond (SIL Open Font License).
"""
import json
import math
import os
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
README = ROOT / "README.md"
GLYPHS = json.loads((Path(__file__).parent / "glyphs.json").read_text())
WIB = timezone(timedelta(hours=7))
ROWS = 13

# Evenings when a practically full moon (97% or more) stands inside Ophiuchus, seen from
# Indonesia. Worked out in advance with PyEphem. On these dates the header turns moonlit.
MOONLIT = """
2027-06-18 2028-06-07 2029-05-28 2030-05-18 2030-06-15 2031-06-05 2031-07-03 2032-05-25
2032-05-26 2032-06-22 2033-05-15 2033-06-12 2034-06-02 2034-06-30 2035-05-23 2035-06-19
2036-06-08 2037-05-29 2037-06-26 2038-05-19 2038-06-16 2039-06-06 2040-05-27 2040-06-23
2041-05-17 2041-06-13 2041-06-14 2042-06-04 2043-05-25 2043-06-21 2044-06-10 2045-05-31
2046-05-21
""".split()

COLORS = {
    "dark": dict(page="#0d1117", zero="#3B4A6B", dim="#1C2438", earth="#33477A", lit="#EEF2FB", text="#B4C1DC", strong="#EEF2FB"),
    "light": dict(page="#ffffff", zero="#B3C0DA", dim="#E6EBF5", earth="#C9D4EA", lit="#1B3473", text="#4A6196", strong="#14275A"),
}
MONTHS = "January February March April May June July August September October November December".split()


# ---------- the Moon ----------

# Largest terms of the Moon's longitude (Meeus, Astronomical Algorithms, chapter 47):
# D, M, M', F, coefficient in millionths of a degree
LONGITUDE = [
    (0, 0, 1, 0, 6288774), (2, 0, -1, 0, 1274027), (2, 0, 0, 0, 658314), (0, 0, 2, 0, 213618),
    (0, 1, 0, 0, -185116), (0, 0, 0, 2, -114332), (2, 0, -2, 0, 58793), (2, -1, -1, 0, 57066),
    (2, 0, 1, 0, 53322), (2, -1, 0, 0, 45758), (0, 1, -1, 0, -40923), (1, 0, 0, 0, -34720),
    (0, 1, 1, 0, -30383), (2, 0, 0, -2, 15327), (0, 0, 1, 2, -12528), (0, 0, 1, -2, 10980),
    (4, 0, -1, 0, 10675), (0, 0, 3, 0, 10034), (4, 0, -2, 0, 8548), (2, 1, -1, 0, -7888),
    (2, 1, 0, 0, -6766), (1, 0, -1, 0, -5163), (1, 1, 0, 0, 4987), (2, -1, 1, 0, 4036),
    (2, 0, 2, 0, 3994), (4, 0, 0, 0, 3861), (2, 0, -3, 0, 3665),
]


def elongation(moment):
    """Angle from Sun to Moon in degrees: 0 new, 90 first quarter, 180 full, 270 last quarter."""
    days = (moment - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400
    t = (days + 69 / 86400) / 36525
    sun_mean = 280.46646 + 36000.76983 * t
    m = math.radians(357.52911 + 35999.05029 * t)
    sun = sun_mean + (1.914602 - 0.004817 * t) * math.sin(m) + 0.019993 * math.sin(2 * m) + 0.000289 * math.sin(3 * m)
    sun -= 0.00569
    moon_mean = 218.3164477 + 481267.88123421 * t - 0.0015786 * t * t
    d = math.radians(297.8501921 + 445267.1114034 * t - 0.0018819 * t * t)
    mp = math.radians(134.9633964 + 477198.8675055 * t + 0.0087414 * t * t)
    f = math.radians(93.2720950 + 483202.0175233 * t - 0.0036539 * t * t)
    e = 1 - 0.002516 * t
    moon = moon_mean + sum(
        c * e ** abs(b) * math.sin(a * d + b * m + g * mp + h * f) for a, b, g, h, c in LONGITUDE
    ) / 1e6
    return (moon - sun) % 360


def new_moons(until, count):
    """Local dates of the last `count` new moons up to `until`, plus the one after them."""
    moment = datetime(until.year, until.month, until.day, 23, 59, tzinfo=WIB)
    found = []
    step = timedelta(hours=6)
    t = moment - timedelta(days=29.6 * (count + 1))
    before = elongation(t)
    while len(found) == 0 or found[-1] <= until:
        after = elongation(t + step)
        if before > 300 and after < 60:
            low, high = t, t + step
            for _ in range(30):
                middle = low + (high - low) / 2
                if elongation(middle) > 180:
                    low = middle
                else:
                    high = middle
            found.append(high.astimezone(WIB).date())
        t, before = t + step, after
    return found[-(count + 1):]


# ---------- drawing ----------

def num(value):
    return f"{value:.2f}".rstrip("0").rstrip(".")


class Text:
    """Sets text in EB Garamond from saved outlines, so no font has to load."""

    def __init__(self):
        self.used = set()

    def width(self, string, size):
        k = size * GLYPHS["scale"] / GLYPHS["upem"]
        total = sum(GLYPHS["advance"][c] for c in string)
        total += sum(GLYPHS["kern"].get(a + b, 0) for a, b in zip(string, string[1:]))
        return total * k

    def put(self, string, x, y, size, fill, anchor="start"):
        k = size * GLYPHS["scale"] / GLYPHS["upem"]
        x -= {"start": 0, "middle": 0.5, "end": 1}[anchor] * self.width(string, size)
        parts, pen = [], 0
        for i, c in enumerate(string):
            if i:
                pen += GLYPHS["kern"].get(string[i - 1] + c, 0)
            if c != " ":
                self.used.add(c)
                parts.append(f'<use href="#c{ord(c)}" x="{num(pen)}"/>')
            pen += GLYPHS["advance"][c]
        return f'<g transform="translate({num(x)} {num(y)}) scale({k:.5f})" fill="{fill}">{"".join(parts)}</g>'

    def defs(self):
        shapes = "".join(f'<path id="c{ord(c)}" d="{GLYPHS["path"][c]}"/>' for c in sorted(self.used))
        return f"<defs>{shapes}</defs>"


def lit_part(x, y, r, angle):
    """Outline of the sunlit part of a moon of radius r."""
    waxing = angle < 180
    inner = abs(math.cos(math.radians(angle))) * r
    crescent = angle < 90 or angle > 270
    first = 1 if waxing else 0
    second = (0 if waxing else 1) if crescent else (1 if waxing else 0)
    top, bottom, r_ = num(y - r), num(y + r), num(r)
    return (f"M{num(x)} {top}A{r_} {r_} 0 0 {first} {num(x)} {bottom}"
            f"A{num(inner)} {r_} 0 0 {second} {num(x)} {top}Z")


def calendar(days, today, mode):
    """The calendar twice: bare for the page itself, and as a card with its own background."""
    c, text = COLORS[mode], Text()
    left, step, row, top, width = 74, 23.3, 25.5, 44, 846
    height = top + ROWS * row + 10
    starts = new_moons(today, ROWS)
    peak = max(max(days.values(), default=1), 1)
    first_day = min(days) if days else today
    center = lambda k: left + step * (k + 0.5)

    unseen, dark, lit = [], [], []  # days without contributions, drawn in one go
    body = [
        text.put("new moon", center(0) - 6, 20, 15.5, c["text"]),
        text.put("full moon", center(14.6), 20, 15.5, c["text"], "middle"),
        text.put("new moon", center(29) + 6, 20, 15.5, c["text"], "end"),
    ]
    for i in range(ROWS):
        y = top + row * (i + 0.5)
        start, total = starts[i], 0
        body.append(text.put(f"{start.day} {MONTHS[start.month - 1][:3]}", 0, y + 5, 15.5, c["text"]))
        for k in range((starts[i + 1] - start).days):
            day, x = start + timedelta(k), center(k)
            if day < first_day or day > today:
                unseen.append(f"M{num(x)} {num(y)}h0")
                continue
            count = days.get(day, 0)
            total += count
            angle = elongation(datetime(day.year, day.month, day.day, 21, tzinfo=WIB))
            if not count:
                dark.append(f"M{num(x)} {num(y)}h0")
                lit.append(lit_part(x, y, 3.1, angle))
                continue
            r = 4 + 7.6 * math.sqrt(count / peak)
            body.append(f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(r)}" fill="{c["earth"]}"/>'
                        f'<path d="{lit_part(x, y, r, angle)}" fill="{c["lit"]}"/>'
                        f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(r)}" fill="none" '
                        f'stroke="{c["lit"]}" stroke-width=".9" stroke-opacity=".75"/>')
        body.append(text.put(str(total), width - 2, y + 5, 17 if total else 15.5,
                             c["strong"] if total else c["text"], "end"))
    empty = (f'<g fill="none" stroke-linecap="round"><path d="{"".join(unseen)}" stroke="{c["zero"]}" stroke-width="2"/>'
             f'<path d="{"".join(dark)}" stroke="{c["dim"]}" stroke-width="6.2"/></g>'
             f'<path d="{"".join(lit)}" fill="{c["zero"]}"/>')
    drawing = text.defs() + empty + "".join(body)

    def frame(w, h, inner):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {num(w)} {num(h)}" width="{num(w)}" '
                f'height="{num(h)}" role="img" aria-label="Contributions in the last 13 lunar months">{inner}</svg>\n')

    card = (f'<rect width="{width + 64}" height="{num(height + 52)}" rx="7" fill="{c["page"]}"/>'
            f'<g transform="translate(32 28)">{drawing}</g>')
    return frame(width, height, drawing), frame(width + 64, height + 52, card)


# ---------- data ----------

def fetch(login, token):
    query = ("query($login:String!){user(login:$login){contributionsCollection{contributionCalendar"
             "{totalContributions weeks{contributionDays{date contributionCount}}}}}}")
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": {"login": login}}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": login},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def read_calendar(answer):
    if answer.get("errors") or not (answer.get("data") or {}).get("user"):
        sys.exit(f"GitHub gave no calendar: {answer.get('errors') or answer}")
    found = answer["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    days = {date.fromisoformat(d["date"]): d["contributionCount"]
            for week in found["weeks"] for d in week["contributionDays"]}
    if not days:
        sys.exit("GitHub gave an empty calendar")
    return days, found["totalContributions"]


# ---------- README ----------

def between(text, name, new):
    pattern = re.compile(rf"(<!-- {name} -->).*?(<!-- /{name} -->)", re.S)
    if not pattern.search(text):
        sys.exit(f"README.md has lost its <!-- {name} --> markers")
    return pattern.sub(lambda m: m.group(1) + new + m.group(2), text)


def header(today):
    """The moonlit header on its nights, the usual pair on every other day."""
    moonlit = today.isoformat() in MOONLIT
    if moonlit:
        text = Text()
        line = text.put(f"full moon, {today.day} {MONTHS[today.month - 1]} {today.year}",
                        810, float(GLYPHS["date_y"]), 14.5, "#FFFFFF", "end")
        file = ASSETS / "header-moonlit.svg"
        svg = re.sub(r'<g id="date">.*?</g><!--/date-->',
                     lambda _: f'<g id="date">{text.defs()}{line}</g><!--/date-->', file.read_text(), flags=re.S)
        file.write_text(svg)
    dark, light = ("moonlit", "moonlit") if moonlit else ("dark", "light")
    return (f'\n<p><picture>\n  <source media="(prefers-color-scheme: dark)" srcset="assets/header-{dark}.svg">\n'
            f'  <img src="assets/header-{light}.svg" width="100%" alt="Regina Sasikirana, between the stars of '
            f'ophiuchus. Regina means queen, Sasikirana means moonlight.">\n</picture></p>\n')


def main():
    args = sys.argv[1:]
    if "--data" in args:
        answer = json.loads(Path(args[args.index("--data") + 1]).read_text())
    else:
        token = os.environ.get("GITHUB_TOKEN") or sys.exit("GITHUB_TOKEN is not set")
        answer = fetch(os.environ.get("GITHUB_REPOSITORY_OWNER", "ReginaKirana"), token)
    today = datetime.now(WIB).date()
    if "--today" in args:
        today = date.fromisoformat(args[args.index("--today") + 1])

    days, total = read_calendar(answer)
    for mode in COLORS:
        bare, card = calendar(days, today, mode)
        (ASSETS / f"moons-{mode}.svg").write_text(bare)
        (ASSETS / f"card-moons-{mode}.svg").write_text(card)
    readme = README.read_text()
    readme = between(readme, "total", f"{total:,}")
    readme = between(readme, "header", header(today))
    README.write_text(readme)
    print(f"{today}: {total} contributions, header {'moonlit' if today.isoformat() in MOONLIT else 'usual'}")


if __name__ == "__main__":
    main()
