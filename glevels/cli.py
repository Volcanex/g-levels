"""glevels: gates and charters. See CLAUDE.md for the model."""

import argparse
import collections
import datetime
import hashlib
import json
import os
import random
import shlex
import subprocess
import sys
from pathlib import Path

from . import config, registry, waivers
from .pages import PageInputs, uses_pages

# The instance's ledger. main() points it at the config for the repo being worked on.
LOG = config.active().ledger


def record(gate, version, charter, repo, rel, result, note="", by=None, candidate=None, **extra):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": datetime.datetime.now().isoformat(timespec="seconds"), "gate": gate, "version": version,
           "charter": charter, "repo": repo, "path": rel, "result": result, "note": note,
           "by": by or os.environ.get("GLEVELS_BY", "agent")}
    if candidate is not None:
        row["candidate"] = candidate
    row.update({k: v for k, v in extra.items() if v is not None})
    row["id"] = row_id(row)
    with LOG.open("a") as f:
        f.write(json.dumps(row) + "\n")


def row_id(row):
    return hashlib.sha1(json.dumps({k: v for k, v in row.items() if k != "id"}, sort_keys=True).encode()).hexdigest()[:8]


def rows():
    if not LOG.exists():
        return []
    out = [json.loads(line) for line in LOG.read_text().splitlines() if line.strip()]
    for r in out:
        r.setdefault("id", row_id(r))
    return out


def target(path):
    path = Path(path).resolve()
    repo = registry.repo_of(path, registry.load_charters())
    rel = "" if path == repo else str(path.relative_to(repo))
    return repo, rel


def files_under(repo, rel, globs):
    import fnmatch
    base = repo / rel if rel else repo
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "--", str(base)], capture_output=True, text=True).stdout
    return [f for f in out.splitlines() if any(fnmatch.fnmatch(f, g) for g in globs)]


def fill(cmd, **values):
    for k, v in values.items():
        cmd = cmd.replace("{" + k + "}", str(v))
    return cmd


def pack_dir(gate):
    """The directory of the pack a gate came from: {pack} in its command, GLEVELS_PACK in its env."""
    return Path(gate.get("_pack_dir") or config.LEGACY_ROOT)


def sensor_values(gate):
    return {"python": shlex.quote(sys.executable), "pack": shlex.quote(str(pack_dir(gate)))}


def candidate_id(repo):
    """Bind a review to the working files, including staged and untracked changes."""
    listed = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True)
    names = (set(os.fsdecode(name) for name in listed.stdout.split(b"\0") if name) if not listed.returncode else
             {str(p.relative_to(repo)) for p in repo.rglob("*") if p.is_file() or p.is_symlink()})
    digest = hashlib.sha256(os.fsencode(repo.resolve()))
    try:
        for name in sorted(names):
            path = repo / name
            if path.resolve() == LOG.resolve():
                continue
            digest.update(os.fsencode(name) + b"\0")
            if not path.exists() and not path.is_symlink():
                digest.update(b"deleted\0")
                continue
            digest.update(str(path.lstat().st_mode).encode() + b"\0")
            digest.update(os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes())
            digest.update(b"\0")
    except OSError:
        return None
    return digest.hexdigest()


def page_gate(gate, pages):
    """A sensor reads the repo's running pages unless it declares input = "files" (a video or source scan)."""
    return pages is not None and pages.present and uses_pages(gate["sensor"]["run"]) and gate["sensor"].get("input") != "files"


def cannot_run(code, declared):
    """The sensor could not run: its declared cannot-run exit, or the shell's 126/127 (the command, a
    repo's .venv, a tool, is missing or not executable). That is about the machine, not the work."""
    return code in (126, 127, TIMED_OUT) or (declared is not None and code == declared)


TIMED_OUT = -9999


def sensor_timeout(gate, entry=None):
    """Seconds a sensor may run. The first set of: the charter's gate entry `timeout` (that charter's scope),
    the config's [gate.timeouts] for this gate id, the gate's own [sensor] timeout, the config's
    [gate] sensor_timeout (1200). The first two let a charter or an instance give a slow suite room without
    editing the shared gate."""
    cfg = config.active().gate
    for value in ((entry or {}).get("timeout"), (cfg.get("timeouts") or {}).get(gate.get("id")),
                  gate["sensor"].get("timeout")):
        if value:
            return float(value)
    return float(cfg.get("sensor_timeout", 1200))


# `glevels gate` sets this to a function that writes one line to stderr, so a deploy shows which gate is
# running and a long sensor says it is still alive. A gate run on h printed nothing for 28 minutes (2026-12-16)
# because the report only prints once every gate is done.
PROGRESS = None
HEARTBEAT = 60


def progress(line):
    if PROGRESS is not None:
        PROGRESS(line)


def _stderr_line(line):
    print(f"glevels: {line}", file=sys.stderr, flush=True)


def shell(command, gate, entry=None, **kw):
    """Run a sensor in its own process group, so a timeout kills the test servers and browsers it started
    too (a child holding the output pipe open once hung a deploy for 50 minutes). A timeout is a sensor
    that could not run: impossible, and counted toward a crash loop. Under `glevels gate` a sensor still
    running says so every HEARTBEAT seconds."""
    import time
    p = subprocess.Popen(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True, **kw)
    limit = sensor_timeout(gate, entry)
    start = time.monotonic()
    try:
        while True:
            left = limit - (time.monotonic() - start)
            if left <= 0:
                raise subprocess.TimeoutExpired(command, limit)
            try:
                out, err = p.communicate(timeout=min(left, HEARTBEAT) if PROGRESS else left)
                return subprocess.CompletedProcess(command, p.returncode, out, err)
            except subprocess.TimeoutExpired:
                if time.monotonic() - start >= limit:
                    raise
                progress(f"  {gate.get('id', 'sensor')} still running after "
                         f"{time.monotonic() - start:.0f}s (stopped at {limit:.0f}s)")
    except subprocess.TimeoutExpired:
        import signal
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, err = p.communicate()
        return subprocess.CompletedProcess(command, TIMED_OUT, out or "",
                                           (err or "") + f"\nglevels: sensor timed out after {limit:.0f}s and was stopped")


def run_sensor(gate, entry, repo, rel, pages=None):
    """Returns (result, output): met, caught, or impossible when every failure exits with the sensor's
    cannot_run_exit. {file} runs per tracked file, or per named page when the repo supplies pages."""
    cmd = gate["sensor"]["run"]
    if page_gate(gate, pages):
        error = pages.start()
        if error:
            return "impossible", error
        targets = pages.pages if "{file}" in cmd else [None]
        runs = []
        for page in targets:
            error = pages.start()
            if error:
                return "impossible", error
            command = fill(cmd, repo=shlex.quote(str(repo)), path=shlex.quote(str(repo / rel)),
                           file=shlex.quote(page["url"]) if page else "", **sensor_values(gate))
            process = shell(command, gate, entry, cwd=repo,
                            env=dict(pages.environment(page), GLEVELS_PACK=str(pack_dir(gate))))
            label = f"{page['name']} ({page['url']})" if page else rel
            runs.append((label, process))
        error = pages.start()
        if error:
            return "impossible", error
        fails = [p for _, p in runs if p.returncode]
        cannot = gate["sensor"].get("cannot_run_exit")
        result = "met" if not fails else "impossible" if all(cannot_run(p.returncode, cannot) for p in fails) else "caught"
        runs.sort(key=lambda run: not run[1].returncode)
        return result, "\n\n".join(f"{label}\n{(p.stdout + p.stderr).strip()}" for label, p in runs)
    env = dict(os.environ, GLEVELS_PACK=str(pack_dir(gate)), GLEVELS_REPO=str(repo))
    if "{file}" in cmd:
        runs = [(f, shell(fill(cmd, file=repo / f, repo=repo, **sensor_values(gate)), gate, entry, env=env))
                for f in files_under(repo, rel, entry.get("paths", ["**"]))]
    else:
        runs = [(rel, shell(fill(cmd, repo=repo, path=repo / rel, **sensor_values(gate)), gate, entry, env=env))]
    if not runs:
        return "impossible", "no inputs"
    fails = [(f, p) for f, p in runs if p.returncode]
    report = gate["sensor"].get("report") is True
    if not fails:
        said = runs[-1][1].stdout.strip().split("\n\n")[-1] if report else ""
        return "met", said or f"{len(runs)} files"
    cannot = gate["sensor"].get("cannot_run_exit")
    result = "impossible" if all(cannot_run(p.returncode, cannot) for _, p in fails) else "caught"
    return result, "\n\n".join(f"{f}\n{(p.stdout + p.stderr).strip()[-2400 if report else -800:]}" for f, p in fails)


def cmd_check(a):
    gates, charters = registry.load_gates(), registry.load_charters()
    repo, rel = target(a.path)
    cid, scoped = registry.in_scope(repo, rel, charters)
    if cid is None:
        print("no charter covers this path")
        return 0
    triggers = set(registry.TRIGGERS) if a.all else {"every-run"}
    print(f"{repo.name}/{rel}  charter {cid}")
    with PageInputs(repo) as pages:
        return check_gates(a, gates, scoped, repo, rel, triggers, pages)


def check_gates(a, gates, scoped, repo, rel, triggers, pages):
    caught = 0
    for e in scoped:
        g = gates[e["id"]]
        if a.gate and g["id"] not in a.gate:
            continue
        if g.get("trigger", "every-run") not in triggers and not a.gate:
            continue
        tag = " (blocking)" if e.get("blocking") else ""
        review = g["sensor"]["type"] == "review"
        result = "met"
        if e["waiver"]:
            record(g["id"], g["version"], e["charter"], repo.name, rel, "waived", e["waiver"]["reason"])
            print(f"  waived     {g['id']}{tag}: {e['waiver']['reason']}")
        elif g["sensor"]["type"] == "command" or "run" in g["sensor"]:
            # A review gate with a run command has a mechanical half: it runs here, and its catch is
            # logged, then the rubric still goes to an independent reviewer.
            result, out = run_sensor(g, e, repo, rel, pages)
            if result == "met":
                if not review:
                    record(g["id"], g["version"], e["charter"], repo.name, rel, "met")
                print(f"  {'mechanical' if review else 'met       '} {g['id']}{tag}{' passed' if review else ''}")
                if page_gate(g, pages) and out:
                    print("    " + out.replace("\n", "\n    "))
            else:
                caught += result in ("caught", "impossible")
                record(g["id"], g["version"], e["charter"], repo.name, rel, result, out[:500])
                print(f"  {result:<10} {g['id']}{tag}\n    fix: {g['remediation'].strip()}\n    {out.replace(chr(10), chr(10) + '    ')}")
        elif not review:
            print(f"  hook       {g['id']}{tag}: enforced at tool time by {g['sensor']['hook']}")
        if review and not e["waiver"]:
            if result == "met":
                candidate = candidate_id(repo)
                verdict = next((r for r in reversed(rows()) if candidate is not None
                                and r.get("candidate") == candidate and r["gate"] == g["id"]
                                and r["version"] == g["version"] and r["charter"] == e["charter"]
                                and r["repo"] == repo.name and r["path"] == rel
                                and r["by"] in ("reviewer", "gabriel") and r["result"] in registry.RESULTS), None)
                if verdict is None:
                    result, note = "attempted", f"missing independent review for {g['id']} on this candidate"
                    record(g["id"], g["version"], e["charter"], repo.name, rel, result, note,
                           by="agent", candidate=candidate)
                else:
                    result, note = verdict["result"], verdict["note"]
                caught += result == "impossible" or bool(e.get("blocking") and result != "met")
                print(f"  {result:<10} {g['id']}{tag}: {note}")
            print(f"  review     {g['id']}{tag}: {g['sensor']['rubric'].strip()}\n"
                  f"    then: glevels record {g['id']} met|attempted|impossible {a.path} --by reviewer --honest \"...\"")
    print(f"\nEvery gate: {registry.HONESTY}")
    return 1 if caught else 0


# --- glevels gate: the enforcement primitive -------------------------------------------------------

def git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def repo_name(repo):
    """The repo a checkout is, wherever it sits: a worktree or a scratch clone of g-studio is g-studio,
    so its results and waivers are g-studio's."""
    return registry.origin_name(repo) or registry.main_name(repo)


def gate_candidate(repo):
    """The commit's tree (a merge or rebase with the same tree reuses its results), with a digest of the
    working changes when the checkout is dirty."""
    tree = git(repo, "rev-parse", "HEAD^{tree}") or "no-commit"
    dirty = git(repo, "status", "--porcelain", "--untracked-files=no")
    return tree if not dirty else f"{tree}+{(candidate_id(repo) or 'dirty')[:12]}"


def changed_files(repo, spec):
    out = git(repo, "diff", "--name-only", spec)
    if out is None:
        sys.exit(f"glevels gate: cannot diff {spec} in {repo}")
    return [f for f in out.splitlines() if f]


def touches(entry, files):
    import fnmatch
    globs = entry.get("paths", ["**"])
    return any(fnmatch.fnmatch(f, g) or registry.covers(f, [g]) for f in files for g in globs)


def selected_gates(a, gates, scoped, files):
    triggers = set(registry.TRIGGERS) if a.all else {"every-run", "milestone"}
    if files is None:
        triggers.add("deploy")
    out = []
    for e in scoped:
        g = gates.get(e["id"])
        if g is None or g["sensor"]["type"] == "hook" or "retired" in g:
            continue
        if a.blocking and not e.get("blocking"):
            continue
        if a.gate and e["id"] not in a.gate:
            continue
        if not a.gate and g.get("trigger", "every-run") not in triggers:
            continue
        if files is not None and not touches(e, files):
            continue
        out.append((e, g))
    return out


def skip_help(name, candidate, why, gates):
    """How to write the skip that was meant, with the gates that last stopped this very tree filled in."""
    last = {r["gate"]: r["result"] for r in rows()
            if r.get("mode") == "gate" and r["repo"] == name and r.get("candidate") == candidate}
    stopped = [g for g, result in last.items()
               if result in ("caught", "impossible") and g in gates and waivers.waivable(gates[g])]
    text = "GLEVELS_SKIP names the gates it skips; every other gate still runs. Nothing was skipped.\n"
    if stopped:
        return text + f"These stopped this tree last time:\n  GLEVELS_SKIP={shlex.quote(','.join(stopped) + ': ' + why)} <the same command>"
    return text + ("  GLEVELS_SKIP=\"<gate>[,<gate>]: why\" <the same command>\n"
                   "No gate has stopped this tree yet: run without GLEVELS_SKIP first to see which do.")


def cmd_gate(a):
    """Run a repo's gates over whole inputs, as a push hook or deploy step does. Exit 1 when a blocking
    gate is caught or impossible, 0 when everything blocking is met or waived."""
    cfg = config.active()
    repo = registry.repo_of(Path(a.repo).resolve())
    name = repo_name(repo)
    if cfg.problems:
        for p in cfg.problems:
            print(f"glevels gate: {p}", file=sys.stderr)
        return 2
    gates, charters = registry.load_gates(), registry.load_charters()
    cid, scoped = registry.in_scope(repo, "", charters)
    if cid is None:
        print(f"{name}: no charter holds this repo, nothing to enforce. Declare one: charters = [...] "
              f"in pyproject [tool.gcore] or .glevels/config.toml")
        return 0
    files = changed_files(repo, a.changed) if a.changed else None
    picked = selected_gates(a, gates, scoped, files)
    candidate = gate_candidate(repo)
    by = os.environ.get("GLEVELS_BY", "gate")
    skip = os.environ.get("GLEVELS_SKIP", "").strip()
    if skip:
        named, why, error = waivers.parse_skip(skip, gates)
        if error:
            print(f"glevels gate: {error}\n{skip_help(name, candidate, why or skip, gates)}", file=sys.stderr)
            return 2
    print(f"{name}  charter {cid}  instance {cfg.instance}  candidate {candidate[:12]}  "
          f"{len(picked)} gate(s){' (blocking)' if a.blocking else ''}{' for ' + a.changed if a.changed else ''}")
    if skip:
        hit = [(e, g) for e, g in picked if g["id"] in named]
        for e, g in hit:
            record(g["id"], g["version"], e["charter"], name, "", "waived", why, by=by, candidate=candidate,
                   mode="gate", waiver={"scope": "candidate", "kind": "skip", "auto": False})
        if hit:
            ids = ", ".join(g["id"] for _, g in hit)
            waivers.alert(cfg, f"glevels: {name} skipped {ids}", f"by {by}: {why}")
            print(f"SKIPPED {ids} on {name}@{candidate[:12]} by {by}: {why}\n"
                  f"  Recorded and alerted; the other gates still run. Tell the operator in your report.")
    log = rows()
    report, blocked, notes = [], [], []
    global PROGRESS
    PROGRESS = None if os.environ.get("GLEVELS_PROGRESS") == "0" else _stderr_line
    import time
    with PageInputs(repo) as pages:
        for i, (e, g) in enumerate(picked, 1):
            gid, blocking = g["id"], bool(e.get("blocking"))
            started = time.monotonic()
            past = [r for r in log if r.get("mode") == "gate" and r["gate"] == gid and r["version"] == g["version"]
                    and r["repo"] == name and r.get("candidate") == candidate and r["result"] == "met"
                    and g["sensor"].get("reuse") is not False]
            mechanical = g["sensor"]["type"] == "command" or "run" in g["sensor"]
            w = waivers.active(log, gid, g["version"], name, candidate) if waivers.waivable(g) else None
            if e["waiver"]:
                result, detail = "waived", f"charter exception: {e['waiver']['reason']}"
            elif w is not None:
                result, detail = "waived", f"{w['waiver'].get('kind', 'manual')} by {w.get('by')}: {w.get('note')}"
            elif not mechanical:
                result, detail = "review", "needs an independent reviewer (glevels brief --review); not run at deploy"
            elif past:
                result, detail = "met", (past[-1].get("note") if g["sensor"].get("report") is True else None) \
                    or "already met on this tree"
            else:
                progress(f"[{i}/{len(picked)}] {gid} running")
                result, out = run_sensor(g, e, repo, "", pages)
                detail = out
                sig = waivers.signature(out) if result == "caught" else None
                record(gid, g["version"], e["charter"], name, "", result,
                       (out or "")[:2000 if result == "met" and g["sensor"].get("report") is True else 500], by=by,
                       candidate=candidate, mode="gate", sig=sig)
                log = rows()
                if result in ("caught", "impossible"):
                    history = [r for r in log if r["gate"] == gid and r["repo"] == name
                               and r["version"] == g["version"]]
                    hit = waivers.auto(history, g, cfg)
                    if hit:
                        kind, why = hit
                        days = int(cfg.auto_waive.get("days", 7))
                        end = waivers.until(days)
                        record(gid, g["version"], e["charter"], name, "", "waived", why, by="glevels",
                               candidate=candidate, mode="gate",
                               waiver={"scope": "until", "until": end, "kind": kind, "auto": True})
                        log = rows()
                        waivers.alert(cfg, f"glevels: {gid} waived itself on {name}", f"{kind}: {why}. "
                                      f"Until {end} or a new gate version. Last output: {(out or '')[:300]}")
                        notes.append(waivers.announce(gid, name, candidate, "glevels", kind, why, end))
                        detail = f"{result}, then waived itself ({kind}): {why}\n{out}"
                        result = "waived"
            report.append((gid, blocking, result, detail))
            progress(f"[{i}/{len(picked)}] {gid} {result} ({time.monotonic() - started:.0f}s)")
            if blocking and result in ("caught", "impossible"):
                blocked.append(gid)
    PROGRESS = None
    width = max((len(r[0]) for r in report), default=10)
    for gid, blocking, result, detail in report:
        print(f"  {result:<10} {gid:<{width}}{'  (blocking)' if blocking else ''}")
        if result == "met" and gates[gid]["sensor"].get("report") is True:
            print("    " + (detail or "").replace("\n", "\n    "))
        if result in ("caught", "impossible") or (result == "waived" and detail):
            text = (detail or "").strip()
            if result != "waived":
                g = gates[gid]
                text = f"fix: {' '.join(g['remediation'].split())}\n{text[-2500:]}"
            print("    " + text[:3000].replace("\n", "\n    "))
    live = [r for r in waivers.listing(rows(), name)]
    if live:
        print("\nLive waivers on this repo (tell the operator):")
        for r in live:
            w = r["waiver"]
            print(f"  {r['gate']}: {w.get('kind')} by {r.get('by')} {r['ts']}"
                  f"{' until ' + w['until'] if w.get('until') else ' for ' + (r.get('candidate') or '')[:12]}: {r.get('note')}")
    for n in notes:
        print(n)
    if a.json:
        print(json.dumps({"repo": name, "charter": cid, "candidate": candidate, "blocked": blocked,
                          "gates": [{"gate": g, "blocking": b, "result": r} for g, b, r, _ in report]}))
    if blocked:
        print(f"\nBLOCKED by {len(blocked)} gate(s): {', '.join(blocked)}\nFix the work and run again.")
        open_to = [b for b in blocked if waivers.waivable(gates[b])]
        if open_to:
            print(f"If a gate should not hold this change, waive it with a reason, which is recorded and shown "
                  f"to the operator:\n"
                  f"  glevels waive <gate> --repo {shlex.quote(str(repo))} --reason \"why\"\n"
                  f"or, for this push or deploy: GLEVELS_SKIP=\"{','.join(open_to)}: why\" <the same command>")
        return 1
    print("\nclear" + (" (with waivers)" if any(r[2] == "waived" for r in report) else ""))
    return 0


def cmd_waive(a):
    """An orchestrator's override: this gate does not hold this commit (or, with --days, this repo for a while)."""
    cfg = config.active()
    gates, charters = registry.load_gates(), registry.load_charters()
    if a.gate not in gates:
        sys.exit(f"unknown gate {a.gate}")
    if not waivers.waivable(gates[a.gate]):
        sys.exit(f"{a.gate} cannot be waived. {' '.join(gates[a.gate]['remediation'].split())}")
    if len(a.reason.strip()) < 8:
        sys.exit("--reason must say why, in words the operator will read")
    repo = registry.repo_of(Path(a.repo).resolve())
    name = repo_name(repo)
    cid, scoped = registry.in_scope(repo, "", charters)
    entry = next((e for e in scoped if e["id"] == a.gate), None)
    g = gates[a.gate]
    candidate = gate_candidate(repo)
    by = a.by or os.environ.get("GLEVELS_BY", "agent")
    if a.days:
        if not 0 < a.days <= 30:
            sys.exit("--days is 1 to 30; a longer waiver is a charter exception Gabriel approves")
        waiver = {"scope": "until", "until": waivers.until(a.days), "kind": "manual", "auto": False}
    else:
        waiver = {"scope": "candidate", "kind": "manual", "auto": False}
    record(a.gate, g["version"], entry["charter"] if entry else cid, name, "", "waived", a.reason, by=by,
           candidate=candidate, mode="gate", waiver=waiver)
    waivers.alert(cfg, f"glevels: {a.gate} waived on {name}", f"by {by}: {a.reason}")
    print(waivers.announce(a.gate, name, candidate, by, "manual", a.reason,
                           waiver.get("until") or "candidate"))
    if entry is None:
        print(f"note: {a.gate} is not in scope on {name} (charter {cid}); the waiver is recorded anyway")
    return 0


def cmd_unwaive(a):
    gates = registry.load_gates()
    if a.gate not in gates:
        sys.exit(f"unknown gate {a.gate}")
    repo = registry.repo_of(Path(a.repo).resolve())
    name = repo_name(repo)
    record(a.gate, gates[a.gate]["version"], "", name, "", "unwaived", a.reason or "", by=a.by, mode="gate")
    print(f"unwaived {a.gate} on {name}: it holds again")
    return 0


def cmd_waivers(a):
    name = a.repo_name
    if name and Path(name).is_dir():
        name = repo_name(registry.repo_of(Path(name).resolve()))
    live = waivers.listing(rows(), name)
    if not live:
        print("no live waivers")
    for r in live:
        w = r["waiver"]
        scope = f"until {w['until']}" if w.get("until") else f"for {(r.get('candidate') or '')[:12]}"
        print(f"{r['ts']}  {r['repo']:16} {r['gate']:40} {w.get('kind'):10} by {r.get('by')} {scope}\n    {r.get('note')}")
    return 0


def cmd_pack(a):
    cfg = config.active()
    if a.action == "list":
        print(f"instance {cfg.instance}  ledger {cfg.ledger}  config {', '.join(cfg.sources) or '(defaults)'}")
        for p in cfg.packs:
            print(f"  {p.name:12} {p.version:10} {p.dir}")
        for p in cfg.problems:
            print(f"  problem: {p}")
        return 1 if cfg.problems else 0
    # vendor: copy a pack into a repo, pinned, with a VENDOR.json naming where and which version it came from
    import shutil
    src, dest = Path(a.src).expanduser().resolve(), Path(a.dest).expanduser().resolve()
    pack = config.Pack.at(src)
    if not (src / "pack.toml").exists():
        sys.exit(f"{src} has no pack.toml")
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
    top = git(src, "rev-parse", "--show-toplevel")
    files = {str(p.relative_to(dest)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(dest.rglob("*")) if p.is_file()}
    (dest / "VENDOR.json").write_text(json.dumps({
        "pack": pack.name, "version": pack.version,
        "repo": git(src, "remote", "get-url", "origin") or str(src),
        "path": str(src.relative_to(top)) if top else ".", "sha": git(src, "rev-parse", "HEAD"),
        "files": files}, indent=1) + "\n")
    print(f"vendored pack {pack.name} {pack.version} into {dest} ({len(files)} files)")
    return 0


def cmd_record(a):
    gates, charters = registry.load_gates(), registry.load_charters()
    if a.gate not in gates:
        sys.exit(f"unknown gate {a.gate}")
    if a.result in ("attempted", "impossible") and not a.note:
        sys.exit(f"{a.result} needs --note saying what is missing or why")
    if a.result in ("met", "attempted") and not a.honest:
        sys.exit(f"{a.result} needs --honest: one line on how you know the principle holds, not just the sensor.\n"
                 f"{registry.HONESTY}")
    repo, rel = target(a.path)
    cid, scoped = registry.in_scope(repo, rel, charters)
    entry = next((e for e in scoped if e["id"] == a.gate), None)
    if entry is None:
        sys.exit(f"{a.gate} is not in scope at {a.path} (charter {cid})")
    note = " | ".join(x for x in (a.note, a.honest and f"honest: {a.honest}") if x)
    candidate = candidate_id(repo) if gates[a.gate]["sensor"]["type"] == "review" else None
    record(a.gate, gates[a.gate]["version"], entry["charter"], repo.name, rel, a.result, note, by=a.by,
           candidate=candidate)
    if a.result == "impossible":
        print("recorded. impossible does not ship: tell Gabriel, or raise it at charter review if the charter allows")
    return 0


def cmd_status(a):
    """Latest result per in-scope gate. A gate with no result is the one failure: silence."""
    gates, charters = registry.load_gates(), registry.load_charters()
    repo, rel = target(a.path)
    cid, scoped = registry.in_scope(repo, rel, charters)
    latest = {}
    for r in rows():
        if r["repo"] == repo.name and (not rel or r["path"].startswith(rel)):
            latest[r["gate"]] = r
    silent = 0
    print(f"{repo.name}/{rel}  charter {cid}")
    for e in scoped:
        r = latest.get(e["id"])
        trig = gates[e["id"]].get("trigger", "every-run")
        if r is None:
            silent += trig == "every-run" and gates[e["id"]]["sensor"]["type"] != "hook"
        print(f"  {r['result'] if r else 'silent':10} {e['id']:24} {trig:10} {r['ts'] if r else ''}")
    return 1 if silent else 0


def cmd_counts(a):
    """Counts go up: per charter, gate and repo. Notes stay at the gate (glevels notes)."""
    c = collections.defaultdict(collections.Counter)
    for r in rows():
        if a.charter and r["charter"] != a.charter:
            continue
        key = (r["charter"], r["gate"], r["repo"])
        if r["result"] == "grade":
            c[key]["graded"] += 1
            c[key]["agreed"] += r["note"].startswith("agree")
        else:
            c[key][r["result"]] += 1
    cols = ("caught",) + registry.RESULTS
    print(f"{'charter':14} {'gate':36} {'repo':14} " + " ".join(f"{x:>10}" for x in cols) + "      taste")
    for (ch, g, rp), n in sorted(c.items()):
        taste = f"{n['agreed']}/{n['graded']}" if n["graded"] else "-"
        print(f"{ch:14} {g:36} {rp:14} " + " ".join(f"{n[x]:>10}" for x in cols) + f" {taste:>10}")
    print("\ntaste = Gabriel agreed with the gate's verdict / results he graded (glevels sample).")
    return 0


def cmd_notes(a):
    for r in rows():
        if r["gate"] == a.gate and r["note"] and (not a.repo or r["repo"] == a.repo):
            print(f"{r['ts']}  {r['repo']}/{r['path']}  {r['result']}: {r['note']}")
    return 0


def cmd_gates(a):
    for g in registry.load_gates().values():
        print(f"{g['id']:36} v{g['version']}  {g.get('trigger', 'every-run'):10} "
              f"{g['sensor']['type']:8} {g['principle'].strip().splitlines()[0]}")
    return 0


def cmd_show(a):
    gates, charters = registry.load_gates(), registry.load_charters()
    item = gates.get(a.id) or charters.get(a.id)
    if item is None:
        sys.exit(f"no gate or charter {a.id}")
    print(json.dumps({k: v for k, v in item.items() if not k.startswith("_")}, indent=2, default=str))
    return 0


def gate_block(g, entry=None):
    lines = [f"### {g['id']}" + (" (blocking)" if entry and entry.get("blocking") else "")]
    lines.append(f"Principle: {' '.join(g['principle'].split())}")
    if g.get("skill"):
        lines.append(f"Load the {g['skill']} skill before starting.")
    lines.append(f"Guidance: {' '.join(g['guidance'].split())}")
    lines.append(f"Passes when: {' '.join(g['pass'].split())}")
    s = g["sensor"]
    if s["type"] == "command":
        lines.append(f"Checked by: `glevels check <path> --gate {g['id']}`. Run it before reporting done and fix every catch.")
    elif s["type"] == "review":
        lines.append(f"Checked by an independent reviewer, not you, against: {' '.join(s['rubric'].split())}")
    else:
        lines.append(f"Enforced at tool time by a hook: {s['hook']}")
    if entry and entry.get("paths"):
        lines.append(f"Applies to: {', '.join(entry['paths'])}")
    return "\n".join(lines)


def cmd_brief(a):
    """Gate guidance for a subagent brief. The orchestrator pastes it in and later runs the review."""
    gates, charters = registry.load_gates(), registry.load_charters()
    picked = {}
    for cid in a.charter or []:
        if cid not in charters:
            sys.exit(f"no charter {cid}")
        for c in registry.chain(cid, charters):
            for e in c.get("gates", []):
                picked[e["id"]] = e
    for gid in a.gate or []:
        if gid not in gates:
            sys.exit(f"no gate {gid}")
        picked.setdefault(gid, {"id": gid})
    if not picked:
        sys.exit("name at least one --charter or --gate")
    if a.review:
        print(f"## Independent review of {a.review}\n")
        print("You did not do this work. Judge it, do not fix it. For each gate, read the work and the brief, "
              "then record one result with your evidence. Ask of the worker's claims: "
              + registry.HONESTY + "\n")
        for gid, e in picked.items():
            g = gates[gid]
            if g["sensor"]["type"] != "review":
                continue
            print(f"### {gid}\nRubric: {' '.join(g['sensor']['rubric'].split())}\n"
                  f"Record: `glevels record {gid} met|attempted|impossible {a.review} --by reviewer "
                  f"--honest \"<evidence>\" [--note \"<what is missing>\"]`\n")
        return 0
    print("## Gates on this work\n")
    print("Your work is checked against these gates. Meet the principle, not just the check: "
          + registry.HONESTY + " If a gate can't be met here, say so with the reason: that is a result, not a failure. "
          "Silence is the only failure.\n")
    for gid, e in picked.items():
        print(gate_block(gates[gid], e) + "\n")
    print("Report one line per gate at the end: id, met, attempted, impossible or not run, and why.")
    return 0


def cmd_sample(a):
    """Human taste sampling: show a few recent verdicts for Gabriel to grade."""
    graded = {r["note"].split(" ", 2)[1] for r in rows() if r["result"] == "grade" and len(r["note"].split()) > 1}
    pool = [r for r in rows() if r["result"] in ("met", "attempted", "caught", "impossible")
            and r["id"] not in graded and (not a.gate or r["gate"] == a.gate)]
    pool = pool[-200:]
    for r in random.sample(pool, min(a.n, len(pool))):
        print(f"{r['id']}  {r['gate']}  {r['repo']}/{r['path']}  {r['result']}  by {r.get('by', '?')}  {r['ts']}")
        if r["note"]:
            print(f"    {' '.join(r['note'].split())[:300]}")
    print("\nGrade each: glevels grade <id> agree|disagree [--note \"why\"]")
    return 0


def cmd_grade(a):
    match = next((r for r in rows() if r["id"] == a.id and r["result"] != "grade"), None)
    if match is None:
        sys.exit(f"no result {a.id}")
    record(match["gate"], match["version"], match["charter"], match["repo"], match["path"], "grade",
           f"{a.verdict} {a.id}" + (f" {a.note}" if a.note else ""), by="gabriel")
    return 0


def cmd_map(a):
    """The taxonomy: every gate, its kind, sensor, trigger, skill, and the charters that pin it."""
    gates, charters = registry.load_gates(), registry.load_charters()
    print(f"{'gate':36} {'sensor':8} {'trigger':10} {'skill':16} charters")
    for gid, g in sorted(gates.items()):
        pins = []
        for c in charters.values():
            for e in c.get("gates", []):
                if e["id"] == gid:
                    waived = [x.get("repo", "*") for x in c.get("exceptions", []) if x["gate"] == gid]
                    pins.append(c["id"] + ("!" if e.get("blocking") else "") + (f" (waived: {', '.join(waived)})" if waived else ""))
            for x in c.get("exceptions", []):
                if x["gate"] == gid and not any(e["id"] == gid for e in c.get("gates", [])):
                    pins.append(f"{c['id']} waives for {x.get('repo', '*')}")
        print(f"{gid:36} {g['sensor']['type']:8} {g.get('trigger', 'every-run'):10} "
              f"{g.get('skill', '-'):16} {', '.join(pins) or '-'}")
    print("\n! = blocking. Skills are the guidance half, sensors the other.")
    return 0


def cmd_lint(a):
    problems, warnings = registry.lint(registry.load_gates(), registry.load_charters(), retired=registry.load_charters(retired=True))
    for w in warnings:
        print("warn:", w)
    for p in problems:
        print("error:", p)
    print("ok" if not problems else f"{len(problems)} problems")
    return 1 if problems else 0


def main():
    ap = argparse.ArgumentParser(prog="glevels", description=__doc__)
    ap.add_argument("--version", action="version", version=f"glevels {version()}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check", help="run the gates in scope at a path")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--gate", action="append", help="only this gate (any trigger)")
    p.add_argument("--all", action="store_true", help="include milestone and on-demand gates")
    p.set_defaults(f=cmd_check)
    p = sub.add_parser("record", help="record a result for a review gate")
    p.add_argument("gate")
    p.add_argument("result", choices=registry.RESULTS)
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--note")
    p.add_argument("--honest", help="how you know the principle holds, not just the sensor")
    p.add_argument("--by", choices=("worker", "reviewer", "gabriel", "agent"), help="who judged it")
    p.set_defaults(f=cmd_record)
    p = sub.add_parser("status", help="latest result per gate in scope, silence flagged")
    p.add_argument("path", nargs="?", default=".")
    p.set_defaults(f=cmd_status)
    p = sub.add_parser("counts", help="result counts per charter, gate and repo")
    p.add_argument("--charter")
    p.set_defaults(f=cmd_counts)
    p = sub.add_parser("notes", help="notes left at one gate")
    p.add_argument("gate")
    p.add_argument("--repo")
    p.set_defaults(f=cmd_notes)
    sub.add_parser("gates", help="list the registry").set_defaults(f=cmd_gates)
    p = sub.add_parser("show", help="print one gate or charter")
    p.add_argument("id")
    p.set_defaults(f=cmd_show)
    p = sub.add_parser("brief", help="gate guidance for a subagent brief, or --review for its reviewer")
    p.add_argument("--charter", action="append")
    p.add_argument("--gate", action="append")
    p.add_argument("--review", metavar="PATH", help="print the independent reviewer's brief for this work")
    p.set_defaults(f=cmd_brief)
    p = sub.add_parser("sample", help="recent verdicts for Gabriel to grade")
    p.add_argument("--gate")
    p.add_argument("-n", type=int, default=5)
    p.set_defaults(f=cmd_sample)
    p = sub.add_parser("grade", help="Gabriel's grade on one verdict")
    p.add_argument("id")
    p.add_argument("verdict", choices=("agree", "disagree"))
    p.add_argument("--note")
    p.set_defaults(f=cmd_grade)
    sub.add_parser("map", help="the gate taxonomy and its links").set_defaults(f=cmd_map)
    sub.add_parser("lint", help="validate gates and charters").set_defaults(f=cmd_lint)
    p = sub.add_parser("gate", help="run a repo's gates over whole pages and files, as push and deploy do")
    p.add_argument("--repo", default=".")
    p.add_argument("--blocking", action="store_true", help="only the gates its charters mark blocking")
    p.add_argument("--changed", metavar="A..B", help="only gates whose paths touch files changed in this range")
    p.add_argument("--gate", action="append", help="only this gate")
    p.add_argument("--all", action="store_true", help="include on-demand gates")
    p.add_argument("--json", action="store_true")
    p.set_defaults(f=cmd_gate)
    p = sub.add_parser("waive", help="let one gate through, with a reason that is recorded and alerted")
    p.add_argument("gate")
    p.add_argument("--repo", default=".")
    p.add_argument("--reason", required=True)
    p.add_argument("--days", type=int, help="hold the waiver this many days (default: this commit only)")
    p.add_argument("--by", help="who waives (default GLEVELS_BY, else agent)")
    p.set_defaults(f=cmd_waive)
    p = sub.add_parser("unwaive", help="end every waiver on a gate for a repo")
    p.add_argument("gate")
    p.add_argument("--repo", default=".")
    p.add_argument("--reason")
    p.add_argument("--by", default=os.environ.get("GLEVELS_BY", "agent"))
    p.set_defaults(f=cmd_unwaive)
    p = sub.add_parser("waivers", help="every live waiver, manual and automatic")
    p.add_argument("--repo", dest="repo_name", help="one repo, by name or checkout path")
    p.set_defaults(f=cmd_waivers)
    p = sub.add_parser("pack", help="list the loaded rule packs, or vendor one into a repo")
    p.add_argument("action", choices=("list", "vendor"))
    p.add_argument("src", nargs="?")
    p.add_argument("dest", nargs="?")
    p.set_defaults(f=cmd_pack)
    a = ap.parse_args()
    activate(a)
    sys.exit(a.f(a))


def version():
    try:
        from importlib.metadata import version as v
        return v("g-levels")
    except Exception:
        return "unknown"


def activate(a):
    """Load the config of the repo the command works on (its path or --repo, else the current directory)
    and point the ledger at it."""
    global LOG
    where = getattr(a, "repo", None) or getattr(a, "path", None) or "."
    try:
        repo = registry.repo_of(Path(where).resolve())
    except OSError:
        repo = None
    cfg = config.activate(repo if repo is not None and repo.is_dir() else None)
    LOG = cfg.ledger


if __name__ == "__main__":
    main()
