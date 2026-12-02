import subprocess

from glevels import fasraapart

CLEAN = {
    "CLAUDE.md": "Fasra never calls studio.gabrielpenman.com or /gs/api.\n",
    "notes/history.txt": "team chat went through /gs/ to h2\n",
    "site/index.html": "<!-- Studio frames this at studio.gabrielpenman.com -->\n<h2>Fasra</h2>\n",
    "site/app.js": "// ported from g-studio web/src/lib\nexport const API = '/api'\nconst TAGS = ['h1', 'h2']\n",
    "site/studio/team/lib/VENDOR.json": '{"repo": "Volcanex/g-loom", "sha": "abc"}\n',
    "os/works/identity.py": '"""Ported from gstudio/team.py on h2 (94.130.130.190)."""\nimport os\n# GS_SECRET was G-Studio\'s\n',
    "os/works/deploy/caddy.diff": "-\treverse_proxy https://team-origin.fasra.ai {\n+\treverse_proxy 127.0.0.1:8930\n",
    "os/dev/apart-allow.txt": "# path[:line] reason\nos/works/tests/test_isolation.py asserts absence\n",
    "os/works/tests/test_isolation.py": 'BANNED = ["94.130.130.190", "studio.gabrielpenman.com"]\n',
    "convert/standin.py": "PATH = '/gs/api/copy/'\n",
}

PLANTED = {
    "site/face.js": ("const STUDIO = ['https://studio.gabrielpenman.com']\n", "G-Studio or h2 host"),
    "site/words.js": ("const API = '/gs/api/copy/'\n", "G-Studio API path"),
    "os/dev/run.py": ("env = {'GS_SURFACE': 'team'}\n", "G-Studio env var"),
    "os/dev/imp.py": ("from gstudio.team import verify\n", "G-Studio code"),
    "os/dev/put.sh": ("DEST=/data/g-studio/live/staging\n", "G-Studio code"),
    "os/dev/ship.sh": ("rsync -a out/ h2:/srv/fasra\n", "G-Studio or h2 host"),
    "site/rtc.js": ("const URL = 'wss://rtc.fasra.ai'\n", "G-Studio or h2 host"),
    "site/lib/VENDOR.json": ('{\n  "repo": "Volcanex/g-studio"\n}\n', "vendored from G-Studio"),
}


def make(root, files):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    return root


def test_prose_tags_allowlist_and_other_roots_pass(tmp_path, capsys):
    repo = make(tmp_path / "gsp-fasra", CLEAN)
    assert fasraapart.main([str(repo)]) == 0, capsys.readouterr().out
    assert "no reference to G-Studio or h2" in capsys.readouterr().out


def test_each_planted_reference_is_caught(tmp_path, capsys):
    for rel, (text, kind) in PLANTED.items():
        repo = make(tmp_path / rel.replace("/", "_"), {**CLEAN, rel: text})
        assert fasraapart.main([str(repo)]) == 1, rel
        out = capsys.readouterr().out
        assert f"{rel}:" in out and kind in out, out


def test_reads_a_commit_without_checkout(tmp_path, capsys):
    repo = make(tmp_path / "r", {**CLEAN, "site/words.js": "const API = '/gs/api/copy/'\n"})
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(git + ["commit", "-qm", "a"], check=True)
    (repo / "site/words.js").write_text("const API = '/api/copy/'\n")
    assert fasraapart.main([str(repo)]) == 0
    capsys.readouterr()
    assert fasraapart.main([str(repo), "--rev", "HEAD"]) == 1
    assert "site/words.js:1: G-Studio API path" in capsys.readouterr().out


def test_cannot_run(tmp_path, capsys):
    assert fasraapart.main([str(tmp_path / "missing")]) == 2
    repo = make(tmp_path / "r", CLEAN)
    assert fasraapart.main([str(repo), "--rev", "nope"]) == 2
