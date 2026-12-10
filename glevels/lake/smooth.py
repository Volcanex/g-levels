"""Smoothness probe: a fake clock steps the page at exactly 60 fps, so software rendering speed cannot hide or fake
jumps. Every node on screen is sampled every frame through a zoom in, a zoom out, a sideways jump and a regroup.
A fault is a frame where a node moves much faster than the frames either side of it (a jerk), a node appears or
vanishes at more than a few px, or a radius changes by more than a fifth in one frame."""
import json, math, sys
from playwright.sync_api import sync_playwright
ARGS = ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
SAMPLE = """() => { const box = document.getElementById('stage').getBoundingClientRect(), out = {}
  for (const id of window.__ids) { const p = window.__g.screenOf(id); if (p && p.r > 0.3) out[id] = [p.x - box.left, p.y - box.top, p.r] } out.__f = window.__frames; out.__t = performance.now(); return out }"""
LOG = []
def run(pg, label, cmd, frames=150):
    pg.evaluate("""cmd => { const L = window.lake; window.__ids = new Set(L.view().nodes.map(n => n.id)); eval(cmd); for (const n of L.view().nodes) window.__ids.add(n.id) }""", cmd)
    S, f0, t0, idle = [], None, 0, 0
    while len(S) < frames and idle < 60:
        pg.clock.run_for(16); x = pg.evaluate(SAMPLE); f = x.pop('__f'); tm = x.pop('__t')
        if f0 is not None and f == f0: idle += 1; continue
        idle = 0
        # Speeds are per 60 Hz frame of the page's own clock, which the renderer's dt follows.
        x['__n'] = 1 if f0 is None else max(0.25, (tm - t0) / 16.667); f0, t0 = f, tm; S.append(x)
    N = [x.pop('__n') for x in S]
    faults = []
    ids = set().union(*S)
    for id in ids:
        tr = [s.get(id) for s in S]
        for i in range(1, len(tr)):
            a, b = tr[i - 1], tr[i]
            if (a is None) != (b is None):
                r = (a or b)[2]
                if r > 3: faults.append((i, id, ('appears' if b else 'vanishes') + f' at r={r:.1f}px'))
                continue
            if a is None: continue
            sp = lambda j: math.hypot(tr[j][0] - tr[j - 1][0], tr[j][1] - tr[j - 1][1]) / N[j]
            dr = lambda j: abs(tr[j][2] - tr[j - 1][2]) / N[j]
            near = [j for j in (i - 2, i - 1, i + 1, i + 2) if 1 <= j < len(tr) and tr[j] and tr[j - 1]]
            if not near: continue
            v, vm = sp(i), sorted(sp(j) for j in near)[len(near) // 2]
            if v > 6 and v > 3 * (vm + 1): faults.append((i, id, f'jerk {v:.0f}px/frame vs ~{vm:.0f} around it'))
            if v > 45: faults.append((i, id, f'whoosh {v:.0f}px/frame'))
            w, wm = dr(i), sorted(dr(j) for j in near)[len(near) // 2]
            if w > 2.5 and w > 3 * (wm + 0.5): faults.append((i, id, f'size jump {a[2]:.1f}->{b[2]:.1f}px vs ~{wm:.1f}/frame around it'))
    settle = next((i for i in range(len(S) - 1, 0, -1) if any(k in S[i - 1] and math.hypot(S[i][k][0] - S[i - 1][k][0], S[i][k][1] - S[i - 1][k][1]) > 0.5 for k in S[i])), 0)
    print(f'{label}: {len(S)} samples, {sum(N):.0f} frames of page time;', end=' ')
    print(f'{len(faults)} faults over {frames} frames, {len(ids)} nodes, motion settles by frame {settle} ({settle*16} ms)')
    for f in sorted(faults)[:12]: print('   frame', f[0], f[1][:40], f[2])
    LOG.append(f'{label}: {len(faults)} faults' + ''.join(f'; frame {f[0]} {f[1][:30]} {f[2]}' for f in sorted(faults)[:3]))
    return faults
with sync_playwright() as pw:
    b = pw.chromium.launch(args=ARGS); pg = b.new_page(viewport={'width': 1360, 'height': 960}, color_scheme='dark')
    pg.clock.install()
    pg.goto('http://localhost:8765/index.html')
    pg.evaluate('window.__frames=0;const R=window.requestAnimationFrame.bind(window);window.requestAnimationFrame=cb=>R(t=>{window.__frames++;cb(t)});0')  # ends in 0: a string that evaluates to a function is called by Playwright
    for _ in range(200):
        pg.clock.run_for(50)
        if pg.evaluate('!!window.lake'): break
    pg.clock.run_for(8000)
    kid = pg.evaluate("window.lake.state().kids.filter(k=>!k.record).sort((a,b)=>window.lake.measure(b).records-window.lake.measure(a).records)[4].id")
    F = []
    F += run(pg, 'zoom in', f"L.go({json.dumps(kid)})")
    pg.clock.run_for(3000)
    g2 = pg.evaluate("window.lake.state().kids.find(k=>!k.record).id")
    F += run(pg, 'zoom in again', f"L.go({json.dumps(g2)})")
    pg.clock.run_for(3000)
    F += run(pg, 'zoom out', "L.go(L.state().focus.par)")
    pg.clock.run_for(3000)
    F += run(pg, 'zoom out to root', "L.go('root')")
    pg.clock.run_for(3000)
    F += run(pg, 'size by records', "L.set('size', 'records')")
    pg.clock.run_for(3000)
    F += run(pg, 'idle drift', "0", 120)
    b.close()
res = ['met' if not F else 'caught', ' | '.join(LOG)]
json.dump({'correct.lake.smooth-motion': res}, open('/w/.lakecheck/smooth.json', 'w'))
sys.exit(1 if F else 0)
