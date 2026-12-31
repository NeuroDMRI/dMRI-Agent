# Find the next reference

The [main manual](../PROTOCOL.md) links directly to 39 built-in modules. For a
single effect, use `slicer_manual(module="SegmentEditor", section="Islands")`.
Use the following topics for scene operations and dependencies. Some older
topics also discuss optional extensions. Check availability before use.

Read one topic and necessary dependencies. Copy its literal `code_templates/...`
path. Resources load with
`load_protocol_resource(name="SLICER_MANUAL", relative_path=...)`.
Do not read the directory recursively. An explain-only answer may need no tools
beyond the relevant reference and focused installed help.

| User intent | Load first | Then, only if needed |
|---|---|---|
| Find a module, understand parameters or defaults | [Modules and parameters](topics/modules.md) (`code_templates/topics/modules.md`) | [Module families](modules/INDEX.md) (`code_templates/modules/INDEX.md`), a named schema field |
| Open a module or populate its visible panel | [Foreground operations](topics/foreground.md) (`code_templates/topics/foreground.md`) | The module topic for its schema |
| Find/load/save scene data or understand node identity | [Scene and data](topics/scene.md) (`code_templates/topics/scene.md`) | [DICOM and conversion](modules/io.md) (`code_templates/modules/io.md`) |
| Change slice layers, layout, camera or visibility | [Display](topics/display.md) (`code_templates/topics/display.md`) | [Display modules](modules/display.md) (`code_templates/modules/display.md`) |
| Inspect appearance or compare screenshots | [Visual checks](topics/vision.md) (`code_templates/topics/vision.md`) | Display or spatial reference for the specific issue |
| Measure a region or compare FA values | [Measurements](topics/measurements.md) (`code_templates/topics/measurements.md`) | Regions and spatial references for unresolved prerequisites |
| Build an ROI from a segmentation or labels | [Segmentation and ROIs](topics/regions.md) (`code_templates/topics/regions.md`) | [Segmentation modules](modules/segmentation.md) (`code_templates/modules/segmentation.md`) |
| Check alignment, apply/register a transform | [Spatial relationships](topics/spatial.md) (`code_templates/topics/spatial.md`) | [Registration modules](modules/registration.md) (`code_templates/modules/registration.md`) |
| Track, select or assess region-related fibers and missing inputs | [Region-related tractography](topics/tractography.md) (`code_templates/topics/tractography.md`) | [Tractography modules](modules/tractography.md) (`code_templates/modules/tractography.md`) |
| Convert DWI, compute tensor/scalar maps | [Diffusion operations](topics/diffusion.md) (`code_templates/topics/diffusion.md`) | [Diffusion modules](modules/diffusion.md) (`code_templates/modules/diffusion.md`) |
| Verify a run or plan a combined scenario | [Task composition and evidence](topics/composition.md) (`code_templates/topics/composition.md`) | Only the operation topics required by the input gaps |
| Choose a method/cost or hand over manual work | [User choices](topics/choices.md) (`code_templates/topics/choices.md`) | Relevant operation topic |
| A bounded operation failed | [Troubleshooting](topics/troubleshooting.md) (`code_templates/topics/troubleshooting.md`) | The exact module's missing parameter or help excerpt |

For a worked illustration only: [Optional cases](examples/INDEX.md)
(`code_templates/examples/INDEX.md`). Choose one; known operations need no case.

## Lookup policy

- Known task: take its direct route. Unknown module: inspect that module; do not
  load every module card to find it.
- Module names, GUI titles and translated user wording differ. Resolve the
  canonical installed ID before a mutating call.
- A card provides semantics and pitfalls; current installation supplies the full
  parameter contract. Inspect small pages rather than all parameters at once.
- Carry forward node IDs, resolved values and relevant evidence. Avoid repeating
  identical schema/help reads within an unchanged installation/task.

Primary sources: [Slicer Python API](https://slicer.readthedocs.io/en/latest/developer_guide/slicer.html),
[script examples](https://slicer.readthedocs.io/en/latest/developer_guide/script_repository.html),
and the installed module's own help/documentation. Version-specific facts must
be checked against the current Slicer and extension revisions.
