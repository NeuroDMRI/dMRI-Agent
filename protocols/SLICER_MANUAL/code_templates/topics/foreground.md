# Visible module operations

## Choose the requested effect

Explain, open, prepare, and run are different requests. Opening a module changes
the active panel. Preparation populates a task's controls without computation.
Scientific execution normally uses `run_slicer_module`; UI glue uses the existing
Slicer Python tool under the same approval settings.
For preparation, bind only resolved inputs and explicit overrides. Retain and
read back installed defaults; a numeric control left blank is not a reliable
request for its default. Do not import example pipeline presets or choose seed
regions merely because a related processing Protocol exists.

Resolve the installed module and expected node types first. Inside Slicer:

```python
module = slicer.util.getModule(canonical_module_id)
slicer.util.selectModule(module)
widget = module.widgetRepresentation()
__execResult = {"selected_module": str(slicer.util.selectedModule()),
                  "widget_visible": bool(widget and widget.isVisible())}
```

Read back the selected ID and visible widget; do not infer success from the
absence of an exception. A module without a public GUI cannot be opened this way.
Selecting another module may hide the existing Agent panel. Return to that panel
when interaction is needed; this manual does not create a separate chat session.
For scripted modules, `slicer.util.getModuleWidget` may return the Python widget
controller rather than a QWidget. Use `module.widgetRepresentation()` for panel
visibility; use a verified controller API separately when operating its controls.

## Prepare a CLI panel

After schema and exact-node validation, create a new task-owned CLI parameter
node. Do not reuse a user's old node or enable AutoRun. Example pattern:
Keep this in the same call as module resolution, or resolve `module` and `widget`
again; local variables from a prior scene-tool call are unavailable.

```python
parameter_node = slicer.cli.createNode(module)
parameter_node.SetName(task_name)
parameter_node.SetAutoRun(False)
widget.setCurrentCommandLineModuleNode(parameter_node)
slicer.cli.setNodeParameters(parameter_node, verified_parameters)
__execResult = {"parameter_node_id": parameter_node.GetID(),
                  "status": parameter_node.GetStatusString(),
                  "auto_run": bool(parameter_node.GetAutoRun())}
```

`verified_parameters` uses schema names and actual MRML node objects for node
fields. Create separate output nodes only when the requested task needs them.
Read chosen fields back with the focused reference reader and check the widget's
`currentCommandLineModuleNode()` is this same node. Output values must remain
uncomputed after a prepare-only request.

## Execute and associate the result

For ordinary computation use the existing structured module runner with the
verified inputs, outputs and parameters. It may create a different CLI node;
do not claim the prepared GUI node is its progress/status source. Inspect the
actual run and bind the correct existing node afterward when presenting it.

An explicit request to use a module's own Apply control can use its verified
public widget interface after preparation/approval. Validate this route for that
module before claiming support; never run both Apply and the structured runner
for the same task. Preserve processing requirements and inspect actual outputs.

For scripted/loadable modules use a documented widget/logic interface. Discover
the current state, validate the specific method and parameters, then read back
its effect. Do not blindly click arbitrary child widgets or manufacture methods.
Agent Stop and a module's Cancel are separate events; report the actual state.

Sources: [CLI widget API](https://apidocs.slicer.org/main/classqSlicerCLIModuleWidget.html),
[Slicer Python API](https://slicer.readthedocs.io/en/latest/developer_guide/slicer.html).
