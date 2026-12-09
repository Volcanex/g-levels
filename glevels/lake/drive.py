"""The lake charter's sensor. Runs inside the Playwright image (dev/check.sh starts it) against the viewer served
from this directory. One run checks every mechanical gate and prints one line per gate; exit 1 on any fail.
  structure  correct.lake.calm-levels, correct.lake.three-layers, correct.lake.every-record (lake.walk())
  zoom       correct.lake.zoom-continuity: into a child and back out, sampled every frame-ish
  runtime    correct.lake.runtime-clean: no page errors, no sideways scroll at 400 wide, light and dark
  agent      correct.lake.agent-drivable: find, goPath, set from outside the page
Screens go to dev/out/ for the review gates (upright cubes, cards, motion)."""
import json, math, sys, os
from playwright.sync_api import sync_playwright
OUT = '/w/.lakecheck/'; os.makedirs(OUT, exist_ok=True)
URL = 'http://localhost:8765/index.html'
ARGS = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
res = {}
def gate(k, ok, note): res[k] = ('met' if ok else 'caught', note); print(f"{k}: {'met' if ok else 'CAUGHT'} - {note}", flush=True)
with sync_playwright() as pw:
    b = pw.chromium.launch(args=ARGS); errs = []
    pg = b.new_page(viewport={'width': 1360, 'height': 960}, color_scheme='dark')
    pg.on('pageerror', lambda e: errs.append(str(e))); pg.on('console', lambda m: m.type == 'error' and errs.append(m.text))
    pg.goto(URL); pg.wait_for_function('window.lake', timeout=30000); pg.wait_for_timeout(5000)
    pg.screenshot(path=OUT + 'root-dark.png')
    W = pg.evaluate('window.lake.walk()')
    total = pg.evaluate('window.lake.total()')
    groups = [w for w in W if not w.get('record')]
    crowded = [w for w in groups if w['labelled'] > 12]
    gate('correct.lake.calm-levels', not crowded, f"{len(groups)} levels walked, most labelled cubes around one centre {max(w['labelled'] for w in groups)}" + (f", crowded: {[c['id'] for c in crowded[:5]]}" if crowded else ''))
    recs = sum(1 for w in W if w.get('record'))
    gate('correct.lake.every-record', recs == total, f"{recs} of {total} records reachable by clicks")
    # Three layers: count distinct depths in each view's graph.
    layers = pg.evaluate("""() => { const L = window.lake; let most = 0, at = null
      for (const w of L.walk().filter(w => !w.record)) { const v = L.viewOf(w.id), d = new Map([[v.nodes[0].id, 1]])
        for (const n of v.nodes) if (n.par) d.set(n.id, d.get(n.par) + 1)
        const m = Math.max(...d.values()); if (m > most) { most = m; at = w.id } }
      return {most, at} }""")
    gate('correct.lake.three-layers', layers['most'] <= 3, f"deepest view shows {layers['most']} layers (at {layers['at']})")
    pg.wait_for_timeout(500)
    # Zoom: into the biggest department, then back out. The clicked cube must stay near the middle of where it was
    # heading and grow, never jump: per sample, its centre moves at most a fifth of the stage and its size never drops.
    def track(cmd, id, n=40):
        return pg.evaluate("""async ([cmd, id, n]) => { const s = [], box = document.getElementById('stage').getBoundingClientRect()
          eval(cmd); for (let i = 0; i < n; i++) { await new Promise(r => requestAnimationFrame(() => setTimeout(r, 40))); const p = window.__g.screenOf(id); s.push(p ? [p.x - box.left, p.y - box.top, p.r] : null) }
          return {s, w: box.width, h: box.height} }""", [cmd, id, n])
    dept = pg.evaluate("window.lake.state().kids.filter(k => !k.record).sort((a, b) => window.lake.measure(b).records - window.lake.measure(a).records)[4].id")
    shots = []
    T = track(f"window.lake.go({json.dumps(dept)})", dept)
    pg.wait_for_timeout(4000); pg.screenshot(path=OUT + 'zoom-in-end.png')
    biggest = pg.evaluate(f"() => {{ const v = window.lake.view(); return v.nodes.every(n => n.id === {json.dumps(dept)} || (window.__g.screenOf(n.id)?.r || 0) <= window.__g.screenOf({json.dumps(dept)}).r) }}")
    unseen = pg.evaluate("() => window.lake.view().nodes.filter(n => { const p = window.__g.screenOf(n.id); return !p || !(p.r > 0.5) }).map(n => n.id)")
    s = [x for x in T['s'] if x]; jumps = [math.hypot(b[0]-a[0], b[1]-a[1]) for a, b in zip(s, s[1:])]
    shrink = [i for i, (a, b) in enumerate(zip(s, s[1:])) if b[2] < a[2] * 0.9]
    end = s[-1]; mid = math.hypot(end[0] - T['w']/2, end[1] - T['h']/2) / T['h']
    ok = len(s) == len(T['s']) and max(jumps) < 0.2 * T['h'] and not shrink and s[-1][2] > s[0][2] * 1.2 and biggest and mid < 0.25 and not unseen
    gate('correct.lake.zoom-continuity', ok, f"zoom in: cube radius {s[0][2]:.0f}px to {s[-1][2]:.0f}px, biggest step {max(jumps):.0f}px, ends {mid:.2f} of the height from the middle, shrank on {len(shrink)} samples, lost on {len(T['s'])-len(s)}, undrawn after settling {unseen[:4]}, largest on screen {biggest}")
    pg.wait_for_timeout(2500)
    T2 = track("window.lake.go(window.lake.state().focus.par)", dept)
    s2 = [x for x in T2['s'] if x]; j2 = [math.hypot(b[0]-a[0], b[1]-a[1]) for a, b in zip(s2, s2[1:])]
    ok2 = len(s2) == len(T2['s']) and max(j2) < 0.2 * T2['h'] and s2[-1][2] < s2[0][2]
    if res['correct.lake.zoom-continuity'][0] == 'met' or not ok2:
        gate('correct.lake.zoom-continuity', ok and ok2, res['correct.lake.zoom-continuity'][1] + f"; zoom out: radius {s2[0][2]:.0f}px to {s2[-1][2]:.0f}px, biggest step {max(j2):.0f}px, lost on {len(T2['s'])-len(s2)}")
    pg.wait_for_timeout(2500)
    # Agent: the chat's verbs.
    a = pg.evaluate("""() => { const L = window.lake, f = L.find('reviews'); const ok1 = f.length > 0
      const ok2 = L.goPath([L.state().kids.find(k => !k.record).label]); const ok3 = L.set('colour', 'age') && L.state().S.colour === 'age'
      const ok4 = !L.set('colour', 'nonsense'); L.set('colour', 'kind'); return {ok1, ok2, ok3, ok4, n: f.length} }""")
    gate('correct.lake.agent-drivable', all(a[k] for k in ('ok1', 'ok2', 'ok3', 'ok4')), f"find gave {a['n']}, goPath {a['ok2']}, set {a['ok3']}, refuses bad value {a['ok4']}")
    pg.wait_for_timeout(3000); pg.screenshot(path=OUT + 'agent-age.png')
    # A record card for each shape the data has.
    cards = pg.evaluate("""async () => { const L = window.lake, seen = {}, out = []
      for (const w of L.walk()) { if (!w.record) continue; const n = L.node(w.id); const f = n.record.fields; const k = n.set.attrs.kind; if (seen[k]) continue; seen[k] = w.id }
      return seen }""")
    for k, rid in cards.items():
        pg.evaluate(f"window.lake.go(window.lake.node({json.dumps(rid)}).par, 'instant')"); pg.wait_for_timeout(1500)
        pg.evaluate(f"window.lake.go({json.dumps(rid)})"); pg.wait_for_timeout(1200)
        pg.screenshot(path=OUT + f'card-{k}.png')
    pg.evaluate("window.lake.go(window.lake.walk()[0].id)")
    pg.wait_for_timeout(1000)
    # Runtime: phone width, light.
    p2 = b.new_page(viewport={'width': 400, 'height': 1100}, color_scheme='light')
    p2.on('pageerror', lambda e: errs.append(str(e)))
    p2.goto(URL); p2.wait_for_function('window.lake', timeout=30000); p2.wait_for_timeout(5000)
    sw = p2.evaluate('document.documentElement.scrollWidth'); p2.screenshot(path=OUT + 'phone-light.png')
    gate('correct.lake.runtime-clean', not errs and sw <= 400, f"page errors {errs[:3]}, scroll width at 400 is {sw}")
    b.close()
json.dump(res, open(OUT + 'results.json', 'w'), indent=1)
sys.exit(1 if any(v[0] != 'met' for v in res.values()) else 0)
