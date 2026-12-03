"""Invoice Desk. Start with:  streamlit run app.py"""
import streamlit as st

st.set_page_config(page_title="Invoice Desk", page_icon="🧾", layout="wide")

nav = st.navigation([
    st.Page("pages/0_Process_Invoice.py", title="Process an invoice", icon="🧾", default=True),
    st.Page("pages/1_Dashboard.py", title="Dashboard", icon="📊"),
    st.Page("pages/2_Exceptions.py", title="Exceptions", icon="📬"),
    st.Page("pages/3_Tolerance_Lab.py", title="Tolerance Lab", icon="🎚️"),
    st.Page("pages/4_Reference_Data.py", title="Reference Data", icon="🗂️"),
])
nav.run()
