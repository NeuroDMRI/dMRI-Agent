# Example: prepare a module without running it

Request: "Open UKF Tractography, select my DWI and explain the stopping option.
Let me review the settings before it starts."

The same pattern applies to other modules with verified public interfaces.
Use [foreground operations](../topics/foreground.md)
(`code_templates/topics/foreground.md`); consult
[modules](../topics/modules.md) (`code_templates/topics/modules.md`) only for
unresolved module or parameter details.

## Translate into operations

1. Resolve the installed module and the subject's exact input node. If several
   inputs remain plausible after inspection, resolve that ambiguity before binding.
2. Inspect the requested option's canonical field, meaning, unit, current value,
   default and dependencies. A familiar screen label does not establish its API.
3. Open the visible module and create/bind the appropriate task parameter state
   through its verified interface. Populate only resolved inputs and explicit
   overrides; retain and explain the other settings. Do not choose a seed region
   or import a pipeline preset merely because the module performs tractography.
4. Read back the selected module, visible parameter state and populated fields.
   For a CLI panel ensure AutoRun is off. Do not press Apply or run the structured
   module tool for a preparation-only request.

## Adapt the request

"Explain this option" may need no panel mutation. "Open the module" does not imply
preparation. A later request to execute requires the normal input and processing
checks. An unfamiliar scripted/loadable module may expose a different interface;
inspect it instead of treating the CLI preparation pattern as universal.

## What establishes completion

The requested panel and values are visible and verified, the explanation matches
installed help, and no computation has started. Missing required inputs are stated
plainly without asking the clinician to provide internal node IDs.
