#!/usr/bin/env python3
"""
Build the square-built profile art: every panel is drawn from cells, the way a
contribution graph is. Red on near-black, designed for GitHub's dark mode.

Panels written to the repo root:
  square-hero.svg       dot-matrix portrait + name, from source-prepped.png
  square-gitlog.svg     real `git log --graph` of his public repos
  square-stack.svg      tech stack as monogram cells
  square-stats.svg      monthly contributions as stacked cells + real numbers
  square-projects.svg   repo cards, one line each from the repo's own data

Data:
  data/contributions.json   written daily by fetch_contributions.py
  GitHub REST API           repos + commits (GITHUB_TOKEN used when present)

Usage:
  python scripts/build_square_profile.py [--user NAME] [--outdir DIR]
"""
import argparse
import datetime
import json
import os
import sys
import urllib.error
import urllib.request

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# ---------------------------------------------------------------- palette
BG = "#0a0a0b"          # panel background
BG2 = "#101013"         # card fill
STROKE = "#26262b"      # hairlines
RED = "#ff3b3b"         # primary
RED_MID = "#c22a2a"
RED_DIM = "#6e1616"
RED_FAINT = "#2a0d0d"
INK = "#e9e9ec"
MUT = "#8b8b93"
MONO = ("ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,"
        "'Liberation Mono',monospace")

W = 680                 # every panel is the same width (fits a laptop README column)


def esc(t):
    return (str(t).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def svg_open(h, extra=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" '
            f'viewBox="0 0 {W} {h}" role="img" font-family="{MONO}">'
            f'<rect width="{W}" height="{h}" fill="{BG}"/>'
            f'<rect x="0.5" y="0.5" width="{W-1}" height="{h-1}" fill="none" '
            f'stroke="{STROKE}"/>' + extra)


MOTION = """
@keyframes row { from{opacity:0;transform:translateY(6px)} to{opacity:1;transform:none} }
@keyframes cell { from{opacity:0;transform:scale(.4)} to{opacity:1;transform:scale(1)} }
@keyframes grow { from{opacity:0;transform:translateY(8px)} to{opacity:1;transform:none} }
@media (prefers-reduced-motion: reduce){
  *{animation:none!important;opacity:1!important;transform:none!important}
}
"""


def style_block(css=MOTION):
    return f'<style><![CDATA[\n{css}\n]]></style>'


def label(x, y, text, size=11, fill=MUT, weight="400", anchor="start", ls="0.12em"):
    return (f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" '
            f'font-weight="{weight}" text-anchor="{anchor}" '
            f'letter-spacing="{ls}">{esc(text)}</text>')


def section_head(x, y, cmd, note=""):
    """The little `prince@github:~$ ...` command line that opens each panel."""
    out = [f'<text x="{x}" y="{y}" font-size="12" xml:space="preserve">'
           f'<tspan fill="{RED}">prince@github</tspan>'
           f'<tspan fill="{MUT}">:~$ </tspan>'
           f'<tspan fill="{INK}">{esc(cmd)}</tspan></text>']
    if note:
        out.append(label(x + W - 2 * x, y, note, 10, MUT, anchor="end"))
    return "".join(out)


# ---------------------------------------------------------------- font (5x7)
GLYPHS = {
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    " ": ["00000"] * 7,
}


def dot_word(word, x, y, cell, gap, delay_base=0.0, color=RED):
    """Word built from cells. Returns (svg, width, height)."""
    parts, cells = [], []
    cx = x
    for ch in word:
        rows = GLYPHS.get(ch.upper())
        if not rows:
            continue
        for ry, row in enumerate(rows):
            for rx, bit in enumerate(row):
                if bit == "1":
                    px = cx + rx * cell
                    py = y + ry * cell
                    d = delay_base + (rx * 0.02 + ry * 0.012)
                    parts.append(
                        f'<rect x="{px:.1f}" y="{py:.1f}" width="{cell-gap:.1f}" '
                        f'height="{cell-gap:.1f}" fill="{color}" opacity="0" '
                        f'style="animation:cell .34s ease-out {d:.2f}s forwards"/>')
        cx += (len(rows[0]) + 1) * cell
    w = cx - x - cell
    return "".join(parts), w, 7 * cell - gap


# ---------------------------------------------------------------- data
def gh(path, token=None):
    url = "https://api.github.com" + path
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "square-profile-builder",
    })
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def load_contributions(user):
    path = os.path.join(ROOT, "data", "contributions.json")
    with open(path) as fh:
        data = json.load(fh)
    if data.get("username", "").lower() != user.lower():
        print(f"warning: snapshot is for {data.get('username')}, asked for {user}")
    return data


def load_repos(user, token):
    try:
        repos = gh(f"/users/{user}/repos?per_page=100&sort=pushed", token)
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
        print(f"warning: repo list unavailable ({exc}); keeping previous panel")
        return None
    return [r for r in repos if not r.get("fork") and r["name"].lower() != user.lower()]


def load_commits(repos, token, per_repo=6):
    """Newest commits across the repos, automation commits filtered out."""
    skip = ("chore: refresh contribution graph", "chore(impeccable)")
    out = []
    for repo in repos[:8]:
        try:
            commits = gh(f"/repos/{repo['full_name']}/commits?per_page={per_repo}", token)
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
            print(f"warning: commits for {repo['name']} unavailable ({exc})")
            continue
        for c in commits:
            msg = c["commit"]["message"].split("\n")[0].strip()
            if not msg or any(msg.startswith(s) for s in skip):
                continue
            if msg.lower() in ("comit", "chekc", "update", "json changes"):
                continue
            out.append({
                "sha": c["sha"][:7],
                "date": c["commit"]["author"]["date"][:10],
                "msg": msg,
                "repo": repo["name"],
            })
    out.sort(key=lambda c: c["date"], reverse=True)
    return out


# ---------------------------------------------------------------- hero
def build_hero(contrib, photo_path, out_path):
    """Dot-matrix portrait (left) + PRINCE in cells (right).

    The portrait runs on a fine grid (88 cells per side, ~3px cells) with six
    tones, so the face reads smoothly instead of blocky.
    """
    grid = 88                      # portrait cells per side
    art = 264                      # portrait box in px
    cell = art / grid
    sq = cell - 0.75               # the square drawn inside each cell
    ax, ay = 24, 62
    H = 352

    tones = [RED_FAINT, "#3a0d0d", RED_DIM, "#a52020", RED_MID, RED]
    img = Image.open(photo_path).convert("L").resize((grid, grid), Image.LANCZOS)
    px = img.load()
    rows_svg = []
    for ry in range(grid):
        by_level = {}
        for rx in range(grid):
            inten = 1.0 - px[rx, ry] / 255.0
            if inten < 0.08:                      # background stays empty
                continue
            lvl = min(len(tones) - 1, int(inten * len(tones)))
            by_level.setdefault(lvl, []).append(rx)
        if not by_level:
            continue
        y = ay + ry * cell
        paths = []
        for lvl, xs in sorted(by_level.items()):
            d = "".join(
                f"M{ax + rx*cell:.1f} {y:.1f}h{sq:.1f}v{sq:.1f}h-{sq:.1f}z"
                for rx in xs)
            paths.append(f'<path d="{d}" fill="{tones[lvl]}"/>')
        rows_svg.append(
            f'<g opacity="0" style="animation:row .26s ease-out '
            f'{0.02 + ry*0.02:.2f}s forwards">' + "".join(paths) + "</g>")

    # name
    nx = ax + art + 34
    name_svg, nw, nh = dot_word("PRINCE", nx, ay + 24, 9.5, 2.2, delay_base=0.3)

    # live numbers under the name
    total = contrib["total_contributions"]
    streak = contrib["current_streak"]["length"]
    info = [
        (f"{total} contributions", RED),
        (f"{streak}-day streak", RED),
        ("AI & Data Science \u00b7 JECRC '28", INK),
        ("Jaipur, India", MUT),
        ("portfolio-prince-five.vercel.app", MUT),
    ]
    iy = ay + 24 + nh + 34
    info_svg = []
    for i, (txt, col) in enumerate(info):
        info_svg.append(
            f'<g opacity="0" style="animation:row .4s ease-out {1.5 + i*0.09:.2f}s forwards">'
            + label(nx, iy + i * 24, txt, 13 if i < 2 else 11.5, col,
                    weight="600" if i < 2 else "400", ls="0.04em")
            + "</g>")

    svg = [svg_open(H, style_block()),
           section_head(24, 34, "whoami", "squares all the way down"),
           f'<rect x="{ax-10}" y="{ay-10}" width="{art+20}" height="{art+20}" '
           f'fill="none" stroke="{STROKE}"/>',
           "".join(rows_svg), name_svg, "".join(info_svg), "</svg>"]
    with open(out_path, "w") as fh:
        fh.write("".join(svg))
    return H


# ---------------------------------------------------------------- git log
def build_gitlog(commits, out_path, limit=11):
    rows = commits[:limit]
    lh = 21
    H = 74 + lh * len(rows) + 18
    out = [svg_open(H, style_block()),
           section_head(24, 34, "git log --graph --oneline", "real commits, auto-refreshed"),
           label(24, 56, "about", 10, MUT)]

    y = 84
    cw = 6.6                                  # approx char width at 11.5px mono
    x_date, x_msg = 112, 186
    for i, c in enumerate(rows):
        sha = c["sha"]
        right = len(c["repo"]) * 5.8 + 24     # room for the right-hand repo label
        room = W - x_msg - 24 - right
        msg = c["msg"]
        maxc = int(room / cw)
        if len(msg) > maxc:
            msg = msg[: max(0, maxc - 1)] + "\u2026"
        out.append(
            f'<g opacity="0" style="animation:row .28s ease-out {i*0.055:.2f}s forwards">'
            f'<text x="24" y="{y}" font-size="12" xml:space="preserve">'
            f'<tspan fill="{RED}">*</tspan> '
            f'<tspan fill="{RED_MID}">{esc(sha)}</tspan></text>'
            f'<text x="{x_date}" y="{y}" font-size="9" fill="{RED_DIM}" '
            f'xml:space="preserve">{esc(c["date"])}</text>'
            f'<text x="{x_msg}" y="{y}" font-size="11.5" fill="{INK}" '
            f'xml:space="preserve">{esc(msg)}</text>'
            f'<text x="{W-24}" y="{y}" font-size="9.5" fill="{MUT}" '
            f'text-anchor="end" xml:space="preserve">{esc(c["repo"])}</text></g>')
        if i < len(rows) - 1:
            out.append(f'<text x="27.5" y="{y + lh*0.62}" font-size="12" '
                       f'fill="{RED_DIM}">|</text>')
        y += lh
    out.append("</svg>")
    with open(out_path, "w") as fh:
        fh.write("".join(out))
    return H


# ---------------------------------------------------------------- stack
STACK = [
    ("Py", "Python"), ("C++", "C / C++"), ("JS", "JavaScript"),
    ("TS", "TypeScript"), ("3D", "Three.js"), ("PT", "PyTorch"),
    ("PD", "Pandas"), ("NP", "NumPy"), ("CV", "OpenCV"),
    ("SQL", "Postgres"), ("FG", "Figma"), ("FR", "Framer"),
]


def build_stack(out_path):
    cols, th, gap = 6, 96, 12
    tw = (W - 56 - (cols - 1) * gap) / cols
    x0 = (W - (cols * tw + (cols - 1) * gap)) / 2
    rows = (len(STACK) + cols - 1) // cols
    H = 78 + rows * th + (rows - 1) * gap + 16
    out = [svg_open(H, style_block()),
        section_head(28, 34, "cat stack.txt", "12 tools, 12 cells"),
        label(28, 56, "stack", 10, MUT)]
    for i, (mono, name) in enumerate(STACK):
        r, c = divmod(i, cols)
        x = x0 + c * (tw + gap)
        y = 72 + r * (th + gap)
        out.append(
            f'<g opacity="0" style="animation:row .3s ease-out {i*0.04:.2f}s forwards">'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{tw}" height="{th}" rx="3" '
            f'fill="{BG2}" stroke="{STROKE}"/>'
            f'<rect x="{x+14:.1f}" y="{y+14:.1f}" width="36" height="36" rx="2" '
            f'fill="{RED_FAINT}" stroke="{RED_DIM}"/>'
            f'<text x="{x+32:.1f}" y="{y+38:.1f}" font-size="12" fill="{RED}" '
            f'font-weight="700" text-anchor="middle">{esc(mono)}</text>'
            f'<text x="{x+14:.1f}" y="{y+74:.1f}" font-size="11" fill="{INK}">'
            f'{esc(name)}</text></g>')
    out.append("</svg>")
    with open(out_path, "w") as fh:
        fh.write("".join(out))
    return H


# ---------------------------------------------------------------- stats
def build_stats(contrib, out_path):
    months = contrib["monthly"]
    H = 340
    out = [svg_open(H, style_block()),
           section_head(28, 34, "./stats.sh", "real numbers, refreshed daily"),
           label(28, 56, "stats", 10, MUT)]

    # four number tiles
    tiles = [
        (str(contrib["total_contributions"]), "contributions / 12mo"),
        (str(contrib["current_streak"]["length"]), "day streak, live"),
        (str(contrib["longest_streak"]["length"]), "longest streak"),
        (str(contrib["active_days"]), "active days"),
    ]
    tw = (W - 56 - 3 * 12) / 4
    for i, (num, cap) in enumerate(tiles):
        x = 28 + i * (tw + 12)
        out.append(
            f'<g opacity="0" style="animation:grow .4s ease-out {i*0.07:.2f}s forwards">'
            f'<rect x="{x:.1f}" y="72" width="{tw:.1f}" height="76" rx="3" '
            f'fill="{BG2}" stroke="{STROKE}"/>'
            f'<text x="{x+14:.1f}" y="112" font-size="26" font-weight="700" '
            f'fill="{RED}">{esc(num)}</text>'
            f'<text x="{x+14:.1f}" y="134" font-size="10" fill="{MUT}" '
            f'letter-spacing="0.08em">{esc(cap)}</text></g>')

    # monthly cells: each month is a column of squares
    chart_top, chart_bottom = 190, H - 52
    peak = max(m["total"] for m in months) or 1
    ch, cgap = 8, 3
    cw = (W - 56 - (len(months) - 1) * 18) / len(months)
    # only as many cells as actually fit between the tiles and the baseline
    steps = max(3, int((chart_bottom - chart_top) / (ch + cgap)))
    x0 = 28
    out.append(label(28, 178, "monthly contributions", 10, MUT))
    out.append(f'<line x1="28" y1="{chart_bottom}" x2="{W-28}" y2="{chart_bottom}" '
               f'stroke="{STROKE}"/>')
    for i, m in enumerate(months):
        filled = max(1, round(m["total"] / peak * steps))
        cx = x0 + i * (cw + 18)
        for s in range(filled):
            y = chart_bottom - (s + 1) * (ch + cgap)
            col = RED if s >= filled - 3 else (RED_MID if s >= filled - 7 else RED_DIM)
            out.append(
                f'<rect x="{cx}" y="{y}" width="{cw}" height="{ch}" fill="{col}" '
                f'opacity="0" style="animation:grow .3s ease-out '
                f'{0.4 + i*0.03 + s*0.012:.2f}s forwards"/>')
        out.append(f'<text x="{cx + cw/2}" y="{chart_bottom + 16}" font-size="9" '
                   f'fill="{MUT}" text-anchor="middle">{esc(m["month"][2:])}</text>')
        out.append(f'<text x="{cx + cw/2}" y="{chart_bottom + 30}" font-size="9" '
                   f'fill="{RED_DIM}" text-anchor="middle">{m["total"]}</text>')
    out.append("</svg>")
    with open(out_path, "w") as fh:
        fh.write("".join(out))
    return H


# ---------------------------------------------------------------- projects
PICK = ["3d-restaurant-creation", "noolam-saree-showcase", "indian-navy-2.0",
        "autonomous-catalog-enrichment", "Gym-Service", "Wayback-pdf-diff"]


def build_projects(repos, commits, out_path):
    by_name = {r["name"]: r for r in repos}
    picks = [by_name[n] for n in PICK if n in by_name]
    for r in repos:                                    # top up if one is gone
        if len(picks) >= 6:
            break
        if r not in picks:
            picks.append(r)
    picks = picks[:6]

    last_msg = {}
    for c in commits:
        last_msg.setdefault(c["repo"], c["msg"])

    cols, rows = 2, 3
    cw, chh, gap = (W - 56 - 16) / 2, 104, 12
    H = 78 + rows * chh + (rows - 1) * gap + 16
    out = [svg_open(H, style_block()),
        section_head(28, 34, "ls ~/projects", "newest public repos"),
        label(28, 56, "projects", 10, MUT)]
    for i, r in enumerate(picks):
        row, col = divmod(i, cols)
        x = 28 + col * (cw + 16)
        y = 72 + row * (chh + gap)
        desc = (r.get("description") or "").strip()
        if not desc:
            desc = last_msg.get(r["name"], "")
        maxc = int((cw - 34) / 6.2)
        if len(desc) > maxc:
            cut = desc[: maxc - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
            desc = (cut or desc[: maxc - 1]) + "\u2026"
        lang = r.get("language") or "—"
        meta = f"{lang} · pushed {r['pushed_at'][:10]}"
        out.append(
            f'<g opacity="0" style="animation:row .34s ease-out {i*0.06:.2f}s forwards">'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{cw:.1f}" height="{chh}" rx="3" '
            f'fill="{BG2}" stroke="{STROKE}"/>'
            f'<rect x="{x:.1f}" y="{y:.1f}" width="3" height="{chh}" fill="{RED}"/>'
            f'<text x="{x+16:.1f}" y="{y+26:.1f}" font-size="13" font-weight="700" '
            f'fill="{INK}">{esc(r["name"])}</text>'
            f'<text x="{x+16:.1f}" y="{y+50:.1f}" font-size="11" fill="{MUT}">'
            f'{esc(desc)}</text>'
            f'<text x="{x+16:.1f}" y="{y+80:.1f}" font-size="10" fill="{RED_DIM}" '
            f'letter-spacing="0.06em">{esc(meta)}</text></g>')
    out.append("</svg>")
    with open(out_path, "w") as fh:
        fh.write("".join(out))
    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default=os.environ.get("GH_PROFILE_USER", "Princeg0210"))
    ap.add_argument("--outdir", default=ROOT)
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    contrib = load_contributions(args.user)
    repos = load_repos(args.user, token)
    commits = load_commits(repos, token) if repos else []
    if not repos:
        print("no repo data; leaving gitlog/projects panels untouched")
        repos, commits = [], []

    photo = os.path.join(ROOT, "source-prepped.png")
    o = args.outdir
    print("hero      ", build_hero(contrib, photo, os.path.join(o, "square-hero.svg")))
    # A short commit list means the API rate-limited or errored: keep the panel
    # that is already in the repo rather than committing a degraded one.
    gitlog_out = os.path.join(o, "square-gitlog.svg")
    if len(commits) >= 6:
        print("gitlog    ", build_gitlog(commits, gitlog_out))
    elif os.path.exists(gitlog_out):
        print("gitlog     kept (only %d commits fetched)" % len(commits))
    elif commits:
        print("gitlog    ", build_gitlog(commits, gitlog_out))
    print("stack     ", build_stack(os.path.join(o, "square-stack.svg")))
    print("stats     ", build_stats(contrib, os.path.join(o, "square-stats.svg")))
    if repos:
        print("projects  ", build_projects(repos, commits, os.path.join(o, "square-projects.svg")))
    print("done")


if __name__ == "__main__":
    main()
