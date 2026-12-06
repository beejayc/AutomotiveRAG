"""LangGraph StateGraph builder for the AutoSafety Intelligence RAG backend.

Wires all nodes, deterministic conditional routers, dynamic ``Send()``
sub-query fan-out, the 3-iteration ``context_grader -> query_planner`` retry
loop, the 1-pass ``response_validator -> response_drafter`` repair loop, and
optional checkpointer persistence (``MemorySaver`` in tests,
``AsyncPostgresSaver`` in production).

Topology Summary::

    START -> load_state -> intent_understand
      |-- [jailbreak / out_of_domain]      -> safe_refusal -> persist_state -> END
      |-- [out_of_poc_scope]               -> response_drafter -> response_validator -> persist_state -> END
      |-- [followup_in_context + context]  -> direct_answer -> response_validator -> persist_state -> END
      +-- [safety_query]                   -> query_planner
                                                --(Send fan-out)--> retrieve_worker(1..N)
                                                --> merge_context -> context_grader
                                                      |-- [irrelevant & retry < 3] -> query_planner
                                                      +-- [sufficient | retry >= 3] -> response_drafter
                                                                                         --> response_validator
                                                                                               |-- [failed & repair < 1] -> response_drafter
                                                                                               +-- [valid | repair >= 1] -> persist_state -> END
"""

from __future__ import annotations

from functools import partial

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from rag.graph.nodes import (
    GraphDependencies,
    context_grader_node,
    direct_answer_node,
    intent_understand_node,
    load_state_node,
    merge_context_node,
    persist_state_node,
    query_planner_node,
    response_drafter_node,
    response_validator_node,
    retrieve_worker_node,
    safe_refusal_node,
)
from rag.graph.routers import (
    fan_out_sub_queries,
    route_after_grader,
    route_after_intent,
    route_after_validator,
)
from rag.state import AgentState


def build_rag_graph(
    deps: GraphDependencies,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Compile the AutoSafety Intelligence 9-stage LangGraph state machine.

    Binds ``deps`` cleanly onto every node function via ``functools.partial`` so
    no global singletons are required and multiple isolated graph instances can
    coexist in tests or multi-worker FastAPI deployments.

    Args:
        deps: Injected ``GraphDependencies`` container (settings, LLMs,
            decision engine, retriever registry, and guardrail pipeline).
        checkpointer: Optional LangGraph checkpointer (e.g., ``MemorySaver`` for
            offline tests or ``AsyncPostgresSaver`` for Railway production).

    Returns:
        A compiled ``CompiledStateGraph`` ready for ``ainvoke`` / ``astream``.
    """
    builder: StateGraph = StateGraph(AgentState)

    # Register nodes with injected dependencies
    builder.add_node("load_state", partial(load_state_node, deps=deps))
    builder.add_node("intent_understand", partial(intent_understand_node, deps=deps))
    builder.add_node("safe_refusal", partial(safe_refusal_node, deps=deps))
    builder.add_node("direct_answer", partial(direct_answer_node, deps=deps))
    builder.add_node("query_planner", partial(query_planner_node, deps=deps))
    builder.add_node("retrieve_worker", partial(retrieve_worker_node, deps=deps))
    builder.add_node("merge_context", partial(merge_context_node, deps=deps))
    builder.add_node("context_grader", partial(context_grader_node, deps=deps))
    builder.add_node("response_drafter", partial(response_drafter_node, deps=deps))
    builder.add_node("response_validator", partial(response_validator_node, deps=deps))
    builder.add_node("persist_state", partial(persist_state_node, deps=deps))

    # Entry & intent classification
    builder.add_edge(START, "load_state")
    builder.add_edge("load_state", "intent_understand")

    # Dispatcher conditional edge
    builder.add_conditional_edges(
        "intent_understand",
        route_after_intent,
        {
            "safe_refusal": "safe_refusal",
            "direct_answer": "direct_answer",
            "query_planner": "query_planner",
            "response_drafter": "response_drafter",
        },
    )

    # Safe refusal bypasses validator & persists directly
    builder.add_edge("safe_refusal", "persist_state")

    # Direct follow-up answers still pass through Presidio & safety validation
    builder.add_edge("direct_answer", "response_validator")

    # Dynamic Send() fan-out from query_planner -> retrieve_worker(1..N) -> merge_context
    builder.add_conditional_edges(
        "query_planner",
        fan_out_sub_queries,
        ["retrieve_worker", "merge_context"],
    )
    builder.add_edge("retrieve_worker", "merge_context")
    builder.add_edge("merge_context", "context_grader")

    # 3-iteration grader feedback loop
    builder.add_conditional_edges(
        "context_grader",
        partial(route_after_grader, max_retries=deps.settings.max_grader_retries),
        {
            "query_planner": "query_planner",
            "response_drafter": "response_drafter",
        },
    )

    # Drafting -> Validation -> (optional 1 repair pass) -> Persist -> END
    builder.add_edge("response_drafter", "response_validator")
    builder.add_conditional_edges(
        "response_validator",
        partial(route_after_validator, max_repairs=deps.settings.max_validator_repairs),
        {
            "response_drafter": "response_drafter",
            "persist_state": "persist_state",
        },
    )
    builder.add_edge("persist_state", END)

    return builder.compile(checkpointer=checkpointer)
