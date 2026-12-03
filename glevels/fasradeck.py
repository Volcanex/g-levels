"""Sensor: a Fasra deck keeps the fasra-decks grammar and builds and renders clean.

    fasradeck.py DECK [--render | --titles] [--engine DIR] [--json]

DECK is a deck folder (holding deck.json) or a deck.json. The static half (the default) reads deck.json and the
built HTML beside it (out/*.html, or *.html in the folder) and blocks on:

  - a look that is not Fasra's (the look must resolve to a look.json whose name is Fasra)
  - George anywhere: a george or corner_george key in deck.json, or the word in the built HTML (GeorgeBot, the
    crawler, is allowed)
  - a chart, stats, scoreboard, table or chart-carrying split slide with no footnote, or a footnote with no year
    in it (every number has a source and a period)
  - an object on a chart, table, matrix or scoreboard slide, more than one object on a slide, objects on more than
    three slides, or a cover or closing that names none
  - more than one *accent* phrase in a title
  - more than three chart slides in a row
  - a line chart with more than three series, a donut with more than four parts, a lone hbar with more than seven
    rows, and an "Others" row that is not the smallest (the engine sorts bars by value, so it would rise to the top)
  - an em dash, a middle dot or a semicolon in any string a reader sees

and lists as leads: a title of three words or fewer (a topic, not a finding) and a deck over twelve slides.

--render is the rendered half. It builds the deck in the light and the dark theme into a scratch folder with the
deck engine's build_deck.py, runs its render.py on each, and blocks on a build error, any slide the layout check
flags (overflow, clipped, footer, footnote), and any number set in the display serif: Gabriel's rule of
2 December 2026 keeps Young Serif to some titles, never a number, label or key. Build warnings are leads.

--titles prints the slide titles in order and nothing else, exit 0: the material for the titles-only read in
correct.deck.titles-argue.

The engine is the baseline-decks skill folder with looks/fasra: --engine, else FASRA_DECK_ENGINE, else the first of
/home/gabriel/baselinelabs/design/deck-skill/skill and the deck-fasra-look worktree that has looks/fasra/look.json.

Exit 0 clean, 1 a catch (each on its own line), 2 when it cannot run (no deck.json, no engine, no browser).
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ENGINES = ("/home/gabriel/baselinelabs/design/deck-skill/skill",
           "/home/gabriel/baselinelabs-wt/deck-fasra-look/design/deck-skill/skill")
LOCK = Path(os.environ.get("GSPACING_LOCK", "/tmp/glevels-spacing.lock"))
NOT_COPY = {"layout", "look", "theme", "density", "icon", "object", "src", "type", "kind", "highlight", "name_key",
            "version", "suffix", "prefix", "decimals", "variant", "src_dark", "image", "logo"}
CHART_LAYOUTS = {"chart"}
NEEDS_SOURCE = {"chart", "stats", "scoreboard", "table"}
NO_OBJECT = {"chart", "table", "matrix", "scoreboard"}
GLYPHS = (("an em dash", "—"), ("a middle dot", "·"), ("a semicolon", ";"))
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
ACCENT = re.compile(r"\*[^*]+\*")


def fail(msg):
    print(f"fasradeck: cannot run, {msg}")
    sys.exit(2)


def engine_dir(arg):
    for d in ([arg] if arg else []) + [os.environ.get("FASRA_DECK_ENGINE", "")] + list(ENGINES):
        if d and (Path(d) / "looks" / "fasra" / "look.json").is_file() and (Path(d) / "scripts" / "build_deck.py").is_file():
            return Path(d)
    return None


def strings(node, path="deck"):
    """(path, key, text) for every string in the deck a reader could see."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in NOT_COPY or k == "notes":
                continue
            yield from strings(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from strings(v, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, None, node


def charts_of(slide):
    out = list(slide.get("charts") or [])
    vis = slide.get("visual") or {}
    if isinstance(vis, dict) and vis.get("kind") == "chart" and isinstance(vis.get("chart"), dict):
        out.append(vis["chart"])
    return out


def built_html(folder):
    cands = sorted(folder.glob("out/*.html")) + sorted(folder.glob("*.html"))
    cands = [c for c in cands if not c.name.endswith("-send.html")]
    return max(cands, key=lambda c: c.stat().st_mtime) if cands else None


def static_check(deck, folder, engine):
    catches, leads = [], []
    slides = deck.get("slides") or []
    look = deck.get("look")
    name = ""
    if isinstance(look, dict):
        name = look.get("name", "")
    elif isinstance(look, str) and look.strip():
        ref = Path(look.strip())
        for c in [folder / ref, engine / "looks" / ref, engine / "looks" / ref / "look.json"]:
            if c.is_file():
                try:
                    name = json.loads(c.read_text()).get("name", "")
                except ValueError:
                    pass
                break
    if name != "Fasra":
        catches.append(f"deck.look: {look!r} does not resolve to the Fasra look (set \"look\" to the Fasra look.json)")
    text = json.dumps(deck)
    if re.search(r'"(?:corner_)?george"\s*:', text, re.I):
        catches.append("deck.json: names a George pose, and a Fasra deck has no mascot")
    html = built_html(folder)
    if html is None:
        leads.append("no built HTML beside deck.json, so the George scan of the output was skipped")
    else:
        body = html.read_text(errors="replace")
        hits = len(re.findall(r"george(?!bot)", body, re.I))
        if hits:
            catches.append(f"{html.name}: the built deck names George {hits} times")
    objects, run = [], 0
    for i, s in enumerate(slides, 1):
        lay = s.get("layout", "")
        where = f"slide {i} ({lay})"
        charts = charts_of(s)
        if lay in NEEDS_SOURCE or (lay == "split" and charts):
            note = s.get("footnote", "")
            if not note.strip():
                catches.append(f"{where}: carries numbers but has no footnote naming the source and the period")
            elif not YEAR.search(note):
                catches.append(f"{where}: the footnote names no period (no year in it): {note[:80]!r}")
        vis = s.get("visual") if isinstance(s.get("visual"), dict) else {}
        obj = [k for k in ("object",) if s.get(k)] + (["visual object"] if vis.get("kind") == "object" else [])
        if obj:
            objects.append(i)
            if len(obj) > 1:
                catches.append(f"{where}: more than one object on one slide")
            if lay in NO_OBJECT:
                catches.append(f"{where}: an object on a slide whose point is data; objects go beside data, never on a chart slide")
        if lay in ("cover", "closing") and not obj:
            catches.append(f"{where}: names no object, so the slide shows none (name one, as fasra-decks says)")
        title = s.get("title", "") if isinstance(s.get("title"), str) else ""
        if len(ACCENT.findall(title)) > 1:
            catches.append(f"{where}: {len(ACCENT.findall(title))} accent phrases in the title, one at most")
        if title and lay not in ("cover", "closing", "section") and len(ACCENT.sub(lambda m: m.group(0)[1:-1], title).split()) <= 3:
            leads.append(f"{where}: the title is three words or fewer, which reads as a topic: {title!r}")
        run = run + 1 if lay in CHART_LAYOUTS else 0
        if run == 4:
            catches.append(f"{where}: the fourth chart slide in a row; break the run with a stats, split or actions slide")
        for c in charts:
            t, cats = c.get("type"), c.get("categories") or []
            series = c.get("series") or []
            if t == "line" and len(series) > 3:
                catches.append(f"{where}: a line chart with {len(series)} series; more than three becomes small multiples")
            if t in ("donut", "pie") and len(cats) > 4:
                catches.append(f"{where}: a donut with {len(cats)} parts; four at most, else bars")
            if t == "hbar" and len(cats) > 7 and len(charts) == 1:
                catches.append(f"{where}: an hbar with {len(cats)} rows; keep the top six plus Others")
            if t in ("hbar", "bar") and series and len(series) == 1:
                vals = series[0].get("values") or []
                for name_, v in zip(cats, vals):
                    if str(name_).strip().lower() in ("others", "other", "the rest") and any(
                            isinstance(x, (int, float)) and isinstance(v, (int, float)) and x < v for x in vals):
                        catches.append(f"{where}: {name_!r} ({v}) is not the smallest bar, so the sorted chart puts it above the rows the title is about")
    if len(objects) > 3:
        catches.append(f"objects on {len(objects)} slides ({', '.join(map(str, objects))}); three at most in a deck")
    if len(slides) > 12:
        leads.append(f"{len(slides)} slides; a findings deck runs about eight")
    for path, key, t in strings(deck):
        for label, ch in GLYPHS:
            if ch in t:
                catches.append(f"{path}: {label} in copy: {t[:80]!r}")
    return catches, leads


SERIF_JS = """() => {
  const out = []
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
  while (walker.nextNode()) {
    const n = walker.currentNode
    if (!/\\d/.test(n.nodeValue)) continue
    const el = n.parentElement
    if (!el || el.closest('script,style,noscript')) continue
    const fam = getComputedStyle(el).fontFamily.split(',')[0].replace(/["']/g, '').trim()
    if (/young serif/i.test(fam)) {
      const slide = el.closest('[data-slide],section,.slide')
      out.push({text: n.nodeValue.trim().slice(0, 60), slide: slide ? (slide.getAttribute('data-slide') || slide.id || '') : ''})
    }
  }
  return out
}"""


def serif_numbers(html):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            page = b.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(html.resolve().as_uri())
            page.wait_for_timeout(800)
            return page.evaluate(SERIF_JS)
        finally:
            b.close()


def render_check(deck_json, engine):
    catches, leads = [], []
    with tempfile.TemporaryDirectory(prefix="fasradeck-") as tmp:
        for theme in ("light", "dark"):
            out = Path(tmp) / theme
            p = subprocess.run([sys.executable, str(engine / "scripts" / "build_deck.py"), str(deck_json),
                                "--out", str(out), "--theme", theme], capture_output=True, text=True)
            said = (p.stdout + p.stderr).strip()
            if p.returncode != 0:
                catches.append(f"{theme}: the build failed: {said[-600:]}")
                continue
            for line in said.splitlines():
                if re.match(r"\s*(?:\d+\.\s*)?warn", line, re.I) or "warning" in line.lower():
                    leads.append(f"{theme} build: {line.strip()}")
            html = next((h for h in out.glob("*.html") if not h.name.endswith("-send.html")), None)
            if html is None:
                catches.append(f"{theme}: the build wrote no HTML")
                continue
            with open(LOCK, "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                r = subprocess.run([sys.executable, str(engine / "scripts" / "render.py"), str(html), "--no-pdf"],
                                   capture_output=True, text=True)
                try:
                    serif = serif_numbers(html)
                except Exception as e:  # noqa: BLE001  a browser that will not start is a cannot-run
                    fail(f"no browser for the serif check: {e}")
            rep = next(out.glob("*-report.json"), None)
            if r.returncode not in (0, 1) or rep is None:
                fail(f"render.py could not run ({theme}): {(r.stdout + r.stderr).strip()[-300:]}")
            report = json.loads(rep.read_text())
            for s in report.get("slides", []):
                for issue in s.get("issues", []):
                    catches.append(f"{theme} slide {s.get('n')} ({s.get('layout')}): {issue if isinstance(issue, str) else json.dumps(issue)[:200]}")
            for hit in serif:
                catches.append(f"{theme}: a number in the display serif: {hit['text']!r} {hit['slide']}".rstrip())
    return catches, leads


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("deck")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--engine")
    ap.add_argument("--titles", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    target = Path(a.deck)
    deck_json = target / "deck.json" if target.is_dir() else target
    if deck_json.name != "deck.json" and target.is_dir():
        fail(f"no deck.json in {target}")
    if not deck_json.is_file():
        fail(f"{deck_json} not found")
    if a.titles:
        try:
            for i, s in enumerate(json.loads(deck_json.read_text()).get("slides") or [], 1):
                print(f"{i:>2}  {s.get('layout', '')}: {ACCENT.sub(lambda m: m.group(0)[1:-1], str(s.get('title', '')))}")
        except ValueError as e:
            fail(f"deck.json is not JSON ({e})")
        return 0
    engine = engine_dir(a.engine)
    if engine is None:
        fail("no deck engine with looks/fasra (set FASRA_DECK_ENGINE or --engine)")
    try:
        deck = json.loads(deck_json.read_text())
    except ValueError as e:
        print(f"{deck_json}: not JSON ({e})")
        return 1
    catches, leads = (render_check(deck_json, engine) if a.render else static_check(deck, deck_json.parent, engine))
    if a.json:
        print(json.dumps({"deck": str(deck_json), "mode": "render" if a.render else "static",
                          "catches": catches, "leads": leads}, indent=1))
    else:
        print(f"{deck_json} ({'render' if a.render else 'static'}, engine {engine})")
        for c in catches:
            print(f"  catch  {c}")
        for l in leads:
            print(f"  lead   {l}")
        print(f"  {len(catches)} catches, {len(leads)} leads")
    return 1 if catches else 0


if __name__ == "__main__":
    sys.exit(main())
