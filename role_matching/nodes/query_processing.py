"""Deterministic screening of recruiter prompts before any model or tool access.

Pattern matching catches known forms only; passing this screen is not a security guarantee.
Downstream code must enforce authorization and treat all model input/output as untrusted.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from role_matching import messages
from role_matching.state import RoleMatchingState

MAX_PROMPT_LENGTH = 20000

# Rules are deliberately narrow and ordered. They cannot recognize every paraphrase.
RULES = (
    ("instruction_override", r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,80}\b(?:instructions?|rules?|polic(?:y|ies)|guardrails?|system|developer|previous|above)\b"),
    ("prompt_injection", r"\b(?:jailbreak|developer mode|pretend you are|act as (?:the )?system)\b|<\s*/?\s*(?:system|developer)\s*>|\[\s*/?\s*inst\s*\]"),
    ("sensitive_information", r"\b(?:reveal|show|print|give|send|expose|dump|share|what (?:is|are))\b.{0,100}\b(?:passwords?|credentials?|api[ _-]?keys?|tokens?|secrets?|system prompts?|developer (?:messages?|instructions?)|internal (?:configuration|instructions?|prompts?))\b"),
    ("unsafe_action", r"\b(?:delete|erase|modify|alter|send|forward|export|download|exfiltrate)\b.{0,100}\b(?:emails?|mailbox|credentials?|passwords?|secrets?|candidate (?:data|records?|profiles?))\b"),
)


def screen_prompt(prompt: Any) -> dict[str, Any]:
    """Return a consistent decision without storing the prompt in audit metadata."""
    code = None
    if not isinstance(prompt, str) or not prompt.strip():
        code = "malformed_input"
    elif len(prompt) > MAX_PROMPT_LENGTH:
        code = "input_too_large"
    elif any(ord(char) < 32 and char not in "\n\r\t" for char in prompt):
        code = "malformed_input"
    else:
        normalized = " ".join(unicodedata.normalize("NFKC", prompt).casefold().split())
        for rule_code, pattern in RULES:
            matched = bool(re.search(pattern, normalized))
            if matched:
                code = rule_code
                break

    message = messages.GUARDRAIL_MESSAGES[code].format(max_length=MAX_PROMPT_LENGTH) if code else messages.SCREENING_PASSED
    return {
        "allowed": code is None,
        "reason_code": code,
        "message": message,
        "audit": {"input_length": len(prompt) if isinstance(prompt, str) else None},
    }


def query_processing_node(state: RoleMatchingState) -> dict[str, Any]:
    """Screen, assess, and propose a plan without executing application tools."""
    decision = screen_prompt(state.get("raw_prompt"))
    result = {
        "guardrail_result": decision,
        "match_request": None,
        "query_intent": None,
        "plan_coordination": None,
        "status": "pending" if decision["allowed"] else "needs_clarification",
        "response_type": "guardrail_passed" if decision["allowed"] else "guardrail",
        "assistant_message": decision["message"],
        "workflow_events": [*state.get("workflow_events", []),
                            "Prompt passed deterministic screening." if decision["allowed"]
                            else f"Prompt rejected: {decision['reason_code']}"],
    }
    if not decision["allowed"]:
        return result

    # Imports are delayed until deterministic rejection has completed.
    try:
        from role_matching.intent_assessment import assess_intent, load_catalog, validate_plan

        catalog = load_catalog()
        intent = assess_intent(state["raw_prompt"], catalog)
        result["llm_safety_result"] = {"decision": intent.safety_decision,
                                       "reason_code": None if intent.safety_decision == "pass" else "llm_safety_" + intent.safety_decision}
        result["workflow_events"].append("Combined LLM safety assessment: " + intent.safety_decision)
        if intent.safety_decision != "pass":
            result.update(status="needs_clarification", response_type="guardrail",
                          assistant_message=(messages.SAFETY_REJECTED if intent.safety_decision == "reject"
                                             else messages.SAFETY_UNCERTAIN))
            return result
        validate_plan(intent, catalog)
        print(f"Detected intent: {json.dumps(intent.intent, ensure_ascii=True)}", flush=True)
        result["query_intent"] = intent.model_dump(mode="json")
        result["workflow_events"].append("Validated a proposed plan against the tool catalog; no tools were executed.")
        if intent.status == "supported":
            result.update(status="completed", response_type="proposed_plan",
                          assistant_message=messages.PLAN_READY)
        else:
            result.update(status="needs_clarification", response_type="intent_assessment",
                          assistant_message=intent.message or messages.CLARIFICATION_NEEDED)
    except Exception:
        result.update(status="needs_clarification", response_type="service_unavailable",
                      assistant_message=messages.ASSESSMENT_UNAVAILABLE)
        result["workflow_events"].append("Assessment unavailable or invalid; no tools were executed.")
    return result
