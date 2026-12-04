"""Load a proposed plan from workflow state without executing it."""

from __future__ import annotations

from typing import Any

from role_matching.intent_assessment import IntentAssessment, load_catalog, validate_plan
from role_matching.schemas import MatchRequest
from role_matching.state import RoleMatchingState


def plan_coordinator_node(state: RoleMatchingState) -> dict[str, Any]:
    """Validate an executable retrieval or retrieval-and-matching plan."""
    try:
        if not state.get("guardrail_result", {}).get("allowed"):
            raise ValueError("Deterministic screening did not pass")
        if state.get("llm_safety_result", {}).get("decision") != "pass":
            raise ValueError("Safety assessment did not pass")
        if state.get("response_type") != "proposed_plan":
            raise ValueError("No supported proposed plan")
        plan = IntentAssessment.model_validate(state.get("query_intent"))
        if plan.safety_decision != "pass" or plan.status != "supported":
            raise ValueError("Plan is not supported or safety did not pass")
        validate_plan(plan, load_catalog())
        names = [step.tool_name for step in plan.steps]
        if names not in (["retrieve_gmail_candidate_submissions"],
                         ["retrieve_gmail_candidate_submissions", "match_candidate_roles"]):
            raise ValueError("This plan cannot yet be executed")
        retrieval = plan.steps[0]
        if retrieval.depends_on:
            raise ValueError("Retrieval cannot depend on another step")
        match = plan.steps[1] if len(plan.steps) == 2 else None
        if match and (match.depends_on != [1] or "submission_ids" in match.arguments):
            raise ValueError("Matching must use the submissions retrieved in this run")
        filters = retrieval.arguments
        request = MatchRequest(
            candidate_limit=filters.get("candidate_limit", 5),
            roles_per_candidate=match.arguments.get("roles_per_candidate", 5) if match else 5,
            received_after=filters.get("received_after"), received_before=filters.get("received_before"),
            require_attachment=filters.get("require_attachment"),
            request_summary=plan.intent[:300] or "Retrieve candidate submissions",
        )
        if request.received_after and request.received_before and request.received_after > request.received_before:
            raise ValueError("Invalid received date range")
    except Exception:
        return {
            "plan_coordination": None,
            "status": "needs_clarification",
            "response_type": "intent_assessment",
            "assistant_message": "I can't execute this plan yet. Please request recent submissions, or request roles for recent submissions.",
            "workflow_events": [*state.get("workflow_events", []),
                                "Plan coordinator could not load the proposed plan; no tools were executed."],
        }

    steps = [{"step_number": index, **step.model_dump(mode="json"), "status": "pending"}
             for index, step in enumerate(plan.steps, start=1)]
    return {
        "plan_coordination": {"status": "ready", "steps": steps},
        "match_request": request.model_dump(mode="json"),
        "retrieval_mode": "baseline",
        "status": "pending",
        "response_type": "processing",
        "assistant_message": "",
        "workflow_events": [*state.get("workflow_events", []),
                            "Plan coordinator validated the requested workflow."],
    }
