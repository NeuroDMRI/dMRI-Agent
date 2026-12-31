"""Tests for the text-mode CT drafts and their scene ownership contract."""

from contextlib import ExitStack
import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

from backend.case_library import slicer_head_ct
from backend.tools import build_tools
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib import ct_reconstruction as ct
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib.activity_summary import tool_activity, tool_review


SCENE = "a" * 24
SOURCE = "vtkMRMLScalarVolumeNode1"
BOTH = ["skull", "hematoma_candidate"]


class HeadCTTests(unittest.TestCase):
    def test_role_scope_and_approval(self):
        for role in ("planner", "executor"):
            with patch.dict(os.environ, AGENT_ROLE=role):
                tool = build_tools()["slicer_head_ct"]
                self.assertTrue(tool.dangerous)
                with patch("backend.case_library._call_library") as bridge:
                    for invalid in ({"targets": []}, {"targets": ["skull"] * 2},
                                    {"targets": ["tumor"]}, {"scene": "stale"},
                                    {"publish": True}, {"path": "/tmp/test"}):
                        request = dict(scene=SCENE, source_id=SOURCE, targets=BOTH)
                        with self.assertRaises(ValidationError):
                            tool.tool.invoke({**request, **invalid})
                    bridge.assert_not_called()

    def test_bridge_binds_response_to_selected_image_and_targets(self):
        requested = dict(scene=SCENE, source_id=SOURCE, targets=BOTH)
        with patch("backend.case_library._call_library") as bridge:
            for source, targets in [("other", BOTH), (SOURCE, ["skull"])]:
                bridge.return_value = json.dumps(dict(source_id=source, requested=targets))
                with self.assertRaises(RuntimeError):
                    slicer_head_ct(**requested)
            bridge.assert_called_with("ct_reconstruction", requested)

    def test_draft_approval_displays_scope(self):
        args = dict(scene=SCENE, source_id=SOURCE, targets=["skull"])
        review, _ = tool_review("slicer_head_ct", args)
        self.assertIn(SOURCE, review)
        self.assertIn("颅骨", tool_activity("slicer_head_ct", args))
        self.assertNotIn("血肿", review)

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.source = Mock()
        self.source.GetClassName.return_value = "vtkMRMLScalarVolumeNode"
        self.image = dict(id=SOURCE, cls=self.source.GetClassName(), kind="image")
        self.items = [self.image]
        scene = Mock()
        scene.GetNodeByID.return_value = self.source
        stack.enter_context(patch.dict(sys.modules, {
            "slicer": SimpleNamespace(mrmlScene=scene),
            ct.__package__ + ".case_scene": SimpleNamespace(catalog=lambda: dict(scene=SCENE, items=self.items)),
        }))
        self.builder = stack.enter_context(patch.object(ct, "CTDrafts"))
        work = self.builder.return_value
        work.nodes = {}
        work.run.side_effect = self.run_module
        self.focus = True
        self.voxels = 5
        self.reference = SOURCE

    def run_module(self, source, module, target):
        self.assertIs(source, self.source)
        nodes = self.builder.return_value.nodes
        if module == "Volumes":
            return {"focus": "needs_review" if self.focus else "multiple_foci"}
        if module == "SegmentEditor":
            if target == "hematoma_candidate" and not self.focus:
                return dict(created=False, reason="multiple_foci")
            node = Mock()
            node.GetID.return_value = "segment_" + target
            node.GetNodeReferenceID.return_value = self.reference
            nodes[target] = (node, "id", None)
            return dict(verified=True, created=True, voxels=5, surface_cells=12)
        self.assertEqual(module, "SegmentStatistics")
        return dict(verified=True, measurements={t: dict(voxels=self.voxels, mask_ml=0.1) for t in nodes})

    def dispatch(self, targets=BOTH, token=SCENE):
        return ct.dispatch(scene=token, source_id=SOURCE, targets=targets)

    def test_reject_stale_scene_and_labelmap_before_mutation(self):
        self.assertFalse(self.dispatch(token="b" * 24)["complete"])
        self.image.update(cls="vtkMRMLLabelMapVolumeNode", kind="labels")
        self.assertFalse(self.dispatch()["complete"])
        self.builder.assert_not_called()

    def test_existing_draft_prevents_duplicate_or_partial_mutation(self):
        self.items.append(dict(id="old", kind="seg", reference=SOURCE,
                               name="manual edits", detail="Hematoma candidate - review"))
        self.assertEqual(self.dispatch()["existing_id"], "old")
        self.builder.assert_not_called()

    def test_only_requested_structures_with_verified_counts(self):
        for targets in (["skull"], ["hematoma_candidate"], BOTH):
            self.builder.return_value.nodes.clear()
            result = self.dispatch(targets)
            self.assertTrue(result["complete"] and result["review_required"])
            self.assertEqual(list(result["drafts"]), targets)
            self.assertEqual(list(self.builder.return_value.nodes), targets)
            for draft in result["drafts"].values():
                self.assertEqual((draft["surface_cells"], draft["voxels"]), (12, 5))

    def test_ambiguous_candidate_does_not_succeed_as_full_reconstruction(self):
        self.focus = False
        result = self.dispatch()
        self.assertFalse(result["complete"])
        self.assertEqual(result["reason"], "multiple_foci")
        self.assertEqual(list(result["drafts"]), ["skull"])

    def test_discordant_measurements_or_wrong_reference_block_success(self):
        self.voxels = 0
        self.assertFalse(self.dispatch()["complete"])
        self.voxels = 5
        self.reference = "another image"
        self.assertFalse(self.dispatch()["complete"])
