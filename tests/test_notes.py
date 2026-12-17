"""Notes and to-do lists synced between the laptop and the phone. Nothing may ever be lost."""
import os
import tempfile
import time
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "daemon"))

import penger_notes as notes


def phone(id_, title, body, kind="note", changed=False, deleted=False):
    return {"id": id_, "title": title, "kind": kind, "body": body, "changed": changed, "deleted": deleted}


class StoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name) / "notes"
        self.store = notes.NoteStore(self.dir)

    def tearDown(self):
        self._tmp.cleanup()

    def by_title(self, result):
        return {n["title"]: n for n in result}


class TestStore(StoreCase):
    def test_saved_notes_are_markdown_files(self):
        nid = self.store.save(None, "Groceries", "todo", "- [ ] milk\n- [x] eggs\n")
        self.assertEqual((self.dir / "Groceries.md").read_text(), "- [ ] milk\n- [x] eggs\n")
        listed = self.store.list()
        self.assertEqual([(n["id"], n["title"], n["kind"]) for n in listed], [(nid, "Groceries", "todo")])

    def test_files_made_in_any_editor_are_picked_up(self):
        self.dir.mkdir(parents=True)
        (self.dir / "Ideas.md").write_text("a thought")
        (self.dir / "Chores.md").write_text("- [ ] dishes\n- [ ] bins\n")
        kinds = {n["title"]: n["kind"] for n in self.store.list()}
        self.assertEqual(kinds, {"Ideas": "note", "Chores": "todo"})

    def test_rename_moves_the_file_and_keeps_the_id(self):
        nid = self.store.save(None, "Draft", "note", "x")
        self.store.save(nid, "Final", "note", "x")
        self.assertFalse((self.dir / "Draft.md").exists())
        self.assertTrue((self.dir / "Final.md").exists())
        self.assertEqual(self.store.list()[0]["id"], nid)

    def test_titles_are_safe_file_names(self):
        self.store.save(None, "../../etc/passwd", "note", "x")
        self.store.save(None, "", "note", "y")
        names = {p.name for p in self.dir.iterdir() if not p.name.startswith(".")}
        self.assertEqual(names, {"etc passwd.md", "Untitled.md"})

    def test_same_title_gets_a_distinct_file(self):
        self.store.save(None, "Plan", "note", "one")
        self.store.save(None, "Plan", "note", "two")
        self.assertEqual(sorted(n["title"] for n in self.store.list()), ["Plan", "Plan (2)"])


class TestSync(StoreCase):
    def test_first_sync_exchanges_everything(self):
        self.store.save(None, "Laptop note", "note", "from laptop")
        result = self.store.sync([phone("phone-1", "Phone note", "from phone", changed=True)])
        self.assertEqual(sorted(n["title"] for n in result), ["Laptop note", "Phone note"])
        self.assertEqual((self.dir / "Phone note.md").read_text(), "from phone")

    def test_edit_on_one_side_wins_when_the_other_is_unchanged(self):
        nid = self.store.save(None, "List", "todo", "- [ ] a\n")
        self.store.sync([])  # phone now has it, both in step
        result = self.store.sync([phone(nid, "List", "- [x] a\n", kind="todo", changed=True)])
        self.assertEqual(self.by_title(result)["List"]["body"], "- [x] a\n")
        self.assertEqual((self.dir / "List.md").read_text(), "- [x] a\n")

        self.store.save(nid, "List", "todo", "- [x] a\n- [ ] b\n")  # now the laptop edits
        result = self.store.sync([phone(nid, "List", "- [x] a\n", kind="todo")])
        self.assertEqual(self.by_title(result)["List"]["body"], "- [x] a\n- [ ] b\n")

    def test_both_edited_keeps_both(self):
        nid = self.store.save(None, "Trip", "note", "v1")
        self.store.sync([])
        self.store.save(nid, "Trip", "note", "laptop edit")
        result = self.store.sync([phone(nid, "Trip", "phone edit", changed=True)])
        bodies = sorted(n["body"] for n in result)
        self.assertEqual(bodies, ["laptop edit", "phone edit"])
        titles = sorted(n["title"] for n in result)
        self.assertEqual(titles[0], "Trip")
        self.assertTrue(titles[1].startswith("Trip (conflict from phone"))
        self.assertEqual(len({n["id"] for n in result}), 2)
        self.assertEqual(len(list(self.dir.glob("*.md"))), 2)

    def test_both_made_the_same_edit_is_not_a_conflict(self):
        nid = self.store.save(None, "Same", "note", "v1")
        self.store.sync([])
        self.store.save(nid, "Same", "note", "v2")
        result = self.store.sync([phone(nid, "Same", "v2", changed=True)])
        self.assertEqual([n["body"] for n in result], ["v2"])

    def test_deleted_on_phone_deletes_here_unless_edited_here(self):
        a = self.store.save(None, "A", "note", "a")
        b = self.store.save(None, "B", "note", "b")
        self.store.sync([])
        self.store.save(b, "B", "note", "b edited on laptop")
        result = self.store.sync([phone(a, "A", "a", deleted=True), phone(b, "B", "b", deleted=True)])
        self.assertEqual([n["title"] for n in result], ["B"])  # the edit survives the delete
        self.assertFalse((self.dir / "A.md").exists())

    def test_deleted_here_deletes_on_phone_unless_edited_there(self):
        a = self.store.save(None, "A", "note", "a")
        b = self.store.save(None, "B", "note", "b")
        self.store.sync([])
        self.store.delete(a)
        (self.dir / "B.md").unlink()  # deleted in a file manager: counts too
        result = self.store.sync([phone(a, "A", "a"), phone(b, "B", "b edited on phone", changed=True)])
        self.assertEqual([(n["title"], n["body"]) for n in result], [("B", "b edited on phone")])
        self.assertEqual((self.dir / "B.md").read_text(), "b edited on phone")

    def test_a_reinstalled_phone_gets_everything_back(self):
        self.store.save(None, "Keep", "note", "x")
        self.store.sync([])
        result = self.store.sync([])  # the phone lost its copy
        self.assertEqual([n["title"] for n in result], ["Keep"])

    def test_edits_made_in_an_editor_after_a_sync_count_as_laptop_edits(self):
        nid = self.store.save(None, "Ext", "note", "v1")
        self.store.sync([])
        (self.dir / "Ext.md").write_text("edited in another editor")
        result = self.store.sync([phone(nid, "Ext", "v1")])
        self.assertEqual(result[0]["body"], "edited in another editor")

    def test_bad_input_from_the_phone_is_refused(self):
        for bad in ([{"id": "x"}], [phone("../x", "t", "b", changed=True)],
                    [phone("ok1", "t", "b" * (notes.MAX_BODY + 1), changed=True)],
                    [phone("ok2", "t", "b", kind="script", changed=True)]):
            with self.subTest(bad=str(bad)[:60]), self.assertRaises(ValueError):
                self.store.sync(bad)

    def test_old_tombstones_are_forgotten(self):
        a = self.store.save(None, "A", "note", "a")
        self.store.sync([])
        self.store.delete(a)
        with unittest.mock.patch("time.time", return_value=time.time() + notes.TOMBSTONE_DAYS * 86400 + 60):
            self.store.list()
        index = notes.json.loads((self.dir / notes.INDEX).read_text())
        self.assertEqual(index["tombstones"], {})


class TestChecklist(unittest.TestCase):
    def test_round_trip(self):
        body = "- [ ] milk\n- [x] eggs\n"
        items = notes.parse_checklist(body)
        self.assertEqual(items, [(False, "milk"), (True, "eggs")])
        self.assertEqual(notes.checklist_body(items), body)

    def test_plain_lines_become_open_items(self):
        self.assertEqual(notes.parse_checklist("buy bread\n\n* [X] done\n"), [(False, "buy bread"), (True, "done")])


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
