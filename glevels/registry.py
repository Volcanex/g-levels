import datetime
import os
import re
import fnmatch
import subprocess
import tomllib
from pathlib import Path

from . import config

# The old single-registry root: GLEVELS_ROOT (Baseline's b-levels) or this checkout. Packs replace it;
# it stays for callers that still read it.
ROOT = Path(os.environ.get("GLEVELS_ROOT") or config.LEGACY_ROOT)
RESULTS = ("met", "attempted", "waived", "impossible")
GATE_FIELDS = ("id", "version", "kind", "principle", "guidance", "sensor", "pass", "remediation", "origin", "written_against")
KINDS = ("correcting", "design")
TRIGGERS = ("deploy", "every-run", "milestone", "on-demand")
SENSORS = {"command": "run", "review": "rubric", "hook": "hook"}
DESIGN_FIELDS = {"generators", "judge", "saturation", "probe", "budget"}
# A retired gate or charter keeps its file as the record of what it held and why it went. A retired
# charter is not loaded, so nothing it pinned fires or reads as silent. A retired gate names its date,
# the reason, the gate that took its place (or "none") and who decided.
RETIRED_FIELDS = ("date", "reason", "replaced_by", "by")
SKILLS = Path(os.environ.get("GLEVELS_SKILLS", Path.home() / ".agents" / "skills"))
# The universal half of every sensor. Structure is strict, judgement stays fuzzy, and this
# question is the one judgement every gate shares.
HONESTY = ("Did the work meet the principle, or only the sensor? If you changed the check, the "
           "threshold, the test or what it reads instead of the work, that is a catch, not a pass.")


PREFIX = {"correcting": "correct", "design": "design"}
ID = re.compile(r"^(correct|design)\.[a-z0-9-]+\.[a-z0-9-]+$")
# Ids defined by two loaded packs: the first pack wins and lint reports the rest.
DUPLICATES = []


def _packs(root):
    return [config.Pack.at(root)] if root is not None else config.active().packs


def load_gates(root=None):
    """Every gate in the loaded packs (or in one registry directory), each tagged with its pack."""
    gates = {}
    for pack in _packs(root):
        for p in sorted((pack.dir / "gates").glob("*.toml")):
            g = tomllib.loads(p.read_text())
            g["_file"], g["_pack"], g["_pack_dir"] = p.stem, pack.name, str(pack.dir)
            if g["id"] in gates:
                DUPLICATES.append(f"gate {g['id']}: defined in packs {gates[g['id']]['_pack']} and {pack.name}")
                continue
            gates[g["id"]] = g
    return gates


def load_charters(root=None, retired=False):
    """The live charters, or with retired=True the retired ones only."""
    out = {}
    for pack in _packs(root):
        for p in sorted((pack.dir / "charters").glob("*.toml")):
            c = tomllib.loads(p.read_text())
            if bool(c.get("retired")) != retired:
                continue
            c["_pack"] = pack.name
            if c["id"] in out:
                DUPLICATES.append(f"charter {c['id']}: defined in packs {out[c['id']]['_pack']} and {pack.name}")
                continue
            out[c["id"]] = c
    return out


def declared(repo, design=False):
    """The charters a checkout declares it holds, or None when it says nothing. Read from
    .glevels/config.toml `charters`, else pyproject [tool.glevels] or [tool.gcore] `charters`. With
    design=True, a repo that declares only a `design` holds `look` (the fallback after legacy listings)."""
    repo = Path(repo)
    try:
        doc = tomllib.loads((repo / ".glevels" / "config.toml").read_text())
        if doc.get("charters") is not None:
            return list(doc["charters"])
    except (OSError, tomllib.TOMLDecodeError):
        pass
    try:
        tool = tomllib.loads((repo / "pyproject.toml").read_text()).get("tool", {})
    except (OSError, tomllib.TOMLDecodeError):
        return None
    for key in ("glevels", "gcore"):
        if isinstance(tool.get(key), dict) and tool[key].get("charters") is not None:
            return list(tool[key]["charters"])
    if design and isinstance(tool.get("gcore"), dict) and tool["gcore"].get("design"):
        return ["look"]
    return None


_URL = re.compile(r"^\s*url\s*=\s*(\S+)", re.M)


def _remote_name(repo):
    """The origin repo name, read from .git/config without running git (lint reads dozens of checkouts)."""
    try:
        text = (Path(repo) / ".git" / "config").read_text()
    except OSError:
        return None
    m = _URL.search(text.split('[remote "origin"]', 1)[1]) if '[remote "origin"]' in text else None
    return m.group(1).rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1].removesuffix(".git") if m else None


_INDEX = {}


def declared_index():
    """{repo name: declared charters} for every checkout the instance's `repos` globs reach. A clone keeps
    its origin's name (gsp-fasra-bake is gsp-fasra); the first checkout that declares something wins."""
    cfg = config.active()
    key = (tuple(cfg.repos), cfg.instance)
    if key in _INDEX:
        return _INDEX[key]
    import glob
    index = {}
    for pattern in cfg.repos:
        for d in sorted(glob.glob(pattern)):
            d = Path(d)
            try:
                if not (d / ".git").exists():
                    continue
            except OSError:
                continue
            try:
                own = tomllib.loads((d / ".glevels" / "config.toml").read_text()).get("instance")
            except (OSError, tomllib.TOMLDecodeError):
                own = None
            if own and own != cfg.instance:
                continue  # another instance's repo (a client checkout on this machine) answers to its own config
            names = {d.name, _remote_name(d) or d.name}
            got = declared(d)
            for n in names:
                if got is not None and n not in index:
                    index[n] = got
    _INDEX[key] = index
    return index


def seconds(value):
    """A timeout must be a positive number of seconds (true and false are not numbers here)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def retired_problems(entry, label, gates):
    """What a retired gate or charter is missing: every RETIRED_FIELDS entry, and a replacement that exists."""
    r = entry.get("retired")
    if not isinstance(r, dict):
        return [f"{label}: retired must be a table with {', '.join(RETIRED_FIELDS)}"]
    out = [f"{label}: retired is missing {f}" for f in RETIRED_FIELDS if not r.get(f)]
    if r.get("replaced_by") and r["replaced_by"] != "none" and r["replaced_by"] not in gates:
        out.append(f"{label}: retired names replacement {r['replaced_by']}, which is not a gate")
    return out


def repo_of(path, charters=None):
    """The git top of path. Outside git, the directory a charter's dirs glob names (so ~/research/svea/x
    is the svea sweep under dirs = ["~/research/*"]), else the path itself."""
    path = Path(path).resolve()
    try:
        top = subprocess.run(["git", "-C", str(path if path.is_dir() else path.parent), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, check=True).stdout.strip()
        return Path(top)
    except subprocess.CalledProcessError:
        root = dir_root(path, charters or {})
        return root or (path if path.is_dir() else path.parent)


def _dir_globs(charter):
    return [Path(os.path.expanduser(d)) for d in charter.get("dirs", [])]


def dir_root(path, charters):
    """The ancestor of path (or path) that some charter's dirs glob matches, one segment per glob part."""
    parts = Path(path).parts
    for c in charters.values():
        for g in _dir_globs(c):
            n = len(g.parts)
            if len(parts) >= n and fnmatch.fnmatch(str(Path(*parts[:n])), str(g)):
                return Path(*parts[:n])
    return None


def main_name(repo):
    """A linked worktree's charter is its main repo's: wing-wt-aero is wing."""
    try:
        common = subprocess.run(["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return repo.name
    common = Path(common)
    return common.parent.name if common.name == ".git" else repo.name


def origin_name(repo):
    """The repo a plain clone was made from: bt-clones/x/repo cloned from g-studio is g-studio."""
    try:
        url = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"],
                             capture_output=True, text=True, check=True).stdout.strip()
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    if Path(url).is_dir():
        return main_name(Path(url))
    name = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return name.removesuffix(".git") or None


def chain(charter_id, charters):
    """The charter and everything it extends, broadest first."""
    out, seen = [], set()

    def walk(cid):
        if cid in seen:
            return
        seen.add(cid)
        for parent in charters[cid].get("extends", []):
            walk(parent)
        out.append(charters[cid])

    walk(charter_id)
    return out


def base_charters(charters):
    """The charters every repo of the instance holds: the config's `base`, else any naming repos = ["*"]."""
    base = [c for c in config.active().base if c in charters]
    return base or [c["id"] for c in charters.values() if "*" in c.get("repos", [])][:1]


def charters_for(repo_name, charters, repo=None):
    """Every narrowest charter the repo declares (or, for a repo that declares nothing, every narrowest
    charter whose legacy `repos` names it), else those whose dirs name this directory, else the base.
    Two charters can tie (g-engine for v2/, g-engine-3 for v3/): both hold, and each gate's paths say
    where it fires. Picking one would silence the other's gates. Narrowest means no descendant of it is
    named too: fasra-move and fasra-chat sit on separate branches at different depths, and the deeper one
    is no narrower than the other."""
    decl = declared(repo) if repo is not None else None
    if decl is None:
        decl = declared_index().get(repo_name)
    named = [charters[c] for c in decl if c in charters] if decl is not None else []
    if not named:
        named = [c for c in charters.values() if repo_name in c.get("repos", [])]
        if not named and repo is not None:
            named = [charters[c] for c in (declared(repo, design=True) or []) if c in charters]
    if repo is not None:
        named += [c for c in charters.values() if c not in named and any(len(g.parts) == len(Path(repo).parts)
                  and fnmatch.fnmatch(str(repo), str(g)) for g in _dir_globs(c))]
    if named:
        wider = {a["id"] for c in named for a in chain(c["id"], charters)[:-1]}
        return [c["id"] for c in named if c["id"] not in wider]
    return base_charters(charters)


def charter_for(repo_name, charters, repo=None):
    """The first of charters_for, or None."""
    return next(iter(charters_for(repo_name, charters, repo)), None)


def covers(rel, globs):
    """True if rel matches a glob, or is a directory some glob reaches into."""
    if not rel:
        return True
    parts = rel.split("/")
    for g in globs:
        if fnmatch.fnmatch(rel, g):
            return True
        gp = g.split("/")
        for a, b in zip(parts, gp):
            if b == "**":
                return True
            if not fnmatch.fnmatch(a, b):
                break
        else:
            if len(gp) > len(parts):
                return True
    return False


def in_scope(repo, rel, charters):
    """Gate entries that apply at repo/rel, with the narrowest charter winning per gate."""
    name = main_name(repo)
    if (declared(repo) is None and name not in declared_index()
            and not any(name in c.get("repos", []) for c in charters.values())):
        # A clone in a directory no charter names keeps the charter of the repo it came from.
        name = origin_name(repo) or name
    tied = charters_for(name, charters, repo)
    if not tied:
        return None, []
    # The base first, shared ancestors next, the tied charters last, so an ancestor never undoes a
    # narrower entry.
    order = []
    for cid in base_charters(charters):
        order += [c for c in chain(cid, charters) if c not in order]
    for cid in tied:
        order += [c for c in chain(cid, charters)[:-1] if c not in order]
    order += [charters[cid] for cid in tied if charters[cid] not in order]
    entries = {}
    exceptions = []
    for c in order:
        for e in c.get("gates", []):
            entries[e["id"]] = dict(e, charter=c["id"])
        exceptions += [dict(x, charter=c["id"]) for x in c.get("exceptions", [])]
    # Named for the tied charter with the most gates of its own at this path, so v2/ reads g-engine.
    cid = max(tied, key=lambda t: sum(covers(rel, e.get("paths", ["**"])) for e in charters[t].get("gates", [])))
    scoped = []
    for e in entries.values():
        if not covers(rel, e.get("paths", ["**"])):
            continue
        waiver = next((x for x in exceptions if x["gate"] == e["id"]
                       and x.get("repo", repo.name) in (repo.name, "*")
                       and covers(rel, x.get("paths", ["**"]))), None)
        scoped.append(dict(e, waiver=waiver))
    return cid, scoped


def lint(gates, charters, today=None, retired=None):
    """Problems and warnings. retired: the retired charters (load_charters(retired=True)), checked for their record."""
    today = today or datetime.date.today().isoformat()
    problems, warnings = [], []
    for gid, g in gates.items():
        if not ID.match(gid):
            problems.append(f"gate {gid}: id must be kind.domain.name, kind correct or design")
        elif gid.split(".")[0] != PREFIX.get(g.get("kind")):
            problems.append(f"gate {gid}: id prefix does not match kind {g.get('kind')}")
        if g.get("_file", gid) != gid:
            problems.append(f"gate {gid}: file must be named {gid}.toml")
        missing = [f for f in GATE_FIELDS if f not in g]
        if missing:
            problems.append(f"gate {gid}: missing {', '.join(missing)}")
        if g.get("kind") not in KINDS:
            problems.append(f"gate {gid}: kind must be one of {KINDS}")
        if g.get("trigger", "every-run") not in TRIGGERS:
            problems.append(f"gate {gid}: trigger must be one of {TRIGGERS}")
        if g.get("kind") == "design" and not DESIGN_FIELDS <= set(g):
            problems.append(f"gate {gid}: a design gate names its {', '.join(sorted(DESIGN_FIELDS))}")
        s = g.get("sensor", {})
        if s.get("type") not in SENSORS:
            problems.append(f"gate {gid}: sensor type must be one of {tuple(SENSORS)}")
        elif not isinstance(s.get("report", False), bool):
            problems.append(f"gate {gid}: sensor report must be true or false")
        elif SENSORS[s["type"]] not in s:
            problems.append(f"gate {gid}: {s['type']} sensor needs {SENSORS[s['type']]}")
        for field, table in (("waivable", g), ("auto_waive", g), ("reuse", s)):
            if not isinstance(table.get(field, True), bool):
                problems.append(f"gate {gid}: {field} must be true or false")
        if "skill" in g and SKILLS.is_dir() and not (SKILLS / g["skill"] / "SKILL.md").exists():
            problems.append(f"gate {gid}: skill {g['skill']} not found in {SKILLS}")
    pinned = {e["id"] for c in charters.values() for e in c.get("gates", [])}
    for gid, g in gates.items():
        if "retired" in g:
            problems += retired_problems(g, f"gate {gid}", gates)
            if gid in pinned:
                problems.append(f"gate {gid}: retired, but a live charter still pins it")
        elif gid not in pinned and g.get("kind") != "design":
            warnings.append(f"gate {gid}: no charter pins it, so it never fires")
    for cid, c in (retired or {}).items():
        problems += retired_problems(c, f"charter {cid}", gates)
    index = declared_index()
    for name in sorted({n for c in charters.values() for n in c.get("repos", []) if n != "*"} | set(index)):
        tied = charters_for(name, charters)
        for a, b in ((a, b) for i, a in enumerate(tied) for b in tied[i + 1:]):
            both = sorted({e["id"] for e in charters[a].get("gates", [])} & {e["id"] for e in charters[b].get("gates", [])})
            if both:
                problems.append(f"charters {a} and {b} both name {name} at the same depth and both pin "
                                f"{', '.join(both)}: one entry would silently replace the other")
    for cid, c in charters.items():
        for d in c.get("dirs", []):
            if not isinstance(d, str) or not d.startswith(("/", "~/")):
                problems.append(f"charter {cid}: dirs entry {d!r} must be an absolute or ~/ path glob")
        for parent in c.get("extends", []):
            if parent not in charters:
                problems.append(f"charter {cid}: extends unknown {parent}")
        for e in c.get("gates", []):
            g = gates.get(e["id"])
            if g is None:
                problems.append(f"charter {cid}: unknown gate {e['id']}")
            elif e.get("version") != g.get("version"):
                problems.append(f"charter {cid}: pins {e['id']} v{e.get('version')}, registry has v{g.get('version')}")
            if "timeout" in e and not seconds(e["timeout"]):
                problems.append(f"charter {cid}: {e['id']} timeout {e['timeout']!r} must be a positive number of seconds")
        for x in c.get("exceptions", []):
            missing = [f for f in ("gate", "reason", "review", "approved_by") if f not in x]
            if missing:
                problems.append(f"charter {cid}: exception for {x.get('gate')} missing {', '.join(missing)}")
            elif x["gate"] not in {e["id"] for k in chain(cid, charters) for e in k.get("gates", [])}:
                problems.append(f"charter {cid}: exception for {x['gate']}, which no charter in its chain pins")
            elif str(x["review"]) < today:
                warnings.append(f"charter {cid}: exception for {x['gate']} was due for review {x['review']}")
    problems += sorted(set(DUPLICATES))
    problems += [f"config: {p}" for p in config.active().problems]
    timeouts = config.active().gate.get("timeouts", {})
    if not isinstance(timeouts, dict):
        problems.append("config: [gate.timeouts] must be a table of gate id = seconds")
        timeouts = {}
    for gid, value in sorted(timeouts.items()):
        if not seconds(value):
            problems.append(f"config: [gate.timeouts] {gid} = {value!r} must be a positive number of seconds")
        elif gid not in gates:
            warnings.append(f"config: [gate.timeouts] names {gid}, which no loaded pack defines")
    # Membership is declared by each repo. A charter still listing repos works for a repo that declares
    # nothing, and says so here until the repos declare it themselves.
    for cid, c in charters.items():
        listed = [n for n in c.get("repos", []) if n != "*"]
        if listed:
            warnings.append(f"charter {cid}: lists repos {', '.join(listed)}; declare it in each repo instead "
                            f"(charters = [...] in pyproject [tool.gcore] or .glevels/config.toml)")
    for name, decl in sorted(index.items()):
        for cid in decl:
            if cid not in charters:
                warnings.append(f"repo {name}: declares charter {cid}, which this instance does not load")
    if index:
        held = {cid for decl in index.values() for cid in decl}
        extended = {p for c in charters.values() for p in c.get("extends", [])}
        base = set(base_charters(charters))
        for cid, c in sorted(charters.items()):
            if (cid not in held and cid not in extended and cid not in base and not c.get("dirs")
                    and not any(n != "*" and n not in index for n in c.get("repos", []))
                    and "*" not in c.get("repos", [])):
                warnings.append(f"charter {cid}: no repo declares it, so it holds nowhere")
    return problems, warnings
