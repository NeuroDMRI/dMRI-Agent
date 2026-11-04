---
name: Slicer Operations Manual
description: >
  Use this supplement for operating the current 3D Slicer interface, finding
  modules and parameter meanings, preparing visible module panels, navigating
  scenes, and turning region, segmentation, registration or display requests
  into concrete steps. Use it for visual display checks and ROI measurements.
  Read its small index, then only the relevant topic and
  module reference. It complements the selected processing Protocol.
version: 1.0.0
type: supplement
---

# Slicer Operations Manual

## Scope

Cover all Slicer module families; resolve unfamiliar modules through installed
help. Route by requested effects. Retain the selected processing Protocol's algorithms, order and user
overrides; interface-only tasks need no pipeline. Examples are optional
illustrations, not defaults.

Reply in ordinary clinical language. Discover IDs, labels and installed controls
from the scene. Ask through `request_user_input` for unresolved intent, data
identity, method/cost choices or manual-work handoffs; follow the index.
Use existing authorization and approval settings, without confirmations for each
inspection or requested display adjustment. Briefly explain the next meaningful
step, then report evidence and limits.

## Input Contract

Identify the requested effect: **explain, inspect, open, prepare, run, present,
or verify**. Use the current Slicer session, actual installed modules, exact node
references and the user's data scope. Resolve ambiguous regions or operations
before committing to an expensive or materially different computation.

## Output Contract

Report the requested effect, actual state/output, evidence and remaining limits.
Distinguish opening a panel, preparing parameters, completing computation and
validating its result. Return relevant node IDs and saved paths when produced.

## Workflow

**Progressive disclosure is required.**

1. Load `code_templates/INDEX.md` for routing. Do not load every reference or
   generate an exhaustive module/schema inventory.
2. Copy the literal resource path beside each link, e.g.
   `code_templates/topics/modules.md`. Before each operation, load **its topic**
   and, if needed, **its module card**. For combined tasks, repeat only for the
   other requested operations.
3. Use `run_slicer_module(action="inspect", module=...)` for a specific module.
   If its compact response omits needed fields, use the focused parameter reader
   described in the module topic; fetch one parameter or a small page.
4. Use existing tools: `mcp_slicer_list_nodes`, `mcp_slicer_execute_python_code`
   for scene/UI glue, `run_slicer_module` for computation, and existing file I/O.
   Bundled scene helpers execute inside Slicer's Python, not the Agent Python.
5. Read back the changed state and check the requested effect. Read another leaf
   only for an identified dependency or failure; do not preload troubleshooting.

The installed schema and verified public interfaces take precedence over a stale
example. Module cards do not guarantee arbitrary third-party GUI support.

## Quality Control

Check input identity, parameter meaning/units, node types, transforms and actual
outputs. Separate technical, spatial and anatomical conclusions. A screenshot
path proves capture only; do not claim visual inspection without image input.
For display-only tasks verify visibility and presentation; do not declare anatomy
normal or a clinical result correct from these screenshots.
Once requested content is visible and verified, save and finish; avoid unrequested
cosmetic iterations.
For readiness/QC, read the relevant operation reference and resolve missing
inputs. Apply the user's conditions, not extra requirements inferred from a case.

## Failure Boundaries

Respect existing approvals and rejected/cancelled work. Do not clear the scene,
launch another Slicer, guess critical parameters or silently substitute algorithms.
After repeated equivalent failures, report the evidence and the missing capability.
Opening/preparing a module must not start an unrequested computation.

## Privacy Boundaries

Keep credentials and identifying metadata out of manuals and summaries. Capture
only task-relevant views under existing data-sending settings. `view_image` sends
selected pixels to the active model under the existing approval settings.

## Test Contract

Validate Protocol registration, strict packaging, resource links, retrieval budgets
and native module/parameter lookup. Verify visible preparation without execution.
Scene checks require actual evidence; examples do not establish anatomical correctness.
