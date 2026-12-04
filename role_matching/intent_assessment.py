"""Tool-free model assessments and validation of catalog-based plans."""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from openai import APIConnectionError, APIStatusError, BadRequestError

from role_matching.llm_client import LLMSettings, get_llm_client
from role_matching.prompts import INTENT_ASSESSMENT_PROMPT

CATALOG = Path(__file__).parent / "tools" / "tool_catalog.csv"
MAX_ASSESSMENT_RETRIES = 3


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool_name: str = Field(min_length=1, max_length=100)
    arguments: dict[str, Any]
    depends_on: list[int] = Field(max_length=10)

class IntentAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    safety_decision: Literal["pass", "reject", "uncertain"]
    status: Literal["supported", "unsupported", "needs_clarification"]
    intent: str = Field(max_length=500)
    message: str = Field(max_length=500)
    steps: list[PlanStep] = Field(max_length=10)

def load_catalog() -> list[dict[str, Any]]:
    with CATALOG.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    catalog = [{"name": r["name"], "title": r["title"], "description": r["description"],
                "input_schema": json.loads(r["inputSchema"]),
                "validation_rules": r["validation_rules"],
                "implementation_status": r["implementation_status"]} for r in rows]
    if not catalog or len({r["name"] for r in catalog}) != len(catalog):
        raise ValueError("Invalid tool catalog")
    for row in catalog:
        Draft202012Validator.check_schema(row["input_schema"])
    return catalog

def _model_json(system: str, payload: dict[str, Any]) -> str:
    settings = LLMSettings.from_environment()
    # The assessment owns retries, so the client must not multiply them internally.
    client = get_llm_client(settings).with_options(max_retries=0)
    kwargs = {"model": settings.model, "temperature": 0,
              "messages": [{"role": "system", "content": system},
                           {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
    try:
        response = client.chat.completions.create(**kwargs, response_format={"type": "json_object"})
    except BadRequestError:
        response = client.chat.completions.create(**kwargs)
    content = (response.choices[0].message.content or "").strip()
    if content.startswith("```") and content.endswith("```"):
        content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    return content


def assess_intent(prompt: str, catalog: list[dict[str, Any]]) -> IntentAssessment:
    """Retry invalid structured output and transient service errors up to three times."""
    for attempt in range(1, MAX_ASSESSMENT_RETRIES + 2):
        try:
            content = _model_json(INTENT_ASSESSMENT_PROMPT, {"request": prompt, "tools": catalog})
            return IntentAssessment.model_validate_json(content)
        except (ValidationError, APIConnectionError, APIStatusError) as error:
            retryable = not isinstance(error, APIStatusError) or error.status_code in (408, 409, 429) or error.status_code >= 500
            if not retryable or attempt > MAX_ASSESSMENT_RETRIES:
                raise
            time.sleep(min(2 ** (attempt - 1), 4))
    raise RuntimeError("Assessment retry loop ended unexpectedly")


def validate_plan(plan: IntentAssessment, catalog: list[dict[str, Any]]) -> None:
    """Validate concrete arguments; deferred inputs require revalidation before future execution."""
    if plan.safety_decision != "pass":
        raise ValueError("Safety assessment did not pass")
    if plan.status != "supported" and plan.steps:
        raise ValueError("Non-supported requests cannot contain tool steps")
    tools = {row["name"]: row for row in catalog}
    for index, step in enumerate(plan.steps, start=1):
        if step.tool_name not in tools or any(dep < 1 or dep >= index for dep in step.depends_on):
            raise ValueError("Unknown tool or invalid dependency")
        schema = tools[step.tool_name]["input_schema"]
        # Missing inputs can be deferred only when a prior step is named; provided values still
        # receive full property validation. A future executor must validate the complete schema.
        if step.depends_on:
            schema = {k: v for k, v in schema.items() if k not in ("required", "oneOf")}
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(step.arguments)
        if "received_after" in step.arguments and "received_before" in step.arguments:
            if step.arguments["received_after"] > step.arguments["received_before"]:
                raise ValueError("Invalid date range")
