"""Top-level LangGraph composition for the role-matching system.

Open this file to see the system-level workflow. Each named node is implemented in a single module
under `nodes/`, so later Gmail, profile, embedding, retrieval, and response nodes can be
added here without turning this file into an implementation dump.

Current workflow: query processing and plan coordination route supported requests to Gmail
retrieval; matching requests additionally use candidate extraction, baseline embedding, and
role retrieval before formatting. Requests that fail validation stop before tool access.
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from role_matching.nodes.candidate_embedding import candidate_embedding_node
from role_matching.nodes.candidate_profile import candidate_profile_node
from role_matching.nodes.candidate_text_extraction import candidate_text_extraction_node
from role_matching.nodes.gmail_connection import gmail_connection_node
from role_matching.nodes.gmail_retrieval import gmail_retrieval_node
from role_matching.nodes.query_processing import query_processing_node
from role_matching.nodes.plan_coordinator import plan_coordinator_node
from role_matching.nodes.execution_result import execution_failure_node, execution_result_node
from role_matching.nodes.response_planning import response_planning_node
from role_matching.nodes.result_formatting import result_formatting_node
from role_matching.nodes.role_retrieval import role_retrieval_node
from role_matching.state import RoleMatchingState


def _route_after_query_processing(state: RoleMatchingState) -> str:
    """Only load plans produced by a successful query assessment."""

    if state.get("status") == "completed" and state.get("response_type") == "proposed_plan" and state.get("query_intent"):
        return "plan_coordinator"
    return "end"


def _route_after_gmail_connection(state: RoleMatchingState) -> str:
    """Do not read even approved-label metadata when credential validation failed."""

    return "gmail_retrieval" if state.get("gmail_connection_ok") else "execution_failure"


def _route_after_gmail_retrieval(state: RoleMatchingState) -> str:
    """Only extract candidate text when the plan requests matching."""
    if state.get("status") in ("failed", "needs_clarification"):
        return "execution_failure"
    steps = (state.get("plan_coordination") or {}).get("steps", [])
    if len(steps) == 2 and state.get("submission_references"):
        return "candidate_text_extraction"
    return "execution_result"


def _route_after_candidate_extraction(state: RoleMatchingState) -> str:
    """Only create vectors when at least one candidate yielded usable text."""

    if not state.get("candidate_documents"):
        return "end"
    return "candidate_embedding" if state.get("retrieval_mode") == "baseline" else "candidate_profile"


def _route_after_candidate_embedding(state: RoleMatchingState) -> str:
    """Only query Qdrant when at least one valid local candidate vector was created."""

    return "role_retrieval" if state.get("candidate_vectors") else "execution_failure"


def _route_after_role_retrieval(state: RoleMatchingState) -> str:
    """Plan presentation only after deterministic role retrieval succeeds."""

    return "response_planning" if state.get("role_matches") else "end"


def build_role_matching_graph():
    """Compile the system-level graph.

    Deterministic result formatting follows Qdrant role retrieval. The graph intentionally ends
    before any optional future explanation feature, which must stay grounded in retrieved evidence.
    """

    graph = StateGraph(RoleMatchingState)
    graph.add_node("query_processing", query_processing_node)
    graph.add_node("plan_coordinator", plan_coordinator_node)
    graph.add_node("execution_result", execution_result_node)
    graph.add_node("execution_failure", execution_failure_node)
    graph.add_node("gmail_connection", gmail_connection_node)
    graph.add_node("gmail_retrieval", gmail_retrieval_node)
    graph.add_node("candidate_text_extraction", candidate_text_extraction_node)
    graph.add_node("candidate_profile", candidate_profile_node)
    graph.add_node("candidate_embedding", candidate_embedding_node)
    graph.add_node("role_retrieval", role_retrieval_node)
    graph.add_node("response_planning", response_planning_node)
    graph.add_node("result_formatting", result_formatting_node)
    graph.add_edge(START, "query_processing")
    graph.add_conditional_edges("query_processing", _route_after_query_processing,
                                {"plan_coordinator": "plan_coordinator", "end": END})
    graph.add_conditional_edges("plan_coordinator", lambda state: "gmail_connection" if (state.get("plan_coordination") or {}).get("status") == "ready" else "end", {"gmail_connection": "gmail_connection", "end": END})
    graph.add_conditional_edges("gmail_connection", _route_after_gmail_connection, {"gmail_retrieval": "gmail_retrieval", "execution_failure": "execution_failure"})
    graph.add_conditional_edges("gmail_retrieval", _route_after_gmail_retrieval, {"candidate_text_extraction": "candidate_text_extraction", "execution_result": "execution_result", "execution_failure": "execution_failure"})
    graph.add_conditional_edges("candidate_text_extraction", lambda state: "candidate_embedding" if state.get("status") != "failed" and state.get("candidate_documents") else "execution_failure", {"candidate_embedding": "candidate_embedding", "execution_failure": "execution_failure"})
    graph.add_conditional_edges("candidate_embedding", _route_after_candidate_embedding, {"role_retrieval": "role_retrieval", "execution_failure": "execution_failure"})
    graph.add_conditional_edges("role_retrieval", lambda state: "result_formatting" if state.get("role_matches") else "execution_failure", {"result_formatting": "result_formatting", "execution_failure": "execution_failure"})
    graph.add_edge("result_formatting", "execution_result")
    graph.add_edge("execution_result", END)
    graph.add_edge("execution_failure", END)

    '''graph.add_conditional_edges(
        "query_processing",
        _route_after_query_processing,
        {"gmail_connection": "gmail_connection", "end": END},
    )
    graph.add_conditional_edges(
        "gmail_connection",
        _route_after_gmail_connection,
        {"gmail_retrieval": "gmail_retrieval", "end": END},
    )
    graph.add_conditional_edges(
        "gmail_retrieval",
        _route_after_gmail_retrieval,
        {"candidate_text_extraction": "candidate_text_extraction", "end": END},
    )
    graph.add_conditional_edges(
        "candidate_text_extraction",
        _route_after_candidate_extraction,
        {"candidate_profile": "candidate_profile", "candidate_embedding": "candidate_embedding", "end": END},
    )
    graph.add_edge("candidate_profile", "candidate_embedding")
    graph.add_conditional_edges(
        "candidate_embedding",
        _route_after_candidate_embedding,
        {"role_retrieval": "role_retrieval", "end": END},
    )
    graph.add_conditional_edges(
        "role_retrieval",
        _route_after_role_retrieval,
        {"response_planning": "response_planning", "end": END},
    )
    graph.add_edge("response_planning", "result_formatting")
    graph.add_edge("result_formatting", END)'''
    return graph.compile()


graph = build_role_matching_graph()
