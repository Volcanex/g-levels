// Static half of the lake charter's sensor, no browser.
//   correct.lake.decoupled  the engine, encoding and cards name no client, dataset or file: only the adapter knows them.
//   correct.lake.kit-parts  the page and the cards use the kit's classes or page-scoped lk-* ones, and no literal colours.
import {readFileSync, existsSync} from 'fs'
const [dir, gate] = process.argv.slice(2), read = f => readFileSync(dir + '/' + f, 'utf8')
const out = (ok, note) => { console.log(gate + ': ' + (ok ? 'met' : 'caught') + ' - ' + note); process.exit(ok ? 0 : 1) }
if (gate === 'correct.lake.decoupled') {
  // Names that identify this client's lake: its name, its department and dataset ids, its files. Generic words a
  // dataset happens to be labelled with ("Video") are the engine's vocabulary too, so they are not counted.
  const tree = JSON.parse(read('tree.json')), names = new Set(['tree.json'])
  // The client's name comes from the adapter, the one place allowed to know it.
  globalThis.fetch = async u => ({ok: true, json: async () => JSON.parse(read(u))})
  const lake = await (await import(dir + '/lake/adapter-bench.js')).load('tree.json')
  names.add(lake.name)
  for (const id of Object.keys(tree.depts || {})) if (id.includes('-')) names.add(id)
  for (const s of tree.sets || []) { names.add(s.id); if (s.file) names.add(s.file) }
  const bad = []
  for (const f of ['lake/lake.js', 'lake/encoding.js', 'lake/cards.js']) {
    const src = read(f).replace(/\/\/.*$/gm, '')
    for (const n of names) if (n && n.length > 3 && src.includes(n)) bad.push(f + ' names "' + n + '"')
    if (/fetch\(|tree\.json|import .*adapter/.test(src)) bad.push(f + ' loads data itself')
  }
  out(!bad.length, bad.length ? bad.slice(0, 8).join('; ') : 'lake.js, encoding.js and cards.js name no client, department, dataset or file')
}
if (gate === 'correct.lake.kit-parts') {
  const kit = (read('static/g/g.css') + read('fasra.css') + (existsSync(dir + '/os/graph/graph.css') ? read('os/graph/graph.css') : ''))
  const known = new Set([...kit.matchAll(/\.([a-zA-Z][\w-]*)/g)].map(m => m[1]))
  const bad = [], used = new Set()
  for (const f of ['index.html', 'lake/cards.js']) {
    const src = read(f)
    for (const m of src.matchAll(/class="([^"]+)"/g)) for (const c of m[1].split(/\s+/)) if (c && !c.includes('{') && !c.includes("'")) used.add(c)
    const lits = [...src.matchAll(/#[0-9a-fA-F]{3,8}\b(?![\w-])|rgba?\(|hsla?\(/g)].filter(m => !/&#\d/.test(src.slice(m.index - 1, m.index + 2)))
    if (lits.length) bad.push(f + ' has ' + lits.length + ' literal colour(s)')
  }
  const strays = [...used].filter(c => !known.has(c) && !(c === 'lk' || c.startsWith('lk-')))
  if (strays.length) bad.push('classes neither in the kit nor page-scoped lk-: ' + strays.join(', '))
  out(!bad.length, bad.length ? bad.join('; ') : [...used].filter(c => !(c === 'lk' || c.startsWith('lk-'))).length + ' kit classes used (' + [...used].filter(c => !(c === 'lk' || c.startsWith('lk-'))).join(', ') + '), the rest page-scoped lk-, no literal colours')
}
console.log('unknown gate ' + gate); process.exit(2)
