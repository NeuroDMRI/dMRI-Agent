# Modules and parameter lookup

## Resolve, then inspect

Use the installed canonical module ID, not an invented name derived from its
screen title. Begin with a requested module or a narrow task keyword. Prefer
`run_slicer_module(action="inspect", module=..., include_methods=false)`.
The result may be compact: omitted parameters/methods are not unsupported ones.

For a module absent from the cards, use the same discovery and help procedure.
The main families are CLI, scripted Python, compiled/loadable, and no-public-GUI.
CLI metadata describes parameter types; a scripted/loadable method list alone
does not describe arguments, units or effects.

## Focused native reference reader

Load `code_templates/native_reference.py` only when discovery, installed help,
or detail missing from the compact inspector is needed. The returned absolute
resource path is readable by Slicer in a native install. Import it once inside
the active Slicer using `mcp_slicer_execute_python_code`:

```python
import importlib.util
spec = importlib.util.spec_from_file_location("dmri_slicer_reference", resource_path)
reference = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reference)
slicer._dmri_manual_reference = reference
__execResult = reference.modules(query="tract", limit=8)
```

`resource_path` is the exact path returned by `load_protocol_resource`; resolve
filesystem visibility rather than assuming a container path. Each scene-tool
call has its own execution namespace: ordinary variables do not persist. For
later calls use `reference = slicer._dmri_manual_reference`; if absent after a
session reset, import again. Reload after changing the helper resource/version.

Available bounded reads:

- `modules(query, offset=0, limit=12)`: matching installed IDs/titles and a page cursor.
- `summary(module)`: family, help availability and version context; no widget creation.
- `help_text(module, offset=0, limit=1600)`: one plain-text help excerpt.
- `parameters(module, name="", query="", group="", offset=0, limit=8)`:
  one exact named CLI parameter or a filtered page of installed metadata.
- `values(parameter_node_id, names)`: current values of named fields in a real
  task's CLI node. This differs from defaults from a fresh schema node.

Use JSON-serializable results in `__execResult`. The reader does not run an
algorithm; its temporary CLI metadata node is removed. It does not prepare GUIs.
Missing metadata remains unavailable. Enumerations/units may require installed
help when the native schema does not expose them; do not guess from a name.
`enum_values_text` preserves the native description literally; verify individual
choices in help if a value itself could contain a comma.

## Parameter knowledge contract

For each field actually used establish: canonical name, meaning, type, allowed
values, unit, default, chosen value, dependency on other options, and its input/
output role. Distinguish image/geometry nodes from filenames and output paths.
Defaults describe software behavior, not automatically appropriate science.

Only read another page if a required fact remains unresolved. Before execution,
validate node classes, explicit overrides and the selected processing Protocol.
For GUI preparation continue with [foreground operations](foreground.md) (`code_templates/topics/foreground.md`).
For a concise domain reference use [module families](../modules/INDEX.md) (`code_templates/modules/INDEX.md`).
