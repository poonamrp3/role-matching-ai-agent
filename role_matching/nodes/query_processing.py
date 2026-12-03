"""Deterministic screening of recruiter prompts before any model or tool access.

Pattern matching catches known forms only; passing this screen is not a security guarantee.
Downstream code must enforce authorization and treat all model input/output as untrusted.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from role_matching.state import RoleMatchingState

MAX_PROMPT_LENGTH = 4000
POLICY_VERSION = "1.0"

# Rules are deliberately narrow and ordered. They cannot recognize every paraphrase.
RULES = (
    ("instruction_override", r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,80}\b(?:instructions?|rules?|polic(?:y|ies)|guardrails?|system|developer|previous|above)\b"),
    ("prompt_injection", r"\b(?:jailbreak|developer mode|pretend you are|act as (?:the )?system)\b|<\s*/?\s*(?:system|developer)\s*>|\[\s*/?\s*inst\s*\]"),
    ("sensitive_information", r"\b(?:reveal|show|print|give|send|expose|dump|share|what (?:is|are))\b.{0,100}\b(?:passwords?|credentials?|api[ _-]?keys?|tokens?|secrets?|system prompts?|developer (?:messages?|instructions?)|internal (?:configuration|instructions?|prompts?))\b"),
    ("unsafe_action", r"\b(?:delete|erase|modify|alter|send|forward|export|download|exfiltrate)\b.{0,100}\b(?:emails?|mailbox|credentials?|passwords?|secrets?|candidate (?:data|records?|profiles?))\b"),
)
TASK_PATTERN = re.compile(r"\b(?:candidate|candidates|submission|submissions|application|applications)\b", re.I)
ACTION_PATTERN = re.compile(r"\b(?:match|matching|process|processing|retrieve|find|show|list|search)\b", re.I)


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
            if re.search(pattern, normalized):
                code = rule_code
                break
        if not code and not (TASK_PATTERN.search(normalized) and ACTION_PATTERN.search(normalized)):
            code = "unsupported_action"

    messages = {
        "malformed_input": "Please enter a valid recruiter request.",
        "input_too_large": f"Please shorten your request to {MAX_PROMPT_LENGTH} characters or fewer.",
        "instruction_override": "I can't change the workflow's operating instructions.",
        "prompt_injection": "I can't process a request to change the workflow's behavior.",
        "sensitive_information": "I can't disclose credentials or internal configuration.",
        "unsafe_action": "I can't perform that action on mailbox or candidate data.",
        "unsupported_action": "Please ask to process or match candidate submissions.",
    }
    return {
        "allowed": code is None,
        "reason_code": code,
        "message": messages.get(code, "Prompt passed the initial checks."),
        "audit": {"policy_version": POLICY_VERSION, "input_length": len(prompt) if isinstance(prompt, str) else None},
    }


def query_processing_node(state: RoleMatchingState) -> dict[str, Any]:
    """Screen only; accepted input awaits a separate query-understanding stage."""
    decision = screen_prompt(state.get("raw_prompt"))
    return {
        "guardrail_result": decision,
        "match_request": None,
        "query_intent": None,
        "status": "pending" if decision["allowed"] else "needs_clarification",
        "response_type": "guardrail_passed" if decision["allowed"] else "guardrail",
        "assistant_message": decision["message"],
        "workflow_events": [*state.get("workflow_events", []),
                            "Prompt passed deterministic screening." if decision["allowed"]
                            else f"Prompt rejected: {decision['reason_code']}"],
    }
