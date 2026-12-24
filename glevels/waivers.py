"""Overrides, in the ledger: who let a gate through, for what, and why.

Gates run themselves at push and deploy. When one should not hold a change, the orchestrator waives it
with a reason (`glevels waive`), or the gate waives itself when running it has stopped paying:

  crash loop      the sensor could not run (impossible) `crash_loop` times in a row on this repo
  same fault      the same fault was caught on `same_fault` different commits in a row: fixes are not
                  landing, so the next one is a judgement call, not another attempt

Every waiver is a ledger row (result "waived", a `waiver` table), runs the instance's alert, and is printed
as a line the agent must pass on. Nothing is skipped silently. A waiver covers one commit (the candidate),
or a number of days; an automatic one also ends when the gate's version changes, since a new sensor
deserves a fresh run. A gate with `auto_waive = false` (secrets, security) never waives itself, and one
with `waivable = false` cannot be waived at all: its remediation says the one way past.
This is the shape of required checks with a bypass list and an audit log (GitHub rulesets) and of
flaky-test quarantine with an owner notified (TAP, Buildkite): the block is the default, the bypass is
cheap, named and visible.
"""

import datetime
import hashlib
import os
import re
import shlex
import subprocess
import sys

KINDS = ("manual", "skip", "crash-loop", "same-fault")
_NOISE = re.compile(r"0x[0-9a-f]+|\b[0-9a-f]{7,40}\b|\d+(\.\d+)?|/tmp/\S+|127\.0\.0\.1:\d+|localhost:\d+")


def now():
    return datetime.datetime.now()


def waivable(gate):
    """False for a gate that states its own way past (its remediation): no skip, no waiver, no waiving itself."""
    return gate.get("waivable") is not False


def parse_skip(text, gates):
    """GLEVELS_SKIP="gate[,gate]: why" as (gate ids, why, error). Only named gates are skipped: a bare reason
    once let one sensor that could not start switch off the twenty that could."""
    head, colon, why = text.partition(":")
    ids = [x.strip() for x in head.split(",") if x.strip()]
    if not colon or not ids or not all(re.fullmatch(r"(correct|design)(\.[a-z0-9-]+)+", i) for i in ids):
        return [], "", "GLEVELS_SKIP has no gate names"
    why = why.strip()
    unknown = [i for i in ids if i not in gates]
    if unknown:
        return [], why, f"GLEVELS_SKIP names no gate this instance has: {', '.join(unknown)}"
    held = [i for i in ids if not waivable(gates[i])]
    if held:
        return [], why, f"{held[0]} cannot be skipped. {' '.join(gates[held[0]]['remediation'].split())}"
    if len(why) < 8:
        return [], why, "GLEVELS_SKIP must say why, in words the operator will read"
    return ids, why, None


def signature(output):
    """The fault, without the numbers, ports, temp paths and shas that change between runs."""
    text = _NOISE.sub("#", output or "")
    lines = sorted({" ".join(line.split()) for line in text.splitlines() if line.strip()})
    return hashlib.sha1("\n".join(lines).encode()).hexdigest()[:12]


def _live(row, version, candidate, at):
    w = row.get("waiver") or {}
    if w.get("scope") == "candidate":
        return row.get("candidate") == candidate
    if w.get("scope") == "until":
        if w.get("auto") and row.get("version") != version:
            return False
        return at.isoformat(timespec="seconds") < w.get("until", "")
    return False


def active(rows, gate, version, repo, candidate, at=None):
    """The waiver row holding gate on repo for this candidate, or None. An unwaive ends every earlier one."""
    at = at or now()
    for r in reversed(rows):
        if r.get("gate") != gate or r.get("repo") != repo:
            continue
        if r.get("result") == "unwaived":
            return None
        if r.get("result") == "waived" and r.get("waiver") and _live(r, version, candidate, at):
            return r
    return None


def listing(rows, repo=None, at=None):
    """Every waiver still live somewhere (candidate waivers count while they are the newest for their gate)."""
    at = at or now()
    seen, out = set(), []
    for r in reversed(rows):
        key = (r.get("gate"), r.get("repo"))
        if key in seen or (repo and r.get("repo") != repo):
            continue
        if r.get("result") == "unwaived":
            seen.add(key)
        elif r.get("result") == "waived" and r.get("waiver"):
            w = r["waiver"]
            if w.get("scope") == "candidate" or at.isoformat(timespec="seconds") < w.get("until", ""):
                out.append(r)
                seen.add(key)
    return out


def auto(history, gate, cfg):
    """(kind, reason) when the gate should waive itself on this repo, from its gate-mode rows (oldest
    first, this gate version only, the current run last), else None."""
    if gate.get("auto_waive") is False or not waivable(gate):
        return None
    n, k = int(cfg.auto_waive.get("crash_loop", 3)), int(cfg.auto_waive.get("same_fault", 3))
    runs = [r for r in history if r.get("mode") == "gate" and r.get("result") in ("met", "caught", "impossible")]
    if n > 0 and len(runs) >= n and all(r["result"] == "impossible" for r in runs[-n:]):
        first = (runs[-1].get("note") or "").strip().splitlines()[:1]
        return "crash-loop", f"the sensor could not run {n} times in a row ({first[0][:160] if first else 'no detail'})"
    if k > 0 and len(runs) >= k:
        tail = runs[-k:]
        if (all(r["result"] == "caught" for r in tail) and len({r.get("sig") for r in tail}) == 1
                and len({r.get("candidate") for r in tail}) == k):
            return "same-fault", f"the same fault was caught on {k} different commits in a row"
    return None


def until(days):
    return (now() + datetime.timedelta(days=days)).isoformat(timespec="seconds")


def alert(cfg, title, body):
    """Tell the operator. Always stderr; a GitHub Actions annotation in CI; and the instance's alert command."""
    print(f"ALERT: {title}\n  {body}", file=sys.stderr)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title={title}::{body}")
    if not cfg.alert:
        return
    env = dict(os.environ, GLEVELS_ALERT_TITLE=title, GLEVELS_ALERT_BODY=body)
    try:
        subprocess.run(cfg.alert, shell=True, input=f"{title}\n{body}\n", text=True, env=env, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
    except (subprocess.SubprocessError, OSError) as e:
        print(f"glevels: the alert command failed ({type(e).__name__}): {shlex.quote(cfg.alert)}", file=sys.stderr)


def announce(gate, repo, candidate, who, kind, reason, scope):
    where = f"{repo}@{(candidate or '')[:12]}" if scope == "candidate" else f"{repo} until {scope}"
    return (f"WAIVED {gate} on {where} ({kind}, by {who}): {reason}\n"
            f"  Tell the operator in your report. `glevels waivers` lists every live waiver; "
            f"`glevels unwaive {gate} --repo .` ends it.")
