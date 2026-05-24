import threading
import asyncio
import sys

from app.agents.graph import agent_graph
from app.agents.state import AgentState


def run():
    print("Thread started", flush=True)
    state = AgentState(
        task_id="test123",
        analysis_mode="product_manager",
        target_product="TRAE",
        competitors=["Cursor", "Windsurf"],
        industry="developer-tools",
        collection_plan={},
        survey_questions=[],
        interview_guide=[],
        evidences=[],
        knowledge_base={},
        claims=[],
        report="",
        qa_result={},
        current_agent="",
        iterations=0,
        max_iterations=3,
        events=[],
        status="running",
        error="",
    )
    try:
        result = asyncio.run(agent_graph.ainvoke(state))
        status = result.get("status", "unknown")
        print(f"Done. Status: {status}", flush=True)
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"Error: {e}", flush=True)


t = threading.Thread(target=run, daemon=True)
t.start()
t.join(timeout=180)
print("Thread joined", flush=True)
