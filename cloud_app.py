"""Public Streamlit entry point using a shared remote-jobs feed and a local CPU model."""

import streamlit as st

from app import main
from scout.cloud import start_model
from scout.graph import build_graph
from scout.jobs import JobsClient


@st.cache_resource(show_spinner=False)
def services():
    return JobsClient("remotive"), start_model()


def make_graph(_source):
    client, model = services()
    return build_graph(client, model, structured_method="json_mode", batch_size=2)


if __name__ == "__main__":
    main(("remotive",), make_graph, hosted=True, default_target=5)
