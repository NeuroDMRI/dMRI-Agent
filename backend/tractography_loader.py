"""Slicer-side tractogram import. The backend has no Slicer or VTK dependency."""
from __future__ import annotations

import inspect
import json
import math
from pathlib import Path
from typing import Any

from backend.path_mapping import map_host_to_container


def _load_bundle(path, name, visible, color, width):
    """Self-contained function shipped to the authenticated Slicer Python interpreter."""
    import os

    import slicer

    if not os.path.isfile(path):
        return {"ok": False, "error": "Tractography file not found", "path": path}

    scene = slicer.mrmlScene
    node_class = "vtkMRMLFiberBundleNode"
    storage_class = "vtkMRMLFiberBundleStorageNode"
    if not scene.IsNodeClassRegistered(node_class) or not scene.IsNodeClassRegistered(storage_class):
        return {"ok": False, "error": "Fiber bundle support is unavailable. Check the SlicerDMRI extension."}

    # Names are presentation only. Never replace a user's geometry, even if a
    # path is reused for a new result or a loaded bundle was edited in place.
    file_info = os.stat(path)
    stamp = f"{file_info.st_size}:{file_info.st_mtime_ns}"
    node = None
    for candidate in slicer.util.getNodesByClass(node_class):
        if candidate.GetAttribute("DMRIAgent.SourcePath") != path:
            continue
        if candidate.GetAttribute("DMRIAgent.SourceStamp") != stamp or candidate.GetParentTransformNode():
            continue
        poly = candidate.GetPolyData()
        if poly and candidate.GetAttribute("DMRIAgent.SourcePolyDataMTime") == str(poly.GetMTime()):
            node = candidate
            break

    reused = node is not None
    if not reused:
        # Let SlicerDMRI interpret coordinate-system metadata. Read off-scene so
        # malformed files do not leave empty nodes or disturb a previous result.
        storage = scene.CreateNodeByClass(storage_class)
        node = scene.CreateNodeByClass(node_class)
        storage.SetFileName(path)
        if not storage.ReadData(node):
            return {"ok": False, "error": "SlicerDMRI could not read this tractography file", "path": path}

    poly = node.GetPolyData()
    points = int(poly.GetNumberOfPoints()) if poly is not None else 0
    lines = int(poly.GetNumberOfLines()) if poly is not None else 0
    if lines <= 0 or points < 2:
        return {"ok": False, "error": "No fiber lines in tractography file", "path": path,
                "points": points, "lines": lines}

    if not reused:
        node.SetName(scene.GenerateUniqueName(name or os.path.splitext(os.path.basename(path))[0]))
        node.SetAttribute("DMRIAgent.SourcePath", path)
        node.SetAttribute("DMRIAgent.SourceStamp", stamp)
        scene.AddNode(node)
    try:
        if not node.GetDisplayNode():
            node.CreateDefaultDisplayNodes()
        display = node.GetLineDisplayNode()
        if not display:
            raise RuntimeError("SlicerDMRI did not provide a fiber line display")
        display.SetVisibility(visible)
        if hasattr(display, "SetLineWidth"):
            display.SetLineWidth(width)
        if color:
            if hasattr(display, "SetColorModeToSolid"):
                display.SetColorModeToSolid()
            display.SetColor(*color)
        if not reused:
            node.SetAttribute("DMRIAgent.SourcePolyDataMTime", str(node.GetPolyData().GetMTime()))
        return {
            "ok": True,
            "path": path,
            "node": {"id": node.GetID(), "name": node.GetName(), "class": node.GetClassName()},
            "points": points,
            "lines": lines,
            "reusedExistingNode": reused,
        }
    except Exception:
        if not reused:
            scene.RemoveNode(node)
        raise


_COLORS = {
    "orange": (0.95, 0.55, 0.20),
    "green": (0.25, 0.72, 0.42),
    "blue": (0.25, 0.55, 0.95),
    "white": (0.95, 0.95, 0.95),
}


def build_load_script(path: str, node_name: str | None, visible: bool, color: str | None, line_width: float) -> str:
    if not path or not str(path).strip():
        raise ValueError("path is required")
    source = Path(path).expanduser().resolve()
    if source.suffix.lower() not in (".vtp", ".vtk"):
        raise ValueError("Unsupported tractography format. Use .vtp or .vtk.")
    width = float(line_width)
    if not math.isfinite(width) or width <= 0:
        raise ValueError("line_width must be a positive finite number")
    color_name = (color or "").strip().lower()
    if color_name and color_name not in _COLORS:
        raise ValueError("Unknown color. Supported colors are " + ", ".join(_COLORS))
    params = {
        "path": str(map_host_to_container(source)),
        "name": (node_name or "").strip(),
        "visible": bool(visible),
        "color": _COLORS.get(color_name),
        "width": width,
    }
    # Keep application code separate from data, including nulls and quoted paths.
    encoded = json.dumps(params, ensure_ascii=True, allow_nan=False)
    return f"import json\n{inspect.getsource(_load_bundle)}\n__execResult = _load_bundle(**json.loads({encoded!r}))"


def load_receipt(capture: Any) -> dict[str, Any]:
    """Python execution and the actual import each have their own success flag."""
    if not isinstance(capture, dict) or capture.get("ok") is not True:
        detail = capture.get("error") if isinstance(capture, dict) else None
        return {"ok": False, "error": str(detail or "Invalid Slicer execution response")[:1000]}
    result = capture.get("result")
    if not isinstance(result, dict) or result.get("ok") is not True:
        if isinstance(result, dict) and result.get("ok") is False:
            return result
        return {"ok": False, "error": "Missing tractography import result"}
    node = result.get("node")
    if (not isinstance(node, dict) or not node.get("id") or node.get("class") != "vtkMRMLFiberBundleNode"
            or type(result.get("lines")) is not int or result["lines"] < 1
            or type(result.get("points")) is not int or result["points"] < 2):
        return {"ok": False, "error": "No verified fiber bundle in Slicer response"}
    # Preserve the existing capture.result location for clients using that field.
    return {"ok": True, "result": result}
