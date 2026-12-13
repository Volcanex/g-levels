import subprocess
from pathlib import Path

from glevels import registry

GATES = registry.load_gates()
CHARTERS = registry.load_charters()


def test_registry_lints_clean():
    problems, _ = registry.lint(GATES, CHARTERS)
    assert problems == []


def test_covers_files_and_parent_dirs():
    globs = ["pages/*/content.html"]
    assert registry.covers("pages/charter/content.html", globs)
    assert registry.covers("pages/charter", globs)
    assert registry.covers("pages", globs)
    assert not registry.covers("pages/charter/config.json", globs)
    assert not registry.covers("static", globs)
    assert registry.covers("v2/sim", ["v2/**/*.mjs"]) and registry.covers("docs", ["**/*.md"])
    assert not registry.covers("v3/core", ["v2/**"])


def test_narrow_charter_extends_and_waives():
    cid, scoped = registry.in_scope(Path("/x/g-site"), "pages/charter", CHARTERS)
    ids = {e["id"]: e for e in scoped}
    assert cid == "g-site"
    assert "correct.copy.voice" in ids and "correct.secrets.git-history" in ids
    assert ids["correct.hosts.service-file-owner"]["waiver"]["approved_by"] == "Gabriel"
    assert ids["correct.secrets.git-history"]["waiver"] is None


def test_other_repos_get_the_system_charter_only():
    cid, scoped = registry.in_scope(Path("/x/anything"), "", CHARTERS)
    assert cid == "g-system"
    assert "correct.copy.voice" not in {e["id"] for e in scoped}
    assert all(e["waiver"] is None for e in scoped)


def test_lint_catches_pin_drift_and_bare_exceptions():
    charters = {"c": {"id": "c", "repos": ["*"], "gates": [{"id": "correct.secrets.git-history", "version": 9}],
                      "exceptions": [{"gate": "correct.secrets.git-history", "reason": "x"}]}}
    problems, _ = registry.lint(GATES, charters)
    assert any("pins correct.secrets.git-history v9" in p for p in problems)
    assert any("missing review, approved_by" in p for p in problems)


def test_design_gates_name_their_stopping_rule():
    bad = dict(GATES["design.product.feature-ideas"])
    del bad["saturation"]
    problems, _ = registry.lint({"design.product.feature-ideas": bad}, {})
    assert any("saturation" in p for p in problems)


def test_lint_enforces_links():
    bad = dict(GATES["correct.copy.voice"], skill="no-such-skill")
    problems, _ = registry.lint({"correct.copy.voice": bad}, {})
    if registry.SKILLS.is_dir():
        assert any("skill no-such-skill not found" in p for p in problems)
    charters = {"c": {"id": "c", "repos": ["*"], "gates": [],
                      "exceptions": [{"gate": "correct.secrets.git-history", "reason": "x", "review": "2099-01-01", "approved_by": "G"}]}}
    problems, warnings = registry.lint(GATES, charters)
    assert any("which no charter in its chain pins" in p for p in problems)
    assert any("no charter pins it" in w for w in warnings)


def test_design_gates_need_a_probe():
    bad = dict(GATES["design.product.feature-ideas"])
    del bad["probe"]
    problems, _ = registry.lint({"design.product.feature-ideas": bad}, {})
    assert any("probe" in p for p in problems)


def test_ids_carry_the_taxonomy():
    g = dict(GATES["correct.copy.voice"], id="copy-voice", _file="copy-voice")
    problems, _ = registry.lint({"copy-voice": g}, {})
    assert any("kind.domain.name" in p for p in problems)
    g = dict(GATES["correct.copy.voice"], kind="design")
    problems, _ = registry.lint({"correct.copy.voice": g}, {})
    assert any("does not match kind" in p for p in problems)


def test_glyph_sensor_ignores_code(tmp_path):
    import subprocess, sys
    page = tmp_path / "content.html"
    page.write_text("<style>a{color:red;}</style><p>Fees&nbsp;from £40</p><script>x();</script>")
    run = lambda: subprocess.run([sys.executable, str(registry.ROOT / "glevels/glyphs.py"), str(page)]).returncode
    assert run() == 0
    page.write_text("<p>Fees from £40 · online only</p>")
    assert run() == 1


def test_dirs_scope_a_non_git_directory(tmp_path):
    charters = {"g-system": {"id": "g-system", "repos": ["*"]},
                "sense": {"id": "sense", "repos": [], "dirs": [str(tmp_path / "research" / "*")],
                          "gates": [{"id": "correct.secrets.argv", "version": 1}]}}
    sweep = tmp_path / "research" / "simpl"
    (sweep / "explorers").mkdir(parents=True)
    assert registry.repo_of(sweep / "explorers", charters) == sweep
    assert registry.charter_for("simpl", charters, sweep) == "sense"
    assert registry.charter_for("research", charters, tmp_path / "research") == "g-system"
    problems, _ = registry.lint({}, {"bad": {"id": "bad", "dirs": ["research/*"]}})
    assert any("dirs entry" in p for p in problems)


def test_a_plain_clone_keeps_its_origins_charter(tmp_path):
    charters = {"g-system": {"id": "g-system", "repos": ["*"]},
                "studio": {"id": "studio", "repos": ["g-studio"], "extends": ["g-system"],
                           "gates": [{"id": "correct.secrets.argv", "version": 1}]}}
    git = lambda *a: subprocess.run(["git", *a], check=True, capture_output=True)
    main = tmp_path / "g-studio"
    git("init", "-q", str(main))
    git("-C", str(main), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")
    clone = tmp_path / "bt" / "repo"
    git("clone", "-q", str(main), str(clone))
    assert registry.in_scope(clone, "", charters)[0] == "studio"
    git("-C", str(clone), "remote", "set-url", "origin", "git@github.com:Volcanex/g-studio.git")
    assert registry.in_scope(clone, "", charters)[0] == "studio"
    git("-C", str(clone), "remote", "remove", "origin")
    assert registry.in_scope(clone, "", charters)[0] == "g-system"


def test_tied_charters_both_hold_and_each_gate_keeps_its_paths():
    cid, scoped = registry.in_scope(Path("/x/g-engine"), "v2/sim", CHARTERS)
    assert cid == "g-engine"
    assert {e["id"]: e for e in scoped}["correct.engine.range-default"]["blocking"]
    assert "correct.engine.range-default" not in {e["id"] for e in registry.in_scope(Path("/x/g-engine"), "v3/core", CHARTERS)[1]}


def test_a_shared_parent_never_undoes_a_tied_charters_entry():
    charters = {"base": {"id": "base", "repos": ["*"], "gates": [{"id": "g", "version": 1}]},
                "a": {"id": "a", "repos": ["r"], "extends": ["base"], "gates": [{"id": "g", "version": 1, "blocking": True}]},
                "b": {"id": "b", "repos": ["r"], "extends": ["base"], "gates": [{"id": "h", "version": 1, "paths": ["new/**"]}]}}
    cid, scoped = registry.in_scope(Path("/x/r"), "old", charters)
    assert cid == "a" and [(e["id"], e["charter"], e.get("blocking")) for e in scoped] == [("g", "a", True)]
    assert {e["id"] for e in registry.in_scope(Path("/x/r"), "new/x", charters)[1]} == {"g", "h"}


def test_a_deeper_charter_on_another_branch_never_silences_a_sibling():
    # fasra-chat (six deep) hid fasra-move and fasra-ui (five deep) in gsp-fasra from 2026-12-03 to 2026-12-12.
    charters = {"base": {"id": "base", "repos": ["*"]},
                "site": {"id": "site", "repos": ["r"], "extends": ["base"], "gates": [{"id": "s", "version": 1}]},
                "assist": {"id": "assist", "repos": ["r"], "extends": ["site"]},
                "chat": {"id": "chat", "repos": ["r"], "extends": ["assist"], "gates": [{"id": "c", "version": 1}]},
                "move": {"id": "move", "repos": ["r"], "extends": ["site"], "gates": [{"id": "m", "version": 1}]}}
    assert sorted(registry.charters_for("r", charters)) == ["chat", "move"]
    assert {e["id"] for e in registry.in_scope(Path("/x/r"), "", charters)[1]} == {"s", "c", "m"}


def test_lint_refuses_tied_charters_that_pin_the_same_gate():
    gid = "correct.secrets.git-history"
    pin = {"id": gid, "version": GATES[gid]["version"]}
    charters = {"a": {"id": "a", "repos": ["r"], "gates": [pin]}, "b": {"id": "b", "repos": ["r"], "gates": [pin]}}
    problems, _ = registry.lint(GATES, charters)
    assert any("a and b both name r" in p and gid in p for p in problems)


def test_retired_charter_and_gates_never_fire_or_read_silent():
    # fasra-admin and its two gates were retired 2026-12-02 with G-Studio's bridge.
    assert "fasra-admin" not in CHARTERS and "fasra-admin" in registry.load_charters(retired=True)
    cid, scoped = registry.in_scope(Path("/x/g-studio"), "web/src/screens/site/screens.js", CHARTERS)
    ids = {e["id"] for e in scoped}
    assert cid != "fasra-admin"
    assert not ids & {"correct.admin.replacement-parity", "correct.admin.declared-rail"}
    problems, warnings = registry.lint(GATES, CHARTERS, retired=registry.load_charters(retired=True))
    assert problems == [] and not any("correct.admin." in w for w in warnings)


def test_lint_holds_retired_entries_to_their_record():
    gate = dict(GATES["correct.admin.declared-rail"], retired={"date": "2026-12-02", "reason": "x", "by": "y",
                                                                  "replaced_by": "correct.no.such"})
    live = {"c": {"id": "c", "repos": ["*"], "gates": [{"id": "correct.admin.declared-rail", "version": gate["version"]}]}}
    problems, _ = registry.lint({"correct.admin.declared-rail": gate}, live,
                                retired={"old": {"id": "old", "retired": {"reason": "x"}}})
    assert any("not a gate" in p for p in problems)
    assert any("a live charter still pins it" in p for p in problems)
    assert any("charter old: retired is missing date" in p for p in problems)
