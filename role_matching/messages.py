"""Fixed user-facing messages for query processing."""

GUARDRAIL_MESSAGES = {
    "malformed_input": "Please enter a valid recruiter request.",
    "input_too_large": "Please shorten your request to {max_length} characters or fewer.",
    "instruction_override": "I can't change the workflow's operating instructions.",
    "prompt_injection": "I can't process a request to change the workflow's behavior.",
    "sensitive_information": "I can't disclose credentials or internal configuration.",
    "unsafe_action": "I can't perform that action on mailbox or candidate data.",
}

SCREENING_PASSED = "Prompt passed the initial checks."
SAFETY_REJECTED = "I can't process that request. Please ask about an authorized recruiting task."
SAFETY_UNCERTAIN = "I couldn't assess this request confidently. Please rephrase it."
PLAN_READY = "Here is the proposed plan. No tools have been run."
CLARIFICATION_NEEDED = "Please clarify the requested action."
ASSESSMENT_UNAVAILABLE = "I couldn't assess this request or validate a plan. Please try again."
PLAN_LOAD_FAILED = "The proposed plan could not be loaded. Please try again."
