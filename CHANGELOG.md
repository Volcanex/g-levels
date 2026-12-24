# Changelog

One line per release; the tag's commit message says why.

- 1.1.0: `GLEVELS_SKIP` names the gates it skips (`"<gate>[,<gate>]: why"`) and the others still run; a bare reason is refused with the form to use. New gate `correct.delivery.live-contained` (sensor `livecontained.py`): a deploy contains what is live or names what it drops. New fields: `waivable = false`, `[sensor] reuse = false`, trigger `deploy`.
- 1.0.7: conversion.py exits 1, not 2, on a record it refuses, so a malformed parity file is a catch; exit 2 is left for a missing target or no parity files. `--baseline FILE` makes it a ratchet over a committed list of known gaps (`--update` only shrinks it), and it reads call names built from a kind (`K.api + '.list'`). A sensor with `report = true` has the last paragraph of its passing output printed by `glevels gate`.
- 1.0.6: `glevels gate` says on stderr which gate is running, how each ended and, every 60s, that a long sensor is still alive (`GLEVELS_PROGRESS=0` turns it off).
- 1.0.5: a charter's `[[gates]]` entry `timeout` and the config's `[gate.timeouts]` override a gate's sensor time (lint checks them); the lake viewer's sensor left the engine for Fasra's pack (f-core/levels); conversion.py never walks outside the repo and skips unreadable entries.
- 1.0.4: a sensor that runs past its timeout is stopped with its whole process group and counted impossible.
- 1.0.3: glevels waivers --repo takes a checkout path as well as a name.
- 1.0.2: results and waivers belong to the repo, not the checkout's folder name.
- 1.0.1: a sensor whose command is missing (exit 126/127) is impossible, not a catch.
