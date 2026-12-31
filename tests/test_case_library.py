"""Library tests without a Slicer process or any installed model."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.case_library import slicer_case_library
from backend.project_paths import PROJECT_ROOT
from backend.request_controls import normalize_protocol_ids
from backend.system_prompt import get_executor_system_prompt, get_main_system_prompt
from backend.tools import build_tools, load_protocol, load_protocol_resource
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib.case_store import CaseStore


def write(folder):
    (folder / "test.nhdr").write_bytes(b"header")
    (folder / "data.raw").write_bytes(b"payload")
    return [dict(id="node", name="47", label="", path="test.nhdr")]


class CaseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = CaseStore(Path(tmp.name) / "cases")

    def test_empty_no_implicit_creation(self):
        self.assertEqual(self.store.history(), [])
        self.assertFalse(self.store.root.exists())
        for value in ("", "  ", "a\nb", "x" * 101):
            with self.assertRaises(ValueError):
                self.store.commit(value, "", None, "items", write)
        self.assertFalse(self.store.root.exists())

    def test_edit_preserves_unrelated_metadata_without_exposing_it(self):
        record = self.store.commit("Extras", "", None, "items", write)
        rev = record["revision"]
        with self.store._connection(write=True) as db:
            data = json.loads(db.execute("SELECT data FROM revisions WHERE id=?", (rev,)).fetchone()[0])
            self.assertEqual(set(data), {"schema", "items", "files"})
            data["extension"] = {"notes": "storage only"}
            db.execute("UPDATE revisions SET data=? WHERE id=?", (json.dumps(data), rev))
        edited = self.store.edit(rev, labels={"node": "CT"})
        self.assertNotIn("extension", edited)
        self.assertEqual(edited["items"][0]["label"], "CT")
        with self.store._connection() as db:
            stored = json.loads(db.execute("SELECT data FROM revisions WHERE id=?", (rev,)).fetchone()[0])
        self.assertEqual(stored["extension"], data["extension"])

    def test_labels_preserve_original_and_separate_revisions(self):
        store = self.store
        a = store.commit("同名", "", None, "items", write)
        b = store.commit("同名", "", None, "items", write)
        c = store.commit("", "", a["case_id"], "items", write)
        self.assertNotEqual(a["case_id"], b["case_id"])
        self.assertEqual([r["version"] for r in store.history(a["case_id"])], [2, 1])
        store.edit(a["revision"], title="修订", note="复核", labels={"node": "测量记录"})
        restored = store.get(a["revision"])
        self.assertEqual(restored["items"][0]["name"], "47")
        self.assertEqual(restored["items"][0]["label"], "测量记录")
        self.assertEqual(store.get(c["revision"])["items"][0]["label"], "")
        self.assertEqual(store.get(c["revision"])["note"], "复核")
        self.assertEqual(store.get(b["revision"])["note"], "")
        self.assertEqual(len(store.history(query="复核")), 2)
        self.assertEqual(restored["files"], a["files"])
        self.assertTrue(store.verify(restored).is_dir())

    def test_failed_write_and_invalid_edit_roll_back(self):
        def fail(folder):
            write(folder)
            raise OSError("disk")

        a = self.store.commit("A", "", None, "items", write)
        with self.assertRaises(OSError):
            self.store.commit("", "", a["case_id"], "items", fail)
        self.assertEqual(len(self.store.history()), 1)
        self.assertFalse(list(self.store.root.glob(".writing-*")))
        with self.assertRaises(ValueError):
            self.store.edit(a["revision"], title="Changed", labels={"unknown": "X"})
        self.assertEqual(self.store.get(a["revision"])["title"], "A")

    def test_integrity_including_companions(self):
        a = self.store.commit("A", "", None, "items", write)
        directory = self.store.verify(a)
        (directory / "data.raw").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.store.verify(a)
        for bad in ("..", "../test", "/tmp", "A" * 32):
            with self.assertRaises(ValueError):
                self.store.get(bad)

    def test_concurrent_append(self):
        initial = self.store.commit("A", "", None, "items", write)
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [
                pool.submit(self.store.commit, "", "", initial["case_id"], "items", write) for _ in range(4)
            ]
            self.assertEqual(sorted(job.result()["version"] for job in jobs), [2, 3, 4, 5])

    def test_one_portable_mrb_and_indexed_preview(self):
        def bundle(folder):
            (folder / "scene.mrb").write_bytes(b"scene payload")
            return [dict(id="node", name="42", label="", _preview=b"image")]

        rec = self.store.commit("A", "", None, "selection", bundle)
        self.assertEqual(list(rec["files"]), ["scene.mrb"])
        self.assertNotIn("_preview", rec["items"][0])
        self.assertEqual(self.store.preview(rec, 0), b"image")
        self.store.edit(rec["revision"], labels={"node": "Label"})
        self.assertEqual(self.store.preview(rec, 0), b"image")
        copy = self.store.root.parent / "test.mrb"
        self.store.export_mrb(rec["revision"], copy)
        self.assertEqual(copy.read_bytes(), b"scene payload")
        with self.assertRaises(FileExistsError):
            self.store.export_mrb(rec["revision"], copy)
        with self.assertRaises(ValueError):
            self.store.export_mrb(rec["revision"], self.store.root / "copy.mrb")
        (self.store.verify(rec) / "scene.mrb").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.store.export_mrb(rec["revision"], copy.with_name("test2.mrb"))

    def test_bundles_reject_partial_and_extra_files(self):
        def extra(folder):
            (folder / "scene.mrb").write_bytes(b"payload")
            return write(folder)

        for kind in ("selection", "scene"):
            for writer in (write, extra):
                with self.assertRaises(ValueError):
                    self.store.commit("A", "", None, kind, writer)
        self.assertEqual(self.store.history(), [])
        self.assertFalse(list(self.store.root.glob(".writing-*")))

    def test_legacy_files_still_readable(self):
        def legacy(folder):
            (folder / "preview-0.png").write_bytes(b"image")
            return write(folder)

        info = self.store.commit("B", "", None, "items", legacy)
        self.assertTrue(self.store.verify(info).is_dir())
        self.assertEqual(self.store.preview(info, 0), b"image")
        with self.assertRaises(ValueError):
            self.store.export_mrb(info["revision"], self.store.root.parent / "test.mrb")

    def test_agent_default_and_selection_are_explicit_on_the_bridge(self):
        with (
            patch("backend.case_library._wrap_python_code_with_capture", side_effect=lambda script: script),
            patch("backend.case_library._execute_python_via_mcp") as send,
        ):
            send.return_value = True, {"ok": True, "result": {"items": []}}, None, None
            slicer_case_library("save", scene="now", title="A")
            self.assertIn('"kind": "scene"', send.call_args.args[0])
            slicer_case_library("save", scene="now", title="B", ids=["CT"])
            self.assertIn('"kind": "selection"', send.call_args.args[0])

    def test_case_skill_is_shipped_and_loaded_for_both_roles(self):
        protocol = "SLICER_CASE_LIBRARY"
        skill = "code_templates/slicer-case-library/SKILL.md"
        text = (PROJECT_ROOT / "protocols" / protocol / skill).read_text(encoding="utf-8")
        body = text.split("\n---\n", 1)[1].strip()
        self.assertEqual(normalize_protocol_ids([protocol.lower()]), [protocol])
        self.assertIn(skill, load_protocol(protocol))
        for role in ("planner", "executor"):
            with patch.dict(os.environ, AGENT_ROLE=role):
                self.assertIn(text, load_protocol_resource(protocol, skill))
                tools = build_tools()
                operations = {key for key in tools if key.startswith("slicer_case_")}
                self.assertEqual(operations, {"slicer_case_save", "slicer_case_load", "slicer_case_library"})
                for name in operations:
                    self.assertTrue(tools[name].dangerous)
                self.assertEqual(
                    set(tools["slicer_case_save"].tool.args),
                    {"scene", "title", "case_id", "ids", "labels", "note"},
                )
                self.assertEqual(set(tools["slicer_case_load"].tool.args), {"revision"})
        for prompt in (
            get_main_system_prompt(),
            get_main_system_prompt("single"),
            get_executor_system_prompt(),
        ):
            self.assertEqual(prompt.count(body), 1)

    def test_dedicated_tools_check_scope_and_return_confirmation(self):
        tools = build_tools()
        save, load = tools["slicer_case_save"].tool, tools["slicer_case_load"].tool
        case, rev = "1" * 32, "2" * 32
        rec = dict(case_id=case, title="Case", revision=rev, version=3, kind="selection")
        items = [
            dict(id="tx", name="T", kind="transform"),
            dict(id="s", kind="seg", name="Result", reference="ct"),
        ]
        with patch("backend.case_library.slicer_case_library") as bridge:
            bridge.return_value = json.dumps(dict(rec, items=items))
            result = json.loads(save.invoke(dict(scene="token", ids=["s"], case_id=case)))
            self.assertEqual(bridge.call_args.args, ("save",))
            self.assertEqual(bridge.call_args.kwargs["kind"], "selection")
            self.assertEqual(result["added_transforms"], ["T"])
            self.assertEqual(result["omitted_references"], ["ct"])
            self.assertEqual(result["format"], "mrb")
            self.assertEqual(result["version"], 3)
            bridge.return_value = json.dumps(dict(rec, kind="scene", items=items))
            save.invoke(dict(scene="token"))
            self.assertEqual(bridge.call_args.kwargs["kind"], "scene")
            self.assertTrue(bridge.call_args.kwargs["title"])
            bridge.return_value = json.dumps(dict(rec, loaded=[{"id": "new_node"}]))
            result = json.loads(load.invoke({"revision": rev}))
            bridge.assert_called_with("load", revision=rev)
            self.assertEqual(result["count"], 1)
            self.assertEqual(result["loaded"][0]["id"], "new_node")
            bridge.return_value = json.dumps(dict(rec, revision=case, loaded=[]))
            with self.assertRaises(RuntimeError):
                load.invoke({"revision": rev})

    def test_wrong_or_empty_selection_cannot_turn_into_a_full_save(self):
        tools = build_tools()
        with patch("backend.case_library._execute_python_via_mcp") as send:
            for options in (
                {"node_ids": ["unrecognized"]},
                {"ids": []},
                {"ids": ["a", "a"]},
                {"ids": [""]},
                {"title": "new", "case_id": "1" * 32},
                {"case_id": ""},
            ):
                with self.assertRaises(ValueError):
                    tools["slicer_case_save"].tool.invoke(dict(scene="token", **options))
            for options in (
                {"revision": "bad"},
                {"revision": "1" * 32, "ids": ["abc"]},
                {"revision": "1" * 32, "path": "/tmp/other.mrb"},
            ):
                with self.assertRaises(ValueError):
                    tools["slicer_case_load"].tool.invoke(options)
            send.assert_not_called()

    def test_agent_contract(self):
        spec = build_tools()["slicer_case_library"]
        self.assertTrue(spec.dangerous)
        with patch("backend.case_library._execute_python_via_mcp") as send:
            for kwargs in (
                {"kind": "items"},
                {"kind": "selection"},
                {"ids": []},
                {"kind": "scene", "ids": []},
                {"kind": "scene", "ids": ["x"]},
                {"kind": "scene", "case_id": "id"},
            ):
                with self.assertRaises(ValueError):
                    slicer_case_library("save", scene="now", title="new", **kwargs)
            with self.assertRaises(ValueError):
                slicer_case_library("load", revision="v", ids=[])
            send.assert_not_called()
            send.return_value = True, {"ok": True, "result": {"items": []}}, None, None
            self.assertEqual(json.loads(spec.tool.invoke({"action": "scene"})), {"items": []})
            send.return_value = False, None, "private path", None
            with self.assertRaisesRegex(RuntimeError, "confirmation"):
                slicer_case_library("list")
