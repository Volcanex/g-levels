"""glevels gate, waivers and instance config: the enforcement path push hooks and deploys run."""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from glevels import config, registry, waivers


def sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text))


GATE = """\
id = "{id}"
version = 1
kind = "correcting"
principle = "p"
guidance = "g"
pass = "p"
remediation = "fix the thing"
origin = "test"
written_against = "test"
{extra}
[sensor]
type = "command"
run = "{run}"
"""


@pytest.fixture
def instance(tmp_path, monkeypatch):
    """A pack with three gates, a repo that declares its charter, and a config naming both."""
    pack = tmp_path / "pack"
    write(pack / "pack.toml", 'name = "demo"\nversion = "1.2.0"\n')
    write(pack / "gates" / "correct.demo.flag.toml",
          GATE.format(id="correct.demo.flag", extra="", run="test ! -e {repo}/FAIL || { cat {repo}/FAIL; exit 1; }"))
    write(pack / "gates" / "correct.demo.crash.toml",
          GATE.format(id="correct.demo.crash", extra="", run="test ! -e {repo}/CRASH || exit 2")
          + "cannot_run_exit = 2\n")
    write(pack / "gates" / "correct.demo.secret.toml",
          GATE.format(id="correct.demo.secret", extra="auto_waive = false", run="test ! -e {repo}/SECRET"))
    write(pack / "gates" / "correct.demo.where.toml",
          GATE.format(id="correct.demo.where", extra="", run="echo {pack} > {repo}/.where; {python} -c pass"))
    write(pack / "charters" / "demo.toml", """\
        id = "demo"
        title = "Demo"
        gates = [
          { id = "correct.demo.flag", version = 1, blocking = true, paths = ["src/**"] },
          { id = "correct.demo.crash", version = 1, blocking = true },
          { id = "correct.demo.secret", version = 1, blocking = true },
          { id = "correct.demo.where", version = 1 },
        ]
        """)
    write(pack / "charters" / "unused.toml", 'id = "unused"\ntitle = "Nobody"\n')
    repo = tmp_path / "work" / "app"
    repo.mkdir(parents=True)
    sh("git", "init", "-q", cwd=repo)
    sh("git", "config", "user.email", "t@t", cwd=repo)
    sh("git", "config", "user.name", "t", cwd=repo)
    write(repo / "pyproject.toml", '[project]\nname = "app"\n[tool.gcore]\ncharters = ["demo"]\n')
    write(repo / "src" / "a.txt", "a\n")
    sh("git", "add", "-A", cwd=repo)
    sh("git", "commit", "-qm", "one", cwd=repo)
    cfgfile = tmp_path / "config.toml"
    write(cfgfile, f"""\
        instance = "demo"
        packs = ["core", "{pack}"]
        ledger = "{tmp_path / 'ledger.jsonl'}"
        repos = ["{tmp_path / 'work' / '*'}"]
        alert = "cat >> {tmp_path / 'alerts.txt'}"
        [auto_waive]
        crash_loop = 2
        same_fault = 2
        """)
    monkeypatch.setenv("GLEVELS_CONFIG", str(cfgfile))
    monkeypatch.delenv("GLEVELS_LOG", raising=False)
    monkeypatch.delenv("GLEVELS_ROOT", raising=False)
    monkeypatch.delenv("GLEVELS_SKIP", raising=False)
    registry._INDEX.clear()
    config.reset()
    yield tmp_path, repo
    config.reset()
    registry._INDEX.clear()


def glevels(*args, cwd, **env):
    e = dict(os.environ, PYTHONPATH=str(config.LEGACY_ROOT), **env)
    return subprocess.run([sys.executable, "-m", "glevels", *args], cwd=cwd, env=e, capture_output=True, text=True)


def ledger(tmp):
    p = tmp / "ledger.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def commit(repo, name, text="x"):
    (repo / name).write_text(text)
    sh("git", "add", "-A", cwd=repo)
    sh("git", "commit", "-qm", name, cwd=repo)


def test_config_loads_packs_ledger_and_declared_membership(instance):
    tmp, repo = instance
    cfg = config.activate(repo)
    assert [p.name for p in cfg.packs][-1] == "demo" and cfg.ledger == tmp / "ledger.jsonl"
    assert registry.declared(repo) == ["demo"]
    cid, scoped = registry.in_scope(repo, "", registry.load_charters())
    assert cid == "demo" and {e["id"] for e in scoped} >= {"correct.demo.flag", "correct.demo.crash"}
    problems, warnings = registry.lint(registry.load_gates(), registry.load_charters())
    assert any("charter unused: no repo declares it" in w for w in warnings)
    assert not any("charter demo: no repo declares it" in w for w in warnings)


def test_design_alone_means_look(tmp_path):
    write(tmp_path / "pyproject.toml", '[tool.gcore]\ndesign = "g-system@1.8.0"\n')
    assert registry.declared(tmp_path) is None and registry.declared(tmp_path, design=True) == ["look"]
    write(tmp_path / ".glevels" / "config.toml", 'charters = ["x"]\n')
    assert registry.declared(tmp_path) == ["x"]


def test_gate_clear_then_blocked_then_waived_for_this_commit_only(instance):
    tmp, repo = instance
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "clear" in r.stdout and "correct.demo.where" not in r.stdout
    commit(repo, "FAIL", "the flag is up")
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 1 and "BLOCKED" in r.stdout and "the flag is up" in r.stdout
    assert "glevels waive" in r.stdout
    r = glevels("waive", "correct.demo.flag", "--repo", str(repo), "--reason", "known, fixed in the next commit",
                cwd=repo, GLEVELS_BY="lead-1")
    assert r.returncode == 0 and "WAIVED correct.demo.flag" in r.stdout and "Tell the operator" in r.stdout
    assert "known, fixed" in (tmp / "alerts.txt").read_text()
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 0 and "waived" in r.stdout and "Live waivers" in r.stdout
    commit(repo, "FAIL", "a different fault")
    assert glevels("gate", "--repo", str(repo), "--blocking", cwd=repo).returncode == 1
    assert "correct.demo.flag" in glevels("waivers", cwd=repo).stdout


def test_skip_records_a_waiver_per_gate_and_alerts(instance):
    tmp, repo = instance
    commit(repo, "FAIL")
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo, GLEVELS_SKIP="hotfix, operator asked")
    assert r.returncode == 0 and "SKIPPED 3 gate(s)" in r.stdout
    rows = [x for x in ledger(tmp) if x["result"] == "waived"]
    assert len(rows) == 3 and all(x["waiver"]["kind"] == "skip" for x in rows)
    assert "hotfix" in (tmp / "alerts.txt").read_text()


def test_crash_loop_waives_itself_with_an_alert(instance):
    tmp, repo = instance
    commit(repo, "CRASH")
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 1 and "impossible" in r.stdout
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 0, r.stdout
    assert "waived itself" in r.stdout and "crash-loop" in r.stdout
    assert "correct.demo.crash waived itself" in (tmp / "alerts.txt").read_text()
    commit(repo, "later")
    assert glevels("gate", "--repo", str(repo), "--blocking", cwd=repo).returncode == 0


def test_same_fault_across_commits_waives_itself_but_never_a_secret_gate(instance):
    tmp, repo = instance
    commit(repo, "FAIL", "same fault")
    assert glevels("gate", "--repo", str(repo), "--blocking", cwd=repo).returncode == 1
    assert glevels("gate", "--repo", str(repo), "--blocking", cwd=repo).returncode == 1  # same commit: no attempt
    commit(repo, "try-1")
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 0 and "same-fault" in r.stdout
    commit(repo, "SECRET")
    for i in range(3):
        commit(repo, f"try-secret-{i}")
        r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
        assert r.returncode == 1 and "correct.demo.secret" in r.stdout


def test_changed_selects_gates_by_path_and_cache_reuses_met(instance):
    tmp, repo = instance
    first = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    commit(repo, "README")
    r = glevels("gate", "--repo", str(repo), "--blocking", "--changed", f"{first}..HEAD", cwd=repo)
    assert "correct.demo.flag" not in r.stdout and "correct.demo.crash" in r.stdout
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 0
    gate_rows = [x for x in ledger(tmp) if x.get("mode") == "gate" and x["gate"] == "correct.demo.crash"]
    assert len(gate_rows) == 1


def test_pack_placeholders_and_unwaive(instance):
    tmp, repo = instance
    r = glevels("gate", "--repo", str(repo), "--gate", "correct.demo.where", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (repo / ".where").read_text().strip() == str((tmp / "pack").resolve())
    commit(repo, "FAIL")
    glevels("waive", "correct.demo.flag", "--repo", str(repo), "--reason", "for a week please", "--days", "7", cwd=repo)
    assert glevels("gate", "--repo", str(repo), "--blocking", cwd=repo).returncode == 0
    glevels("unwaive", "correct.demo.flag", "--repo", str(repo), cwd=repo)
    assert glevels("gate", "--repo", str(repo), "--blocking", cwd=repo).returncode == 1


def test_a_client_repo_config_drops_the_operators_packs(tmp_path, monkeypatch):
    user = tmp_path / "home" / "glevels" / "config.toml"
    write(user, 'instance = "op"\npacks = ["core", "/nowhere"]\nalert = "true"\n[env]\nSECRET_PATH = "/op"\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("GLEVELS_CONFIG", raising=False)
    monkeypatch.delenv("GLEVELS_LOG", raising=False)
    repo = tmp_path / "client"
    write(repo / ".glevels" / "config.toml", 'instance = "client"\npacks = ["core"]\n')
    cfg = config.load(repo)
    assert cfg.instance == "client" and cfg.alert == "true" and "SECRET_PATH" not in cfg.env
    assert not cfg.problems and cfg.ledger.name == "client.jsonl"
    assert config.load(tmp_path).problems  # the operator's own config names a pack that is not there


def test_signature_ignores_ports_and_numbers():
    assert waivers.signature("fail at 127.0.0.1:4312 after 3.2s") == waivers.signature("fail at 127.0.0.1:5555 after 4s")
    assert waivers.signature("fail A") != waivers.signature("fail B")


def test_a_missing_command_is_impossible_not_a_catch(tmp_path):
    from glevels.cli import run_sensor
    assert run_sensor({"sensor": {"run": "./.venv/bin/python -c pass"}}, {}, tmp_path, "")[0] == "impossible"
    assert run_sensor({"sensor": {"run": "exit 1"}}, {}, tmp_path, "")[0] == "caught"


def test_waivers_takes_a_checkout_path(instance):
    tmp, repo = instance
    commit(repo, "FAIL", "broken")
    out = glevels("waive", "correct.demo.flag", "--repo", ".", "--reason", "known and tracked", cwd=repo)
    assert out.returncode == 0, out.stderr
    listed = glevels("waivers", "--repo", ".", cwd=repo).stdout
    assert "correct.demo.flag" in listed and "known and tracked" in listed


def test_a_hung_sensor_is_stopped_and_impossible(tmp_path):
    from glevels import cli
    gate = {"sensor": {"run": "sleep 30 & sleep 30", "timeout": 1}}
    result, out = cli.run_sensor(gate, {}, tmp_path, "")
    assert result == "impossible" and "timed out" in out
