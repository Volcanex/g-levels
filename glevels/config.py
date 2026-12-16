"""Where an instance's rules, ledger and alerts live.

The engine knows no person, host or product. An instance (one operator's system, a client's) is a
config file:

    instance = "fasra"                     # names the default ledger
    packs = ["core", "fasra"]              # rule packs, loaded in order; first definition of an id wins
    pack_paths = ["~/f-core/levels"]       # where a named pack is looked for (see find_pack)
    ledger = "~/.local/state/glevels/fasra.jsonl"
    base = ["g-system"]                    # charters every repo of the instance holds
    repos = ["~/*"]                        # checkouts whose declarations lint and the project views read
    alert = "{here}/alert"                 # run on every waiver: GLEVELS_ALERT_TITLE/BODY in env, both on stdin;
                                           # {here} is the directory of the config file that set it
    charters = ["fasra-site"]              # repo config only: the charters this repo holds
    [auto_waive]                           # when a gate waives itself, with an alert
    crash_loop = 3                         # the sensor could not run this many times in a row
    same_fault = 3                         # the same fault across this many different commits
    days = 7                               # how long an automatic waiver lasts (a new gate version ends it)
    [gate]
    sensor_timeout = 1200                  # seconds before a sensor is stopped and counted impossible
    [gate.timeouts]                        # per gate id, over the gate's own [sensor] timeout; a charter's
    "correct.security.tenant-isolation" = 3600   # [[gates]] entry `timeout` wins over this for its scope
    [env]                                  # handed to every sensor, ~ and {here} expanded
    GLOOM_SRC = "{here}/../../g-loom"

Relative paths are from the directory the config file really lives in (or the repo root, for a repo
config), so an instance can keep its config beside its pack and symlink it into ~/.config.
Found at GLEVELS_CONFIG, else <repo>/.glevels/config.toml laid over ~/.config/glevels/config.toml.
A repo config naming another instance than the user's keeps only the user's `alert`: a client repo
runs its own packs and ledger on the operator's machine without inheriting anything else.

A pack is a directory: pack.toml (name, version), gates/*.toml, charters/*.toml, optional sensors/
(referenced from gate commands as {pack}/sensors/...) and systems.json (house systems for onsystem).
"""

import os
import tomllib
from dataclasses import dataclass, field
from importlib import metadata, resources
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
LEGACY_ROOT = PACKAGE.parent
AUTO_WAIVE = {"crash_loop": 3, "same_fault": 3, "days": 7}


def _xdg(var, fallback):
    return Path(os.environ.get(var) or Path.home() / fallback)


def user_config_path():
    return _xdg("XDG_CONFIG_HOME", ".config") / "glevels" / "config.toml"


def state_dir():
    return _xdg("XDG_STATE_HOME", ".local/state") / "glevels"


def expand(value, base=None):
    p = Path(os.path.expandvars(os.path.expanduser(str(value))))
    return p if p.is_absolute() or base is None else (Path(base) / p)


@dataclass
class Pack:
    name: str
    dir: Path
    version: str = "0"
    source: str = ""

    @classmethod
    def at(cls, path, source=""):
        path = Path(path).resolve()
        meta = {}
        if (path / "pack.toml").exists():
            meta = tomllib.loads((path / "pack.toml").read_text())
        return cls(meta.get("name", path.name), path, str(meta.get("version", "0")), source or str(path))

    @property
    def systems(self):
        p = self.dir / "systems.json"
        return p if p.exists() else None


@dataclass
class Config:
    instance: str = "default"
    packs: list = field(default_factory=list)
    ledger: Path = None
    base: list = field(default_factory=list)
    repos: list = field(default_factory=list)
    alert: str = ""
    charters: list = None
    auto_waive: dict = field(default_factory=lambda: dict(AUTO_WAIVE))
    env: dict = field(default_factory=dict)
    gate: dict = field(default_factory=lambda: {"sensor_timeout": 1200})
    sources: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    repo: Path = None

    def sensor_env(self):
        """What every sensor process gets on top of the caller's environment."""
        env = {k: str(expand(v)) if isinstance(v, str) and v.startswith("~") else str(v) for k, v in self.env.items()}
        env["GLEVELS"] = str(LEGACY_ROOT)
        systems = [str(p.systems) for p in self.packs if p.systems]
        if systems:
            env["GLEVELS_SYSTEMS"] = os.pathsep.join(systems)
        env["GLEVELS_INSTANCE"] = self.instance
        return env


def builtin_core():
    return Pack.at(Path(str(resources.files("glevels") / "rules")), source="builtin")


def entry_point_packs():
    out = {}
    try:
        for ep in metadata.entry_points(group="glevels.packs"):
            try:
                mod = ep.load()
                out[ep.name] = Pack.at(Path(mod.__file__).parent if hasattr(mod, "__file__") else Path(str(mod)),
                                       source=f"entry point {ep.value}")
            except Exception:  # a broken plugin must not stop every check
                continue
    except Exception:
        pass
    return out


def find_pack(entry, base, repo, pack_paths):
    """A pack entry: "core", a path (has a / or starts with ~ or .), or a name looked for in GLEVELS_PACK_PATHS,
    <repo>/.glevels/packs/<name>, the config's pack_paths (a pack dir whose pack.toml name or folder name
    matches) and installed glevels.packs entry points, in that order."""
    if entry == "core":
        return builtin_core()
    if "/" in entry or entry.startswith(("~", ".")):
        p = expand(entry, base)
        return Pack.at(p) if p.is_dir() else None
    candidates = [Path(x) for x in os.environ.get("GLEVELS_PACK_PATHS", "").split(os.pathsep) if x]
    if repo is not None:
        candidates.append(Path(repo) / ".glevels" / "packs" / entry)
    candidates += [expand(x, base) for x in pack_paths]
    for c in candidates:
        if c.is_dir():
            pack = Pack.at(c)
            if pack.name == entry or c.name == entry:
                return pack
    return entry_point_packs().get(entry)


def _read(path):
    try:
        return tomllib.loads(Path(path).read_text())
    except FileNotFoundError:
        return None


def load(repo=None):
    """The config for work at repo (a checkout root), or for no repo."""
    explicit = os.environ.get("GLEVELS_CONFIG")
    layers = []
    if explicit:
        layers.append((Path(explicit), _read(explicit) or {}))
    else:
        user = user_config_path()
        u = _read(user)
        if u is not None:
            layers.append((user, u))
        if repo is not None:
            rp = Path(repo) / ".glevels" / "config.toml"
            r = _read(rp)
            if r is not None:
                if layers and r.get("instance") and r["instance"] != layers[0][1].get("instance"):
                    layers = [(layers[0][0], {"alert": layers[0][1]["alert"]} if layers[0][1].get("alert") else {})]
                layers.append((rp, r))
    cfg = Config(repo=Path(repo) if repo is not None else None)
    merged, bases = {}, {}
    for path, doc in layers:
        cfg.sources.append(str(path))
        # Relative paths in a repo config are from the repo root; in any other config from the directory
        # the file really lives in (a symlinked ~/.config/glevels/config.toml points into the instance repo).
        base = Path(repo) if path.parent.name == ".glevels" and repo is not None else path.resolve().parent
        for k, v in doc.items():
            if k == "env":
                merged.setdefault(k, {}).update({n: str(x).replace("{here}", str(base)) for n, x in v.items()})
            elif k in ("auto_waive", "gate"):
                timeouts = dict(merged.get(k, {}).get("timeouts") or {})
                merged.setdefault(k, {}).update(v)
                if k == "gate" and isinstance(v.get("timeouts"), dict):
                    # A repo's [gate.timeouts] adds to the user config's, per gate id, instead of replacing it.
                    merged[k]["timeouts"] = dict(timeouts, **v["timeouts"])
            else:
                merged[k] = v
                bases[k] = base
    cfg.instance = merged.get("instance", "default")
    cfg.base = list(merged.get("base", []))
    cfg.repos = [os.path.normpath(expand(x, bases.get("repos"))) for x in merged.get("repos", [])]
    cfg.alert = merged.get("alert", "").replace("{here}", str(bases.get("alert", "")))
    cfg.charters = merged.get("charters")
    cfg.env = merged.get("env", {})
    cfg.auto_waive.update(merged.get("auto_waive", {}))
    cfg.gate.update(merged.get("gate", {}))

    legacy = os.environ.get("GLEVELS_ROOT")
    checkout = False
    if legacy:
        # A whole registry in the old layout (Baseline's b-levels): it is the only pack.
        cfg.packs = [Pack.at(legacy)]
    else:
        entries = merged.get("packs")
        if entries is None:
            entries = ["core"] + sorted(entry_point_packs())
            # A development checkout still holding the old top-level gates/ and charters/.
            if (LEGACY_ROOT / "gates").is_dir() and (LEGACY_ROOT / "charters").is_dir():
                entries.append(str(LEGACY_ROOT))
                checkout = True
        for e in entries:
            pack = find_pack(e, bases.get("packs", Path.cwd()), repo, merged.get("pack_paths", []))
            if pack is None:
                cfg.problems.append(f"pack {e!r} not found (config {', '.join(cfg.sources) or 'defaults'})")
            elif all(p.dir != pack.dir for p in cfg.packs):
                cfg.packs.append(pack)

    if os.environ.get("GLEVELS_LOG"):
        cfg.ledger = Path(os.environ["GLEVELS_LOG"])
    elif merged.get("ledger"):
        cfg.ledger = expand(merged["ledger"], bases.get("ledger"))
    elif legacy or checkout:
        cfg.ledger = Path(legacy or LEGACY_ROOT) / "var" / "results.jsonl"
    else:
        cfg.ledger = state_dir() / f"{cfg.instance}.jsonl"
    return cfg


_ACTIVE = None


def active():
    global _ACTIVE
    if _ACTIVE is None:
        _ACTIVE = load(None)
    return _ACTIVE


def activate(repo=None):
    """Load the config for repo, make it the one the registry and ledger use, and export its sensor env."""
    global _ACTIVE
    _ACTIVE = load(repo)
    os.environ.update(_ACTIVE.sensor_env())
    return _ACTIVE


def reset():
    global _ACTIVE
    _ACTIVE = None
