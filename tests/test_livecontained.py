"""correct.delivery.live-contained: the original incident, others of its class, and clean work."""
import json
import os
import subprocess
import sys

import pytest

from glevels import config, registry

GATE = "correct.delivery.live-contained"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, name, text="x"):
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", f"add {name}")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main, with a branch `feature` two commits ahead that was never merged."""
    r = tmp_path / "work" / "app"
    r.mkdir(parents=True)
    git(r, "init", "-qb", "main")
    git(r, "config", "user.email", "t@t")
    git(r, "config", "user.name", "t")
    (r / "pyproject.toml").write_text('[project]\nname = "app"\n[tool.gcore]\ncharters = ["app"]\n')
    commit(r, "base")
    git(r, "checkout", "-qb", "feature")
    commit(r, "vm-one")
    commit(r, "vm-two")
    git(r, "checkout", "-q", "main")
    for k in ("GLEVELS_LIVE_SHA", "GLEVELS_LIVE_DROP", "GLEVELS_SKIP", "GLEVELS_LOG", "GLEVELS_ROOT"):
        monkeypatch.delenv(k, raising=False)
    pack = tmp_path / "pack"
    (pack / "charters").mkdir(parents=True)
    (pack / "gates").mkdir()
    (pack / "pack.toml").write_text('name = "demo"\nversion = "1"\n')
    (pack / "charters" / "app.toml").write_text(
        f'id = "app"\ntitle = "App"\ngates = [{{ id = "{GATE}", version = 1, blocking = true }}]\n')
    cfg = tmp_path / "config.toml"
    cfg.write_text(f'instance = "demo"\npacks = ["core", "{pack}"]\nledger = "{tmp_path / "ledger.jsonl"}"\n')
    monkeypatch.setenv("GLEVELS_CONFIG", str(cfg))
    registry._INDEX.clear()
    config.reset()
    yield r
    config.reset()
    registry._INDEX.clear()


def run(repo, *args, **env):
    return subprocess.run([sys.executable, "-m", *args], cwd=repo, capture_output=True, text=True,
                          env=dict(os.environ, PYTHONPATH=str(config.LEGACY_ROOT), **env))


def sense(repo, **env):
    return run(repo, "glevels.livecontained", str(repo), **env)


def gate(repo, **env):
    return run(repo, "glevels", "gate", "--repo", str(repo), "--gate", GATE, **env)


def test_a_deploy_from_main_while_an_unmerged_branch_is_live_is_caught(repo):
    r = sense(repo, GLEVELS_LIVE_SHA=git(repo, "rev-parse", "feature"))
    assert r.returncode == 1 and "takes 2 live commit(s) off" in r.stdout
    assert "add vm-one" in r.stdout and "add vm-two" in r.stdout


def test_a_checkout_that_is_behind_what_is_live_is_caught(repo):
    """Same class: nobody branched, but someone else deployed a newer main in the meantime."""
    old = git(repo, "rev-parse", "HEAD")
    live = commit(repo, "newer")
    git(repo, "checkout", "-q", old)
    r = sense(repo, GLEVELS_LIVE_SHA=live)
    assert r.returncode == 1 and "add newer" in r.stdout


def test_merged_rebased_and_unchanged_work_passes(repo):
    live = git(repo, "rev-parse", "feature")
    assert sense(repo, GLEVELS_LIVE_SHA=git(repo, "rev-parse", "HEAD")).returncode == 0
    commit(repo, "other")
    git(repo, "checkout", "-qb", "picked")
    git(repo, "cherry-pick", "main..feature")
    assert sense(repo, GLEVELS_LIVE_SHA=live).returncode == 0
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-edit", "feature")
    assert sense(repo, GLEVELS_LIVE_SHA=live).returncode == 0


def test_a_drop_names_the_live_commit_and_says_why(repo):
    live = git(repo, "rev-parse", "feature")
    r = sense(repo, GLEVELS_LIVE_SHA=live, GLEVELS_LIVE_DROP=f"{live[:12]}: rolling back, it breaks sign-in")
    assert r.returncode == 0 and "on purpose: rolling back" in r.stdout and "add vm-two" in r.stdout
    stale = git(repo, "rev-parse", "main")
    for drop in (f"{stale}: rolling back, it breaks sign-in", "rolling back, it breaks sign-in", f"{live[:12]}: no"):
        assert sense(repo, GLEVELS_LIVE_SHA=live, GLEVELS_LIVE_DROP=drop).returncode == 1


def test_not_knowing_what_is_live_never_passes(repo):
    assert sense(repo).returncode == 2
    assert sense(repo, GLEVELS_LIVE_SHA="main").returncode == 2
    r = sense(repo, GLEVELS_LIVE_SHA="a" * 40)
    assert r.returncode == 2 and "git fetch" in r.stdout
    assert sense(repo, GLEVELS_LIVE_SHA="none").returncode == 0


def test_the_repo_can_say_where_its_live_commit_is_recorded(repo, tmp_path):
    (repo / ".glevels").mkdir()
    (repo / ".glevels" / "live").write_text(f'cat "{tmp_path}/LIVE_SHA"\n')
    assert sense(repo).returncode == 2
    (tmp_path / "LIVE_SHA").write_text(git(repo, "rev-parse", "feature") + "\n")
    assert sense(repo).returncode == 1


def test_the_gate_blocks_holds_against_a_skip_and_asks_again_when_live_moves(repo, tmp_path):
    here, live = git(repo, "rev-parse", "HEAD"), git(repo, "rev-parse", "feature")
    assert gate(repo, GLEVELS_LIVE_SHA=here).returncode == 0
    r = gate(repo, GLEVELS_LIVE_SHA=live)            # the same tree, but another deploy went live since
    assert r.returncode == 1 and "BLOCKED" in r.stdout
    for skip in ("hotfix, operator asked", f"{GATE}: hotfix, operator asked"):
        r = gate(repo, GLEVELS_LIVE_SHA=live, GLEVELS_SKIP=skip)
        assert r.returncode == 2 and "clear" not in r.stdout
    r = gate(repo, GLEVELS_LIVE_SHA=live, GLEVELS_SKIP="correct.copy.voice: another gate is broken")
    assert r.returncode == 1
    r = gate(repo, GLEVELS_LIVE_SHA=live, GLEVELS_LIVE_DROP=f"{live}: rolling back on purpose")
    assert r.returncode == 0
    last = json.loads((tmp_path / "ledger.jsonl").read_text().splitlines()[-1])
    assert last["result"] == "met" and "rolling back on purpose" in last["note"] and "vm-one" in last["note"]


def test_every_part_that_is_live_must_be_contained(repo):
    """The app came from one branch and the host's own files from another: deploying either downgrades the other."""
    app, host = commit(repo, "app-fix"), git(repo, "rev-parse", "feature")
    r = sense(repo, GLEVELS_LIVE_SHA=f"{app}\n{host}")
    assert r.returncode == 1 and f"live {host[:12]}" in r.stdout and f"live {app[:12]}" not in r.stdout
    git(repo, "merge", "-q", "--no-edit", "feature")
    assert sense(repo, GLEVELS_LIVE_SHA=f"{app}\n{host}").returncode == 0
    git(repo, "checkout", "-q", "main~2")
    r = sense(repo, GLEVELS_LIVE_SHA=f"{app}\n{host}", GLEVELS_LIVE_DROP=f"{app[:12]}: rolling the app back")
    assert r.returncode == 1 and f"live {host[:12]}" in r.stdout
    assert sense(repo, GLEVELS_LIVE_SHA=f"{app}\n{host}",
                 GLEVELS_LIVE_DROP=f"{app[:12]},{host[:12]}: rolling both back").returncode == 0


def test_a_deploy_script_older_than_the_gate_runs_it_and_a_push_does_not(repo):
    live = git(repo, "rev-parse", "feature")
    r = run(repo, "glevels", "gate", "--repo", str(repo), "--blocking", GLEVELS_LIVE_SHA=live)
    assert r.returncode == 1 and "BLOCKED" in r.stdout
    commit(repo, "more")
    r = run(repo, "glevels", "gate", "--repo", str(repo), "--blocking", "--changed", "HEAD~1..HEAD", GLEVELS_LIVE_SHA=live)
    assert r.returncode == 0 and "0 gate(s)" in r.stdout
