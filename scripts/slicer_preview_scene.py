"""Startup in the preview Slicer process. Load only the pinned public CT when requested."""

import hashlib
import os
from pathlib import Path

import slicer

CT_SHA256 = "6a5b6caccb76576a863beb095e3bfb910c50ca78f4c9bf043aa42f976cfa53d1"
ICH_SHA256 = "40e9f1cb82dd68e8bd19dccf0ad116c8cb2eb67a8cfadf3ad9155642e4851d89"


def load_public_ct(sample="CTBrain"):
    filename, checksum = {
        "CTBrain": ("CT-brain.nrrd", CT_SHA256),
        "ICH-ADAPT2": ("ICH-ADAPT2.nii.gz", ICH_SHA256),
    }[sample]
    path = Path(__file__).resolve().parents[1] / ".cache" / filename
    if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        raise ValueError("Expected the unmodified Slicer sample")
    source = slicer.util.loadVolume(str(path))
    slicer.app.layoutManager().setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutFourUpView)
    slicer.util.setSliceViewerLayers(background=source, fit=True)
    slicer.util.resetSliceViews()
    source.GetDisplayNode().AutoWindowLevelOff()
    source.GetDisplayNode().SetWindowLevel(1800, 400)
    return source


if __name__ == "__main__":
    if os.environ.get("SLICER_AGENT_SAMPLE"):
        load_public_ct(os.environ["SLICER_AGENT_SAMPLE"])
    slicer.util.selectModule("DMRIAgentSlicer")
