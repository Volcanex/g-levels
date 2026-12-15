import os
import tempfile
from pathlib import Path

import pytest

# Some tests hold Gabriel's real charters (g-site, wing, g-engine) to their behaviour. Those live in the
# gp pack (gp-core/levels), not here: find it (GLEVELS_TEST_GP, else a gp-core or gcore checkout beside
# this one) and run the suite as that instance. Without it, tests marked instance_rules skip.
_HERE = Path(__file__).resolve().parents[1]
_GP = next((p for p in [Path(x) for x in [os.environ.get("GLEVELS_TEST_GP", "")] if x]
            + [_HERE.parent / "gp-core" / "levels", _HERE.parent / "gcore" / "levels"] if (p / "pack.toml").exists()), None)
if _GP is not None and "GLEVELS_CONFIG" not in os.environ:
    _cfg = Path(tempfile.mkdtemp()) / "config.toml"
    # Repos declare their charters; these stand-ins declare what the real ones do.
    for _name, _charters in {"g-site": ["g-site"], "wing": ["wing"], "g-engine": ["g-engine", "g-engine-3"],
                             "g-studio": ["g-studio", "kit", "studio-chat", "studio-mail"]}.items():
        (_cfg.parent / "repos" / _name / ".git").mkdir(parents=True)
        (_cfg.parent / "repos" / _name / "pyproject.toml").write_text(f"[tool.gcore]\ncharters = {_charters!r}\n".replace("'", '"'))
    _cfg.write_text(f'instance = "test"\npacks = ["core", "{_GP}"]\nbase = ["gp-system"]\n'
                    f'repos = ["{_cfg.parent / "repos" / "*"}"]\nledger = "{_cfg.parent / "ledger.jsonl"}"\n')
    os.environ["GLEVELS_CONFIG"] = str(_cfg)
GP_PACK = _GP


def pytest_collection_modifyitems(items):
    for item in items:
        if GP_PACK is None and item.get_closest_marker("instance_rules"):
            item.add_marker(pytest.mark.skip(reason="the gp pack (gp-core/levels) is not beside this checkout"))
        if ({"browser_available", "render", "renders"} & set(item.fixturenames)
            or item.originalname.startswith("test_browser_")
            or item.originalname in {"test_real_browser_walk_evidence", "test_rendered_url_uses_real_chromium",
                                     "test_spacing_blocks_the_failure_fixtures"}):
            item.add_marker(pytest.mark.browser)


@pytest.fixture(autouse=True, scope="session")
def contained_tmp(tmp_path_factory):
    # Sensors default their output to mkdtemp, and one suite run leaves gigabytes of renders.
    # Point them into pytest's own temp tree, which keeps only the last three runs.
    root = tmp_path_factory.mktemp("sensor-tmp")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TMPDIR", str(root))
        # Keep directories under var/ from discovering the enclosing checkout.
        mp.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path_factory.getbasetemp()), prepend=os.pathsep)
        mp.setattr(tempfile, "tempdir", None)
        yield root
