# g-levels

**Owner:** Gabriel Penman **CLI:** `glevels` (or `python3 -m glevels`) **No service, no deps** **Release:** tags `vX.Y.Z`

The engine for the making ladder: gates (L2), charters (L3), the results they produce. It is a
library: pip-installable, versioned by tag, knowing no person, host or product. Rules come in packs
and an instance config says which packs, which ledger and which alert. This repo ships the engine
and the core pack. Gabriel's rules are the `gp` pack in `gp-core/levels` (with his instance config,
`gp-core/levels/config.toml`); Fasra's are the `fasra` pack in `f-core/levels`, vendored into
gsp-fasra at `.glevels/packs/fasra`. The theory is in Volcanex/g-research
(`pieces/making-ladder.md`). The framework itself is the g-levels skill
(`gp-core/skills/g-levels/SKILL.md`). The explainer is gabrielpenman.com/charter.

## Instances, packs and membership

- **Config** (`glevels/config.py`): `GLEVELS_CONFIG`, else `<repo>/.glevels/config.toml` over
  `~/.config/glevels/config.toml`. Keys: `instance`, `packs`, `pack_paths`, `ledger`, `base`,
  `repos`, `alert`, `[auto_waive]`, `[gate]` (`sensor_timeout`, `[gate.timeouts]`: see Sensor
  timeouts below), `[env]` (handed to every sensor). Relative paths are from where
  the config file really lives; `{here}` is that directory. A repo config naming another instance
  keeps only the operator's `alert`, so a client repo runs its own rules on Gabriel's machines.
  `glevels pack list` shows what loaded.
- **Packs**: a directory with `pack.toml` (name, version), `gates/`, `charters/`, optional
  `sensors/` (`{pack}/sensors/x.py` in a gate command) and `systems.json` (house systems for
  on-system, passed as `GLEVELS_SYSTEMS`). `core` is `glevels/rules/` here: the ui, ux, product,
  delivery, security, secrets, copy, motion, render, assets, data, repo, web, video and loom gates
  and the `g-system`, `look` and `delivery` charters. A named pack is found in `GLEVELS_PACK_PATHS`,
  `<repo>/.glevels/packs/<name>`, the config's `pack_paths`, then installed `glevels.packs` entry
  points. Two packs defining one id is a lint problem. `glevels pack vendor SRC DEST` copies a pack
  into a repo with a VENDOR.json (source, version, sha, file hashes).
- **Membership is declared by the repo**: `charters = [...]` in `.glevels/config.toml`, or in
  pyproject `[tool.glevels]` / `[tool.gcore]`. A repo that declares only `[tool.gcore] design` holds
  `look`. A charter's old `repos = [...]` list still works for a repo that declares nothing, and
  lint says to move it. The config's `base` charters hold on every repo (Gabriel's is `gp-system`,
  which extends core's `g-system`). Lint reads the declarations of every checkout the `repos` globs
  reach and warns about a charter no repo declares.
- **Sensor commands** may use `{python}` (the engine's interpreter: `{python} -m glevels.spacing`)
  and `{pack}`; sensors get `GLEVELS`, `GLEVELS_PACK`, `GLEVELS_REPO`, `GLEVELS_INSTANCE` and the
  config's `[env]`. Instance paths (g-design, g-runner, g-loom, a sibling checkout) come only from
  `[env]`; a sensor missing one reports impossible (exit 2), never a guessed path.

## Layout

- `glevels/rules/gates/<id>.toml`: one core gate per file. Shared by every charter that pins it.
- `glevels/rules/charters/<id>.toml`: principles, the gates it pins by version, per-gate `paths`,
  which block, and exceptions. A narrower charter `extends` a broader one and wins per gate.
  Every charter that names a repo holds there unless a charter that extends it names the repo
  too (g-engine for `v2/` and g-engine-3 for `v3/`, fasra-chat, fasra-move and fasra-ui in
  gsp-fasra), each gate firing on its own `paths`. Depth alone decides nothing. Lint refuses
  two such charters pinning one gate.
- `glevels/`: registry loading and scope resolution (`registry.py`), the CLI (`cli.py`).
- `glevels/export.py`: a read-only JSON snapshot of the registry, results, backlog and level
  summary, for gcommand's /levels page; `project_view` exposes project charter and gate states.
  Grading still goes through `glevels grade`.
- `glevels/spacing.py`, `onsystem.py` (with `systems.json`, the house systems) and `assets.py`:
  the look sensors, each a Python CLI driving a `.mjs` Playwright half. They share spacing's
  page resolution, browser lock and memory guard. `vendor.py` pins and installs the maintained
  tools they marry (Impeccable, stylelint-declaration-strict-value) under `~/.cache/glevels/node`.
  Spacing waits up to 3s for finite animations to finish before it measures, and a fault on a box
  that is still being moved (it or an ancestor under a running transform or size animation) is a
  lead, never a block: a card flying between slots is judged where it rests. Text cut short with
  `text-overflow: ellipsis` is judged at its box's content edge, where the ellipsis ends it, so a
  padded cell that truncates on purpose passes and one that spills or has no padding still blocks.
  Sibling targets also compare flow: each `.parent > .class` pair that is out of flow (absolute,
  fixed) on every element on one page and in flow on another blocks as
  `part-flow-differs-between-screens`, the mark of a page rule reaching into a part (Fasra
  /design's tap rule made the map's labels relative on phones). Keying on the parent keeps two
  parts that share a class name apart and leaves a part's root, which hosts place, out of it.
  Under `glevels check` (GLEVELS_RENDERED with GLEVELS_PAGES) each page is compared with the
  repo's other pages, read with `spacing.mjs --flow-only`, and only the page under test is
  reported. `onsystem.py
  --package DESIGN_JSON` (or `GLEVELS_DESIGN_PACKAGE`, set through pages.json `env`) reads a
  repo's own g-design package whose language extends a house system, and counts the fonts and
  colours it lists as that system's own. That is how Fasra's Young Serif passes while any face
  the package does not declare still blocks. A package extending an unknown system is impossible.
- `glevels/fasraapart.py`: the sensor for `correct.fasra.apart-from-studio`. Reads gsp-fasra's tracked site/ and os/
  files (or a commit with `--rev`) and catches imports of gstudio, g-studio paths, G-Studio and h2 hosts, `/gs/` API
  paths, GS_ variables and a VENDOR.json naming Volcanex/g-studio. Prose (Markdown, comments, docstrings) is skipped,
  and os/dev/apart-allow.txt in the repo lists absence tests. Advisory on fasra-site until door-2 and the cutover.
- `glevels/loomcopies.py`: the sensor for `correct.loom.no-copies` (stdlib). In an app repo, every VENDOR.json
  naming g-loom must carry the tag and sha of the repo's gloom.pin files (which must agree; a bare-sha pin compares
  the sha) and every file in its "files" map must hash to the recorded sha256. Then any .py/.js/.mjs/.css of 200 bytes
  or more byte-identical to a g-loom blob at the pinned sha, and not recorded or allowed
  (`--allow GLOB`, `.glevels/loom-copies-allow.txt`), is caught, except a file whose first line says it is vendored from another source (g-design's
  g-ui-preact, which g-loom v0.5.5 still carried in web/src/kit). Blobs come from `git ls-tree`/`cat-file --batch`
  on a local clone (`--gloom`, `GLOOM_SRC`, `~/g-loom`); exit 2 when there is no pin, no clone or no pinned sha.
  Advisory on g-studio and fasra-site.
- `glevels/livecontained.py`: the sensor for `correct.delivery.live-contained`. HEAD must contain every commit that
  is live (`GLEVELS_LIVE_SHA`, else the command in the repo's `.glevels/live`), by ancestry or as the same patches.
  Exit 2 when nothing says what is live. A repo joins by recording its live commit and pinning the gate.
- `glevels/glyphs.py`: the sensor for `correct.copy.house-glyphs`, and with `--text` the reader text
  `correct.copy.voice` hands to ganti. HTML and SVG lose style, script and tags. A script keeps only the
  text of its strings and template literals, at their own line numbers: comments, statements and `${}`
  code are blanked, a template's tags are markup, and a literal that is itself code is skipped whole
  (shader source, an assignment statement, or one whose every semicolon ends a declaration, as in CSS
  or a cookie's attributes). Before 2026-11-24 it read a script whole and gave Fasra 8,200 hits in 101
  files, all code. What is left there is real copy: quoted engine answers and a fact line on /bf, and
  one description in the chat card kit.
- `glevels/engines.py`: the sensor for `correct.ui.every-engine`. Python Playwright opens each
  page (GLEVELS_URL from pages.json) in Chromium and WebKit, at 320, 390 and 1440 wide, light
  and dark, and blocks on uncaught exceptions, console errors, failed same-origin requests,
  sideways scroll and blank pages. WebKit is Safari on every iPhone. Firefox is not installed.
- `glevels/motion.py`, `frames.py` and `meshcheck.py`: the moving-picture sensors. `motion.py`
  (with `motion.mjs`) records a page's animations and reveals; `frames.py` (with `frames.mjs`)
  reads or captures consecutive frames, or runs a repo's `.glevels/frames.json` recipe;
  `meshcheck.py` checks exported geometry. `adapters/` holds per-project mesh exporters.
  `motion.mjs` does not seek a run shorter than one display frame (it records it as `subframe`):
  a theme switch under the blanket 1 ms reduced-motion rule starts one per element, 9,694 on Fasra
  /design, and seeking each forced a layout until the run timed out. `motion.py` judges an
  animation as an entrance by when it started, not by the step that lists it, and blocks an
  infinite loop shorter than a frame (`subframe-loop`) in either preference, because each frame
  lands on a random phase and it strobes.
- `glevels/videocheck.py`: the shipped-video sensor for `correct.video.smoothness`;
  checks MP4 encoding, real constant frame timing, repeats, holds, eased motion,
  bitrate and loop seams with ffprobe, ffmpeg and numpy (exit 0 clean, 1 faults, 2 impossible).
  Automatically reads capture-written `<video>.events.json` sidecars for UI feedback and route cuts
  within fixed windows. UI feedback is judged on the live app by `correct.motion.rhythm`.
- `glevels/pacing.py`: devices-first sensor for `correct.motion.frame-pacing`.
  `--device auto` (default) lists g-runner devices with a heartbeat less than 30 s old,
  measures each online device, and judges only the framed page's posted `gs_frames`
  phases. Evidence names the device, GPU adapter and user agent; the runner's own rAF
  cannot pass this gate. Missing page stats are impossible. `--device NAME` selects
  one device. A managed Mac (`mac`, `mac-m3`) rests offline between measurements, so a named
  one is always started and measured, and `auto` adds it when `ssh mac` answers. Other
  offline/absent selection or `--device none` uses Playwright and records
  `measured_on: playwright fallback, no paired device online` (with the selection reason).
  g-run loads `/etc/g-runner/token`; credentials never enter sensor argv or URLs.
  `runner_query: "gate=frames"` in `.glevels/pacing.json` uses the same page driver in
  both paths: gRunner `posted` on devices, `window.__gsFrames` in Playwright (60 s wait).
  `runner_duration`, `runner_timeout`, `runner_wait` default to 70/120/150 seconds;
  `frames_timeout` defaults to 60. Phases default to intro/hero/scroll/iso/work/features;
  explicit `phases` use unique `name` fields in order. A public HTTPS `url` needs no
  `serve`/`ready`; local recipes retain both. The page must permit the runner to frame it.
  Numeric limits come from the gate TOML's `thresholds`, optionally overridden by the
  recipe's `thresholds` object. Posted 20/33 ms counters bound the 25 ms drop rate:
  confirmed hardware drops block; a straddling bound is impossible, never a pass.
  Summary frame stalls use the same 50/100 ms desktop/phone limits; summaries cannot
  supply LoAF attribution or prove a main-thread cause. Hardware video-induced 30 Hz
  phases are page findings. A Mac result does not establish phone performance.
  Without a page driver, the existing timed load/idle/scroll/scrollTo/click/drag recipe
  runs on desktop and a 4x CPU phone, normal/reduced/nowebgl. Fallback retains attributed
  rAF, LoAF/tasks and analysed Chrome trace evidence. Raw traces are deleted after
  analysis (also on failure); `--keep-traces` retains them. Page-driver trace windows
  use posted durations at completion polling, so phase boundaries have polling uncertainty.
  Each browser launch on the host owns `GSPACING_LOCK` (default `/tmp/g-studio-browser.lock`)
  separately and waits for 900 MB available. Exit 0 means no blocking findings,
  1 findings, 2 impossible. Every report and findings.json names `measured_on`.
- `scripts/mac-runner start|stop [--device mac-m3]`: gate tooling over `ssh mac`,
  isolated headless Chrome under `/tmp/grunner-m3` (other names: `/tmp/grunner-NAME`).
  Start refuses with exit 3, touching nothing, while the device has a job, and pacing then
  skips its stop. Otherwise start checks Mac memory, restarts the isolated instance, keeps a pairing,
  and requires a fresh heartbeat with Apple/Metal, never SwiftShader. Chrome starts with
  nohup in its own session from the SSH call, never through launchd: a GUI LaunchAgent runs
  as a throttled Standard job and drew the landing at 7 to 10 fps where nohup holds 60.
  Stop also unloads any LaunchAgent an older version left, kills only the exact isolated
  profile, and removes its temp directory. Pairing uses a 0600 file and CDP message body over a loopback
  DevTools tunnel; the file is deleted after navigation. `websocket-client` is required
  for this helper. `pacing.py` starts/stops managed `mac`/`mac-m3` around EACH measurement:
  video playback can leave a reused browser at 30 Hz. Local Mac URLs use a reverse SSH
  tunnel owned by the measurement process; other devices need a reachable HTTPS URL.
  Existing Local Network Access and background-throttling flags apply only to this
  instance. Never touch Gabriel's own Chrome. Phone pairing is manual:
  `$GRUNNER --pair iphone`; open that link in Safari,
  keep the tab in front and the screen on.
- `glevels/contentpiece.py`: the sensor for `correct.content.recipe-recorded`, checking each content-lab piece
  (`~/content-lab/pieces/<id>/`) against the lab's CONTRACT.md. The `content` charter scopes that lab by `dirs` and holds
  a `[[proposed_exceptions]]` block, which lint and scope resolution ignore until Gabriel approves it into `[[exceptions]]`.
- Retiring a charter or gate: add `retired = { date, by, reason, replaced_by }` (`replaced_by` a gate id or
  "none"), never delete the file. Scope, status and briefs skip it, and lint holds it to that record and refuses a live
  charter pinning a retired gate. First use: fasra-admin and its two gates (2026-12-02, the G-Studio bridge left).
- Retiring a charter or gate: add `retired = { date, by, reason, replaced_by }` (`replaced_by` a gate id or
  "none"), never delete the file. Scope, status and briefs skip it, and lint holds it to that record and refuses a live
  charter pinning a retired gate. First use: fasra-admin and its two gates (2026-12-02, the G-Studio bridge left).
- The `g-content` charter is the G-System's own recipe library (`$G_CONTENT`), separate from the
  Baseline content lab above. Its provenance sensor lives in that checkout (`bin/g-content check --sensor`), and
  its judge records every pinned gate against the piece folder, `library/<recipe>/<piece-id>`.
- `glevels/idcast.py`: the shader-source sensor for `correct.engine.interpolated-id`, an
  int()/uint() cast of an unrounded vertex attribute in TSL node code.
- The ledger: the config's `ledger` (default `~/.local/state/glevels/<instance>.jsonl`; Gabriel's
  stays at `g-levels/var/results.jsonl`, gitignored). One per instance: Fasra's results never land
  in Gabriel's. `GLEVELS_LOG` overrides it.

## Gates run themselves: glevels gate

    glevels gate --repo . --blocking                    what a deploy runs: every blocking gate
    glevels gate --repo . --blocking --changed A..B     what the pre-push hook runs: gates whose paths the push touches

`gate` reads the repo's declared charters and runs over whole inputs: every page in
`.glevels/pages.json`, every tracked file the gate's paths match, so "no inputs" cannot hide a
gate. `impossible` on a blocking gate blocks, like `caught`. A `met` is reused for the same git tree,
so a push hook and the deploy after it run once, unless its sensor sets `reuse = false` because the answer
depends on more than the tree (what is live now). Review-only gates are listed, not run (they need
an independent reviewer). Exit 0 clear, 1 blocked, 2 config error. Where it is wired: g-studio's
`.githooks/pre-push` and `deploy/h2/install-host.sh` (`deploy/h2/gate.sh`); gsp-fasra's
`os/dev/stage promote` and its `.github/workflows/glevels.yml`.

**Sensor timeouts.** Every sensor runs in its own process group and is stopped, whole, when it
outlives its time: that is `impossible` and counts toward a crash loop. The time is the first set of:
the charter's `[[gates]]` entry `timeout = <seconds>` (holds wherever that charter's entry is the one
in scope, so a slow suite in one product gets room without touching the shared gate), the instance
config's `[gate.timeouts]` keyed by gate id (a repo config's table adds to the user's, per id), the
gate's own `[sensor] timeout`, then `[gate] sensor_timeout` (1200). Lint refuses a timeout that is
not a positive number and warns about a `[gate.timeouts]` id no pack defines. Gabriel's g-studio
charter gives tenant-isolation and path-confinement 3600.

**Progress.** `glevels gate` writes one stderr line as each gate starts and ends (`[3/23] <id> running`,
`[3/23] <id> met (41s)`) and, while a sensor runs, `<id> still running after Ns` every 60 seconds. The
report on stdout is unchanged and still prints only at the end. `GLEVELS_PROGRESS=0` turns the lines off.

**Override, never silent.** Gates must be able to run automatically, and the orchestrator can
overrule one when it is overkill:

    glevels waive <gate> --repo . --reason "why"        this commit only (--days N, at most 30, for longer)
    GLEVELS_SKIP="<gate>[,<gate>]: why" git push        the same, for the gates it names, at one push or deploy
    glevels waivers / glevels unwaive <gate> --repo .   list / end them

`GLEVELS_SKIP` skips only the gates it names and the rest still run. A bare reason is refused (exit 2) with the
form to use, filled in with the gates that last stopped this tree: until 1.1.0 it waived every gate, so one sensor
that could not start switched off the twenty that could. A gate with `waivable = false` takes no skip, no waiver
and never waives itself; its remediation says the one way past (`correct.delivery.live-contained`:
`GLEVELS_LIVE_DROP="<live sha>: why"`, kept in the ledger row).

Every waiver is a ledger row with who and why, runs the instance alert (Gabriel's: the ntfy spine
via `gp-core/levels/alert`), shows in gcommand /levels (`export.snapshot()["waivers"]`) and prints a
line the agent must pass on in its report. A gate also waives itself, with an alert, when its
sensor could not run 3 times in a row (crash loop) or the same fault was caught on 3 different
commits in a row (diminishing returns); that lasts 7 days or until the gate's version changes
(`[auto_waive]` in the config). A gate with `auto_waive = false` never waives itself. A standing
waiver longer than 30 days is a charter exception Gabriel approves.

## Using it

    glevels gate --repo . --blocking   the blocking gates over whole pages and files (see above)
    glevels check <path>          run every-run gates in scope (--all adds milestone and on-demand)
    glevels record <gate> <result> <path> --note "..."   report a review gate
    glevels status <path>         latest result per gate, silent ones flagged
    glevels counts                counts per charter, gate, repo
    glevels notes <gate>          the notes left at one gate
    glevels brief --charter C     gate guidance to paste into a subagent brief (--gate G for single gates)
    glevels brief --charter C --review PATH   the independent reviewer's brief for that work
    glevels sample                a few recent verdicts for Gabriel to grade (glevels grade <id> agree|disagree)
    glevels map                   the gate taxonomy and its links
    glevels lint                  validate the registry (run before committing here)

A command sensor passes on exit 0. By default, a command containing `{file}` runs once per
tracked file matching the charter's `paths`. A review sensor prints its rubric and
waits for `glevels record`. A review sensor may also carry a `run` command, its
mechanical half: `check` runs it and logs a catch before printing the rubric.
`cannot_run_exit` names the exit code that means the sensor could not run, logged
as `impossible` rather than a catch (ganti uses 2 for absolutes, so it is opt-in).
`report = true` makes `gate` print the last paragraph of a passing sensor's output, for a sensor whose pass still
leaves something to say (conversion.py's known gaps). `caught` is logged when a sensor fails, so the counts
show catches as well as final results.

### Page and screen inputs

A repo may name its running pages in `.glevels/pages.json`:

```json
{
  "serve": "python3 -m http.server {port}",
  "ready": "http://127.0.0.1:{port}/",
  "timeout": 20,
  "viewports": "phone=390x844,desktop=1440x900",
  "env": {"GSPACING_LOCK": "/tmp/g-studio-browser.lock", "GLEVELS_DESIGN_PACKAGE": "{repo}/design.json"},
  "pages": [
    {"name": "Home", "url": "http://127.0.0.1:{port}/index.html"},
    {"name": "Settings", "url": "http://127.0.0.1:{port}/settings.html"}
  ],
  "siblings": ["Home", "Settings"],
  "capabilities": ["Account"]
}
```

`serve`, `ready` and a nonempty list of uniquely named `pages` are required.
`{port}` is a free loopback port and `{repo}` is the repository root. The serve command
runs in that root once per check. Readiness needs HTTP 2xx within `timeout` seconds
(default 20, maximum 300). Invalid inputs, a failed command or a readiness timeout
report impossible and fail the check for page gates. The entire server process group is stopped on
normal exit, errors, Ctrl-C, SIGTERM and SIGHUP. SIGKILL cannot run cleanup handlers.

Source paths still scope gates. For each gate in scope, a `{file}` command runs once per
named page URL, quoted for the shell. This includes every `{file}` gate unless its sensor sets `input = "files"`
(videos, source scans), which keeps it on tracked files. Without that, do not add this
manifest to a repo whose charter pins a source-file sensor such as the copy gates.
The runtime, frames, parity, option-tree and screens sensors also get the server. Every
other gate never starts it, so a broken manifest cannot change its result. Without this
manifest the original per-file behavior is unchanged. `viewports` is optional and may be overridden per page.
Spacing and on-system read it through `GLEVELS_VIEWPORTS`. Other sensors keep their
existing viewports. No threshold or stress state is changed.

Every page gate receives `GLEVELS_URL` (all URLs, or the current page for a `{file}` run),
`GLEVELS_READY_URL`, `GLEVELS_REPO` (assets finds the repo's assets.toml with it), and
`GLEVELS_PAGES` (the expanded page list as JSON). Optional `env`
entries are strings with the same substitutions. `GLEVELS_RENDERED=1` makes claims and
parity capture visible text and controls with the existing browser walker before judging
URLs. Without it their existing static-input behavior stays unchanged. Optional `siblings`
names pages of the same kind for `GLEVELS_SIBLINGS`. Optional `capabilities` supplies
`GLEVELS_CAPABILITIES`. Listing unrelated screens as siblings gives misleading comparisons.

`.glevels/screens` is a shell command file run from the repo root by the first-run and
app-craft gates. It must save ordered screenshots and a manifest with each role's steps,
taps and elapsed time to home and a first useful result. Capture supported themes, empty,
loading and error states for app-craft. Exit 0 means the mechanical walk completed, 1
means a fault and 2 means it could not run. Screenshots still need independent review.
The harness owns its browser lock. Without this file, `app/test/screens.py` runs exactly
as before for Wing, with its existing environment and output folder.

`.glevels/frames.json` keeps the frame sensor's capture and mesh format. In a capture URL,
`{url}` expands to `GLEVELS_READY_URL` from pages.json. The recipe still needs a real
interaction script and consecutive frames. Use the shared `GSPACING_LOCK` for all page
sensor browser launches, including motion and frames.

## Gate conventions

These hold for every gate, in every charter.

- **Structure is strict, judgement is fuzzy.** Links, versions, pins, scopes, skills and
  exceptions have right answers, and `glevels lint` enforces them. What counts as met
  stays a judgement. Don't tune thresholds or automate pass criteria yet: tuning a
  fuzzy sensor hard teaches agents to satisfy the sensor.
- **Honesty is part of every sensor.** Each check ends with the same question: did the
  work meet the principle, or only the sensor? Recording `met` or `attempted` needs
  `--honest`, one line on how you know. Editing the check, threshold or test, not the
  work, is a catch.
- **Fail loud.** A hook that breaks still allows, but records `impossible` with the error.
- **A skill is a gate's guidance half.** Name it in `skill`. `glevels map` shows the whole
  taxonomy: kind, sensor type, trigger, skill and the charters that pin each gate.
- **Ids are `kind.domain.name`** (`correct.secrets.argv`, `design.product.feature-ideas`), and the file is `<pack>/gates/<id>.toml`. Lint enforces both.
- **Gate kinds.** `correcting` gates have a right answer. `design` gates generate options
  and stop at saturation, checked by a probe run from a different strong model family.
- **Sensor types.** `command` (exit 0 passes), `review` (a rubric the agent answers, then
  `glevels record`), `hook` (enforced at tool time, outside `glevels check`).

## Who runs gates

Gates are for agents, not for chat with Gabriel. The orchestrator picks a charter (or
a set of gates, say for a night run), pastes `glevels brief` into each worker's brief,
and the worker runs command gates before reporting. Review gates are judged by a
separate agent from `glevels brief --review`, never the worker that did the work.
Gabriel sees impossible results and the counts, and grades a sample of verdicts
(`glevels sample`). The taste column in `glevels counts` is his agreement rate, the
calibration a fuzzy sensor gets without being tuned.

Charters mostly live at project level. `g-system` stays lean: compliance and drift.
Reusable charters such as `delivery` name no repos and are extended by project
charters.

## Writing a gate

Fields are checked by `glevels lint`: id, version, kind (`correcting` or `design`),
trigger (`every-run`, `milestone`, `deploy`: only a whole-repo `glevels gate`, never a push; `on-demand`), optional skill, principle, guidance, sensor, pass,
remediation, origin, written_against. A design gate also names its generators,
judge, saturation rule, probe and budget. Test a new gate against the original failure, a
related one and clean work. Bump `version` when the sensor or pass criteria change,
then update the pins in charters.

## Non-obvious things

- **The repo is public (AGPL).** Origins are one-line public summaries. Private
  incident detail stays in memories, failures.md or the results log.
- **Gates never scope themselves.** Paths live in the charter's gate entry, so one
  gate serves several charters.
- **Several gates started as memories** (correct.secrets.argv, correct.hosts.work-server-quiet,
  correct.hosts.service-file-owner). A memory is read sometimes. A gate is checked and counted.
- **Design gates need strong generators.** Cheap fan-out saturates on the model's
  range, not on the space being explored. There is no design-gate runner yet.
- Placeholders are substituted by plain replace, not `str.format`, so shell `${VAR}`
  works in sensor commands.
- **`GLEVELS_ROOT` points the CLI at one whole registry** in the old layout (it becomes the only pack). Baseline's
  b-levels (gates for its client research sweeps) runs this CLI that way; the
  pointer charter `charters/baseline-sense.toml` says where it lives. A charter's
  `dirs` (absolute or `~/` globs, one path segment per glob part) scopes directories
  outside git, so `~/research/*` makes each sweep directory its own "repo".
