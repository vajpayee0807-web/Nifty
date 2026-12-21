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


def get_live_jyotish(now_ist: datetime) -> dict:
    # Approximate lunar phase (synodic month = 29.53058867 days)
    # Reference New Moon: 2026-01-18 19:52 UTC -> 2026-01-19 01:22 IST
    ref_new_moon = IST.localize(datetime(2026, 1, 19, 1, 22))
    days_since = (now_ist - ref_new_moon).total_seconds() / 86400.0
    lunar_age = days_since % 29.53058867
    tithi_num = int(math.floor((lunar_age / 29.53058867) * 30)) + 1

    if tithi_num <= 15:
        paksha = "Shukla Paksha"
        tithi_in_paksha = tithi_num
    else:
        paksha = "Krishna Paksha"
        tithi_in_paksha = tithi_num - 15

    # Special Tithi flags
    flags = []
    score = 0
    if tithi_in_paksha in (4, 9, 14):
        flags.append("Rikta Tithi (Caution / High Volatility)")
        score -= 1
    if tithi_num == 15:
        flags.append("Purnima (Peak / Reversal Watch)")
        score -= 1
    if tithi_num == 30:
        flags.append("Amavasya (Trend Inflection)")
        score -= 1
    if not flags:
        flags.append("Normal Tithi")
        score += 1

    # Hora calculation (approx 6:00 AM IST sunrise anchor)
    sunrise_anchor = now_ist.replace(hour=6, minute=0, second=0, microsecond=0)
    if now_ist < sunrise_anchor:
        sunrise_anchor -= timedelta(days=1)
    hours_since_sunrise = int((now_ist - sunrise_anchor).total_seconds() // 3600)
    day_lord_idx = DAY_LORD_INDEX[sunrise_anchor.weekday()]
    hora_lord = HORA_ORDER[(day_lord_idx + hours_since_sunrise) % 7]
    hora_note, hora_score = HORA_BIAS[hora_lord]
    score += hora_score

    return {
        "timestamp": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
        "paksha": paksha,
        "tithi_num": tithi_in_paksha,
        "hora_lord": hora_lord,
        "hora_note": hora_note,
        "flags": ", ".join(flags),
        "score": score,
    }


# ---------------------------------------------------------
# 4. TELEGRAM ALERT SENDER
# ---------------------------------------------------------
def send_telegram_message(text: str) -> tuple[bool, str]:
    token = get_secret("TELEGRAM_BOT_TOKEN")
    chat_id = get_secret("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False, "Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in Streamlit Secrets."
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        resp = requests.post(
            url,
            json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"},
            timeout=10,
        )
        if resp.status_code == 200:
            return True, "Alert sent to Telegram!"
        return False, f"Telegram API error ({resp.status_code}): {resp.text}"
    except Exception as exc:
        return False, f"Network error: {exc}"


# ---------------------------------------------------------
# 5. CSV LOGGING & ANALYTICS HELPERS
# ---------------------------------------------------------
LOG_FILE = "nifty_alerts_history.csv"
COLUMNS = ["timestamp", "strategy", "spot", "buy_strike", "sell_strike", "lots", "pnl"]


def load_history() -> pd.DataFrame:
    if os.path.exists(LOG_FILE):
        try:
            df = pd.read_csv(LOG_FILE)
            for col in COLUMNS:
                if col not in df.columns:
                    df[col] = np.nan
            return df[COLUMNS]
        except Exception:
            pass
    return pd.DataFrame(columns=COLUMNS)


def append_trade(row: dict):
    df = load_history()
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    df.to_csv(LOG_FILE, index=False)


def compute_metrics(df: pd.DataFrame) -> dict:
    if df.empty or df["pnl"].dropna().empty:
        return {
            "trades": 0,
            "win_rate": 0.0,
            "net_pnl": 0.0,
            "profit_factor": 0.0,
            "max_dd": 0.0,
            "equity": pd.Series(dtype=float),
        }
    pnl = pd.to_numeric(df["pnl"], errors="coerce").dropna()
    gross_profit = pnl[pnl > 0].sum()
    gross_loss = abs(pnl[pnl < 0].sum())
    profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else float("inf")
    win_rate = (pnl > 0).mean() * 100.0
    equity = pnl.cumsum()
    running_max = equity.cummax()
    drawdown = equity - running_max
    max_dd = drawdown.min() if not drawdown.empty else 0.0

    return {
        "trades": len(pnl),
        "win_rate": win_rate,
        "net_pnl": pnl.sum(),
        "profit_factor": profit_factor,
        "max_dd": max_dd,
        "equity": equity,
    }


# ---------------------------------------------------------
# 6. MAIN DASHBOARD UI
# ---------------------------------------------------------
now_ist = datetime.now(IST)
jyotish = get_live_jyotish(now_ist)

col_h1, col_h2 = st.columns([4, 1])
with col_h1:
    st.title("📈 Nifty 50 Mobile")
with col_h2:
    if st.button("🔒"):
        st.session_state.authenticated = False
        st.rerun()

# Live Jyotish Card
st.markdown(
    f"""
    <div class="jyotish-card">
        <div class="jyotish-title">🪐 Live Jyotish Card — {jyotish['timestamp']}</div>
        <div class="jyotish-row"><b>Paksha & Tithi:</b> {jyotish['paksha']} — Tithi {jyotish['tithi_num']}</div>
        <div class="jyotish-row"><b>Current Hora:</b> {jyotish['hora_lord']} ({jyotish['hora_note']})</div>
        <div class="jyotish-row"><b>Alert Status:</b> {jyotish['flags']}</div>
        <div class="jyotish-row"><b>Jyotish Score:</b> {jyotish['score']:+d}</div>
    </div>
    """,
    unsafe_allow_html=True,
)

tab1, tab2 = st.tabs(["⚡ 1-Tap Spread Sender", "📊 Monthly CSV Analytics"])

# --- TAB 1: 1-TAP TELEGRAM SPREAD SENDER ---
with tab1:
    st.subheader("ATM Spread Builder")
    c1, c2 = st.columns(2)
    with c1:
        nifty_spot = st.number_input("Nifty Spot / Fut", value=24500, step=50)
        spread_width = st.selectbox("Spread Width (pts)", [100, 150, 200, 250], index=1)
    with c2:
        lots = st.number_input("Lots", min_value=1, max_value=50, value=1, step=1)
        expiry_label = st.text_input("Weekly Expiry", value="Thu Weekly")

    atm_strike = int(round(nifty_spot / 50.0) * 50)
    bull_sell = atm_strike + spread_width
    bear_sell = atm_strike - spread_width

    st.info(
        f"**ATM Strike:** {atm_strike}  \n"
        f"🟢 **Bull Call Spread:** Buy {atm_strike} CE / Sell {bull_sell} CE  \n"
        f"🔴 **Bear Put Spread:** Buy {atm_strike} PE / Sell {bear_sell} PE"
    )

    b1, b2 = st.columns(2)
    with b1:
        if st.button("🟢 Send Bull Call", type="primary"):
            msg = (
                f"🟢 *NIFTY BULL CALL SPREAD*\n"
                f"Time: {jyotish['timestamp']}\n"
                f"Expiry: {expiry_label}\n"
                f"BUY: `{atm_strike} CE` | SELL: `{bull_sell} CE`\n"
                f"Lots: {lots} | Spot: {nifty_spot}\n"
                f"Hora: {jyotish['hora_lord']} (Score: {jyotish['score']:+d})"
            )
            ok, status = send_telegram_message(msg)
            if ok:
                append_trade({
                    "timestamp": now_ist.strftime("%Y-%m-%d %H:%M"),
                    "strategy": "Bull Call Spread",
                    "spot": nifty_spot,
                    "buy_strike": f"{atm_strike} CE",
                    "sell_strike": f"{bull_sell} CE",
                    "lots": lots,
                    "pnl": 0.0,
                })
                st.success(status)
            else:
                st.error(status)

    with b2:
        if st.button("🔴 Send Bear Put"):
            msg = (
                f"🔴 *NIFTY BEAR PUT SPREAD*\n"
                f"Time: {jyotish['timestamp']}\n"
                f"Expiry: {expiry_label}\n"
                f"BUY: `{atm_strike} PE` | SELL: `{bear_sell} PE`\n"
                f"Lots: {lots} | Spot: {nifty_spot}\n"
                f"Hora: {jyotish['hora_lord']} (Score: {jyotish['score']:+d})"
            )
            ok, status = send_telegram_message(msg)
            if ok:
                append_trade({
                    "timestamp": now_ist.strftime("%Y-%m-%d %H:%M"),
                    "strategy": "Bear Put Spread",
                    "spot": nifty_spot,
                    "buy_strike": f"{atm_strike} PE",
                    "sell_strike": f"{bear_sell} PE",
                    "lots": lots,
                    "pnl": 0.0,
                })
                st.success(status)
            else:
                st.error(status)

# --- TAB 2: MONTHLY CSV ANALYTICS ---
with tab2:
    st.subheader("Monthly Alert History & Equity Curve")

    uploaded_csv = st.file_uploader("Upload monthly CSV (optional)", type=["csv"])
    if uploaded_csv is not None:
        df_hist = pd.read_csv(uploaded_csv)
    else:
        df_hist = load_history()

    if df_hist.empty:
        st.caption("No trades logged yet. Send a spread alert or upload a CSV with a `pnl` column.")
    else:
        metrics = compute_metrics(df_hist)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Trades", metrics["trades"])
        m2.metric("Win Rate", f"{metrics['win_rate']:.1f}%")
        pf_display = "∞" if math.isinf(metrics["profit_factor"]) else f"{metrics['profit_factor']:.2f}"
        m3.metric("Profit Factor", pf_display)
        m4.metric("Max Drawdown", f"₹{metrics['max_dd']:,.0f}")

        st.metric("Net P&L", f"₹{metrics['net_pnl']:,.0f}")

        if not metrics["equity"].empty:
            st.line_chart(metrics["equity"], height=220)

        st.dataframe(df_hist.tail(25), use_container_width=True, hide_index=True)

        csv_bytes = df_hist.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="⬇️ Download Monthly CSV",
            data=csv_bytes,
            file_name=f"nifty_alerts_{now_ist.strftime('%Y_%m')}.csv",
            mime="text/csv",
        )