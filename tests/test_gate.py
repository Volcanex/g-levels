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


def gate(repo, *more, **env):
    return glevels("gate", "--repo", str(repo), "--blocking", *more, cwd=repo, **env)


def test_a_skip_covers_only_the_gates_it_names(instance):
    tmp, repo = instance
    commit(repo, "CRASH")
    r = gate(repo, GLEVELS_SKIP="correct.demo.crash: the disk is full, nothing to do with this change")
    assert r.returncode == 0 and "SKIPPED correct.demo.crash on" in r.stdout
    got = {x["gate"]: x["result"] for x in ledger(tmp)}
    assert got == {"correct.demo.crash": "waived", "correct.demo.flag": "met", "correct.demo.secret": "met"}
    row = next(x for x in ledger(tmp) if x["result"] == "waived")
    assert row["waiver"]["kind"] == "skip" and row["note"].startswith("the disk is full")
    assert "skipped correct.demo.crash" in (tmp / "alerts.txt").read_text()


def test_one_gate_that_cannot_run_does_not_hide_another_that_catches(instance):
    """2026-12-22: a sensor short of disk was skipped with a bare reason, and the other 20 gates went with it."""
    tmp, repo = instance
    commit(repo, "CRASH")
    commit(repo, "FAIL")
    r = gate(repo, GLEVELS_SKIP="correct.demo.crash: the disk is full")
    assert r.returncode == 1 and "BLOCKED by 1 gate(s): correct.demo.flag" in r.stdout


def test_a_bare_skip_is_refused_and_prints_the_form_for_what_stopped_this_tree(instance):
    tmp, repo = instance
    commit(repo, "CRASH")
    before = gate(repo, GLEVELS_SKIP="hotfix, operator asked")
    assert before.returncode == 2 and "run without GLEVELS_SKIP first" in before.stderr and not ledger(tmp)
    assert gate(repo).returncode == 1
    n = len(ledger(tmp))
    r = gate(repo, GLEVELS_SKIP="hotfix, operator asked")
    assert r.returncode == 2 and "GLEVELS_SKIP='correct.demo.crash: hotfix, operator asked'" in r.stderr
    assert len(ledger(tmp)) == n and not (tmp / "alerts.txt").exists()


@pytest.mark.parametrize("skip, says", [
    ("correct.demo.nope: some long reason", "no gate this instance has"),
    ("correct.demo.flag: no", "must say why"),
    ("all: some long reason", "no gate names"),
    ("note: some long reason", "no gate names"),
])
def test_a_skip_that_does_not_parse_is_refused(instance, skip, says):
    tmp, repo = instance
    r = gate(repo, GLEVELS_SKIP=skip)
    assert r.returncode == 2 and says in r.stderr and not ledger(tmp)


def test_a_gate_that_is_not_waivable_holds_against_every_override(instance):
    tmp, repo = instance
    f = tmp / "pack" / "gates" / "correct.demo.flag.toml"
    f.write_text(f.read_text().replace("version = 1", "version = 1\nwaivable = false", 1))
    commit(repo, "FAIL")
    r = gate(repo, GLEVELS_SKIP="correct.demo.flag: please let me through")
    assert r.returncode == 2 and "cannot be skipped. fix the thing" in r.stderr
    r = glevels("waive", "correct.demo.flag", "--repo", str(repo), "--reason", "please let me through", cwd=repo)
    assert r.returncode and "cannot be waived. fix the thing" in r.stderr
    for n in range(3):                      # same_fault = 2 would waive any other gate by now
        commit(repo, f"try{n}")
        r = gate(repo)
        assert r.returncode == 1 and "BLOCKED" in r.stdout and "GLEVELS_SKIP" not in r.stdout
    assert not [x for x in ledger(tmp) if x["result"] == "waived"]


def test_a_sensor_that_reads_more_than_the_tree_is_never_answered_from_the_ledger(instance):
    tmp, repo = instance
    f = tmp / "pack" / "gates" / "correct.demo.where.toml"
    f.write_text(f.read_text() + "reuse = false\n")
    for _ in range(2):
        assert glevels("gate", "--repo", str(repo), cwd=repo).returncode == 0
    ran = [x["gate"] for x in ledger(tmp)]
    assert ran.count("correct.demo.where") == 2 and ran.count("correct.demo.flag") == 1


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


def test_gate_says_which_gate_runs_and_how_it_ended_on_stderr(instance):
    tmp, repo = instance
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "[1/3] correct.demo.flag running" in r.stderr and "[3/3] correct.demo.secret met (" in r.stderr
    assert "running" not in r.stdout  # the report on stdout is unchanged
    r = glevels("gate", "--repo", str(repo), "--blocking", cwd=repo, GLEVELS_PROGRESS="0")
    assert r.returncode == 0 and "[1/3]" not in r.stderr


def test_a_long_sensor_says_it_is_still_running(tmp_path, monkeypatch):
    from glevels import cli
    lines = []
    monkeypatch.setattr(cli, "PROGRESS", lines.append)
    monkeypatch.setattr(cli, "HEARTBEAT", 0.3)
    gate = {"id": "correct.x.slow", "sensor": {"run": "sleep 1", "timeout": 10}}
    result, _ = cli.run_sensor(gate, {}, tmp_path, "")
    assert result == "met"
    assert lines and all("correct.x.slow still running after" in line for line in lines)
    lines.clear()
    gate = {"id": "correct.x.hang", "sensor": {"run": "sleep 30", "timeout": 1}}
    result, out = cli.run_sensor(gate, {}, tmp_path, "")
    assert result == "impossible" and "timed out after 1s" in out


@pytest.fixture
def timeout_config(tmp_path, monkeypatch):
    """Load an instance config with the given [gate] tables; the session's config comes back afterwards."""
    def use(text):
        cfgfile = tmp_path / "timeouts.toml"
        write(cfgfile, 'instance = "t"\npacks = ["core"]\n' + text)
        monkeypatch.setenv("GLEVELS_CONFIG", str(cfgfile))
        config.reset()
        return config.active()
    yield use
    config.reset()


def test_timeout_precedence_charter_then_instance_then_gate_then_default(timeout_config):
    from glevels import cli
    timeout_config('[gate]\nsensor_timeout = 1200\n[gate.timeouts]\n"correct.x.slow" = 600\n')
    slow = {"id": "correct.x.slow", "sensor": {"run": "true", "timeout": 300}}
    plain = {"id": "correct.x.plain", "sensor": {"run": "true"}}
    own = {"id": "correct.x.own", "sensor": {"run": "true", "timeout": 300}}
    assert cli.sensor_timeout(slow, {"id": "correct.x.slow", "timeout": 3600}) == 3600  # the charter entry wins
    assert cli.sensor_timeout(slow, {"id": "correct.x.slow"}) == 600  # then the instance's [gate.timeouts]
    assert cli.sensor_timeout(own, {"id": "correct.x.own"}) == 300  # then the gate's own [sensor] timeout
    assert cli.sensor_timeout(plain, {"id": "correct.x.plain"}) == 1200  # then [gate] sensor_timeout
    assert cli.sensor_timeout(plain) == 1200


def test_a_charter_entry_timeout_stops_the_sensor(tmp_path, timeout_config):
    from glevels import cli
    timeout_config('[gate.timeouts]\n"correct.x.hang" = 30\n')
    gate = {"id": "correct.x.hang", "sensor": {"run": "sleep 30", "timeout": 30}}
    result, out = cli.run_sensor(gate, {"id": "correct.x.hang", "timeout": 1}, tmp_path, "")
    assert result == "impossible" and "timed out after 1s" in out


def test_a_repo_config_adds_gate_timeouts_to_the_users(tmp_path, monkeypatch):
    user = tmp_path / "home" / "glevels" / "config.toml"
    write(user, 'instance = "op"\npacks = ["core"]\n[gate]\nsensor_timeout = 900\n[gate.timeouts]\n"correct.a.b" = 60\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("GLEVELS_CONFIG", raising=False)
    repo = tmp_path / "repo"
    write(repo / ".glevels" / "config.toml", '[gate.timeouts]\n"correct.c.d" = 90\n')
    cfg = config.load(repo)
    assert cfg.gate["sensor_timeout"] == 900 and cfg.gate["timeouts"] == {"correct.a.b": 60, "correct.c.d": 90}


def test_lint_holds_timeouts_to_positive_seconds(instance, monkeypatch):
    tmp, repo = instance
    cfgfile = Path(os.environ["GLEVELS_CONFIG"])
    cfgfile.write_text(cfgfile.read_text() + '[gate.timeouts]\n"correct.demo.flag" = -5\n"correct.demo.nowhere" = 60\n')
    config.reset()
    gates, charters = registry.load_gates(), registry.load_charters()
    charters["demo"]["gates"][0]["timeout"] = "an hour"
    charters["demo"]["gates"][1]["timeout"] = True
    charters["demo"]["gates"][2]["timeout"] = 3600
    problems, warnings = registry.lint(gates, charters)
    assert "charter demo: correct.demo.flag timeout 'an hour' must be a positive number of seconds" in problems
    assert "charter demo: correct.demo.crash timeout True must be a positive number of seconds" in problems
    assert not any("correct.demo.secret timeout" in p for p in problems)
    assert "config: [gate.timeouts] correct.demo.flag = -5 must be a positive number of seconds" in problems
    assert "config: [gate.timeouts] names correct.demo.nowhere, which no loaded pack defines" in warnings


def test_a_reporting_sensor_says_what_a_pass_leaves_open(instance, capsys):
    """report = true prints the last paragraph on met, the first time and when the tree was already met."""
    tmp, repo = instance
    gate = tmp / "pack" / "gates" / "correct.demo.flag.toml"
    gate.write_text(gate.read_text().replace(
        'run = "', 'run = "echo long list; echo; echo 3 known gaps; ') + "report = true\n")
    for _ in range(2):
        r = glevels("gate", "--repo", str(repo), "--gate", "correct.demo.flag", cwd=repo)
        assert r.returncode == 0 and "3 known gaps" in r.stdout and "long list" not in r.stdout, r.stdout + r.stderr
    commit(repo, "FAIL", "x" * 1500)
    r = glevels("gate", "--repo", str(repo), "--gate", "correct.demo.flag", cwd=repo)
    assert r.returncode == 1 and "x" * 1500 in r.stdout
    gate.write_text(gate.read_text().replace("report = true", 'report = "yes"'))
    registry._INDEX.clear()
    config.activate(repo)
    problems, _ = registry.lint(registry.load_gates(), registry.load_charters())
    assert any("correct.demo.flag: sensor report must be true or false" in p for p in problems)
