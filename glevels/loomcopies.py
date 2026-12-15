"""Sensor for correct.loom.no-copies: code g-loom owns exists once.

    python3 -m glevels.loomcopies REPO [--gloom PATH] [--allow GLOB ...]

An app either imports g-loom (a shim or an adapter) or vendors it byte for byte with a VENDOR.json
naming the g-loom tag its pin runs. This checks two things in REPO:

a. Every VENDOR.json whose "repo" or "source" names g-loom records the same tag (and sha, when it
   has one) as the repo's gloom.pin files, which must agree with each other, and every file it lists
   hashes to the sha256 it records. Files are relative to the VENDOR.json's folder.
b. No source file (.py .js .mjs .css) of at least MIN_BYTES is byte-identical to a g-loom blob at
   the pinned sha unless a VENDOR.json records it or an allow glob covers it. Globs come from
   --allow and from REPO/.glevels/loom-copies-allow.txt (one per line, # comments).

The g-loom blobs are read from a local clone (--gloom, else GLOOM_SRC; neither set is cannot-run) with
git ls-tree and cat-file --batch at the pinned sha: its checkout never counts.

Exit 0 met, 1 caught, 2 cannot run (no pin, no g-loom clone, or the clone lacks the pinned sha).
Stdlib only.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

CANNOT_RUN = 2
MIN_BYTES = 200
EXTS = {".py", ".js", ".mjs", ".css"}
SKIP_DIRS = {".git", "node_modules", "var", "output", "__pycache__", ".venv", "venv"}
ALLOW_FILE = ".glevels/loom-copies-allow.txt"


class CannotRun(Exception):
    pass


def _walk(repo: Path):
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            yield Path(root) / name


def _rel(repo: Path, p: Path) -> str:
    return p.relative_to(repo).as_posix()


def _names_gloom(value) -> bool:
    return isinstance(value, str) and "g-loom" in value.lower()


def read_pins(repo: Path):
    """[(relpath, tag or None, sha)] for every gloom.pin in REPO."""
    pins = []
    for p in _walk(repo):
        if p.name != "gloom.pin":
            continue
        parts = p.read_text().split()
        if len(parts) == 1:
            pins.append((_rel(repo, p), None, parts[0]))
        elif len(parts) == 2:
            pins.append((_rel(repo, p), parts[0], parts[1]))
        else:
            raise CannotRun(f"{_rel(repo, p)}: cannot read pin, expected '<tag> <sha>' or '<sha>'")
    return pins


def check_vendors(repo: Path, tag, sha, findings, recorded):
    for p in _walk(repo):
        if p.name != "VENDOR.json":
            continue
        rel = _rel(repo, p)
        try:
            data = json.loads(p.read_text())
        except (ValueError, OSError) as e:
            findings.append(f"{rel}: cannot read VENDOR.json ({e})")
            continue
        if not isinstance(data, dict) or not (_names_gloom(data.get("repo")) or _names_gloom(data.get("source"))):
            continue
        vtag, vsha, files = data.get("tag"), data.get("sha"), data.get("files")
        if not isinstance(vtag, str) and not isinstance(vsha, str):
            findings.append(f"{rel}: names g-loom but records neither a tag nor a sha")
        if isinstance(vtag, str) and tag is not None and vtag != tag:
            findings.append(f"{rel}: vendored from g-loom {vtag} but the pin runs {tag}; re-vendor at the pin")
        if isinstance(vsha, str) and vsha != sha:
            findings.append(f"{rel}: vendored from g-loom sha {vsha[:12]} but the pin is {sha[:12]}; re-vendor at the pin")
        if isinstance(vtag, str) and tag is None and not isinstance(vsha, str):
            findings.append(f"{rel}: records tag {vtag} without a sha and the pin is a bare sha; record the sha")
        if not isinstance(files, dict) or not files:
            findings.append(f"{rel}: names g-loom but has no \"files\" map of name to sha256")
            continue
        for name, want in files.items():
            target = p.parent / name
            trel = _rel(repo, target) if target.is_relative_to(repo) else str(target)
            if not isinstance(want, str):
                findings.append(f"{rel}: entry {name} is not a sha256 string")
                continue
            if not target.is_file():
                findings.append(f"{trel}: recorded in {rel} but missing")
                continue
            got = hashlib.sha256(target.read_bytes()).hexdigest()
            recorded.add(trel)
            if got != want:
                findings.append(f"{trel}: bytes differ from the sha256 {rel} records; a vendored copy is never edited")


def gloom_blobs(src: Path, sha: str):
    """{sha256: g-loom path} for every blob of at least MIN_BYTES at the pinned sha."""
    if not (src / ".git").exists() and not (src / "HEAD").is_file():
        raise CannotRun(f"no g-loom clone at {src}; clone it: git clone https://github.com/Volcanex/g-loom.git {src} "
                        "(or pass --gloom PATH / set GLOOM_SRC)")
    ok = subprocess.run(["git", "-C", str(src), "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True)
    if ok.returncode != 0:
        raise CannotRun(f"g-loom clone at {src} lacks the pinned sha {sha}; fetch it: git -C {src} fetch --tags origin")
    tree = subprocess.run(["git", "-C", str(src), "ls-tree", "-r", "-l", sha], capture_output=True, text=True, check=True)
    wanted = []
    for line in tree.stdout.splitlines():
        meta, path = line.split("\t", 1)
        _mode, kind, obj, size = meta.split()
        if kind == "blob" and size.isdigit() and int(size) >= MIN_BYTES and Path(path).suffix in EXTS:
            wanted.append((obj, path))
    out = {}
    if not wanted:
        return out
    batch = subprocess.run(["git", "-C", str(src), "cat-file", "--batch"],
                           input="".join(f"{o}\n" for o, _ in wanted).encode(), capture_output=True, check=True).stdout
    pos = 0
    for _obj, path in wanted:
        nl = batch.index(b"\n", pos)
        size = int(batch[pos:nl].split()[2])
        body = batch[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
        out.setdefault(hashlib.sha256(body).hexdigest(), path)
    return out


def allow_globs(repo: Path, extra):
    globs = list(extra or [])
    f = repo / ALLOW_FILE
    if f.is_file():
        for line in f.read_text().splitlines():
            line = line.split("#", 1)[0].strip()
            if line:
                globs.append(line)
    return globs


def _other_vendor(data: bytes) -> bool:
    """A first line declaring the file vendored from another source (g-design's g-ui-preact) is not g-loom's copy."""
    first = data.split(b"\n", 1)[0].decode("utf-8", "replace").lower()
    return "vendored" in first and "g-loom" not in first


def check_copies(repo: Path, blobs, recorded, globs, findings):
    for p in _walk(repo):
        if p.suffix not in EXTS or not p.is_file():
            continue
        rel = _rel(repo, p)
        if rel in recorded or any(fnmatch.fnmatch(rel, g) for g in globs):
            continue
        data = p.read_bytes()
        if len(data) < MIN_BYTES:
            continue
        if _other_vendor(data):
            continue
        hit = blobs.get(hashlib.sha256(data).hexdigest())
        if hit:
            findings.append(f"{rel}: byte copy of g-loom {hit} recorded in no VENDOR.json; import it or vendor it with one")


def run(repo: Path, gloom: Path, allow=None):
    """(findings, None) or (None, why it cannot run)."""
    repo = repo.resolve()
    findings, recorded = [], set()
    try:
        pins = read_pins(repo)
        if not pins:
            raise CannotRun(f"no gloom.pin in {repo}; an app that uses g-loom pins it in gloom.pin ('<tag> <sha>')")
        shas = {s for _, _, s in pins}
        tags = {t for _, t, _ in pins if t}
        if len(shas) > 1 or len(tags) > 1:
            findings.append("gloom.pin files disagree: " + ", ".join(f"{p} = {(t + ' ') if t else ''}{s}" for p, t, s in pins))
            return findings, None
        sha, tag = shas.pop(), (tags.pop() if tags else None)
        check_vendors(repo, tag, sha, findings, recorded)
        blobs = gloom_blobs(gloom, sha)
    except CannotRun as e:
        return None, str(e)
    check_copies(repo, blobs, recorded, allow_globs(repo, allow), findings)
    return findings, None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="glevels.loomcopies", description="No copies of g-loom code outside a pinned VENDOR.json.")
    ap.add_argument("repo")
    ap.add_argument("--gloom", help="local g-loom clone (default GLOOM_SRC)")
    ap.add_argument("--allow", action="append", help="glob of repo paths allowed to hold g-loom bytes")
    a = ap.parse_args(argv)
    if not (a.gloom or os.environ.get("GLOOM_SRC")):
        print("loom-copies: cannot run: no g-loom clone named; pass --gloom PATH or set GLOOM_SRC")
        return CANNOT_RUN
    gloom = Path(a.gloom or os.environ["GLOOM_SRC"]).expanduser()
    findings, why = run(Path(a.repo), gloom, a.allow)
    if why:
        print(f"loom-copies: cannot run: {why}")
        return CANNOT_RUN
    for f in findings:
        print(f)
    if findings:
        print(f"loom-copies: {len(findings)} finding(s)")
        return 1
    print("loom-copies: met")
    return 0


if __name__ == "__main__":
    sys.exit(main())
