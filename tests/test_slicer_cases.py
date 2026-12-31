"""Exercise the local case protocol without the private source file or a model."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from backend.agent_server import PLAN_TOOL_NAMES
from backend.computer_use import computer_tools
from backend.image_observations import ARTIFACT_KEY, clear_live_frames, project_images
from backend.project_paths import PROJECT_ROOT
from backend.protocol_registry import iter_protocol_entries
from backend.slicer_cases import slicer_case
from backend.tools import build_tools, load_protocol_resource
from scripts.validate_protocol_package import validate_package

ROOT = PROJECT_ROOT / "protocols" / "SLICER_CASES"
CONTENT = ROOT / "code_templates"
BOOK = json.loads((CONTENT / "source-map.json").read_text(encoding="utf-8"))
MODEL = "deepseek-flash"
BASE = "https://api.deepseek.com"


class CaseBookTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(
            os.environ,
            AGENT_ROLE="planner",
            LLM_MODEL=MODEL,
            LLM_BASE_URL=BASE,
            DMRI_VISION_ENABLED="1",
            LLM_IMAGE_INPUT="",
        )
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(clear_live_frames)

    def test_registry_and_all_links(self):
        matches = [
            p for p in iter_protocol_entries() if p.protocol_id == "SLICER_CASES"
        ]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].protocol_type, "workflow")
        self.assertTrue(validate_package(ROOT).valid)
        images = set()
        for path in ROOT.rglob("*.md"):
            body = path.read_text(encoding="utf-8")
            self.assertNotIn("data:image", body)
            self.assertNotIn("![", body)
            for link in re.findall(r"\]\(([^)]+)\)", body):
                if link.startswith("https://"):
                    continue
                target = (path.parent / link).resolve()
                self.assertTrue(
                    target.is_relative_to(ROOT) and target.is_file(), (path, link)
                )
                if target.suffix in (".jpeg", ".png"):
                    images.add(target.stem)
        self.assertEqual(images, set(BOOK["figures"]))
        self.assertEqual(len(images), 30)

    def test_all_sections_and_subsections(self):
        index = slicer_case()
        self.assertEqual(len(BOOK["chapters"]), 4)
        self.assertEqual(len(BOOK["cases"]), 21)
        count = 0
        for code, info in BOOK["cases"].items():
            self.assertIn(info["title"], index)
            page = slicer_case(section=code)
            self.assertIn("# " + code, page)
            self.assertLess(len(page), 3000)
            for row in info["subsections"]:
                key = row["title"].split()[0]
                with self.subTest(key=key):
                    section = slicer_case(section=key)
                    self.assertIn("## " + row["title"], section)
                    self.assertEqual(len(re.findall(r"^## \d", section, re.M)), 1)
                    self.assertIn("复核与停止条件", section)
                    self.assertNotIn("data:image", section)
                    count += 1
        self.assertEqual(count, 88)

    def test_routing_and_relevant_choices(self):
        tasks = {
            "如何安装扩展": "## 1.1.8",
            "如何保存场景": "# 1.3",
            "颅骨剥离": "# 2.2",
            "如何重建颅骨": "# 2.6",
            "把背板去掉": "# 2.5",
            "测量血肿宽度": "# 2.7",
            "从CT重建出颅骨和血肿": "# 从 CT 重建颅骨和血肿",
            "测血肿体积": "# 2.4",
            "从DWI到FA": "# 从扩散序列",
            "计算DTI": "# 3.3",
            "胼胝体纤维追踪": "# 3.7",
            "全脑播种": "# 3.6",
            "成对标志点": "# 4.3",
            "把头摆正": "# 4.4",
            "自动配准": "# 4.2",
            "手工配准": "# 4.1",
            "配准": "# 对齐两幅",
        }
        for query, expected in tasks.items():
            with self.subTest(query=query):
                self.assertIn(expected, slicer_case(query=query))
        text = slicer_case(section="2.4.4,2.6，2.5")
        for word in (
            "KEEP_SELECTED_ISLAND",
            "KEEP_LARGEST_ISLAND",
            "Sphere brush",
            "skull",
        ):
            self.assertIn(word, text)
        self.assertIn("FSLToNrrd", slicer_case(section="3.1.4"))
        self.assertIn("Transform Node", slicer_case(section="4.4.4"))
        self.assertIn("参考网格", slicer_case(section="3.7.4"))

    def test_reference_only_and_disabled_images(self):
        self.assertIn("slicer_case", PLAN_TOOL_NAMES)
        for role in ("main", "planner", "executor"):
            with patch.dict(os.environ, AGENT_ROLE=role):
                self.assertFalse(build_tools()["slicer_case"].dangerous)
        spec = computer_tools()["slicer_case"]
        self.assertFalse(spec.dangerous)
        with (
            patch(
                "backend.computer_use.requests.Session",
                side_effect=AssertionError("scene"),
            ),
            patch.object(Path, "read_bytes", side_effect=AssertionError("pixels")),
        ):
            self.assertIn("2-4-16", spec.tool.invoke({"section": "2.4.4"}))
            hint = load_protocol_resource(
                "SLICER_CASES", "code_templates/figures/2-4-16.png"
            )
            self.assertIn('slicer_case(figure="2-4-16")', hint)
            with patch.dict(os.environ, DMRI_VISION_ENABLED="0"):
                self.assertIn("Islands", slicer_case(section="2.4"))
                self.assertIn("[error]", slicer_case(figure="2-4-16"))
            with patch.dict(os.environ, LLM_MODEL="text-only"):
                self.assertIn("[error]", slicer_case(figure="2-4-16"))
        for args in (
            {"section": "../PROTOCOL.md"},
            {"figure": "2-4-17/../x"},
            {"section": "2.4", "figure": "2-4-17"},
            {"figure": "2-4-99"},
            {"section": "2.4,3.1,4.4,1.1"},
            {"section": "2.4.9"},
        ):
            self.assertTrue(slicer_case(**args).startswith("[error]"))
        with patch.object(Path, "read_bytes", return_value=b"modified"):
            self.assertIn("integrity", slicer_case(figure="2-4-17"))

    def test_all_original_figures_and_single_request_projection(self):
        for number, meta in BOOK["figures"].items():
            with self.subTest(figure=number):
                path = CONTENT / "figures" / (number + meta["ext"])
                self.assertEqual(sha256(path.read_bytes()).hexdigest(), meta["sha256"])
                ref = slicer_case(figure=number)
                self.assertTrue(ref.image["volatile"])
                self.assertNotIn("frame", ref.image["capture"])
                self.assertEqual(ref.image["capture"]["view"], "case-reference")
        ref = slicer_case(figure="2-4-17")
        messages = [
            HumanMessage(content="figure"),
            ToolMessage(
                content=str(ref), tool_call_id="f", artifact={ARTIFACT_KEY: [ref.image]}
            ),
        ]
        self.assertIn("data:image/png", str(project_images(messages, MODEL, BASE)))
        messages.append(AIMessage(content="OK"))
        projected = str(project_images(messages, MODEL, BASE))
        self.assertNotIn("data:image", projected)
        self.assertNotIn("slicer_observe", projected)
