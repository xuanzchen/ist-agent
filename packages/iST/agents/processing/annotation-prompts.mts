/** Task-specific handoffs; the skill owns the reusable annotation method. */
import {join} from "node:path";

export function annotationPrompt(root: string, next: any): string {
  const {task, folder, handoff, pipeline_schema, execution_schema, record_schema} = next;
  const context = `Processing source annotation. Read the skill reference annotate.md before working.
Native source (read only): ${root}
Inventory (read only): ${join(task, "index.json")}
Scientific draft: ${join(task, "pipeline.yaml")}
Execution draft: ${join(task, "execution.yaml")}
Schemas: ${pipeline_schema}, ${execution_schema}, ${record_schema}
Handoff: ${join(folder, "handoff.json")}
${JSON.stringify(handoff, null, 2)}
The host owns state and round transitions. Final prose does not establish acceptance.
`;
  if (handoff.next_action === "write") {
    return context + `
${handoff.round === 1 ? "INITIAL ANNOTATION" : "REPAIR / CONTINUATION"}: edit only the two drafts.
Resolve the listed blockers and preserve grounded content. Define parameters locally in each step.
Use small, complete edits and save each group of steps to the drafts before continuing.
Keep algorithms and file flow in pipeline.yaml; put configuration bindings and native execution in execution.yaml.
Inventory candidates are not scientific steps. Follow actual calls, including notebook code cells and alternatives.
Run the skill's check command on this task before returning. Do not invoke task-control actions.
`;
  }
  const basis = handoff.basis;
  const scope = basis
    ? `CHANGES AND IMPACTS: compare with ${join(task, basis.contract)} and ${join(task, basis.review)}.
Verify all edits, prior errors and affected dependencies against source. Carry unchanged reviewed facts forward.`
    : "INITIAL FULL REVIEW: check scientific steps, workflows and execution tasks against the called source; identify omissions.";
  return context + `
${scope}
Write only ${join(folder, "review.json")} using the review schema.
Finalize the review only after completing its declared coverage.
Use contract_sha256=${handoff.contract_sha256} for BOTH documents, all scientific IDs in covered_steps,
workflow IDs in covered_workflows and execution task IDs in covered_tasks (declaration order, cumulative coverage).
Do not edit either draft. Return all grounded blocking findings together; stylistic preferences are not errors.
`;
}
