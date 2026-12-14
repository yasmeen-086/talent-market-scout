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


def invoke(graph, inputs, config, on_progress=None):
    if on_progress is None:
        return graph.invoke(inputs, config=config)

    state = {}
    pending_count = finished = 0
    for mode, update in graph.stream(inputs, config=config, stream_mode=["updates", "values"]):
        if mode == "values":
            state = update
        elif "assess_request" in update and not update["assess_request"]["questions"]:
            on_progress("Planning your search…")
        elif "plan" in update:
            on_progress("Searching the jobs API…")
        elif "fetch" in update:
            count = len(update["fetch"]["pending"])
            pending_count, finished = count, 0
            if count:
                on_progress(f"Analysing {count} new postings for skills and pay…")
        elif "analyse_batch" in update:
            finished += 1
            on_progress(f"Analysing {pending_count} postings · {finished} batches complete")
        elif "broaden" in update:
            on_progress("Broadening the search for more relevant postings…")
        elif "pool" in update:
            on_progress("Checking the size of the evidence sample…")
        elif "write_brief" in update:
            on_progress("Preparing your market brief…")
    return state


def start(graph, request: HiringRequest, *, on_progress=None):
    config = {"configurable": {"thread_id": uuid4().hex}, "max_concurrency": 3}
    return config, invoke(graph, {"request": request}, config, on_progress)


def resume(graph, config, answers: dict[str, str], *, on_progress=None):
    snapshot = graph.get_state(config)
    if not any(task.interrupts for task in snapshot.tasks):
        raise ValueError("This graph thread has no pending clarification.")
    return invoke(graph, Command(resume=answers), config, on_progress)


def pending_questions(state: dict):
    pending = state.get("__interrupt__", ())
    return pending[0].value["questions"] if pending else []
