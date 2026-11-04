# User choices and manual handoffs

Use for an unresolved decision that affects the requested result, data identity,
scientific method, cost or user participation. Main and Executor both call
`request_user_input`; the caller waits and resumes in the same context.
Existing pipeline instructions and submitted choices remain binding. Do not ask
again for routine authorized batch stages, inspection or display adjustments.

## Establish the decision

Inspect relevant scene data, installed modules and resource requirements first.
Do not ask clinicians for internal node IDs or technical facts the tools can find.
Distinguish a missing fact from a preference only the user can supply.

Call `request_user_input` alone, before dependent computation or installation.
Supply a short `reason`, 1–3 questions, stable question/option IDs, and 2–4
feasible options with plain-language tradeoffs. Text-only questions may have no
options. The interface always accepts custom text; do not invent an “Other” option.
Use the user's language. Recommend only when the evidence supports a preference;
a recommendation never selects itself. Auto approve applies to dangerous tools,
not answers. Ordinary tool approval still applies after a method is selected.

Examples of reusable decisions include:
- Which subject or source series to use when inspected candidates remain ambiguous.
- Whether an approximate demonstration, manual definition or established automated
  method meets the user's goal, with explicit accuracy and resource differences.
- Whether to deploy a missing model or retain a feasible current workflow.
- What “connect,” “pass through” or “measure this region” means when context
  cannot settle the result definition.

Do not manufacture choices when only one valid route exists. Explain the blocker
or ask for the actual missing input. A hard failure, cancellation, integrity error
or rejected operation stays terminal; asking is not a route around it.

## Hand over a manual operation

After the user chooses a manual step, open the correct module, bind the inspected
reference and task-owned output, and explain briefly what to edit. For a region,
use [regions](regions.md) (`code_templates/topics/regions.md`) and the relevant
module card; do not overwrite an existing segmentation without authorization.

Call a completion question with options such as “Finished editing,” “Need help,”
and “Stop,” with custom text available. The card is non-modal: Slicer remains
usable while the caller waits. Do not poll for a presumed answer or compute while
the user is editing. If help is requested, provide it and wait again as needed.

After “Finished,” inspect the actual node and selected segment, nonempty voxels,
reference geometry, transforms and intended extent. If incomplete, explain the
specific issue. A button click or screenshot alone does not validate anatomy.

## Carry the decision forward

Retain its scope, chosen method, custom conditions and unresolved limitations.
Pass relevant choices in an Executor handoff's Task/Constraints. Reconnection
must preserve a live unanswered question; after a restarted process, reassess
scene state and issue a new question rather than reuse an old request ID.
