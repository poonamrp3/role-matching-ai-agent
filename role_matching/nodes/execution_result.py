"""Report the outcome of the selected retrieval or matching workflow."""

from __future__ import annotations

from typing import Any

from role_matching.state import RoleMatchingState


def execution_result_node(state: RoleMatchingState) -> dict[str, Any]:
    coordination = state.get("plan_coordination") or {}
    steps = [{**step, "status": "completed"} for step in coordination.get("steps", [])]
    matching = len(steps) == 2
    count = len(state.get("formatted_results", [])) if matching else len(state.get("submission_references", []))
    if matching and not state.get("submission_references"):
        steps[-1]["status"] = "skipped"
    partial = bool(state.get("candidate_extraction_errors") or state.get("candidate_embedding_errors") or state.get("role_retrieval_errors"))
    return {
        "plan_coordination": {"status": "partial" if partial else "completed", "steps": steps},
        "status": "completed",
        "response_type": "match_results" if matching else "submission_results",
        "assistant_message": ((f"Retrieved role suggestions for {count} candidate submission(s)."
                               if state.get("submission_references") else "No candidate submissions were found; role matching was skipped.")
                              if matching else f"Retrieved {count} candidate submission(s).")
                             + (" Some submissions could not be processed." if partial else ""),
        "workflow_events": [*state.get("workflow_events", []), "Requested workflow completed."],
    }


def execution_failure_node(state: RoleMatchingState) -> dict[str, Any]:
    """Stop the workflow with a clear response without exposing provider internals."""
    coordination = state.get("plan_coordination") or {}
    steps = coordination.get("steps", [])
    retrieval_done = bool(state.get("submission_references"))
    steps = [{**step, "status": ("completed" if index == 0 and retrieval_done else
                                  "failed" if index == 0 or (index == 1 and retrieval_done) else "skipped")}
             for index, step in enumerate(steps)]
    return {
        "plan_coordination": {"status": "failed", "steps": steps},
        "status": "needs_clarification",
        "response_type": state.get("response_type") if state.get("response_type") in
                         ("gmail_connection_required", "gmail_connection_unavailable", "gmail_mailbox_unavailable")
                         else "service_unavailable",
        "assistant_message": state.get("assistant_message") or
                             "I couldn't complete the requested workflow. Please try again.",
        "workflow_events": [*state.get("workflow_events", []), "Workflow stopped before completing the plan."],
    }
