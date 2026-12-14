"""Optional web interface. Run with streamlit run app.py."""

import streamlit as st
from pydantic import ValidationError

from scout.presentation import markdown
from scout.runtime import pending_questions, resume, setup, start
from scout.schema import HiringRequest

def main(sources=("remotive", "adzuna"), graph_factory=setup, *, hosted=False, default_target=40):
    st.set_page_config(page_title="Talent Market Scout", page_icon="🔎", layout="centered")
    st.title("Talent Market Scout")
    if hosted:
        st.caption(f"Search remote jobs by candidate country or Worldwide. The default target is {default_target} relevant postings.")


    if "run" not in st.session_state:
        with st.form("intake"):
            role = st.text_input("Job title", placeholder="Full-Stack Developer")
            location = st.text_input("Location or remote hiring region", placeholder="United States")
            source = sources[0]
            if len(sources) > 1:
                source = st.selectbox(
                    "Jobs API", sources, format_func=str.title,
                    help="Remotive covers remote hiring regions. Adzuna supports city searches when configured.",
                )
            with st.expander("Search options"):
                country = "us"
                if not hosted:
                    country = st.text_input("Country code for Adzuna or worldwide pay", "us", max_chars=2)
                seniority = st.selectbox("Seniority", ["any", "junior", "mid", "senior", "lead"])
                work_mode = "remote" if hosted else st.selectbox("Work mode", ["any", "remote", "hybrid", "on-site"])
                salary_currency = st.text_input(
                    "Salary currency (optional)", max_chars=3,
                    help="Leave blank to use the search country’s currency. Worldwide defaults to USD.",
                )
                target = st.number_input("Target postings", min_value=1, max_value=20 if hosted else 250, value=default_target)
            launch = st.form_submit_button("Research market", type="primary")
        if launch:
            try:
                request = HiringRequest(
                    role=role.strip(), location=location.strip(), country=country.lower(),
                    seniority=seniority, work_mode=work_mode, currency=salary_currency.upper() or None, target=target,
                )
                key = f"graph_{source}"
                if key not in st.session_state:
                    with st.spinner("Preparing the research model…"):
                        st.session_state[key] = graph_factory(source)
                graph = st.session_state[key]
            except (ValueError, ValidationError, RuntimeError) as exc:
                st.error(str(exc))
            else:
                with st.status("Checking your request…") as progress:
                    config, state = start(graph, request, on_progress=lambda label: progress.update(label=label))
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
                with st.status("Resuming the saved research thread…") as progress:
                    state = resume(
                        st.session_state[key], config, answers,
                        on_progress=lambda label: progress.update(label=label),
                    )
                st.session_state.run = (key, config, state)
                st.rerun()
        else:
            brief = state["brief"]
            report = markdown(brief)
            left, right = st.columns(2)
            left.download_button("Download Markdown", report, "brief.md", "text/markdown")
            right.download_button("Download JSON", brief.model_dump_json(indent=2), "brief.json", "application/json")
            st.markdown(report)


if __name__ == "__main__":
    main()
