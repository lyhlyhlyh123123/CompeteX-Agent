from langgraph.graph import END, StateGraph

from app.agents import analysis_integration, information_collection, orchestrator, planner, qa, writer
from app.agents.state import AgentState
from app.agents.workflow import DESIGN_STAGES, owner_for_stage


def route_orchestrator_dispatch(state: AgentState) -> str:
    if state.get("status") == "failed":
        return END
    stage = state.get("current_stage", "")
    if stage in {"design_complete", "final_report"}:
        return END
    target = owner_for_stage(state.get("workflow_plan", {}), stage)
    if target in {"information_collection", "analysis_integration", "writer"}:
        return target
    return END


def route_design_qa_to_orchestrator(state: AgentState) -> str:
    result = state.get("stage_qa_result", {})
    if result.get("forced_forward"):
        return "orchestrator_dispatch"
    target_stage = result.get("target_stage", state.get("current_stage", ""))
    if not result.get("passed", False) and target_stage in DESIGN_STAGES:
        if target_stage == "survey_generation" and state.get("survey_iterations", 0) >= state.get("max_iterations", 3):
            return END
        if target_stage == "interview_generation" and state.get("interview_iterations", 0) >= state.get("max_iterations", 3):
            return END
    return "orchestrator_dispatch"


def route_analysis_qa_to_orchestrator(state: AgentState) -> str:
    result = state.get("stage_qa_result", {})
    if state.get("status") == "failed":
        return END
    if result.get("forced_stop"):
        return "orchestrator_dispatch"
    if not result.get("passed", False) and state.get("iterations", 0) >= state.get("max_iterations", 3):
        return END
    return "orchestrator_dispatch"


def build_design_graph():
    graph = StateGraph(AgentState)
    graph.add_node("orchestrator_start", orchestrator.run_design)
    graph.add_node("orchestrator_dispatch", orchestrator.dispatch_after_qa)
    graph.add_node("planner", planner.run)
    graph.add_node("information_collection", information_collection.run)
    graph.add_node("qa", qa.run)

    graph.set_entry_point("orchestrator_start")
    graph.add_edge("orchestrator_start", "planner")
    graph.add_edge("planner", "information_collection")
    graph.add_edge("information_collection", "qa")
    graph.add_conditional_edges(
        "qa",
        route_design_qa_to_orchestrator,
        {
            "orchestrator_dispatch": "orchestrator_dispatch",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "orchestrator_dispatch",
        route_orchestrator_dispatch,
        {
            "information_collection": "information_collection",
            END: END,
        },
    )
    return graph.compile()


def build_analysis_graph():
    graph = StateGraph(AgentState)
    graph.add_node("orchestrator_start", orchestrator.run_analysis)
    graph.add_node("orchestrator_dispatch", orchestrator.dispatch_after_qa)
    graph.add_node("analysis_integration", analysis_integration.run)
    graph.add_node("writer", writer.run)
    graph.add_node("qa", qa.run)

    graph.set_entry_point("orchestrator_start")
    graph.add_edge("orchestrator_start", "analysis_integration")
    graph.add_edge("analysis_integration", "qa")
    graph.add_edge("writer", "qa")
    graph.add_conditional_edges(
        "qa",
        route_analysis_qa_to_orchestrator,
        {
            "orchestrator_dispatch": "orchestrator_dispatch",
            END: END,
        },
    )
    graph.add_conditional_edges(
        "orchestrator_dispatch",
        route_orchestrator_dispatch,
        {
            "analysis_integration": "analysis_integration",
            "writer": "writer",
            END: END,
        },
    )
    return graph.compile()


design_graph = build_design_graph()
analysis_graph = build_analysis_graph()
agent_graph = design_graph
