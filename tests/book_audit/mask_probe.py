"""Run generated CLI adapter code on public DWI, including a wrong mask target."""

import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

from backend.slicer_tools import run_slicer_module


def render(targets):
    with patch(
        "backend.slicer_tools._execute_python_via_mcp",
        return_value=(True, {"ok": True}, "", {}),
    ) as mcp:
        run_slicer_module(
            "DiffusionWeightedVolumeMasking",
            inputs={"inputVolume": "node:vtkMRMLDiffusionWeightedVolumeNode1"},
            outputs=targets,
            parameters={"baselineBValueThreshold": 100, "removeIslands": True},
        )
        code = mcp.call_args.args[0]
        compile(code, "<adapter>", "exec")
        return code


def main():
    programs = [
        render({"thresholdMask": "node:vtkMRMLScalarVolumeNode1"}),
        render({"thresholdMask": "new:ScalarVolume"}),
        render(
            {
                "thresholdMask": "new:LabelMapVolume",
                "outputBaseline": "new:ScalarVolume",
            }
        ),
        render({}),
    ]
    root = Path(__file__).resolve().parents[2]
    src = r"""
from pathlib import Path
import json, slicer, sys, traceback
root = Path(__ROOT__)
sys.path.insert(0, str(root / 'tests/book_audit'))
import diffusion
try:
    import numpy as np
    saved = []
    assert not slicer.mrmlScene.GetNumberOfNodesByClass('vtkMRMLVolumeNode')
    dwi = diffusion.prepare('3.2',root / '.cache/book-audit/fixtures')['dwi']
    wrong = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLScalarVolumeNode','Wrong')
    for i, code in enumerate(json.loads(Path(__file__).with_suffix('.json').read_text())):
        scope = {}
        exec(code,scope)
        res = scope['__execResult']
        assert wrong.GetImageData() is None
        if i < 2:
            assert not res['ok'] and 'new:LabelMapVolume' in res['error'], str(res)[:320]
            saved.append({'rejected':res['error'], 'original_unmodified':True})
        else:
            assert res['ok'], str(res)[:320]
            mask = slicer.util.getNodesByClass('vtkMRMLLabelMapVolumeNode')[-1]
            assert mask.GetImageData() and mask.GetImageData().GetDimensions()==dwi.GetImageData().GetDimensions()
            foreground = int(np.count_nonzero(slicer.util.arrayFromVolume(mask)))
            assert foreground > 0
            saved.append({'automatic':i==3,'type':mask.GetClassName(),'foreground':foreground})
    assert slicer.mrmlScene.GetNumberOfNodesByClass('vtkMRMLLabelMapVolumeNode') == 2
    (root / 'dist/book-audit/evidence/mask-types.json').write_text(json.dumps(saved,indent=2))
    print('PASS mask types',saved,flush=True)
except Exception:
    traceback.print_exc()
    slicer.util.exit(1)
else:
    slicer.util.exit(0)
"""
    with tempfile.TemporaryDirectory() as tmp:
        program = Path(tmp) / "mask-probe.py"
        program.write_text(src.replace("__ROOT__", repr(str(root))))
        program.with_suffix(".json").write_text(json.dumps(programs))
        subprocess.run(
            [
                "/Applications/Slicer.app/Contents/MacOS/Slicer",
                "--no-splash",
                "--python-script",
                str(program),
            ],
            check=True,
            timeout=90,
        )


if __name__ == "__main__":
    main()
