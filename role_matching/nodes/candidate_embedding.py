"""Create local Nomic query vectors from extracted candidate text."""

from __future__ import annotations
from typing import Any

from role_matching.nomic_embeddings import NomicEmbeddingService
from role_matching.nodes.candidate_profile import CandidateProfile, profile_query
from role_matching.state import RoleMatchingState

def candidate_embedding_node(state: RoleMatchingState) -> dict[str, Any]:
    """Embed candidate text locally; raw text never leaves the MacBook through this node."""

    documents = state.get("candidate_documents", [])
    if not documents:
        return {
            "status": "failed",
            "candidate_vectors": [],
            "candidate_embedding_summary": [],
            "validation_errors": [
                *state.get("validation_errors", []),
                "No extracted candidate text is available for embedding.",
            ],
            "workflow_events": [*state.get("workflow_events", []), "Candidate embedding was not started."],
        }

    try:
        service = NomicEmbeddingService()
    except Exception:
        return {
            "status": "failed",
            "candidate_vectors": [],
            "validation_errors": [*state.get("validation_errors", []), "The candidate embedding service is unavailable."],
            "workflow_events": [*state.get("workflow_events", []), "Candidate embedding service could not be initialized."],
        }
    vectors: list[dict[str, Any]] = []
    baseline_vectors: list[dict[str, Any]] = []
    profiles = {str(item["submission_id"]): item["profile"]
                for item in state.get("candidate_profiles", [])}
    summaries: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    for document in documents:
        submission_id = str(document["submission_id"])
        try:
            if state.get("retrieval_mode") == "baseline":
                embedding = service.embed_query(str(document["candidate_text"]))
                vectors.append({"submission_id": submission_id, "vector": embedding.vector.tolist()})
                summaries.append({"submission_id": submission_id, "vector_dimensions": len(embedding.vector),
                                  "vector_norm": round(float((embedding.vector**2).sum() ** 0.5), 6),
                                  "input_token_count": embedding.token_count,
                                  "embedding_status": "completed", "query_type": "full_text"})
                continue
            structured = profiles.get(submission_id)
            if structured is None:
                errors.append({"submission_id": submission_id,
                               "error": "Validated structured profile is unavailable."})
                continue
            embedding = service.embed_query(str(document["candidate_text"]))
            baseline_vectors.append({"submission_id": submission_id, "vector": embedding.vector.tolist()})
            embedding = service.embed_query(profile_query(CandidateProfile.model_validate(structured)))
            vectors.append({"submission_id": submission_id, "vector": embedding.vector.tolist()})
            summaries.append(
                {
                    "submission_id": submission_id,
                    "vector_dimensions": len(embedding.vector),
                    "vector_norm": round(float((embedding.vector**2).sum() ** 0.5), 6),
                    "input_token_count": embedding.token_count,
                    "embedding_status": "completed",
                    "query_type": "structured",
                }
            )
        except Exception as error:
            errors.append({"submission_id": submission_id, "error": str(error)})

    if not vectors:
        return {
            "status": "failed",
            "candidate_vectors": [],
            "candidate_embedding_summary": summaries,
            "candidate_embedding_errors": errors,
            "validation_errors": [
                *state.get("validation_errors", []),
                "No candidate query vectors could be created.",
            ],
            "workflow_events": [*state.get("workflow_events", []), "Candidate embedding failed."],
        }

    return {
        "candidate_vectors": vectors,
        "baseline_candidate_vectors": baseline_vectors,
        "candidate_embedding_summary": summaries,
        "candidate_embedding_errors": errors,
        "workflow_events": [
            *state.get("workflow_events", []),
            f"Created local Nomic query vector(s) for {len(vectors)} candidate(s).",
        ],
    }
