"""Test the shared built-in manual without a Slicer process or provider."""

import os
import re
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from backend.agent_server import PLAN_TOOL_NAMES
from backend.computer_use import computer_tools
from backend.image_observations import ARTIFACT_KEY, clear_live_frames, project_images
from backend.project_paths import PROJECT_ROOT
from backend.protocol_registry import iter_protocol_entries
from backend.slicer_manual import slicer_manual
from backend.tools import build_tools, load_protocol, load_protocol_resource

ROOT = PROJECT_ROOT / "protocols" / "SLICER_MANUAL"
MODEL = "deepseek-flash"
BASE = "https://api.deepseek.com"


class ManualTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            DMRI_VISION_ENABLED="1",
            LLM_MODEL=MODEL,
            LLM_BASE_URL=BASE,
            LLM_IMAGE_INPUT="",
            AGENT_ROLE="planner",
        )
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(clear_live_frames)

    def test_single_index_and_all_local_links(self):
        manual = [
            p for p in iter_protocol_entries() if p.protocol_id == "SLICER_MANUAL"
        ]
        self.assertEqual(len(manual), 1)
        self.assertEqual(manual[0].protocol_type, "supplement")
        index = load_protocol("SLICER_MANUAL")
        modules = re.findall(
            r"^- \[(\w+)\]\(code_templates/modules/\1\.md\)", index, re.M
        )
        self.assertEqual(len(modules), 39)
        self.assertEqual(len(set(modules)), len(modules))
        overview = slicer_manual()
        for name in modules:
            with self.subTest(module=name):
                self.assertIn(name, overview)
                text = slicer_manual(module=name)
                self.assertIn(f"## {name} ·", text)
                self.assertIn("受限图形模式", text)
                self.assertNotIn("<!--", text)
                self.assertNotIn("data:image", text)
                self.assertLess(len(text), 1800)
        for path in ROOT.rglob("*.md"):
            for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
                if link.startswith(("http:", "https:", "#")):
                    continue
                target = (path.parent / link.split("#")[0]).resolve()
                self.assertTrue(
                    target.is_relative_to(ROOT) and target.is_file(), (path, link)
                )

    def test_search_for_a_task_or_an_icon(self):
        cases = {
            "保留我点中的那一块": "SegmentEditor / Islands",
            "我画了几层，补齐中间": "SegmentEditor / Fill between slices",
            "灰度接近，阈值分不开": "SegmentEditor / Grow from seeds",
            "求两个分段的交集": "SegmentEditor / Logical operators",
            "右边第二排的铅笔": "SegmentEditor / Draw",
            "红色剪刀": "SegmentEditor / Scissors",
            "KEEP_SELECTED_ISLAND": "SegmentEditor / Islands",
            "只看骨头": "VolumeRendering",
            "统计分割体积": "SegmentStatistics",
            "配准后怎么检查对齐": "CheckerBoardFilter",
            "重采样到参考": "ResampleScalarVectorDWIVolume",
            "调整窗宽窗位": "Volumes",
            "多体并排比较": "CompareVolumes",
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                result = slicer_manual(query=query)
                self.assertIn(f"## {expected} ·", result)
                self.assertLess(len(result), 1850)
        for expected in ("CropVolume", "VolumeRendering", "Scissors", "DynamicModeler"):
            self.assertIn(expected, slicer_manual(query="裁剪"))

    def test_editor_sections_and_combined_lookups(self):
        path = "code_templates/modules/SegmentEditor.md"
        full = load_protocol_resource("SLICER_MANUAL", path)
        overview = slicer_manual(module="Segment Editor")
        sections = re.findall(r"^## (.+?) · ", full, re.M)
        self.assertEqual(len(sections), 15)
        self.assertIn("Islands", overview)
        self.assertNotIn("KEEP_SELECTED_ISLAND", overview)
        for section in sections:
            text = slicer_manual(module="SegmentEditor", section=section)
            self.assertIn("SegmentEditor / " + section, text)
            self.assertEqual(text.count("## "), 1)
        text = slicer_manual(section="孤岛")
        self.assertIn("KEEP_LARGEST_ISLAND", text)
        self.assertIn("KEEP_SELECTED_ISLAND", text)
        self.assertNotIn("ShellThicknessMm", text)
        self.assertLess(len(text), len(full) // 5)
        three = slicer_manual(module="Markups，Crop Volume,SegmentStatistics")
        self.assertEqual(three.count("## "), 3)

    def test_bundle_task_search_uses_only_relevant_extension_section(self):
        for query, section, expected in (
            ("筛选经过两个 ROI 的纤维束", "BundleSelection", "sa.select_fibers"),
            ("右侧皮质脊髓束", "NamedBundles", "sa.tractography_capabilities"),
            ("CST", "NamedBundles", "TractCloud"),
        ):
            body = slicer_manual(module="tractography", section=section)
            self.assertIn(expected, body)
            self.assertNotIn("<!--", body)
            self.assertIn(body.split("\n", 1)[1], slicer_manual(query=query))

    def test_dti_route_document_names_and_module_ids_are_resolvable(self):
        for module in ("tractography", "modules/tractography", "modules/tractography.md"):
            self.assertIn("TractographyLabelMapSeeding", slicer_manual(module=module))
        self.assertIn("UseIndexSpace", slicer_manual(module="TractographyLabelMapSeeding"))
        self.assertIn("thresholdMask", slicer_manual(module="diffusion", section="DiffusionWeightedVolumeMasking"))
        self.assertIn("SetVisibility2D", slicer_manual(module="Volumes", section="Tensor glyphs"))
        self.assertTrue(slicer_manual(module="../modules/tractography.md").startswith("[error]"))

    def test_paths_and_mode_limits(self):
        for args in [
            {"module": "../PROTOCOL"},
            {"module": "Data,Markups,Volumes,DICOM"},
            {"section": "../figures/tools.png"},
            {"query": "a" * 257},
            {"figure": "../tools"},
            {"figure": "tools", "query": "test"},
        ]:
            self.assertTrue(slicer_manual(**args).startswith("[error]"), args)
        self.assertIn("slicer_manual", PLAN_TOOL_NAMES)
        for role in ("planner", "main", "executor"):
            with patch.dict(os.environ, AGENT_ROLE=role, DMRI_VISION_ENABLED="0"):
                self.assertFalse(build_tools()["slicer_manual"].dangerous)
        restricted = computer_tools()
        self.assertNotIn("load_protocol_resource", restricted)
        self.assertNotIn("mcp_slicer_execute_python_code", restricted)
        with patch(
            "backend.computer_use.requests.Session",
            side_effect=AssertionError("scene access"),
        ):
            text = restricted["slicer_manual"].tool.invoke({"section": "Islands"})
            self.assertIn("KEEP_SELECTED_ISLAND", text)

    def test_text_never_loads_figures_and_vision_settings_apply(self):
        with patch(
            "pathlib.Path.read_bytes", side_effect=AssertionError("unexpected pixels")
        ):
            self.assertIn("Islands", slicer_manual(module="SegmentEditor"))
            hint = load_protocol_resource(
                "SLICER_MANUAL", "code_templates/figures/islands.png"
            )
            self.assertIn('slicer_manual(figure="islands")', hint)
            with patch.dict(os.environ, DMRI_VISION_ENABLED="0"):
                self.assertIn("Islands", slicer_manual(query="孤岛"))
                self.assertIn("[error]", slicer_manual(figure="tools"))
            with patch.dict(os.environ, LLM_MODEL="text-only"):
                self.assertIn("[error]", slicer_manual(figure="tools"))
        with patch("pathlib.Path.read_bytes", return_value=b"changed"):
            self.assertIn("integrity", slicer_manual(figure="tools"))

    def test_requested_illustration_only_once_and_no_live_frame(self):
        for name in ("tools", "threshold", "islands", "scissors"):
            ref = slicer_manual(figure=name)
            self.assertTrue(ref.image["volatile"])
            self.assertNotIn("frame", ref.image["capture"])
            self.assertEqual(ref.image["capture"]["view"], "manual-reference")
        history = [
            HumanMessage(content="Show scissors"),
            ToolMessage(
                content=str(ref), tool_call_id="t", artifact={ARTIFACT_KEY: [ref.image]}
            ),
        ]
        self.assertIn("data:image/png", str(project_images(history, MODEL, BASE)))
        history.append(AIMessage(content="OK"))
        projected = str(project_images(history, MODEL, BASE))
        self.assertNotIn("data:image", projected)
        self.assertNotIn("slicer_observe", projected)
