"""Build the site: read a dataset (S2), evidence (S3) and the source checkout; write the page shell,
its assets, and the JSON the pages are rendered from.

Everything that needs judgement about the library is decided by the suite's tools, and written
down here once: statuses, claims, changes, provenance, closures, `sorry`, specifications and source
text come from evidence-core; this module lays them out for the page. The browser only renders and
keeps the reader's own audit. The output is:

* ``index.html`` and ``assets/`` — one page that renders every view (declarations are addressed as
  ``#/d/<name>``), so that a library of 80,000 declarations is a few files, not 80,000 pages;
* ``data/site.json`` — the project, its chapters and modules, claims, packages, and the summaries
  of the Theorems, Specifications, Sorries and Changes pages;
* ``data/decls.json`` — one compact row per declaration in scope, for Browse, search and coverage;
* ``data/graph.json`` — the meaning edges between declarations in scope, for graphs and coverage;
* ``data/graph-full.json`` — the `term` edges between them, proofs included, when the site has a full
  graph: the dependency graph's second view, loaded when a reader asks for it;
* ``data/upstream.json`` — the declarations of the unaudited upstream packages that the meanings in
  scope rest on, with their `meaning` edges and those into them, for the bands of a declaration's graph;
* ``data/m/<n>.json`` — per module, everything its declarations' pages show;
* ``data/u/<k>.json`` — the pages of those upstream declarations (``#/d/<name>`` too), sharded by the
  hash of their name: what each says, what it rests on and what rests on it, and its reviews, which
  the site's store takes as it takes the library's own.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from evidence_core import Dataset, Evidence
from evidence_core import analysis
from evidence_core import claims as claims_mod
from evidence_core import context as context_mod
from evidence_core import docs as docs_mod
from evidence_core import ledger as ledger_mod
from evidence_core import records as evrec
from evidence_core.changes import compare
from evidence_core.checks import kernel_notions, kernel_summary
from evidence_core.coverage import UNCOUNTED, all_policies, coverage as coverage_of, policy_key, queue as queue_of
from evidence_core import rubric as rb
from evidence_store.forms import INVOLVEMENT as FORM_INVOLVEMENT, categories as form_categories
from evidence_core.pins import Pins
from evidence_store.forms import FORMS as STORE_FORMS
from evidence_core.source import Sources, split_statement
from evidence_core.store import Imported, Store, with_imports
from evidence_core.views import views_on

STATIC = Path(__file__).parent / "static"
#: Where a declaration stands under a policy (evidence-core's decl_state), one letter each, in the
#: order of all_policies(): a policy's index is its key read in binary.
STATE_LETTER = {"covered": "c", "uncounted": "u", "stale": "s", "unreviewed": "n", "problem": "p", "disputed": "d"}
POLICIES = all_policies()


@dataclass
class Options:
    dataset: Path
    out: Path
    source: Path | None = None
    baseline: Path | None = None
    evidence: Path | None = None
    #: where the stores the evidence store imports were fetched (evidence-store fetch-imports)
    imports: Path | None = None
    ledger: Path | None = None       # provenance across builds (see ledger.py)
    claims_only: bool = False
    only: list[str] = field(default_factory=list)
    modules: list[str] = field(default_factory=list)   # a slice: these modules and what their statements rest on
    claim: list[str] = field(default_factory=list)
    comparator: Path | None = None
    trust: list[str] = field(default_factory=list)
    title: str | None = None
    repo: str | None = None          # owner/name, for links to the source and to issues
    issues_repo: str | None = None   # where "Open an issue" goes, if not the project's repository
    # A scoped site closed under the full graph (`term`, proofs included) as well: the declarations
    # only proofs use get pages, and the dependency graph a second view. A site of the whole library
    # has that view without it, since every declaration is already there.
    full_graph: bool = False


def versioned_page(page: Path) -> str:
    """The page shell with each asset it loads versioned by its content (`assets/app.js?v=…`): a
    browser that cached the previous build's scripts fetches the new ones at once, rather than
    running old code on new data until its cache expires."""
    import hashlib

    def version(m: re.Match) -> str:
        name = m.group(1)
        digest = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:10]
        return f'assets/{name}?v={digest}"'
    return re.sub(r'assets/([\w.-]+\.(?:js|css))"', version, page.read_text(encoding="utf-8"))


def shard_of(name: str, shards: int) -> int:
    """The hover shard of a name: FNV-1a over its UTF-16 code units, as the page computes it."""
    h = 0x811C9DC5
    data = name.encode("utf-16-le")
    for i in range(0, len(data), 2):
        h ^= data[i] | (data[i + 1] << 8)
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h % shards


def split_camel(s: str) -> str:
    """`SequentialLearning` → `Sequential Learning`; `ForMathlib` → `For Mathlib`; `YDK2026` stays."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)


def kind_label(decl, keyword: str | None) -> str:
    if decl.is_prop:
        return "Theorem" if keyword == "theorem" else "Lemma"
    return {"definition": "Definition", "instance": "Instance", "structure": "Structure",
            "class": "Class", "inductive": "Inductive", "axiom": "Axiom", "opaque": "Opaque"}.get(
        decl.kind, "Definition")


def upstream_kind(decl) -> str:
    """An upstream declaration's kind, as a hover and a graph name it: the dataset does not have the
    keyword it is written with."""
    if decl.is_prop:
        return "Theorem"
    return {"definition": "Definition", "instance": "Instance", "structure": "Structure", "class": "Class",
            "inductive": "Inductive", "axiom": "Axiom", "opaque": "Opaque", "constructor": "Constructor",
            "recursor": "Recursor"}.get(decl.kind, decl.kind.title())


def module_title(docs: list[str]) -> str:
    """A module's title: the first heading of its first docstring, else its first line."""
    for doc in docs:
        for line in doc.splitlines():
            line = line.strip()
            if line.startswith("#"):
                return line.lstrip("#").strip()
        first = next((l.strip() for l in doc.splitlines() if l.strip()), "")
        if first:
            return first[:120]
    return ""


def doc_summary(text: str, limit: int = 240) -> str:
    """The first paragraph of a docstring, shortened."""
    para = text.strip().split("\n\n")[0].replace("\n", " ").strip()
    return para if len(para) <= limit else para[:limit].rsplit(" ", 1)[0] + "…"


def build(opt: Options) -> dict:
    ds = Dataset.load(opt.dataset)
    src = Sources(opt.source)
    project = [d for d in ds.decls if d.is_project]
    by_id = {d.id: d for d in ds.decls}
    names = {d.name for d in project}
    root = ds.meta.get("library", {}).get("root", "")
    title = opt.title or root or "Library"
    repo = opt.repo or ds.meta.get("library", {}).get("repo", "")
    commit = ds.commit

    meaning = ds.edges("meaning")
    ann = {a: ds.annotations(a) for a in ("claim", "specifies", "characterization", "example_of", "nonexample_of")}

    # --- claims and scope -------------------------------------------------------------------
    store = Store.load(opt.evidence) if opt.evidence and Path(opt.evidence).is_dir() else None
    imported = with_imports(store, opt.imports) if store is not None and opt.imports else None
    rubric = store.rubric if store is not None else rb.STANDARD
    deprecated = docs_mod.deprecated(ds)          # from the attributes facet, if the dataset has it
    resolver = docs_mod.Resolver(ds)
    cl = claims_mod.resolve(opt.source, names, explicit=opt.claim or None, comparator_dir=opt.comparator,
                            annotations=ann["claim"], store_claims=(store.config.get("claims") if store else None))
    mode = "only" if opt.only else ("modules" if opt.modules else ("claims" if opt.claims_only else "full"))
    in_modules = 0
    if mode == "modules":
        # A slice of a library: every declaration of these modules (and their submodules) except the
        # deprecated, with the claims named, closed under what their statements rest on.
        prefixes = tuple(opt.modules)
        seeds = [d.name for d in project if d.name not in deprecated and
                 (d.module in prefixes or d.module.startswith(tuple(m + "." for m in prefixes)))]
        in_modules = len(seeds)
        if not seeds:
            raise SystemExit(f"--modules: no declaration in {', '.join(opt.modules)}")
        # A store shared by several libraries names the claims of each: a slice keeps those of the
        # packages its modules belong to.
        packages = {ds.by_name[n].package for n in seeds}
        cl.claims = [c for c in cl.claims if not c.found or ds.by_name[c.decl].package in packages]
        seeds += [c for c in cl.names if c not in set(seeds)]
        scope_ids, pulled = analysis.claim_scope(ds, seeds)
    elif mode != "full":
        seeds = opt.only if opt.only else cl.names
        missing = [s for s in seeds if s not in names]
        if missing:
            raise SystemExit(f"cannot scope the site: {', '.join(missing)} not in the library")
        if not seeds:
            raise SystemExit("--claims-only: the project names no claims, so the scoped site would be empty")
        scope_ids, pulled = analysis.claim_scope(ds, seeds)
    else:
        # A deprecated declaration is kept only so that older code compiles: not what the library puts forward.
        scope_ids, pulled = {d.id for d in project if d.name not in deprecated}, set()
    # The full graph: what each declaration rests on, its proofs included (`term`). A second view of
    # the dependency graph only: coverage, reviews and changes stay on `meaning`, since Lean checks the
    # proofs. A site of the whole library has it whenever the dataset does; a scoped site only when
    # asked, since it is then closed under it too, and the declarations only proofs use, many more,
    # get pages of their own (`proof_only`), outside every count.
    has_term = any(e["name"] == "term" for e in ds.meta.get("edges", []))
    full_graph = has_term and (mode == "full" or opt.full_graph)
    if opt.full_graph and not has_term:
        raise SystemExit("--full-graph: the dataset has no `term` edges (extracted with --no-term)")
    term = ds.edges("term") if full_graph else {}
    proof_only: set[int] = set()
    if full_graph and mode != "full":
        frontier = list(scope_ids)
        reached = set(scope_ids)
        while frontier:
            x = frontier.pop()
            for t in list(term.get(x, ())) + list(meaning.get(x, ())):
                if t not in reached and by_id[t].is_project:
                    reached.add(t)
                    frontier.append(t)
        proof_only = reached - scope_ids
        scope_ids = reached
    scope = [d for d in project if d.id in scope_ids]
    scope_set = {d.id for d in scope}
    by_name_scope = {d.name: d for d in scope}

    # --- modules and chapters --------------------------------------------------------------------
    # A dataset of several roots (several packages of the workspace extracted as one project): each
    # module is short of its own root, and its sources are in its own repository.
    roots_of = context_mod.package_roots(ds)
    all_roots = sorted({r for rs in roots_of.values() for r in rs} | ({root} if root else set()), key=len, reverse=True)
    origin = {root_pkg: (repo, commit) for root_pkg in [ds.meta.get("library", {}).get("package", "")] if root_pkg}
    for p in ds.packages:
        url = p.get("url", "")
        if p.get("project") and url.startswith("https://github.com/") and p.get("rev") and p["name"] not in origin:
            origin[p["name"]] = (url.removeprefix("https://github.com/").removesuffix(".git"), p["rev"])

    def root_of(mod: str) -> str:
        return next((r for r in all_roots if mod == r or mod.startswith(r + ".")), "")

    def short_of(mod: str) -> str:
        r = root_of(mod)
        return mod[len(r) + 1:] if r and mod.startswith(r + ".") else mod

    mod_rows = {m["name"]: m for m in ds.modules}
    decls_by_module: dict[str, list] = defaultdict(list)
    for d in scope:
        decls_by_module[d.module].append(d)
    module_names = sorted(decls_by_module) if mode != "full" else sorted(set(decls_by_module) | set(mod_rows))
    # Modules with no exposed declaration (a root module that only imports, say) have no page.
    module_names = [m for m in module_names if m in decls_by_module]
    mod_index = {m: i for i, m in enumerate(module_names)}

    def chapter_of(mod: str) -> str:
        rest = short_of(mod)
        return rest.split(".")[0] if "." in rest else "(root)"

    chapters: dict[str, list[int]] = defaultdict(list)
    for m in module_names:
        chapters[chapter_of(m)].append(mod_index[m])
    chapter_list = [{"id": c.lower(), "key": c, "title": "Other" if c == "(root)" else split_camel(c),
                     "modules": ids} for c, ids in sorted(chapters.items(), key=lambda kv: (kv[0] == "(root)", kv[0].lower()))]

    # --- per declaration -----------------------------------------------------------------------
    source_rows = ds.facet("source")
    keyword = {n: rows[0].get("keyword") for n, rows in source_rows.items()}
    statements = {n: rows[0] for n, rows in ds.facet("statement").items()}
    docs = {n: rows[0].get("text", "") for n, rows in ds.facet("docstring").items()}

    # What each declaration rests on, its `sorry`, and what specifies or characterizes it.
    closure = analysis.Closures(ds).of
    sorry = {d.name: analysis.sorry_of(ds, d.name) for d in scope}

    users: dict[int, list[int]] = defaultdict(list)
    for s, ts in meaning.items():
        if s in scope_set:
            for t in ts:
                if t in scope_set:
                    users[t].append(s)

    # Who uses a declaration only proofs use: the proofs that do.
    proof_users: dict[int, list[int]] = defaultdict(list)
    if proof_only:
        for s, ts in term.items():
            if s in scope_set:
                for t in ts:
                    if t in proof_only:
                        proof_users[t].append(s)

    # Lean's kernel check of each closure (trust-extract check), along each notion the dataset was checked along.
    kernel_rows = {n: ds.facet(f"check.kernel.{n}") for n in kernel_notions(ds)}

    def kernel_of(name: str) -> dict | None:
        if not kernel_rows:
            return None
        out = {}
        for notion, rows in kernel_rows.items():
            row = (rows.get(name) or [None])[0]
            out[notion] = {"kernel": "unchecked"} if row is None else \
                {k: (v[:20] if isinstance(v, list) else v) for k, v in row.items() if k != "decl"}
        return out


    # Changes against a baseline, and published evidence.
    base = Dataset.load(opt.baseline) if opt.baseline else None
    changes = compare(ds, base, scope_names={d.name for d in scope}) if base else None
    ev = load_evidence(opt.evidence, ds, base, store, imported)
    reviews = {name: views_on(ev, name, "review") for name in ev.by_decl if views_on(ev, name, "review")} if ev else {}
    # The community's reviews: each declaration's threads (reviews, and the comments replying to them),
    # and where it stands under each policy a reader can choose, as evidence-core decides.
    threads = {name: rs + views_on(ev, name, "comment") for name, rs in reviews.items()}
    states = (lambda name: "".join(STATE_LETTER[ev.decl_state(name, p)] for p in POLICIES)) if ev else (lambda name: "")
    # What pins each definition down: in the code, from reviewers, wanted (evidence-core's pins).
    pins = Pins(ds, ev)
    # Where each definition is meant to apply (@[domain]), by its authors or by a catalogue.
    domains = analysis.domains(ds)
    # What each definition is determined up to (@[up_to]).
    up_to = analysis.up_to(ds)
    # Each use of a definition with a declared domain in a statement, and whether the statement
    # shows its arguments to be in it (the facet `welldefined`, from trust-extract welldefined).
    well_defined = analysis.well_definedness(ds)

    claim_by_decl = {c.decl: c for c in cl.claims if c.found}
    led = ledger_mod.load(opt.ledger)
    hist = led["decls"]
    edited = file_dates(opt.source, {m["path"] for m in ds.modules if m.get("path")})
    upstream_pkg = {d.id: d.package for d in ds.decls if not d.is_project}

    # --- the upstream graph -----------------------------------------------------------------------
    # What the meanings in scope rest on in the upstream packages nobody vouches for (neither trusted
    # through --trust nor the toolchain), which a declaration's graph draws as it draws the project's,
    # in a band per package: the `meaning` edges of the declarations in scope into those packages, and
    # from the upstream declarations reached, with an upstream closure, their own (`upstream-meaning`),
    # never into a trusted package. Without a closure an upstream node has no edges of its own, and
    # its band is what the project names from it. Each of these declarations has a page of its own.
    packages = ds.packages
    trusted = analysis.trusted_packages(packages, opt.trust)

    def unaudited(t: int) -> bool:
        d = by_id[t]
        return not d.is_project and d.package != "lean4" and d.package not in trusted
    up_meaning = ds.edges("upstream-meaning") if "upstream-meaning" in ds.notions() else {}
    up_edges: dict[int, list[int]] = {}
    for d in scope:
        ts = sorted({t for t in meaning.get(d.id, ()) if unaudited(t)})
        if ts:
            up_edges[d.id] = ts
    up_nodes = {t for ts in up_edges.values() for t in ts}
    frontier = list(up_nodes)
    while frontier:
        x = frontier.pop()
        ts = sorted({t for t in up_meaning.get(x, ()) if t != x and unaudited(t)})
        if ts:
            up_edges[x] = ts
        for t in ts:
            if t not in up_nodes:
                up_nodes.add(t)
                frontier.append(t)

    rows, shards = [], defaultdict(list)
    for d in scope:
        proj, ext = closure(d.id)
        kw = keyword.get(d.name)
        label = kind_label(d, kw)
        so = sorry[d.name]
        change = changes.status.get(d.name) if changes else None
        doc = docs.get(d.name, "")
        rows.append([d.id, d.name, label, mod_index.get(d.module, -1), len(proj), len(ext),
                     2 if so.own else (1 if so.uses else 0), change or "", d.meaning or "",
                     doc_summary(doc), kw or "",
                     sum(1 for r in reviews.get(d.name, []) if r["verdict"] == "accept" and r["inForce"] and r["applies"]),
                     hist[d.name][-1][0] if d.name in hist else -1, hist[d.name][0][0] if d.name in hist else -1,
                     states(d.name)])
        srow = source_rows.get(d.name, [None])[0]
        text = src.text(srow) if srow else None
        code, proof = split_statement(text) if text else ("", "")
        if d.is_prop is False:  # a definition's body is part of what it says
            code, proof = (text or "", "")
        entry = {
            "id": d.id, "name": d.name, "kind": label, "keyword": kw, "module": d.module,
            "package": d.package, "isProp": d.is_prop, "hashes": {"meaning": d.meaning, "local": d.local, "content": d.content},
            # The S1 key a review of it names, which the reader's audit exports.
            "subject": evrec.subject_from_decl(d, ds),
            "doc": doc, "statement": statements.get(d.name), "code": code, "proof": proof.strip(),
            "source": ({"path": srow["path"], "start": srow["start"][0], "end": srow["end"][0],
                        "url": source_url(origin.get(d.package, (repo, commit)), srow)}
                       if srow else None),
            "deps": sorted(t for t in meaning.get(d.id, ()) if t in scope_set),
            "outside": sorted(by_id[t].name for t in meaning.get(d.id, ()) if by_id[t].is_project and t not in scope_set),
            # [name, package, kind, 1 when it has a page here (an unaudited upstream declaration)]
            "external": sorted([by_id[t].name, upstream_pkg.get(t, ""), by_id[t].kind, 1 if t in up_nodes else 0] for t in ext),
            "users": sorted(users.get(d.id, [])),
            # On the site only because proofs use it: which proofs.
            "proofOnly": d.id in proof_only,
            "proofUsers": sorted(by_id[s].name for s in proof_users.get(d.id, []))[:60] if d.id in proof_only else [],
            "sorry": so.uses, "ownSorry": so.own, "sorryVia": list(so.via) if so.uses and not so.own else [],
            "kernel": kernel_of(d.name),
            # What its attributes say: where else it is described, and whether it is deprecated.
            "links": docs_mod.links(ds, d.name, resolver).as_json() or None,
            "axioms": analysis.extra_axioms(ds, d.name),
            "change": changes.detail.get(d.name) if changes else None,
            "records": threads.get(d.name, []),
            # Why current acceptances do not count, under the policies where they do not.
            "why": {policy_key(p): ev.why_uncounted(d.name, p) for p in POLICIES
                    if ev.decl_state(d.name, p) == UNCOUNTED} if ev and d.name in reviews else {},
            "claim": claim_by_decl[d.name].as_json() if d.name in claim_by_decl else None,
            "specifies": ann["specifies"].get(d.name, []),
            "pins": pins.of(d.name) if not d.is_prop else [],
            "domain": domains.get(d.name),
            "upTo": up_to.get(d.name),
            "wellDefined": well_defined.get(d.name),
            "pulled": d.id in pulled,
            "directExternal": sorted(by_id[t].name for t in meaning.get(d.id, ()) if not by_id[t].is_project),
            "provenance": ({"last": hist[d.name][-1][0], "changes": len(hist[d.name]), "first": hist[d.name][0][0]}
                           if d.name in hist else None),
            "edited": edited.get(srow["path"]) if srow else None,
        }
        shards[mod_index.get(d.module, -1)].append(entry)

    # --- hovers -----------------------------------------------------------------------------------
    # Every constant a statement in scope names, every declaration in scope, and every upstream
    # constant a graph draws: its kind, signature, docstring and package, sharded by name so that a
    # page loads only the shards of what the reader hovers.
    signature = {n: rows[0].get("text", "") for n, rows in ds.facet("signature").items()}
    named: set[str] = {d.name for d in scope}
    for d in scope:
        st = statements.get(d.name) or {}
        texts = [b for b in st.get("binders", [])] + st.get("fields", []) + st.get("constructors", [])
        for b in texts:
            named.update(r[2] for r in b.get("typeRefs", []))
            if b.get("head"):
                named.add(b["head"])
        for key in ("conclusionRefs", "valueRefs"):
            named.update(r[2] for r in st.get(key, []))
        if st.get("conclusionHead"):
            named.add(st["conclusionHead"])
        named.update(by_id[t].name for t in meaning.get(d.id, ()) if not by_id[t].is_project)
    named.update(by_id[t].name for t in up_nodes)
    tips: dict[str, list] = {}
    for n in named:
        node = ds.by_name.get(n)
        if node is None:
            continue
        kind = kind_label(node, keyword.get(n)) if node.is_project else upstream_kind(node)
        # the last: 1 when it has a page here
        tips[n] = [kind, signature.get(n, ""), docs.get(n, ""), node.package, 1 if node.id in scope_set or node.id in up_nodes else 0]
    tip_shards = max(1, -(-len(tips) // 1500))

    # --- the upstream declarations' pages --------------------------------------------------------------
    # Each unaudited upstream declaration a graph draws has a page, as the site's own have: what it says,
    # where it is, what it rests on in those packages, what rests on it here, and the reviews of it. A
    # store reviews it as it reviews the library's own declarations: a record is keyed by name and
    # meaning hash, and the datasets of a library extracted with an upstream closure have it as a node.
    repo_rev: dict[str, tuple[str, str]] = {}
    for p in packages:
        url = p.get("url", "")
        if url.startswith("https://github.com/") and p.get("rev"):
            repo_rev[p["name"]] = (url.removeprefix("https://github.com/").removesuffix(".git"), p["rev"])
    reach_cache: dict[int, frozenset] = {}

    def up_reach(t: int) -> frozenset:
        """`t` and what it rests on in the unaudited packages."""
        if t not in reach_cache:
            seen, stack = {t}, [t]
            while stack:
                for u in up_edges.get(stack.pop(), ()):
                    if u not in seen:
                        seen.add(u)
                        stack.append(u)
            reach_cache[t] = frozenset(seen)
        return reach_cache[t]
    # What rests on each here: the site's declarations (outside those only proofs use) whose meaning
    # reaches it, through the upstream declarations it rests on, and the claims among them.
    rests: dict[int, int] = defaultdict(int)
    claims_on: dict[int, list[str]] = defaultdict(list)
    claim_names = set(cl.names)
    for d in scope:
        if d.id in proof_only:
            continue
        hit: set[int] = set()
        for t in closure(d.id)[1]:
            if t in up_nodes:
                hit |= up_reach(t)
        for t in hit:
            rests[t] += 1
            if d.name in claim_names:
                claims_on[t].append(d.name)
    users_of: dict[int, list[str]] = defaultdict(list)       # the site's declarations naming it
    up_users_of: dict[int, list[str]] = defaultdict(list)    # the upstream declarations naming it
    for s, ts in up_edges.items():
        for t in ts:
            (users_of if s in scope_set else up_users_of)[t].append(by_id[s].name)
    up_pages: dict[str, dict] = {}
    for t in up_nodes:
        d = by_id[t]
        repo_, rev = repo_rev.get(d.package, ("", ""))
        up_pages[d.name] = {
            "id": t, "name": d.name, "kind": upstream_kind(d), "module": d.module, "package": d.package,
            "isProp": d.is_prop, "hashes": {"meaning": d.meaning, "local": d.local, "content": d.content},
            "subject": evrec.subject_from_decl(d, ds),
            "doc": docs.get(d.name, ""), "statement": statements.get(d.name), "signature": signature.get(d.name, ""),
            # Its package's repository at the revision the dataset has, and its file there (a module's
            # path from its name, where Lake puts it by default: the dataset has no upstream sources).
            "origin": {"repo": repo_, "rev": rev} if repo_ else None,
            "file": f"https://github.com/{repo_}/blob/{rev}/{d.module.replace('.', '/')}.lean" if repo_ else "",
            "deps": sorted(by_id[u].name for u in up_edges.get(t, ())),
            "users": sorted(users_of.get(t, [])), "upUsers": sorted(up_users_of.get(t, [])),
            "restsOn": rests.get(t, 0), "claims": sorted(claims_on.get(t, [])),
            "records": threads.get(d.name, []),
            "why": {policy_key(p): ev.why_uncounted(d.name, p) for p in POLICIES
                    if ev.decl_state(d.name, p) == UNCOUNTED} if ev and d.name in reviews else {},
            "states": states(d.name),
        }
    up_shards = -(-len(up_pages) // 500)

    # --- packages and trust -----------------------------------------------------------------------
    external_by_pkg: dict[str, set[str]] = defaultdict(set)
    for d in scope:
        for t in closure(d.id)[1]:
            external_by_pkg[upstream_pkg.get(t, "")].add(by_id[t].name)
    pkg_list = [{"name": p["name"], "modules": p["modules"], "requires": p["requires"],
                 "project": bool(p.get("project")) or p["name"] == ds.meta.get("library", {}).get("package"),
                 "toolchain": p["name"] == "lean4", "trusted": p["name"] in trusted or p["name"] == "lean4",
                 "statementConstants": len(external_by_pkg.get(p["name"], ())),
                 "unaudited": sorted(external_by_pkg.get(p["name"], ()))[:500]
                 if p["name"] not in trusted and p["name"] != "lean4" else []}
                for p in packages]

    # --- summaries ---------------------------------------------------------------------------------
    # Every count is over what the statements rest on: not the declarations only proofs use.
    counted = [d for d in scope if d.id not in proof_only]
    theorems = [d for d in counted if d.is_prop and keyword.get(d.name) == "theorem"]
    counts = {
        "decls": len(counted), "library": len(project),
        "deprecated": sum(1 for d in project if d.name in deprecated), "deprecatedShown": sum(1 for d in counted if d.name in deprecated),
        "theorems": len(theorems), "lemmas": sum(1 for d in counted if d.is_prop) - len(theorems),
        "definitions": sum(1 for d in counted if not d.is_prop),
        "sorry": sum(1 for d in counted if sorry[d.name].uses),
        "ownSorry": sum(1 for d in counted if sorry[d.name].own),
        "extraAxioms": sorted({a for d in counted for a in analysis.extra_axioms(ds, d.name)}),
        "proofOnly": len(proof_only),
    }
    modules_json = []
    for m in module_names:
        row = mod_rows.get(m, {})
        ds_ = decls_by_module.get(m, [])
        project_imports = [mod_index[i] for i in row.get("imports", []) if i in mod_index]
        modules_json.append({
            "id": mod_index[m], "name": m, "short": short_of(m),
            "package": ds_[0].package if ds_ else "",
            "chapter": chapter_of(m).lower(), "title": module_title(row.get("doc", [])),
            "doc": row.get("doc", []), "path": row.get("path", ""), "imports": project_imports,
            "decls": len(ds_),
            "counts": {"definitions": sum(1 for d in ds_ if not d.is_prop),
                       "lemmas": sum(1 for d in ds_ if d.is_prop and keyword.get(d.name) != "theorem"),
                       "theorems": sum(1 for d in ds_ if d.is_prop and keyword.get(d.name) == "theorem")}})

    # A module's dependencies in terms of declarations: an edge when a declaration of one uses one of
    # the other (what Referee's module graph draws), in addition to the imports.
    mod_uses: dict[int, set[int]] = defaultdict(set)
    for d in scope:
        for t in meaning.get(d.id, ()):
            if t in scope_set and by_id[t].module != d.module:
                mod_uses[mod_index[d.module]].add(mod_index[by_id[t].module])
    for mj in modules_json:
        mj["uses"] = sorted(mod_uses.get(mj["id"], ()))

    readme = src.readme()
    site = {
        "title": title, "root": root, "repo": repo, "commit": commit, "toolchain": ds.toolchain,
        "issuesRepo": opt.issues_repo or repo,
        "producer": ds.producer(), "hasher": ds.hasher,
        # The store's name, and the stores whose records the site shows beside its own, as read.
        "storeName": store.name if store is not None else None,
        "imports": [{"repo": i["repo"], "name": i["name"], "commit": i["commit"], "records": i["records"]}
                    for i in imported.read] if imported else [],
        # Where each reviewed upstream declaration stands under every policy (one letter each), for
        # the lists of what a declaration rests on: the reviews of what the library builds on.
        "upstreamStates": {n: states(n) for n in reviews if n in ds.by_name and not ds.by_name[n].is_project},
        "scope": {"mode": mode, "seeds": opt.only if opt.only else (cl.names if mode == "claims" else []),
                  "modules": opt.modules, "inModules": in_modules,
                  "size": len(scope) - len(proof_only), "library": len(project), "pulled": len(pulled),
                  "proofOnly": len(proof_only)},
        "counts": counts,
        # The dependency graph's second view, when the site has it: `term` edges between its
        # declarations, and how many leave it (to deprecated declarations, on a site of the whole
        # library); the declarations on the site only because proofs use them.
        "fullGraph": ({"outside": sum(1 for d in scope for t in term.get(d.id, ())
                                      if by_id[t].is_project and t not in scope_set)}
                      if full_graph else None),
        "proofOnly": sorted(proof_only),
        # The unaudited upstream declarations of data/upstream.json, how many, loaded with the first
        # declaration graph that draws them; the notion the dataset followed past the project
        # (`upstreamClosure`), without which a band is what the project names from that package; and
        # how many shards their pages are in (data/u/<k>.json, by the hash of their name).
        "upstreamGraph": {"nodes": len(up_nodes), "follow": ds.meta.get("upstreamClosure", {}).get("follow"),
                          "shards": up_shards},
        "chapters": chapter_list, "modules": modules_json,
        "packages": pkg_list, "trust": sorted(trusted - {"lean4"}), "trustGiven": sorted(opt.trust),
        "claims": {"claims": [c.as_json() for c in cl.claims], "scope": cl.scope, "sources": cl.sources,
                   "project": cl.project, "warnings": cl.warnings},
        "readme": {"name": readme[0], "text": readme[1]} if readme else None,
        "changes": changes.summary if changes else None,
        # Every definition's pins in short, and the proposed tests still open.
        "pins": {d.name: pins.summary(d.name) for d in scope if not d.is_prop},
        # Each characterized definition of the site, with its complete characterizations, which the
        # dependency graph can take it through instead of its construction (see characterizations_of).
        "characterizations": characterizations_of(ds, pins.chars, by_name_scope, scope_set, meaning),
        # How the well-definedness facet was made (its dischargers, their budget), and per
        # declaration of the site what its statement leaves unshown, for the lists.
        "wellDefined": ({"meta": analysis.well_definedness_meta(ds),
                         "left": {d.name: len(well_defined[d.name]["left"]) for d in scope
                                  if d.name in well_defined and well_defined[d.name]["left"]}}
                        if well_defined else None),
        "wanted": [[d.name, p] for d in scope if not d.is_prop for p in pins.of(d.name) if p["source"] == "wanted"],
        # The evidence store's issue forms, when the site has a store (evidence-store's names).
        "forms": {kind: form["file"] for kind, form in STORE_FORMS.items()} if store is not None else None,
        "evidence": {"records": sum(len(v) for v in reviews.values())} if reviews else None,
        # Community reviews: per claim, its coverage under each policy; per policy, what to review next.
        "community": {
            "records": sum(len(v) for v in threads.values()),
            # reviews carried to this version by a bridge: the policy panel offers to leave them out
            "carried": sum(1 for rows in ev.by_decl.values() for _, s in rows if s.carry is not None),
            "claims": {c: [{"covered": cov.is_covered, "members": len(cov.members), "reviewed": len(cov.covered),
                            "problems": len(cov.with_problems)} for cov in (coverage_of(ev, c, p) for p in POLICIES)]
                       for c in cl.names},
            "queue": [[[d.name, w] for d, w in queue_of(ev, cl.names, p, limit=40)] if cl.names else [] for p in POLICIES],
        } if ev else None,
        # The rubrics records name axes of, by name, and the one the store's forms ask for.
        "rubrics": {n: r.to_json() for n, r in rb.known(rubric).items()}, "rubric": rubric.name,
        # How the store's forms name their options, for prefilling them (evidence-store's).
        "formOptions": {"categories": dict(form_categories(rubric)), "involvement": dict(FORM_INVOLVEMENT)},
        "kernel": {n: kernel_summary(ds, n, [d.name for d in scope]).as_json() for n in kernel_rows},
        "ledger": {"builds": led["builds"]} if led["builds"] else None,
        "tipShards": tip_shards,
    }

    # --- write -------------------------------------------------------------------------------------
    out = opt.out
    if out.exists():
        shutil.rmtree(out)
    (out / "data" / "m").mkdir(parents=True)
    shutil.copytree(STATIC, out / "assets", ignore=shutil.ignore_patterns("index.html"))
    (out / "index.html").write_text(versioned_page(STATIC / "index.html"), encoding="utf-8")
    compact = {"ensure_ascii": False, "separators": (",", ":")}
    (out / "data" / "site.json").write_text(json.dumps(site, **compact), encoding="utf-8")
    if ev:
        # Every record of the community's reviews, for the Community page (activity, reviewers).
        records = sorted((r for rs in threads.values() for r in rs), key=lambda r: r["at"], reverse=True)
        (out / "data" / "evidence.json").write_text(json.dumps({"records": records, "maintainers": store.config.get(
            "maintainers", []) if store is not None else []}, **compact), encoding="utf-8")
    (out / "data" / "decls.json").write_text(json.dumps(rows, **compact), encoding="utf-8")
    graph = {str(d.id): [t for t in meaning.get(d.id, ()) if t in scope_set] for d in scope}
    (out / "data" / "graph.json").write_text(json.dumps(graph, **compact), encoding="utf-8")
    if full_graph:
        full = {str(d.id): [t for t in term.get(d.id, ()) if t in scope_set and t != d.id] for d in scope}
        (out / "data" / "graph-full.json").write_text(json.dumps(full, **compact), encoding="utf-8")
    upstream = {"nodes": {str(t): [by_id[t].name, by_id[t].package, upstream_kind(by_id[t])] for t in sorted(up_nodes)},
                "edges": {str(s): ts for s, ts in sorted(up_edges.items())}}
    (out / "data" / "upstream.json").write_text(json.dumps(upstream, **compact), encoding="utf-8")
    for i, entries in shards.items():
        (out / "data" / "m" / f"{i}.json").write_text(json.dumps(entries, **compact), encoding="utf-8")
    if up_pages:
        (out / "data" / "u").mkdir()
        by_up_shard: dict[int, dict] = defaultdict(dict)
        for n, page in up_pages.items():
            by_up_shard[shard_of(n, up_shards)][n] = page
        for k in range(up_shards):
            (out / "data" / "u" / f"{k}.json").write_text(json.dumps(by_up_shard.get(k, {}), **compact), encoding="utf-8")
    (out / "data" / "tips").mkdir()
    by_shard: dict[int, dict] = defaultdict(dict)
    for n, t in tips.items():
        by_shard[shard_of(n, tip_shards)][n] = t
    for k in range(tip_shards):
        (out / "data" / "tips" / f"{k}.json").write_text(json.dumps(by_shard.get(k, {}), **compact), encoding="utf-8")
    return {"decls": len(scope), "modules": len(module_names), "claims": len(cl.claims),
            "proofOnly": len(proof_only), "fullGraph": full_graph, "warnings": cl.warnings}


def source_url(origin: tuple[str, str], srow: dict) -> str:
    """A declaration's lines in its repository, at the commit of the dataset (``origin``: owner/name and
    commit), when both are known."""
    repo, commit = origin
    if not (repo and commit):
        return ""
    return f"https://github.com/{repo}/blob/{commit}/{srow['path']}#L{srow['start'][0]}-L{srow['end'][0]}"


def characterizations_of(ds: Dataset, chars: dict, by_name: dict, scope: set, meaning: dict) -> dict:
    """Each characterized definition in scope (by id), with each complete characterization: its
    uniqueness theorem, the structure it characterizes the definition with (the definition's own
    instances the theorem's statement uses: `Real.instMul`, `Real.instLE`…), the relation, and where it
    holds (its assumptions, variables, and the arguments it fixes)."""
    try:
        statement = ds.edges("statement")
    except KeyError:
        statement = {}
    out: dict[str, list] = {}
    for target, cs in chars.items():
        d = by_name.get(target)
        if d is None:
            continue
        entries = []
        for c in cs:
            if not c["complete"]:
                continue
            for u in c["uniqueness"]:
                thm = by_name.get(u["decl"])
                if thm is None:
                    continue
                structure = sorted(x for x in meaning.get(thm.id, ()) if x in scope and x != d.id
                                   and ds.decls[x].kind == "instance" and d.id in statement.get(x, ()))
                entries.append({"thm": thm.id, "structure": structure, "relation": u["relation"],
                                "context": c.get("context", []), "variables": c.get("variables", []),
                                "specialized": c.get("specialized", []), "assuming": c.get("assuming", [])})
        if entries:
            out[str(d.id)] = entries
    return out


def file_dates(root: Path | None, paths: set[str]) -> dict[str, dict]:
    """When each source file was last edited: its last commit in the checkout's git history.

    One pass over the history, newest first, keeping the first commit that names each file, and
    stopping once every file has one. Asking git file by file took over an hour on Mathlib."""
    out: dict[str, dict] = {}
    if not root or not (Path(root) / ".git").exists() or not paths:
        return out
    try:
        # The history names files from the repository's top; `paths` are relative to `root`.
        prefix = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-prefix"],
                                capture_output=True, text=True, timeout=30).stdout.strip()
        proc = subprocess.Popen(["git", "-C", str(root), "-c", "core.quotePath=false", "log",
                                 "--format=%x00%H %cs", "--name-only", "--no-renames"],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return out
    want = {prefix + p: p for p in paths}
    commit = date = ""
    try:
        for line in proc.stdout:
            line = line.rstrip("\n")
            if line.startswith("\x00"):
                commit, _, date = line[1:].partition(" ")
            elif line in want and want[line] not in out:
                out[want[line]] = {"commit": commit, "date": date}
                if len(out) == len(want):
                    break
    finally:
        proc.kill()
        proc.wait()
    return out


def load_evidence(path: Path | None, ds: Dataset, base: Dataset | None, store: Store | None = None,
                  imported: Imported | None = None) -> Evidence | None:
    """Published evidence (S3), as evidence-core resolves it against this dataset, with the records
    of the stores the store imports when ``imported`` has them; None without any."""
    if imported is not None:
        return Evidence.resolve(imported.records, ds, {base.commit: base} if base else None, sources=imported.sources)
    if store is not None:
        records = store.records
    elif path and Path(path).is_file():
        records = evrec.load(path)
    else:
        return None
    return Evidence.resolve(records, ds, {base.commit: base} if base else None)
