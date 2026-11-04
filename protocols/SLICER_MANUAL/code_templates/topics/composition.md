# Compose a task from reusable operations

## Specify the effect and missing inputs

Express the request as: target data/region, intended operation, binding scientific
choices, presentation requirement, and acceptance evidence. Distinguish asking
for an explanation, preparing a module for manual use, executing a computation,
and showing an existing result.

Inventory relevant existing derivatives first. Build a dependency sequence from
missing prerequisites; reuse valid outputs and avoid recomputing completed work.
For long processing retain the selected pipeline's stages. This supplement
explains Slicer interaction, not a new algorithm ordering or delegation policy.

## General task patterns

| Pattern | Resolve into steps | Next reference |
|---|---|---|
| Explain an unfamiliar module option | Identify module/version; read named option, dependencies and help; explain units/defaults/limits | [Modules](modules.md) (`code_templates/topics/modules.md`) |
| Prepare a module for the user | Identify exact nodes; validate schema; open; create task parameter set; populate; read back without run | [Foreground](foreground.md) (`code_templates/topics/foreground.md`) |
| Review an existing segmentation | Resolve segments/reference/space; set appropriate layers and opacity; verify actual display state | [Regions](regions.md) (`code_templates/topics/regions.md`) then [display](display.md) (`code_templates/topics/display.md`) if needed |
| Compare two aligned volumes | Resolve fixed/moving and transform provenance; set overlays; navigate appropriate locations | [Spatial](spatial.md) (`code_templates/topics/spatial.md`) |
| Select region-related fibers | Resolve through/seed/endpoint/exclusion intent; reuse or generate prerequisites; filter; verify full fibers | [Tractography](tractography.md) (`code_templates/topics/tractography.md`) |
| Compute a diffusion derivative | Resolve input representation/history; convert only if needed; estimate only missing derivatives; verify | [Diffusion](diffusion.md) (`code_templates/topics/diffusion.md`) |
| Save or reopen results | Resolve requested data versus scene bundle; use appropriate writer/reader; check actual artifacts and references | [Scene](scene.md) (`code_templates/topics/scene.md`) |

These are composable patterns. A new module or anatomical target should be
resolved through the installed interfaces and the same contracts, rather than
requiring a new hardcoded scenario branch.

If translating a combined request remains unclear, choose one illustration from
[optional cases](../examples/INDEX.md) (`code_templates/examples/INDEX.md`).
Transfer its decision pattern, not its anatomical target or incidental choices.
A matching case is not required: combine the relevant operations for a new task.

## Lightweight evidence

For each meaningful operation retain: purpose, module/method, input IDs and
sources, selected parameters/units, actual status, outputs, QC and unresolved
limits. This can be a concise task result; do not create a large mandatory
report for a simple open/explain/display request.

For computation, verify output existence, readability, type, geometry and
task-specific properties. For preparation, verify the actual visible parameter
node and no computation. For display, verify layers/nodes/camera and any requested
capture. Separate technical completion, spatial validity and anatomical claims.

Scope statements matter: "selected fibers passing the given ROI" differs from
"validated anatomical bundle"; "captured a screenshot" differs from "visually
inspected it"; "the panel opened" differs from "the module ran successfully".
If required facts remain missing, report the narrow gap and load only its
specific reference or relevant established scientific Protocol.
