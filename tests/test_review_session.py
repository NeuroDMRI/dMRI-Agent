"""End-to-end tool gate tests. Never use an actual model, shell, or Slicer scene."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend.agent_server import AgentServer, AgentTurnCancelled, _locked_reply
from backend.tools import ToolSpec


def verdict(decision="allow", risk="low"):
    return json.dumps(
        dict(decision=decision, risk=risk, reason="Scoped local scene work.")
    )


class SessionGateTest(unittest.TestCase):
    def setUp(self):
        self.log, self.events = [], []
        server = self.server = AgentServer.__new__(AgentServer)
        server._turn_mode = "execute"
        server._approval_mode = "auto"
        server._review_contexts = {False: [], True: []}
        server._review_user_turn("仅测量已标注两点之间的距离", False)
        server._review_rejections = {}
        server._review_invoke = Mock(return_value=verdict())
        server._log_event = lambda k, v: self.log.append((k, v))
        server.emit = self.events.append
        server._check_cancelled = Mock()
        server._deferred_inputs = []
        server.history = []
        server.role = "planner"
        server._tool_lock_for_turn = False
        server.tool_specs = {
            name: ToolSpec(SimpleNamespace(name=name), dangerous=dangerous)
            for name, dangerous in (("write", True), ("read", False))
        }
        server._execute_tool = Mock(return_value=("done", 0.1))
        server.input_reader = Mock()
        server.input_reader.get.side_effect = AssertionError(
            "Unexpected approval request"
        )

    def reply(self, *messages):
        self.server.input_reader.get.side_effect = list(messages)

    def call(self, *names):
        return self.server._handle_tool_calls(
            [
                {"id": str(i), "name": name, "args": {"n": i}}
                for i, name in enumerate(names)
            ]
        )

    def test_review_must_precede_every_tool_and_link_to_execution(self):
        self.call("read", "write")
        self.assertEqual(self.server._review_invoke.call_count, 2)
        self.assertEqual(self.server._execute_tool.call_count, 2)
        for i in ("0", "1"):
            kinds = [k for k, value in self.log if value.get("callId") == i]
            self.assertLess(kinds.index("tool_review"), kinds.index("tool_call_start"))
            self.assertLess(
                kinds.index("tool_call_start"), kinds.index("tool_call_response")
            )
        reviews = [e["value"] for e in self.events if e["type"] == "tool_review"]
        self.assertEqual([item["callId"] for item in reviews], ["0", "1"])
        self.assertEqual(
            self.server._format_log_line("tool_review", reviews[0])["event"],
            "tool_review",
        )

    def test_verified_readback_compacts_history_not_audit_or_approval(self):
        from backend.tractcloud_tool import bundle_for_model

        self.server.tool_specs["slicer_bundle"] = ToolSpec(
            SimpleNamespace(name="slicer_bundle"),
            dangerous=True,
            model_output=bundle_for_model,
        )
        receipt = {
            "ok": True,
            "visible": True,
            "source_id": "source",
            "node_id": "candidate",
            "points": 31,
            "selected_lines": 2,
            "verified_lines": 2,
            "readback": {
                "matches_selected_source_lines": True,
                "superior_endpoints": {"left": 2},
            },
            "seconds": {"total": 10.2, "worker": 9.5},
            "preparation": {"dwi_id": "dwi", "seconds": {"tracking": 3.5}},
        }
        for index, override in enumerate(
            (
                {"ok": False},
                {"visible": False},
                {"readback": {}},
                {"verified_lines": 1},
                {"points": 0},
                {"node_id": "source"},
                {},
            )
        ):
            raw = json.dumps({**receipt, **override})
            self.server._mutating_tool_evidence_for_turn = False
            self.server._execute_tool.return_value = (raw, 0.1)
            self.call("slicer_bundle")
            self.assertEqual(self.server._review_invoke.call_count, index + 1)
            self.assertEqual(self.server._mutating_tool_evidence_for_turn, not override)
            logged = [v for k, v in self.log if k == "tool_call_response"][-1]
            self.assertEqual(logged["output"], raw)
            message = self.server.history[-1].content
            if override:
                self.assertEqual(message, raw)
        summary = json.loads(message)
        self.assertEqual(summary["readback"], receipt["readback"])
        self.assertEqual(summary["seconds"], {"total": 10.2})
        self.assertEqual(summary["preparation"], {"dwi_id": "dwi"})

    def test_failed_json_mutation_is_not_success_evidence(self):
        self.server._mutating_tool_evidence_for_turn = False
        self.server._execute_tool.return_value = (
            '{"ok":false,"error":"no output"}',
            0.1,
        )
        self.call("write")
        self.assertFalse(self.server._mutating_tool_evidence_for_turn)

    def test_vlm_tract_qc_requires_session_consent_after_review(self):
        server = self.server
        server._turn_mode = "hybrid"
        server._wait_for_tool_approval = Mock(return_value=False)
        self.assertFalse(
            server._decide_tool(
                "qc", "run_vlm_tract_qc", {"images": ["sample.png"]}, True
            )
        )
        server._review_invoke.assert_called_once()
        server._wait_for_tool_approval.assert_called_once()
        prompt = next(e for e in self.events if e["type"] == "tool_call_request")
        self.assertEqual(prompt["value"]["name"], "share_slicer_views")
        self.assertFalse(server._share_views)

    def test_readonly_or_unverified_receipts_cannot_prove_a_scene_edit(self):
        for name, args, output in (
            ("slicer_grow", {"stage": "preview"}, '{"ok":true}'),
            ("slicer_grow", {"stage": "refine"}, '{"ok":true}'),
            ("slicer_grow", {"stage": "discard"}, '{"ok":true,"discarded":true}'),
            ("view_image", {"path": "picture.png"}, '{"kind":"image_observation"}'),
            ("run_slicer_module", {"action": "inspect"}, '{"ok":true}'),
            ("software_manage", {"execute": False}, '{"ok":true}'),
            (
                "run_vlm_tract_qc",
                {"images": []},
                '{"summary":"[error] images is required"}',
            ),
            ("slicer_batch", {"preview": False}, '{"verified":false}'),
        ):
            with self.subTest(name=name, args=args):
                self.server._mutating_tool_evidence_for_turn = False
                self.server.tool_specs[name] = ToolSpec(
                    SimpleNamespace(name=name), dangerous=True
                )
                self.server._execute_tool.return_value = (output, 0.1)
                self.server._handle_tool_calls(
                    [{"id": name, "name": name, "args": args}]
                )
                self.assertFalse(self.server._mutating_tool_evidence_for_turn)
        self.server._execute_tool.return_value = (
            '{"ok":true,"committed":true,"verified":true}',
            0.1,
        )
        self.server._handle_tool_calls(
            [{"id": "apply", "name": "slicer_grow", "args": {"stage": "apply"}}]
        )
        self.assertTrue(self.server._mutating_tool_evidence_for_turn)
        self.assertEqual(self.server._review_invoke.call_count, 9)

    def test_unsupported_reconstruction_claim_requires_execution_not_an_explanation(
        self,
    ):
        from backend.stage_guard import unsupported_completion_claim

        def unsupported(request, response, evidence=False):
            return unsupported_completion_claim(
                response,
                user_request=request,
                has_tool_evidence=evidence,
                execute_mode=True,
            )

        for request, response in (
            ("帮我重建左侧皮质脊髓束", "左侧皮质脊髓束重建已完成。"),
            ("从 CT 重建颅骨和血肿", "已完成颅骨和血肿重建。"),
            ("把这张 CT 分割一下", "已分割病灶。"),
            ("Reconstruct the left CST", "Left CST reconstruction is complete."),
            ("Segment this volume", "I segmented the volume."),
        ):
            self.assertTrue(unsupported(request, response))
            self.assertFalse(unsupported(request, response, True))
        for request, response in (
            ("如何重建颅骨？", "颅骨重建已完成后可查看三维视图。"),
            (
                "How do I segment this volume?",
                "Once segmentation is complete, inspect the result.",
            ),
            ("帮我重建左侧皮质脊髓束", "已检查数据，目前无法重建。"),
            ("从 CT 重建颅骨", "尚未完成颅骨重建。"),
            ("Reconstruct left CST", "Reconstruction is not complete."),
        ):
            self.assertFalse(unsupported(request, response))

    def test_ask_requires_exact_id_and_an_explicit_boolean(self):
        self.server._review_invoke.return_value = verdict("ask", "medium")
        self.reply(
            {"type": "command", "name": "auto_approve_on"},
            {"type": "tool_call_response", "callId": "stale", "approved": True},
            {"type": "tool_call_response", "callId": "0", "approved": "false"},
        )
        self.call("write", "read")
        self.server._execute_tool.assert_not_called()
        self.assertEqual(self.server.input_reader.get.call_count, 3)
        requests = [x["value"] for x in self.events if x["type"] == "tool_call_request"]
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0]["review"]["decision"], "ask")
        self.assertEqual(self.server._approval_mode, "never")

    def test_ask_can_be_approved_once(self):
        self.server._review_invoke.return_value = verdict("ask", "unknown")
        self.reply({"type": "tool_call_response", "callId": "0", "approved": True})
        self.call("write")
        self.server._execute_tool.assert_called_once()

    def test_deny_stops_the_batch_and_cannot_be_auto_retried(self):
        self.server._review_invoke.return_value = verdict("deny", "high")
        self.call("read", "write")
        self.server._execute_tool.assert_not_called()
        self.server._review_invoke.assert_called_once()
        self.assertIn("AUTO_REVIEW_DENIED", self.server.history[0].content)
        self.assertIn("[deferred]", self.server.history[1].content)
        self.assertTrue(self.server._tool_lock_for_turn)

    def test_locked_provider_markup_is_never_shown_as_a_call(self):
        markup = '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="run_shell">'
        reason = {"abc": "[rejected] AUTO_REVIEW_DENIED: 超出范围"}
        with patch.dict("os.environ", DMRI_RESPONSE_LANGUAGE="auto"):
            text = _locked_reply("继续" + markup, reason, "显示结果")
            self.assertIn("未执行", text)
            self.assertIn("超出范围", text)
            self.assertNotIn("DSML", text)
            self.assertNotIn("run_shell", text)
            self.assertIn("did not run", _locked_reply(markup, {}, "show result"))
            self.assertEqual(_locked_reply("本轮停止。", reason, ""), "本轮停止。")

    def test_timeout_blocks_tool_without_exposing_raw_error(self):
        self.server._review_invoke.side_effect = TimeoutError("internal-error-detail")
        self.call("write")
        self.server._execute_tool.assert_not_called()
        self.assertIn("AUTO_REVIEW_FAILED", self.server.history[0].content)
        self.assertNotIn("internal-error-detail", str(self.events))

    def test_manual_and_never_do_not_use_reviewer(self):
        self.server._handle_command("auto_approve_off")
        self.reply({"type": "tool_call_response", "callId": "1", "approved": True})
        self.call("read", "write")
        self.server._handle_command("auto_approve_on")
        self.call("write")
        self.assertEqual(self.server._execute_tool.call_count, 3)
        self.server.input_reader.get.assert_called_once()
        self.server._review_invoke.assert_not_called()
        self.server._handle_command("auto_review_on")
        self.assertEqual(self.server._approval_mode, "auto")

    def test_nested_read_is_reviewed_and_bad_requests_are_blocked(self):
        self.server._review_invoke.return_value = verdict("deny", "high")
        self.assertFalse(self.server._approve_executor_tool({"args": {}}))
        self.assertFalse(
            self.server._approve_executor_tool(
                dict(name="read", request_id="a", args={}, dangerous=False)
            )
        )
        self.server._review_invoke.assert_called_once()
        self.assertTrue(self.events[-1]["value"]["nested"])

    def test_cancel_during_review(self):
        self.server._check_cancelled.side_effect = [None, None, AgentTurnCancelled()]
        with self.assertRaises(AgentTurnCancelled):
            self.call("write")
        self.server._execute_tool.assert_not_called()

    def test_prior_user_restrictions_survive_long_turn_and_context_switch(self):
        for i in range(15):
            self.server._review_user_turn(str(i), False)
        self.server._review_user_turn("isolated-only", True)
        self.server._review_user_turn("continue", False)
        self.call("read")
        payload = self.server._review_invoke.call_args.args[1]
        self.assertIn("仅测量", payload)
        self.assertNotIn("isolated-only", payload)
        self.assertEqual(payload.count("continue"), 1)

    def test_deepseek_json_mode_only_binds_the_reviewer(self):
        s = self.server
        del s._review_invoke
        s.model_name = "deepseek-flash"
        s._review_llm = None
        factory = Mock()
        bound = factory.return_value.bind.return_value
        bound.invoke.return_value = SimpleNamespace(content=verdict(), tool_calls=[])
        s._extract_usage_metadata = Mock(return_value=None)
        with (
            patch("backend.agent_server.build_chat_llm", factory),
            patch(
                "backend.agent_server._require_env",
                side_effect=lambda k: (
                    "https://api.deepseek.com" if k == "LLM_BASE_URL" else "test"
                ),
            ),
        ):
            self.assertEqual(s._review_invoke("system", "inputs"), verdict())
        factory.return_value.bind.assert_called_once_with(
            response_format={"type": "json_object"}
        )
        self.assertEqual(len(bound.invoke.call_args.args[0]), 2)

    def test_only_unchanged_consented_capture_is_in_scope(self):
        import hashlib
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "capture.png"
            target.write_bytes(b"test-image")
            server = self.server
            server._share_views = True
            server._session_captures = {
                str(target): (
                    target.stat().st_size,
                    hashlib.sha256(target.read_bytes()).hexdigest(),
                )
            }
            args = {"path": str(target)}
            self.assertTrue(server._is_session_capture("view_image", args))
            self.assertFalse(server._is_session_capture("read_file", args))
            self.assertTrue(server._decide_tool("a", "view_image", args, False))
            target.write_bytes(b"other-data")
            self.assertFalse(server._is_session_capture("view_image", args))
            self.reply({"type": "tool_call_response", "callId": "b", "approved": False})
            self.assertFalse(server._decide_tool("b", "view_image", args, False))
            server._handle_command("revoke_view_sharing")
            self.assertFalse(server._session_captures)

    def test_lazy_image_consent_even_in_never_mode_and_revocation(self):
        self.server._turn_mode = "hybrid"
        self.server._approval_mode = "never"
        self.assertTrue(self.server._decide_tool("a", "slicer_case", {}, False))
        self.assertTrue(
            self.server._decide_tool(
                "b", "mcp_slicer_execute_python_code", {"code": "1"}, True
            )
        )
        self.assertFalse(self.events)

        def respond():
            self.assertEqual(self.events[-1]["value"]["name"], "share_slicer_views")
            return {
                "type": "tool_call_response",
                "callId": self.events[-1]["value"]["callId"],
                "approved": True,
            }

        self.server.input_reader.get.side_effect = respond
        self.assertTrue(self.server._decide_tool("c", "slicer_observe", {}, False))
        self.assertTrue(self.server._decide_tool("d", "view_image", {}, False))
        self.server.input_reader.get.assert_called_once()
        self.server._handle_command("revoke_view_sharing")
        self.reply({"type": "shutdown"})
        self.assertFalse(
            self.server._decide_tool(
                "e", "mcp_slicer_execute_python_code", {"preview": "Red"}, True
            )
        )
        self.assertFalse(self.server._share_views)
        self.assertEqual(self.server._deferred_inputs[0]["type"], "shutdown")
