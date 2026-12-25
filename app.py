"""The demo page. Run it from the project folder:  streamlit run app.py"""
import sys
import time
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from agent import config  # noqa: E402
from agent.agent import OllamaError, run_agent  # noqa: E402
from agent.logger import log_run  # noqa: E402

EXAMPLES = [
    "Which stock moved more in 2025, AMD or NVDA and by how many points?",
    "Compare NVDA and Apple R&D expenses and net income in FY 2025 and FY 2026. Which had the higher percentage gain?",
    "What are Microsoft's business segments, and how did its stock move from 2025-01-01 to 2025-12-31?",
    "Should I invest in nvda now?",
]

st.set_page_config(page_title="Company Research Agent", page_icon="🔎")
st.title("Company Research Agent")
st.write("Ask about 10 companies: " + ", ".join(config.TICKERS) + ". "
         "The model decides which tools to use, and you can see every step it took.")


def use_example(text):
    st.session_state.question = text


for text in EXAMPLES:
    st.button(text, on_click=use_example, args=(text,), use_container_width=True)

question = st.text_input("Your question", key="question")

if st.button("Ask", type="primary") and question.strip():
    start = time.perf_counter()
    try:
        with st.spinner("Working on it..."):
            out = run_agent(question)
    except OllamaError as e:
        st.error(str(e))
        st.stop()
    seconds = time.perf_counter() - start
    log_run(question, out, seconds)

    if out["stopped"] == "refused":
        st.warning(out["answer"])
    else:
        # "$" would start a maths formula in markdown, so escape it
        st.markdown(out["answer"].replace("$", "\\$"))
        if out["written_by"] == "code" and out["stopped"] == "answered":
            st.info("The model's own answer failed the number check, so these come straight from the tools.")

    st.subheader("What the agent did")
    if not out["tool_calls"]:
        st.write("No tools were used." + (" The advice filter stopped it before the model ran." if out["stopped"] == "refused" else ""))
    for i, t in enumerate(out["tool_calls"], 1):
        failed = "error" in t["result"]
        by_code = " (added by the code)" if t.get("by") == "code" else ""
        with st.expander(f"{i}. {t['name']}{by_code}" + (" (failed)" if failed else "")):
            st.write("Asked for:")
            st.json(t["arguments"] or {})
            st.write("Got back:")
            st.json(t["result"])
    st.caption(f"{config.MODEL} · {out['steps']} model calls · {out['tokens']} tokens · {seconds:.0f} seconds · "
               "Not investment advice.")
