import os
import math
from datetime import datetime, timedelta
import pytz
import requests
import pandas as pd
import numpy as np
import streamlit as st

# ---------------------------------------------------------
# 1. PAGE CONFIG & MOBILE-FRIENDLY STYLING
# ---------------------------------------------------------
st.set_page_config(
    page_title="Nifty 50 Mobile Scanner",
    page_icon="📈",
    layout="centered",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
    .stButton > button { width: 100%; border-radius: 10px; height: 3rem; font-weight: 600; }
    .jyotish-card {
        background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
        color: #f8fafc;
        padding: 1rem 1.2rem;
        border-radius: 12px;
        border: 1px solid #334155;
        margin-bottom: 1rem;
    }
    .jyotish-title { font-size: 1.05rem; font-weight: 700; color: #fbbf24; margin-bottom: 0.4rem; }
    .jyotish-row { font-size: 0.92rem; margin: 0.2rem 0; }
    </style>
    """,
    unsafe_allow_html=True,
)

IST = pytz.timezone("Asia/Kolkata")


def get_secret(key: str, default: str = "") -> str:
    """Read from Streamlit Cloud secrets first, then fallback to environment variables."""
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.getenv(key, default)


# ---------------------------------------------------------
# 2. PIN LOCK AUTHENTICATION
# ---------------------------------------------------------
APP_PIN = get_secret("APP_PIN", "1234")

if "authenticated" not in st.session_state:
    st.session_state.authenticated = False

if not st.session_state.authenticated:
    st.title("🔒 Nifty 50 Scanner")
    st.caption("Enter your PIN to access the live mobile dashboard.")
    entered_pin = st.text_input("PIN", type="password", placeholder="Enter PIN")
    if st.button("Unlock Dashboard", type="primary"):
        if entered_pin == APP_PIN:
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Incorrect PIN. Please try again.")
    st.stop()


# ---------------------------------------------------------
# 3. LIVE JYOTISH CALCULATOR (PURE PYTHON, IST)
# ---------------------------------------------------------
HORA_ORDER = ["Sun", "Venus", "Mercury", "Moon", "Saturn", "Jupiter", "Mars"]
DAY_LORD_INDEX = {
    6: 0,  # Sunday -> Sun
    0: 3,  # Monday -> Moon
    1: 6,  # Tuesday -> Mars
    2: 2,  # Wednesday -> Mercury
    3: 5,  # Thursday -> Jupiter
    4: 1,  # Friday -> Venus
    5: 4,  # Saturday -> Saturn
}
HORA_BIAS = {
    "Jupiter": ("Bullish / Expansion", +1),
    "Venus": ("Bullish / Steady", +1),
    "Mercury": ("Volatile / Two-Way", 0),
    "Sun": ("Trend / Momentum", +1),
    "Moon": ("Emotional / Reversal", 0),
    "Mars": ("Sharp Spike / Breakout", 0),
    "Saturn": ("Bearish / Pressure", -1),
}


def get_live_jyotish(now_ist: datetime) -> dict