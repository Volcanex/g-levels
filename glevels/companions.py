"""Where a sensor finds its companion files (the .mjs browser halves, systems.json): the installed
glevels package's resources, so they resolve the same from a source checkout, a wheel or `pip -e`.

    from glevels.companions import companion
    subprocess.run(["node", str(companion("spacing.mjs")), ...])
"""
import atexit
from contextlib import ExitStack
from importlib import resources
from pathlib import Path

try:
    _ROOT = resources.files("glevels")
except ModuleNotFoundError:   # run as `python3 glevels/x.py` with the repo off sys.path
    _ROOT = Path(__file__).resolve().parent
_STACK = ExitStack()
atexit.register(_STACK.close)


def companion(name):
    """A real filesystem path to the package file `name` (extracted for the life of the process if need be)."""
    return _STACK.enter_context(resources.as_file(_ROOT / name))
