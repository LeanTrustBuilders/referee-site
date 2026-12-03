"""The library site (referee-site library), on the extractor's fixture (tests/vectors): a topics file,
Literature Links annotations, papers and plans over the site `build` writes."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from evidence_core.store import Store, default_config

from referee_site.library import LibraryOptions, build_library, item_words, title_and_summary

V = Path(__file__).parent / "vectors"

SITE = """
title = "The fixture"
brand = "Fixture"
topics = "topics.toml"
[[section]]
id = "main"
title = "Main"
[[library]]
name = "Fix"
package = "Fixture"
repo = "test/fixture"
store = "test/fixture-evidence"
kind = "ai"
process = "Written by a test"
[contribute]
worker = ["run it"]
"""

SHARED = """
[[library]]
name = "Core"
package = "Core"
repo = "test/core"
store = "test/core-evidence"
[[library]]
name = "Stat"
package = "Stat"
repo = "test/stat"
store = "test/core-evidence"
"""

TOPICS = """
[[topic]]
id = "all"
title = "Everything"
section = "main"
roadmap = "Plan"
folders = { Fix = ["Basic", "Notation"] }
[[topic]]
id = "uses"
title = "Uses"
parent = "all"
folders = { Fix = ["Uses"] }
"""

ANNOTATION = {"subject": [{"type": "html", "uri": "https://example.org/W", "location": {"label": "Theorem 2"},
                           "citation": {"id": "W", "title": "The work", "author": [{"family": "Doe"}]}}],
              "object": [{"type": "lean", "location": {"declaration": "Fixture.double_zero", "module": "Fixture.Basic"}}],
              "kind": "theorem", "id": "W:Theorem 2", "extensions": {"org.example": {"items": ["Plan 0.1"]}}}


class LibraryTests(unittest.TestCase):
    def test_build(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "site.toml").write_text(SITE, encoding="utf-8")
        (tmp / "topics.toml").write_text(TOPICS, encoding="utf-8")
        (tmp / "lit.jsonl").write_text(json.dumps(ANNOTATION) + "\n", encoding="utf-8")
        (tmp / "papers.json").write_text(json.dumps([{"library": "P", "title": "A paper",
                                                      "items": [{"id": "R1", "tag": "exists", "link": "`Fixture.double`"}]}]))
        (tmp / "plans.json").write_text(json.dumps([{"id": "Plan", "title": "The plan", "scope": "What to do.",
                                                     "layers": [{"n": 0, "title": "First", "items": [{"id": "Plan 0.1", "title": "Doubling", "text": ""}]}]}]))
        r = build_library(LibraryOptions(config=tmp / "site.toml", dataset=V / "fixture-b", out=tmp / "out",
                                         source=V / "source-b", literature=tmp / "lit.jsonl", papers=tmp / "papers.json",
                                         plans=tmp / "plans.json"))
        self.assertEqual((r["topics"], r["works"], r["papers"], r["roadmaps"]), (2, 1, 1, 1))
        data = tmp / "out" / "data"
        lib = json.loads((data / "library.json").read_text())
        self.assertEqual(lib["libraries"][0]["kind"], "ai")
        self.assertEqual(lib["libraries"][0]["commit"], "B")
        t, u = lib["topics"]
        self.assertTrue(t["modules"])
        # The library names a claim (an `@[claim]`): a topic's main results are its claims, and only them.
        self.assertTrue(lib["claimed"])
        self.assertEqual((t["results"], u["results"]), (["Fixture.triple_pos"], []))
        # Its key notions are then the definitions its claims are stated with.
        self.assertEqual((t["notions"], t["stated"], u["stated"]), (["Fixture.triple"], True, False))
        # A topic counts its subtopics' files too.
        self.assertEqual(t["files"]["Fix"], len(t["modules"]) + len(u["modules"]))
        self.assertEqual(u["files"]["Fix"], len(u["modules"]))
        self.assertEqual(lib["works"][0]["results"][0]["decls"], ["Fixture.double_zero"])
        self.assertEqual(lib["roadmaps"][0]["layers"][0]["items"][0]["decls"], ["Fixture.double_zero"])
        ld = json.loads((data / "library-decls.json").read_text())
        self.assertEqual(ld["Fixture.double_zero"]["lit"], [["W", "Theorem 2"]])
        self.assertEqual(ld["Fixture.double_zero"]["items"], ["Plan 0.1"])
        self.assertEqual(ld["Fixture.double"]["papers"], ["P"])
        search = json.loads((data / "search.json").read_text())
        self.assertIn(["t", "all", "Everything", "everything"], search)
        page = (tmp / "out" / "index.html").read_text()
        self.assertIn("assets/library.js", page)
        self.assertTrue((tmp / "out" / "assets" / "library.css").exists())

    def test_shared_store(self):
        # A library reviewed in another's store is reviewed at that one's commit.
        tmp = Path(tempfile.mkdtemp())
        (tmp / "site.toml").write_text(SITE.replace('topics = "topics.toml"\n', "") + SHARED, encoding="utf-8")
        ds = tmp / "dataset"
        shutil.copytree(V / "fixture-b", ds)
        meta = json.loads((ds / "meta.json").read_text())
        meta["packages"] += [{"name": "Core", "rev": "C", "modules": 0, "requires": []},
                             {"name": "Stat", "rev": "S", "modules": 0, "requires": []}]
        (ds / "meta.json").write_text(json.dumps(meta))
        build_library(LibraryOptions(config=tmp / "site.toml", dataset=ds, out=tmp / "out", source=V / "source-b"))
        libs = json.loads((tmp / "out" / "data" / "library.json").read_text())["libraries"]
        self.assertEqual([(x["name"], x["commit"], x["reviewCommit"]) for x in libs],
                         [("Fix", "B", "B"), ("Core", "C", "C"), ("Stat", "S", "C")])

    def test_claims_of_imported_stores(self):
        # The claims of a library reviewed in a store the site's store imports are its topics' too; a
        # topic lists them library by library in the site's order, here Core's before Fix's, and a
        # name the dataset does not have is left out. Its key notions are the definitions they are
        # stated with, its own first.
        tmp = Path(tempfile.mkdtemp())
        (tmp / "site.toml").write_text(SITE.replace('[[library]]\nname = "Fix"', SHARED.strip() + '\n[[library]]\nname = "Fix"'),
                                       encoding="utf-8")
        (tmp / "topics.toml").write_text(TOPICS, encoding="utf-8")
        ds = tmp / "dataset"
        shutil.copytree(V / "fixture-b", ds)
        rows = [json.loads(line) for line in (ds / "decls.jsonl").read_text().splitlines()]
        for row in rows:
            if row["name"] == "Fixture.double_zero":
                row["package"] = "Core"
        (ds / "decls.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
        Store.init(tmp / "evidence", {**default_config("test/fixture", "Fixture", "Fixture"),
                                      "imports": [{"repo": "test/core-evidence"}]})
        Store.init(tmp / "cache" / "test" / "core-evidence" / "evidence",
                   {**default_config("test/core", "Core", "Core"),
                    "claims": ["Fixture.isDouble_double", "Fixture.missing", "Fixture.triple_pos", "Fixture.double_zero"]})
        build_library(LibraryOptions(config=tmp / "site.toml", dataset=ds, out=tmp / "out",
                                     source=V / "source-b", evidence=tmp / "evidence", imports=tmp / "cache"))
        t, u = json.loads((tmp / "out" / "data" / "library.json").read_text())["topics"]
        self.assertEqual((t["results"], u["results"]),
                         (["Fixture.double_zero", "Fixture.triple_pos"], ["Fixture.isDouble_double"]))
        self.assertEqual((t["notions"], u["notions"]), (["Fixture.double", "Fixture.triple"], ["Fixture.IsDouble", "Fixture.double"]))
        ld = json.loads((tmp / "out" / "data" / "library-decls.json").read_text())
        self.assertEqual(ld["Fixture.isDouble_double"]["topic"], "uses")

    def test_upstream_pages(self):
        # The upstream declarations a graph draws have pages (`build`'s): here, what each is said to be,
        # and the words a search finds them by.
        from test_site import UpstreamGraphTests, with_packages
        tmp = Path(tempfile.mkdtemp())
        (tmp / "site.toml").write_text(SITE + '[[upstream]]\npackage = "Arith"\nname = "Arithmetic"\nkind = "ai"\n', encoding="utf-8")
        (tmp / "topics.toml").write_text(TOPICS, encoding="utf-8")
        ds = with_packages(V / "fixture-b-closure", tmp / "dataset", UpstreamGraphTests.PACKAGES)
        build_library(LibraryOptions(config=tmp / "site.toml", dataset=ds, out=tmp / "out", source=V / "source-b"))
        data = tmp / "out" / "data"
        self.assertTrue(list((data / "u").glob("*.json")))
        ld = json.loads((data / "library-decls.json").read_text())
        self.assertEqual((ld["Nat.add"]["p"], ld["Nat.add"]["k"]), ("Arith", "def"))
        self.assertTrue(ld["Nat.add"]["s"].startswith("Addition of natural numbers"))
        search = {(r[0], r[1]): r for r in json.loads((data / "search.json").read_text())}
        self.assertIn("addition", search[("d", "Nat.add")][3])
        self.assertNotIn(("d", "instAddNat"), search)     # no docstring: not searched
        self.assertEqual(json.loads((data / "library.json").read_text())["upstream"][0]["name"], "Arithmetic")

    def test_no_claims(self):
        # A site whose libraries name no claims lists what its modules' main sections name.
        tmp = Path(tempfile.mkdtemp())
        (tmp / "site.toml").write_text(SITE, encoding="utf-8")
        (tmp / "topics.toml").write_text(TOPICS, encoding="utf-8")
        ds = tmp / "dataset"
        shutil.copytree(V / "fixture-b", ds)
        (ds / "facets" / "annotation.claim.jsonl").write_text("")
        build_library(LibraryOptions(config=tmp / "site.toml", dataset=ds, out=tmp / "out", source=V / "source-b"))
        lib = json.loads((tmp / "out" / "data" / "library.json").read_text())
        self.assertFalse(lib["claimed"])
        self.assertNotIn("Fixture.triple_pos", lib["topics"][0]["results"])

    def test_words(self):
        self.assertEqual(title_and_summary("**Track-and-Stop** [GK16, Theorem 14]. Let the arms be. More."),
                         ("Track-and-Stop", "Let the arms be."))
        self.assertEqual(title_and_summary("**Gap-free bound**, the analogue of [LS, Theorem 7.2]."),
                         ("Gap-free bound", "The analogue of [LS, Theorem 7.2]."))
        self.assertEqual(item_words("`ucb K c`, `ucb'`: the UCB algorithm."), "The UCB algorithm.")
        self.assertEqual(item_words("In the namespace `Foo`:"), "")


if __name__ == "__main__":
    unittest.main()
