"""The sensor for correct.delivery.live-contained: what is about to be deployed contains what is live.

    python3 -m glevels.livecontained REPO

Reads the live commit from GLEVELS_LIVE_SHA, else from the repo's `.glevels/live`, a shell command file run
from the repo root that prints it (the record its deploy script writes). It may give several, one per part that
is installed on its own (an app and its host files); each must be contained. `none` means nothing is live yet.
No record is "cannot run" (exit 2), never a pass: a check that passes when it does not know is no check.

HEAD contains the live commit when it is an ancestor, or when every live commit missing from HEAD's history
is there as the same patch (a rebase or a cherry-pick). Anything else is listed and caught (exit 1).

To drop live work on purpose (a rollback), name the live commit and say why:
    GLEVELS_LIVE_DROP="<live sha>: why"
Several are joined with commas. It holds only while that commit is the live one, so one left in a shell cannot cover a later deploy.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

CANNOT_RUN = 2
SHOWN = 20
DROP = re.compile(r"^([0-9a-f]{7,40}(?:,[0-9a-f]{7,40})*):\s*(\S.{7,})$", re.S)


class CannotRun(Exception):
    pass


def git(repo, *args):
    return subprocess.run(["git", "-c", f"safe.directory={repo}", "-C", str(repo), *args],
                          capture_output=True, text=True)


def live_commits(repo, env):
    """The live shas, or [] when the record says nothing is live."""
    said, source = env.get("GLEVELS_LIVE_SHA", "").strip(), "GLEVELS_LIVE_SHA"
    if not said:
        recipe = repo / ".glevels" / "live"
        if not recipe.is_file():
            raise CannotRun("nothing says which commit is live: set GLEVELS_LIVE_SHA, or commit .glevels/live, "
                            "a command that prints it")
        p = subprocess.run(["sh", str(recipe)], cwd=repo, env=env, capture_output=True, text=True, timeout=60)
        said, source = p.stdout.strip(), ".glevels/live"
        if p.returncode or not said:
            raise CannotRun(f".glevels/live gave no commit (exit {p.returncode}): {p.stderr.strip()[-300:]}")
    shas = [x for x in dict.fromkeys(said.split()) if x != "none"]
    for sha in shas:
        if not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise CannotRun(f"{source} must give full commit shas or `none`, not {sha[:60]!r}")
    return shas


def missing(repo, live):
    """The live commits HEAD lacks, as 'sha subject' lines, leaving out those HEAD has as the same patch."""
    if git(repo, "merge-base", "--is-ancestor", live, "HEAD").returncode == 0:
        return []
    p = git(repo, "log", "--right-only", "--cherry-pick", "--no-merges", "--format=%h %s", f"HEAD...{live}")
    if p.returncode:
        raise CannotRun(f"git could not compare HEAD with {live[:12]}: {p.stderr.strip()[-300:]}")
    return p.stdout.splitlines()


def compare(repo, head, live, env):
    """(contained or dropped, what to say) for one live commit."""
    known = git(repo, "cat-file", "-e", live + "^{commit}").returncode == 0
    lost = missing(repo, live) if known else None
    if lost == []:
        return True, f"{head[:12]} contains live {live[:12]}"
    if known:
        listed = "\n".join("  " + line for line in lost[:SHOWN])
        if len(lost) > SHOWN:
            listed += f"\n  and {len(lost) - SHOWN} more"
        what = f"{len(lost)} live commit(s)"
    else:
        listed, what = f"  {live} is not in this checkout, so what it holds cannot be listed", "the live commit"
    drop = env.get("GLEVELS_LIVE_DROP", "").strip()
    named = DROP.match(drop)
    if named and any(live.startswith(x) for x in named[1].split(",")):
        return True, f"{head[:12]} drops {what} of {live[:12]} on purpose: {named[2]}\n{listed}"
    if not known:
        raise CannotRun(f"live commit {live} is not in this checkout: git fetch, then run again")
    said = f"{head[:12]} does not contain live {live[:12]}. Deploying it takes {what} off the live service:\n{listed}"
    if drop:
        said += f"\nGLEVELS_LIVE_DROP is set but must read \"{live[:12]}: why\", with a reason of 8 letters or more"
    return False, said


def check(repo, env):
    """(exit code, what to say)."""
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    if not head:
        raise CannotRun(f"{repo} has no commit")
    live = live_commits(repo, env)
    if not live:
        return 0, f"live-contained: met, nothing is live yet; {head[:12]} is the first"
    found = [compare(repo, head, sha, env) for sha in live]
    ok = all(good for good, _ in found)
    return (0 if ok else 1), f"live-contained: {'met' if ok else 'caught'}, " + "\n".join(
        said for good, said in found if ok or not good)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="glevels.livecontained", description=__doc__.splitlines()[0])
    ap.add_argument("repo")
    repo = Path(ap.parse_args(argv).repo).resolve()
    try:
        code, said = check(repo, dict(os.environ))
    except (CannotRun, subprocess.TimeoutExpired) as e:
        code, said = CANNOT_RUN, f"live-contained: cannot run: {e}"
    print(said)
    return code


if __name__ == "__main__":
    sys.exit(main())
