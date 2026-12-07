"""correct.loom.no-copies: a fake g-loom git repo and a fake app repo in tmp_path."""
import hashlib
import json
import subprocess

from glevels import loomcopies

CHAT = "// g-loom chat core\n" + "export function send(m) { return m }\n" * 12
PRESENCE = "// g-loom presence\n" + "export const who = new Map()\n" * 12
SHIM = "from gloom.textmap import *  # noqa\n"


def _git(d, *args):
    return subprocess.run(["git", "-C", str(d), *args], capture_output=True, text=True, check=True).stdout.strip()


def _gloom(tmp_path):
    src = tmp_path / "g-loom"
    (src / "web/src/lib").mkdir(parents=True)
    (src / "web/src/lib/chat.js").write_text(CHAT)
    (src / "web/src/lib/presence.js").write_text(PRESENCE)
    subprocess.run(["git", "init", "-q", str(src)], check=True)
    _git(src, "add", "-A")
    _git(src, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "v1")
    _git(src, "tag", "v0.5.5")
    return src, _git(src, "rev-parse", "HEAD")


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _app(tmp_path, sha, tag="v0.5.5", files=None, extra=None):
    app = tmp_path / "app"
    lib = app / "site/team/lib"
    lib.mkdir(parents=True)
    (app / "os/works").mkdir(parents=True)
    (app / "os/works/gloom.pin").write_text(f"v0.5.5 {sha}\n")
    (lib / "chat.js").write_text(CHAT)
    vendor = {"repo": "Volcanex/g-loom", "tag": tag, "sha": sha, "path": "web/src/lib",
              "files": files if files is not None else {"chat.js": _sha(CHAT)}}
    (lib / "VENDOR.json").write_text(json.dumps(vendor))
    (app / "gstudio").mkdir()
    (app / "gstudio/textmap.py").write_text(SHIM)
    (app / "site/own.js").write_text("// our own code\n" + "export const x = 1\n" * 20)
    for rel, body in (extra or {}).items():
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        (app / rel).write_text(body)
    return app


def test_clean_passes(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, sha)
    assert loomcopies.main([str(app), "--gloom", str(src)]) == 0
    assert "met" in capsys.readouterr().out


def test_original_old_tag_caught(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, sha, tag="v0.1.3")
    assert loomcopies.main([str(app), "--gloom", str(src)]) == 1
    assert "vendored from g-loom v0.1.3 but the pin runs v0.5.5" in capsys.readouterr().out


def test_unrecorded_copy_caught(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, sha, extra={"site/studio/presence.js": PRESENCE})
    assert loomcopies.main([str(app), "--gloom", str(src)]) == 1
    out = capsys.readouterr().out
    assert "site/studio/presence.js: byte copy of g-loom web/src/lib/presence.js" in out
    # an allow glob covers a deliberate fixture
    assert loomcopies.main([str(app), "--gloom", str(src), "--allow", "site/studio/*"]) == 0


def test_edited_vendored_file_caught(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, sha)
    (app / "site/team/lib/chat.js").write_text(CHAT + "// local fix\n")
    assert loomcopies.main([str(app), "--gloom", str(src)]) == 1
    assert "site/team/lib/chat.js: bytes differ from the sha256" in capsys.readouterr().out


def test_pins_disagree_caught(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, sha, extra={"gloom.pin": "v0.4.0 " + "a" * 40 + "\n"})
    assert loomcopies.main([str(app), "--gloom", str(src)]) == 1
    assert "gloom.pin files disagree" in capsys.readouterr().out


def test_unreadable_vendor_shape_caught(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, sha, files={})
    assert loomcopies.main([str(app), "--gloom", str(src)]) == 1
    assert "has no \"files\" map" in capsys.readouterr().out


def test_cannot_run(tmp_path, capsys):
    src, sha = _gloom(tmp_path)
    app = _app(tmp_path, "b" * 40)
    assert loomcopies.main([str(app), "--gloom", str(src)]) == loomcopies.CANNOT_RUN
    assert "lacks the pinned sha" in capsys.readouterr().out
    assert loomcopies.main([str(app), "--gloom", str(tmp_path / "nowhere")]) == loomcopies.CANNOT_RUN
    assert "no g-loom clone" in capsys.readouterr().out


def test_other_vendor_header_skipped(tmp_path):
    src, sha = _gloom(tmp_path)
    kit = "/* g-design@1.8.0 g-ui-preact, vendored, do not edit. */\n" + "export const k = 1\n" * 20
    gl = tmp_path / "g-loom"
    (gl / "web/src/kit").mkdir(parents=True)
    (gl / "web/src/kit/core.js").write_text(kit)
    _git(gl, "add", "-A")
    _git(gl, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "kit")
    sha = _git(gl, "rev-parse", "HEAD")
    app = _app(tmp_path, sha, tag=None, extra={"web/src/kit/core.js": kit})
    (app / "os/works/gloom.pin").write_text(sha + "\n")
    assert loomcopies.main([str(app), "--gloom", str(gl)]) == 0
