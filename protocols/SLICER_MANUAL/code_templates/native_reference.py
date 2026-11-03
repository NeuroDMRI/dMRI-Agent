"""Bounded installed-module reference reads inside the current Slicer process.

No computation or widget creation. A CLI schema read creates and removes only
its own temporary metadata node. All returned values are JSON-serializable.
"""
from __future__ import annotations

import html
import re


def _slicer():
    import slicer
    if not hasattr(slicer, "mrmlScene"):
        raise RuntimeError("Run this reference inside the active Slicer process")
    return slicer


def _value(obj, field, default=""):
    value = getattr(obj, field, default)
    return value() if callable(value) else value


def _plain(text):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", str(text or ""))).split())


def _page(items, offset, limit, maximum):
    offset, limit = max(0, int(offset)), max(1, min(int(limit), maximum))
    end = min(offset + limit, len(items))
    return {"items": items[offset:end], "total": len(items), "offset": offset,
            "next_offset": end if end < len(items) else None}


def _resolve(name):
    slicer = _slicer()
    wanted = str(name).strip().casefold()
    if not wanted:
        raise ValueError("A specific module ID or exact title is required")
    names = list(slicer.util.moduleNames())
    matches = [n for n in names if n.casefold() == wanted]
    if not matches:
        matches = [n for n in names if str(_value(slicer.util.getModule(n), "title", n)).casefold() == wanted]
    if len(matches) != 1:
        raise ValueError("Module ID/title must resolve uniquely; use modules(query=...) first")
    return str(matches[0]), slicer.util.getModule(matches[0])


def modules(query="", offset=0, limit=12):
    """Page installed IDs/titles; search is discovery, not execution resolution."""
    slicer = _slicer()
    needle, items = str(query).casefold(), []
    for name in sorted(slicer.util.moduleNames()):
        title = str(_value(slicer.util.getModule(name), "title", name))
        if needle in (str(name) + " " + title).casefold():
            items.append({"id": str(name), "title": title})
    return _page(items, offset, limit, 30)


def summary(module):
    name, obj = _resolve(module)
    slicer = _slicer()
    kind = "cli" if obj.inherits("qSlicerCLIModule") else (
        "scripted" if obj.inherits("qSlicerScriptedLoadableModule") else "loadable")
    return {"module": name, "title": str(_value(obj, "title", name)), "family": kind,
            "slicer_version": str(_value(slicer.app, "applicationVersion")),
            "revision": str(_value(slicer.app, "repositoryRevision")),
            "help_available": bool(_value(obj, "helpText")),
            "gui_support": "not_probed; opening is a separate operation"}


def help_text(module, offset=0, limit=1600):
    name, obj = _resolve(module)
    text = _plain(_value(obj, "helpText"))
    offset, limit = max(0, int(offset)), max(1, min(int(limit), 4000))
    end = min(offset + limit, len(text))
    return {"module": name, "text": text[offset:end], "total_characters": len(text),
            "offset": offset, "next_offset": end if end < len(text) else None}


def parameters(module, name="", query="", group="", offset=0, limit=8):
    """Read exact names or filtered pages; absent schema fields stay unavailable."""
    canonical, obj = _resolve(module)
    if not obj.inherits("qSlicerCLIModule"):
        raise ValueError("This module has no CLI schema; read its installed help/public interface")
    slicer, node, rows = _slicer(), None, []
    try:
        node = slicer.cli.createNode(obj)
        if node is None:
            raise RuntimeError("Module did not create a CLI metadata node")
        node.SetAutoRun(False)
        # Slicer's public string description includes enum elements and step,
        # which the Python-wrapped per-parameter getters do not expose. Preserve
        # their literal text; comma-containing enum values cannot be split safely.
        details = {}
        for block in re.split(r"(?m)^    Parameter\s*$", node.GetModuleDescriptionAsString())[1:]:
            fields = dict(re.findall(r"(?m)^      (Name|Elements|Step|Units):[^\S\n]*(.*)$", block))
            if fields.get("Name"):
                details[fields["Name"]] = fields
        getters = {"name": "Name", "label": "Label", "description": "Description",
                   "type": "Type", "tag": "Tag", "channel": "Channel", "default": "Default",
                   "minimum": "Minimum", "maximum": "Maximum", "constraints": "Constraints",
                   "coordinate_system": "CoordinateSystem", "file_extensions": "FileExtensions"}
        for gi in range(node.GetNumberOfParameterGroups()):
            group_label = str(node.GetParameterGroupLabel(gi))
            if group and str(group).casefold() not in group_label.casefold():
                continue
            for pi in range(node.GetNumberOfParametersInGroup(gi)):
                row = {"group": group_label}
                for field, suffix in getters.items():
                    method = getattr(node, "GetParameter" + suffix, None)
                    row[field] = str(method(gi, pi)) if callable(method) else None
                if name and row["name"].casefold() != str(name).casefold():
                    continue
                if query and str(query).casefold() not in " ".join(str(v or "") for v in row.values()).casefold():
                    continue
                detail = details.get(row["name"], {})
                row["enum_values_text"] = detail.get("Elements") or None
                row["units"] = detail.get("Units") or None
                row["step"] = detail.get("Step") or None
                rows.append(row)
        result = _page(rows, offset, limit, 20)
        result.update(module=canonical, source="fresh installed CLI schema; not task current values",
                      module_version=str(node.GetModuleVersion()),
                      note="Null metadata is unavailable; enum_values_text is literal native text, not a parsed list")
        return result
    finally:
        if node is not None:
            slicer.mrmlScene.RemoveNode(node)


def values(parameter_node_id, names):
    """Read selected live fields without modifying a task's CLI parameter node."""
    node = _slicer().mrmlScene.GetNodeByID(str(parameter_node_id))
    if node is None or not node.IsA("vtkMRMLCommandLineModuleNode"):
        raise ValueError("An existing CLI parameter node ID is required")
    if isinstance(names, str) or not names or len(names) > 20:
        raise ValueError("Provide a list of 1-20 exact parameter names")
    known = {str(node.GetParameterName(g, p)) for g in range(node.GetNumberOfParameterGroups())
             for p in range(node.GetNumberOfParametersInGroup(g))}
    if any(n not in known for n in names):
        raise ValueError("Unknown parameter; inspect its canonical schema name")
    return {"parameter_node_id": node.GetID(), "status": node.GetStatusString(),
            "auto_run": bool(node.GetAutoRun()),
            "values": {n: str(node.GetParameterAsString(n)) for n in names}}
