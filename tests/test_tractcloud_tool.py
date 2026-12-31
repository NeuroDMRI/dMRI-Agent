"""Tool lifecycle and trust checks that need neither Slicer nor torch."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import tractcloud_tool as tool
from backend.tools import build_tools

IDS = ("vtkMRMLFiberBundleNode4", "CST", "left", "vtkMRMLLabelMapVolumeNode9")


class TestTool(unittest.TestCase):
    def test_authorization(self):
        for role in ("planner", "executor"):
            with patch.dict(os.environ, AGENT_ROLE=role):
                self.assertTrue(build_tools()["slicer_bundle"].dangerous)

    def test_invalid_requests_never_reach_scene(self):
        with patch.object(tool, "_scene") as call:
            for replacement in [
                (0, "X"),
                (3, "/tmp/mask.nrrd"),
                (1, "AF"),
                (2, "either"),
                (1, "../CST"),
            ]:
                args = list(IDS)
                args[replacement[0]] = replacement[1]
                self.assertFalse(json.loads(tool.slicer_bundle(*args))["ok"])
            call.assert_not_called()

    def test_absent_runtime_refused_before_export(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, SLICERAGENT_TRACTCLOUD_HOME=tmp),
            patch.object(tool, "_scene") as call,
        ):
            result = json.loads(tool.slicer_bundle(*IDS))
            self.assertFalse(result["ok"])
            self.assertIn("not installed", result["error"])
            call.assert_not_called()

    def test_worker_env_has_no_secret_or_user_config(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, LLM_API_KEY="example"),
            patch.object(tool.subprocess, "run") as run,
        ):
            run.return_value.returncode = 0
            work = Path(folder)
            (work / "receipt.json").write_text('{"ok":false}')
            tool._classify(Path("python"), work, "CST", "left")
            env = run.call_args.kwargs["env"]
            self.assertNotIn("LLM_API_KEY", env)
            self.assertNotIn("PYTHONPATH", env)
            self.assertEqual(env["CUDA_VISIBLE_DEVICES"], "")
            self.assertIn("-I", run.call_args.args[0])

    def test_only_consistent_receipts_commit_and_cleanup(self):
        receipt = dict(
            ok=True,
            device="cpu",
            input_lines=850,
            bundle="CST",
            side="left",
            selected_lines=6,
            sides={"left": 6, "right": 9, "uncertain": 1},
            seconds={},
        )
        for override in (
            {"side": "right"},
            {"selected_lines": 0},
            {"device": "cuda"},
            {"input_lines": 90},
            {"ok": False, "error": "No candidates"},
            {},
        ):
            with (
                self.subTest(override=override),
                patch.object(tool, "_runtime"),
                patch.object(tool, "_classify", return_value={**receipt, **override}),
                patch.object(
                    tool,
                    "_scene",
                    side_effect=[
                        {"count": 850},
                        {
                            "node_id": "new",
                            "visible": True,
                            "verified_lines": 6,
                            "points": 122,
                            "readback": {"matches_selected_source_lines": True},
                        },
                    ],
                ) as scene,
            ):
                result = json.loads(tool.slicer_bundle(*IDS))
                self.assertEqual(result["ok"], not override)
                self.assertFalse(Path(scene.call_args_list[0].args[3]).exists())
                self.assertEqual(scene.call_count, 1 if override else 2)
                if not override:
                    self.assertEqual(result["node_id"], "new")
                    self.assertEqual(
                        result["input_check"],
                        tool._input_check(IDS[0], IDS[3], {"count": 850}),
                    )
                    self.assertEqual(
                        json.loads(tool.bundle_for_model(json.dumps(result)))[
                            "input_check"
                        ],
                        result["input_check"],
                    )

    def test_followup_rejects_stale_pair_before_classification(self):
        stamp = {"count": 850, "digest": "current"}
        with (
            patch.dict(os.environ, LOG_SESSION_ID="active"),
            patch.object(tool, "_runtime"),
            patch.object(tool, "_scene", return_value=stamp) as scene,
            patch.object(tool, "_cached_classify") as worker,
        ):
            worker.return_value = {"ok": False, "error": "reached worker"}
            with patch.dict(os.environ, LOG_SESSION_ID="previous"):
                old = tool._input_check(IDS[0], IDS[3], stamp)
            for check in [
                old,
                tool._input_check(IDS[0] + "1", IDS[3], stamp),
                tool._input_check(IDS[0], IDS[3] + "1", stamp),
                tool._input_check(IDS[0], IDS[3], dict(stamp, digest="old")),
            ]:
                result = json.loads(tool.slicer_bundle(*IDS, input_check=check))
                self.assertFalse(result["ok"])
                self.assertIn("changed", result["error"])
            self.assertEqual(
                [c.args[0] for c in scene.call_args_list], ["snapshot"] * 4
            )
            worker.assert_not_called()
            check = tool._input_check(IDS[0], IDS[3], stamp)
            result = json.loads(tool.slicer_bundle(*IDS, input_check=check))
            self.assertEqual(result["error"], "reached worker")
            worker.assert_called_once()

    def test_bad_followup_cannot_trigger_dwi_tracking(self):
        with (
            patch.object(tool, "_scene") as scene,
            patch.object(tool, "_runtime") as runtime,
        ):
            for source, check in [
                ("vtkMRMLDiffusionWeightedVolumeNode1", "a" * 16),
                (IDS[0], "invalid"),
            ]:
                result = json.loads(
                    tool.slicer_bundle(source, "CST", "right", input_check=check)
                )
                self.assertFalse(result["ok"])
            scene.assert_not_called()
            runtime.assert_not_called()

    def test_capture_error_never_counts_as_success(self):
        with patch.object(
            tool,
            "_execute_python_via_mcp",
            return_value=(True, {"ok": False, "error": "stale input"}, "", {}),
        ):
            with self.assertRaisesRegex(RuntimeError, "stale"):
                tool._scene("snapshot", "fake", "mask", "dir")


class TestBundleDiscovery(unittest.TestCase):
    def test_vision_off_excludes_image_qc(self):
        from backend.tools import run_vlm_tract_qc

        with patch("backend.tools.vision_enabled", return_value=False):
            tools = build_tools()
            self.assertIn("slicer_bundle", tools)
            self.assertNotIn("run_vlm_tract_qc", tools)
            self.assertNotIn("view_image", tools)
            self.assertIn("Vision disabled", run_vlm_tract_qc(["test.png"]))
        with patch("backend.tools.vision_enabled", return_value=True):
            self.assertIn("run_vlm_tract_qc", build_tools())

    def test_case_search_distinguishes_manual_from_book(self):
        from backend.slicer_cases import slicer_case

        page = slicer_case(query="皮质脊髓束 重建 CST")
        self.assertIn("SLICER_MANUAL", page)
        self.assertIn("slicer_bundle", page)
        self.assertNotIn("slicer_bundle", slicer_case(query="zznonexistent12345"))

    def test_dwi_counts_in_one_names_call(self):
        from backend import slicer_tools as scene

        cls = "vtkMRMLDiffusionWeightedVolumeNode"
        record = {
            "Name": "DWI",
            "Components": 43,
            "GradientCount": 43,
            "BaselineCountBelow100": 1,
            "DiffusionBValueRange": [999.98, 1000],
            "PatientID": "omit",
        }

        def fetch(endpoint, params):
            if params["class"] != cls:
                return "", []
            if endpoint == "/mrml/names":
                return "", ["DWI"]
            return "", {cls + "1": record}

        with (
            patch.object(scene, "_ensure_webserver", return_value=(True, "")),
            patch.object(scene, "_fetch_mrml_json", side_effect=fetch),
        ):
            for target in (None, cls):
                data = json.loads(scene.mcp_slicer_list_nodes(class_name=target))
                self.assertEqual(
                    data["dwi_volumes"],
                    [
                        {
                            "id": cls + "1",
                            "name": "DWI",
                            "volumes_total": 43,
                            "baseline_volumes_b_lt_100": 1,
                            "diffusion_weighted_volumes": 42,
                            "diffusion_b_range": [999.98, 1000],
                        }
                    ],
                )
            record["GradientCount"] = 40
            record.pop("BaselineCountBelow100")
            summary = scene._dwi_summary(record)
            self.assertTrue(summary["gradient_count_mismatch"])
            self.assertNotIn("diffusion_weighted_volumes", summary)

    def test_scene_hints_respect_limit_and_duplicate_names(self):
        from backend import slicer_tools as scene

        def fetch(endpoint, params):
            cls = params["class"]
            rows = {
                "vtkMRMLLabelMapVolumeNode": {IDS[3]: {"Name": "mask"}},
                "vtkMRMLFiberBundleNode": {
                    IDS[0]: {"Name": "brain"},
                    "vtkMRMLFiberBundleNode9": {"Name": "brain"},
                    "vtkMRMLFiberBundleNode10": {"Name": "other"},
                },
            }.get(cls, {})
            if endpoint == "/mrml/names":
                return "", [r["Name"] for r in rows.values()]
            self.assertEqual(endpoint, "/mrml/properties")
            return "", rows

        with (
            patch.object(scene, "_ensure_webserver", return_value=(True, "")),
            patch.object(scene, "_fetch_mrml_json", side_effect=fetch),
        ):
            result = json.loads(scene.mcp_slicer_list_nodes(limit=2))
            self.assertEqual(result["nodes"], ["mask", "brain"])
            self.assertEqual(result["labelmaps"], [{"id": IDS[3], "name": "mask"}])
            self.assertEqual(
                [r["id"] for r in result["fiber_bundles"]],
                [IDS[0], "vtkMRMLFiberBundleNode9"],
            )
            self.assertNotIn(
                "fiber_bundles", json.loads(scene.mcp_slicer_list_nodes(limit=1))
            )


class TestDwiPreparation(unittest.TestCase):
    dwi = "vtkMRMLDiffusionWeightedVolumeNode2"

    def test_ambiguous_inputs_never_prepare(self):
        with (
            patch.object(tool, "_scene") as scene,
            patch.object(tool, "_runtime") as runtime,
        ):
            result = json.loads(tool.slicer_bundle(self.dwi, "CST", "left", IDS[3]))
            self.assertFalse(result["ok"])
            self.assertFalse(
                json.loads(tool.slicer_bundle(self.dwi, "undefined", "both"))["ok"]
            )
            runtime.assert_not_called()
            scene.assert_not_called()

    def test_missing_runtime_cannot_trigger_tracking(self):
        with (
            patch.object(tool, "_runtime", side_effect=ValueError("missing")),
            patch.object(tool, "_scene") as scene,
        ):
            self.assertFalse(
                json.loads(tool.slicer_bundle(self.dwi, "CST", "left"))["ok"]
            )
            scene.assert_not_called()

    def test_reuses_generated_ids_and_reports_preparation_on_failure(self):
        prep = dict(dwi_id=self.dwi, source_id=IDS[0], reference_id=IDS[3], seconds={})
        for ok in (True, False):
            with (
                patch.object(tool, "_runtime"),
                patch.object(tool, "_scene", return_value=prep) as scene,
                patch.object(tool, "_extract") as extract,
            ):
                if ok:
                    extract.return_value = {"ok": True, "seconds": {"total": 0.1}}
                else:
                    extract.side_effect = ValueError("Ambiguous midline")
                result = json.loads(tool.slicer_bundle(self.dwi, "CST", "left"))
                scene.assert_called_once_with("prepare_dwi", self.dwi)
                extract.assert_called_once_with(*IDS)
                self.assertEqual(result["ok"], ok)
                self.assertEqual(result["preparation"], prep)
                self.assertIn("dwi_preparation", result["seconds"])


class TestClassCache(unittest.TestCase):
    def test_scoped_by_session_geometry_and_reference(self):
        seen = []
        stamp = {"count": 3, "digest": "one", "world": [0], "reference": "mask1"}

        def classify(_python, work, bundle, side):
            path = work / "labels.bin"
            cached = path.is_file()
            seen.append(cached)
            if cached:
                self.assertEqual(path.read_bytes(), b"\x00\x03\x06")
            else:
                path.write_bytes(b"\x00\x03\x06")
            return {
                "device": "cpu",
                "input_lines": 3,
                "ok": True,
                "classification_cached": cached,
            }

        with (
            patch.object(tool, "_last_labels", None),
            patch.object(tool, "_classify", side_effect=classify),
        ):
            for session, attrs, bundle, side in (
                ("a", stamp, "CST", "left"),
                ("a", stamp, "CST", "right"),
                ("a", stamp, "AF", "both"),
                ("b", stamp, "CST", "left"),
                ("b", {**stamp, "reference": "mask2"}, "CST", "left"),
                ("b", stamp, "CST", "left"),
                ("b", {**stamp, "world": [1]}, "CST", "left"),
                ("b", {**stamp, "world": [1], "digest": "edit"}, "CST", "left"),
            ):
                with (
                    tempfile.TemporaryDirectory() as work,
                    patch.dict(os.environ, LOG_SESSION_ID=session),
                ):
                    tool._cached_classify(
                        Path("python"), Path(work), bundle, side, attrs
                    )
        self.assertEqual(seen, [False, True, True, False, False, False, False, False])
