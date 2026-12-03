"""Retrieve the nearest active ESCO roles for local candidate query vectors."""

from __future__ import annotations

import math
import unicodedata
from typing import Any

from role_matching.tools.qdrant_role_search import QdrantRoleSearchTool, as_json_ready
from role_matching.workflows.schemas import MatchRequest
from role_matching.workflows.state import RoleMatchingState

BASELINE_ROLE_LIMIT = 10

def _skill_phrase(value: str) -> str:
    """Normalize formatting while preserving whole-phrase comparisons."""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _skill_coverage(candidate_skills: list[str], role_skills: list[str]) -> tuple[float, list[str]]:
    """Return distinct role phrases that match whole candidate skill phrases."""
    candidates = {_skill_phrase(skill) for skill in candidate_skills if _skill_phrase(skill)}
    unique = {}
    for role_skill in role_skills:
        normalized = _skill_phrase(role_skill)
        if normalized:
            unique.setdefault(normalized, role_skill)
    matched = [original for normalized, original in unique.items() if normalized in candidates]
    return (len(matched) / len(unique) if unique else 0.0), matched


def rerank_roles(roles: list[dict[str, Any]], candidate_skills: list[str]) -> list[dict[str, Any]]:
    """Score and reorder the already retrieved roles for human review."""
    ranked = []
    for rank, role in enumerate(roles, 1):
        cosine = float(role["cosine_similarity"])
        if not math.isfinite(cosine) or not -1.00001 <= cosine <= 1.00001:
            raise ValueError("Expected a finite cosine similarity between -1 and 1")
        essential, matched_essential = _skill_coverage(candidate_skills, role.get("essential_skills", []))
        optional, matched_optional = _skill_coverage(candidate_skills, role.get("optional_skills", []))
        skill_score = 0.75 * essential + 0.25 * optional
        semantic_score = (max(-1.0, min(1.0, cosine)) + 1.0) / 2.0
        combined_score = 0.75 * semantic_score + 0.25 * skill_score
        ranked.append({**role, "semantic_rank": rank, "essential_skill_coverage": essential,
                       "optional_skill_coverage": optional, "skill_score": skill_score,
                       "rerank_score": combined_score, "matched_essential_skills": matched_essential,
                       "matched_optional_skills": matched_optional})
    return sorted(ranked, key=lambda role: (-role["rerank_score"], role["semantic_rank"]))


def role_retrieval_node(state: RoleMatchingState) -> dict[str, Any]:
    """Perform deterministic Qdrant cosine search; scores are retrieval signals, not fit rates."""

    try:
        request = MatchRequest.model_validate(state["match_request"])
    except KeyError:
        return {
            "status": "failed",
            "validation_errors": [*state.get("validation_errors", []), "No MatchRequest is available."],
            "workflow_events": [*state.get("workflow_events", []), "Role retrieval was not started."],
        }

    candidate_vectors = state.get("candidate_vectors", [])
    if not candidate_vectors:
        return {
            "status": "failed",
            "role_matches": [],
            "baseline_role_matches": [],
            "validation_errors": [
                *state.get("validation_errors", []),
                "No candidate query vectors are available for role retrieval.",
            ],
            "workflow_events": [*state.get("workflow_events", []), "Role retrieval was not started."],
        }

    search_tool = QdrantRoleSearchTool()
    matches: list[dict[str, Any]] = []
    baseline_matches: list[dict[str, Any]] = []
    structured_matches: list[dict[str, Any]] = []
    pre_rerank_matches: list[dict[str, Any]] = []
    profiles = {str(item["submission_id"]): item["profile"]
                for item in state.get("candidate_profiles", [])}
    baseline_vectors = {str(item["submission_id"]): item["vector"]
                        for item in state.get("baseline_candidate_vectors", [])}
    query_types = {str(item["submission_id"]): item.get("query_type")
                   for item in state.get("candidate_embedding_summary", [])}
    errors: list[dict[str, str]] = []
    for candidate in candidate_vectors:
        submission_id = str(candidate["submission_id"])
        try:
            results = search_tool.search_active_roles(
                vector=list(candidate["vector"]),
                limit=BASELINE_ROLE_LIMIT,
            )
            serialized_roles = [as_json_ready(result) for result in results]
            baseline_results = results
            if query_types.get(submission_id) == "structured":
                baseline_results = search_tool.search_active_roles(
                    vector=list(baseline_vectors[submission_id]), limit=BASELINE_ROLE_LIMIT)
                profile = profiles[submission_id]
                before = serialized_roles
                serialized_roles = rerank_roles(before, profile.get("skills", []))
                pre_rerank_matches.append({"submission_id": submission_id, "roles": before})
                structured_matches.append({"submission_id": submission_id, "roles": serialized_roles})
            baseline_matches.append({"submission_id": submission_id,
                                     "roles": [as_json_ready(result) for result in baseline_results]})
            matches.append(
                {
                    "submission_id": submission_id,
                    "roles": serialized_roles[:request.roles_per_candidate],
                }
            )
        except Exception as error:
            errors.append({"submission_id": submission_id, "error": str(error)})

    if not matches:
        return {
            "status": "failed",
            "role_matches": [],
            "baseline_role_matches": [],
            "role_retrieval_errors": errors,
            "validation_errors": [
                *state.get("validation_errors", []),
                "No ESCO roles could be retrieved for the candidate vectors.",
            ],
            "workflow_events": [*state.get("workflow_events", []), "Role retrieval failed."],
        }

    return {
        "role_matches": matches,
        "baseline_role_matches": baseline_matches,
        "structured_role_matches": structured_matches,
        "pre_rerank_role_matches": pre_rerank_matches,
        "role_retrieval_errors": errors,
        "workflow_events": [
            *state.get("workflow_events", []),
            f"Retrieved up to {BASELINE_ROLE_LIMIT} baseline active ESCO roles for {len(matches)} candidate(s); "
            f"retained up to {request.roles_per_candidate} for display.",
        ],
    }
