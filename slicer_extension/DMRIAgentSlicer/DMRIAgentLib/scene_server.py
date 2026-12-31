from __future__ import annotations

import hmac
import inspect
import json
import os
import socket
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, urlparse, urlunparse


_READ_ONLY_SCENE_PATHS = frozenset(
    {
        b"/mrml/names",
        b"/mrml/ids",
        b"/mrml/properties",
        b"/screenshot",
        b"/slice",
        b"/threeD",
    }
)


def _dwi_properties(node):
    """Read typed metadata directly. Slicer's text parser cannot parse gradient arrays."""
    import numpy as np
    from vtk.util.numpy_support import vtk_to_numpy

    image = node.GetImageData()
    props = {
        "ID": node.GetID(),
        "ClassName": node.GetClassName(),
        "Name": node.GetName(),
        "ParentTransformNodeID": node.GetTransformNodeID(),
        "Dimensions": list(image.GetDimensions()) if image else None,
        "Spacing": list(node.GetSpacing()),
        "Origin": list(node.GetOrigin()),
        "Components": image.GetNumberOfScalarComponents() if image else 0,
    }
    gradients, bvals = node.GetDiffusionGradients(), node.GetBValues()
    props["GradientCount"] = gradients.GetNumberOfTuples() if gradients else 0
    if bvals and bvals.GetNumberOfTuples():
        b = vtk_to_numpy(bvals).ravel()
        if np.isfinite(b).all():
            props["BaselineCountBelow100"] = int(np.sum(b < 100))
            weighted = b[b >= 100]
            if weighted.size:
                props["DiffusionBValueRange"] = [float(weighted.min()), float(weighted.max())]
    return props


def _tract_metadata(node):
    """Summarize live MRML links. Names and streamline counts do not imply provenance."""
    def linked(owner, role, expected):
        ref = owner.GetNodeReference("SlicerAgent." + role) if owner else None
        return ref if ref and ref.IsA(expected) else None

    def dwi_id(owner):
        dwi = linked(owner, "dwi", "vtkMRMLDiffusionWeightedVolumeNode")
        return dwi.GetID() if dwi else None

    direct = dwi_id(node)
    if node.IsA("vtkMRMLLabelMapVolumeNode"):
        return {"dwi_id": direct} if direct else {}

    source = linked(node, "source", "vtkMRMLFiberBundleNode")
    mask = linked(node, "brainMask", "vtkMRMLLabelMapVolumeNode")
    tract = node.GetAttribute("SlicerAgent.tract")
    side = node.GetAttribute("SlicerAgent.side")
    poly = node.GetPolyData()
    info = {"lines": poly.GetNumberOfLines() if poly else 0, "kind": "unverified"}
    # Keep an orphaned candidate identifiable after deleting its source node.
    if source or tract or side or node.GetNodeReferenceID("SlicerAgent.source") or node.GetAttribute("SlicerAgent.selection"):
        info["kind"] = "candidate"
        if source:
            info["source_id"] = source.GetID()
        if tract and len(tract) <= 32 and tract.isascii() and tract.replace("-", "").isalnum():
            info["bundle"] = tract
        if side in ("left", "right", "both"):
            info["side"] = side
    elif direct:
        info["kind"] = "whole_brain"

    if mask:
        info["reference_id"] = mask.GetID()
    upstream, mask_dwi = dwi_id(source), dwi_id(mask)
    if len({v for v in (direct, upstream, mask_dwi) if v}) > 1:
        info["dwi_conflict"] = True
        if info["kind"] == "whole_brain":
            info["kind"] = "unverified"
    elif direct or upstream:
        info["dwi_id"] = direct or upstream
    return info


def capture_rendered_slice(request: bytes) -> tuple[bytes, bytes]:
    """Capture the actual slice view, including segmentation and model actors."""
    import qt
    import slicer

    query = parse_qs(urlparse(request.decode("utf-8")).query)
    manager = slicer.app.layoutManager()
    requested = query.get("view", ["red"])[0].strip().lower()
    name = next((name for name in manager.sliceViewNames() if name.lower() == requested), None)
    widget = manager.sliceWidget(name) if name else None
    if widget is None:
        raise ValueError("Requested slice view is not available in the current layout")
    logic = widget.sliceLogic()
    node = widget.mrmlSliceNode()
    orientation = query.get("orientation", [""])[0].strip().lower()
    if orientation:
        setters = {"axial": node.SetOrientationToAxial, "sagittal": node.SetOrientationToSagittal,
                   "coronal": node.SetOrientationToCoronal}
        if orientation not in setters:
            raise ValueError("Unsupported slice orientation")
        if node.GetOrientationString().lower() != orientation:
            setters[orientation]()
            logic.FitSliceToBackground()
    if "offset" in query:
        # Zero is a valid physical position, not an omitted option.
        logic.SetSliceOffset(float(query["offset"][0]))
    view = widget.sliceView()
    view.forceRender()
    pixmap = view.grab()
    if "size" in query:
        size = int(query["size"][0])
        if size <= 0:
            raise ValueError("Screenshot size must be positive")
        if max(pixmap.width(), pixmap.height()) > size:
            pixmap = pixmap.scaled(size, size, qt.Qt.KeepAspectRatio, qt.Qt.SmoothTransformation)
    encoded = qt.QByteArray()
    buffer = qt.QBuffer(encoded)
    buffer.open(qt.QIODevice.WriteOnly)
    if not pixmap.save(buffer, "PNG"):
        raise RuntimeError("Unable to encode slice screenshot")
    return encoded.data(), b"image/png"


class RevocableSceneAuthorization:
    """One session-scoped credential that can be invalidated before shutdown.

    Slicer 5.12 keeps accepted request communicators alive when its listening
    socket is stopped.  Those communicators retain their request handler, so
    the authorization state must be shared with every handler and explicitly
    revoked instead of relying on socket shutdown alone.
    """

    def __init__(self, auth_token: str) -> None:
        token = str(auth_token or "").strip()
        if len(token) < 32 or not token.isascii() or not token.isalnum():
            raise ValueError("Slicer scene authorization token is invalid")
        self._token = token.encode("ascii")
        self._active = True
        self.computer = None
        self.computer_enabled = False
        self.hybrid_enabled = False
        self._lock = threading.Lock()

    def permits(self, supplied_token: bytes) -> bool:
        with self._lock:
            return self._active and hmac.compare_digest(supplied_token, self._token)

    def revoke(self) -> None:
        with self._lock:
            self._active = False
            self._token = b""
            self.computer_enabled = False
            self.hybrid_enabled = False
            self.computer = None


class AuthenticatedSlicerRequestHandler:
    """Expose only the Agent's authenticated, minimal Slicer HTTP surface."""

    def __init__(
        self,
        auth_token: str | RevocableSceneAuthorization,
        delegate: Any,
    ) -> None:
        self._authorization = (
            auth_token
            if isinstance(auth_token, RevocableSceneAuthorization)
            else RevocableSceneAuthorization(auth_token)
        )
        self._delegate = delegate

    def revoke(self) -> None:
        self._authorization.revoke()

    def _authorized_suffix(self, method: str, uri: bytes, request_body: bytes) -> bytes | None:
        try:
            parsed = urlparse(uri)
            path = parsed.path
        except (TypeError, ValueError):
            return None
        marker = b"/slicer/"
        if not path.startswith(marker):
            return None
        token_end = path.find(b"/", len(marker))
        if token_end < 0:
            return None
        supplied_token = path[len(marker) : token_end]
        if not self._authorization.permits(supplied_token):
            return None
        suffix = path[token_end:]
        if suffix == b"/computer":
            return suffix if (self._authorization.computer_enabled and method == "POST"
                              and 0 < len(request_body) <= 4096) else None
        if self._authorization.computer_enabled and not self._authorization.hybrid_enabled:
            return None
        if suffix == b"/exec":
            return suffix if method == "POST" and bool(request_body) else None
        if suffix in _READ_ONLY_SCENE_PATHS:
            return suffix if method == "GET" else None
        return None

    def canHandleRequest(
        self,
        method: str,
        uri: bytes,
        requestBody: bytes,
        **_kwargs,
    ) -> float:
        return 1.0 if self._authorized_suffix(method, uri, requestBody) is not None else 0.0

    def handleRequest(
        self,
        method: str,
        uri: bytes,
        requestBody: bytes,
    ) -> tuple[bytes, bytes]:
        suffix = self._authorized_suffix(method, uri, requestBody)
        if suffix is None:
            # The WebServer normally turns a zero-confidence request into 404.
            # Keep a defense-in-depth check in case it invokes us directly.
            raise RuntimeError("Slicer scene request was not authorized")
        if suffix == b"/computer":
            result = self._authorization.computer.handle(requestBody)
            return b"application/json", json.dumps(result, allow_nan=False).encode("utf-8")
        parsed = urlparse(uri)
        delegated_uri = urlunparse(parsed._replace(path=b"/slicer" + suffix))
        if suffix == b"/exec" and self._authorization.hybrid_enabled:
            from .slicer_agent import bind
            with bind(self._authorization.computer):
                return self._delegate.handleRequest(method, delegated_uri, requestBody)
        return self._delegate.handleRequest(method, delegated_uri, requestBody)


@dataclass(frozen=True)
class SceneServerSnapshot:
    active: bool
    port: int
    message: str


def scene_port_from_environment(environ, default: int = 2016) -> int:
    raw = environ.get("DMRI_SLICER_SCENE_PORT") or default
    try:
        port = int(raw)
    except (TypeError, ValueError):
        return default
    return port if 1 <= port <= 65535 else default


def scene_port_available(port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            # Match Slicer's POSIX listener: closed sessions may leave TIME_WAIT
            # connections. Windows reuse can share an active port, so avoid it.
            if os.name != "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


class SceneServerController:
    """Own the loopback Slicer scene server for one visible Agent session."""

    def __init__(
        self,
        *,
        port: int,
        server_factory: Optional[
            Callable[[int, RevocableSceneAuthorization], Any]
        ] = None,
        port_checker: Callable[[int], bool] = scene_port_available,
    ) -> None:
        self.port = port
        self._factory = server_factory or self._slicer_server_factory
        self._port_checker = port_checker
        self._server: Any = None
        self._authorization: Optional[RevocableSceneAuthorization] = None
        self._message = "Local scene access is inactive."

    def snapshot(self) -> SceneServerSnapshot:
        return SceneServerSnapshot(
            active=self._server is not None,
            port=self.port,
            message=self._message,
        )

    def start(self, *, auth_token: str) -> SceneServerSnapshot:
        token = str(auth_token or "").strip()
        if len(token) < 32 or not token.isascii() or not token.isalnum():
            raise RuntimeError("Private Slicer scene authorization is unavailable.")
        if self._server is not None:
            if self._authorization is None or not self._authorization.permits(
                token.encode("ascii")
            ):
                raise RuntimeError("Slicer scene authorization changed while the server was active.")
            return self.snapshot()
        if not self._port_checker(self.port):
            raise RuntimeError(
                f"Local scene port 127.0.0.1:{self.port} is already in use. "
                "Stop the other Slicer Agent session or choose a different scene port."
            )
        authorization = RevocableSceneAuthorization(token)
        server = None
        try:
            server = self._factory(self.port, authorization)
            server.start()
        except Exception:
            authorization.revoke()
            if server is not None:
                try:
                    server.stop()
                except Exception:
                    pass
            raise
        self._server = server
        self._authorization = authorization
        self._message = f"Local scene access active on 127.0.0.1:{self.port}."
        return self.snapshot()

    @property
    def computer_enabled(self):
        return bool(self._authorization and self._authorization.computer_enabled)

    @property
    def hybrid_enabled(self):
        return bool(self._authorization and self._authorization.hybrid_enabled)

    def set_computer_use(self, enabled, *, hybrid=False):
        from .computer_use import SlicerComputer
        auth = self._authorization
        if auth is None:
            raise RuntimeError("Start a Slicer session first.")
        if enabled and auth.computer is None:
            auth.computer = SlicerComputer()
        if auth.computer is not None:
            auth.computer.frame = None
            auth.computer.growth = None
        auth.computer_enabled = bool(enabled)
        auth.hybrid_enabled = bool(enabled and hybrid)

    def undo_draft(self):
        auth = self._authorization
        if not auth or not auth.computer or auth.computer.busy:
            raise RuntimeError("No idle draft is available.")
        return auth.computer.undo()

    def target_preview(self, args):
        if not self.computer_enabled or self._authorization.computer.busy:
            raise RuntimeError("No idle Computer Use session.")
        return self._authorization.computer.target_preview(args)

    def growth_summary(self):
        if self.computer_enabled and self._authorization.computer.growth:
            return dict(self._authorization.computer.growth["stats"])
        return {}

    def can_undo_draft(self):
        auth = self._authorization
        return bool(auth and auth.computer_enabled and auth.computer and not auth.computer.busy
                    and ((auth.computer.checkpoints and auth.computer._owned())
                         or (auth.computer.ct.nodes and auth.computer.ct.owned())))

    def stop(self) -> SceneServerSnapshot:
        server = self._server
        authorization = self._authorization
        # Revoke first.  Slicer 5.12 closes only the listening socket and may
        # leave an already accepted communicator holding the old handler.
        if authorization is not None:
            authorization.revoke()
        self._server = None
        self._authorization = None
        if server is not None:
            try:
                server.stop()
            finally:
                self._close_request_communicators(server)
                self._message = "Local scene access stopped."
        return self.snapshot()

    @staticmethod
    def _close_request_communicators(server: Any) -> None:
        """Best-effort close of connections retained by Slicer 5.12."""

        communicators = getattr(server, "requestCommunicators", None)
        if not isinstance(communicators, dict):
            return
        for communicator in list(communicators.values()):
            for notifier_name in ("readNotifier", "writeNotifier"):
                notifier = getattr(communicator, notifier_name, None)
                if notifier is not None:
                    try:
                        notifier.setEnabled(False)
                    except Exception:
                        pass
            connection = getattr(communicator, "connectionSocket", None)
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
        communicators.clear()

    @staticmethod
    def _slicer_server_factory(
        port: int,
        authorization: RevocableSceneAuthorization,
    ):
        from WebServer import SlicerHTTPServer
        from WebServerLib import SlicerRequestHandler

        options = {"enableExec": True}
        parameters = inspect.signature(SlicerRequestHandler).parameters
        if "logMessage" in parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
            options["logMessage"] = lambda *_args: None
        class RenderedSliceRequestHandler(SlicerRequestHandler):
            def nodeProperties(self, node):
                if node.IsA("vtkMRMLDiffusionWeightedVolumeNode"):
                    return _dwi_properties(node)
                props = super().nodeProperties(node)
                if node.IsA("vtkMRMLFiberBundleNode") or node.IsA("vtkMRMLLabelMapVolumeNode"):
                    # Slicer converts numeric-looking names to numbers during text parsing.
                    props.update(ID=node.GetID(), Name=node.GetName(), ClassName=node.GetClassName(),
                                 SlicerAgent=_tract_metadata(node))
                return props

            def slice(self, request):
                return capture_rendered_slice(request)

        delegate = RenderedSliceRequestHandler(**options)
        # Older Slicer versions expose logging as a method instead of accepting
        # the constructor argument. Keep scene credentials out of those logs.
        delegate.logMessage = lambda *_args: None
        authenticated_handler = AuthenticatedSlicerRequestHandler(authorization, delegate)
        return SlicerHTTPServer(
            server_address=("127.0.0.1", port),
            requestHandlers=[authenticated_handler],
            docroot=".",
            logMessage=lambda *_args: None,
            enableCORS=False,
        )
