#!/usr/bin/env python3
"""Draw the profile README's SVG panels.

Everything the profile shows is drawn here, so the page has no dependency on
third-party card services (which go down: github-readme-stats has been
returning 503 DEPLOYMENT_PAUSED and github-profile-trophy 402 for months).

    python3 scripts/build_assets.py

Requires the `gh` CLI, authenticated. Writes into assets/, which git ignores:
.github/workflows/wind.yml runs this daily and publishes the result as the
`output` branch, and that is where the README's images point.

Two variants of every panel, light and dark, chosen by the README through
prefers-color-scheme. The panels draw on a TRANSPARENT background on purpose:
a panel carrying its own fill sits as a slab of the wrong colour for half the
readers, which is the whole reason this is themed rather than one dark artwork.

Visual language: a magazine page. Condensed heavy heads, a 4px ink rule opening
each section over 1px hairlines, a serif for reading, ink for everything, and
one green that means only "the day this was drawn". No motion.

Type scale: the canvas is W = 846, the profile column on desktop, so sizes here
are desktop pixels. A phone shows the same file at under half that, so nothing
is set below LABEL.

Calendar note: contributionsCollection returns only PUBLIC contributions
unless "Include private contributions on my profile" is enabled in GitHub
profile settings. That setting is ON as of 2026-07-26 (total went 217 -> 751,
restrictedContributionsCount 533). If it is ever switched off the totals here
drop silently -- restrictedContributionsCount reads 0 rather than flagging a
gap.
"""

from __future__ import annotations

import base64
import html
import json
import re
import subprocess
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime
from functools import cache
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

USER = "KaichenQu"
ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

W = 846
LABEL = 27


class Theme(NamedTuple):
    name: str
    bg_lum: float  # relative luminance of the page behind the panel
    ink: str
    muted: str
    rule: str
    accent: str
    accent_ink: str
    icon_contrast: float
    levels: tuple[str, str, str, str, str]


DARK = Theme(
    name="dark",
    bg_lum=0.006,  # GitHub dark canvas #0d1117
    ink="#EAEBF1",
    muted="#A8A49E",
    rule="#35383D",
    accent="#5EBC7B",
    accent_ink="#0C0D12",
    # 3:1 leaves the near-black brands (Express, Next.js, OpenAI, Kafka) muddy
    # beside the fully saturated marks around them; on white nothing is at risk
    icon_contrast=5.5,
    levels=("#1E2228", "#4A4D53", "#83807A", "#BAB7B1", "#F4F1ED"),
)

LIGHT = Theme(
    name="light",
    bg_lum=1.0,  # GitHub light canvas #ffffff
    ink="#0C0D12",
    muted="#615D57",
    rule="#D0CDC7",
    accent="#007439",
    accent_ink="#FAF8F5",
    icon_contrast=3.0,
    levels=("#EAE8E3", "#BAB7B2", "#7D7A74", "#414248", "#0C0D12"),
)

# class: (CSS declarations with a fallback stack, Google Fonts family, axes)
FACES = {
    "head": (
        "font-family:Head,'Avenir Next Condensed','Arial Narrow',sans-serif;"
        "font-weight:800",
        "Bricolage Grotesque",
        "opsz,wdth,wght@96,75,800",
    ),
    "label": (
        "font-family:Label,system-ui,'Segoe UI',Roboto,Arial,sans-serif;"
        f"font-weight:500;font-size:{LABEL}px",
        "Bricolage Grotesque",
        "opsz,wdth,wght@12,100,500",
    ),
    "text": (
        "font-family:Text,Georgia,serif;font-size:29px",
        "Source Serif 4",
        "opsz,wght@20,400",
    ),
}

SI = "https://cdn.jsdelivr.net/npm/simple-icons@15/icons/{}.svg"
# pinned to a tag: the panels redraw unattended and master renames its files
DEVICON_WORDMARK = (
    "https://cdn.jsdelivr.net/gh/devicons/devicon@v2.17.0/icons/{0}/"
    "{0}-original-wordmark.svg"
)


def esc(s: str) -> str:
    return html.escape(s)


@cache
def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "profile-build"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


@cache
def font_face(cls: str, chars: str) -> str:
    """An @font-face holding only `chars`, inlined.

    An SVG shown through <img> may not load anything, so the face has to travel
    inside the file. Google's text= parameter does the subsetting.
    """
    _, family, axes = FACES[cls]
    css = fetch(
        f"https://fonts.googleapis.com/css2?family={quote(family)}:{axes}"
        f"&text={quote(chars)}"
    ).decode()
    data = fetch(re.search(r"url\((https://[^)]+)\)", css)[1])
    return (
        # without a weight range Safari takes the face for a 400 and smears it bold
        f"@font-face{{font-family:{cls.capitalize()};font-weight:1 999;"
        f"src:url(data:font/ttf;base64,{base64.b64encode(data).decode()})}}"
    )


# ── colour ────────────────────────────────────────────────────────────────────
def _lin(c: float) -> float:
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb: tuple[float, ...]) -> float:
    r, g, b = (_lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: float, b: float) -> float:
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def legible(color: str, bg_lum: float, target: float) -> str:
    """Nudge a brand colour until it clears `target` contrast on the page.

    Lets the STACK table state each tool's real brand colour once instead of
    carrying a hand-tuned variant per theme. Kafka's near-black and
    JavaScript's yellow are each invisible on exactly one of the two
    backgrounds, and hand-maintained per-theme overrides drift.
    """
    h = color.lstrip("#")
    rgb = tuple(float(int(h[i : i + 2], 16)) for i in (0, 2, 4))
    if contrast(luminance(rgb), bg_lum) >= target:
        return color
    darken = bg_lum > 0.5
    for i in range(1, 25):
        f = i / 24
        out = (
            tuple(c * (1 - f) for c in rgb)
            if darken
            else tuple(c + (255 - c) * f for c in rgb)
        )
        if contrast(luminance(out), bg_lum) >= target:
            return "#{:02X}{:02X}{:02X}".format(*(round(c) for c in out))
    return "#000000" if darken else "#FFFFFF"


# ── icon sourcing ─────────────────────────────────────────────────────────────
def icon_paths(slug: str) -> tuple[list[str], float, float]:
    """Return an icon's path `d` strings plus its source viewBox width/height.

    simple-icons is the source (square 24x24, single path) except for AWS,
    which it drops for trademark reasons. devicon's AWS asset is a wide
    wordmark -- hence the caller scales by viewBox rather than assuming 24x24.
    """
    source = DEVICON_WORDMARK if slug == "amazonwebservices" else SI
    svg = fetch(source.format(slug)).decode()
    vb = re.search(r'viewBox="([\d.\s-]+)"', svg)
    _, _, vw, vh = (float(v) for v in vb[1].split())
    return re.findall(r'\sd="([^"]+)"', svg), vw, vh


# (label, simple-icons slug, real brand colour). The colour is the brand's own
# value -- legible() adjusts it per theme, so no entry needs a light/dark
# variant. Icons keep their brand identity on purpose: they are the content,
# and only the type and rules around them are monochrome.
# Within a group the order is measured use, most first: language bytes and
# dependent repositories across the owner's and his team's repos, 2026-12-25.
STACK = [
    (
        "Languages",
        [
            ("Python", "python", "#3776AB"),
            ("TypeScript", "typescript", "#3178C6"),
            ("JavaScript", "javascript", "#F7DF1E"),
            ("Go", "go", "#00ADD8"),
            ("Bash", "gnubash", "#4EAA25"),
            ("Java", "openjdk", "#E76F00"),
        ],
    ),
    (
        "Backend",
        [
            ("FastAPI", "fastapi", "#009688"),
            ("Node.js", "nodedotjs", "#5FA04E"),
            ("Spring Boot", "springboot", "#6DB33F"),
            ("Django", "django", "#092E20"),
            ("Express", "express", "#000000"),
            ("GraphQL", "graphql", "#E10098"),
        ],
    ),
    (
        "Data",
        [
            ("PostgreSQL", "postgresql", "#4169E1"),
            ("Redis", "redis", "#FF4438"),
            ("MySQL", "mysql", "#4479A1"),
            ("MongoDB", "mongodb", "#47A248"),
            ("Kafka", "apachekafka", "#231F20"),
            ("Elasticsearch", "elasticsearch", "#00BFB3"),
        ],
    ),
    (
        "Cloud & infra",
        [
            ("CI/CD", "githubactions", "#2088FF"),
            ("Docker", "docker", "#2496ED"),
            ("AWS", "amazonwebservices", "#FF9900"),
            ("GCP", "googlecloud", "#4285F4"),
            ("Kubernetes", "kubernetes", "#326CE5"),
            ("Terraform", "terraform", "#7B42BC"),
        ],
    ),
    (
        "Frontend",
        [
            ("React", "react", "#61DAFB"),
            ("Tailwind", "tailwindcss", "#06B6D4"),
            ("Vite", "vite", "#646CFF"),
            ("Next.js", "nextdotjs", "#000000"),
            ("Redux", "redux", "#764ABC"),
        ],
    ),
    (
        "AI",
        [
            ("OpenAI", "openai", "#000000"),
            ("Anthropic", "anthropic", "#D97757"),
            ("LangChain", "langchain", "#1C3C3C"),
        ],
    ),
]


# ── shared panel chrome ───────────────────────────────────────────────────────
def text(cls: str, x: float, y: float, s: str, fill: str, more: str = "") -> str:
    return (
        f'<text class="{cls}" x="{x:g}" y="{y:g}" fill="{fill}"{more}>{esc(s)}</text>'
    )


def size(px: float) -> str:
    return f' style="font-size:{px:g}px"'


def fit(width: float) -> str:
    """Pin a head to its natural width, so a wider fallback face cannot spill."""
    return f' textLength="{width:g}" lengthAdjust="spacingAndGlyphs"'


END = ' text-anchor="end"'


def line(y: float, colour: str, weight: int = 1) -> str:
    return f'<rect y="{y:g}" width="{W}" height="{weight}" fill="{colour}"/>'


def heading(t: Theme, title: str, width: float) -> list[str]:
    """The heavy rule with the section's name flush under it."""
    return [line(0, t.ink, 4), text("head", 0, 66, title, t.ink, size(62) + fit(width))]


def write(t: Theme, stem: str, h: float, label: str, parts: list[str]) -> None:
    body = "".join(parts)
    chars = "".join(sorted(set(html.unescape(re.sub(r"<[^>]+>", "", body)))))
    used = [c for c in FACES if f'class="{c}"' in body]
    style = "".join(font_face(c, chars) + f".{c}{{{FACES[c][0]}}}" for c in used)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h:g}" '
        f'viewBox="0 0 {W} {h:g}" role="img" aria-label="{esc(label)}">'
        f"<style>{style}</style>{body}</svg>"
    )
    ET.fromstring(svg)  # published unattended: malformed XML must fail the run
    (ASSETS / f"{stem}-{t.name}.svg").write_text(svg)


# ── contribution calendar ─────────────────────────────────────────────────────
def calendar() -> dict:
    q = """
    query($login:String!) {
      user(login:$login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks { firstDay contributionDays { date contributionCount weekday } }
          }
        }
      }
    }"""
    out = subprocess.run(
        ["gh", "api", "graphql", "-f", f"query={q}", "-F", f"login={USER}"],
        stdout=subprocess.PIPE,  # stderr stays on the workflow log
        text=True,
        check=True,
    ).stdout
    return json.loads(out)["data"]["user"]["contributionsCollection"][
        "contributionCalendar"
    ]


def level_of(count: int, thresholds: list[int]) -> int:
    for i, th in enumerate(thresholds):
        if count <= th:
            return i
    return 4


def longest_streak(days: list[dict]) -> int:
    """Longest run of consecutive days with at least one contribution."""
    longest = run = 0
    for d in days:
        run = run + 1 if d["contributionCount"] > 0 else 0
        longest = max(longest, run)
    return longest


def build_contributions(t: Theme, cal: dict) -> tuple[int, int]:
    weeks = cal["weeks"]
    days = [d for w in weeks for d in w["contributionDays"]]
    total = cal["totalContributions"]

    # Quantiles over every active DAY, not over the distinct counts. Ranking
    # distinct values instead buries the shape of a bursty year: it pushes most
    # days into the dimmest band and strands one alone at the top.
    counts = sorted(d["contributionCount"] for d in days if d["contributionCount"] > 0)
    if counts:
        thresholds = [0] + [
            counts[min(len(counts) - 1, int(len(counts) * f))] for f in (0.4, 0.7, 0.9)
        ]
    else:
        thresholds = [0, 1, 2, 3]

    active = len(counts)
    busiest = max(days, key=lambda d: d["contributionCount"])
    first, last = (date.fromisoformat(days[i]["date"]) for i in (0, -1))

    o = heading(t, "Contribution calendar", 444)
    o.append(
        text("label", W, 64, f"{first:%-d %b %Y} to {last:%-d %b %Y}", t.muted, END)
    )

    peak = date.fromisoformat(busiest["date"])
    for n, (value, name) in enumerate(
        [
            (f"{total:,}", "contributions"),
            (f"{active}", "active days"),
            (f"{longest_streak(days)}d", "longest run"),
            (f"{busiest['contributionCount']:,}", f"peak day, {peak:%-d %b}"),
        ]
    ):
        x = n * W / 4
        o.append(text("head", x, 160, value, t.ink, size(66)))
        o.append(text("label", x, 192, name, t.muted))

    PAD_L, PAD_T, GAP = 66, 272, 3
    STEP = (W - PAD_L + GAP) / len(weeks)
    CELL = STEP - GAP
    o.append(line(218, t.rule))

    for wd, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        o.append(text("label", 0, PAD_T + wd * STEP + CELL - 1, name, t.muted))

    # month ruler: a label on the first week that starts in each month. The window
    # opens mid-month, so its first label can sit on top of the second: drop it.
    months = [f"{date.fromisoformat(w['firstDay']):%b}" for w in weeks]
    starts = [i for i, m in enumerate(months) if i == 0 or m != months[i - 1]]
    if (starts[1] - starts[0]) * STEP < 58:
        starts.pop(0)
    prev = -W
    for i in starts:
        # the newest month shifts left to fit, or waits until it has the room
        x = min(PAD_L + i * STEP, W - 51)
        if i < len(weeks) - 2 and x - prev >= 54:
            o.append(text("label", x, PAD_T - 14, months[i], t.muted))
            prev = x

    for wi, w in enumerate(weeks):
        for d in w["contributionDays"]:
            n = d["contributionCount"]
            fill = t.accent if d is days[-1] else t.levels[level_of(n, thresholds)]
            o.append(
                f'<rect x="{PAD_L + wi * STEP:.1f}" y="{PAD_T + d["weekday"] * STEP:.1f}" '
                f'width="{CELL:.1f}" height="{CELL:.1f}" fill="{fill}"/>'
            )

    # legend, naming the band each tone stands for. A bare Less-to-More ramp
    # says nothing about whether a lit cell means one commit or eighteen.
    ly = PAD_T + 7 * STEP + 44
    o.append(text("label", PAD_L, ly, "Per day", t.muted))
    x = PAD_L + 120
    for n, c in enumerate(t.levels):
        lo, hi = (thresholds[n - 1] + 1 if n else 0), [*thresholds, None][n]
        if hi is not None and lo > hi:
            continue  # two quantiles landed on the same count: the band is empty
        band = f"{lo}+" if hi is None else f"{lo}" if lo == hi else f"{lo}-{hi}"
        o.append(f'<rect x="{x}" y="{ly - 16}" width="16" height="16" fill="{c}"/>')
        o.append(text("label", x + 24, ly, band, t.muted))
        x += 44 + 16 * len(band)
    stamp = f"{last:%-d %b}"
    o.append(text("label", W, ly, stamp, t.muted, END))
    o.append(
        f'<rect x="{W - 30 - 14 * len(stamp)}" y="{ly - 16}" width="16" height="16" '
        f'fill="{t.accent}"/>'
    )

    write(
        t,
        "contributions",
        ly + 16,
        f"GitHub contribution calendar: {total} contributions in the last year",
        o,
    )
    return total, active


# ── hero ──────────────────────────────────────────────────────────────────────
# Every row is a fact stated elsewhere in the profile -- nothing invented to
# fill a grid.
NAME = "Kelson Qu"
TAGLINE = "Ship fast. Scale further. Break nothing."
FACTS = [
    ("Role", "Backend / distributed systems"),
    ("Focus", "Agentic AI, cloud infrastructure"),
    ("Education", "M.S. Computer Science, Northeastern"),
    ("Location", "Fremont, CA (37.55°N 121.99°W)"),
    ("GitHub", f"github.com/{USER}"),
    ("Open to", "SWE / Infra / AI roles"),
]


def build_hero(t: Theme) -> None:
    drawn = datetime.now(UTC)
    ROW, top = 48, 334

    # -7 and + 11 absorb the side bearings, so the letters meet both margins
    o = [
        text("head", -7, 202, NAME, t.ink, size(268) + fit(W + 11)),
        text("text", 0, 298, TAGLINE, t.ink, size(32)),
        # the date window: proves the panel is fresh, and owns the only green
        f'<rect x="{W - 204}" y="266" width="204" height="44" fill="{t.accent}"/>',
        text(
            "label",
            W - 102,
            298,
            f"Drawn {drawn:%-d %b}",
            t.accent_ink,
            ' text-anchor="middle"',
        ),
        line(top, t.ink, 4),
    ]
    for n, (name, value) in enumerate(FACTS):
        y = top + 4 + n * ROW
        if n:
            o.append(line(y, t.rule))
        o.append(text("label", 0, y + 33, name, t.muted))
        o.append(text("text", 208, y + 33, value, t.ink))

    label = f"{NAME}. {TAGLINE} " + " ".join(f"{k}: {v}." for k, v in FACTS)
    write(
        t, "hero", top + 12 + len(FACTS) * ROW, f"{label} Drawn {drawn:%-d %b %Y}.", o
    )


# ── stack ─────────────────────────────────────────────────────────────────────
def build_stack(t: Theme) -> None:
    ICON, LINE, PAD, COLS = 28, 44, 14, 3
    X0, COL = 208, 208
    total = sum(len(i) for _, i in STACK)

    o = heading(t, "Toolchain", 193)
    o.append(text("label", W, 64, f"{total} tools, {len(STACK)} groups", t.muted, END))

    y = 92
    for cat, items in STACK:
        o.append(line(y, t.rule))
        y += PAD
        o.append(text("head", 0, y + 33, cat, t.ink, size(36)))
        for n, (name, slug, brand) in enumerate(items):
            paths, vw, vh = icon_paths(slug)
            # MySQL's mark carries its wordmark, which turns to specks at ICON
            s = (38 if slug == "mysql" else ICON) / max(vw, vh)
            x, mid = X0 + n % COLS * COL, y + n // COLS * LINE + LINE / 2
            o.append(
                f'<g transform="translate({x + (ICON - vw * s) / 2:.1f},'
                f'{mid - vh * s / 2:.1f}) scale({s:.4f})" '
                f'fill="{legible(brand, t.bg_lum, t.icon_contrast)}">'
                + "".join(f'<path d="{d}"/>' for d in paths)
                + "</g>"
            )
            o.append(text("label", x + ICON + 10, mid + 8, name, t.ink))
        y += -(-len(items) // COLS) * LINE + PAD

    label = "Toolchain: " + "; ".join(
        f"{cat} - " + ", ".join(n for n, _, _ in items) for cat, items in STACK
    )
    write(t, "stack", y, label, o)


def main() -> None:
    """Draw every panel in both themes, then report once.

    Reporting lives here rather than in the draw functions so those do not
    have to know they are being called twice.
    """
    ASSETS.mkdir(exist_ok=True)
    themes = (DARK, LIGHT)
    cal = calendar()
    for t in themes:
        build_hero(t)
        build_stack(t)
        total, active = build_contributions(t, cal)

    print(f"assets/  {3 * len(themes)} files, {len(themes)} themes")
    print(
        f"  toolchain      {sum(len(i) for _, i in STACK)} tools / {len(STACK)} groups"
    )
    print(f"  calendar       {total} contributions · {active} active days")


if __name__ == "__main__":
    main()
