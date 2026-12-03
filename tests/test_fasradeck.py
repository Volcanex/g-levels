import json
import subprocess
import sys
from pathlib import Path

SENSOR = Path(__file__).resolve().parents[1] / "glevels" / "fasradeck.py"

CLEAN = {
    "title": "Trial", "look": "fasra/look.json",
    "slides": [
        {"layout": "cover", "title": "A shop shows up in *one answer in five*", "object": "objects/magnifier.webp"},
        {"layout": "chart", "title": "Rivals are cited more often", "footnote": "Invented counts, November 2026",
         "charts": [{"type": "hbar", "categories": ["a", "b", "Others"], "series": [{"name": "n", "values": [9, 7, 3]}]}]},
        {"layout": "closing", "title": "Let's get you cited", "object": "objects/signpost.webp"},
    ],
}


def engine(tmp_path):
    root = tmp_path / "engine"
    (root / "looks" / "fasra").mkdir(parents=True)
    (root / "looks" / "fasra" / "look.json").write_text('{"name": "Fasra"}')
    (root / "scripts").mkdir()
    (root / "scripts" / "build_deck.py").write_text("")
    return root


def run(tmp_path, deck, html=None):
    folder = tmp_path / "deck"
    folder.mkdir(exist_ok=True)
    (folder / "deck.json").write_text(json.dumps(deck))
    if html is not None:
        (folder / "out").mkdir(exist_ok=True)
        (folder / "out" / "deck.html").write_text(html)
    p = subprocess.run([sys.executable, str(SENSOR), str(folder), "--engine", str(engine(tmp_path))],
                       capture_output=True, text=True)
    return p.returncode, p.stdout


def test_clean_deck_passes(tmp_path):
    code, out = run(tmp_path, CLEAN, html="<p>GeorgeBot reads robots.txt</p>")
    assert code == 0, out


def test_planted_faults_are_caught(tmp_path):
    deck = json.loads(json.dumps(CLEAN))
    deck["george"] = "wave"
    deck["slides"][0]["title"] = "A *planted* deck with *two* accents"
    deck["slides"][1]["object"] = "objects/lock.webp"
    deck["slides"][1]["footnote"] = "Made up"
    deck["slides"][1]["charts"][0]["series"][0]["values"] = [9, 7, 30]
    del deck["slides"][2]["object"]
    deck["slides"][2]["title"] = "The end — really; truly"
    code, out = run(tmp_path, deck, html="<img alt='George waving'>")
    assert code == 1
    for words in ("George pose", "built deck names George", "2 accent phrases", "no period",
                  "object on a slide whose point is data", "'Others' (30) is not the smallest", "names no object",
                  "an em dash", "a semicolon"):
        assert words in out, words


def test_chart_limits_and_runs(tmp_path):
    chart = {"layout": "chart", "title": "A chart that shows a finding", "footnote": "Invented, 2026",
             "charts": [{"type": "line", "categories": ["x"], "series": [{"name": str(i), "values": [1]} for i in range(4)]}]}
    deck = json.loads(json.dumps(CLEAN))
    deck["slides"][1:2] = [chart] * 4
    code, out = run(tmp_path, deck)
    assert code == 1
    assert "line chart with 4 series" in out and "fourth chart slide in a row" in out


def test_wrong_look_is_caught(tmp_path):
    code, out = run(tmp_path, dict(CLEAN, look="baseline"))
    assert code == 1 and "does not resolve to the Fasra look" in out


def test_titles_lists_in_order(tmp_path):
    folder = tmp_path / "deck"
    folder.mkdir()
    (folder / "deck.json").write_text(json.dumps(CLEAN))
    p = subprocess.run([sys.executable, str(SENSOR), str(folder), "--titles"], capture_output=True, text=True)
    assert p.returncode == 0
    assert p.stdout.splitlines()[0].endswith("cover: A shop shows up in one answer in five")
