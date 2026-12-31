# Module reference families

See the [built-in module index](../../PROTOCOL.md) for individual modules.
The family references below also cover optional extensions.

Use this index only after resolving the operation; load one card, not all cards.
These cards explain relationships and pitfalls. The running installation is the
source of complete names, fields, ranges and version-specific defaults.

| Family | Common canonical IDs (verify installation) | Card |
|---|---|---|
| Diffusion derivatives | DWIToDTIEstimation, DiffusionTensorScalarMeasurements, DiffusionWeightedVolumeMasking | [Diffusion](diffusion.md) (`code_templates/modules/diffusion.md`) |
| Fiber generation, filtering and measurement | UKFTractography, FiberBundleLabelSelect, TractographyLabelMapSeeding, FiberTractMeasurements | [Tractography](tractography.md) (`code_templates/modules/tractography.md`) |
| Segmentation and editing | Segmentations, SegmentEditor | [Segmentation](segmentation.md) (`code_templates/modules/segmentation.md`) |
| Alignment and transforms | Transforms, BRAINSFit, ResampleScalarVectorDWIVolume | [Registration](registration.md) (`code_templates/modules/registration.md`) |
| Presentation and navigation | Data, Volumes, Models, Markups, VolumeRendering, TractographyDisplay | [Display](display.md) (`code_templates/modules/display.md`) |
| Import/conversion | DICOM, DWIConvert | [I/O](io.md) (`code_templates/modules/io.md`) |

For an unlisted module use [general discovery](../topics/modules.md) (`code_templates/topics/modules.md`), its help,
CLI schema or documented public widget/logic interface. Being unlisted does not
mean unavailable; being listed does not establish that it is installed or that
every control has been validated on the current Slicer revision.

Resolve modules by canonical ID or a unique exact GUI title. A fuzzy search is
for discovery, not permission to choose an arbitrary match for execution. Record
the version context when a parameter's behavior matters.
