from pathlib import Path
import os, sys, json, hashlib, time, re, gzip, zipfile, traceback, xml.etree.ElementTree as ET
import vtk, slicer, qt, numpy as np

ROOT = Path(__file__).resolve().parent
APP = Path.home() / "Library/Application Support/dMRI Agent/app"
data_dir = Path.home() / "Documents/Slicer Sample Data"

sys.path.insert(0, str(ROOT))
BASE = ROOT.parents[1]
CACHE = BASE / ".cache/book-audit"
F = CACHE / "fixtures"
OUT = BASE / "dist/book-audit/runs"
BATCH = os.environ["BOOK_RUN"]
PLAN = json.loads((CACHE / (BATCH + ".json")).read_text())
WORK = CACHE / "work" / BATCH
PROMPTS = json.loads((ROOT / "prompts.json").read_text())
clock = time.monotonic()
panel = None
report = {"Slicer": str(slicer.app.applicationVersion)}


def clean(s):
    s = str(s).replace(str(WORK), "$WORK").replace(str(Path.home()), "$HOME")
    # Also scrub owner fields in listings and home paths in nested JSON.
    if Path.home().name:
        s = re.sub(r"\b" + re.escape(Path.home().name) + r"\b", "[local-user]", s)
    s = re.sub(
        r'(?i)(sk-[a-z0-9_-]{10,}|Bearer +[^\s"\']+|(?:data:image/\w+;base64,)?[A-Za-z0-9+/=]{500,})',
        "[redacted]",
        s,
    )
    return re.sub(
        r'(?i)((?:api[_-]?key|password|secret|authorization|token)\s*["\x27]?\s*[:=]\s*["\x27]?)[^",\s\x27]{7,}',
        r"\1[redacted]",
        s,
    )


def write_json(path, value, public=True):
    data = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    if public:
        data = clean(data)
    json.loads(data)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(data)
    tmp.replace(path)


def dump():
    write_json(D / "events.json", report)


def ts():
    return round(time.monotonic() - clock, 3)


def log(*items):
    with (CACHE / (BATCH + ".txt")).open("a") as f:
        print(ts(), clean(" ".join(map(str, items)))[:320], file=f)


def step(ms=100):
    until = time.monotonic() + ms / 1000
    while time.monotonic() < until:
        qt.QCoreApplication.processEvents(qt.QEventLoop.AllEvents, 15)
        time.sleep(0.018)


def wait(fn, secs=45):
    deadline = time.monotonic() + secs
    while not fn():
        if time.monotonic() > deadline:
            raise TimeoutError()
        step()


def digest(src):
    return hashlib.sha256(
        memoryview(slicer.util.arrayFromVolume(src)).cast("B")
    ).digest()


def get_ct():
    sample = data_dir / "hymCT.mrb"
    with zipfile.ZipFile(sample) as z:
        (vol,) = [m for m in z.infolist() if m.filename.lower().endswith(".nrrd")]
        assert (vol.CRC, vol.file_size) == (3240709788, 71766191)
        header, b = z.read(vol).split(b"\n\n", 1)
        metadata = dict(
            s.split(": ", 1)
            for s in header.decode("ascii", errors="ignore").splitlines()
            if ": " in s
        )
        assert (
            metadata["space"] == "left-posterior-superior"
            and metadata["type"] == "short"
            and metadata["endian"] == "little"
            and metadata["encoding"] == "gzip"
        )
        shape = tuple(int(s) for s in metadata["sizes"].split())[::-1]
        assert shape == (254, 512, 512)
        vec = lambda s: np.fromstring(s.strip("()"), sep=",")
        m = np.eye(4)
        m[:3, :3] = np.stack(
            [vec(s) for s in re.findall(r"\([^)]*\)", metadata["space directions"])],
            axis=1,
        )
        m[:3, 3] = vec(metadata["space origin"])
        m[:2, :] *= -1
        a = np.frombuffer(gzip.decompress(b), dtype="<i2").reshape(shape)
        saved = ET.fromstring(
            z.read(next(n for n in z.namelist() if n.endswith(".mrml")))
        )
        red = next(
            n for n in saved if n.tag == "Slice" and n.get("layoutName") == "Red"
        )
        display = next(n for n in saved if n.tag == "VolumeDisplay")
        zoff = float(red.get("sliceToRAS").split()[11])
        window = float(display.get("window"))
        level = float(display.get("level"))
    source = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLScalarVolumeNode", "Public CT")
    slicer.util.updateVolumeFromArray(source, a)
    source.SetIJKToRASMatrix(slicer.util.vtkMatrixFromArray(m))
    source.CreateDefaultDisplayNodes()
    report.update(
        dataset="hymCT.mrb",
        shape_ijk=list(a.shape[::-1]),
        start="Saved Red axial plane, original display window",
        window=window,
        level=level,
    )
    return source, zoff, window, level


def init():
    global panel
    assert not any(
        os.environ.get(k)
        for k in (
            "DMRI_AGENT_APP_DIR",
            "DMRI_AGENT_INSTALL_CONFIG",
            "DMRI_MODEL_CONFIG",
            "PROBE_FIXTURE",
        )
    )
    assert not slicer.mrmlScene.GetNumberOfNodesByClass("vtkMRMLVolumeNode")
    wait(lambda: hasattr(slicer.modules, "dmriagentslicer"), 20)
    plugin = slicer.modules.dmriagentslicer
    assert (
        Path(str(plugin.path)).resolve()
        == APP / "slicer_extension/DMRIAgentSlicer/DMRIAgentSlicer.py"
    )
    assert hasattr(slicer, "_dmri_agent_user_startup_bootstrap_state")
    slicer.util.selectModule("DMRIAgentSlicer")
    panel = plugin.widgetRepresentation().self()
    assert panel.runtime_manager.config.app_dir == APP
    assert str(panel.runtime_manager.config.source) == str(
        Path.home() / ".config/dmri-agent/install.json"
    )
    wait(lambda: getattr(panel, "_profiles_loaded", False), 50)
    selected = str(panel.llm_mode_combo.itemData(panel.llm_mode_combo.currentIndex))
    profile = panel._model_profiles[selected]
    assert selected == "deepseek" and profile["model"] == "deepseek-flash"
    assert panel._model_ready and panel._vision_enabled and panel._service_ready
    assert (
        json.loads((APP / "config/models.json").read_text())["profiles"]["deepseek"][
            "base_url"
        ]
        == "https://api.deepseek.com"
    )
    report["build_sha256"] = hashlib.sha256(
        (APP / "RELEASE_MANIFEST.json").read_bytes()
    ).hexdigest()
    report.update(
        version=(APP / "VERSION").read_text().strip(),
        profile=selected,
        model=profile["model"],
        installed=True,
        via="Normal Slicer startup, installed panel",
    )
    assert report["version"] == (BASE / "VERSION").read_text().strip()
    log("ready", report["Slicer"], report["version"], report["model"])


def send():
    panel.prompt_edit.setPlainText(prompt)
    step()
    assert panel.send_button.enabled
    panel.send_button.click()
    assert panel.logic.session
    server = panel.logic.scene_server
    comp = server._authorization.computer
    assert server.computer_enabled and bool(server.hybrid_enabled) == hybrid
    provider = Path(sys.modules[comp.__class__.__module__].__file__).resolve()
    assert provider.is_relative_to(APP)
    report["provider"] = str(provider.relative_to(APP))
    log("sent", tag)
    return comp


def ids():
    return {n.GetID() for n in slicer.util.getNodesByClass("vtkMRMLNode") if n.GetID()}


def overview():
    nodes = []
    for n in slicer.util.getNodesByClass("vtkMRMLStorableNode"):
        cl = n.GetClassName()
        if any(
            k in cl
            for k in (
                "SubjectHierarchy",
                "ColorTable",
                "ColorNode",
                "SceneView",
                "Interaction",
                "ClipNode",
            )
        ):
            continue
        d = dict(name=n.GetName(), id=n.GetID(), type=cl)
        if n.IsA("vtkMRMLTransformableNode"):
            d["transform"] = n.GetTransformNodeID()
        if n.IsA("vtkMRMLVolumeNode") and n.GetImageData():
            d.update(
                shape=n.GetImageData().GetDimensions(),
                spacing=n.GetSpacing(),
                range=n.GetImageData().GetScalarRange(),
            )
        if n.IsA("vtkMRMLSegmentationNode"):
            d["segments"] = n.GetSegmentation().GetNumberOfSegments()
        if n.IsA("vtkMRMLMarkupsNode"):
            d["points"] = n.GetNumberOfControlPoints()
        if n.IsA("vtkMRMLModelNode") and n.GetPolyData():
            d["cells"] = n.GetPolyData().GetNumberOfCells()
        if n.IsA("vtkMRMLTransformNode") and n.IsLinear():
            m = vtk.vtkMatrix4x4()
            n.GetMatrixTransformToParent(m)
            d["matrix"] = slicer.util.arrayFromVTKMatrix(m).tolist()
        nodes.append(d)
    layout = slicer.app.layoutManager()
    w = layout.sliceWidget("Red")
    return dict(
        nodes=nodes,
        offset=w.sliceLogic().GetSliceOffset(),
        fov=w.mrmlSliceNode().GetFieldOfView(),
        slice_spacing=w.sliceLogic().GetLowestVolumeSliceSpacing()[2],
        layout=layout.layout,
    )


def setup(case):
    layout = slicer.app.layoutManager()
    layout.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    if case == "1.2":
        import shutil

        cache = WORK / "sample-cache"
        cache.mkdir(exist_ok=True)
        shutil.copyfile(F / "MR-head.nrrd", cache / "MR-head.nrrd")
        slicer.mrmlScene.GetCacheManager().SetRemoteCacheDirectory(str(cache))
        report["cache"] = "isolated MRHead, prefilled from SHA-verified official sample"
    if case in ["1.3", "1.3a", "1.2", "3.1"] or case in ["1.1a", "1.1b", "1.2a"]:
        return {}
    if case in ["2.2", "2.3", "2.5"]:
        import anatomy

        nodes = anatomy.prepare(case, F)
        if case == "2.2" and row.get("swiss"):
            atlas = (
                Path(os.environ["BOOK_SWISS_CLI"]) / "SwissSkullStripperDefaultAtlas"
            )
            nodes["atlas"] = slicer.util.loadVolume(
                str(atlas / "atlasImage.mha"), {"name": "Swiss official atlas T1"}
            )
            nodes["atlas_mask"] = slicer.util.loadLabelVolume(
                str(atlas / "atlasMask.mha"),
                {"name": "Swiss official atlas brain mask"},
            )
            slicer.util.setSliceViewerLayers(
                background=nodes["patient"], foreground=None, label=None, fit=True
            )
            report["additional_module"] = "SwissSkullStripper 34627 (isolated)"
        return nodes
    if case.startswith("3."):
        import diffusion

        data = diffusion.prepare(case, F)
        if case == "3.5":
            data["baseline"] = slicer.util.loadVolume(
                str(CACHE / "diffusion/Baseline.nrrd"), {"name": "Baseline"}
            )
        if case == "3.7":
            bg = data.get("fa")
        else:
            bg = data.get("baseline") or data.get("dwi") or data.get("dti")
        if bg:
            slicer.util.setSliceViewerLayers(background=bg, fit=True)
        return data
    if case.startswith("4."):
        import registration

        return registration.prepare(case, F)
    if case in ("2.4", "2.4p", "2.6"):
        n, z, ww, wl = get_ct()
    else:
        name = "MR-head.nrrd" if case == "1.1" else "CT-brain.nrrd"
        n = slicer.util.loadVolume(str(F / name))
        z = None
        report["dataset"] = name
    slicer.util.setSliceViewerLayers(background=n, fit=True)
    slicer.util.resetSliceViews()
    slicer.util.resetThreeDViews()
    if z is not None:
        n.GetDisplayNode().AutoWindowLevelOff()
        n.GetDisplayNode().SetWindowLevel(ww, wl)
        layout.sliceWidget("Red").sliceLogic().SetSliceOffset(z)
    ret = {"source": n}
    if case == "2.7":
        m = vtk.vtkMatrix4x4()
        n.GetIJKToRASMatrix(m)
        c = m.MultiplyPoint([i / 2 for i in n.GetImageData().GetDimensions()] + [1.0])
        pts = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLMarkupsFiducialNode", "A and B"
        )
        pts.CreateDefaultDisplayNodes()
        for i, label in enumerate(["A", "B"]):
            pts.AddControlPoint(
                vtk.vtkVector3d(c[0] + (i - 0.5) * 30, c[1] + (i - 0.5) * 40, c[2]),
                label,
            )
        ret["points"] = pts
    return ret


def view(name, stem):
    from DMRIAgentLib.computer_use import capture

    lm = slicer.app.layoutManager()
    w = (
        lm.threeDWidget(0).threeDView()
        if name == "3D"
        else lm.sliceWidget(name).sliceView()
    )
    if w and w.isVisible():
        (D / (stem + ".png")).write_bytes(capture(w)[0])


def measure(inputs):
    result = {}
    for key, n in inputs.items():
        if (
            not hasattr(n, "IsA")
            or not n.IsA("vtkMRMLVolumeNode")
            or not n.GetImageData()
        ):
            continue
        try:
            a = slicer.util.arrayFromVolume(n)
            m = vtk.vtkMatrix4x4()
            n.GetIJKToRASMatrix(m)
            result[key] = [
                hashlib.sha256(
                    memoryview(np.ascontiguousarray(a)).cast("B")
                ).hexdigest(),
                slicer.util.arrayFromVTKMatrix(m).tolist(),
                n.GetTransformNodeID(),
            ]
        except Exception:
            continue
    return result


def safe_result(v):
    raw = v.get("output", "")
    try:
        r = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        r = raw
    if isinstance(r, dict) and isinstance(r.get("image"), dict):
        im = r["image"]
        r = {
            "capture": im.get("capture", {}),
            "asset_id": im.get("asset_id"),
            "volatile": im.get("volatile"),
        }
    return (
        r
        if len(str(r)) < 14000
        else {"truncated": True, "head": str(r)[:10240], "tail": str(r)[-2000:]}
    )


def decide(tool, args, index):
    if tool == "share_slicer_views":
        # This test window contains only authorized public or synthetic fixtures.
        return True
    if tool == "slicer_case" and set(args) <= {"query", "section"}:
        return True
    if tool == "slicer_manual" and set(args) <= {"query", "module", "section"}:
        return True
    if report.get("approval_mode") != "auto" and tool in [
        "slicer_grow",
        "slicer_edit",
        "slicer_view",
        "slicer_module",
        "slicer_batch",
    ]:
        return True
    if tool == "run_slicer_module" and args.get("action") in ["inspect", "list"]:
        return True
    if tool in ["load_protocol", "load_protocol_resource", "mcp_slicer_list_nodes"]:
        return True
    if tool == "plan":
        return True
    record = dict(case=tag, index=index, tool=tool, args=args)
    digest = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()[
        :16
    ]
    path = CACHE / (BATCH + ".decision")
    q = CACHE / (BATCH + ".pending")
    write_json(q, dict(hash=digest, **record), False)
    log("review", tag, digest, tool)
    limit = time.monotonic() + 310
    answer = False
    while time.monotonic() < limit:
        if path.exists():
            value = path.read_text().strip()
            path.unlink(missing_ok=True)
            if value in ("yes " + digest, "no " + digest):
                answer = value.startswith("yes")
                break
        if (CACHE / (BATCH + ".stop")).exists():
            break
        if not panel.pending_approval:
            report.setdefault("unmatched_approvals", []).append(
                {"at": ts(), "name": tool}
            )
            q.unlink(missing_ok=True)
            return None
        step(220)
    q.unlink(missing_ok=True)
    return answer


def run():
    global report, tag, prompt, D, hybrid, clock
    clock = time.monotonic()
    tag = row["case"]
    prompt = row.get("prompt", PROMPTS[tag])
    hybrid = True
    D = OUT / row.get("id", tag)
    D.mkdir(exist_ok=False)
    report = {
        **bootstrap,
        "case": tag,
        "prompt": prompt,
        "batch": BATCH,
        "max_calls": row.get("max_calls", 42),
        "hybrid": hybrid,
        "events": [],
        "usage": [],
        "approvals": [],
        "errors": [],
        "answer": "",
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    log("start", tag, "hybrid", hybrid)
    dump()
    ctx = {"out": D}
    inputs = setup(tag)
    ctx.update(inputs=inputs, require_both_scalars=True)
    slicer.util.selectModule("DMRIAgentSlicer")
    step(450)
    ctx["before"] = ids()
    initial = measure(inputs)
    report["initial"] = overview()
    report["input_digest"] = initial
    if tag.startswith("2.") and (ROOT / "anatomy.py").exists():
        import anatomy

        if hasattr(anatomy, "snapshot"):
            try:
                ctx["baseline"] = anatomy.snapshot(inputs)
            except Exception as e:
                log("baseline error", repr(e))
    if inputs:
        try:
            view("Red", "before")
        except Exception as e:
            log("view error", repr(e))
    report["setup_s"] = ts()
    dump()
    assert not hasattr(panel, "computer_box") and not hasattr(panel, "hybrid_box")
    report["automatic_tool_choice"] = True
    selector = panel.approval_mode_combo
    report["default_approval"] = str(selector.itemData(selector.currentIndex))
    required = row.get("approval", "auto")
    if required == "auto":
        assert report["default_approval"] == "auto"
    else:
        selector.setCurrentIndex(selector.findData(required))
    assert str(selector.itemData(selector.currentIndex)) == required
    report["approval_mode"] = required
    selector.grab().save(str(D / "approval-mode.png"))
    if not row.get("skip_panel_image"):
        panel.prompt_edit.parentWidget().grab().save(str(D / "composer.png"))
    selector.enabled = False
    panel.approval_card.setAttribute(qt.Qt.WA_TransparentForMouseEvents, True)
    previous = panel.handle_event
    requests = []
    starts = {}

    def event(p):
        kind = p.get("type")
        v = p.get("value")
        if kind == "tool_review" and isinstance(v, dict):
            report.setdefault("reviews", []).append(dict(t=ts(), **v))
            log(
                "reviewed",
                tag,
                v.get("name"),
                v.get("risk"),
                v.get("decision"),
                v.get("elapsed"),
            )
            dump()
        elif kind in (
            "tool_call_request",
            "tool_call",
            "tool_call_start",
        ) and isinstance(v, dict):
            name = v.get("name") or "?"
            args = v.get("args") or {}
            if kind == "tool_call_start":
                item = dict(
                    t=ts(),
                    name=name,
                    args=args,
                    call_id=v.get("callId") or v.get("call_id") or "",
                )
                starts[v.get("callId") or v.get("call_id") or ""] = item
                report["events"].append(item)
                log(
                    "call",
                    tag,
                    len(report["events"]),
                    name,
                    args.get("action")
                    or args.get("module")
                    or args.get("stage")
                    or args.get("section")
                    or "",
                )
                dump()
            else:
                requests.append((name, args, ts()))
                report.setdefault("requests", []).append(
                    {
                        "name": name,
                        "args": args,
                        "t": ts(),
                        "id": v.get("callId") or v.get("call_id") or "",
                    }
                )
        elif kind in ("tool_call_response", "tool_response") and isinstance(v, dict):
            key = v.get("callId") or v.get("call_id") or ""
            if key not in starts:
                item = {
                    "call_id": key,
                    "name": v.get("name"),
                    "t": ts(),
                    "not_started": True,
                }
                report["events"].append(item)
            else:
                item = starts[key]
            item.update(end=ts(), result=safe_result(v))
            item["seconds"] = round(item["end"] - item["t"], 3)
            raw = str(item["result"])
            item["failed"] = bool(
                raw.startswith("[error]")
                or "'ok': False" in raw
                or "Traceback (most recent call last)" in raw
            )
            if item["failed"]:
                log("returned error", tag, raw[:188])
            dump()
        elif kind == "content" and isinstance(v, str):
            report["answer"] += v
        elif kind == "usage" and isinstance(v, dict):
            report["usage"].append(
                dict(
                    t=ts(),
                    **{
                        k: s
                        for k, s in v.items()
                        if k == "source" or isinstance(s, (int, float))
                    },
                )
            )
        elif kind == "error":
            report["errors"].append(clean(str(v))[:1300])
            log("agent error", tag, str(v)[:240])
        elif kind == "user_input_requested":
            report["question"] = str(v)[:2000]
        elif kind == "finished":
            report["finish"] = (v or {}).get("reason", "finished")
        return previous(p)

    panel.handle_event = event
    try:
        comp = send()
        while panel._awaiting_response or panel.pending_approval:
            if (
                len(report["events"]) >= row.get("max_calls", 42)
                or "question" in report
                or ts() - sum(a["decision"] - a["t"] for a in report["approvals"]) > 480
                or (CACHE / (BATCH + ".stop")).exists()
            ):
                report["stopped"] = "requested input or test limit"
                panel.on_cancel_turn()
                step(280)
                break
            if panel.pending_approval:
                if panel.pending_approval.get("type") == "plan":
                    name, args, asked = "plan", {}, ts()
                else:
                    name, args, asked = requests[-1]
                i = len(report["approvals"]) + 1
                if name == "share_slicer_views" or panel.target_preview.isVisible():
                    panel.approval_card.grab().save(str(D / f"approval-{i}.png"))
                allowed = decide(name, args, i)
                report["approvals"].append(
                    dict(name=name, allow=allowed, t=asked, decision=ts(), args=args)
                )
                if allowed is None:
                    continue
                if allowed:
                    panel.approve_button.click()
                else:
                    panel.reject_button.click()
                dump()
            step()
        step(320)
        report["finished"] = not panel._awaiting_response
        report["elapsed_s"] = ts()
        report["final"] = overview()
        report["inputs_unchanged"] = initial == measure(inputs)
        report["input_after"] = measure(inputs)
        for k in ["Red", "3D", "Green", "Yellow"]:
            try:
                if inputs or report["final"]["nodes"]:
                    view(k, "after-" + k)
            except Exception as e:
                log("view unavailable", k, str(e))
        report["provider_counts"] = {
            "draft": int(comp.voxels or 0),
            "targets": list(comp.ct.nodes),
        }
        dump()
        if comp.ct.nodes:
            report["ct_masks"] = {}
            for key, (n, sid, _) in comp.ct.nodes.items():
                a = slicer.util.arrayFromSegmentBinaryLabelmap(n, sid, comp.ct.source)
                report["ct_masks"][key] = {
                    "voxels": int(a.sum()),
                    "layers": int(a.any(axis=(1, 2)).sum()),
                    "sha256": hashlib.sha256(np.packbits(a)).hexdigest(),
                }
        check = ROOT / (
            {"1": "intro", "2": "anatomy", "3": "diffusion", "4": "registration"}[
                tag[0]
            ]
            + ".py"
        )
        ctx.update(
            events=report["events"],
            answer=report["answer"],
            work=WORK,
            initial=report["initial"],
            final=report["final"],
        )
        if check.exists() and tag not in ("1.1a", "1.1b", "1.2a", "2.4p"):
            mod = __import__(check.stem)
            if hasattr(mod, "verify"):
                report["validation"] = mod.verify(tag, ctx)
        report["completed"] = True
        dump()
        log(
            "done",
            tag,
            len(report["events"]),
            len(report["usage"]),
            str(report.get("validation", {}).get("verdict", "recorded")),
        )
    finally:
        panel.handle_event = previous
        selector.enabled = True
        panel._reset_chat()
        step(400)


def startup():
    global bootstrap, row
    init()
    bootstrap = dict(report)
    for ix, row in enumerate(PLAN):
        if ix:
            slicer.mrmlScene.Clear(0)
            step(500)
        try:
            if row["case"] == "1.3a":
                from DICOMLib import DICOMUtils

                with DICOMUtils.TemporaryDICOMDatabase(
                    str(CACHE / "state" / BATCH / "tempDicom")
                ):
                    run()
            else:
                run()
        except Exception as e:
            x = clean(traceback.format_exc())[-2000:]
            log("exception", row["case"], repr(e), x[-200:])
            if "D" in globals() and report.get("case") == row["case"]:
                report["test_error"] = x
                dump()
            if panel.logic.session:
                panel._reset_chat()
        if (CACHE / (BATCH + ".stop")).exists():
            break
    log("batch finished", BATCH)


try:
    startup()
except BaseException as e:
    log("fatal", repr(e), clean(traceback.format_exc())[-240:])
    slicer.util.exit(1)
else:
    slicer.util.exit(0)
