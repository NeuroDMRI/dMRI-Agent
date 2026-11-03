# Import and conversion module semantics

## DICOM

Canonical module ID: `DICOM`. Do not use DICOMWidget, DICOMUtils or a guessed
instance name as a module ID. For supported diffusion import, use the existing
structured route: inspect `run_slicer_module(module="DICOM", action="inspect")`,
then its documented run input `inputs.dicomDirectory` when authorized.

Use the current import/database policy in RUNTIME_ENV. Do not probe undocumented
database methods or create a competing database to bypass an import failure.
Resolve the intended subject/study/series and actual diffusion loadable. A loaded
image node alone does not prove that gradient metadata survived.

Opening the DICOM panel differs from importing files and loading a series.
Display/help requests do not authorize downloading remote data or publishing
local DICOM. Preserve source files and keep identifying headers out of summaries.

## DWIConvert

Inspect the conversion-mode enumeration and the inputs required by the selected
mode. For NIfTI plus bval/bvec, the established project route is FSLToNrrd. Verify
input paths, output filename/directory semantics, actual file creation and the
resulting diffusion-aware node. Do not fall back to DicomToNrrd to work around a
different mode's parameter mismatch; the existing backend has a specific DICOM
import policy that must remain visible in the result.

## General I/O

For supported images, models, transforms and scene bundles use the proper
Slicer reader/writer and verify types and requested saves. A scene bundle may
capture more nodes than one derivative file; choose according to the request.
For actual DICOM-to-BIDS organization select DICOM_BIDS, rather than inventing
another organization algorithm through GUI operations.

Continue with [scene identity](../topics/scene.md) (`code_templates/topics/scene.md`) or
[diffusion operations](../topics/diffusion.md) (`code_templates/topics/diffusion.md`) only when necessary.
