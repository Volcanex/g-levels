"""Sensor: Fasra stands apart. gsp-fasra never imports, calls or vendors G-Studio, and never reaches h2.

    fasraapart.py REPO [--rev REV]

Reads every tracked file under site/ and os/ (with --rev, the files of that commit, read from git without a
checkout). Prose is skipped: Markdown, notes, comment lines (//, #, /*, *, <!--), Python docstrings, and in a
.diff or .patch every line but the ones it adds. A line in code or config
is a catch when it holds:

  - a G-Studio or h2 host: studio.gabrielpenman.com, fasra.gabrielpenman.com, team-origin.fasra.ai,
    rtc.fasra.ai, 94.130.130.190, or h2 named as a host (ssh h2, scp/rsync to h2, @h2, h2:/path)
  - a G-Studio API path (/gs/ followed by api or a quote) or a GS_ environment variable
  - G-Studio code: the gstudio package in a Python import or anywhere in a code line, or a g-studio path
  - a VENDOR.json whose repo is Volcanex/g-studio (vendored code comes from Volcanex/g-loom)

A line that names G-Studio only to keep it out (a test asserting absence) goes in os/dev/apart-allow.txt as
`path` or `path:line`, then a space and the reason. g-loom's own rule (g-loom never imports an app) is held by
g-loom's tests/engine/test_boundaries.py, not here.

Exit 0 when nothing is found, 1 listing file:line for each catch, 2 when it cannot run.
"""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

ROOTS = ("site/", "os/")
ALLOW = "os/dev/apart-allow.txt"
PROSE = {".md", ".markdown", ".txt", ".rst"}
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico", ".woff", ".woff2", ".ttf", ".otf", ".eot",
          ".mp4", ".webm", ".mov", ".mp3", ".wav", ".ogg", ".pdf", ".zip", ".gz", ".glb", ".bin", ".wasm"}
COMMENT = re.compile(r"^\s*(//|#|/\*|\*|<!--)")
RULES = (
    ("G-Studio or h2 host", re.compile(
        r"studio\.gabrielpenman\.com|fasra\.gabrielpenman\.com|team-origin\.fasra\.ai|rtc\.fasra\.ai"
        r"|94\.130\.130\.190|\b(?:ssh|scp|rsync)\s+(?:-\S+\s+)*h2\b|@h2\b|(?<![\w.-])h2:/")),
    ("G-Studio API path", re.compile(r"/gs/(?:api\b|['\"`{])|['\"`]/gs['\"`]")),
    ("G-Studio env var", re.compile(r"(?<![\w$])GS_[A-Z][A-Z0-9_]*")),
    ("G-Studio code", re.compile(r"(?<![\w.-])gstudio\b|g-studio(?:-wt)?/")),
)


def files(repo, rev):
    """{path: text} for tracked files under the roots, from the work tree or from rev."""
    cmd = ["git", "-C", str(repo), "ls-tree", "-r", "-z", "--name-only", rev] if rev else \
          ["git", "-C", str(repo), "ls-files", "-z"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or "git failed")
    paths = [f for f in p.stdout.split("\0") if f and (f.startswith(ROOTS) or f == ALLOW)]
    if not rev:
        out = {}
        for f in paths:
            try:
                out[f] = (repo / f).read_bytes()
            except OSError:
                pass
        return out
    batch = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], capture_output=True,
                           input="".join(f"{rev}:{f}\n" for f in paths).encode())
    out, data, i = {}, batch.stdout, 0
    for f in paths:
        nl = data.index(b"\n", i)
        head = data[i:nl].split()
        if len(head) < 3 or head[1] == b"missing":
            i = nl + 1
            continue
        size = int(head[2])
        out[f] = data[nl + 1:nl + 1 + size]
        i = nl + 1 + size + 1
    return out


def allowed(text):
    rules = set()
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            rules.add(line.split()[0])
    return rules


def docstring_lines(text):
    """Lines inside a Python string that stands alone as a statement (a docstring): prose, not code."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return lines


def scan_file(rel, text):
    """(line, kind, excerpt) for each catch in one file."""
    name, suffix = Path(rel).name, Path(rel).suffix.lower()
    if name == "VENDOR.json":
        try:
            repo = json.loads(text).get("repo", "")
        except (ValueError, AttributeError):
            repo = ""
        if str(repo).lower().endswith("/g-studio"):
            n = next((i for i, l in enumerate(text.splitlines(), 1) if '"repo"' in l), 1)
            yield n, "vendored from G-Studio", f"repo: {repo}"
        return
    prose = docstring_lines(text) if suffix == ".py" else set()
    patch = suffix in (".diff", ".patch")
    for n, line in enumerate(text.splitlines(), 1):
        if COMMENT.match(line) or n in prose:
            continue
        if patch and (not line.startswith("+") or line.startswith("+++")):
            continue
        for kind, pattern in RULES:
            m = pattern.search(line)
            if m:
                yield n, kind, line.strip()[:160]
                break


def scan(repo, rev=None):
    blobs = files(repo, rev)
    allow = allowed(blobs.pop(ALLOW, b"").decode("utf-8", "replace"))
    hits, read = [], 0
    for rel in sorted(blobs):
        suffix = Path(rel).suffix.lower()
        if suffix in PROSE or suffix in BINARY or "/notes/" in f"/{rel}" or b"\0" in blobs[rel][:4096]:
            continue
        read += 1
        if rel in allow:
            continue
        for n, kind, excerpt in scan_file(rel, blobs[rel].decode("utf-8", "replace")):
            if f"{rel}:{n}" not in allow:
                hits.append((rel, n, kind, excerpt))
    return hits, read


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    rev = None
    if "--rev" in argv:
        i = argv.index("--rev")
        if i + 1 >= len(argv):
            print("usage: fasraapart.py REPO [--rev REV]")
            return 2
        rev = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) != 1:
        print("usage: fasraapart.py REPO [--rev REV]")
        return 2
    repo = Path(argv[0]).resolve()
    if not repo.is_dir():
        print(f"{repo} is not a directory")
        return 2
    try:
        hits, read = scan(repo, rev)
    except RuntimeError as e:
        print(f"cannot read {repo}{' at ' + rev if rev else ''}: {e}")
        return 2
    for rel, n, kind, excerpt in hits:
        print(f"{rel}:{n}: {kind}: {excerpt}")
    where = f"{repo.name}{' at ' + rev if rev else ''}"
    if hits:
        print(f"{where}: {len(hits)} reference(s) to G-Studio or h2 in {read} files read")
        return 1
    print(f"{where}: no reference to G-Studio or h2 in {read} files read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
