/* referee-site core: what every page of a referee-site build shares — data loading, markdown and math,
   hovers on the constants a text names, the statement taken apart, and a declaration's card. Loaded
   before the page's own script (app.js for the site, claim.js for a claim's page). */
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
let S, D, G, byName = new Map(), shards = new Map();
const R = {ID: 0, NAME: 1, KIND: 2, MOD: 3, DEPS: 4, EXT: 5, SORRY: 6, CHANGE: 7, MEANING: 8, SUMMARY: 9, KW: 10, PUB: 11, LAST: 12, FIRST: 13, STATES: 14};
const ordinal = n => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ({1: 'st', 2: 'nd', 3: 'rd'}[n % 10] || 'th'));
async function getJSON(p) { const r = await fetch(p); if (!r.ok) throw new Error(`${p}: ${r.status}`); return r.json(); }
function shard(i) { if (!shards.has(i)) shards.set(i, getJSON(`data/m/${i}.json`)); return shards.get(i); }
async function declData(name) {
  const row = byName.get(name); if (!row) return null;
  const entries = await shard(row[R.MOD]); return entries.find(e => e.name === name);
}

/* ---------- text: markdown and math ---------- */
function md(text, inline = false) {
  if (!text) return '';
  let html;
  if (window.marked) {
    // Keep $…$ math away from the markdown parser, then render it with KaTeX.
    const math = []; const hold = text.replace(/\$\$[\s\S]+?\$\$|\$[^$\n]+?\$/g, m => { math.push(m); return `@@MATH${math.length - 1}@@`; });
    html = inline ? marked.parseInline(hold) : marked.parse(hold);
    html = html.replace(/@@MATH(\d+)@@/g, (_, i) => esc(math[+i]));
  } else html = `<p>${esc(text)}</p>`;
  return html;
}
function typeset(node) {
  if (window.renderMathInElement) {
    try { renderMathInElement(node, {delimiters: [{left: '$$', right: '$$', display: true}, {left: '$', right: '$', display: false}], throwOnError: false}); } catch (e) { /* leave the source */ }
  }
}

// Where a declaration's page is: this site's `#/d/…`, or another page's (`SITE_BASE`).
let SITE_BASE = '';
const declHref = n => `${SITE_BASE}#/d/${encodeURIComponent(n)}`;
const declLink = (n, label) => byName.has(n) ? `<a class="mono" href="${declHref(n)}">${esc(label ?? n)}</a>` : `<code>${esc(label ?? n)}</code>`;
const num = n => Number(n).toLocaleString('en');
const plural = (n, one, many) => `${num(n)} ${n === 1 ? one : (many ?? one + 's')}`;

/* ---------- hovers: what a constant is, wherever it is named ---------- */
const tipShards = new Map();
function fnv(name) { let h = 0x811c9dc5; for (let i = 0; i < name.length; i++) { h ^= name.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; } return h >>> 0; }
function tipFor(name) {
  if (!S.tipShards) return Promise.resolve(null);
  const k = fnv(name) % S.tipShards;
  if (!tipShards.has(k)) tipShards.set(k, getJSON(`data/tips/${k}.json`).catch(() => ({})));
  return tipShards.get(k).then(t => t[name] || null);
}
// A printed text with a hover on every constant it names. `refs` are [start, stop, name], in characters.
function withRefs(text, refs) {
  if (!refs || !refs.length) return esc(text);
  const cs = Array.from(text); let out = '', pos = 0;
  for (const [s, t, c] of refs) {
    if (s < pos || t > cs.length) continue;
    out += esc(cs.slice(pos, s).join('')) + `<span class="term${byName.has(c) ? ' local' : ''}" data-c="${esc(c)}">${esc(cs.slice(s, t).join(''))}</span>`;
    pos = t;
  }
  return out + esc(cs.slice(pos).join(''));
}
// The first sentence of a text's first paragraph; a capital letter alone before a period is an initial.
const firstSentence = doc => { const p = (doc || '').trim().split(/\n\s*\n/)[0].replace(/\s+/g, ' '); const m = p.match(/^.*?(?<!(?:^|\s)[A-Z])[.!?](?=\s|$)/); return m ? m[0] : p; };
function tipHtml(name, t) {
  if (!t) return `<div class="tip-sig">${esc(name)}</div><div class="tip-meta">Not described in this site's data.</div>`;
  const [kind, sig, doc, pkg, local] = t;
  return `<div class="tip-sig">${esc(sig || name)}</div><div class="tip-meta">${esc(kind)} · ${esc(pkg)}${local ? ` · <a href="${declHref(name)}">open</a>` : ''}</div>${doc ? `<div class="tip-doc">${md(doc)}</div>` : '<div class="tip-meta">No docstring.</div>'}`;
}
function setupTips() {
  const tip = document.createElement('div'); tip.className = 'tip'; tip.hidden = true; document.body.appendChild(tip);
  let showTimer = null, hideTimer = null, current = null;
  const hide = () => { tip.hidden = true; current = null; };
  const place = el => {
    const r = el.getBoundingClientRect(), w = Math.min(560, window.innerWidth - 24);
    tip.style.width = w + 'px';
    tip.style.left = Math.max(12, Math.min(r.left, window.innerWidth - w - 12)) + window.scrollX + 'px';
    const below = r.bottom + 6, h = tip.offsetHeight;
    tip.style.top = (below + h > window.innerHeight && r.top > h + 12 ? r.top - h - 6 : below) + window.scrollY + 'px';
  };
  document.addEventListener('mouseover', e => {
    if (tip.contains(e.target)) { clearTimeout(hideTimer); return; }
    const el = e.target.closest('[data-c]'); if (!el) return;
    clearTimeout(hideTimer); clearTimeout(showTimer);
    showTimer = setTimeout(async () => {
      const name = el.dataset.c; current = el;
      tip.innerHTML = `<div class="tip-sig">${esc(name)}</div>`; tip.hidden = false; place(el);
      const t = await tipFor(name); if (current !== el) return;
      tip.innerHTML = tipHtml(name, t); typeset(tip); place(el);
    }, 140);
  });
  document.addEventListener('mouseout', e => {
    const to = e.relatedTarget;
    if (e.target.closest('[data-c]') || tip.contains(e.target)) {
      clearTimeout(showTimer);
      if (to && (tip.contains(to) || (current && current.contains(to)))) return;
      hideTimer = setTimeout(hide, 220);
    }
  });
  window.addEventListener('hashchange', hide);
}

/* ---------- the statement, taken apart ---------- */
// Compact: each object on one line, the structure assumed on it after "with". Expanded: one
// assumption per line, with a sentence about each from its head constant's docstring. One choice
// for the whole site, remembered.
let expanded = false;
try { expanded = localStorage.getItem('referee-site:expanded') === '1'; } catch (e) { }
function applyExpanded() {
  document.body.classList.toggle('anat-expanded', expanded);
  document.querySelectorAll('.expand-btn').forEach(b => { b.textContent = expanded ? 'Compact' : 'Expand'; b.setAttribute('aria-pressed', String(expanded)); b.title = expanded ? 'One line per object; hover a name for what it is' : 'One line per assumption, with a sentence about each'; });
  if (expanded) fillGlosses(document);
}
function fillGlosses(root) {
  root.querySelectorAll('.gloss[data-g]:not([data-done])').forEach(el => {
    el.dataset.done = '1';
    tipFor(el.dataset.g).then(t => { if (t && t[2]) { el.innerHTML = md(firstSentence(t[2]), true); typeset(el); } });
  });
}
function anatomy(e) {
  const st = e.statement; if (!st) return '';
  const bs = st.binders || [];
  const main = [], attached = new Map();
  bs.forEach((b, i) => {
    if (b.role === 'instance') {
      let host = -1;
      for (let j = main.length - 1; j >= 0; j--) { const n = bs[main[j]].name; if (n && new RegExp(`(^|[^\\w'.])${n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^\\w'.])`).test(b.type)) { host = main[j]; break; } }
      if (host >= 0) { (attached.get(host) || attached.set(host, []).get(host)).push(b); return; }
    }
    main.push(i);
  });
  // A default, as the source writes it: `(n : ℕ := 0)`, `(μ : Measure α := by volume_tac)`.
  const dflt = b => b.default ? ` := ${esc(b.default)}` : '';
  const code = b => `<code>${b.name ? esc(b.name) + ' : ' : ''}${withRefs(b.type, b.typeRefs)}${dflt(b)}</code>`;
  const gloss = h => h ? `<span class="gloss" data-g="${esc(h)}"></span>` : '';
  const line = i => {
    const b = bs[i], ins = attached.get(i) || [];
    return `<div class="arow">${code(b)}${ins.length ? `<span class="inl">${ins.map(x => ` <span class="with">with</span> ${code(x)}`).join('')}</span>` : ''}
      <div class="exp">${gloss(b.head)}${ins.map(x => `<div class="inst"><span class="with">assuming</span> ${code(x)} ${gloss(x.head)}</div>`).join('')}</div></div>`;
  };
  const group = (label, idx) => idx.length ? `<div class="k">${label}</div><div class="v">${idx.map(line).join('')}</div>` : '';
  const types = main.filter(i => bs[i].role === 'type'), given = main.filter(i => bs[i].role === 'variable' || bs[i].role === 'instance'), hyp = main.filter(i => bs[i].role === 'hypothesis');
  let h = '<div class="anat">' + group('Types', types) + group('Given', given) + group('Assuming', hyp);
  const box = (label, text, refs, head) => `<div class="k">${label}</div><div class="v"><div class="box">${withRefs(text, refs)}</div>${head ? `<div class="exp">${gloss(head)}</div>` : ''}</div>`;
  if (e.isProp) h += box('Then', st.conclusion, st.conclusionRefs);
  else {
    h += box('Result', st.conclusion, st.conclusionRefs, st.conclusionHead);
    if (st.value) h += box('Body', st.value, st.valueRefs);
    for (const [key, label] of [['fields', 'Fields'], ['constructors', 'Constructors']])
      if (st[key]) h += `<div class="k">${label}</div><div class="v">${st[key].map(f => `<div class="arow"><code>${esc(f.name)} : ${withRefs(f.type, f.typeRefs)}${dflt(f)}</code></div>`).join('')}</div>`;
  }
  return h + '</div>';
}
// A declaration's card, as its page shows it and as a graph shows it for a clicked node.
function cardHtml(e) {
  const cls = e.isProp ? 'lemma' : kindClass(e.kind);
  let h = `<div class="card ${cls}"><div class="card-head"><span class="kind">${esc(e.kind)}${e.claim ? ' · claim' : ''}</span>${e.statement ? `<button class="btn expand-btn" type="button">${expanded ? 'Compact' : 'Expand'}</button>` : ''}</div>`;
  if (e.doc) h += `<div class="authors"><div class="lbl">From the authors</div><div class="body">${md(e.doc)}</div></div>`;
  h += anatomy(e);
  // An upstream declaration with no statement taken apart: its signature as Lean prints it.
  if (!e.statement && e.signature) h += `<pre>${esc(e.signature)}</pre>`;
  if (e.code) h +=`<details><summary>Code</summary><pre>${esc(e.code)}</pre>${e.source?.url ? `<a href="${esc(e.source.url)}">${esc(e.source.path)}:${e.source.start}</a>` : ''}</details>`;
  if (e.proof) h += `<details><summary>Proof</summary><pre>${esc(e.proof)}</pre></details>`;
  return h + '</div>';
}

const kindClass = k => /Definition|Instance|Opaque|Axiom/.test(k) ? 'definition' : (/Structure|Class|Inductive/.test(k) ? 'structure' : 'lemma');

/* ---------- layered graphs ---------- */
// Rows by longest-path depth: what rests on nothing first, each node one row below its bottom-most
// dependency. Not where nodes are drawn (see `placeWithElk`), but the order "Everything it rests on"
// lists them in, and the drawing when ELK cannot be loaded.
function layout(nodes, edges) {
  const deps = new Map(nodes.map(n => [n.id, []])), users = new Map(nodes.map(n => [n.id, []]));
  for (const [a, b] of edges) { if (deps.has(a) && deps.has(b)) { deps.get(a).push(b); users.get(b).push(a); } }
  const row = new Map(), visiting = new Set();
  const depth = id => {
    if (row.has(id)) return row.get(id);
    if (visiting.has(id)) return 0; visiting.add(id);
    let r = 0; for (const t of deps.get(id)) r = Math.max(r, depth(t) + 1);
    visiting.delete(id); row.set(id, r); return r;
  };
  const byId = new Map(nodes.map(n => [n.id, n]));
  nodes.forEach(n => depth(n.id));
  const rows = []; for (const n of nodes) (rows[row.get(n.id)] ||= []).push(n.id);
  for (let k = 0; k < rows.length; k++) rows[k] ||= [];
  const lab = id => byId.get(id).label;
  for (const r of rows) r.sort((a, b) => lab(a).localeCompare(lab(b)));
  const pos = new Map(); rows.forEach(r => r.forEach((id, i) => pos.set(id, i)));
  for (let pass = 0; pass < 6; pass++) {
    const down = pass % 2 === 0;
    for (let k = down ? 1 : rows.length - 2; down ? k < rows.length : k >= 1; k += down ? 1 : -1) {
      const r = rows[k];
      const bary = id => { const ns = (down ? deps : users).get(id).filter(x => pos.has(x)); return ns.length ? ns.reduce((s, x) => s + pos.get(x), 0) / ns.length : pos.get(id); };
      r.sort((a, b) => bary(a) - bary(b)); r.forEach((id, i) => pos.set(id, i));
    }
  }
  return {rows, deps, users, byId};
}
function transitiveReduction(ids, edges) {
  const adj = new Map(ids.map(i => [i, new Set()])); for (const [a, b] of edges) if (adj.has(a) && adj.has(b) && a !== b) adj.get(a).add(b);
  const reach = (a, skip) => { const s = new Set(), st = [...adj.get(a)].filter(x => x !== skip); while (st.length) { const x = st.pop(); if (s.has(x)) continue; s.add(x); st.push(...adj.get(x)); } return s; };
  const out = []; for (const [a, bs] of adj) for (const b of bs) if (!reach(a, b).has(b)) out.push([a, b]); return out;
}
let graphStack = false; try { graphStack = localStorage.getItem('referee-site:graph-stack') === '1'; } catch (e) { }

// Where nodes and edges are drawn: the layered algorithm of ELK, the Eclipse Layout Kernel (bundled in
// assets/vendor, EPL-2.0), top-down. Each node sits near what it connects to, and an edge that spans
// several layers runs between the nodes on them, as a spline, so that none is drawn through another
// node. ELK is loaded the first time a graph is drawn.
const GRAPH_H = 26, nodeWidth = n => Math.min(26, n.label.length) * 7.1 + 22;
const ELK_SRC = ((document.currentScript && document.currentScript.src) || '').replace(/core\.js(\?.*)?$/, '') + 'vendor/elk-0.9.3.bundled.js';
let elkEngine = null;
function loadElk() {
  if (!elkEngine) elkEngine = new Promise((ok, fail) => {
    if (window.ELK) { ok(new window.ELK()); return; }
    const s = document.createElement('script'); s.src = ELK_SRC;
    s.onload = () => window.ELK ? ok(new window.ELK()) : fail(new Error('ELK did not load'));
    s.onerror = () => fail(new Error('ELK could not be loaded'));
    document.head.appendChild(s);
  }).catch(e => { elkEngine = null; throw e; });
  return elkEngine;
}
// A section of an edge as ELK routes it, moved by (dx, dy): with splines, its points are a chain of
// cubic Béziers. `lead`: straight stretches drawn before it.
function sectionPath(sec, dx, dy, lead = []) {
  const pts = [sec.startPoint, ...(sec.bendPoints || []), sec.endPoint].map(p => `${(p.x + dx).toFixed(1)},${(p.y + dy).toFixed(1)}`);
  let d = lead.length ? `M${lead.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join('L')}L${pts[0]}` : `M${pts[0]}`;
  if ((pts.length - 1) % 3 === 0) { for (let i = 1; i + 2 < pts.length; i += 3) d += `C${pts[i]} ${pts[i + 1]} ${pts[i + 2]}`; return d; }
  return d + 'L' + pts.slice(1).join('L');
}
// Bands (`groups`, a node's `group` its key): a box per group, laid out by ELK with everything else
// (its hierarchy handling), so that a box is above the boxes that rest on it and beside those it is
// independent of, and an edge between boxes runs past the nodes in its way. `groupEdges` ([user,
// dependency] keys) order the boxes beyond what the drawn edges say. A group that `bundle`s is one
// row that ELK sees as a single node, in a layer of its own on top: it routes one edge from the box
// to each node that uses the group, and each node of the group drops to a line along the box's foot
// that joins them. Forty constants named by a statement then reach it as one line, not forty.
const BAND = {top: 30, side: 14, foot: 14};
const bandLabelWidth = g => (g.label.length + (g.note ? g.note.length + 1 : 0)) * 6.6 + 2 * BAND.side;
async function placeWithElk(nodes, edges, groups = [], groupEdges = []) {
  const elk = await loadElk();
  const GAP = 14, gi = new Map(groups.map((g, k) => [g.key, k])), byId = new Map(nodes.map(n => [n.id, n]));
  const groupOf = id => gi.get(byId.get(id).group) ?? -1;
  const bundled = id => groups[groupOf(id)]?.bundle;
  const spacing = {'elk.spacing.nodeNode': '14', 'elk.layered.spacing.nodeNodeBetweenLayers': '38',
    'elk.layered.spacing.edgeNodeBetweenLayers': '12', 'elk.spacing.edgeNode': '10', 'elk.spacing.edgeEdge': '6',
    'elk.layered.nodePlacement.strategy': 'BRANDES_KOEPF'};
  const leaf = n => ({id: 'n' + n.id, width: nodeWidth(n), height: GRAPH_H});
  const members = groups.map(g => nodes.filter(n => n.group === g.key));
  const rowWidth = ns => ns.reduce((s, n) => s + nodeWidth(n) + GAP, -GAP);
  const children = nodes.filter(n => groupOf(n.id) < 0).map(leaf).concat(groups.map((g, k) => g.bundle
    ? {id: 'g' + k, width: Math.max(rowWidth(members[k]) + 2 * BAND.side, bandLabelWidth(g)), height: BAND.top + GRAPH_H + BAND.foot,
      layoutOptions: {'elk.layered.layering.layerConstraint': 'FIRST_SEPARATE'}}
    : {id: 'g' + k, children: members[k].map(leaf), layoutOptions: {...spacing,
      'elk.padding': `[top=${BAND.top},left=${BAND.side},bottom=${BAND.foot},right=${BAND.side}]`,
      'elk.nodeSize.constraints': 'MINIMUM_SIZE', 'elk.nodeSize.minimum': `(0,${bandLabelWidth(g)})`}}));
  const bus = (b, a) => `b${groupOf(b)}:${a}`, elkEdges = [], buses = new Set();
  edges.forEach(([a, b], i) => {
    if (bundled(a)) return;
    if (!bundled(b)) { elkEdges.push({id: 'e' + i, sources: ['n' + b], targets: ['n' + a]}); return; }
    const id = bus(b, a);
    if (!buses.has(id)) { buses.add(id); elkEdges.push({id, sources: ['g' + groupOf(b)], targets: ['n' + a]}); }
  });
  groupEdges.forEach(([u, d], i) => { if (gi.has(u) && gi.has(d) && !groups[gi.get(u)].bundle && !groups[gi.get(d)].bundle)
    elkEdges.push({id: 'q' + i, sources: ['g' + gi.get(d)], targets: ['g' + gi.get(u)]}); });
  // A box is at least as wide as its label. ELK lays out top-down by turning a left-to-right layout,
  // and a box's minimum size turns with it: the width is the second coordinate.
  const res = await elk.layout({id: 'root',
    layoutOptions: {'elk.algorithm': 'layered', 'elk.direction': 'DOWN', 'elk.edgeRouting': 'SPLINES', ...spacing,
      'elk.padding': '[top=24,left=24,bottom=24,right=24]', ...(groups.length ? {'elk.hierarchyHandling': 'INCLUDE_CHILDREN'} : {})},
    children, edges: elkEdges});
  // Where each box is: ELK gives a node relative to its box, and an edge relative to its `container`.
  const at = new Map([['root', {x: 0, y: 0}]]), coords = new Map(), boxes = [];
  for (const c of res.children || []) {
    at.set(c.id, {x: c.x, y: c.y});
    if (c.id[0] === 'n') { coords.set(+c.id.slice(1), {x: c.x, y: c.y, w: c.width}); continue; }
    const k = +c.id.slice(1);
    boxes.push({group: groups[k], x: c.x, y: c.y, w: c.width, h: c.height});
    if (groups[k].bundle) {
      let x = c.x + (c.width - rowWidth(members[k])) / 2;
      for (const n of members[k]) { const w = nodeWidth(n); coords.set(n.id, {x, y: c.y + BAND.top, w}); x += w + GAP; }
    } else for (const n of c.children || []) coords.set(+n.id.slice(1), {x: c.x + n.x, y: c.y + n.y, w: n.width});
  }
  const byEdge = new Map((res.edges || []).map(e => [e.id, e]));
  const paths = edges.map(([a, b], i) => {
    if (bundled(a)) return '';
    const e = byEdge.get(bundled(b) ? bus(b, a) : 'e' + i), sec = e?.sections?.[0];
    if (!sec) return '';
    const o = at.get(e.container) || {x: 0, y: 0};
    if (!bundled(b)) return sectionPath(sec, o.x, o.y);
    const c = coords.get(b), bx = c.x + c.w / 2, foot = sec.startPoint.y + o.y;
    return sectionPath(sec, o.x, o.y, [[bx, c.y + GRAPH_H], [bx, foot], [sec.startPoint.x + o.x, foot]]);
  });
  return {coords, paths, boxes, width: res.width, height: res.height};
}
// Without ELK, with bands: each band's rows by depth over its own edges, packed and centred in its
// box; the boxes in layers by what they rest on (a bundled one on top), side by side within a layer;
// one curve per edge.
function placeInBands(nodes, edges, groups, groupEdges) {
  const GAP = 14, ROWH = 58, LAYER = 38, PAD = 24;
  const gi = new Map(groups.map((g, k) => [g.key, k])), of = new Map(nodes.map(n => [n.id, gi.get(n.group) ?? -1]));
  const req = groups.map(() => new Set());
  for (const [a, b] of edges) { const p = of.get(a), q = of.get(b); if (p >= 0 && q >= 0 && p !== q) req[p].add(q); }
  for (const [u, d] of groupEdges) if (gi.has(u) && gi.has(d)) req[gi.get(u)].add(gi.get(d));
  groups.forEach((g, k) => { if (g.bundle) { req[k].clear(); groups.forEach((h, j) => { if (!h.bundle) req[j].add(k); }); } });
  const level = new Map(), visiting = new Set();
  const lv = k => { if (level.has(k)) return level.get(k); if (visiting.has(k)) return 0; visiting.add(k);
    let r = 0; for (const j of req[k]) r = Math.max(r, lv(j) + 1); visiting.delete(k); level.set(k, r); return r; };
  const box = groups.map((g, k) => {
    const ns = nodes.filter(n => of.get(n.id) === k), ids = new Set(ns.map(n => n.id));
    const L = layout(ns, edges.filter(([a, b]) => ids.has(a) && ids.has(b)));
    const widths = L.rows.map(r => r.reduce((s, id) => s + nodeWidth(L.byId.get(id)) + GAP, -GAP));
    return {group: g, L, widths, w: Math.max(bandLabelWidth(g), ...widths.map(w => w + 2 * BAND.side)),
      h: BAND.top + Math.max(0, L.rows.length - 1) * ROWH + GRAPH_H + BAND.foot, level: lv(k)};
  }).filter(b => b.L.rows.length);
  const layers = []; for (const b of box) (layers[b.level] ||= []).push(b);
  const rows = layers.filter(Boolean), widthOf = l => l.reduce((s, b) => s + b.w + GAP, -GAP);
  const width = Math.max(...rows.map(widthOf)) + 2 * PAD;
  const coords = new Map(); let y = PAD;
  for (const l of rows) {
    let x = (width - widthOf(l)) / 2;
    for (const b of l) {
      Object.assign(b, {x, y});
      b.L.rows.forEach((r, k) => { let nx = x + (b.w - b.widths[k]) / 2; for (const id of r) { const w = nodeWidth(b.L.byId.get(id)); coords.set(id, {x: nx, y: y + BAND.top + k * ROWH, w}); nx += w + GAP; } });
      x += b.w + GAP;
    }
    y += Math.max(...l.map(b => b.h)) + LAYER;
  }
  const paths = edges.map(([a, b]) => {
    const p = coords.get(b), q = coords.get(a); if (!p || !q) return '';
    const x1 = p.x + p.w / 2, y1 = p.y + GRAPH_H, x2 = q.x + q.w / 2, y2 = q.y - 2, m = (y1 + y2) / 2;
    return `M${x1},${y1} C${x1},${m} ${x2},${m} ${x2},${y2}`;
  });
  return {coords, paths, width, height: y - LAYER + PAD, boxes: box.map(({group, x, y, w, h}) => ({group, x, y, w, h}))};
}
// The bands behind the boxes: each widened to the edges of the drawing, or to halfway to the box
// beside it, and to the height of its layer; labelled at its left, with its group's name and note,
// over the edges (`labels`, drawn after them, on a halo of the band's colour).
function bandsSvg(boxes, width) {
  const layers = [];
  for (const b of [...boxes].sort((p, q) => p.y - q.y)) {
    const l = layers[layers.length - 1];
    if (l && b.y < l.bottom) { l.boxes.push(b); l.bottom = Math.max(l.bottom, b.y + b.h); } else layers.push({top: b.y, bottom: b.y + b.h, boxes: [b]});
  }
  let rects = '', labels = '';
  for (const l of layers) {
    l.boxes.sort((p, q) => p.x - q.x).forEach((b, k, bs) => {
      const left = k ? (bs[k - 1].x + bs[k - 1].w + b.x) / 2 + 3 : -5000, right = k < bs.length - 1 ? (b.x + b.w + bs[k + 1].x) / 2 - 3 : width + 5000;
      const kind = esc(b.group.kind || '');
      rects += `<rect class="pband ${kind}" x="${left.toFixed(1)}" y="${l.top.toFixed(1)}" width="${(right - left).toFixed(1)}" height="${(l.bottom - l.top).toFixed(1)}"/>`;
      labels += `<text class="rowlbl plabel ${kind}" x="${(k ? left + 10 : 10).toFixed(1)}" y="${(l.top + 19).toFixed(1)}"><tspan class="bname">${esc(b.group.label)}</tspan>${b.group.note ? ` ${esc(b.group.note)}` : ''}</text>`;
    });
  }
  return {rects, labels};
}
// Without ELK: the rows by depth, each packed and centred, and one curve per edge.
function placeInRows(nodes, edges, L) {
  const GAP = 14, ROWH = 58, PAD = 44, coords = new Map(); let width = 0;
  L.rows.forEach((r, k) => { let x = 0; r.forEach(id => { const w = nodeWidth(L.byId.get(id)); coords.set(id, {x, y: k * ROWH + PAD, w}); x += w + GAP; }); width = Math.max(width, x); });
  L.rows.forEach(r => { const rw = r.reduce((s, id) => s + coords.get(id).w + GAP, -GAP); const off = (width - rw) / 2; r.forEach(id => coords.get(id).x += off + 70); });
  const paths = edges.map(([a, b]) => {
    const p = coords.get(b), q = coords.get(a); if (!p || !q) return '';
    const x1 = p.x + p.w / 2, y1 = p.y + GRAPH_H, x2 = q.x + q.w / 2, y2 = q.y - 2, m = (y1 + y2) / 2;
    return `M${x1},${y1} C${x1},${m} ${x2},${m} ${x2},${y2}`;
  });
  return {coords, paths, width: width + 140, height: L.rows.length * ROWH + PAD * 2};
}
/* spec: {nodes: [{id, label, title, kind, href, summary, root, sorry, audit (a declaration name),
   group (the key of its band), package (an upstream node's), untrusted (dashed), muted (grey)}],
   edges: [[user, dependency]], unit, caption,
   groups: [{key, label, note, kind (a class of its band), bundle}], the bands, when there are any,
   groupEdges: [[user, dependency]] between their keys (see placeWithElk),
   card: node → Promise<html> for the panel under the picture,
   mark: node → {glyph, color} | null, a badge on the node (repainted on `referee-site:audit`),
   marks: [[legend, meaning]] for the key, control: node → html under its card, wire: element → (),
   onSelect: node → () instead of the panel, hint: what to do with the picture}                   */
function graph(host, spec) {
  const {nodes} = spec, unit = spec.unit || 'declaration', units = unit + 's';
  const edges = spec.reduce === false ? spec.edges : transitiveReduction(nodes.map(n => n.id), spec.edges);
  const L = layout(nodes, edges), byId = L.byId;
  const lone = nodes.length <= 1;
  const H = GRAPH_H;
  const groups = spec.groups || [], groupEdges = transitiveReduction(groups.map(g => g.key), spec.groupEdges || []);
  const fillOf = n => n.root ? ['var(--root)', 'var(--root)', '#fff'] : n.muted ? ['var(--band)', 'var(--faint)', 'var(--text)']
    : ({definition: ['var(--def-bg)', 'var(--def)'], structure: ['var(--struct-bg)', 'var(--struct)'], lemma: ['var(--lemma-bg)', 'var(--lemma)']}[kindClass(n.kind)] || ['var(--lemma-bg)', 'var(--lemma)']).concat(['var(--text)']);
  const trunc = s => s.length > 26 ? s.slice(0, 25) + '…' : s;
  const key = [
    ['Layout', `What a ${unit} rests on is above it, what uses it below. Each ${unit} is placed near what it connects to, and an edge that spans several levels runs between the ${units} on them.`],
    ['Arrows', 'Point from a dependency down to what uses it.'],
    spec.reduce === false ? null : ['Missing edges', `An edge implied by a longer path is not drawn, so what you see is the essential structure. Every ${unit} it connects is still reachable along the path that remains.`],
    nodes.some(n => n.root) ? ['Filled node', `The ${unit} this page is about.`] : null,
    nodes.some(n => n.sorry) ? ['Amber dashed outline', 'Depends on <code>sorry</code>: something in its closure is unproved.'] : null,
    ...(spec.marks || []),
  ].filter(Boolean);
  host.innerHTML = lone ? `<p class="hint">One node, no edges: this ${unit} rests on nothing else drawn here.</p>` : `<div class="tools"><input type="search" placeholder="Filter ${units} by name"><button class="btn" data-a="fit">Fit view</button><button class="btn" data-a="clear">Clear focus</button>${spec.card ? `<button class="btn" data-a="stack" aria-pressed="${graphStack}" title="Open a card for the clicked ${unit} and for everything it rests on, what rests on nothing first">Everything it rests on</button>` : ''}${spec.extra ? `<button class="btn" data-a="extra" aria-pressed="${!!spec.extra.pressed}">${esc(spec.extra.label)}</button>` : ''}</div>
    <div class="hint">${esc(spec.hint || 'Scroll to zoom, drag to pan, click a node to read it below, double-click to open its page.')}</div>
    <details class="gkey"><summary>What the layout and marks mean</summary><dl>${key.map(([t, d]) => `<dt>${t}</dt><dd>${d}</dd>`).join('')}</dl></details>
    <div class="canvas"><p class="hint">Laying out…</p></div><div class="gcard"></div>`;
  if (lone) return;
  // Placed asynchronously: a newer drawing in the same place wins.
  const gen = host._graphGen = (host._graphGen || 0) + 1;
  (async () => {
    let P;
    try { P = await placeWithElk(nodes, edges, groups, groupEdges); }
    catch (e) { console.warn('graph: drawn without ELK', e); P = groups.length ? placeInBands(nodes, edges, groups, groupEdges) : placeInRows(nodes, edges, L); }
    if (host._graphGen === gen && host.isConnected) draw(P);
  })();

  function draw(P) {
    const {coords, width, height} = P;
    let svg = `<svg><defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--faint)"/></marker><marker id="ahh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0L10,5L0,10z" fill="var(--link)"/></marker></defs><g class="vp">`;
    const bands = P.boxes?.length ? bandsSvg(P.boxes, width) : {rects: '', labels: ''};
    svg += bands.rects;
    edges.forEach(([a, b], i) => { if (P.paths[i]) svg += `<path class="edge" data-a="${a}" data-b="${b}" d="${P.paths[i]}" marker-end="url(#ah)"/>`; });
    svg += bands.labels;
    for (const n of nodes) {
      const c = coords.get(n.id); if (!c) continue;
      // A page's own style for a node: [fill, stroke, ink, dash] (the library site's, by library).
      const own = spec.style ? spec.style(n) : null;
      const [fill, stroke, ink] = own || fillOf(n);
      const dash = n.sorry ? ' stroke-dasharray="4 3" style="stroke:var(--warn)"' : own ? (own[3] ? ` stroke-dasharray="${own[3]}"` : '') : (n.untrusted ? ' stroke-dasharray="4 3"' : '');
      svg += `<g class="node${n.faded ? ' faded' : ''}" data-id="${n.id}" transform="translate(${c.x},${c.y})"><rect width="${c.w}" height="${H}" rx="7" fill="${fill}" stroke="${stroke}"${dash}/><text x="${c.w / 2}" y="17" text-anchor="middle" fill="${ink}">${esc(trunc(n.label))}</text><g class="mark"></g><title>${esc((n.kind ? n.kind + ': ' : '') + (n.title || n.label))}</title></g>`;
    }
    svg += '</g></svg>';
    const canvas = $('.canvas', host);
    canvas.innerHTML = svg; canvas.classList.toggle('tall', height > 480);
    const vp = $('.vp', host), svgEl = $('svg', host), cardBox = $('.gcard', host), gkey = $('.gkey', host);
    try { gkey.open = localStorage.getItem('referee-site:graph-key') === 'open'; } catch (e) { }
    gkey.addEventListener('toggle', () => { try { localStorage.setItem('referee-site:graph-key', gkey.open ? 'open' : 'closed'); } catch (e) { } });
    let tx = 0, ty = 0, sc = 1, sel = null, filterSet = null;
    const apply = () => vp.setAttribute('transform', `translate(${tx},${ty}) scale(${sc})`);
    // The whole picture when it can be read whole; otherwise a readable scale, with the node the page is
    // about in view (centred across, and a little below the middle, short of the picture's bottom).
    const rootAt = coords.get(nodes.find(n => n.root)?.id);
    const fit = (all = false) => { const b = canvas.getBoundingClientRect(); svgEl.setAttribute('viewBox', `0 0 ${b.width} ${b.height}`); const s = Math.min(b.width / width, b.height / height, 1.4);
      if (s >= 0.7 || all) { sc = s; tx = (b.width - width * s) / 2; ty = (b.height - height * s) / 2; }
      else if (rootAt) { sc = 0.8; tx = b.width / 2 - (rootAt.x + rootAt.w / 2) * sc; ty = Math.min(10, Math.max(b.height - height * sc - 10, b.height * 0.55 - (rootAt.y + H / 2) * sc)); }
      else { sc = 0.8; tx = (b.width - width * sc) / 2; ty = 10; }
      apply(); };
    requestAnimationFrame(() => fit());
    canvas.addEventListener('wheel', e => { e.preventDefault(); const b = canvas.getBoundingClientRect(); const mx = e.clientX - b.left, my = e.clientY - b.top; const f = Math.exp(-e.deltaY * 0.0015); tx = mx - (mx - tx) * f; ty = my - (my - ty) * f; sc *= f; apply(); }, {passive: false});
    // A press becomes a drag only once it has moved: a click on a node must reach the node.
    let press = null, lastClick = {id: null, t: 0};
    canvas.addEventListener('pointerdown', e => { if (e.button !== 0) return; press = {x: e.clientX, y: e.clientY, tx, ty, node: e.target.closest('.node'), drag: false, pid: e.pointerId}; });
    canvas.addEventListener('pointermove', e => {
      if (!press) return;
      if (!press.drag && Math.hypot(e.clientX - press.x, e.clientY - press.y) > 4) { press.drag = true; canvas.setPointerCapture(press.pid); canvas.classList.add('dragging'); }
      if (press.drag) { tx = press.tx + e.clientX - press.x; ty = press.ty + e.clientY - press.y; apply(); }
    });
    canvas.addEventListener('pointerup', () => {
      const p = press; press = null; canvas.classList.remove('dragging'); if (!p || p.drag) return;
      if (!p.node) { select(null); return; }
      const id = +p.node.dataset.id, now = Date.now();
      if (lastClick.id === id && now - lastClick.t < 400) { const n = byId.get(id); if (n.href) location.href = n.href; return; }
      lastClick = {id, t: now}; select(sel === id ? null : id);
    });
    host.querySelectorAll('.node').forEach(g => {
      g.addEventListener('mouseenter', () => { if (!press) highlight(+g.dataset.id); });
      g.addEventListener('mouseleave', () => { if (!press) highlight(sel); });
    });
    function near(id) { return new Set([id, ...(L.deps.get(id) || []), ...(L.users.get(id) || [])]); }
    function highlight(id) {
      const on = id != null ? near(id) : filterSet;
      host.querySelectorAll('.node').forEach(g => { const i = +g.dataset.id; g.classList.toggle('dim', !!on && !on.has(i)); g.classList.toggle('sel', i === sel); });
      host.querySelectorAll('.edge').forEach(p => { const a = +p.dataset.a, b = +p.dataset.b; const hot = id != null && (a === id || b === id);
        p.classList.toggle('hot', hot); p.setAttribute('marker-end', hot ? 'url(#ahh)' : 'url(#ah)'); p.classList.toggle('dim', !!on && !hot && !(on.has(a) && on.has(b) && id == null)); });
    }
    function paintMarks() {
      if (!spec.mark) return;
      host.querySelectorAll('.node').forEach(g => {
        const n = byId.get(+g.dataset.id), m = $('.mark', g), c = coords.get(n.id);
        const k = spec.mark(n);
        m.innerHTML = k ? `<circle cx="${c.w - 2}" cy="0" r="7" fill="${k.color}"/><text x="${c.w - 2}" y="3.5" text-anchor="middle" fill="#fff" style="font:700 10px var(--sans)">${k.glyph}</text>` : '';
      });
    }
    paintMarks(); document.addEventListener('referee-site:audit', paintMarks);
    const ancestors = id => {
      const seen = new Set([id]), st = [id];
      while (st.length) for (const t of L.deps.get(st.pop()) || []) if (!seen.has(t)) { seen.add(t); st.push(t); }
      const rowOf = new Map(); L.rows.forEach((r, k) => r.forEach(x => rowOf.set(x, k)));  // by depth
      const keep = [...seen].filter(x => x === id || byId.get(x).href);
      keep.sort((a, b) => rowOf.get(a) - rowOf.get(b) || byId.get(a).label.localeCompare(byId.get(b).label));
      return {ids: keep, dropped: seen.size - keep.length};
    };
    const loader = 'IntersectionObserver' in window ? new IntersectionObserver((es, obs) => { for (const e of es) if (e.isIntersecting) { obs.unobserve(e.target); load(e.target); } }, {rootMargin: '600px 0px'}) : null;
    function load(body) {
      const n = byId.get(+body.dataset.node); if (!spec.card || !n) return;
      spec.card(n).then(html => { if (html && body.isConnected) { body.innerHTML = html; typeset(body); applyExpanded(); if (spec.wire) spec.wire(body.parentElement); } });
    }
    function select(id) {
      sel = id; highlight(id);
      if (spec.onSelect) { if (id != null) spec.onSelect(byId.get(id)); return; }
      if (id == null) { cardBox.innerHTML = `<p class="hint">${esc(spec.caption || '')}</p>`; return; }
      const stack = graphStack && spec.card ? ancestors(id) : {ids: [id], dropped: 0};
      const lead = stack.ids.length > 1 ? `<p class="lead-note">${plural(stack.ids.length, unit)}: <code>${esc(byId.get(id).title || byId.get(id).label)}</code> and everything it rests on, what depends on nothing first, the clicked ${unit} last.${stack.dropped ? ` Its ${plural(stack.dropped, 'upstream constant')} are not listed; click one in the picture for its signature.` : ''}</p>` : '';
      cardBox.innerHTML = lead + stack.ids.map(i => { const n = byId.get(i); return `<section class="gentry"><div class="ghead"><h3><code>${esc(n.title || n.label)}</code></h3>${n.href ? `<a class="btn" href="${n.href}">Open ${unit}</a>` : ''}</div>${n.sorry ? '<p class="warnline">⚠ depends on <code>sorry</code></p>' : ''}${n.untrusted && n.package ? `<p class="warnline">⚠ not audited — from <code>${esc(n.package)}</code></p>` : ''}<div class="gbody" data-node="${i}">${n.summary ? `<p class="muted">${esc(n.summary)}</p>` : ''}</div>${spec.control ? spec.control(n) : ''}</section>`; }).join('');
      if (spec.wire) spec.wire(cardBox);
      cardBox.querySelectorAll('.gbody').forEach(b => loader ? loader.observe(b) : load(b));
      const head = $('.lead-note, .ghead', cardBox); if (head) head.scrollIntoView({block: 'nearest', behavior: 'smooth'});
    }
    host.querySelector('[data-a="fit"]').onclick = () => fit(true);
    host.querySelector('[data-a="clear"]').onclick = () => { $('input', host).value = ''; filterSet = null; select(null); };
    const xb = host.querySelector('[data-a="extra"]'); if (xb) xb.onclick = spec.extra.onClick;
    const sb = host.querySelector('[data-a="stack"]');
    if (sb) sb.onclick = () => { graphStack = !graphStack; sb.setAttribute('aria-pressed', String(graphStack)); try { localStorage.setItem('referee-site:graph-stack', graphStack ? '1' : '0'); } catch (e) { } if (sel != null) select(sel); };
    $('input', host).addEventListener('input', e => { const q = e.target.value.trim().toLowerCase(); filterSet = q ? new Set(nodes.filter(n => n.label.toLowerCase().includes(q) || (n.title || '').toLowerCase().includes(q)).map(n => n.id)) : null; highlight(sel); });
    select(null);
  }
}

/* ---------- what a definition is meant to be (shared by the site and a claim's page) ---------- */
// Where a definition is meant to apply, as its authors or a catalogue declared it (@[domain]):
// outside it, the value is a junk value or a convention.
// And what it is determined up to (@[up_to]), next to the characterizations that prove it.
function domainHtml(e) {
  const who = x => x.source === 'catalogue' ? 'declared by a catalogue, from outside the library' : 'declared by its authors';
  let h = '';
  const d = e.domain;
  if (d) h += `<h3>Where it is meant to apply</h3><pre class="pin-stmt">${esc(d.statement)}</pre>${d.note ? `<p>${md(d.note, true)}</p>` : ''}<p class="muted small">${who(d)}, with <code>@[domain]</code>. Outside it, what the definition returns is a default value, not the intended one.</p>`;
  const u = e.upTo;
  if (u) {
    const chars = (e.pins || []).filter(p => p.kind === 'characterization' && p.complete);
    const proved = chars.length
      ? `<p class="small">Characterizations prove it unique up to: ${chars.map(p => p.uniqueness.map(q => `<code>${esc(q.relation)}</code> (${declLink(q.decl)})`).join(', ')).join('; ')}.</p>`
      : `<p class="small muted">No characterization proves it yet: it is declared, not proved.</p>`;
    h += `<h3>What it is determined up to</h3><pre class="pin-stmt">${esc(u.statement)}</pre>${u.note ? `<p>${md(u.note, true)}</p>` : ''}${proved}<p class="muted small">${who(u)}, with <code>@[up_to]</code>. Its value is one representative: a statement that tells related values apart is about that representative, not about what the definition means.</p>`;
  }
  return h;
}
// The uses of definitions with a declared domain in a statement, and whether the statement shows their
// arguments to be in it: what is not shown first. The analyzer's words, made plain.
const WD_STATUS = {
  open: ['not shown', 'nothing in scope shows it: the hypotheses, and what the statement says before this point'],
  refuted: ['outside the domain', 'what is in scope contradicts it: the statement is about the value outside the domain, a default'],
  unapplied: ['used as a function', 'it is not applied to its arguments here, so its domain is not stated at each point'],
  irrelevant: ['does not matter', 'the statement says the same whatever value it takes here'],
  discharged: ['shown', 'from what is in scope'],
};
function wdPlace(o) {
  if (o.place === 'hypothesis') return o.name ? `in the hypothesis <code>${esc(o.name)}</code>` : `in hypothesis ${o.index}`;
  if (o.place === 'binder') return `in the type of <code>${esc(o.name)}</code>`;
  if (o.place === 'body') return o.index ? `in case ${o.index} of the body` : 'in the body';
  return 'in the conclusion';
}
function wellDefinedHtml(e) {
  const w = e.wellDefined;
  if (!w || (!w.obligations.length && !w.error)) return '';
  const order = ['open', 'refuted', 'unapplied', 'irrelevant', 'discharged'];
  const obs = [...w.obligations].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status));
  const meta = S.wellDefined?.meta;
  // A definition's body, under its own declared domain; a statement, under its hypotheses.
  const body = !e.isProp;
  let h = body ? `<h3>Its body, under its domain</h3>` : `<h3>The domains of the definitions it uses</h3>`;
  if (w.error) return h + `<p class="muted">The analysis failed on this statement: <code>${esc(w.error)}</code></p>`;
  if (body && w.left.length) h += `<div class="notice warn">Its body is not shown to stay inside ${w.left.map(g => `<code>${esc(g)}</code>`).join(', ')}, where its own domain holds. Where it leaves ${w.left.length === 1 ? 'that domain' : 'those domains'}, the definition relies on a default value inside its own domain.</div>`;
  else if (e.claim && w.left.length) h += `<div class="notice warn">This claim does not show ${w.left.map(g => `<code>${esc(g)}</code>`).join(', ')}: where it uses ${w.left.length === 1 ? 'a definition' : 'definitions'} outside ${w.left.length === 1 ? 'that domain' : 'those domains'}, it may hold only by a default value.</div>`;
  else if (!body && !e.claim && w.left.length) h += `<p class="muted small">In a library lemma, a use outside a domain is often deliberate: the lemma then also covers the default value, and needs one hypothesis fewer. It matters in the results a library puts forward.</p>`;
  h += `<ul class="wd">${obs.map(o => {
    const [word, why] = WD_STATUS[o.status] || [o.status, ''];
    const how = o.hypothesis ? `, from <code>${esc(o.hypothesis)}</code>` : o.by && o.by !== 'assumption' ? `, by <code>${esc(o.by)}</code>` : '';
    const every = (o.bound || []).length ? `, for every ${o.bound.map(b => `<code>${esc(b)}</code>`).join(', ')}` : '';
    const needs = o.goal ? ` needs <code>${esc(o.goal)}</code>${every}` : '';
    return `<li class="wd-${esc(o.status)}"><b title="${esc(why)}">${word}</b>${how}: <code>${esc(o.term)}</code>${needs}, ${wdPlace(o)} <span class="muted small">(${declLink(o.op, o.op.split('.').pop())}, domain declared by ${o.source === 'catalogue' ? 'a catalogue' : 'its authors'})</span></li>`;
  }).join('')}</ul>`;
  h += body
    ? `<p class="muted small">Each use in its body of a definition with a declared domain (<code>@[domain]</code>), and whether it stays inside that domain wherever the arguments are in this definition's own: from the declared domain, the case of the definition it sits in, the condition of an <code>if</code>. “Does not matter” means that where it leaves the domain, the body is the same whatever value the use takes there (<code>0 * log 0</code>). “Not shown” means`
    : `<p class="muted small">Each use of a definition with a declared domain (<code>@[domain]</code>), and whether its arguments are shown to be in it from what is in scope where it sits: the hypotheses before it, the left side of an <code>∧</code>, the condition of an <code>if</code>, what a binder ranges over, and almost every point of an integral. “Not shown” means`;
  h += ` the analyzer's dischargers did not prove it${meta?.dischargers ? ` (${meta.dischargers.map(d => `<code>${esc(d)}</code>`).join(', ')})` : ''}: it may still follow, by an argument they do not find.</p>`;
  return h;
}
