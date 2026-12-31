"""Safety boundaries and deterministic behavior without launching Slicer or an API."""

from collections import deque
import io
import os
import unittest
from unittest.mock import Mock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from PIL import Image

from backend.agent_server import AgentServer
from backend.computer_use import COMPUTER_PROMPT, HYBRID_GUIDE, computer_tools, hybrid_tools, slicer_observe
from backend.image_observations import ARTIFACT_KEY, clear_live_frames, live_frame, project_images
from backend.request_controls import normalize_turn_mode
from backend.service.api import MessageRequest
from backend.system_prompt import get_main_system_prompt, get_executor_system_prompt
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib.ct_reconstruction import is_dual_ct_request
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib import slicer_agent
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib.computer_use import Refused, view_xy
from slicer_extension.DMRIAgentSlicer.DMRIAgentLib.scene_server import (
    AuthenticatedSlicerRequestHandler,
    SceneServerController,
)

MODEL = "deepseek-flash"
BASE = "https://api.deepseek.com"


class ComputerUseTests(unittest.TestCase):
    def test_invalid_python_result_distinguishes_completed_edits_from_errors(self):
        import json
        from backend.slicer_tools import _wrap_python_code_with_capture

        edits = []
        for code, completed, ok in [
            ("edits.append(1); __execResult={(1,2):3}", True, False),
            ("__execResult={'bad':float('nan')}", True, False),
            ("__execResult={'ok':[1,2]}", True, True),
            ("__execResult=object(); raise ValueError('failed')", False, False),
        ]:
            with self.subTest(code=code):
                state = {"edits": edits}
                exec(_wrap_python_code_with_capture(code), state)
                out = state["__execResult"]
                json.dumps(out, allow_nan=False)
                self.assertEqual(out["ok"], ok)
                self.assertEqual(out["code_completed"], completed)
                if completed and not ok:
                    self.assertIn("Do not repeat edits", out["error"])
        self.assertEqual(edits, [1])


    def setUp(self):
        env = patch.dict(
            os.environ,
            {"DMRI_VISION_ENABLED": "1", "LLM_MODEL": MODEL, "LLM_BASE_URL": BASE, "LLM_IMAGE_INPUT": ""},
        )
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(clear_live_frames)

    def test_scene_permission_is_exclusive_and_revocable(self):
        token = "a" * 64
        server = SceneServerController(port=2016, server_factory=Mock(), port_checker=lambda port: True)
        server.start(auth_token=token)
        delegate = Mock()
        handler = AuthenticatedSlicerRequestHandler(server._authorization, delegate)
        url = f"/slicer/{token}/".encode()

        def can(route, body=b"{}", method="POST"):
            return bool(handler.canHandleRequest(method, url + route, body))

        self.assertFalse(can(b"computer"))
        self.assertTrue(can(b"exec"))
        server.set_computer_use(True)
        self.assertTrue(can(b"computer"))
        self.assertFalse(can(b"computer", method="GET"))
        self.assertFalse(can(b"computer", body=b"a" * 4097))
        self.assertFalse(can(b"exec"))
        self.assertFalse(can(b"screenshot", method="GET"))
        self.assertFalse(handler.canHandleRequest("POST", b"/slicer/wrong/computer", b"{}"))
        with self.assertRaises(RuntimeError):
            handler.handleRequest("POST", url + b"exec", b"ignored")
        delegate.handleRequest.assert_not_called()
        with self.assertRaises(RuntimeError):
            slicer_agent.segment_editor("frame")
        server.set_computer_use(True, hybrid=True)
        self.assertTrue(can(b"computer") and can(b"exec"))
        delegate.handleRequest.side_effect = lambda *args: slicer_agent.segment_editor("frame")
        draft = handler.handleRequest("POST", url + b"exec", b"ignored")
        with self.assertRaises(RuntimeError):
            draft.apply()
        server.set_computer_use(True)
        self.assertFalse(can(b"exec"))
        server.set_computer_use(False)
        self.assertFalse(can(b"computer"))
        server.set_computer_use(True)
        server.stop()
        self.assertFalse(can(b"computer"))
        self.assertFalse(can(b"exec"))

    def test_top_left_to_vtk(self):
        self.assertEqual(view_xy([0, 0], 640, 480), (0, 479))
        self.assertEqual(view_xy([999, 999], 640, 480), (639, 0))
        self.assertEqual(view_xy([500, 500], 640, 480), (320, 239))
        for invalid in ([1000, 0], [0, -1], [True, 1], [10.5, 1], [9], None):
            with self.assertRaises(Refused):
                view_xy(invalid, 640, 480)

    def test_image_is_ephemeral_and_never_committed(self):
        with patch("backend.image_observations.image_store", side_effect=AssertionError("disk access")):
            raw = io.BytesIO()
            Image.new("RGB", (4, 3)).save(raw, format="PNG")
            ref = live_frame(raw.getvalue(), {"width": 4, "height": 3, "frame": "one"})
            self.assertNotIn("base64", str(ref))
            history = [
                HumanMessage(content="look"),
                ToolMessage(content=str(ref), tool_call_id="t", artifact={ARTIFACT_KEY: [ref.image]}),
            ]
            self.assertIn("data:image/png", str(project_images(history, MODEL, BASE)))
            self.assertNotIn("data:image/png", str(history))
            clear_live_frames()
            self.assertNotIn("data:image/png", str(project_images(history, MODEL, BASE)))
            with self.assertRaises(ValueError):
                live_frame(raw.getvalue(), {"width": 100, "height": 3})

    def test_revocation_archives_even_current_turn_images(self):
        from backend.image_observations import image_refs

        for revoke in ("revoke_view_sharing", "disable"):
            with self.subTest(revoke=revoke):
                agent = self.agent()
                agent._share_views = True
                agent._session_captures = {"saved": (4, "a" * 64)}
                ref = {"asset_id": "a" * 64, "bytes": 4}
                agent.history = [
                    HumanMessage(content="look"),
                    ToolMessage(content="current image", tool_call_id="t", artifact={ARTIFACT_KEY: [ref]}),
                ]
                with patch("backend.image_observations._image_bytes", return_value=b"test") as read:
                    self.assertIn("data:image/png", str(project_images(agent.history, MODEL, BASE)))
                    read.reset_mock()
                    if revoke == "disable":
                        agent._set_chat_settings({"vision_enabled": False})
                        agent._set_chat_settings({"vision_enabled": True})
                    else:
                        agent._handle_command(revoke)
                    self.assertFalse(agent._share_views)
                    self.assertFalse(agent._session_captures)
                    self.assertEqual(image_refs(agent.history[-1]), [ref])
                    self.assertNotIn("data:image/png", str(project_images(agent.history, MODEL, BASE)))
                    read.assert_not_called()

    def test_vision_toggle_rebinds_tools_and_preserves_conversation(self):
        agent = self.agent()
        agent._turn_mode = "hybrid"
        agent.work_mode = "single"
        agent.llm = Mock()
        msg = HumanMessage(content="initial text")
        agent.history = [msg]
        with patch.dict(os.environ, AGENT_ROLE="planner"):
            for enabled in (False, True):
                refresh = agent._set_chat_settings({"vision_enabled": enabled})
                agent._set_work_mode("single", refresh=refresh)
                self.assertIs(agent.history[-1], msg)
                self.assertEqual("view_image" in agent.tool_specs, enabled)
                self.assertEqual("run_vlm_tract_qc" in agent.tool_specs, enabled)
                self.assertEqual("Visual inspection is disabled" in agent.history[0].content, not enabled)
                self.assertIn("slicer_bundle", agent.tool_specs)
                self.assertNotIn("execute_stage", agent.tool_specs)

    def test_no_capture_if_vision_off_unknown_backend_or_remote_scene(self):
        with patch("backend.computer_use.requests.Session") as client:
            with patch.dict(os.environ, DMRI_VISION_ENABLED="0"):
                self.assertTrue(slicer_observe().startswith("[error]"))
            with patch.dict(os.environ, LLM_MODEL="unknown"):
                self.assertTrue(slicer_observe().startswith("[error]"))
            with patch(
                "backend.computer_use._scene_request_url", return_value="http://example.org/computer"
            ):
                self.assertIn("loopback", slicer_observe())
            client.assert_not_called()

    def test_tool_dispatch_cannot_fall_back_to_regular_tools(self):
        self.assertEqual(normalize_turn_mode(MessageRequest(text="test", mode="computer").mode), "computer")
        agent = self.agent()
        self.assertEqual(
            set(agent.computer_specs), {"slicer_observe", "slicer_view", "slicer_edit", "slicer_batch", "slicer_grow", "slicer_module", "slicer_manual", "slicer_case"}
        )
        self.assertFalse(agent.computer_specs["slicer_observe"].dangerous)
        self.assertFalse(agent.computer_specs["slicer_manual"].dangerous)
        self.assertFalse(agent.computer_specs["slicer_case"].dangerous)
        self.assertTrue(agent.computer_specs["slicer_view"].dangerous)
        self.assertTrue(agent.computer_specs["slicer_edit"].dangerous)
        self.assertTrue(agent.computer_specs["slicer_batch"].dangerous)
        self.assertTrue(agent.computer_specs["slicer_grow"].dangerous)
        agent._handle_tool_calls([{"name": "run_shell", "id": "1", "args": {}}])
        self.assertIn("unknown tool", agent.history[-1].content)
        agent._handle_tool_calls([{"name": "slicer_observe", "id": str(i), "args": {}} for i in [2, 3]])
        self.assertIn("one Slicer operation", agent.history[-1].content)
        agent._execute_tool.assert_not_called()

    def test_hybrid_uses_current_role_and_respects_refusal(self):
        agent = self.agent()
        agent._turn_mode = normalize_turn_mode(MessageRequest(text="test", mode="hybrid").mode)
        self.assertEqual(agent._turn_mode, "hybrid")
        self.assertEqual(set(agent._hybrid_tools()), {"run_shell"} | set(agent.computer_specs))
        agent._wait_for_tool_approval = Mock(return_value=False)
        agent._handle_tool_calls([dict(name="slicer_batch", id="1", args={"steps": [], "frame": "abc"})])
        self.assertTrue(agent._tool_lock_for_turn)
        agent._handle_tool_calls([dict(name="run_shell", id="2", args={})])
        agent._execute_tool.assert_not_called()

    def test_python_preview_runs_once_and_preserves_receipt_on_capture_failure(self):
        name = "mcp_slicer_execute_python_code"
        original = Mock(dangerous=True)
        original.tool.description = "Run Slicer Python."
        original.tool.invoke.return_value = '{"ok":true,"result":{"verified":true}}'
        hybrid = hybrid_tools({name: original}, computer_tools())[name]
        self.assertTrue(hybrid.dangerous)
        with patch("backend.computer_use.slicer_observe", return_value="[error] no view") as observe:
            output = hybrid.tool.invoke(dict(code="test", preview="Red"))
            original.tool.invoke.assert_called_once_with({"code": "test"})
            self.assertIn("preview_error", output)
            self.assertIn("verified", output)
            original.tool.invoke.return_value = '{"ok":false}'
            self.assertEqual(hybrid.tool.invoke(dict(code="fail", preview="Red")), '{"ok":false}')
            observe.assert_called_once_with("Red")

    def test_refusing_edit_locks_remaining_tools(self):
        agent = self.agent()
        agent._wait_for_tool_approval = Mock(return_value=False)
        agent._handle_tool_calls(
            [dict(name="slicer_edit", id="1", args={"action": "undo", "frame": "one"})]
        )
        self.assertTrue(agent._tool_lock_for_turn)
        agent._handle_tool_calls([dict(name="slicer_observe", id="2", args={})])
        agent._execute_tool.assert_not_called()

    def test_isolated_dialog_even_after_exception(self):
        agent = self.agent()
        prior = [HumanMessage(content="private workspace context")]
        agent.history = prior
        agent._computer_dialog = deque(maxlen=8)

        def finish():
            self.assertNotIn("private workspace context", str(agent.history))
            agent.history.append(AIMessage(content="done"))

        agent._run_agent_turn = finish
        agent._run_computer_turn(HumanMessage(content="look"))
        self.assertIs(agent.history, prior)
        self.assertEqual([m.content for m in agent._computer_dialog], ["look", "done"])
        agent._run_agent_turn = Mock(side_effect=RuntimeError)
        with self.assertRaises(RuntimeError):
            agent._run_computer_turn(HumanMessage(content="look again"))
        self.assertIs(agent.history, prior)

    def test_language_reaches_all_prompts_and_switches_cleanly(self):
        agent = self.agent()
        agent._computer_dialog = deque(maxlen=8)
        for language, expected in (("zh-CN", "尽量使用中文回答"), ("en", "Prefer English"), ("auto", "")):
            agent._set_chat_settings({"response_language": language})
            prompts = [
                get_main_system_prompt("single"),
                get_main_system_prompt("multi"),
                get_executor_system_prompt(),
            ]
            agent._run_agent_turn = lambda: prompts.append(agent.history[0].content)
            agent._run_computer_turn(HumanMessage(content="test"))
            for prompt in prompts:
                if expected:
                    self.assertIn(expected, prompt)
                if language != "zh-CN":
                    self.assertNotIn("尽量使用中文回答", prompt)
                if language != "en":
                    self.assertNotIn("Prefer English for replies", prompt)
        with self.assertRaises(ValueError):
            agent._set_chat_settings({"response_language": "injected text"})
        with self.assertRaises(ValueError):
            MessageRequest(text="test", response_language="injected text")

    def test_seed_guidance_in_both_modes(self):
        for prompt in (COMPUTER_PROMPT, HYBRID_GUIDE):
            self.assertIn("one high-confidence point", prompt)
            self.assertIn("nearby non-target tissue", prompt)
            self.assertIn("source_bounds_xy", prompt)
            self.assertIn("add background inside the spill", prompt)

    def test_automatic_ct_route_and_module_allowlist(self):
        self.assertTrue(is_dual_ct_request("从CT重建出颅骨和血肿"))
        self.assertTrue(is_dual_ct_request("从ＣＴ分割出头骨和脑出血"))
        self.assertTrue(is_dual_ct_request("Reconstruct skull and hematoma from CT"))
        self.assertFalse(is_dual_ct_request("Reconstruct skull and hematoma from MRI"))
        self.assertFalse(is_dual_ct_request("导入一个 DWI"))
        spec = computer_tools()["slicer_module"]
        self.assertTrue(spec.dangerous)
        with self.assertRaises(ValueError):
            spec.tool.invoke({"frame": "fake", "module": "PythonConsole"})

    @staticmethod
    def agent():
        agent = AgentServer.__new__(AgentServer)
        agent._turn_mode = "computer"
        agent._tool_lock_for_turn = False
        agent._approval_mode = "manual"
        agent.tool_specs = {"run_shell": Mock()}
        agent.computer_specs = computer_tools()
        agent.emit = Mock()
        agent._log_event = Mock()
        agent._execute_tool = Mock(side_effect=AssertionError("unexpected tool"))
        agent.history = []
        return agent
