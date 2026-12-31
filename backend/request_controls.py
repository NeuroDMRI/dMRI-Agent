from __future__ import annotations

from collections.abc import Iterable
import os
from typing import Literal

from backend.protocol_registry import iter_protocol_entries
from backend.protocol_manager import PROTOCOL_ID_RE


TurnMode = Literal["execute", "plan", "computer", "hybrid"]
WorkMode = Literal["single", "multi"]
MAX_SELECTED_PROTOCOLS = 8

LANGUAGE_PROMPTS = {
    "auto": "",
    "zh-CN": "\n\n尽量使用中文回答。保留必要的模块名、工具名和参数名原文。",
    "en": "\n\nPrefer English for replies. Preserve exact module, tool and parameter names.",
}


def language_prompt() -> str:
    return LANGUAGE_PROMPTS.get(os.getenv("DMRI_RESPONSE_LANGUAGE", "auto"), "")


def vision_enabled() -> bool:
    return os.environ.get("DMRI_VISION_ENABLED", "1").strip().lower() not in {"0", "false", "off"}


def normalize_vision_enabled(value: object) -> bool:
    if not isinstance(value, bool):
        raise ValueError("vision_enabled must be true or false")
    return value


def normalize_context_budget(value: object) -> int:
    if type(value) is not int or (value != 0 and not 32768 <= value <= 2097152):
        raise ValueError("context_budget_tokens must be 0 (automatic) or an integer from 32768 to 2097152")
    return value


def context_budget_tokens() -> int:
    return normalize_context_budget(int(os.environ.get("DMRI_CONTEXT_BUDGET_TOKENS", "0")))


def visual_settings_prompt() -> str:
    if vision_enabled():
        return ""
    return (
        "\n\nVisual inspection is disabled in the user's settings. Do not open images or claim to have "
        "inspected their pixels. Use scene state, module results and numeric checks instead. "
        "Capture or export screenshots only when the user's requested deliverables require them. "
        "Do not bypass this setting with another tool or provider. If actual visual inspection is "
        "essential, explain the limitation; do not repeatedly ask to enable it."
    )


def normalize_turn_mode(value: object) -> TurnMode:
    if str(value).strip().lower() == "hybrid":
        return "hybrid"
    if str(value).strip().lower() == "computer":
        return "computer"
    return "plan" if str(value).strip().lower() == "plan" else "execute"


def normalize_work_mode(value: object) -> WorkMode:
    mode = str(value or "multi").strip().lower()
    if mode not in {"single", "multi"}:
        raise ValueError("work_mode must be single or multi")
    return mode


def normalize_protocol_ids(values: Iterable[object] | None) -> list[str]:
    if values is None:
        return []
    requested = [str(value).strip() for value in values if str(value).strip()]
    if len(requested) > MAX_SELECTED_PROTOCOLS:
        raise ValueError(f"at most {MAX_SELECTED_PROTOCOLS} Protocols may be selected")

    available = {entry.protocol_id.lower(): entry.protocol_id for entry in iter_protocol_entries()}
    normalized: list[str] = []
    for value in requested:
        if not PROTOCOL_ID_RE.fullmatch(value):
            raise ValueError(f"invalid Protocol id: {value}")
        canonical = available.get(value.lower())
        if canonical is None:
            raise ValueError(f"unknown Protocol id: {value}")
        if canonical not in normalized:
            normalized.append(canonical)
    return normalized


def controlled_user_prompt(text: str, mode: TurnMode, protocol_ids: list[str]) -> str:
    controls = [f"Turn mode: {mode}."]
    if protocol_ids:
        controls.append(
            "User-selected Protocols: " + ", ".join(protocol_ids) + ". Load and follow each selected Protocol."
        )
    else:
        controls.append("User-selected Protocols: automatic selection.")
    if mode == "plan":
        controls.append(
            "This is a planning-only turn. You may inspect with the available read-only tools, "
            "but you must not execute processing, install or remove software, write files, change "
            "memory or Protocols, request approval, or delegate to an Executor. "
            "You may use request_user_input to resolve material choices before finalizing the plan; "
            "answers clarify intent and do not approve execution. Return a concrete plan "
            "with inputs, outputs, stages, QC, failure boundaries, and approval points. Load each "
            "selected Protocol at most once and do not inspect unrelated Protocols. If the user did not "
            "provide a concrete data path, list it as a required input; do not scan the workspace, "
            "parent directories, or guessed locations. Stop inspecting as soon as the plan can be written."
        )
    return text.rstrip() + "\n\n[Agent request controls]\n" + "\n".join(controls)
