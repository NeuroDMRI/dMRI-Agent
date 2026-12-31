"""Export a shareable, allow-listed audit of completed public Flash CST trials."""

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
ACCESS = json.loads((ROOT / "backend/tool_access.json").read_text())
TOOLS = set(ACCESS["default"]).union(*ACCESS["roles"].values())
TASK = "帮我重建左侧皮质脊髓束"
NODE = r"vtkMRML(?:FiberBundle|LabelMapVolume|DiffusionWeightedVolume|DiffusionTensorVolume|ScalarVolume)Node[0-9]+"
SHA = r"[a-f0-9]{64}"
DWI_CHECKS = "dwi_unchanged same_tractogram same_mask"


def checked(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else "?"


TIMINGS = (
    "imports load_weights features neighbours inference laterality snapshot worker commit total "
    "bundle_total dwi_preparation diffusionweightedvolumemasking dwitodtiestimation tractographylabelmapseeding"
)


def numbers(record, fields):
    return {
        k: record[k]
        for k in fields.split()
        if isinstance(record.get(k), (bool, int, float))
    }


def ids(record):
    return {
        k: checked(record[k], NODE)
        for k in (
            "source_id",
            "reference_id",
            "node_id",
            "dwi_id",
            "mask_id",
            "tensor_id",
        )
        if k in record and record[k]
    }


def bundle(receipt):
    args, result = receipt["args"], receipt["result"]
    entry = dict(
        args={
            **ids(args),
            "bundle": checked(args.get("bundle"), "CST"),
            "side": checked(args.get("side"), "left|right|both"),
        },
        ok=result.get("ok") is True,
    )
    if not entry["ok"]:
        entry["issue"] = (
            "invalid_node_id" if "?" in entry["args"].values() else "tool_error"
        )
    else:
        entry.update(
            ids(result),
            **numbers(
                result,
                "threads seed batch_size input_lines classified_lines selected_lines verified_lines points visible",
            ),
            revision=checked(result.get("revision"), r"[a-f0-9]{40}"),
            device=checked(result.get("device"), "cpu"),
            sides=numbers(result.get("sides", {}), "left right uncertain"),
            uncertain_reasons=numbers(
                result.get("uncertain_reasons", {}),
                "crosses_plane near_midline outside_reference short_or_flat",
            ),
            midline=numbers(result.get("midline", {}), "r_mm margin_mm mirror_dice"),
        )
    if qc := result.get("readback"):
        entry["readback"] = {
            **numbers(qc, "matches_selected_source_lines"),
            "superior_endpoints": numbers(
                qc.get("superior_endpoints", {}), "left right near_plane"
            ),
        }
        bounds = qc.get("bounds_ras_mm")
        if (
            isinstance(bounds, list)
            and len(bounds) == 3
            and all(
                isinstance(row, list)
                and len(row) == 2
                and all(type(v) in (int, float) for v in row)
                for row in bounds
            )
        ):
            entry["readback"]["bounds_ras_mm"] = bounds
    entry["seconds"] = numbers(result.get("seconds", {}), TIMINGS)
    if prep := result.get("preparation"):
        entry["preparation"] = {
            **ids(prep),
            "seconds": numbers(prep.get("seconds", {}), TIMINGS),
        }
    return entry


def timeline(report):
    usage, calls, active = Counter(), {}, {}
    receipts = iter(report.get("receipts", []))
    for event in report.get("events", []):
        kind, data = event["kind"], event["data"]
        if kind == "outside_sample":
            active["blocked_by_test"] = True
        elif kind == "bundle_complete":
            active["bundle_call"] = bundle(next(receipts))
        elif kind == "llm_usage":
            usage.update(
                numbers(data, "promptTokens completionTokens totalTokens cachedTokens")
            )
            usage["calls"] += 1
            if data.get("source") == "auto_review":
                usage["reviewTokens"] += data["totalTokens"]
                usage["reviewCalls"] += 1
        elif kind == "tool_proposed":
            name = data.get("name")
            calls[data["callId"]] = dict(
                name=name if name in TOOLS else "?", proposed_s=float(event["t"])
            )
        elif isinstance(data, dict) and data.get("callId") in calls:
            call = calls[data["callId"]]
            if kind == "tool_review":
                call.update(
                    review=checked(data["decision"], "allow|ask|deny"),
                    review_s=float(data["elapsed"]),
                )
            elif kind == "tool_call_approval":
                call["approved"] = data["approved"] is True
            elif kind == "manual_approval_unavailable":
                call.update(approved=False, manual_approval_unavailable=True)
            elif kind == "tool_call_start":
                active = call
            elif kind == "tool_call_response" and "elapsed" in data:
                call["elapsed_s"] = round(data["elapsed"], 5)
    usage["uncachedPromptTokens"] = usage["promptTokens"] - usage["cachedTokens"]
    usage["plannerCalls"] = usage["calls"] - usage["reviewCalls"]
    return list(calls.values()), usage


def trial(report):
    scene, readback = report.get("scene", {}), report.get("scene_readback", {})
    calls, usage = timeline(report)
    issue = None
    if "error" in report or any(e["kind"] == "error" for e in report.get("events", [])):
        issue = "agent_error"
    elif not readback:
        manual = any(c.get("manual_approval_unavailable") for c in calls)
        issue = "manual_approval_unavailable" if manual else "no_verified_output"
    elif report.get("slicer_exit") or not all(
        (
            readback.get("visible"),
            readback.get("source_unchanged"),
            report.get("left_superior_endpoints_only"),
            readback.get("lines"),
        )
    ):
        issue = "scene_check_failed"
    elif scene.get("input_kind") == "dwi" and not all(
        readback.get(k) for k in DWI_CHECKS.split()
    ):
        issue = "dwi_check_failed"
    row = dict(
        version=report["version"],
        model=report["model"],
        task=TASK,
        mode="execute",
        input_kind=checked(scene.get("input_kind", "tractogram"), "dwi|tractogram"),
        approval=checked(report.get("approval"), "auto"),
        vision=report.get("vision") is True,
        success=issue is None,
        issue=issue,
        slicer=checked(scene.get("slicer"), r"[0-9.]+"),
        **numbers(
            report,
            "startup_seconds agent_setup_seconds agent_seconds total_seconds slicer_exit",
        ),
        **numbers(scene, "load_seconds"),
        tokens=usage,
        tools=calls,
        fixture_sha256={
            key: checked(value, SHA)
            for key, value in report.get("fixture_sha256", {}).items()
            if key
            in {
                "WholeBrain-Fibers.vtp",
                "Baseline.nrrd",
                "BrainMask.nrrd",
                "dwi.nhdr",
                "dwi.raw.gz",
            }
        },
    )
    if readback:
        row["scene_readback"] = {
            **ids(readback),
            **numbers(
                readback,
                "lines points source_lines source_unchanged visible " + DWI_CHECKS,
            ),
            "independent_check": numbers(
                readback.get("independent_check", {}),
                "mask_median_x_mm endpoint_median_x_mm left right midplane",
            ),
            "sha256": checked(readback.get("sha256"), SHA),
        }
    return row


def main():
    runs = []
    for path in sorted(
        (ROOT / ".cache/tractcloud").glob("flash-*/report.json"),
        key=lambda p: p.stat().st_mtime_ns,
    ):
        report = json.loads(path.read_text())
        if (
            path.parent.name.startswith("flash-mock")
            or report.get("model") != "deepseek-flash"
            or report.get("task") != TASK
            or "total_seconds" not in report
            or not re.fullmatch(
                r"[0-9.]+-sliceragent\.[0-9]+", report.get("version", "")
            )
        ):
            continue
        updated = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        runs.append(dict(report_modified_utc=updated.isoformat(), **trial(report)))
    if not runs:
        raise SystemExit("No completed live Flash reports found.")
    out = ROOT / "dist/tractcloud-audit/flash-runs.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(runs, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    print(
        f"Exported {len(runs)} live reports, {sum(r['success'] for r in runs)} passed scene checks."
    )


if __name__ == "__main__":
    main()
