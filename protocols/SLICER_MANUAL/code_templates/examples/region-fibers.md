# Example: show fibers passing through a named region

Request: "Starting from this subject's DWI, show the fibers passing through the
corpus callosum (CC)."

This is a planning illustration. CC supplies the anatomical target; the operations
apply to other named regions. It is not a fixed DWI-to-CC pipeline or a claim that
a candidate ROI has been anatomically validated.

## Translate into operations

1. Interpret "passing through" as inclusion of complete streamlines, not clipping
   fibers to the region, requiring endpoints there, or automatically seeding there.
   Use [tractography](../topics/tractography.md) (`code_templates/topics/tractography.md`).
2. Inventory relevant derivatives. With a suitable tractogram and established CC
   ROI in the same physical space, selection may be sufficient. With DWI alone,
   identify the missing derivatives, region definition and tracking prerequisites.
3. Resolve the ROI's provenance and extent using
   [regions](../topics/regions.md) (`code_templates/topics/regions.md`). Reuse a
   valid segmentation. If no method was specified, use `request_user_input` with
   feasible alternatives; see [choices](../topics/choices.md) (`code_templates/topics/choices.md`).
   Offer a quick candidate-only demonstration, user delineation in Segment Editor,
   or a validated parcellation route (e.g. DDParcel only after checking its
   labels, inputs, deployment and memory needs). Explain costs and limits. A named region
   does not by itself select an atlas, label number or parcellation model.
4. Resolve missing prerequisites before new tracking. Follow the chosen processing
   Protocol when computation is needed. Do not replace a missing anatomical ROI
   with a convenient midline/FA threshold and call it confirmed CC.
5. For manual delineation, prepare Segment Editor and wait for the user to finish
   via a second question. Verify the actual region before using it.
6. Select complete fibers with a verified inclusion method, check the condition
   and preserved geometry, then display the reference, ROI and selected bundle.
   Use [display](../topics/display.md) (`code_templates/topics/display.md`) only
   for the needed presentation steps.

## Adapt the request

- Another anatomical target changes region resolution, not the composition pattern.
- "Connect A and B" changes the condition to verified endpoint membership;
  "through both" uses inclusion in both regions. They are different tasks.
- "Show the existing bundle" may need only identity and display checks.

## What establishes completion

Report region provenance, the requested selection condition, source/output identity,
and actual QC. A candidate-only demonstration can establish filtering and display;
it cannot establish anatomical CC identification. Counts or a familiar fan-shaped
appearance alone are insufficient. No counts, thresholds or sampling settings from
a demonstration become defaults for another subject.
