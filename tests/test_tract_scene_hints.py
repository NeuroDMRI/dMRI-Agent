"""Read-only MRML provenance hints. No Slicer or model is required."""

import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend import slicer_tools as tools
from backend.truncation import TruncationPolicy
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib import scene_server as server

FIBER = "vtkMRMLFiberBundleNode"
LABEL = "vtkMRMLLabelMapVolumeNode"
DWI = "vtkMRMLDiffusionWeightedVolumeNode"


class Node:
    def __init__(self, cls, number, name="Same", **refs):
        self.cls, self.id, self.name = cls, cls + str(number), name
        self.refs = {"SlicerAgent." + key: value for key, value in refs.items()}
        self.attrs = {}

    def GetClassName(self):
        return self.cls

    def GetID(self):
        return self.id

    def GetName(self):
        return self.name

    def IsA(self, cls):
        return self.cls == cls

    def GetNodeReference(self, role):
        return self.refs.get(role)

    def GetNodeReferenceID(self, role):
        ref = self.GetNodeReference(role)
        return ref.id if ref else None

    def GetAttribute(self, key):
        return self.attrs.get(key)

    def GetPolyData(self):
        return SimpleNamespace(GetNumberOfLines=lambda: 456)


class SceneHints(unittest.TestCase):
    def setUp(self):
        self.d1, self.d2 = Node(DWI, 1), Node(DWI, 2)
        self.m1 = Node(LABEL, 3, name="BrainMask", dwi=self.d1)
        self.m2 = Node(LABEL, 4, name="BrainMask", dwi=self.d2)
        self.source = Node(FIBER, 5, dwi=self.d2, brainMask=self.m2)
        self.result = Node(FIBER, 6, source=self.source, brainMask=self.m2)
        self.result.attrs.update(
            {"SlicerAgent.tract": "CST", "SlicerAgent.side": "left"}
        )

    def listing(self, nodes, **kwargs):
        def fetch(endpoint, params):
            selected = [n for n in nodes if n.cls == params["class"]]
            if endpoint == "/mrml/names":
                return "", [n.name for n in selected]
            self.assertEqual(endpoint, "/mrml/properties")
            return "", {
                n.id: {
                    "Name": n.name,
                    "SlicerAgent": {
                        **(server._tract_metadata(n) if n.cls != DWI else {}),
                        "unrelated": "omit",
                    },
                }
                for n in reversed(selected)
            }

        with (
            patch.object(tools, "_ensure_webserver", return_value=(True, "")),
            patch.object(tools, "_fetch_mrml_json", side_effect=fetch),
        ):
            raw = tools.mcp_slicer_list_nodes(**kwargs)
        self.assertNotIn("omit", raw)
        self.assertLessEqual(len(raw.encode()), tools._TRUNCATION_POLICY.byte_budget())
        return json.loads(raw)

    def test_multiple_repeated_names_resolve_by_live_node_ids(self):
        data = self.listing(
            [self.d1, self.d2, self.m1, self.m2, self.source, self.result]
        )
        self.assertTrue(data["duplicate_names"])
        self.assertEqual(len(data["dwi_volumes"]), 2)
        self.assertEqual(
            {r["id"]: r["dwi_id"] for r in data["labelmaps"]},
            {self.m1.id: self.d1.id, self.m2.id: self.d2.id},
        )
        candidate, whole = data["fiber_bundles"]
        self.assertEqual(
            candidate,
            dict(
                name="Same",
                id=self.result.id,
                source_id=self.source.id,
                dwi_id=self.d2.id,
                reference_id=self.m2.id,
                kind="candidate",
                lines=456,
                bundle="CST",
                side="left",
            ),
        )
        self.assertEqual(whole["kind"], "whole_brain")
        self.assertEqual(whole["reference_id"], self.m2.id)
        self.assertEqual(whole["dwi_id"], self.d2.id)

    def test_unlinked_imports_and_legacy_dwi_do_not_invent_mask(self):
        older = Node(FIBER, 9, dwi=self.d1)
        arbitrary = Node(FIBER, 10, name="WholeBrain")
        data = self.listing([older, arbitrary, self.m1, self.m2])
        unknown, whole = data["fiber_bundles"]
        self.assertEqual(unknown["kind"], "unverified")
        self.assertNotIn("dwi_id", unknown)
        self.assertEqual(whole["dwi_id"], self.d1.id)
        self.assertNotIn("reference_id", whole)

    def test_different_dwi_links_flagged_without_assigning_an_input(self):
        node = Node(FIBER, 11, dwi=self.d1, brainMask=self.m2)
        info = server._tract_metadata(node)
        self.assertEqual(info["kind"], "unverified")
        self.assertTrue(info["dwi_conflict"])
        self.assertNotIn("dwi_id", info)

    def test_missing_source_and_wrong_class_are_never_whole_brain_evidence(self):
        self.result.refs.clear()
        info = server._tract_metadata(self.result)
        self.assertEqual(info["kind"], "candidate")
        self.assertNotIn("source_id", info)
        self.assertEqual(
            server._tract_metadata(Node(FIBER, 11, dwi=self.m1))["kind"], "unverified"
        )

    def test_limit_does_not_silently_discard_duplicate_ids(self):
        data = self.listing([self.source, self.result], limit=1)
        self.assertTrue(data["hints_truncated"])
        self.assertEqual(len(data["fiber_bundles"]), 1)
        self.assertEqual(
            self.listing([self.m1, self.m2], class_name=LABEL)["labelmaps"][0][
                "dwi_id"
            ],
            self.d2.id,
        )

    def test_large_listing_preserves_valid_complete_records(self):
        with patch.object(tools, "_TRUNCATION_POLICY", TruncationPolicy("bytes", 1200)):
            data = self.listing(
                [Node(FIBER, i, "全脑" + str(i), dwi=self.d2) for i in range(100)]
            )
        self.assertTrue(data["hints_truncated"])
        self.assertGreater(data["truncated"], 0)
        self.assertTrue(data["fiber_bundles"])
        for hint in data["fiber_bundles"]:
            self.assertIn(hint["name"], data["nodes"])
            self.assertEqual(hint["dwi_id"], self.d2.id)

    def test_real_handler_dispatch_preserves_typed_name_and_default_fields(self):
        node = self.result
        node.name = "001"

        class Handler:
            def __init__(self, **kwargs):
                pass

            def handleRequest(self, method, uri, body):
                return self.nodeProperties(node)

            def nodeProperties(self, node):
                return {"Name": 1, "Other": 42}

        token = "f" * 32
        web = SimpleNamespace(SlicerHTTPServer=lambda **kw: kw["requestHandlers"][0])
        with patch.dict(
            sys.modules,
            WebServer=web,
            WebServerLib=SimpleNamespace(SlicerRequestHandler=Handler),
        ):
            handler = server.SceneServerController._slicer_server_factory(
                2016, server.RevocableSceneAuthorization(token)
            )
            out = handler.handleRequest(
                "GET", f"/slicer/{token}/mrml/properties".encode(), b""
            )
        self.assertEqual(out["Name"], "001")
        self.assertEqual(out["Other"], 42)
        self.assertEqual(out["SlicerAgent"]["source_id"], self.source.id)
        self.assertEqual(out["SlicerAgent"]["dwi_id"], self.d2.id)
