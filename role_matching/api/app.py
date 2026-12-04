"""Local FastAPI boundary around the role-matching LangGraph.

This API intentionally returns only safe, recruiter-facing workflow output. Raw candidate text,
candidate vectors, Gmail OAuth material, and local database credentials never leave the backend.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from role_matching.tools.gmail_candidate_submissions import GmailCredentialStore
from role_matching.tools.retrieval_comparison import make_report, make_skill_report
from role_matching.agent import build_role_matching_graph


load_dotenv()

app = FastAPI(title="RoleMatch AI", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["POST", "GET"],
    allow_headers=["*"],
)


class WorkflowRequest(BaseModel):
    prompt: str
    conversation_id: str = Field(min_length=1, max_length=100)


# Local, short-lived conversation state for the demo. Only already-safe, formatted role results
# are retained: never raw Gmail text, résumés, candidate vectors, or OAuth material.
_CONVERSATIONS: dict[str, dict[str, Any]] = {}

GMAIL_CONNECTION_ID_ENV = "GMAIL_CONNECTION_ID"
GMAIL_CLIENT_SECRETS_PATH_ENV = "GMAIL_OAUTH_CLIENT_SECRETS_PATH"
DEFAULT_GMAIL_CONNECTION_ID = "demo-applications-mailbox"
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output"
_gmail_connection_lock = threading.Lock()
_gmail_connection_job: dict[str, str | int | None] = {
    "status": "idle",
    "message": None,
    "attempt_id": 0,
}


def _gmail_store() -> GmailCredentialStore:
    return GmailCredentialStore(
        connection_id=os.getenv(GMAIL_CONNECTION_ID_ENV, DEFAULT_GMAIL_CONNECTION_ID)
    )


def _oauth_client_secrets_path() -> Path:
    configured_path = os.getenv(GMAIL_CLIENT_SECRETS_PATH_ENV, "").strip()
    if not configured_path:
        raise RuntimeError(
            f"{GMAIL_CLIENT_SECRETS_PATH_ENV} is not configured for this local API."
        )
    client_secrets_path = Path(configured_path).expanduser()
    if not client_secrets_path.is_file():
        raise RuntimeError("The configured local Google OAuth client file could not be found.")
    return client_secrets_path


def _run_gmail_connection(attempt_id: int) -> None:
    """Run Google consent outside the request thread and retain only status for the UI."""

    try:
        _gmail_store().connect(_oauth_client_secrets_path())
    except Exception:  # OAuth internals remain backend-only.
        with _gmail_connection_lock:
            if _gmail_connection_job["attempt_id"] != attempt_id:
                return
            _gmail_connection_job.update(
                status="failed",
                message=(
                    "The secure Gmail connection was not completed. Send your request again "
                    "when you are ready to reconnect."
                ),
            )
        return
    with _gmail_connection_lock:
        if _gmail_connection_job["attempt_id"] != attempt_id:
            return
        _gmail_connection_job.update(
            status="connected",
            message="Gmail was connected and the encrypted local credential was stored.",
        )


def _gmail_connection_status() -> dict[str, str | bool | None]:
    """Return safe connection state, never OAuth token data or client configuration."""

    try:
        connected = _gmail_store().has_stored_connection()
    except RuntimeError:
        return {
            "connected": False,
            "in_progress": False,
            "message": "Gmail connection setup is not available right now.",
        }
    if connected:
        return {
            "connected": True,
            "in_progress": False,
            "message": "Gmail is connected for this local session.",
        }
    with _gmail_connection_lock:
        job_status = _gmail_connection_job["status"]
        job_message = _gmail_connection_job["message"]
    return {
        "connected": connected,
        "in_progress": job_status == "in_progress",
        "message": job_message,
    }


def _begin_gmail_connection() -> dict[str, str | bool | None]:
    """Start browser consent when needed and return only recruiter-friendly state."""

    try:
        _oauth_client_secrets_path()
        store = _gmail_store()
    except RuntimeError:
        return {
            "connected": False,
            "in_progress": False,
            "message": (
                "I cannot start the secure Gmail connection right now. Please try the request "
                "again shortly."
            ),
        }

    if store.has_stored_connection():
        return {
            "connected": True,
            "in_progress": False,
            "message": "Gmail is already connected for this local session.",
        }

    with _gmail_connection_lock:
        # A recruiter may submit again after closing an unfinished consent tab. The new attempt
        # uses another loopback callback and supersedes its status; a stale attempt cannot later
        # overwrite the current status because it carries a different attempt identifier.
        attempt_id = int(_gmail_connection_job["attempt_id"] or 0) + 1
        _gmail_connection_job.update(status="in_progress", message=None, attempt_id=attempt_id)

    threading.Thread(
        target=_run_gmail_connection,
        args=(attempt_id,),
        name="gmail-oauth",
        daemon=True,
    ).start()
    return {
        "connected": False,
        "in_progress": True,
        "message": (
            "I opened a secure Google sign-in window for the applications mailbox. Complete "
            "authorization there, then send your request again."
        ),
    }



def safe_workflow_response(result: dict[str, Any]) -> dict[str, Any]:
    """Select only API-safe fields from LangGraph state."""

    return {
        "status": result.get("status"),
        "response_type": result.get("response_type", "match_results"),
        "assistant_message": result.get("assistant_message"),
        "guardrail_result": result.get("guardrail_result"),
        "llm_safety_result": result.get("llm_safety_result"),
        "query_intent": result.get("query_intent"),
        "plan_coordination": result.get("plan_coordination"),
        "follow_up": result.get("follow_up"),
        "response_plan": result.get("response_plan"),
        "match_request": result.get("match_request"),
        "gmail_connection_ok": result.get("gmail_connection_ok"),
        "submission_references": result.get("submission_references", []),
        "candidate_extraction_summary": result.get("candidate_extraction_summary", []),
        "candidate_profile_errors": result.get("candidate_profile_errors", []),
        "candidate_embedding_summary": result.get("candidate_embedding_summary", []),
        "formatted_results": result.get("formatted_results", []),
        "role_retrieval_errors": result.get("role_retrieval_errors", []),
        "validation_errors": result.get("validation_errors", []),
        "workflow_events": result.get("workflow_events", []),
    }


def save_structured_results(result: dict[str, Any], output_dir: Path) -> str | None:
    """Save role-only comparison data for successful structured UI runs."""
    matches = result.get("structured_role_matches", [])
    if not matches:
        return None
    fields = ("role_id", "title", "cosine_similarity", "description", "essential_skills", "optional_skills",
              "semantic_rank", "essential_skill_coverage", "optional_skill_coverage", "skill_score",
              "rerank_score", "matched_essential_skills", "matched_optional_skills")

    def safe_roles(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {"submission_id": str(candidate["submission_id"]), "roles": [
                {key: role[key] for key in fields if key in role}
                for role in candidate.get("roles", [])
            ]}
            for candidate in candidates
        ]
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "structured-results.json"
    descriptor, temp_path = tempfile.mkstemp(prefix=".structured-results-", suffix=".tmp", dir=output_dir)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump({"retrieval_mode": "structured", "structured_role_matches": safe_roles(matches),
                       "pre_rerank_role_matches": safe_roles(result.get("pre_rerank_role_matches", []))},
                      file, indent=2)
            file.write("\n")
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)
    return str(path)


@app.get("/api/skill-comparison", response_class=HTMLResponse)
def skill_comparison_report() -> HTMLResponse:
    """Show the latest structured-query roles before and after reranking."""
    try:
        results = json.loads((OUTPUT_DIR / "structured-results.json").read_text(encoding="utf-8"))
        report = make_skill_report(results)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="No structured results found. Run the workflow first.")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Skill comparison is unavailable. Run the structured workflow again.")
    return HTMLResponse(report, headers={"Cache-Control": "no-store"})


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "RoleMatch AI local API"}


@app.get("/api/comparison", response_class=HTMLResponse)
def comparison_report() -> HTMLResponse:
    """Generate and open the saved HTML report from both result files."""
    try:
        baseline = json.loads((OUTPUT_DIR / "baseline-results.json").read_text(encoding="utf-8"))
        structured = json.loads((OUTPUT_DIR / "structured-results.json").read_text(encoding="utf-8"))
        report = make_report(baseline, structured)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="The baseline or structured results file is missing. Run the workflow first.")
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Cannot compare these results. Check that the saved baseline and this run contain the same candidate submissions.")
    try:
        descriptor, temp_path = tempfile.mkstemp(prefix=".retrieval-comparison-", suffix=".tmp", dir=OUTPUT_DIR)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(report)
            os.replace(temp_path, OUTPUT_DIR / "retrieval-comparison.html")
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
    except OSError:
        raise HTTPException(status_code=500, detail="The HTML comparison could not be saved.")
    return HTMLResponse(report, headers={"Cache-Control": "no-store"})


@app.get("/api/gmail/connection")
def gmail_connection_status() -> dict[str, str | bool | None]:
    """Report whether the local demo has an encrypted Gmail connection record."""

    return _gmail_connection_status()


@app.post("/api/gmail/connect")
def connect_gmail() -> dict[str, str | bool | None]:
    """Compatibility endpoint; normal recruiter requests start this flow automatically."""

    return _begin_gmail_connection()


@app.post("/api/run-workflow")
async def run_workflow(request: WorkflowRequest) -> dict[str, Any]:
    """Run one local demo workflow.

    This deliberately runs on the local server thread: the workflow makes controlled calls to
    localhost-only services (Gemini Web2API, Qdrant, and Gmail tooling) and the demo handles one
    recruiter request at a time.
    """

    graph = build_role_matching_graph()
    result = graph.invoke(
        {
            "raw_prompt": request.prompt,
            "status": "pending",
            "validation_errors": [],
            "workflow_events": [],
        }
    )
    response = safe_workflow_response(result)
    if result.get("structured_role_matches"):
        try:
            response["results_file"] = save_structured_results(
                result, OUTPUT_DIR)
            response["comparison_available"] = True
            response["skill_comparison_available"] = bool(result.get("pre_rerank_role_matches"))
        except OSError:
            response["results_file_error"] = "Results were displayed, but the JSON file could not be saved."
    if response["response_type"] == "gmail_connection_required":
        connection = _begin_gmail_connection()
        response["assistant_message"] = str(connection["message"])
        response["gmail_connection_ok"] = False
        response["response_type"] = "gmail_connection_required"
    if response["formatted_results"]:
        _CONVERSATIONS[request.conversation_id] = {
            "formatted_results": response["formatted_results"],
            "role_matches": result.get("role_matches", []),
        }
    return response
