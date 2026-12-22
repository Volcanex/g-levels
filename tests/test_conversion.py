import json

import pytest

from glevels import conversion


def cap(cid, **over):
    row = {"id": cid, "kind": "view", "what": "A score out of 100 for the site", "where": "content.html:10",
           "endpoint": None, "writes": False, "spends": None, "status": "missing", "evidence": ""}
    row.update(over)
    return row


def page(caps, **over):
    data = {"old": "/start", "source": "geo/pages/start/content.html", "title": "Start",
            "purpose": "Names a site and starts the first audits", "capabilities": caps}
    data.update(over)
    return data


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "convert/start/parity").mkdir(parents=True)
    (tmp_path / "views/start").mkdir(parents=True)
    return tmp_path


def run(repo, pages, source, capsys, *extra):
    for name, data in pages.items():
        (repo / "convert/start/parity" / f"{name}.json").write_text(json.dumps(data))
    if source is not None:
        (repo / "views/start/view.js").write_text(source)
    code = conversion.main([str(repo), *extra])
    return code, capsys.readouterr().out


MET = dict(status="met", evidence="views/start/view.js Score, seen on the stand-in at 390 and 1440")
SOURCE = "const CALLS = {status: '/api/geo/onboarding/status', one: `/api/geo/reports/${id}/full`}\n"


def test_an_inventory_nobody_has_built_is_all_catches(repo, capsys):
    caps = [cap("start.01", kind="state", what="Waiting, the four audits tick over one by one"),
            cap("start.02", endpoint="GET /api/geo/onboarding/status?save_id="),
            cap("start.03", kind="action", endpoint="POST /api/geo/onboarding/email", writes=True, spends="one email sent")]
    code, out = run(repo, {"start": page(caps)}, None, capsys)
    assert code == 1
    assert "0 of 3 met, 3 missing" in out and "blocking: 3" in out
    assert "missing start.01 state: Waiting" in out
    assert "writes or spends, try it on staging only, spends: one email sent" in out


def test_summary_prints_counts_only(repo, capsys):
    code, out = run(repo, {"start": page([cap("start.01")])}, None, capsys, "--summary")
    assert code == 1 and "blocking: 1" in out and "missing start.01" not in out


def test_clean_flow_passes(repo, capsys):
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status?save_id=", **MET),
            cap("start.02", kind="drill", endpoint="GET /api/geo/reports/{id}/full; GET /api/geo/onboarding/status", **MET),
            cap("start.03", kind="state", what="Empty: no audits yet", **MET)]
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, SOURCE, capsys)
    assert code == 0, out
    assert "3 of 3 met, 0 missing" in out and "blocking" not in out


def test_met_with_no_evidence_is_refused(repo, capsys):
    caps = [cap("start.01", status="met", evidence=" ")]
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, SOURCE, capsys)
    assert code == 1 and "start.01: met with no evidence" in out


def test_met_with_no_view_to_check_is_refused(repo, capsys):
    code, out = run(repo, {"start": page([cap("start.01", **MET)])}, None, capsys)
    assert code == 1 and "marked met but no view source is named" in out


def test_a_builder_cannot_waive_alone(repo, capsys):
    code, out = run(repo, {"start": page([cap("start.01", status="waived")])}, None, capsys)
    assert code == 1 and "only the owner waives" in out


def test_an_owner_waiver_passes_and_is_always_shown(repo, capsys):
    caps = [cap("start.01", status="waived", waived_by="Gabriel", reason="The old tooltip repeated the heading", review="2027-01-15")]
    code, out = run(repo, {"start": page(caps)}, None, capsys)
    assert code == 0 and "1 waived" in out and "waived by Gabriel until 2027-01-15" in out


def test_met_but_the_view_never_calls_the_endpoint(repo, capsys):
    caps = [cap("start.01", endpoint="GET /api/geo/starter_snapshot?run_id=", **MET)]
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, SOURCE, capsys)
    assert code == 1
    assert "marked met, but the view's source never names /api/geo/starter_snapshot" in out


def test_a_call_the_old_screen_never_made_is_a_catch(repo, capsys):
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    source = SOURCE + "fetch('/api/core/auth/me')\n"
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, source, capsys)
    assert code == 1
    assert "view.js calls /api/core/auth/me, which the old screen never called" in out


def test_an_added_call_needs_a_reason_and_becomes_a_lead(repo, capsys):
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    source = SOURCE + "fetch('/api/core/auth/actor')\n"
    added = [{"endpoint": "GET /api/core/auth/actor", "why": "Reads who is signed in without creating an anonymous user"}]
    code, out = run(repo, {"start": page(caps, view=["views/start"], added=added)}, source, capsys)
    assert code == 0, out
    assert "added endpoint /api/core/auth/actor" in out
    code, out = run(repo, {"start": page(caps, view=["views/start"], added=[{"endpoint": "GET /api/core/auth/actor"}])}, source, capsys)
    assert code == 1 and "an added line needs an endpoint under /api/ and a why" in out


def test_a_path_built_from_a_prefix_is_a_lead_not_a_pass(repo, capsys):
    caps = [cap("start.01", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    source = "const one = '/api/geo/reports/' + id + '/full'\n"
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, source, capsys)
    assert code == 0, out
    assert "builds a path from /api/geo/reports, read the full path by hand" in out


def test_one_flow_shares_endpoints_across_its_pages(repo, capsys):
    first = page([cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET)], view=["views/start"])
    second = page([cap("results.01", endpoint="GET /api/geo/reports/{id}/full", **MET)], old="/start/results")
    code, out = run(repo, {"start": first, "results": second}, SOURCE, capsys)
    assert code == 0, out
    assert "across 2 old pages" in out


def test_a_page_the_owner_retired_is_not_counted(repo, capsys):
    kept = page([cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
                 cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)], view=["views/start"])
    gone = page([cap("trial.01")], old="/trial", decision="retire", decision_by="owner", decision_reason="Folded into the first screen")
    code, out = run(repo, {"start": kept, "trial": gone}, SOURCE, capsys)
    assert code == 0, out
    proposed = dict(gone, decision_by="proposed, the owner has not ruled")
    code, out = run(repo, {"start": kept, "trial": proposed}, SOURCE, capsys)
    assert code == 1 and "missing trial.01" in out


def test_broken_files_are_refused(repo, capsys):
    (repo / "convert/start/parity/bad.json").write_text("{not json")
    code, out = run(repo, {"start": page([cap("a.01"), cap("a.01", kind="graph")])}, None, capsys)
    assert code == 1
    assert "bad.json: does not read as JSON" in out and "a.01: id used twice" in out and "kind 'graph'" in out


def test_no_parity_files_cannot_run(tmp_path, capsys):
    assert conversion.main([str(tmp_path)]) == 2
    assert "impossible: no parity files found" in capsys.readouterr().out


def test_a_target_that_does_not_exist_cannot_run(tmp_path, capsys):
    assert conversion.main([str(tmp_path / "gone")]) == 2
    assert "impossible:" in capsys.readouterr().out


def test_a_malformed_record_fails_and_still_shows_the_other_catches(repo, capsys):
    code, out = run(repo, {"start": page([cap("start.01", kind="read"), cap("start.02")])}, "", capsys)
    assert code == 1
    assert "refused: 1" in out and "impossible" not in out
    assert "blocking: " in out and "missing start.02" in out


def registry(repo, folder, entries, js=False):
    (repo / folder).mkdir(parents=True, exist_ok=True)
    if js:
        rows = "\n".join(f"  {{name: '{n}', method: 'GET', path: '{p}', access: 'read', spends: null, needs: null}}," for n, p in entries)
        (repo / folder / "calls.js").write_text(f"// GET /api/core/never/read writes nothing\nexport const CALLS = [\n{rows}\n]\n")
    else:
        rows = [{"name": n, "method": "GET", "path": p, "access": "read", "spends": None, "needs": None} for n, p in entries]
        (repo / folder / "calls.json").write_text(json.dumps(rows))


SHARED = [("onboarding.status", "/api/geo/onboarding/status"), ("reports.full", "/api/geo/reports/{report_id}/full"),
          ("users.list", "/api/core/admin/users"), ("billing.subs", "/api/core/admin/subscriptions")]
USES = "core.call('onboarding.status')\ncore.call('reports.full', {params: {report_id: id}})\n"


def test_a_shared_registry_counts_only_the_names_the_flow_uses(repo, capsys):
    registry(repo, "views", SHARED)
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    code, out = run(repo, {"start": page(caps, view=["views/start", "views/calls.json"])}, USES, capsys)
    assert code == 0, out
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, USES, capsys)
    assert code == 0, out


def test_a_used_name_the_old_screen_never_called_is_a_catch(repo, capsys):
    registry(repo, "views", SHARED)
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, USES + "core.call('users.list')\n", capsys)
    assert code == 1
    assert "view.js (users.list) calls /api/core/admin/users, which the old screen never called" in out


def test_a_registered_endpoint_the_flow_never_names_is_not_met(repo, capsys):
    registry(repo, "views", SHARED)
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET),
            cap("start.03", endpoint="GET /api/core/admin/subscriptions", **MET)]
    code, out = run(repo, {"start": page(caps, view=["views/start", "views/calls.json"])}, USES, capsys)
    assert code == 1
    assert "never names /api/core/admin/subscriptions: start.03" in out


def test_a_registry_imported_by_another_is_read_and_its_comments_are_not_source(repo, capsys):
    registry(repo, "core", SHARED, js=True)
    (repo / "views/calls.js").write_text("import {addCalls} from '../core/calls.js'\n")
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, USES, capsys)
    assert code == 0, out
    assert "never/read" not in out


def test_a_path_inside_another_sites_url_is_not_a_call_but_a_bare_one_is(repo, capsys):
    caps = [cap("start.01", endpoint="GET /api/geo/onboarding/status", **MET),
            cap("start.02", endpoint="GET /api/geo/reports/{id}/full", **MET)]
    source = SOURCE + "const docs = ['https://developers.example.com/ads/api/docs/targeting/criteria', `https://${host}/api/x/y`]\n"
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, source, capsys)
    assert code == 0, out
    code, out = run(repo, {"start": page(caps, view=["views/start"])}, source + "// mirrors geo/api/supergraph.py\n", capsys)
    assert code == 1 and "view.js calls /api/supergraph.py, which the old screen never called" in out


BOTH = [cap("start.01", endpoint="GET /api/geo/onboarding/status?save_id=", **MET),
        cap("start.02", kind="drill", endpoint="GET /api/geo/reports/{id}/full", **MET)]


@pytest.fixture
def outside(tmp_path_factory):
    """A folder beside the repo holding a view file that must never be read."""
    out = tmp_path_factory.mktemp("outside")
    (out / "leak.js").write_text("fetch('/api/geo/leak')\n")
    return out


def test_a_view_name_outside_the_repo_is_refused_and_never_walked(repo, outside, capsys):
    # Fasra CI: a view name resolving to / walked the host until rglob died on /proc/1/cwd.
    import os
    for name in ("/", "../..", str(outside), os.path.relpath(outside, repo), "views/../../" + outside.name):
        code, out = run(repo, {"start": page(BOTH, view=["views/start", name])}, SOURCE, capsys)
        assert code == 1, out
        assert f"view {name} resolves outside the repo root" in out and "leak" not in out


def test_a_view_folder_skips_links_out_and_unreadable_entries(repo, outside, capsys):
    import os
    views = repo / "views/start"
    (views / "out").symlink_to(outside, target_is_directory=True)
    (views / "leak.js").symlink_to(outside / "leak.js")
    (views / "root").symlink_to("/", target_is_directory=True)
    if os.path.exists("/proc/1"):
        (views / "proc.js").symlink_to("/proc/1/cwd")
    locked, unreadable = views / "locked", views / "unreadable.js"
    locked.mkdir()
    (locked / "hidden.js").write_text("fetch('/api/geo/hidden')\n")
    unreadable.write_text("fetch('/api/geo/hidden')\n")
    locked.chmod(0)
    unreadable.chmod(0)
    try:
        code, out = run(repo, {"start": page(BOTH, view=["views/start"])}, SOURCE, capsys)
    finally:
        locked.chmod(0o755)
        unreadable.chmod(0o644)
    assert code == 0, out
    assert "leak" not in out
    if os.geteuid() != 0:  # root reads a mode-0 file, so only an ordinary user proves the skip
        assert "hidden" not in out


BUILT = "const K = KINDS[kind]\ncore.call(K.api + '.list')\n"
KINDS_JS = "export const KINDS = {a: {api: 'fanout'}, b: {api: 'site_pulse'}, c: {api: 'gone'}}\n"
BUILT_CALLS = json.dumps([{"name": f"{k}.{verb}", "method": "GET", "path": f"/api/geo/{k}/{verb}"}
                          for k in ("fanout", "site_pulse") for verb in ("list", "delete")])


def built_flow(repo, capsys, view=BUILT, kinds=KINDS_JS, calls=BUILT_CALLS, endpoints=("fanout", "site_pulse")):
    (repo / "views/start/kinds.js").write_text(kinds)
    (repo / "views/start/calls.json").write_text(calls)
    caps = [cap(f"start.{e}", endpoint=f"GET /api/geo/{e}/list", **MET) for e in endpoints]
    return run(repo, {"start": page(caps, view=["views/start"])}, view, capsys)


def test_a_name_built_from_a_kind_counts_once_per_kind(repo, capsys):
    code, out = built_flow(repo, capsys)
    assert code == 0, out


@pytest.mark.parametrize("broken", [
    {"view": BUILT.replace(".list", ".delete")},                      # the page stops asking for the list
    {"kinds": KINDS_JS.replace("site_pulse", "other")},               # the kind goes
    {"calls": BUILT_CALLS.replace('"site_pulse.list"', '"x.list"')},  # the registry entry goes
])
def test_a_built_name_still_needs_its_kind_its_verb_and_its_entry(repo, capsys, broken):
    code, out = built_flow(repo, capsys, **broken)
    assert code == 1 and "never names /api/geo/site_pulse/list: start.site_pulse" in out


def test_a_built_name_the_old_screen_never_called_is_a_catch(repo, capsys):
    code, out = built_flow(repo, capsys, endpoints=("fanout",))
    assert code == 1 and "site_pulse.list) calls /api/geo/site_pulse/list, which the old screen never called" in out


def flow(repo, name, caps, stem="page", **over):
    folder = repo / "convert" / name / "parity"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stem}.json").write_text(json.dumps(page(caps, **over)))


def ratchet(repo, capsys, *extra):
    code = conversion.main([str(repo), "--baseline", "convert/baseline.json", *extra])
    return code, capsys.readouterr().out


@pytest.fixture
def known(repo, capsys):
    """Two flows with three known gaps, one built row, and the baseline that lists them."""
    (repo / "views/start/view.js").write_text("export const View = 1\n")
    flow(repo, "start", [cap("start.01"), cap("start.02"), cap("start.03", **MET)], view=["views/start"])
    flow(repo, "team", [cap("team.01")])
    assert ratchet(repo, capsys, "--update", "--seed")[0] == 0
    return repo


def unwritten(repo, capsys, *args):
    """--update must refuse, leaving the baseline as it was."""
    path = repo / "convert/baseline.json"
    before = path.read_text() if path.exists() else None
    code, _ = ratchet(repo, capsys, "--update", *args)
    assert code == 1 and (path.read_text() if path.exists() else None) == before


def test_known_gaps_pass_and_are_still_counted(known, capsys):
    code, out = ratchet(known, capsys)
    assert code == 0
    assert out.strip().split("\n\n")[-1] == ("met, no new gap. NOT complete: 3 known gaps are still not built, "
                                             "by flow: start 2, team 1")
    assert conversion.main([str(known)]) == 1  # without the baseline nothing changes


def test_a_new_gap_fails_even_when_another_closed(known, capsys):
    flow(known, "start", [cap("start.01", **MET), cap("start.02"), cap("start.03")], view=["views/start"])
    code, out = ratchet(known, capsys)
    assert code == 1 and "new: start: missing start.03" in out and "2 known gaps are still not built" in out
    unwritten(known, capsys)


def test_a_new_kind_of_catch_on_a_known_row_fails(known, capsys):
    flow(known, "start", [cap("start.01", endpoint="GET /api/geo/nowhere", **MET), cap("start.02"),
                          cap("start.03", **MET)], view=["views/start"])
    code, out = ratchet(known, capsys)
    assert code == 1 and "new: start: marked met, but the view's source never names /api/geo/nowhere" in out
    unwritten(known, capsys)


def test_a_new_call_fails(known, capsys):
    (known / "views/start/view.js").write_text("fetch('/api/geo/other')\n")
    code, out = ratchet(known, capsys)
    assert code == 1 and "new: start: view.js calls /api/geo/other" in out
    unwritten(known, capsys)


def test_a_fixed_gap_left_in_the_baseline_fails_until_updated(known, capsys):
    flow(known, "start", [cap("start.01", **MET), cap("start.02"), cap("start.03", **MET)], view=["views/start"])
    code, out = ratchet(known, capsys)
    assert code == 1 and "listed but no longer a gap: start: start.01 (missing)" in out
    assert ratchet(known, capsys, "--update")[0] == 0
    assert json.loads((known / "convert/baseline.json").read_text())["gaps"] == {
        "start": {"missing": ["start.02"]}, "team": {"missing": ["team.01"]}}
    assert ratchet(known, capsys)[0] == 0


def test_a_malformed_record_fails_and_is_never_listed(known, capsys):
    flow(known, "team", [cap("team.01", kind="gadget")])
    code, out = ratchet(known, capsys)
    assert code == 1 and "refused: " in out and "gadget" in out and "1 refused" in out
    unwritten(known, capsys)
    (known / "convert/baseline.json").unlink()
    unwritten(known, capsys, "--seed")


def test_a_record_file_that_is_not_json_fails(known, capsys):
    (known / "convert/team/parity/page.json").write_text("{")
    assert ratchet(known, capsys)[0] == 1
    unwritten(known, capsys)


def test_a_deleted_record_flow_or_convert_folder_fails(known, capsys):
    flow(known, "team", [cap("team.02", **MET)], stem="built", view=["views/start"])
    assert "record not in the baseline: team/built" in ratchet(known, capsys)[1]
    assert ratchet(known, capsys, "--update")[0] == 0
    (known / "convert/team/parity/built.json").unlink()  # held no gap, and still counts
    code, out = ratchet(known, capsys)
    assert code == 1 and "gone: the record team/built" in out
    (known / "convert/team/parity/page.json").unlink()
    (known / "convert/team/parity").rmdir()
    code, out = ratchet(known, capsys)
    assert code == 1 and "gone: the record team/page" in out
    unwritten(known, capsys)
    (known / "convert/start/parity/page.json").unlink()
    assert ratchet(known, capsys)[0] == 1


def test_a_deleted_or_renamed_row_fails(known, capsys):
    flow(known, "start", [cap("start.01"), cap("start.02")])
    assert "gone: the record start/page has 2 rows and had 3" in ratchet(known, capsys)[1]
    unwritten(known, capsys)
    flow(known, "start", [cap("start.01"), cap("start.09", **MET), cap("start.03", **MET)], view=["views/start"])
    code, out = ratchet(known, capsys)
    assert code == 1 and "gone: start: start.02" in out
    unwritten(known, capsys)


@pytest.mark.parametrize("text", [None, "{", "[]", '{"records": {}}', '{"records": {}, "gaps": {"a": {"missing": ["x", "x"]}}}'])
def test_a_missing_or_broken_baseline_fails(known, capsys, text):
    path = known / "convert/baseline.json"
    path.unlink() if text is None else path.write_text(text)
    code, out = ratchet(known, capsys)
    assert code == 1 and "no usable baseline" in out
    unwritten(known, capsys)


def test_seed_never_replaces_a_baseline(known, capsys):
    flow(known, "team", [cap("team.01"), cap("team.02")])
    unwritten(known, capsys, "--seed")
