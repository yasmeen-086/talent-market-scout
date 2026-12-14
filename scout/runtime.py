"""Shared setup and same-thread invocation used by the CLI and UI."""

import os
from uuid import uuid4

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langgraph.types import Command

from .graph import build_graph
from .jobs import JobsClient
from .schema import HiringRequest


def setup(source=None):
    load_dotenv()
    source = source or os.getenv("JOBS_SOURCE", "remotive")
    if source not in {"adzuna", "himalayas", "remotive"}:
        raise ValueError("Set JOBS_SOURCE to remotive, himalayas or adzuna.")
    client = JobsClient(source, os.getenv("ADZUNA_APP_ID", ""), os.getenv("ADZUNA_APP_KEY", ""))
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise ValueError("Add OPENAI_API_KEY to .env to run the model-backed agent.")
    base_url = os.getenv("OPENAI_BASE_URL") or None
    model = ChatOpenAI(
        model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"), api_key=key,
        base_url=base_url, temperature=0, timeout=90 if base_url else 35, max_retries=0,
    )
    if source == "himalayas":
        return build_graph(client, model, batch_size=2, limit_to_target=True)
    return build_graph(client, model)


def start(graph, request: HiringRequest):
    config = {"configurable": {"thread_id": uuid4().hex}, "max_concurrency": 3}
    return config, graph.invoke({"request": request}, config=config)


def resume(graph, config, answers: dict[str, str]):
    snapshot = graph.get_state(config)
    if not any(task.interrupts for task in snapshot.tasks):
        raise ValueError("This graph thread has no pending clarification.")
    return graph.invoke(Command(resume=answers), config=config)


def pending_questions(state: dict):
    pending = state.get("__interrupt__", ())
    return pending[0].value["questions"] if pending else []
