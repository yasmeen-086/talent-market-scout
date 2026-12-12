"""Optional web interface. Run with streamlit run app.py."""

import streamlit as st
from pydantic import ValidationError

from scout.presentation import markdown
from scout.runtime import pending_questions, resume, setup, start
from scout.schema import HiringRequest

st.set_page_config(page_title="Talent Market Scout", page_icon="🔎", layout="centered")
st.title("Talent Market Scout")

if "run" not in st.session_state:
    with st.form("intake"):
        role = st.text_input("Job title", placeholder="Full-Stack Developer")
        location = st.text_input("Location or remote hiring region", placeholder="United States")
        source = st.selectbox(
            "Jobs API", ["remotive", "adzuna"], format_func=str.title,
            help="Use Remotive for remote hiring regions or Adzuna for city and metro searches.",
        )
        with st.expander("Search options"):
            country = st.text_input("Country code for Adzuna and default currency", "us", max_chars=2)
            seniority = st.selectbox("Seniority", ["any", "junior", "mid", "senior", "lead"])
            work_mode = st.selectbox("Work mode", ["any", "remote", "hybrid", "on-site"])
            salary_currency = st.text_input("Salary currency (optional)", max_chars=3)
            target = st.number_input("Target postings", min_value=1, max_value=250, value=40)
        launch = st.form_submit_button("Research market", type="primary")
    if launch:
        try:
            request = HiringRequest(
                role=role.strip(), location=location.strip(), country=country.lower(),
                seniority=seniority, work_mode=work_mode, currency=salary_currency.upper() or None, target=target,
            )
            key = f"graph_{source}"
            if key not in st.session_state:
                st.session_state[key] = setup(source)
            graph = st.session_state[key]
        except (ValueError, ValidationError) as exc:
            st.error(str(exc))
        else:
            with st.spinner("Checking the request and searching for postings…"):
                config, state = start(graph, request)
            st.session_state.run = (key, config, state)
            st.rerun()
else:
    key, config, state = st.session_state.run
    if st.button("Start a new request"):
        del st.session_state.run
        st.rerun()
    questions = pending_questions(state)
    if questions:
        st.header("Clarify your request")
        with st.form(f"clarify_{len(state.get('clarification', []))}"):
            answers = {question["field"]: st.text_input(question["prompt"]) for question in questions}
            submit = st.form_submit_button("Resume research", type="primary")
        if submit:
            with st.spinner("Resuming the saved research thread…"):
                state = resume(st.session_state[key], config, answers)
            st.session_state.run = (key, config, state)
            st.rerun()
    else:
        brief = state["brief"]
        report = markdown(brief)
        left, right = st.columns(2)
        left.download_button("Download Markdown", report, "brief.md", "text/markdown")
        right.download_button("Download JSON", brief.model_dump_json(indent=2), "brief.json", "application/json")
        st.markdown(report)
