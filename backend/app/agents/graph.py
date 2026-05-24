from langgraph.graph import END, StateGraph

from app.agents import (
    analyst,
    evidence_builder,
    interview,
    interview_qa,
    orchestrator,
    planner,
    qa,
    structurer,
    survey,
    survey_qa,
    writer,
)
from app.agents.state import AgentState


def route_survey_qa(state: AgentState) -> str:
    result = state.get("survey_qa_result", {})
    if not result or result.get("passed", True):
        return "interview"
    if state.get("survey_iterations", 0) >= state.get("max_iterations", 3):
        return "interview"
    return "survey"


def route_interview_qa(state: AgentState) -> str:
    result = state.get("interview_qa_result", {})
    if not result or result.get("passed", True):
        return END
    if state.get("interview_iterations", 0) >= state.get("max_iterations", 3):
        return END
    return "interview"


def route_report_qa(state: AgentState) -> str:
    if state.get("status") == "failed":
        return END
    result = state.get("qa_result", {})
    if not result or result.get("passed", False):
        return END
    if state.get("iterations", 0) >= state.get("max_iterations", 3):
        return END
    next_node = result.get("next_node", "")
    if next_node in ["evidence_builder", "structurer", "analyst", "writer"]:
        return next_node
    return END


def build_design_graph():
    graph = StateGraph(AgentState)
    graph.add_node("orchestrator", orchestrator.run_design)
    graph.add_node("planner", planner.run)
    graph.add_node("survey", survey.run)
    graph.add_node("survey_qa", survey_qa.run)
    graph.add_node("interview", interview.run)
    graph.add_node("interview_qa", interview_qa.run)

    graph.set_entry_point("orchestrator")
    graph.add_edge("orchestrator", "planner")
    graph.add_edge("planner", "survey")
    graph.add_edge("survey", "survey_qa")
    graph.add_conditional_edges("survey_qa", route_survey_qa, {"survey": "survey", "interview": "interview"})
    graph.add_edge("interview", "interview_qa")
    graph.add_conditional_edges("interview_qa", route_interview_qa, {"interview": "interview", END: END})
    return graph.compile()


def build_analysis_graph():
    graph = StateGraph(AgentState)
    graph.add_node("orchestrator", orchestrator.run_analysis)
    graph.add_node("evidence_builder", evidence_builder.run)
    graph.add_node("structurer", structurer.run)
    graph.add_node("analyst", analyst.run)
    graph.add_node("writer", writer.run)
    graph.add_node("qa", qa.run)

    graph.set_entry_point("orchestrator")
    graph.add_edge("orchestrator", "evidence_builder")
    graph.add_edge("evidence_builder", "structurer")
    graph.add_edge("structurer", "analyst")
    graph.add_edge("analyst", "writer")
    graph.add_edge("writer", "qa")
    graph.add_conditional_edges(
        "qa",
        route_report_qa,
        {
            "evidence_builder": "evidence_builder",
            "structurer": "structurer",
            "analyst": "analyst",
            "writer": "writer",
            END: END,
        },
    )
    return graph.compile()


design_graph = build_design_graph()
analysis_graph = build_analysis_graph()

# Backward-compatible name used by older smoke scripts.
agent_graph = design_graph
