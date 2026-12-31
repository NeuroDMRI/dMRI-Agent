"""Slicer-side case operations shared by the native panel and the authenticated Agent bridge."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
from xml.etree import ElementTree
import zipfile

import slicer
import vtk

from .case_preview import preview
from .case_store import CaseStore, clean


def library():
    # Deliberately outside the app, workspace and purgeable service state.
    root = Path(os.getenv("SLICER_AGENT_CASES_DIR") or Path.home() / "SlicerAgent Local Cases").expanduser()
    if not root.is_absolute():
        raise ValueError("Use an absolute local folder for SLICER_AGENT_CASES_DIR")
    return CaseStore(root)


def _describe(node):
    """Facts only. Do not infer anatomy from a node number, a filename or a shape."""
    if node.IsA("vtkMRMLSegmentationNode"):
        seg = node.GetSegmentation()
        count = seg.GetNumberOfSegments()
        names = [seg.GetNthSegment(i).GetName() or "?" for i in range(min(24, count))]
        return "seg", " · ".join(names)[:380] + (" …" if count > len(names) else "")
    if node.IsA("vtkMRMLVolumeNode"):
        image = node.GetImageData()
        kind = (
            "labels"
            if node.IsA("vtkMRMLLabelMapVolumeNode")
            else "dwi"
            if node.IsA("vtkMRMLDiffusionWeightedVolumeNode")
            else "image"
        )
        if not image:
            return kind, ""
        size = " × ".join(str(x) for x in image.GetDimensions())
        spacing = " × ".join(f"{x:.3g}" for x in node.GetSpacing())
        return kind, f"{size}   ·   {spacing} mm"
    if node.IsA("vtkMRMLModelNode"):
        mesh = node.GetMesh()
        if node.IsA("vtkMRMLFiberBundleNode"):
            return "fibers", str(mesh.GetNumberOfLines()) if mesh else ""
        return "mesh", str(mesh.GetNumberOfCells()) if mesh else ""
    if node.IsA("vtkMRMLMarkupsNode"):
        n = node.GetNumberOfControlPoints()
        return "marks", " · ".join(node.GetNthControlPointLabel(i) for i in range(min(n, 8)))
    if node.IsA("vtkMRMLTableNode"):
        t = node.GetTable()
        return "table", " · ".join(t.GetColumnName(i) or "?" for i in range(min(t.GetNumberOfColumns(), 10)))
    if node.IsA("vtkMRMLTransformNode"):
        return "transform", ""
    if node.IsA("vtkMRMLSequenceNode"):
        return "sequence", str(node.GetNumberOfDataNodes())
    return "other", node.GetClassName().removeprefix("vtkMRML").removesuffix("Node")


def _item(node):
    kind, detail = _describe(node)
    parent = node.GetTransformNodeID() if hasattr(node, "GetTransformNodeID") else None
    ref = (
        node.GetNodeReferenceID("referenceImageGeometryRef")
        if kind == "seg"
        else node.GetNodeReferenceID("SlicerAgent.source")
    )
    return dict(
        id=node.GetID(),
        name=node.GetName() or node.GetID(),
        cls=node.GetClassName(),
        kind=kind,
        detail=detail,
        label="",
        parent=parent,
        reference=ref,
    )


def catalog():
    nodes = [
        n
        for n in slicer.util.getNodesByClass("vtkMRMLStorableNode")
        if n.GetSaveWithScene()
        and not n.GetHideFromEditors()
        and not n.IsA("vtkMRMLCameraNode")
        and not n.IsA("vtkMRMLSceneViewNode")
    ]
    items = []
    for n in nodes:
        try:
            items.append(_item(n))
        except Exception:
            # An unknown plug-in node must not prevent the rest of the scene being saved.
            items.append(
                dict(
                    id=n.GetID(),
                    name=n.GetName() or n.GetID(),
                    cls=n.GetClassName(),
                    kind="other",
                    detail=n.GetClassName(),
                    label="",
                    parent=None,
                    reference=None,
                )
            )
    identity = [
        (
            n.GetID(),
            n.GetAddressAsString(""),
            n.GetMTime(),
            n.GetStorableModifiedTime() if hasattr(n, "GetStorableModifiedTime") else None,
        )
        for n in nodes
    ]
    return {"scene": sha256(repr(identity).encode()).hexdigest()[:24], "items": items}


def selection(items, ids):
    """The minimum set for scene placement includes all parent transforms, in order."""
    if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
        raise ValueError("Select one or more unique items")
    available = {r["id"]: r for r in items}
    ordered = {}
    for key in ids:
        chain = []
        while key and key not in ordered:
            if key not in available or key in chain:
                raise ValueError(
                    "Unknown item or unresolved transform. Check selection or save the full scene."
                )
            chain.append(key)
            key = available[key]["parent"]
        for key in reversed(chain):
            ordered[key] = available[key]
    return list(ordered.values())


@contextmanager
def _keep_destination():
    scene = slicer.mrmlScene
    url, root = scene.GetURL(), scene.GetRootDirectory()
    try:
        yield
    finally:
        scene.SetURL(url or "")
        scene.SetRootDirectory(root or "")


@contextmanager
def _preserve_storage(nodes):
    # Slicer's scene writer can associate newly created storage with the active project.
    scene = slicer.mrmlScene
    original = [(n, n.GetStorageNodeID()) for n in nodes]
    with _keep_destination():
        try:
            yield
        finally:
            for node, storage_id in original:
                if node.GetScene() and not storage_id and node.GetStorageNode():
                    new_storage = node.GetStorageNode()
                    node.SetAndObserveStorageNodeID(None)
                    if new_storage.GetScene():
                        scene.RemoveNode(new_storage)


def _slice_views(subset, items):
    """Restore usable slice views without copying any unselected background or overlay."""
    volumes = [r["id"] for r in items if subset.GetNodeByID(r["id"]).IsA("vtkMRMLVolumeNode")]
    if not volumes:
        return
    labels = [key for key in volumes if subset.GetNodeByID(key).IsA("vtkMRMLLabelMapVolumeNode")]
    images = [key for key in volumes if key not in labels]
    for active in slicer.util.getNodesByClass("vtkMRMLSliceCompositeNode"):
        tag = active.GetSingletonTag()
        view = slicer.mrmlScene.GetSingletonNode(tag, "vtkMRMLSliceNode") if tag else None
        if not view or not active.GetSaveWithScene():
            continue
        background = active.GetBackgroundVolumeID()
        foreground = active.GetForegroundVolumeID()
        label = active.GetLabelVolumeID()
        match = background in images or foreground in images or label in labels
        if background not in images:
            background = foreground if foreground in images else next(iter(images), None)
        layers = active.CreateNodeInstance()
        layers.SetSingletonTag(tag)
        subset.AddNode(layers)
        if background:
            layers.SetBackgroundVolumeID(background)
        if foreground in images and foreground != background:
            layers.SetForegroundVolumeID(foreground)
            layers.SetForegroundOpacity(active.GetForegroundOpacity())
        if labels:
            layers.SetLabelVolumeID(label if label in labels else labels[0])
            if label in labels:
                layers.SetLabelOpacity(active.GetLabelOpacity())
        camera = view.CreateNodeInstance()
        camera.CopyWithScene(view)
        camera.SetScene(subset)
        subset.AddNode(camera)
        camera.UpdateReferences()
        if not match:
            bounds = [0.0] * 6
            subset.GetNodeByID(background or labels[0]).GetRASBounds(bounds)
            center = [(a + b) / 2 for a, b in zip(bounds[::2], bounds[1::2])]
            camera.JumpSliceByCentering(*center)


def _fit_cameras(subset, items):
    """Use the working view direction, framing only the selected data in world coordinates."""
    box = vtk.vtkBoundingBox()
    for item in items:
        node = subset.GetNodeByID(item["id"])
        if not node.IsA("vtkMRMLDisplayableNode") or node.IsA("vtkMRMLTransformNode"):
            continue
        bounds = [0.0] * 6
        node.GetRASBounds(bounds)
        if all(a <= b for a, b in zip(bounds[::2], bounds[1::2])):
            box.AddBounds(bounds)
    if not box.IsValid():
        return
    combined = [0.0] * 6
    box.GetBounds(combined)
    for active in slicer.util.getNodesByClass("vtkMRMLCameraNode"):
        if not active.GetSingletonTag() or not active.GetSaveWithScene():
            continue
        camera = active.CreateNodeInstance()
        camera.SetSingletonTag(active.GetSingletonTag())
        subset.AddNode(camera)
        camera.GetCamera().DeepCopy(active.GetCamera())
        renderer = vtk.vtkRenderer()
        renderer.SetActiveCamera(camera.GetCamera())
        renderer.ResetCamera(combined)


def _selected_scene(items):
    """Build an isolated MRML scene. Never change SaveWithScene in the live project."""
    live = slicer.mrmlScene
    subset = slicer.vtkMRMLScene()
    live.CopyRegisteredNodesToScene(subset)
    # Markup measurements look up the length unit even during copying. Do not serialize
    # an active selection or replace the user's unit preferences when importing.
    settings = subset.AddNewNodeByClass("vtkMRMLSelectionNode")
    settings.SetSaveWithScene(False)
    unit = slicer.app.applicationLogic().GetSelectionNode().GetUnitNode("length")
    if unit:
        length = unit.CreateNodeInstance()
        length.CopyWithScene(unit)
        length.SetScene(subset)
        length.SetSaveWithScene(False)
        subset.AddNode(length)
        settings.SetUnitNodeID("length", length.GetID())
    sources = {}
    for item in items:
        node = live.GetNodeByID(item["id"])
        if not node or node.GetClassName() != item["cls"] or not node.GetSaveWithScene():
            raise ValueError("Scene changed. Refresh before saving.")
        sources[node.GetID()] = node
        if not node.IsA("vtkMRMLDisplayableNode"):
            continue
        for i in range(node.GetNumberOfDisplayNodes()):
            display = node.GetNthDisplayNode(i)
            if display and display.GetSaveWithScene():
                sources[display.GetID()] = display
                # Include only display resources, never follow a reference into another image.
                for method in ("GetColorNode", "GetVolumePropertyNode"):
                    resource = getattr(display, method, lambda: None)()
                    if resource and resource.GetSaveWithScene():
                        sources[resource.GetID()] = resource

    copies = []
    for source in sources.values():
        clone = source.CreateNodeInstance()
        clone.CopyWithScene(source)  # Keep IDs so the selected nodes still reference one another.
        clone.SetScene(subset)
        if clone.IsA("vtkMRMLStorableNode"):
            clone.SetAndObserveStorageNodeID(None)
        if subset.AddNode(clone) != clone or clone.GetID() != source.GetID():
            raise ValueError("Cannot copy the selected data")
        copies.append(clone)
    for clone in copies:
        # Drop links to omitted data before any writer allocates new IDs. Unresolved IDs
        # could otherwise bind to an unrelated node when the MRB is imported elsewhere.
        clone.UpdateReferences()
        if clone.IsA("vtkMRMLDisplayNode"):
            color = sources[clone.GetID()].GetColorNode()
            if color and not color.GetSaveWithScene() and color.GetSingletonTag():
                clone.SetAndObserveColorNodeID(color.GetID())
    for item in items:
        clone = subset.GetNodeByID(item["id"])
        if item["parent"] and clone.GetTransformNodeID() != item["parent"]:
            raise ValueError("Cannot copy the selected data")
        if item["reference"] in sources:
            role = "referenceImageGeometryRef" if item["kind"] == "seg" else "SlicerAgent.source"
            if clone.GetNodeReferenceID(role) != item["reference"]:
                raise ValueError("Cannot copy the selected data")
    _slice_views(subset, items)
    _fit_cameras(subset, items)
    return subset


def _bundle(path, items, full):
    if full:
        with _preserve_storage(slicer.util.getNodesByClass("vtkMRMLStorableNode")):
            if not slicer.util.saveScene(str(path), {}):
                raise ValueError("Could not save the scene")
    else:
        subset = _selected_scene(items)
        if not subset.WriteToMRB(str(path)):
            raise ValueError("Cannot save the selected data")
    with zipfile.ZipFile(path) as bundle:
        scenes = [p for p in bundle.namelist() if p.endswith(".mrml")]
        if not scenes or bundle.testzip():
            raise ValueError("Invalid scene archive")
        # Sequence data may contain nested scenes. Inspect the top-level scene only.
        with bundle.open(min(scenes, key=lambda n: n.count("/"))) as stream:
            ids = {node.get("id") for node in ElementTree.parse(stream).getroot()}
        if any(item["id"] not in ids for item in items):
            raise ValueError("Incomplete scene archive")


def save(*, scene, kind=None, title="", note="", case_id=None, ids=None, labels=None):
    if kind is None:
        kind = "scene" if ids is None else "selection"
    if kind == "items":
        kind = "selection"  # Older Agent requests still use this name.
    if kind not in ("selection", "scene") or (kind == "scene" and ids is not None):
        raise ValueError("Invalid save mode")
    current = catalog()
    if current["scene"] != scene:
        raise ValueError("Scene changed. Refresh before saving.")
    full = kind == "scene"
    items = current["items"] if full else selection(current["items"], ids)
    labels = labels or {}
    if set(labels) - {item["id"] for item in items}:
        raise ValueError("An option refers to an unselected item")
    for item in items:
        item["label"] = clean(labels.get(item["id"], ""))

    def write(directory):
        _bundle(directory / "scene.mrb", items, full)
        for item in items:
            item["_preview"] = preview(slicer.mrmlScene.GetNodeByID(item["id"]))
        return items

    return library().commit(title, note, case_id, kind, write)


def load(revision, ids=None):
    """Import copies. Never clear the scene, bind future saves to the archive or silently drop a transform."""
    store = library()
    info = store.get(revision)
    directory = store.verify(info)
    bundled = info["kind"] in ("scene", "selection")
    if bundled and ids is not None:
        raise ValueError("Load this scene as a whole")
    items = info["items"]
    if not bundled:
        # Legacy revisions were stored as separate data files.
        items = selection(items, [r["id"] for r in items] if ids is None else ids)
    scene = slicer.mrmlScene
    before = {scene.GetNthNode(i).GetID() for i in range(scene.GetNumberOfNodes())}
    added = {}
    with _keep_destination():
        try:
            if bundled:
                if slicer.util.loadScene(str(directory / "scene.mrb"), {"clear": False}) is False:
                    raise ValueError("Cannot load this scene")
            else:
                for item in items:
                    path = str(directory / item["path"])
                    props = {
                        "name": item["name"],
                        "show": False,
                        "singleFile": True,
                        "labelmap": item["cls"] == "vtkMRMLLabelMapVolumeNode",
                    }
                    n = slicer.util.loadNodeFromFile(path, item["reader"] or None, props)
                    if (
                        not n
                        or n.GetID() in before
                        or not n.IsA("vtkMRMLTransformNode" if item["kind"] == "transform" else item["cls"])
                    ):
                        raise ValueError("Could not restore the original node type")
                    if n.GetName() != item["name"]:
                        n.SetName(scene.GenerateUniqueName(item["name"]))
                    added[item["id"]] = n
                    if item["parent"]:
                        n.SetAndObserveTransformNodeID(added[item["parent"]].GetID())
                for item in items:
                    if item["reference"] in added:
                        role = "referenceImageGeometryRef" if item["kind"] == "seg" else "SlicerAgent.source"
                        added[item["id"]].SetNodeReferenceID(role, added[item["reference"]].GetID())
            new = [
                n
                for n in slicer.util.getNodesByClass("vtkMRMLStorableNode")
                if n.GetID() not in before and not n.GetHideFromEditors() and not n.IsA("vtkMRMLCameraNode")
            ]
            if info["kind"] == "selection":
                expected = Counter(r["cls"] for r in items)
                if expected - Counter(n.GetClassName() for n in new):
                    raise ValueError("Cannot load this scene")
            for n in new:
                st = n.GetStorageNode()
                if st and st.GetID() not in before:
                    n.SetAndObserveStorageNodeID(None)
                    if st.GetScene():
                        scene.RemoveNode(st)
            return dict(
                revision=revision,
                case_id=info["case_id"],
                title=info["title"],
                version=info["version"],
                kind=info["kind"],
                loaded=[{"id": n.GetID(), "name": n.GetName(), "cls": n.GetClassName()} for n in new],
            )
        except Exception:
            for i in reversed(range(scene.GetNumberOfNodes())):
                node = scene.GetNthNode(i)
                if node and node.GetID() not in before:
                    scene.RemoveNode(node)
            raise


def dispatch(action, **kw):
    """Only structured operations. Never accept storage paths or send images to a model."""
    if action == "scene":
        return catalog()
    if action == "list":
        history = library().history(kw.get("case_id"), kw.get("query", ""))
        for row in history:
            row.pop("note")
        return {"history": history}
    if action == "load":
        return load(**kw)
    if action == "save":
        info = save(**kw)
    elif action == "edit":
        info = library().edit(**kw)
    elif action == "inspect":
        info = library().get(**kw)
    else:
        raise ValueError("Unknown case action")
    info.pop("files")
    for entry in info["items"]:
        entry.pop("path", None)
    return info
