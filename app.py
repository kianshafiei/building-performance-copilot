"""Local interactive app:  streamlit run app.py

Ask in plain English; see the answer, its status, and the evidence behind it
(every tool call, its arguments, the SQL that ran and the rows it returned).
"""
import json
import os

import pandas as pd
import plotly.express as px
import streamlit as st

from bpc.agent import ask
from bpc.catalog import DATASET, ROOMS
from bpc.demo_plans import PLANS

st.set_page_config(page_title="Building Performance Copilot", layout="wide")
st.title("Building Performance Copilot")
st.caption(f"Answers only from measured data. {DATASET}")

backend = st.sidebar.selectbox("Model", ["gemini", "ollama", "scripted"],
                               index=0 if os.environ.get("GEMINI_API_KEY") else 2,
                               help="scripted = no language model; only the example questions work")
st.sidebar.markdown("**Rooms**")
for r, m in ROOMS.items():
    st.sidebar.write(f"{r}. {m['name']} ({m['area_m2']} m², {m['capacity']} seats)")

examples = [p["question"] for p in PLANS]
q = st.selectbox("Example questions", [""] + examples)
q = st.text_input("Or ask your own", value=q)

if q:
    with st.spinner("Querying the building data..."):
        t = ask(q, backend)
    colour = {"ANSWERED": "green", "PARTIAL": "orange"}.get(t.status, "red")
    st.markdown(f"**Status:** :{colour}[{t.status}]  ·  {t.backend} ({t.model}) · {t.seconds:.1f}s")
    st.markdown(t.answer)
    for c in t.calls:
        r = c["result"]
        with st.expander(f"{r['result_id']} · {c['name']} → {r['status']}"):
            st.code(json.dumps(c["args"], indent=1), language="json")
            if r.get("message"):
                st.warning(r["message"])
            for w in r.get("warnings", []):
                st.warning(w)
            rows = [x for x in r.get("rows", []) if "top_events" not in x]
            if rows:
                df = pd.DataFrame(rows)
                st.dataframe(df, width="stretch")
                num = [k for k in ("pct_empty", "value", "total_hours", "pearson") if k in df]
                key = next((k for k in ("hour", "name", "room", "occupancy", "date", "weekday") if k in df), None)
                if num and key and len(df) > 1:
                    st.plotly_chart(px.bar(df, x=key, y=num[0]), width="stretch")
            if r.get("sql"):
                st.code(r["sql"], language="sql")
            for a in r.get("assumptions", []):
                st.caption("Assumption: " + a)
