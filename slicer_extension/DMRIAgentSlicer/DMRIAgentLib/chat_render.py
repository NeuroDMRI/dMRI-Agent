"""Qt rich-text conversation layout; display grouping never changes stored events."""
from __future__ import annotations

import html
import hashlib
from pathlib import Path
import re
import struct
import textwrap
from collections.abc import Callable, Sequence
from typing import Any

from .markdown_render import render_inline

ACTIVITY_ROLES = {"TOOL", "THINKING"}


def image_preview_path(ref: dict) -> Path | None:
    """Only display a verified local PNG attachment, never model-supplied URLs."""
    asset_id = str(ref.get("asset_id") or "")
    path = Path(str(ref.get("stored_path") or ""))
    if not re.fullmatch(r"[0-9a-f]{64}", asset_id) or not path.is_absolute() or path.name != asset_id + ".png":
        return None
    try:
        if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            return None
        data = path.read_bytes()
        if len(data) < 24 or not data.startswith(b"\x89PNG\r\n\x1a\n") or hashlib.sha256(data).hexdigest() != asset_id:
            return None
        return path
    except OSError:
        return None


def _image_preview(ref: dict, index: int, available_width: int) -> str:
    path = image_preview_path(ref)
    if path is None:
        return '<p style="color:#FBBF24;">Saved image unavailable. Capture it again to review the current view.</p>'
    with path.open("rb") as stream:
        header = stream.read(24)
    width, height = struct.unpack(">II", header[16:24])
    scale = min(1.0, min(96, max(1, available_width)) / max(1, width), 64 / max(1, height))
    shown_width, shown_height = max(1, round(width * scale)), max(1, round(height * scale))
    timestamp = html.escape(str((ref.get("capture") or {}).get("captured_at") or ref.get("observed_at") or ""))
    return ('<table cellspacing="0" cellpadding="0" style="margin:6px 0 10px;"><tr>'
            f'<td width="{shown_width + 10}" valign="middle"><a href="image:{index}" title="{timestamp}">'
            f'<img src="{html.escape(path.as_uri(), quote=True)}" alt="Screenshot" '
            f'width="{shown_width}" height="{shown_height}" /></a></td>'
            '<td valign="middle"><p style="margin:0;color:#94A3B8;font-size:11px;">'
            f'{_link(f"image:{index}", "Screenshot")}<br/>'
            f'{_link(f"image:{index}", "Open full size")}</p></td></tr></table>')


def _link(target: str, label: str) -> str:
    return f'<a href="{target}" style="color:#94A3B8;text-decoration:none;">{label}</a>'


def _activity_group(entries: Sequence[tuple[int, dict[str, Any]]], expanded: set, working: bool, reply_index: int | None = None) -> str:
    tools = [(index, entry) for index, entry in entries if entry.get("role") == "TOOL"]
    failures = sum(str(entry.get("summary", "")).startswith(("Failed", "Rejected", "Cancelled")) for _, entry in tools)
    running = next((entry.get("summary", "") for _, entry in reversed(tools)
                    if str(entry.get("summary", "")).startswith(("Running", "Awaiting approval"))), "")
    key = f"activity:{entries[0][0]}"
    opened = key in expanded
    title = "Processing" if working and (running or not tools) else "Processing history"
    count = f" · {len(tools)} operations" if tools else ""
    warning = f' <span style="color:#FBBF24;">· {failures} failed or stopped</span>' if failures else ""
    jump = ' · ' + _link(f"reply:{reply_index}", "Read reply ↓") if reply_index is not None else ""
    body = (f'<p style="margin:0;color:#94A3B8;font-size:11px;">'
            f'{_link(key, ("▾ " if opened else "▸ ") + title + count)}{warning}{jump}</p>')
    if running:
        body += f'<p style="margin:5px 0 0;color:#CBD5E1;font-size:12px;">{html.escape(running)}</p>'
    if opened:
        for index, entry in entries:
            summary = str(entry.get("summary") or entry.get("text") or "").strip()
            if entry.get("role") == "TOOL":
                state, separator, action = summary.partition(" · ")
                color = "#FBBF24" if state in {"Failed", "Rejected", "Cancelled"} else "#86EFAC" if state == "Completed" else "#93C5FD"
                details = index in expanded
                body += (f'<p style="margin:9px 0 3px;font-size:12px;color:#CBD5E1;">'
                         f'<span style="color:{color};">{html.escape(state)}</span>'
                         f'{" · " + html.escape(action) if separator else ""}<br/>'
                         f'{_link(f"entry:{index}", "Hide log" if details else "View log")}</p>')
                if details:
                    # Plain text preserves JSON, paths and code without interpreting tool output as Markdown.
                    detail = html.escape(str(entry.get("text") or "")).replace("\n", "<br/>")
                    body += f'<p style="margin:4px 0 12px;color:#94A3B8;font-size:12px;font-family:monospace;">{detail}</p>'
            else:
                body += f'<p style="margin:7px 0;color:#94A3B8;font-size:12px;">{html.escape(summary)}</p>'
    return '<div style="margin:6px 0 12px;">' + body + '</div>'


def render_conversation(
    entries: Sequence[dict[str, Any]],
    expanded: set,
    markdown: Callable[[str, str], str],
    *,
    working: bool = False,
    image_width: int = 280,
) -> str:
    """Group operations within a user turn, preserving event indices and full replies."""
    blocks = []
    # One disclosure per user turn, even when images or interim replies separate
    # tool results. Stored events and their links keep their original identities.
    activity_groups = {}
    start = 0
    boundaries = [i for i, entry in enumerate(entries) if entry.get("role") == "ME" and i] + [len(entries)]
    for end in boundaries:
        activity = [(i, entries[i]) for i in range(start, end) if entries[i].get("role") in ACTIVITY_ROLES]
        if activity:
            replies = [i for i in range(activity[0][0] + 1, end) if entries[i].get("role") in {"AGENT", "PLAN"}]
            activity_groups[activity[0][0]] = _activity_group(
                activity, expanded, working and end == len(entries), replies[-1] if replies else None,
            )
        start = end
    agent_label_shown = False
    for index, entry in enumerate(entries):
        role = entry.get("role", "SYSTEM")
        if role in ACTIVITY_ROLES:
            blocks.append(activity_groups.get(index, ""))
            continue
        text = textwrap.dedent(str(entry.get("text") or "")).strip("\n")
        if role == "IMAGE":
            blocks.append(_image_preview(entry.get("image") or {}, index, image_width))
        elif role == "ME":
            agent_label_shown = False
            compact = len(text) > 280 or len(text.splitlines()) > 6
            shown = text if not compact or index in expanded else text[:160].rstrip() + "…"
            body = render_inline(shown).replace("\n", "<br/>")
            if compact:
                body += '<br/>' + _link(f"entry:{index}", "Show less" if index in expanded else "Read full request")
            blocks.append('<div style="margin:16px 0 14px;">'
                          '<p style="margin:0 0 6px;color:#94A3B8;font-size:12px;">You</p>'
                          f'<p style="margin:0;color:#DBEAFE;font-size:13px;font-weight:400;line-height:145%;">{body}</p></div>')
        else:
            label, color = {"AGENT": ("dMRI-Agent", "#E2E8F0"), "PLAN": ("Plan", "#93C5FD"),
                            "ERROR": ("Attention", "#FCA5A5")}.get(role, ("Notice", "#CBD5E1"))
            heading = "" if role == "AGENT" and agent_label_shown else (
                f'<p style="margin:0 0 6px;color:{color};font-size:11px;font-weight:600;">{label}</p>'
            )
            if role == "AGENT":
                agent_label_shown = True
            blocks.append(f'<a name="message-{index}"></a><div style="margin:8px 0 16px;">'
                          + heading + markdown(text, color) + '</div>')
    return "".join(blocks) or ('<p style="margin:18px 6px 8px;color:#E2E8F0;font-size:15px;">'
                               'What would you like to do with your data?</p>'
                               '<p style="margin:0 6px;color:#94A3B8;font-size:13px;">'
                               'Describe a task, or choose a file from Files.</p>')
