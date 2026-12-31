from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from langchain_core.messages import BaseMessage, ToolMessage

from backend.tools import ToolSpec
from backend.image_observations import ARTIFACT_KEY, ImageObservation


ExecuteResult = Tuple[Any, Optional[float]]


def handle_tool_calls(
    tool_calls: List[Dict[str, Any]],
    tool_specs: Dict[str, ToolSpec],
    history: List[BaseMessage],
    resolve_args: Callable[[Dict[str, Any]], Dict[str, Any]],
    execute_tool: Callable[[ToolSpec, Dict[str, Any]], ExecuteResult],
    on_request: Optional[Callable[[str, str, Dict[str, Any], ToolSpec], None]] = None,
    on_start: Optional[Callable[[str, str, Dict[str, Any], ToolSpec], None]] = None,
    on_response: Optional[
        Callable[[str, str, str, Optional[float]], None]
    ] = None,
    approve: Optional[Callable[[str, str, Dict[str, Any], ToolSpec], bool]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    sanitize_output: Optional[Callable[[str], str]] = None,
    exclusive_tool_names: frozenset[str] = frozenset(),
    rejection_reason: Callable[[str], str | None] | None = None,
) -> bool:
    def clean(output: str) -> str:
        return sanitize_output(str(output)) if sanitize_output is not None else str(output)

    exclusive = [call for call in tool_calls if call.get("name") in exclusive_tool_names]
    if exclusive:
        # Scan the entire batch before doing anything: the mutation may precede
        # the question. Pair every deferred call for provider history validity.
        for call in tool_calls:
            if len(exclusive) == 1 and call is exclusive[0]:
                continue
            output = clean("[deferred] Ask one question request alone, then replan after the answer. No operation was executed.")
            if on_response:
                on_response(str(call["id"]), str(call["name"]), output, None)
            history.append(ToolMessage(tool_call_id=str(call["id"]), content=output))
        if len(exclusive) != 1:
            return False
        tool_calls = exclusive

    def finish_remaining(index: int) -> bool:
        for remaining in tool_calls[index + 1:]:
            output = clean("[deferred] The preceding operation ended this execution segment. No operation was executed.")
            history.append(ToolMessage(tool_call_id=str(remaining["id"]), content=output))
        return True

    for index, call in enumerate(tool_calls):
        call_id = str(call["id"])
        name = str(call["name"])
        args = call.get("args") or resolve_args(call)
        spec = tool_specs.get(name)
        if spec is None:
            output = clean(f"[error] unknown tool: {name}")
            if on_response:
                on_response(call_id, name, output, None)
            history.append(ToolMessage(tool_call_id=call_id, content=output))
            if should_stop is not None and should_stop():
                return finish_remaining(index)
            continue
        if on_request:
            on_request(call_id, name, args, spec)
        if approve is not None and not approve(call_id, name, args, spec):
            detail = rejection_reason(call_id) if rejection_reason else None
            output = clean(detail or "[rejected] user denied tool execution")
            if on_response:
                on_response(call_id, name, output, None)
            history.append(ToolMessage(tool_call_id=call_id, content=output))
            if should_stop is not None and should_stop():
                return finish_remaining(index)
            continue
        if on_start:
            on_start(call_id, name, args, spec)
        output, elapsed = execute_tool(spec, args)
        artifact = {ARTIFACT_KEY: [output.image]} if isinstance(output, ImageObservation) else None
        output = clean(str(output))
        if on_response:
            on_response(call_id, name, str(output), elapsed)
        # Preserve the unabridged sanitized audit above. Only the conversation
        # needs a smaller view of verbose telemetry from supported tools.
        project = getattr(spec, "model_output", None)
        content = project(output) if project else output
        history.append(ToolMessage(tool_call_id=call_id, content=content, artifact=artifact))
        if should_stop is not None and should_stop():
            return finish_remaining(index)
    return False
