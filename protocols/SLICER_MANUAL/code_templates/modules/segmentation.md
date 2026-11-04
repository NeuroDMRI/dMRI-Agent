# Segmentation module semantics

## Segmentations

Use for representation management, segment import/export and display. Identify
the segmentation node, exact segment IDs, source representation and reference
geometry. A binary labelmap and a closed surface are representations of segments;
their presence does not make a new anatomical classification.

For selected segment export use [ROI export](../topics/region-export.md)
(`code_templates/topics/region-export.md`). Reference-grid export already handles
relative transforms; do not apply them twice. Inspect label-to-segment
correspondence rather than assuming source model IDs or GUI order. Keep originals.

## SegmentEditor

Use for editing with named effects. Set the intended segmentation and source
volume, choose the exact segment, then inspect the selected effect's documented
parameters. Threshold, smoothing, islands, grow/paint and masking operations have
different meanings and dependencies; do not treat them as one generic operation.

Prefer the module's public Segment Editor widget/effect API. Validate the current
effect, segmentation/source references, selected segment, intensity/spatial mask
and overwrite mode before Apply. Those modes can change which other segments
are modified. Preserve a copy or use a non-destructive alternative when required
by the task. Explaining or selecting an effect does not authorize applying it.

The exposed methods and control names can change across revisions. Inspect
current help or verified installed source when a method is unknown; a method-name
list alone is not a safe effect-call specification.

For a manual handoff, bind inspected `seg`, `reference`, and `segment_id`:

```python
slicer.util.selectModule("SegmentEditor")
editor = slicer.modules.segmenteditor.widgetRepresentation().self().editor
editor.setSegmentationNode(seg)
editor.setSourceVolumeNode(reference)
editor.setCurrentSegmentID(segment_id)
editor.setActiveEffectByName("Paint")
effect = editor.activeEffect()
__execResult = {"segment": editor.currentSegmentID(),
                "effect": effect.name if effect else None}
```

This selects Paint without applying it. `effect.name` is a PythonQt property,
not a method. After verifying bindings, request user completion instead of
guessing additional effect methods.

## ROI/markup distinction

Markups provides spatial objects such as points, curves, planes and ROI boxes.
These can guide interaction or define a geometric region. They do not establish
an anatomical segment's identity. Converting a segment to a surface, labelmap or
markup-derived mask must preserve the requested semantics and physical space.

For extraction and provenance read [segmentation and ROIs](../topics/regions.md) (`code_templates/topics/regions.md`).
For alignment use [spatial relationships](../topics/spatial.md) (`code_templates/topics/spatial.md`) only when needed.
Authoritative examples: [Slicer script repository](https://slicer.readthedocs.io/en/latest/developer_guide/script_repository.html).
