"""Team Piping - Streamlit frontend (verification scaffold).

This is intentionally small: enough to prove the Supabase database is
live, migrated, and queryable. The full tab port (fit-up / welding /
NDT / RT / PWHT / IRN / manpower reports, etc.) comes later.

Run:
    pip install -r streamlit_app/requirements.txt
    # create streamlit_app/.streamlit/secrets.toml from the .example
    streamlit run streamlit_app/app.py
"""

from __future__ import annotations

import base64
import html
import json
import math
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

MYT = ZoneInfo("Asia/Kuala_Lumpur")


def _today() -> date:
    """Today in Malaysia. date.today() is the SERVER's date, and Streamlit
    Cloud runs on UTC - so from midnight to 08:00 MYT it was still
    yesterday: "Today's" figures showed the wrong day and every date picker
    (Update progress, IRN, QC, Delivery...) defaulted to yesterday."""
    return datetime.now(MYT).date()

import altair as alt
import pandas as pd
import streamlit as st

import db
import qr
import daily_report
import reports
import signin

_LOGO_PATH = Path(__file__).parent / "assets" / "naec_logo.jpg"
try:
    LOGO_URI = "data:image/jpeg;base64," + base64.b64encode(
        _LOGO_PATH.read_bytes()).decode()
except Exception:
    LOGO_URI = ""

_PCT = dict(min_value=0, max_value=100, format="%.0f%%")


def num2_cfg(df: pd.DataFrame) -> dict:
    """column_config that renders every float column at 2 decimals."""
    return {c: st.column_config.NumberColumn(c, format="%.2f")
            for c in df.columns if pd.api.types.is_float_dtype(df[c])}


def show_table(df: pd.DataFrame, name: str, *, progress: tuple = (),
               money: tuple = (), styler=None, height: int | None = None,
               dp2: bool = True) -> None:
    """A dataframe with 2-dp numbers, optional progress columns, and a CSV download."""
    cfg = {c: st.column_config.ProgressColumn(c.replace("_", " "), **_PCT)
           for c in progress if c in df.columns}
    if dp2:
        for c in df.columns:
            if c in cfg or c in money:
                continue
            if pd.api.types.is_float_dtype(df[c]):
                cfg[c] = st.column_config.NumberColumn(c.replace("_", " "), format="%.2f")
    cfg.update({c: st.column_config.NumberColumn(c.replace("_", " "), format="%.2f")
                for c in money if c in df.columns})
    kw = {"height": height} if height is not None else {}
    st.dataframe(styler if styler is not None else df, use_container_width=True,
                 hide_index=True, column_config=cfg, **kw)
    st.download_button("⬇ CSV", df.to_csv(index=False).encode(),
                       file_name=f"{name}.csv", mime="text/csv", key=f"dl_{name}")


def is_dark() -> bool:
    """Active theme. In-app toggle (theme_choice / ?theme=) wins; else the
    viewer's Streamlit theme; else light."""
    c = st.session_state.get("theme_choice")
    if c is None:
        qp = st.query_params.get("theme")
        if qp in ("light", "dark"):
            c = st.session_state["theme_choice"] = qp
    if c in ("light", "dark"):
        return c == "dark"
    try:
        return st.context.theme.type == "dark"
    except Exception:
        return False


def dark_alt(chart):
    """Theme-aware Altair config (call once, at render)."""
    d = is_dark()
    axis = "#9fb0c9" if d else "#5b6b80"
    grid = "#26344c" if d else "#e3e8ef"
    return (
        chart.configure(background="transparent")
        .configure_view(strokeWidth=0)
        .configure_axis(labelColor=axis, titleColor=axis, gridColor=grid, domainColor=grid)
        .configure_legend(labelColor=axis, titleColor=axis)
        .configure_title(color="#e2e8f0" if d else "#1f2933")
    )


st.set_page_config(
    page_title="Team Piping — NAEC Malaysia",
    page_icon=str(_LOGO_PATH) if _LOGO_PATH.exists() else "🛠️",
    layout="wide",
)

# piping-routing mark: a pipe run with two elbows + flanged ends
_PIPE_SVG = (
    "<svg width='32' height='32' viewBox='0 0 32 32' "
    "style='vertical-align:-7px;margin-right:7px'>"
    "<path d='M2 9h9a4 4 0 0 1 4 4v6a4 4 0 0 0 4 4h9' fill='none' "
    "stroke='#4d8dff' stroke-width='3.4' stroke-linecap='round'/>"
    "<circle cx='2' cy='9' r='2.9' fill='#f59f00'/>"
    "<circle cx='30' cy='23' r='2.9' fill='#f59f00'/></svg>"
)
BRAND_HTML = (
    "<div style='line-height:1.12;margin:.1rem 0 .35rem'>"
    f"<div style='font-size:1.7rem;font-weight:800;color:var(--ink,#f1f5f9)'>"
    f"{_PIPE_SVG}Team Piping</div>"
    "<div style='font-size:.72rem;font-weight:700;letter-spacing:.16em;"
    "color:var(--accent,#4d8dff);margin-top:3px'>NAEC MALAYSIA SDN BHD</div></div>"
)


_TOK_DARK = {
    "accent": "#4d8dff", "accent2": "#22c55e", "ink": "#f1f5f9", "text": "#e2e8f0",
    "line": "#2b3a52", "panel": "#1a2436", "muted": "#94a3b8",
    "bg": "#0f172a", "cell": "#111a2e", "cell2": "#0c1424", "hdr": "#182338",
    "hdr2": "#1e2b45",
    "inputbg": "#0f1a2e", "inputbd": "#35507a", "inputtx": "#e6edf7", "inputph": "#7a8db0",
    "sb1": "#152036", "sb2": "#111a2e", "sb3": "#161327",
    "glass": "rgba(255,255,255,.06)", "glassbd": "rgba(255,255,255,.12)",
    "glasshov": "rgba(77,141,255,.18)",
    "pillhov": "rgba(255,255,255,.09)",
    "pillact": "rgba(77,141,255,.20)",
    "sbshadow": "0 2px 14px rgba(0,0,0,.35)",
    "dlshadow": "rgba(77,141,255,.28)",
    # stage colours (Overview card accents) - brighter on dark so they hold contrast
    "st_scope": "#94a3b8", "st_fitup": "#fbbf24", "st_weld": "#4d8dff",
    "st_irn": "#a78bfa", "st_paint": "#fb923c", "st_done": "#34d399", "st_hold": "#fb7185",
}
_TOK_LIGHT = {
    "accent": "#2f6feb", "accent2": "#12b886", "ink": "#1f2933", "text": "#1f2933",
    "line": "#e2e8f0", "panel": "#ffffff", "muted": "#5b6b80",
    "bg": "#f6f8fb", "cell": "#ffffff", "cell2": "#f7f9fc", "hdr": "#eef2f7",
    "hdr2": "#e4eaf2",
    "inputbg": "#ffffff", "inputbd": "#cbd5e1", "inputtx": "#1f2933", "inputph": "#94a3b8",
    "sb1": "#eef3fb", "sb2": "#f3f6fc", "sb3": "#f0f2fb",
    "glass": "rgba(255,255,255,.72)", "glassbd": "rgba(15,23,42,.10)",
    "glasshov": "rgba(47,111,235,.10)",
    "pillhov": "rgba(255,255,255,.9)",
    "pillact": "rgba(47,111,235,.12)",
    "sbshadow": "0 2px 10px rgba(15,23,42,.06)",
    "dlshadow": "rgba(47,111,235,.22)",
    "st_scope": "#64748b", "st_fitup": "#f59e0b", "st_weld": "#2f6feb",
    "st_irn": "#8b5cf6", "st_paint": "#f97316", "st_done": "#10b981", "st_hold": "#f43f5e",
}

_STATIC_CSS = """
.block-container{padding-top:2rem;max-width:1320px;position:relative;z-index:1}
section[data-testid="stSidebar"]{z-index:2}
.stTextInput input,.stNumberInput input,.stDateInput input,.stTextArea textarea,
[data-baseweb="input"],[data-baseweb="select"]>div,[data-baseweb="textarea"]{
  background:var(--inputbg)!important;color:var(--inputtx)!important;
  border:1px solid var(--inputbd)!important;border-radius:8px!important}
.stTextInput input::placeholder,.stTextArea textarea::placeholder{color:var(--inputph)!important}
.stTextInput input:focus,.stNumberInput input:focus,.stTextArea textarea:focus{border-color:var(--accent)!important}
h1{font-weight:700;letter-spacing:-.01em;color:var(--ink)}
h2{margin-top:.3rem;padding-bottom:.35rem;border-bottom:2px solid var(--line);color:var(--ink)}
h3{color:var(--accent);font-weight:600}
section[data-testid="stSidebar"]{
  background:linear-gradient(180deg,var(--sb1) 0%,var(--sb2) 55%,var(--sb3) 100%);
  border-right:1px solid var(--glassbd)}
section[data-testid="stSidebar"] .stButton>button{
  background:var(--glass);-webkit-backdrop-filter:blur(10px);backdrop-filter:blur(10px);
  border:1px solid var(--glassbd);box-shadow:var(--sbshadow);border-radius:12px;color:var(--ink)}
section[data-testid="stSidebar"] .stButton>button:hover{
  background:var(--glasshov);border-color:var(--accent);color:var(--accent)}
/* sidebar nav: small group labels, plain links, the active one tinted with
   an accent edge. Links are st.page_link; .st-key-tp_nav_on is the keyed
   container the active link is drawn in. */
section[data-testid="stSidebar"] [data-testid="stVerticalBlock"]{gap:.12rem}
/* markdown blocks carry -1rem bottom margin to cancel Streamlit's default
   1rem gap; with the tighter gap above that would overlap the next row */
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"]{margin-bottom:0!important}
.tp-navgrp{font-size:.66rem;font-weight:700;letter-spacing:.14em;text-transform:uppercase;
  color:var(--muted);margin:1rem 0 .2rem .6rem}
section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"]{
  background:transparent!important;border-radius:8px;margin:0;
  padding:.3rem .6rem;border-left:3px solid transparent;transition:background .12s ease}
section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"]:hover{background:var(--pillhov)!important}
section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] p{color:var(--text)!important;font-weight:500}
/* long page names wrap onto a second line rather than being cut off */
section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] [data-testid="stMarkdownContainer"],
section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] p{
  white-space:normal!important;text-overflow:clip!important}
section[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"]{color:var(--muted)!important}
section[data-testid="stSidebar"] .st-key-tp_nav_on a[data-testid="stPageLink-NavLink"]{
  background:var(--pillact)!important;border-left-color:var(--accent)}
section[data-testid="stSidebar"] .st-key-tp_nav_on a[data-testid="stPageLink-NavLink"] p,
section[data-testid="stSidebar"] .st-key-tp_nav_on a[data-testid="stPageLink-NavLink"] [data-testid="stIconMaterial"]{
  color:var(--accent)!important;font-weight:650}
.tp-acct{display:flex;align-items:center;gap:.65rem;margin:1.2rem 0 .45rem;
  padding-top:1rem;border-top:1px solid var(--line)}
.tp-av{flex:none;width:34px;height:34px;border-radius:50%;display:flex;align-items:center;
  justify-content:center;font-weight:700;background:var(--pillact);color:var(--accent)}
.tp-who{line-height:1.25;color:var(--ink);font-size:.9rem;min-width:0}
.tp-who span{display:block;color:var(--muted);font-size:.76rem}
section[data-testid="stSidebar"] .st-key-tp_signout button{min-height:2.15rem;padding:.2rem .6rem}
div[data-testid="stMetric"]{
  background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--accent);
  border-radius:12px;padding:14px 16px}
div[data-testid="stMetric"] label p{color:var(--muted);font-weight:500}
[data-testid="stMetric"] label,[data-testid="stMetric"] label *,
[data-testid="stMetricLabel"],[data-testid="stMetricLabel"] *{
  white-space:normal!important;overflow:visible!important;text-overflow:clip!important;
  max-width:none!important;-webkit-line-clamp:unset!important}
[data-testid="stMetricLabel"] p{font-size:.9rem;font-weight:600;line-height:1.3}
[data-testid="stMetricValue"],[data-testid="stMetricValue"] *{
  white-space:nowrap!important;overflow:visible!important;color:var(--ink)!important;
  font-size:clamp(1.05rem,1.7vw,1.5rem)!important;font-variant-numeric:tabular-nums}
[data-testid="stMetricDelta"],[data-testid="stMetricDelta"] *{color:var(--muted)!important}
.stButton>button,.stDownloadButton>button,.stForm button{border-radius:9px;font-weight:600}
.stDownloadButton>button{padding:.7rem 1.1rem;font-size:1rem;min-height:3rem}
.stDownloadButton>button[kind="primary"]{box-shadow:0 4px 16px var(--dlshadow)}
div[data-testid="stDataFrame"],div[data-testid="stTable"]{border:1px solid var(--line);border-radius:10px}
.stTabs [data-baseweb="tab-list"]{gap:2px}
.stTabs [aria-selected="true"]{color:var(--accent)!important}
div[data-testid="stAlert"]{border-radius:10px}
/* Colour the FILL, not the track. This used to paint the track green and
   leave the fill default blue, so the unfilled remainder read as "done" -
   a 0% bar (Delivery, before anything ships) looked entirely complete.
   Located structurally, not by depth: the fill is the one empty div inside
   role=progressbar and the track is its parent (:empty rather than a nested
   :has(), which CSS forbids - the browser drops the whole rule). Streamlit 1.48 nests that
   one wrapper deeper than 1.65 does, and a fixed >div>div>div path that
   hit the track on one version hit the FILL on the other, painting every
   bar solid grey on a deployment that pulled a newer Streamlit. */
[data-testid="stProgress"] [role="progressbar"] div:has(>div:empty){background:var(--line)}
[data-testid="stProgress"] [role="progressbar"] div:empty{background:var(--accent2)}
hr{margin:1rem 0;border-color:var(--line)}
/* Vega hangs its tooltip off <body>, outside Streamlit's element tree, so it
   survives a rerun that removes the chart: hover a bar on the Weekly report,
   sign out, and the tooltip is left stranded on the empty login screen
   ("Day | Mon 21 Sep | metric | Welding | di | 236.00"). No chart on the page
   means any tooltip still up is stale, so hide it. */
body:not(:has(.vega-embed)) #vg-tooltip-element{display:none!important}
"""


# Overview key figures: each card's left border takes the colour of the stage
# it measures (fit-up amber, welding blue, IRN violet, painting orange,
# done/delivered green, hold rose, scope slate). Colour stays on that 4px
# edge only - card faces, text and page stay neutral. Keys are the
# st.container(key=...) each metric row is built in; position = column.
_KF_STAGES = {
    "kf_scope":  ("scope", "scope", "hold", "scope"),
        "kf_output": ("fitup", "weld", "fitup", "weld"),
    "kf_rates":  ("fitup", "weld", "fitup", "weld"),
    "kf_spools": ("scope", "done", "irn", "irn"),
    "kf_ready":  ("paint", "done", "paint", "done"),
    "kf_deliv":  ("paint", "done", "done", "done"),
    "kf_fab":    ("scope", "scope", "fitup", "weld"),
    "kf_wosum":  ("scope", "hold", "fitup", "weld"),
}
_STATIC_CSS += "".join(
    f'.st-key-{key} [data-testid="stColumn"]:nth-child({i}) [data-testid="stMetric"]'
    f"{{border-left-color:var(--st_{stage})}}\n"
    for key, stages in _KF_STAGES.items() for i, stage in enumerate(stages, 1)
)

# Overview: spool flow boxes in one row with arrows; on a phone they wrap, no arrows
_STATIC_CSS += """
.tp-flow{display:flex;flex-wrap:wrap;gap:8px;margin:.2rem 0 1rem}
.tp-flow>div{flex:1 1 110px}
.tp-flow>span{align-self:center;color:var(--muted);font-size:1.15rem}
@media(max-width:900px){.tp-flow>span{display:none}}
"""


_FORCE_TMPL = """
.stApp,[data-testid="stAppViewContainer"],[data-testid="stMain"]{
  background:@bg@!important;color:@text@!important}
[data-testid="stHeader"]{background:transparent!important}
.stMarkdown p,.stMarkdown li,.stMarkdown td,.stMarkdown th,
[data-testid="stWidgetLabel"] p,label p{color:@text@!important}
[data-testid="stCaptionContainer"],[data-testid="stCaptionContainer"] p{color:@muted@!important}
h1,h2,h3,h4{color:@ink@!important}
[data-testid="stExpander"]{background:@panel@!important;border:1px solid @line@!important}
[data-testid="stExpander"] summary,[data-testid="stExpander"] summary *{color:@text@!important}
/* Leave st.dataframe (glide-data-grid) fully on Streamlit's own theme.
   Forcing only the background used to leave dark numbers on a dark cell
   when the in-app toggle flipped the page but not Streamlit's theme. */
[data-testid="stDataFrame"] [data-testid="StyledDataFrameDataCell"],
[data-testid="stStyledTable"] td,[data-testid="stTable"] td{color:@text@!important}
/* plain (secondary) buttons follow the in-app theme as well - on Streamlit's
   own light theme they stayed white with pale text on the dark page */
[data-testid="stMain"] .stButton>button[kind="secondary"],
[data-testid="stMain"] .stDownloadButton>button[kind="secondary"],
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"]{
  background:@panel@!important;color:@text@!important;border:1px solid @line@!important}
[data-testid="stMain"] button[kind="secondary"] *,
[data-testid="stMain"] button[data-testid="stBaseButton-secondary"] *{color:@text@!important}
"""


def inject_css() -> None:
    dark = is_dark()
    st.session_state["_dark"] = dark
    tok = _TOK_DARK if dark else _TOK_LIGHT
    root = ":root{" + "".join(f"--{k}:{v};" for k, v in tok.items()) + "}"
    force = _FORCE_TMPL
    for k in ("bg", "text", "ink", "panel", "line", "muted", "accent"):
        force = force.replace(f"@{k}@", tok[k])
    st.markdown("<style>" + root + "\n" + _STATIC_CSS + "\n" + force + "</style>",
                unsafe_allow_html=True)
    # faint logo watermark — only once signed in, so it doesn't ghost
    # behind the crisp logo on the login card
    if LOGO_URI and st.session_state.get("user"):
        st.markdown(
            f"""
<style>
.stApp::before {{
  content:""; position:fixed; inset:0; z-index:0; pointer-events:none;
  background:url("{LOGO_URI}") no-repeat center 45%;
  background-size:min(42vw,460px); opacity:.04; filter:grayscale(1);
}}
</style>
""",
            unsafe_allow_html=True,
        )


# --------------------------------------------------------------- login
def login_gate() -> None:
    if st.session_state.get("user"):
        return
    _img = (f"<img src='{LOGO_URI}' alt='NAEC Malaysia' style='display:block;"
            f"width:230px;margin:0 auto 14px;background:#fff;padding:16px 20px;"
            f"border-radius:18px;box-shadow:0 8px 30px rgba(0,0,0,.35)'>"
            if LOGO_URI else "")
    _, mid, _ = st.columns([1, 1.3, 1])
    with mid:
        st.markdown(
            "<style>.stApp::before,.stApp::after{content:none!important;"
            "background:none!important}</style>"
            "<div style='text-align:center'>"
            f"{_img}"
            "<div style='font-size:1.7rem;font-weight:800;color:var(--ink,#f1f5f9);"
            "letter-spacing:.04em'>TEAM PIPING</div>"
            "<div style='font-size:.72rem;font-weight:700;letter-spacing:.16em;"
            "color:var(--accent,#4d8dff);margin-top:3px'>NAEC MALAYSIA SDN BHD</div></div>",
            unsafe_allow_html=True,
        )
        st.subheader("Sign in")
        if st.session_state.get("kiosk_fail"):
            st.warning("QR label: " + st.session_state["kiosk_fail"])
        _projs = db.project_list()
        with st.form("login"):
            proj = (st.selectbox("Project", list(_projs)) if _projs else None)
            u = st.text_input("Username")
            p = st.text_input("Password", type="password")
            ok = st.form_submit_button("Sign in", use_container_width=True)
    if ok:
        if _projs:
            st.session_state["conn_name"] = _projs[proj]
            st.session_state["project"] = proj
        lock_left = signin.login_lock_left(u.strip())
        perm = None if lock_left else signin.check_login(u.strip(), p)
        if perm is None:
            if not lock_left:
                lock_left = signin.login_lock_left(u.strip())   # that try may have locked it
            st.session_state.pop("conn_name", None)
            st.session_state.pop("project", None)
            st.error(f"Too many wrong passwords. Try again in {lock_left} minute(s)."
                     if lock_left else "Invalid username or password.")
        else:
            # no st.cache_data.clear() here: that cache is shared by every
            # session, and all cached reads are keyed by project connection
            st.session_state["user"] = u.strip()
            st.session_state["permission"] = perm
            st.session_state["just_logged_in"] = True
            try:
                db.log_login(u.strip())
            except Exception:
                pass
            st.rerun()
    st.stop()


def kiosk_auth() -> None:
    """A QR that carries &k=<token> auto-signs-in as the configured
    shop-floor account, so the phone never sees the login screen.
    Set up on the QR labels page; token lives in project_settings."""
    if st.session_state.get("user"):
        return
    # why a scanned label still landed on the login screen - shown there
    fail = lambda why: st.session_state.__setitem__("kiosk_fail", why)
    k = st.query_params.get("k")
    if not k:
        if st.query_params.get("scan"):
            fail("This label has no kiosk token — it was printed before kiosk "
                 "mode was enabled. Re-print it from the QR labels page.")
        return
    # A scan arrives with no project chosen, so look for the token in every
    # project's settings (multi-project deployment) and sign in to the one
    # that issued it - not just the default connection.
    projs = list(db.project_list().items()) or [(None, db.DEFAULT_CONN)]
    found, any_on, errs = None, False, []
    for pname, cname in projs:
        try:
            df = db._conn_for(cname).query(
                "SELECT key, value FROM project_settings "
                "WHERE key IN ('kiosk_token','kiosk_user')", ttl=0)
        except Exception as e:
            errs.append(f"{pname or cname}: {type(e).__name__}")
            continue
        s = dict(zip(df["key"], df["value"]))
        if s.get("kiosk_token") and s.get("kiosk_user"):
            any_on = True
            if k == s["kiosk_token"]:
                found = (pname, cname, s["kiosk_user"])
                break
    if not found:
        if errs and not any_on:
            fail("Kiosk sign-in couldn't read the database ("
                 + "; ".join(errs) + "). Scan the label again.")
        elif any_on:
            fail("This label's kiosk token is out of date — the token was "
                 "regenerated after it was printed. Re-print it from the QR "
                 "labels page.")
        else:
            fail("Kiosk mode is switched off on the QR labels page.")
        return
    pname, cname, kuser = found
    try:
        row = db._conn_for(cname).query(
            "SELECT permission FROM user_credentials WHERE username = :u",
            params={"u": kuser}, ttl=0)
    except Exception as e:
        fail(f"Kiosk sign-in couldn't read the database ({type(e).__name__}). "
             "Scan the label again.")
        return
    if row.empty:
        fail(f"The kiosk account '{kuser}' no longer exists. Pick another on "
             "the QR labels page.")
        return
    st.session_state.pop("kiosk_fail", None)
    if pname is not None:                 # multi-project: open the right DB
        st.session_state["conn_name"] = cname
        st.session_state["project"] = pname
    st.session_state["user"] = kuser
    st.session_state["permission"] = row.iloc[0]["permission"]
    st.session_state["kiosk"] = True


def welcome_splash() -> None:
    """One-shot full-screen weld-in flourish right after a successful login.
    CSS/SVG only — fades itself out, no rerun needed."""
    if not st.session_state.pop("just_logged_in", False):
        return
    who = html.escape(str(st.session_state.get("user", ""))[:40]) or "welder"
    st.markdown(
        """
<div class="tp-welcome">
  <svg viewBox="0 0 220 220" width="150" height="150" aria-hidden="true">
    <defs>
      <linearGradient id="tpwHeat" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#ffffff"/><stop offset=".35" stop-color="#ffd27a"/>
        <stop offset=".7" stop-color="#ff8a1f"/><stop offset="1" stop-color="#ff5a12"/>
      </linearGradient>
    </defs>
    <circle cx="110" cy="110" r="80" fill="none" stroke="#24344f" stroke-width="10"/>
    <circle class="tpw-bead" cx="110" cy="110" r="80" fill="none"
            stroke="url(#tpwHeat)" stroke-width="10" stroke-linecap="round"
            pathLength="100" stroke-dasharray="100" stroke-dashoffset="100"
            transform="rotate(-90 110 110)"/>
    <g class="tpw-torch">
      <circle cx="110" cy="30" r="6" fill="#fff"/>
      <animateTransform attributeName="transform" type="rotate"
        from="0 110 110" to="360 110 110" dur="1s" begin="0.15s" fill="freeze"/>
    </g>
    <g class="tpw-spark" stroke="#00e5ff" stroke-width="3" stroke-linecap="round">
      <line x1="110" y1="110" x2="110" y2="66"/><line x1="110" y1="110" x2="151" y2="69"/>
      <line x1="110" y1="110" x2="154" y2="110"/><line x1="110" y1="110" x2="151" y2="151"/>
      <line x1="110" y1="110" x2="110" y2="154"/><line x1="110" y1="110" x2="69" y2="151"/>
      <line x1="110" y1="110" x2="66" y2="110"/><line x1="110" y1="110" x2="69" y2="69"/>
    </g>
  </svg>
  <div class="tpw-hi">Welcome</div>
  <div class="tpw-name">__WHO__</div>
  <div class="tpw-sub">Access granted &nbsp;·&nbsp; Weld Control System</div>
</div>
<style>
.tp-welcome{position:fixed;inset:0;z-index:2147483000;pointer-events:none;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;
  background:radial-gradient(1200px 720px at 50% 42%,#16233b 0%,#0b1220 72%);
  animation:tpw-out .7s ease-in 2.1s forwards;font-family:var(--f-body,system-ui,sans-serif)}
@keyframes tpw-out{to{opacity:0;visibility:hidden}}
.tpw-bead{animation:tpw-lay 1s ease-out .15s forwards;
  filter:drop-shadow(0 0 6px #ff8a1f88)}
@keyframes tpw-lay{to{stroke-dashoffset:0}}
.tpw-torch circle{filter:drop-shadow(0 0 6px #fff) drop-shadow(0 0 16px #ffb057)}
.tpw-spark{transform-box:fill-box;transform-origin:center;opacity:0;
  animation:tpw-burst .55s ease-out 1s forwards}
@keyframes tpw-burst{0%{opacity:1;transform:scale(.15)}
  70%{opacity:1}100%{opacity:0;transform:scale(1.5)}}
.tpw-hi{font-size:2.4rem;font-weight:800;letter-spacing:.14em;text-transform:uppercase;
  color:#f1f5f9;opacity:0;transform:translateY(14px);
  animation:tpw-rise .5s ease-out 1.15s forwards}
.tpw-name{font-size:1.15rem;font-weight:700;letter-spacing:.06em;color:#4d8dff;
  text-shadow:0 0 18px #4d8dff66;opacity:0;transform:translateY(12px);
  animation:tpw-rise .5s ease-out 1.35s forwards}
.tpw-sub{font-family:var(--f-mono,ui-monospace,monospace);font-size:.72rem;
  letter-spacing:.22em;text-transform:uppercase;color:#8aa0bd;opacity:0;
  animation:tpw-rise .5s ease-out 1.55s forwards}
@keyframes tpw-rise{to{opacity:1;transform:translateY(0)}}
@media (prefers-reduced-motion:reduce){
  .tp-welcome{animation:tpw-out .35s ease .9s forwards}
  .tp-welcome *{animation:none!important}
  .tpw-bead{stroke-dashoffset:0}.tpw-spark{opacity:0}
  .tpw-hi,.tpw-name,.tpw-sub{opacity:1;transform:none}}
</style>
""".replace("__WHO__", who),
        unsafe_allow_html=True,
    )


def logout_splash() -> None:
    """One-shot 'weld cools / session closed' flourish after sign-out."""
    if not st.session_state.pop("just_logged_out", False):
        return
    reason = st.session_state.pop("logout_reason", "")
    hi = "Timed out" if reason == "idle" else "Signed out"
    sub = ("Inactive for 30 minutes &nbsp;·&nbsp; session closed" if reason == "idle"
           else "Session closed &nbsp;·&nbsp; see you on the next joint")
    st.markdown(
        ("""
<div class="tp-logout">
  <svg viewBox="0 0 220 220" width="150" height="150" aria-hidden="true">
    <defs>
      <linearGradient id="loHeat" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#ff8a1f"/><stop offset=".55" stop-color="#ff5a12"/>
        <stop offset="1" stop-color="#7a3d18"/>
      </linearGradient>
    </defs>
    <circle cx="110" cy="110" r="80" fill="none" stroke="#2a323d" stroke-width="10"/>
    <circle class="lo-bead" cx="110" cy="110" r="80" fill="none"
            stroke="url(#loHeat)" stroke-width="10" stroke-linecap="round"
            pathLength="100" stroke-dasharray="100" stroke-dashoffset="0"
            transform="rotate(-90 110 110)"/>
    <line class="lo-snap" x1="34" y1="110" x2="186" y2="110"
          stroke="#00e5ff" stroke-width="3" stroke-linecap="round"/>
    <circle class="lo-core" cx="110" cy="110" r="5" fill="#4d8dff"/>
  </svg>
  <div class="lo-hi">__HI__</div>
  <div class="lo-sub">__SUB__</div>
</div>
<style>
.tp-logout{position:fixed;inset:0;z-index:2147483000;pointer-events:none;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;
  background:radial-gradient(1200px 720px at 50% 42%,#131c2c 0%,#0b1220 72%);
  animation:lo-out .6s ease 1.75s forwards;font-family:var(--f-body,system-ui,sans-serif)}
@keyframes lo-out{to{opacity:0;visibility:hidden}}
.lo-bead{animation:lo-cool 1s ease-in .1s forwards;
  filter:drop-shadow(0 0 6px #ff8a1f88)}
@keyframes lo-cool{to{stroke-dashoffset:100;opacity:.12;filter:drop-shadow(0 0 0 #0000)}}
.lo-snap{transform-box:fill-box;transform-origin:center;opacity:0;
  animation:lo-zap .4s ease-out .15s forwards}
@keyframes lo-zap{0%{opacity:1;transform:scaleX(1)}100%{opacity:0;transform:scaleX(0)}}
.lo-core{transform-box:fill-box;transform-origin:center;
  filter:drop-shadow(0 0 12px #4d8dff);animation:lo-die .45s ease-in .6s forwards}
@keyframes lo-die{0%{transform:scale(1);opacity:1}100%{transform:scale(0);opacity:0}}
.lo-hi{font-size:2.2rem;font-weight:800;letter-spacing:.14em;text-transform:uppercase;
  color:#e8edf3;opacity:0;transform:translateY(12px);
  animation:lo-rise .5s ease-out .85s forwards}
.lo-sub{font-family:var(--f-mono,ui-monospace,monospace);font-size:.72rem;
  letter-spacing:.2em;text-transform:uppercase;color:#8aa0bd;opacity:0;
  animation:lo-rise .5s ease-out 1.05s forwards}
@keyframes lo-rise{to{opacity:1;transform:translateY(0)}}
@media (prefers-reduced-motion:reduce){
  .tp-logout{animation:lo-out .35s ease .8s forwards}
  .tp-logout *{animation:none!important}
  .lo-bead{stroke-dashoffset:100;opacity:.12}.lo-snap,.lo-core{opacity:0}
  .lo-hi,.lo-sub{opacity:1;transform:none}}
</style>
""".replace("__HI__", hi).replace("__SUB__", sub)),
        unsafe_allow_html=True,
    )


inject_css()
# A scanned spool QR lands on ?scan=<code>. Streamlit Community Cloud can
# drop the query string while waking the app or through the login rerun,
# so stash it now and heal the URL again once we're past the login gate.
_qs = st.query_params.get("scan")
if _qs and _qs != st.session_state.get("_scan_dismissed"):
    st.session_state["pending_scan"] = _qs
# Same for a direct page link (/weekly-report) opened while signed out: the
# login screen runs before st.navigation exists, so the requested page would
# be lost and sign-in would land on Overview. Remember it; the navigation
# block at the bottom of the file goes there once the user is in.
if not st.session_state.get("user"):
    try:
        _req = urlparse(st.context.url).path.strip("/").rsplit("/", 1)[-1]
    except Exception:
        _req = ""
    if _req:
        st.session_state["pending_path"] = _req
logout_splash()
kiosk_auth()          # QR with &k=<token> signs in silently, before the gate


# Every page, in sidebar order. Their URLs are registered with Streamlit even
# while signed out (below); the real, permission-filtered navigation is built
# at the bottom of the file once the user is in.
_PAGE_NAMES = [
    "Overview", "Targets & plan", "Work order summary", "Daily report", "Weekly report",
    "Monthly report", "Update progress", "QC update", "Scan & update",
    "Field workers", "QR labels", "Delivery", "Classified report & master database",
    "QC WCS", "ISO drawings", "Inventory", "Manpower", "Daily concerns",
    "Shop fab plan", "Activity",
    "Data admin", "Users",
]


def _page_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


if not st.session_state.get("user"):
    # Without this, a page link (/work-order-summary) opened on a freshly
    # started app - every Cloud wake-from-sleep - hits Streamlit's "Page not
    # found" and is bounced to the main page: the login gate stops the run
    # before st.navigation has ever told Streamlit the page exists. Nothing
    # here runs; it only makes the URLs known, so the link survives sign-in.
    st.navigation([st.Page(lambda: None, title=n, url_path=_page_slug(n),
                           default=(i == 0))
                   for i, n in enumerate(_PAGE_NAMES)], position="hidden")
login_gate()
welcome_splash()

# ---- access control -------------------------------------------------
# Permission tokens recognised by the app. A user's `permission` string in
# user_credentials is a comma-separated list of these (or the literal 'all').
KNOWN_TOKENS = [
    "all", "Spools", "Project Summary", "Targets", "Update Fit-Up", "Update Welding",
    "Update IRN", "QC Update", "Painting Delivery", "Site Delivery",
    "Generate Reports", "Inventory",
    "Manpower Report", "QC WCS", "Field Scan", "QR Labels",
]
ADMIN = "__admin__"   # page tokens that only 'all' can satisfy

# page -> tokens that grant it. [] = every signed-in user (read-only views).
# Data-entry and admin pages are gated; the plan/report views stay open.
PAGE_PERMS = {
    "Overview": [],
    "Targets & plan": ["Targets"],
    "Work order summary": [],
    "Daily report": [],
    "Weekly report": [],
    "Monthly report": [],
    "Update progress": ["Update Fit-Up", "Update Welding", "Update IRN"],
    "QC update": ["QC Update"],
    "Scan & update": ["Field Scan", "Update Fit-Up", "Update Welding"],
    "Field workers": [ADMIN],
    "QR labels": ["QR Labels"],
    "Delivery": ["Painting Delivery", "Site Delivery"],
    "Classified report & master database": ["Generate Reports"],
    "QC WCS": [],
    "ISO drawings": [],
    "Inventory": ["Inventory"],
    "Manpower": ["Manpower Report"],
    "Daily concerns": ["Manpower Report"],     # was the lower half of Manpower: same people
    "Shop fab plan": [ADMIN],
    "Activity": [ADMIN],
    "Data admin": [ADMIN],
    "Users": [ADMIN],
}


def can_see(page: str, perm: str) -> bool:
    if perm == "all":
        return True
    have = {t.strip() for t in str(perm or "").split(",") if t.strip()}
    # a pure shop-floor account (only "Field Scan") sees the scan page and
    # nothing else - no read-only tabs, no roster
    if have == {"Field Scan"}:
        return page == "Scan & update"
    toks = PAGE_PERMS.get(page, [])
    if not toks:
        return True
    if ADMIN in toks:
        return False
    return any(t in perm for t in toks)


IDLE_LIMIT_S = 1800   # auto sign-out after 30 min with no interaction


@st.fragment(run_every="15s")   # was 1 s: a rerun per second per open tab
def sidebar_clock() -> None:
    la = st.session_state.get("last_active")
    if la is not None:
        idle = time.time() - la
        if idle >= IDLE_LIMIT_S:
            st.session_state.clear()       # this session only - not the shared cache
            st.session_state["just_logged_out"] = True
            st.session_state["logout_reason"] = "idle"
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()
            return
    now = datetime.now(MYT)
    countdown = ""
    if la is not None and IDLE_LIMIT_S - (time.time() - la) <= 60:
        left = max(0, int(IDLE_LIMIT_S - (time.time() - la)))
        countdown = (f"<br><span style='font-size:11px;color:var(--st_fitup)'>"
                     f"Auto sign-out in {left // 60}:{left % 60:02d}</span>")
    st.markdown(
        "<div style='font-family:ui-monospace,SFMono-Regular,Menlo,monospace;"
        "font-size:12px;letter-spacing:.04em;color:var(--muted);line-height:1.5;"
        "padding:0 0 2px'>"
        f"{now:%a %d %b}  ·  "
        f"<span style='font-weight:700;color:var(--accent)'>{now:%H:%M}</span>"
        f" MYT{countdown}</div>",
        unsafe_allow_html=True,
    )


with st.sidebar:
    st.session_state["last_active"] = time.time()   # every real (interaction) rerun
    st.markdown(BRAND_HTML, unsafe_allow_html=True)
    sidebar_clock()
# The page links, account card, theme switch and Sign out are drawn at the
# bottom of this file, once the page functions exist for st.navigation.


# --------------------------------------------------------------- pages
# ':asof' = view the project as it stood at end of that day (YYYY-MM-DD text).
# All date columns are clean ISO strings, so substr(d,1,10) <= :asof is a safe compare.
_ISO = "^[0-9]{4}-[0-9]{2}-[0-9]{2}"


# ---- office edit log -------------------------------------------------
# Every office save (Update progress, QC, delivery, imports, users, ...)
# appends one row here: who, which page, what, and old -> new where the
# page has the old value to hand. Append-only - "Reset activity log" on the
# Activity page clears user_log (sign-ins), never this. QR scans already
# have their own trail in field_updates, so they're not repeated here.
@st.cache_resource
def _ensure_edit_log(conn_name: str) -> bool:
    for stmt in (
        """CREATE TABLE IF NOT EXISTS public.edit_log (
             id bigint generated always as identity primary key,
             at timestamptz not null default now(),
             app_user text, page text not null, action text not null,
             rows_affected integer, detail text)""",
        "CREATE INDEX IF NOT EXISTS idx_edit_log_at ON public.edit_log (at DESC)",
        "ALTER TABLE public.edit_log ENABLE ROW LEVEL SECURITY",
    ):
        try:
            db.execute(stmt)
        except Exception:
            pass
    return True


def _log_edit(page: str, action: str, detail: str = "", rows: int | None = None) -> None:
    """Append one office edit to edit_log. Never raises: a logging hiccup
    must not turn a save that already went through into an error."""
    try:
        _ensure_edit_log(db._conn_name())
        db.execute(
            """INSERT INTO edit_log (app_user, page, action, rows_affected, detail)
               VALUES (:u, :p, :a, :n, :d)""",
            {"u": st.session_state.get("user"), "p": page, "a": action,
             "n": None if rows is None else int(rows), "d": detail or None},
        )
    except Exception:
        pass


def _ekey(p, s_, j=None) -> str:
    """Short joint/spool label for edit_log details: 'pg 2 · SP-01 · J3'."""
    return f"pg {p} · {s_}" + (f" · J{j}" if j is not None else "")

# ---------------------------------------------------------------- scope
# The tracking sheet marks each joint's scope inside REMARK: "[SCOPE: NAEC]",
# "[SCOPE: DOMINANT]" or "[SCOPE: not marked - CHECK]". Dashboards, reports and
# work lists show NAEC's own joints; an admin can switch to every scope from the
# sidebar. Only the display is narrowed: scanning a QR, imports, snapshots, the
# backup and the master database export always work on every row, so exporting
# and re-importing the master sheet can't drop the other scopes.
_NAEC_SQL = "strpos(upper(coalesce(remark,'')), '[SCOPE: NAEC]') > 0"
_DOMINANT_SQL = "strpos(upper(coalesce(remark,'')), '[SCOPE: DOMINANT]') > 0"


def _naec_only() -> bool:
    """True while pages are narrowed to NAEC scope. A database with no scope
    marks at all (another project) is never narrowed - it would show nothing."""
    if not st.session_state.get("naec_only", True):
        return False
    return bool(db.query(f"SELECT EXISTS (SELECT 1 FROM spools WHERE {_NAEC_SQL}) v",
                         ttl=60)["v"].iloc[0])


def _scoped(sql: str, naec: bool) -> str:
    """The same SELECT, reading NAEC joints only when `naec`."""
    if not naec:
        return sql
    return re.sub(r"\bFROM\s+spools\b(?!\s+[sg]\b)",
                  f"FROM (SELECT * FROM spools WHERE {_NAEC_SQL}) spools", sql)


def _q(sql: str, params: dict | None = None, ttl: int = 60) -> pd.DataFrame:
    """db.query for anything a page shows: follows the scope switch."""
    return db.query(_scoped(sql, _naec_only()), params, ttl=ttl)


# Straight pipe (Spool type) doesn't need fit-up/welding dates to be ready
# to release. Spool type alone decides (Straight Pipe | Fabricated Spool);
# blank counts as Fabricated Spool (mirrors reports._is_straight_pipe).
# coalesce(...,false) keeps a NULL spool_type from turning the whole
# expression NULL under NOT (...).
_IS_STRAIGHT_SQL = (
    "coalesce(upper(trim(spool_type)) LIKE 'STRAIGHT%', false)"
)

_STATS_SQL = f"""
WITH wo AS (
    -- straight pipe counts as done for fit-up/welding: it's release-ready
    -- without those dates, so it never sits in the outstanding balance. Keeps
    -- wo_fitup_bal here agreeing with Work order summary's Balance Fit-Up.
    SELECT joint_size,
           ((fitup_date ~ '{_ISO}'   AND substr(fitup_date,1,10)   <= :asof)
            OR {_IS_STRAIGHT_SQL})                                          AS fu_done,
           ((welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :asof)
            OR {_IS_STRAIGHT_SQL})                                          AS wd_done
    FROM spools
    WHERE shop_field='S' AND lower(coalesce(status,''))='issued'
      AND upper(trim(coalesce(workable,'')))='Y'
),
fd AS (
    SELECT substr(fitup_date,1,10) AS dt, sum(joint_size) AS d
    FROM spools
    WHERE shop_field='S' AND fitup_date ~ '{_ISO}' AND substr(fitup_date,1,10) <= :asof
    GROUP BY 1
),
wd AS (
    SELECT substr(welding_date,1,10) AS dt, sum(joint_size) AS d
    FROM spools
    WHERE shop_field='S' AND welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :asof
    GROUP BY 1
),
sp AS (
    SELECT bool_and(coalesce(welding_date ~ '{_ISO}'
             AND substr(welding_date,1,10) <= :asof, false))              AS welded,
           bool_or(coalesce(site_delivery_date ~ '{_ISO}'
             AND substr(site_delivery_date,1,10) <= :asof, false))        AS delivered,
           bool_or(coalesce(irn_date ~ '{_ISO}'
             AND substr(irn_date,1,10) <= :asof, false))                  AS irn_done,
           -- irn_done is "any joint IRN'd" and the wait_irn_* figures below
           -- rely on that. "Got its IRN" needs EVERY joint signed off, the
           -- same bar classify() sets (irn_date.ne('').all()), so it gets its
           -- own flag rather than changing what irn_done means.
           bool_and(coalesce(irn_date ~ '{_ISO}'
             AND substr(irn_date,1,10) <= :asof, false))                  AS irn_all,
           bool_or(coalesce(delivery_date ~ '{_ISO}'
             AND substr(delivery_date,1,10) <= :asof, false))             AS to_paint,
           bool_or(upper(trim(coalesce(paint_status,''))) = 'YES')        AS needs_paint,
           -- when the spool entered its current queue, for the "oldest /
           -- average days waiting" on the IRN and ready-to-deliver cards:
           -- its last joint welded, its last joint IRN'd
           max(substr(welding_date,1,10)) FILTER (WHERE welding_date ~ '{_ISO}'
             AND substr(welding_date,1,10) <= :asof)                      AS welded_on,
           max(substr(irn_date,1,10)) FILTER (WHERE irn_date ~ '{_ISO}'
             AND substr(irn_date,1,10) <= :asof)                          AS irn_on
    FROM spools
    WHERE shop_field='S'
    GROUP BY iso_dwg_no, line_no, iso_run_no, dwg_spool_no
),
sp_issued AS (
    -- same as sp, plus an is_issued flag, for the "straight pipe ready to
    -- deliver" key figures. No shop_field filter: straight pipe can be
    -- field-installed and still needs release tracking, same exception
    -- reports.classify()/summarize() already make for it. Every aggregate
    -- (incl. is_straight) is computed over ALL of a spool's rows first,
    -- same as classify() - filtering rows to issued/workable BEFORE
    -- aggregating would let a delivered/painted row outside that filter
    -- go unseen and wrongly count the spool as still "ready". delivered/
    -- to_paint match classify() exactly (any non-blank date, no ISO-format
    -- or as-of gating) rather than sp's asof-aware version, so this figure
    -- always agrees with Classified report & master database regardless of the As of date
    -- picker or a non-ISO date value.
    SELECT bool_or(coalesce(trim(site_delivery_date), '') <> '')          AS delivered,
           bool_or(coalesce(trim(delivery_date), '') <> '')               AS to_paint,
           bool_or(upper(trim(coalesce(paint_status,''))) = 'YES')        AS needs_paint,
           -- explicit spool_type wins, taking the FIRST non-blank value
           -- in id order when a spool's joints disagree (matches
           -- classify()'s vals.iloc[0] on an unordered SELECT * - not
           -- max(), which would pick 'Straight Pipe' over 'Fabricated
           -- Spool' purely because S > F alphabetically); blank
           -- altogether counts as Fabricated Spool.
           coalesce(
             upper(trim(
               (array_agg(nullif(trim(spool_type), '') ORDER BY id)
                  FILTER (WHERE nullif(trim(spool_type), '') IS NOT NULL))[1]
             )) LIKE 'STRAIGHT%',
             false
           )                                                              AS is_straight,
           bool_or(lower(coalesce(status,''))='issued'
             AND upper(trim(coalesce(workable,'')))='Y')                  AS is_issued
    FROM spools
    -- trimmed, like classify()'s spool_key, so stray whitespace on one
    -- joint's row doesn't split one physical spool into two groups here
    GROUP BY trim(iso_dwg_no), trim(line_no), trim(iso_run_no), trim(dwg_spool_no)
)
SELECT
  (SELECT count(*) FROM sp)                          AS total_spools,
  (SELECT count(*) FROM sp WHERE welded)             AS completed_spools,
  (SELECT count(*) FROM sp WHERE delivered)          AS delivered_spools,
  (SELECT count(*) FROM sp WHERE to_paint)           AS painting_spools,
  (SELECT count(*) FROM sp WHERE welded AND NOT irn_done AND needs_paint)      AS wait_irn_paint,
  (SELECT count(*) FROM sp WHERE welded AND NOT irn_done AND NOT needs_paint)  AS wait_irn_site,
  (SELECT max(CAST(:asof AS date) - CAST(welded_on AS date)) FROM sp
     WHERE welded AND NOT irn_done AND needs_paint)                           AS wait_irn_paint_old,
  (SELECT avg(CAST(:asof AS date) - CAST(welded_on AS date)) FROM sp
     WHERE welded AND NOT irn_done AND needs_paint)                           AS wait_irn_paint_avg,
  (SELECT max(CAST(:asof AS date) - CAST(welded_on AS date)) FROM sp
     WHERE welded AND NOT irn_done AND NOT needs_paint)                       AS wait_irn_site_old,
  (SELECT avg(CAST(:asof AS date) - CAST(welded_on AS date)) FROM sp
     WHERE welded AND NOT irn_done AND NOT needs_paint)                       AS wait_irn_site_avg,
  (SELECT max(CAST(:asof AS date) - CAST(irn_on AS date)) FROM sp
     WHERE irn_all AND needs_paint AND NOT to_paint AND NOT delivered)        AS irn_ready_paint_old,
  (SELECT avg(CAST(:asof AS date) - CAST(irn_on AS date)) FROM sp
     WHERE irn_all AND needs_paint AND NOT to_paint AND NOT delivered)        AS irn_ready_paint_avg,
  (SELECT max(CAST(:asof AS date) - CAST(irn_on AS date)) FROM sp
     WHERE irn_all AND NOT delivered AND (to_paint OR NOT needs_paint))       AS irn_ready_site_old,
  (SELECT avg(CAST(:asof AS date) - CAST(irn_on AS date)) FROM sp
     WHERE irn_all AND NOT delivered AND (to_paint OR NOT needs_paint))       AS irn_ready_site_avg,
  -- IRN signed off and still sitting in the shop. Same two queues the
  -- Delivery tab works from, narrowed to spools whose IRN is complete:
  -- needs paint and not sent to painting yet / due at site (already painted,
  -- or never needed it) and not sent to site yet.
  (SELECT count(*) FROM sp
     WHERE irn_all AND needs_paint AND NOT to_paint AND NOT delivered)          AS irn_ready_paint,
  (SELECT count(*) FROM sp
     WHERE irn_all AND NOT delivered AND (to_paint OR NOT needs_paint))         AS irn_ready_site,
  (SELECT count(*) FROM sp_issued
     WHERE is_straight AND is_issued AND NOT delivered AND NOT to_paint
       AND needs_paint)                                                       AS straight_ready_paint,
  (SELECT count(*) FROM sp_issued
     WHERE is_straight AND is_issued AND NOT delivered AND NOT to_paint
       AND NOT needs_paint)                                                   AS straight_ready_nonpaint,
  (SELECT count(*) FROM sp_issued
     WHERE is_straight AND is_issued AND delivered)                           AS straight_delivered_site,
  -- denominator for the three straight-pipe figures. They come from
  -- sp_issued, which has no shop filter (straight pipe can be field-run), so
  -- showing them as a % of shop-only total_spools could read over 100%.
  (SELECT count(*) FROM sp_issued WHERE is_straight AND is_issued)            AS straight_issued,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S')                       AS shop_di,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='F')                       AS field_di,
  (SELECT count(DISTINCT wo_no) FROM spools
     WHERE shop_field='S' AND lower(coalesce(status,''))='issued'
       AND upper(trim(coalesce(workable,'')))='Y')                                            AS wo_issued,
  (SELECT coalesce(sum(joint_size),0) FROM wo)                                                AS wo_total_di,
  (SELECT coalesce(sum(joint_size),0) FROM wo WHERE fu_done IS NOT TRUE)                       AS wo_fitup_bal,
  (SELECT coalesce(sum(joint_size),0) FROM wo WHERE wd_done IS NOT TRUE)                       AS wo_welding_bal,
  (SELECT coalesce(sum(joint_size),0) FROM wo WHERE fu_done)                                  AS wo_fitup_done,
  (SELECT coalesce(sum(joint_size),0) FROM wo WHERE wd_done)                                  AS wo_welding_done,
  (SELECT coalesce(sum(joint_size),0) FROM spools
     WHERE shop_field='S' AND fitup_date ~ '{_ISO}'
       AND substr(fitup_date,1,10) <= :asof)                                                  AS fitup_done,
  (SELECT coalesce(sum(joint_size),0) FROM spools
     WHERE shop_field='S' AND welding_date ~ '{_ISO}'
       AND substr(welding_date,1,10) <= :asof)                                                AS welding_done,
  (SELECT coalesce(sum(joint_size),0) FROM spools
     WHERE shop_field='S' AND substr(fitup_date,1,10) = :asof)                                AS today_fitup,
  (SELECT coalesce(sum(joint_size),0) FROM spools
     WHERE shop_field='S' AND substr(welding_date,1,10) = :asof)                              AS today_welding,
  (SELECT avg(d) FROM fd)                                                                     AS avg_fitup_day,
  (SELECT avg(d) FROM wd)                                                                     AS avg_welding_day,
  (SELECT avg(CASE WHEN mr.total_fitters>0 THEN fd.d/mr.total_fitters ELSE 0 END)
     FROM fd LEFT JOIN manpower_reports mr ON fd.dt=mr.date
     WHERE mr.total_fitters IS NOT NULL AND mr.total_fitters>0)                               AS avg_fitup_fitter,
  (SELECT avg(CASE WHEN mr.total_welders>0 THEN wd.d/mr.total_welders ELSE 0 END)
     FROM wd LEFT JOIN manpower_reports mr ON wd.dt=mr.date
     WHERE mr.total_welders IS NOT NULL AND mr.total_welders>0)                               AS avg_welding_welder,
  (SELECT coalesce(sum(joint_size),0) FROM spools
     WHERE shop_field='S' AND site_delivery_date ~ '{_ISO}'
       AND substr(site_delivery_date,1,10) <= :asof)                                          AS delivered_di,
  (SELECT coalesce(sum(joint_size),0) FROM spools
     WHERE shop_field='S' AND lower(coalesce(status,''))='hold')                              AS hold_di
"""


def _overview_schedule(asof: date) -> dict | None:
    """Plan position and projected finish as of `asof`, from the Targets &
    plan settings. Same formulas as Targets & plan's Plan vs actual table
    (and the Weekly report): planned = scope / total working days x working
    days elapsed, projected finish = balance / achieved-per-working-day
    counted on from `asof` - so the two pages never disagree. None when no
    plan is set or the plan window has no working days."""
    cfg = db.get_settings()
    if not (cfg.get("plan_start") and cfg.get("target_date")):
        return None
    plan_start = pd.to_datetime(cfg["plan_start"]).date()
    target_date = pd.to_datetime(cfg["target_date"]).date()
    _rr = cfg.get("rest")
    rest_s = set(int(x) for x in _rr.split(",") if x) if _rr is not None else {6}
    hol_s, _ = _parse_dates(cfg.get("holidays") or "")
    scope_where = ("AND lower(coalesce(status,''))='issued' "
                   "AND upper(trim(coalesce(workable,'')))='Y'"
                   if cfg.get("scope", "issued") == "issued" else "")
    total_wd = _wdays(plan_start, target_date, rest_s, hol_s)
    if total_wd <= 0:
        return None
    q = _q(
        f"""SELECT coalesce(sum(joint_size),0) AS scope_di,
                   coalesce(sum(joint_size) FILTER (WHERE fitup_date ~ '{_ISO}'
                     AND substr(fitup_date,1,10) <= :asof),0)   AS fitup,
                   coalesce(sum(joint_size) FILTER (WHERE welding_date ~ '{_ISO}'
                     AND substr(welding_date,1,10) <= :asof),0) AS welding
            FROM spools WHERE shop_field='S' {scope_where}""",
        {"asof": asof.isoformat()}, ttl=30,
    ).iloc[0]
    scope_di = float(q["scope_di"])
    elapsed_wd = _wdays(plan_start, min(asof, target_date), rest_s, hol_s)
    planned = min(scope_di / total_wd * elapsed_wd, scope_di)
    out = {"target": target_date, "scope_di": scope_di, "planned_di": planned,
           "remain_wd": _wdays(asof + timedelta(days=1), target_date, rest_s, hol_s)}
    lag = _weld_lag(cfg, total_wd)
    for k in ("fitup", "welding"):
        done = float(q[k])
        balance = max(scope_di - done, 0.0)
        achieved = done / elapsed_wd if elapsed_wd > 0 else 0.0
        if balance <= 0:
            proj = "done"
        elif achieved > 0:
            proj = _add_wdays(asof, math.ceil(balance / achieved), rest_s, hol_s)
        else:
            proj = None
        # working days the projection lands after (+) / before (-) target
        if isinstance(proj, date):
            late = (_wdays(target_date + timedelta(days=1), proj, rest_s, hol_s)
                    if proj > target_date
                    else -_wdays(proj + timedelta(days=1), target_date, rest_s, hol_s))
        else:
            late = None
        out[k] = {"done": done, "proj": proj, "late": late, "rate": achieved,
                  # where the plan line on the S-curve stands on this date
                  "curve_di": scope_di * _plan_share(elapsed_wd, total_wd, lag, k == "welding")}
    return out


def _ov_cell(label: str, value: str, sub: str = "") -> str:
    return (f'<div style="flex:1 1 105px"><div style="font-size:.85rem;color:var(--muted)">{label}</div>'
            f'<div style="font-size:1.15rem;font-weight:600;color:var(--ink)">{value}</div>'
            f'<div style="font-size:.8rem;color:var(--muted)">{sub}</div></div>')


def _ov_card(stage: str, title: str, pill: str, pill_stage: str, body: str, cells: str) -> str:
    """One Overview panel: title with a pill, a body, and a row of small figures."""
    pill = (f'<span style="font-size:.85rem;font-weight:600;color:var(--text);'
            f'border:1px solid var(--st_{pill_stage});border-radius:8px;padding:2px 10px">{pill}</span>'
            if pill else "")
    return (f'<div style="background:var(--panel);border:1px solid var(--line);'
            f'border-left:4px solid var(--st_{stage});border-radius:10px;padding:.9rem 1.1rem;'
            f'margin:.2rem 0 1rem"><div style="display:flex;justify-content:space-between;'
            f'align-items:center;gap:10px;flex-wrap:wrap"><span style="font-size:1.15rem;'
            f'font-weight:600;color:var(--ink)">{title}</span>{pill}</div>{body}'
            f'<div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:.7rem;padding-top:.7rem;'
            f'border-top:1px solid var(--line)">{cells}</div></div>')


def _ov_big(value: str, sub: str) -> str:
    return (f'<div style="margin:.35rem 0 .1rem"><span style="font-size:2rem;font-weight:700;'
            f'color:var(--ink)">{value}</span> <span style="font-size:.95rem;color:var(--muted);'
            f'margin-left:.4rem">{sub}</span></div>')


def _pct(done: float, total: float) -> float:
    """Share in %, one decimal; never 100 while a balance is left."""
    v = round(done / total * 100, 1) if total else 0.0
    return min(v, 99.9) if done < total else v


def _overview_progress(k: str, label: str, stage: str, done: float, total: float,
                       sched: dict | None, admin: bool) -> str:
    """The Fit-up / Welding panel. The plan mark is the plan line of the S-curve
    below it on the same date. The projected finish is for admins only."""
    if sched:
        done, total = sched[k]["done"], sched["scope_di"]
    pct, left = _pct(done, total), max(total - done, 0.0)
    pill, pill_stage, mark, cells = "", "scope", "", ""
    if sched:
        plan = sched[k]["curve_di"]
        pp, gap = min(plan / total * 100, 100.0) if total else 0.0, done - plan
        pill, pill_stage = (("Done", "done") if not left else
                            ("On plan", "done") if abs(gap) < 0.005 else
                            (f"{-gap:,.2f} behind plan", "hold") if gap < 0 else
                            (f"{gap:,.2f} ahead of plan", "done"))
        mark = (f'<div style="position:absolute;left:{pp:.1f}%;top:-4px;width:2px;height:20px;'
                f'background:var(--ink)"></div>')
        if left:
            cells += _ov_cell("Needed a day",
                              f"{left / sched['remain_wd']:,.1f}" if sched["remain_wd"] else "—",
                              f"dia-inch, to {sched['target']:%d %b}")
        cells += _ov_cell("Average so far", f"{sched[k]['rate']:,.1f}", "a working day")
        if admin:
            d, late = sched[k]["proj"], sched[k]["late"]
            cells += _ov_cell(
                "Projected finish",
                "Done" if d == "done" else "—" if d is None else f"{d:%d %b %Y}",
                "" if late is None else "on the target date" if late == 0 else
                f"{abs(late)} working days {'late' if late > 0 else 'early'}")
        plan_txt = f"Plan {pp:.1f}% ({plan:,.0f} dia-inch)"
    else:
        cells = _ov_cell("Remaining", f"{left:,.2f}", "dia-inch")
        plan_txt = "No plan set"
    body = (_ov_big(f"{pct:.1f}%", f"{done:,.2f} of {total:,.2f} dia-inch")
            + '<div style="position:relative;height:12px;background:var(--line);border-radius:6px;'
              f'margin:.6rem 0 .35rem"><div style="width:{pct:.1f}%;height:12px;border-radius:6px;'
              f'background:var(--st_{stage})"></div>{mark}</div>'
              f'<div style="font-size:.85rem;color:var(--muted)">{plan_txt}</div>')
    return _ov_card(stage, label, pill, pill_stage, body, cells)


def _overview_wo_scope(s: pd.Series, asof: date, client: bool) -> None:
    """How much of the shop scope is in a work order, and what is done of it. A
    client account isn't told which part of a work order can't start yet."""
    x = _q(f"""SELECT coalesce(sum(joint_size),0) AS total,
          coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')=''),0) AS none,
          coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')<>''
            AND lower(coalesce(status,''))='issued'
            AND upper(trim(coalesce(workable,'')))='Y'),0) AS ready,
          coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')<>''
            AND fitup_date ~ '{_ISO}' AND substr(fitup_date,1,10) <= :asof),0) AS fitup,
          coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')<>''
            AND welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :asof),0) AS welding
        FROM spools WHERE shop_field='S'""", {"asof": asof.isoformat()}, ttl=30).iloc[0]
    total, none, ready = float(x["total"]), float(x["none"]), float(x["ready"])
    inwo, held = total - none, total - none - ready
    parts = ([("In a work order", inwo, "done")] if client else
             [("In a WO, workable", ready, "done"), ("In a WO, not workable", held, "hold")])
    parts.append(("No WO yet", none, "scope"))
    bar = "".join(f'<div style="width:{v / total * 100 if total else 0:.2f}%;background:var(--st_{c})"></div>'
                  for _, v, c in parts)
    key = "".join(f'<span style="white-space:nowrap"><span style="display:inline-block;width:10px;'
                  f'height:10px;border-radius:3px;background:var(--st_{c});margin-right:6px"></span>'
                  f'{lab} <b style="color:var(--ink)">{v:,.2f}</b></span>' for lab, v, c in parts)
    body = (_ov_big(f"{_pct(inwo, total):.1f}%",
                    f"{inwo:,.2f} of {total:,.2f} dia-inch is in a work order")
            + f'<div style="display:flex;height:14px;border-radius:6px;overflow:hidden;'
              f'background:var(--line);margin:.6rem 0 .5rem">{bar}</div>'
              f'<div style="display:flex;flex-wrap:wrap;gap:6px 18px;font-size:.9rem;'
              f'color:var(--muted)">{key}</div>')
    cells = "".join(_ov_cell(a, f"{float(b or 0):,.2f}", c) for a, b, c in (
        ("Fit-up done", x["fitup"], f"{_pct(float(x['fitup']), inwo):.1f}% of WO scope"),
        ("Welding done", x["welding"], f"{_pct(float(x['welding']), inwo):.1f}% of WO scope"),
        ("WO fit-up balance", s["wo_fitup_bal"], "workable, not fitted yet"),
        ("WO welding balance", s["wo_welding_bal"], "workable, not welded yet"),
        ("Welding backlog", float(s["wo_fitup_done"] or 0) - float(s["wo_welding_done"] or 0),
         "fitted, not welded yet")))
    st.markdown(_ov_card("scope", "Work order scope", "", "scope", body, cells),
                unsafe_allow_html=True)


def _overview_action(s: pd.Series, asof: date) -> None:
    """What needs somebody today. Admin only."""
    cfg = db.get_settings()
    rest = {int(x) for x in str(cfg.get("rest", "6") or "").split(",") if x}
    hol = _parse_dates(cfg.get("holidays") or "")[0]
    x = _q(f"""SELECT max(substr(fitup_date,1,10)) FILTER (WHERE fitup_date ~ '{_ISO}')     AS fitup,
                      max(substr(welding_date,1,10)) FILTER (WHERE welding_date ~ '{_ISO}') AS welding,
                      coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')<>''
                        AND NOT coalesce(fitup_date ~ '{_ISO}', false) AND NOT {_IS_STRAIGHT_SQL}
                        AND NOT (lower(coalesce(status,''))='issued'
                                 AND upper(trim(coalesce(workable,'')))='Y')),0)            AS held,
                      count(*) FILTER (WHERE NOT coalesce(fitup_date ~ '{_ISO}', false))    AS fu_left,
                      count(*) FILTER (WHERE NOT coalesce(welding_date ~ '{_ISO}', false))  AS wd_left
                 FROM spools WHERE shop_field='S'""", ttl=30).iloc[0]
    items = []
    for lab, last, open_ in (("fit-up", x["fitup"], x["fu_left"]), ("welding", x["welding"], x["wd_left"])):
        if not last or not open_:
            continue
        d = date.fromisoformat(last)
        n = _wdays(d + timedelta(days=1), asof - timedelta(days=1), rest, hol)   # full days gone by
        if n:
            items.append(("hold", f"No {lab} since {d:%d %b}",
                          f"{n} working day{'' if n == 1 else 's'} with no {lab} recorded"))
    wait = int(s["wait_irn_paint"] or 0) + int(s["wait_irn_site"] or 0)
    if wait:
        old = [int(s[f"{k}_old"]) for k in ("wait_irn_paint", "wait_irn_site")
               if s[f"{k}_old"] is not None and not pd.isna(s[f"{k}_old"])]
        items.append(("irn", f"{wait:,} spool{'' if wait == 1 else 's'} waiting for QC IRN",
                      f"Oldest {max(old)} days since its last weld" if old else "All joints welded"))
    if float(x["held"]) >= 0.005:
        items.append(("scope", f"{float(x['held']):,.2f} dia-inch in a WO, not workable",
                      "Workable is still N on these joints"))
    st.subheader("Needs action")
    if not items:
        st.caption("Nothing is waiting today.")
        return
    st.markdown('<div style="display:flex;flex-wrap:wrap;gap:14px;margin:.2rem 0 1rem">' + "".join(
        f'<div style="flex:1 1 240px;background:var(--panel);border:1px solid var(--line);'
        f'border-left:4px solid var(--st_{c});border-radius:10px;padding:.7rem 1rem">'
        f'<div style="font-size:1.02rem;font-weight:600;color:var(--ink)">{a}</div>'
        f'<div style="font-size:.88rem;color:var(--muted)">{b}</div></div>' for c, a, b in items)
        + "</div>", unsafe_allow_html=True)


def _overview_flow(s: pd.Series) -> None:
    """Shop spools stage by stage, in one row."""
    n = lambda k: int(s[k] or 0)
    tot, wait = n("total_spools"), n("wait_irn_paint") + n("wait_irn_site")
    box = [("Spools", tot, "shop total", "scope"),
           ("Welded complete", n("completed_spools"),
            f"{_pct(n('completed_spools'), tot):.0f}%" if tot else "", "weld"),
           ("Waiting QC IRN", wait, "", "irn"),
           ("IRN done, in shop", n("irn_ready_paint") + n("irn_ready_site"), "", "irn"),
           ("Sent to painting", n("painting_spools"), "", "paint"),
           ("Delivered to site", n("delivered_spools"), "", "done")]
    st.subheader("Spool flow (count)")
    st.markdown('<div class="tp-flow">' + "<span>→</span>".join(
        f'<div style="background:var(--panel);border:1px solid var(--line);'
        f'border-top:4px solid var(--st_{c});border-radius:10px;padding:.6rem .5rem;text-align:center">'
        f'<div style="font-size:.88rem;color:var(--muted)">{a}</div>'
        f'<div style="font-size:1.5rem;font-weight:600;color:var(--ink)">{v:,}</div>'
        f'<div style="font-size:.8rem;color:var(--muted)">{b or "&nbsp;"}</div></div>'
        for a, v, b, c in box) + "</div>", unsafe_allow_html=True)


def page_overview() -> None:
    st.header("Project dashboard")
    _ensure_spool_type(db._conn_name())

    rng = _q(
        f"""SELECT
              min(substr(fitup_date,1,10)) FILTER (WHERE fitup_date ~ '{_ISO}') AS lo,
              greatest(max(substr(fitup_date,1,10)) FILTER (WHERE fitup_date ~ '{_ISO}'),
                       max(substr(welding_date,1,10)) FILTER (WHERE welding_date ~ '{_ISO}')) AS hi
            FROM spools""",
        ttl=300,
    ).iloc[0]
    lo = pd.to_datetime(rng["lo"]).date() if rng["lo"] else date(2025, 1, 1)
    hi = max(pd.to_datetime(rng["hi"]).date() if rng["hi"] else _today(), _today())

    c = st.columns([1, 3])
    asof = c[0].date_input("As of date", value=hi, min_value=lo, max_value=hi,
                           format="YYYY-MM-DD")
    if asof < _today():
        c[1].info(f"Showing the project as it stood on **{asof.isoformat()}** "
                  f"(recorded activity {lo.isoformat()} → {min(asof, hi).isoformat()}).")

    s = _q(_STATS_SQL, {"asof": asof.isoformat()}, ttl=30).iloc[0]
    is_today = asof == _today()
    f = lambda x: f"{float(x or 0):,.2f}"

    shop_di = float(s["shop_di"] or 0)
    fitup_done = float(s["fitup_done"] or 0)
    welding_done = float(s["welding_done"] or 0)
    delivered_di = float(s["delivered_di"] or 0)

    perm = st.session_state.get("permission", "")
    admin, client = perm == "all", _view_only(perm)
    sched = _overview_schedule(asof)
    if sched and sched["scope_di"] <= 0:
        sched = None
    if sched:
        st.caption(f"Target **{sched['target']:%d %b %Y}** · "
                   f"{sched['remain_wd']} working days left after {asof:%d %b}")

    st.subheader("Progress (shop dia-inch)")
    tok = _TOK_DARK if is_dark() else _TOK_LIGHT
    for c_, (k, lab, stage, done) in zip(st.columns(2), (
            ("fitup", "Fit-up", "fitup", fitup_done), ("welding", "Welding", "weld", welding_done))):
        c_.markdown(_overview_progress(k, lab, stage, done, shop_di, sched, admin),
                    unsafe_allow_html=True)

    fab = _overview_fab(asof)

    if admin and is_today:
        _overview_action(s, asof)

    st.subheader("Work scope (dia-inch)")
    r1 = st.container(key="kf_scope").columns(4)
    r1[0].metric("Total shop dia-inch", f(s["shop_di"]), border=True)
    r1[1].metric("Total field dia-inch", f(s["field_di"]), border=True)
    r1[2].metric("Hold dia-inch", f(s["hold_di"]), border=True,
                 help="Shop joint_size where status = hold.")
    r1[3].metric("Work order issued", f"{int(s['wo_issued'] or 0):,}", border=True,
                 help="Distinct work orders that are issued and workable.")
    _overview_wo_scope(s, asof, client)

    st.subheader("Cumulative S-curve (shop dia-inch)")
    sc = _q(
        f"""
        SELECT substr(fitup_date,1,10) AS d, sum(joint_size) AS v, 'Fit-up' AS k
        FROM spools WHERE shop_field='S' AND fitup_date ~ '{_ISO}'
          AND substr(fitup_date,1,10) <= :asof GROUP BY 1
        UNION ALL
        SELECT substr(welding_date,1,10) AS d, sum(joint_size) AS v, 'Welding' AS k
        FROM spools WHERE shop_field='S' AND welding_date ~ '{_ISO}'
          AND substr(welding_date,1,10) <= :asof GROUP BY 1
        """,
        {"asof": asof.isoformat()}, ttl=30,
    )
    # planned cumulative curve, from the same plan/scope Targets & plan uses
    cfg = db.get_settings()
    plan_curve = None
    if cfg.get("plan_start") and cfg.get("target_date"):
        plan_start = pd.to_datetime(cfg["plan_start"]).date()
        target_date = pd.to_datetime(cfg["target_date"]).date()
        scope = cfg.get("scope", "issued")
        _rr = cfg.get("rest")
        rest_s = set(int(x) for x in _rr.split(",") if x) if _rr is not None else {6}
        hol_s, _ = _parse_dates(cfg.get("holidays") or "")
        scope_where = ("AND lower(coalesce(status,''))='issued' "
                       "AND upper(trim(coalesce(workable,'')))='Y'") if scope == "issued" else ""
        scope_di = float(_q(
            f"SELECT coalesce(sum(joint_size),0) v FROM spools WHERE shop_field='S' {scope_where}",
            ttl=60,
        ).iloc[0]["v"])
        total_wd = _wdays(plan_start, target_date, rest_s, hol_s)
        if total_wd > 0 and target_date >= plan_start:
            end = max(target_date, asof, plan_start)
            idx = pd.date_range(plan_start, end, freq="D")
            lag = _weld_lag(cfg, total_wd)
            # welding a few days behind fit-up gives two plan lines; with no gap
            # they would lie on top of each other, so there is one
            plan_curve = pd.concat([
                pd.DataFrame({
                    "d": idx, "k": k,
                    "Cumulative dia-inch": [
                        scope_di * _plan_share(_wdays(plan_start, min(x.date(), target_date),
                                                      rest_s, hol_s), total_wd, lag, weld)
                        for x in idx],
                }) for k, weld in ([("Plan fit-up", False), ("Plan welding", True)] if lag
                                   else [("Plan", False)])], ignore_index=True)

    if sc.empty and plan_curve is None:
        st.caption("No dated activity yet.")
    else:
        if not sc.empty:
            sc["d"] = pd.to_datetime(sc["d"])
            sc["v"] = sc["v"].astype(float)
            sc = sc.sort_values("d")
            sc["Cumulative dia-inch"] = sc.groupby("k")["v"].cumsum()
            sc = sc[["d", "k", "Cumulative dia-inch"]]
        else:
            sc = pd.DataFrame(columns=["d", "k", "Cumulative dia-inch"])
        if plan_curve is not None:
            sc = pd.concat([plan_curve, sc], ignore_index=True)
        else:
            st.caption("No plan set — add one on **Targets & plan** to overlay it here.")

        title = ("Plan vs fit-up vs welding" if plan_curve is not None
                 else "Cumulative fit-up vs welding")
        sc_col = {k: c if k == "Plan" else tok["st_fitup" if "it-up" in k else "st_weld"]
                  for k, (c, _) in _SC_LINES.items()}      # same colours as the panels
        lines = [k for k in _SC_LINES if k in {"Fit-up", "Welding", *sc["k"]}]
        st.altair_chart(
            dark_alt(alt.Chart(sc).mark_line().encode(
                x=alt.X("d:T", title="Date"),
                y=alt.Y("Cumulative dia-inch:Q", title="Cumulative dia-inch"),
                # same field, title and domain: one legend showing colour and dash
                color=alt.Color("k:N", title="Activity",
                                scale=alt.Scale(domain=lines, range=[sc_col[k] for k in lines])),
                strokeDash=alt.StrokeDash(
                    "k:N", title="Activity",
                    scale=alt.Scale(domain=lines, range=[_SC_LINES[k][1] for k in lines])),
                strokeWidth=alt.condition("indexof(datum.k, 'Plan') == 0", alt.value(2),
                                          alt.value(2.5)),
                tooltip=[alt.Tooltip("d:T", title="date"), "k:N",
                         alt.Tooltip("Cumulative dia-inch:Q", format=",.1f")],
            ).properties(
                height=300,
                title=alt.TitleParams(
                    f"{title} — as of {asof.isoformat()}",
                    anchor="start", fontSize=14, fontWeight="bold"),
            )),
            use_container_width=True,
        )

    if fab:
        _overview_fab_charts(*fab)

    _overview_flow(s)

    def breakdown(dims: str | tuple[str, ...], labels: str | tuple[str, ...],
                  *, spool_counts: bool = True,
                  delivery: bool = False) -> pd.DataFrame:
        cols = (dims,) if isinstance(dims, str) else tuple(dims)
        labs = (labels,) if isinstance(labels, str) else tuple(labels)
        keys = [f"coalesce(nullif(trim({c}::text),''),'(blank)')" for c in cols]
        select_keys = ", ".join(f'{k} AS "{lab}"' for k, lab in zip(keys, labs))
        group_nums = ", ".join(str(i + 1) for i in range(len(cols)))
        quoted_labs = [f'"{lab}"' for lab in labs]
        d = _q(
            f"""
            SELECT {select_keys},
                   count(*) AS joints,
                   round(coalesce(sum(joint_size),0),2) AS dia_inch,
                   round(coalesce(sum(joint_size) FILTER (
                       WHERE fitup_date ~ '{_ISO}' AND substr(fitup_date,1,10) <= :asof),0),2) AS fitup_di,
                   round(coalesce(sum(joint_size) FILTER (
                       WHERE welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :asof),0),2) AS welding_di
            FROM spools
            WHERE shop_field='S'
            GROUP BY {group_nums} ORDER BY dia_inch DESC
            """,
            {"asof": asof.isoformat()}, ttl=30,
        )
        extra_cols = []
        if spool_counts:
            sp = _q(
                f"""
                WITH s AS (
                    SELECT {select_keys},
                           bool_and(coalesce(welding_date ~ '{_ISO}'
                             AND substr(welding_date,1,10) <= :asof, false)) AS welded,
                           -- site delivery, as the Delivered (count) figures
                           -- and the Pipe spools by material tab define it
                           bool_or(coalesce(site_delivery_date ~ '{_ISO}'
                             AND substr(site_delivery_date,1,10) <= :asof, false)) AS delivered
                    FROM spools
                    WHERE shop_field='S'
                    -- group by the key EXPRESSIONS, not the output aliases:
                    -- where an alias matches a real column name (wo_no, area,
                    -- batch_no) Postgres resolves GROUP BY to the raw column,
                    -- so a spool mixing NULL and '' would split in two here
                    -- and get counted twice.
                    GROUP BY {", ".join(keys)}, iso_dwg_no, line_no, iso_run_no, dwg_spool_no
                )
                SELECT {", ".join(quoted_labs)}, count(*) AS spools,
                       count(*) FILTER (WHERE welded) AS spool_done,
                       count(*) FILTER (WHERE delivered) AS spool_delivered
                FROM s GROUP BY {group_nums}
                """,
                {"asof": asof.isoformat()}, ttl=30,
            )
            d = d.merge(sp, on=list(labs), how="left")
            for cc in ("spools", "spool_done", "spool_delivered"):
                d[cc] = d[cc].fillna(0).astype(int)
            extra_cols = ["spools", "spool_done"]
            if delivery:
                d["spool_balance_to_deliver"] = d["spools"] - d["spool_delivered"]
                extra_cols += ["spool_delivered", "spool_balance_to_deliver"]
        for cc in ("joints", "dia_inch", "fitup_di", "welding_di"):
            d[cc] = d[cc].astype(float)
        di = d["dia_inch"].where(d["dia_inch"] > 0)
        d["fitup_bal"] = (d["dia_inch"] - d["fitup_di"]).round(2)
        d["welding_bal"] = (d["dia_inch"] - d["welding_di"]).round(2)
        d["fitup_%"] = (d["fitup_di"] / di * 100).round(1).fillna(0)
        d["welding_%"] = (d["welding_di"] / di * 100).round(1).fillna(0)
        # the progress bar rounds to whole percent - on a big enough group a
        # few dia-inch of balance can vanish into that rounding and read as
        # "100%" while a balance still shows. Never claim 100% while there's
        # a real balance left.
        d.loc[d["fitup_bal"] > 0.005, "fitup_%"] = d.loc[d["fitup_bal"] > 0.005,
                                                          "fitup_%"].clip(upper=99)
        d.loc[d["welding_bal"] > 0.005, "welding_%"] = d.loc[d["welding_bal"] > 0.005,
                                                              "welding_%"].clip(upper=99)
        return d[list(labs) + extra_cols + ["joints", "dia_inch",
                               "fitup_di", "fitup_bal", "fitup_%",
                               "welding_di", "welding_bal", "welding_%"]]

    _mny = ("dia_inch", "fitup_di", "fitup_bal", "welding_di", "welding_bal")
    st.subheader("Breakdown")
    st.caption("Shop spools only · `spool_done` = every joint welded by the as-of date "
               "(ties to *Welded complete* above).")
    t1, t2, t3, t_ln, t4, t5 = st.tabs(
        ["By work order", "By batch no", "By area", "By line no",
         "By size & material", "Pipe spools by material"])
    with t1:
        show_table(breakdown("wo_no", "wo_no"), "progress_by_wo",
                   progress=("fitup_%", "welding_%"), money=_mny)
    with t2:
        show_table(breakdown("batch_no", "batch_no", delivery=True), "progress_by_batch",
                   progress=("fitup_%", "welding_%"), money=_mny)
    with t3:
        show_table(breakdown("area", "area", delivery=True), "progress_by_area",
                   progress=("fitup_%", "welding_%"), money=_mny)
    with t_ln:
        show_table(breakdown("line_no", "line_no", delivery=True), "progress_by_line",
                   progress=("fitup_%", "welding_%"), money=_mny)
    with t4:
        show_table(breakdown(("joint_size", "material_group"), ("Size", "Material"),
                             spool_counts=False),
                   "progress_by_size_material",
                   progress=("fitup_%", "welding_%"), money=_mny)
    with t5:
        # Whole pipe spools per material, delivered vs still to go. Spools are
        # keyed and gated exactly like the `sp` CTE behind the Delivered (count)
        # figures above, so this ties to them. "delivered" is site delivery -
        # the terminal state, same as the "Delivered to site" metric; a spool
        # sitting at the painting shop still counts as balance to deliver.
        mat = _q(
            f"""
            WITH s AS (
                -- one row per spool: a spool's material taken as its first
                -- non-blank value in id order, so a spool whose joints
                -- disagree lands in exactly one material row instead of
                -- being counted twice.
                SELECT (array_agg(nullif(trim(material_group), '') ORDER BY id)
                          FILTER (WHERE nullif(trim(material_group), '') IS NOT NULL))[1]
                           AS mat,
                       bool_or(coalesce(site_delivery_date ~ '{_ISO}'
                         AND substr(site_delivery_date,1,10) <= :asof, false)) AS delivered
                FROM spools
                WHERE shop_field='S'
                GROUP BY iso_dwg_no, line_no, iso_run_no, dwg_spool_no
            )
            SELECT coalesce(mat,'(blank)') AS "Material",
                   count(*)                          AS pipe_spools,
                   count(*) FILTER (WHERE delivered) AS delivered,
                   count(*) FILTER (WHERE NOT delivered) AS balance_to_deliver
            FROM s GROUP BY 1 ORDER BY pipe_spools DESC
            """,
            {"asof": asof.isoformat()}, ttl=30,
        )
        pct_d = mat["delivered"] / mat["pipe_spools"].where(mat["pipe_spools"] > 0) * 100
        mat["delivered_%"] = pct_d.round(1).fillna(0)
        # never read 100% while a spool is still undelivered (same guard the
        # dia-inch breakdowns use, where rounding can swallow a small balance)
        mat.loc[mat["balance_to_deliver"] > 0, "delivered_%"] =             mat.loc[mat["balance_to_deliver"] > 0, "delivered_%"].clip(upper=99)
        # spaced headers to match the rest of the section: show_table only
        # de-underscores float columns, and these counts are ints
        mat = mat.rename(columns={"pipe_spools": "Pipe spools", "delivered": "Delivered",
                                  "balance_to_deliver": "Balance to deliver",
                                  "delivered_%": "Delivered %"})
        show_table(mat, "spools_by_material", progress=("Delivered %",))

    if is_today:                       # a work order has no dated history
        _overview_wo_left(float(s["wo_fitup_bal"] or 0), asof)

    with st.expander("All figures: output, rates, spools, straight pipe"):
        day_lbl = "Today's" if is_today else asof.isoformat()

        st.markdown("**Output (dia-inch)**")
        r3 = st.container(key="kf_output").columns(4)
        r3[0].metric(f"{day_lbl} fit-up", f(s["today_fitup"]), border=True)
        r3[1].metric(f"{day_lbl} welding", f(s["today_welding"]), border=True)
        r3[2].metric("Fit-up done", f(s["fitup_done"]), border=True,
                     help="Cumulative, up to the as-of date.")
        r3[3].metric("Welding done", f(s["welding_done"]), border=True,
                     help="Cumulative, up to the as-of date.")

        st.markdown("**Rates (dia-inch)**")
        r4 = st.container(key="kf_rates").columns(4)
        r4[0].metric("Avg fit-up / day", f(s["avg_fitup_day"]), border=True)
        r4[1].metric("Avg welding / day", f(s["avg_welding_day"]), border=True)
        r4[2].metric("Avg fit-up / fitter", f(s["avg_fitup_fitter"]), border=True)
        r4[3].metric("Avg welding / welder", f(s["avg_welding_welder"]), border=True)

        tsp = int(s["total_spools"] or 0)
        csp = int(s["completed_spools"] or 0)
        dsp = int(s["delivered_spools"] or 0)
        wip = int(s["wait_irn_paint"] or 0)
        wis = int(s["wait_irn_site"] or 0)
        psp = int(s["painting_spools"] or 0)
        irp = int(s["irn_ready_paint"] or 0)
        irs = int(s["irn_ready_site"] or 0)
        srp = int(s["straight_ready_paint"] or 0)
        srn = int(s["straight_ready_nonpaint"] or 0)
        ssd = int(s["straight_delivered_site"] or 0)
        pct = lambda n: (f"{n / tsp * 100:.0f}%" if tsp else None)

        def waited(n: int, key: str) -> str | None:
            """Share of spools plus how long the queue has been waiting, in
            calendar days to the as-of date - the count alone hides whether 300
            spools arrived yesterday or have sat there for a month."""
            old, avg = s[f"{key}_old"], s[f"{key}_avg"]
            if not n or old is None or pd.isna(old):
                return pct(n)
            return f"{pct(n)} · oldest {int(old)} d, avg {float(avg):.0f} d"
        # % of straight pipe, not of all spools: the straight-pipe figures count
        # field-run straight pipe too, which isn't in the shop-only total_spools,
        # so that denominator could read over 100%. Against straight pipe they're
        # also mutually exclusive slices, so they read as shares of one whole.
        stot = int(s["straight_issued"] or 0)
        spct = lambda n: (f"{n / stot * 100:.0f}% of straight pipe" if stot else None)

        st.markdown("**Spool status (count)**")
        a = st.container(key="kf_spools").columns(4)
        a[0].metric("Total pipe spools", f"{tsp:,}", border=True)
        a[1].metric("Total completed spools", f"{csp:,}", pct(csp),
                    delta_color="off", border=True)
        a[2].metric("Waiting for QC IRN — painting", f"{wip:,}", waited(wip, "wait_irn_paint"),
                    delta_color="off", border=True,
                    help="Welded, needs painting (paint status = Yes), no IRN yet. "
                         "Days waiting count from the spool's last weld.")
        a[3].metric("Waiting for QC IRN — site delivery", f"{wis:,}", waited(wis, "wait_irn_site"),
                    delta_color="off", border=True,
                    help="Welded, no painting required (paint status ≠ Yes), no IRN yet. "
                         "Days waiting count from the spool's last weld.")

        st.markdown("**Ready to deliver (count)**")
        st.caption("Signed off and still in the shop. The first two are the Delivery "
                   "worklists limited to IRN-complete spools; straight pipe is shown "
                   "separately because it's release-ready without fit-up or welding.")
        i_ = st.container(key="kf_ready").columns(4)
        i_[0].metric("IRN done, ready — painting", f"{irp:,}", waited(irp, "irn_ready_paint"),
                    delta_color="off", border=True,
                    help="Every joint IRN'd, needs painting (paint status = Yes), "
                         "not sent to painting or site yet. Matches the Painting "
                         "delivery worklist, limited to IRN-complete spools. Days waiting "
                         "count from the spool's last IRN.")
        i_[1].metric("IRN done, ready — site", f"{irs:,}", waited(irs, "irn_ready_site"),
                    delta_color="off", border=True,
                    help="Every joint IRN'd and due at site — already sent to painting, "
                         "or no painting required — but not sent to site yet. Matches "
                         "the Site delivery worklist, limited to IRN-complete spools. Days "
                         "waiting count from the spool's last IRN (a painted spool's "
                         "return from painting isn't recorded).")
        i_[2].metric("Straight pipe ready — painting", f"{srp:,}", spct(srp),
                    delta_color="off", border=True,
                    help="Straight pipe (Spool type) on an issued work order, needs "
                         "painting, not yet sent to painting or site.")
        i_[3].metric("Straight pipe ready — non-painting", f"{srn:,}", spct(srn),
                    delta_color="off", border=True,
                    help="Straight pipe (Spool type) on an issued work order, no "
                         "painting required, not yet sent to painting or site.")

        st.markdown("**Delivered (count)**")
        b = st.container(key="kf_deliv").columns(4)
        b[0].metric("Delivered to painting shop", f"{psp:,}", pct(psp),
                    delta_color="off", border=True,
                    help="Spools with a painting delivery date (delivery_date).")
        b[1].metric("Delivered to site", f"{dsp:,}", pct(dsp),
                    delta_color="off", border=True,
                    help="Spools with a site delivery date (site_delivery_date).")
        b[2].metric("Straight pipe delivered to site", f"{ssd:,}", spct(ssd),
                    delta_color="off", border=True,
                    help="Straight pipe (Spool type) on an issued work order, already "
                         "has a site delivery date.")
        b[3].metric("Delivered dia-inch", f(delivered_di), border=True,
                    help="Shop dia-inch on joints with a site delivery date.")


_WD = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _is_working(d: date, rest: set[int], holidays: set[date]) -> bool:
    return d.weekday() not in rest and d not in holidays


def _wdays(start: date, end: date, rest: set[int], holidays: set[date]) -> int:
    """Working days in [start, end] inclusive, skipping `rest` weekdays and `holidays`."""
    if end < start:
        return 0
    n, d = 0, start
    while d <= end:
        if _is_working(d, rest, holidays):
            n += 1
        d += timedelta(days=1)
    return n


def _add_wdays(start: date, n: int, rest: set[int], holidays: set[date]) -> date:
    """Date that is `n` working days after `start`."""
    d, left = start, n
    while left > 0:
        d += timedelta(days=1)
        if _is_working(d, rest, holidays):
            left -= 1
    return d


def _s_curve(t: float) -> float:
    """Smoothstep easing over progress fraction t in [0,1]: flat start,
    steep middle, flat finish - the classic S-curve shape (mobilisation ->
    peak momentum -> tapering off), instead of a straight linear ramp."""
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return t * t * (3 - 2 * t)


# S-curve lines on Overview: colour, dash. A line with no colour takes its stage's.
_SC_LINES = {"Plan": ("#8aa0bd", [5, 4]),
             "Plan fit-up": ("", [5, 4]), "Fit-up": ("", [1, 0]),
             "Plan welding": ("", [5, 4]), "Welding": ("", [1, 0])}


def _weld_lag(cfg: dict, total_wd: int) -> int:
    """Working days welding runs behind fit-up in the plan curves (Targets &
    plan). 0 when not set, or when it leaves no days to work in."""
    try:
        lag = int(cfg.get("weld_lag") or 0)
    except ValueError:
        return 0
    return lag if 0 < lag < total_wd else 0


def _plan_share(elapsed_wd: int, total_wd: int, lag: int, weld: bool) -> float:
    """Planned share of the scope after `elapsed_wd` working days, on the S-curve.
    Fit-up starts on the plan start and finishes `lag` working days before the
    target; welding starts `lag` working days later and finishes on the target."""
    return _s_curve((elapsed_wd - (lag if weld else 0)) / (total_wd - lag))


def _parse_dates(text: str) -> tuple[set[date], list[str]]:
    good, bad = set(), []
    for line in (text or "").replace(",", "\n").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            good.add(pd.to_datetime(s).date())
        except Exception:
            bad.append(s)
    return good, bad


# --------------------------------------------- shop fab progress (burndown)
# One burndown per project: a total, a start and a target date. Planned output is
# the same dia-inch every working day; rest days and public holidays carry none.
# The project whose tracking is in this app takes its dates from Targets & plan,
# so there is one plan and not two, and its total and output from the joints. Any
# other project (one still to come) is typed in, with its own dates and figures.
# Names and typed figures are one JSON value in project_settings, which an Excel
# import - it replaces every spool row - doesn't touch.
_FAB_KEY = "fab_projects"


def _fab_load(cfg: dict) -> list[dict]:
    try:
        ps = [p for p in json.loads(cfg.get(_FAB_KEY) or "[]")
              if isinstance(p, dict) and p.get("id")]
    except ValueError:
        return []
    for p in ps:
        if p["source"] == "tracking":
            p.update(start=cfg.get("plan_start"), target=cfg.get("target_date"),
                     rest=cfg.get("rest", "6"), holidays=cfg.get("holidays") or "")
    return [p for p in ps if p.get("start") and p.get("target")]


def _fab_save(projects: list[dict], action: str, detail: str, plan: dict | None = None) -> None:
    """`plan`: the Targets & plan values to save with it, for the tracked project."""
    own = [{k: v for k, v in p.items()
            if p["source"] != "tracking" or k not in ("start", "target", "rest", "holidays")}
           for p in projects]
    db.set_settings({_FAB_KEY: json.dumps(own, separators=(",", ":")), **(plan or {})})
    _log_edit("Shop fab plan", action, detail)
    st.cache_data.clear()


def _fab_output(p: dict, asof: str) -> tuple[float, dict[str, dict[str, float]]]:
    """(total dia-inch, {fitup/welding: {date: dia-inch}}) up to `asof`."""
    if p["source"] == "typed":
        return float(p.get("total") or 0), {
            k: {d: float(v[i]) for d, v in (p.get("daily") or {}).items() if d <= asof and v[i]}
            for i, k in enumerate(("fitup", "welding"))}
    total = float(_q("SELECT coalesce(sum(joint_size),0) v FROM spools WHERE shop_field='S'",
                     ttl=30).iloc[0]["v"])
    out = {}
    for k in ("fitup", "welding"):
        x = _q(f"""SELECT substr({k}_date,1,10) AS d, sum(joint_size) AS v FROM spools
                    WHERE shop_field='S' AND {k}_date ~ '{_ISO}'
                      AND substr({k}_date,1,10) <= :asof GROUP BY 1""", {"asof": asof}, ttl=30)
        out[k] = {d: float(v) for d, v in zip(x["d"], x["v"]) if v is not None}
    return total, out


def _fab_burndown(p: dict, asof: date) -> dict | None:
    """Everything the dashboard shows for one project, as at the end of `asof`.
    None when the dates give no working day."""
    start, target = date.fromisoformat(p["start"]), date.fromisoformat(p["target"])
    rest = {int(x) for x in str(p.get("rest") or "").split(",") if x}
    hol = _parse_dates(p.get("holidays") or "")[0]
    total_wd = _wdays(start, target, rest, hol)
    if total_wd <= 0:
        return None
    total, done = _fab_output(p, asof.isoformat())
    per_day = total / total_wd
    # work dated before the plan start is already off the balance on day one
    left = {k: total - sum(v for d, v in done[k].items() if d < p["start"]) for k in done}
    last = max([target, min(asof, target)] + [date.fromisoformat(d) for k in done for d in done[k]])
    rows, plan_left = [], total
    for d in pd.date_range(start, last):
        d = d.date()
        works = d <= target and _is_working(d, rest, hol)
        plan_left = max(plan_left - (per_day if works else 0.0), 0.0)
        r = {"Date": d, "Day": _WD[d.weekday()],
             "Note": "Public holiday" if d in hol else "Rest day" if d.weekday() in rest else "",
             "Plan daily": per_day if works else 0.0, "Plan remaining": plan_left}
        for k, lab in (("fitup", "Fit-up"), ("welding", "Welding")):
            v = done[k].get(d.isoformat(), 0.0)
            left[k] -= v
            r[f"{lab} daily"] = v if d <= asof else None
            r[f"{lab} remaining"] = left[k] if d <= asof else None
        rows.append(r)
    elapsed = _wdays(start, min(asof, target), rest, hol)
    remain_wd = _wdays(max(asof + timedelta(days=1), start), target, rest, hol)
    out = {"total": total, "per_day": per_day, "start": start, "target": target,
           "total_wd": total_wd, "remain_wd": remain_wd,
           "planned": min(per_day * elapsed, total), "daily": pd.DataFrame(rows)}
    for k in ("fitup", "welding"):
        n = sum(done[k].values())
        out[k] = {"done": n, "left": max(total - n, 0.0),
                  "need": max(total - n, 0.0) / remain_wd if remain_wd else None}
    return out


def _fab_chart(b: dict, lab: str, colour: str):
    d = b["daily"]
    x = pd.concat([
        pd.DataFrame({"Date": d["Date"], "Line": "Plan", "di": d["Plan remaining"]}),
        pd.DataFrame({"Date": d["Date"], "Line": "Actual", "di": d[f"{lab} remaining"]}),
    ]).dropna(subset=["di"])
    x["Date"] = pd.to_datetime(x["Date"])
    x["di"] = x["di"].astype(float)
    scale = alt.Scale(domain=["Plan", "Actual"], range=["#8aa0bd", colour])
    return dark_alt(alt.Chart(x).mark_line(point=alt.OverlayMarkDef(size=22)).encode(
        x=alt.X("Date:T", title=None, axis=alt.Axis(format="%d %b", labelOverlap=True)),
        y=alt.Y("di:Q", title="Dia-inch remaining", scale=alt.Scale(zero=True)),
        color=alt.Color("Line:N", title=None, scale=scale,
                        legend=alt.Legend(orient="bottom")),
        tooltip=[alt.Tooltip("Date:T", format="%a %d %b %Y"), "Line:N",
                 alt.Tooltip("di:Q", title="remaining", format=",.2f")],
    ).properties(height=280, title=f"{lab} burndown"))


def _view_only(perm: str) -> bool:
    """An account that can open reports and nothing more - what a client gets.
    Anyone who can enter or manage something is the team."""
    return not ({t.strip() for t in str(perm or "").split(",")}
                - {"", "view-only", "Generate Reports"})


def _overview_fab(asof: date) -> tuple[dict, dict] | None:
    """The Shop fab progress figures on Overview; returns what _overview_fab_charts
    draws further down. Nothing at all until it is set up, and view-only (client)
    accounts get it only for projects opened to them."""
    client = _view_only(st.session_state.get("permission", ""))
    ps = [p for p in _fab_load(db.get_settings())
          if p.get("show", True) and (p.get("client") or not client)]
    if not ps:
        return None
    if len(ps) == 1 and ps[0]["source"] == "tracking":     # its figures are the panels above
        b = _fab_burndown(ps[0], asof)
        return (ps[0], b) if b and b["total"] else None
    st.subheader("Shop fab progress")
    p = ps[0]
    if len(ps) > 1:
        by_id = {x["id"]: x for x in ps}
        p = by_id[st.selectbox("Project", list(by_id), key="fab_ov_project",
                               format_func=lambda i: by_id[i]["name"])]
    b = _fab_burndown(p, asof)
    if b is None:
        st.warning("This plan has no working days between its start and target date.")
        return None
    if not b["total"]:
        st.info("No dia-inch in this project yet.")
        return None
    m = st.container(key="kf_fab").columns(4)
    m[0].metric("Total dia-inch", f"{b['total']:,.2f}", border=True)
    m[1].metric("Target productivity / day", f"{b['per_day']:,.2f}",
                f"{b['total_wd']} working days", delta_color="off", border=True,
                help="Total ÷ working days from the plan start to the target date.")
    for c, k, lab in ((m[2], "fitup", "Fit-up"), (m[3], "welding", "Welding")):
        gap = b[k]["done"] - b["planned"]
        c.metric(f"{lab} remaining", f"{b[k]['left']:,.2f}",
                 "done" if not b[k]["left"] else
                 "on plan" if abs(gap) < 0.005 else
                 f"{abs(gap):,.2f} {'behind' if gap < 0 else 'ahead of'} plan",
                 delta_color="off" if abs(gap) < 0.005 or not b[k]["left"]
                 else "inverse" if gap < 0 else "normal",
                 border=True, help=f"{b[k]['done']:,.2f} done, "
                 f"{b['planned']:,.2f} planned by {asof.isoformat()}.")
    if not b["fitup"]["left"] and not b["welding"]["left"]:
        need = "all fit-up and welding done"
    elif b["remain_wd"]:
        need = (f"{b['remain_wd']} working days left after {asof:%d %b} · needed per day: "
                f"fit-up **{b['fitup']['need']:,.1f}**, "
                f"welding **{b['welding']['need']:,.1f}** dia-inch")
    else:
        need = "no working days left"
    st.caption(f"{p['name']} · {b['start']:%d %b %Y} → target **{b['target']:%d %b %Y}** · {need}")
    return p, b


def _overview_fab_charts(p: dict, b: dict) -> None:
    st.subheader("Burndown (shop dia-inch)")
    st.caption("The plan here is a straight line, the same dia-inch every working day. "
               "The S-curve plan above starts slower, so the two differ until the target date.")
    tok = _TOK_DARK if is_dark() else _TOK_LIGHT
    g = st.columns(2)
    g[0].altair_chart(_fab_chart(b, "Fit-up", tok["st_fitup"]), use_container_width=True)
    g[1].altair_chart(_fab_chart(b, "Welding", tok["st_weld"]), use_container_width=True)
    with st.expander("Daily figures"):
        show_table(b["daily"], f"shop_fab_{p['id']}")


# Working days of issued fit-up at which the card on Overview turns red / amber.
_WO_LEFT_RED, _WO_LEFT_AMBER = 5, 10


def _wo_left(ready: float, need: float | None, no_wo: float, asof: date,
             rest: set[int], hol: set[date]) -> tuple[str, str, str]:
    """(level, headline, line under it). `need` is the fit-up dia-inch wanted per
    working day; None once no working day is left before the target date."""
    if no_wo < 0.005:
        return "done", "All remaining fit-up has a WO", f"{ready:,.2f} dia-inch ready to fit up"
    if ready < 0.005:
        return "hold", "No issued fit-up left", "Nothing the fitters can start on"
    if not need:
        return "hold", f"{ready:,.2f} dia-inch", "The target date has passed, so there is no daily rate"
    days = ready / need
    last, n = asof, 0
    while n < math.ceil(days - 1e-9):
        last += timedelta(days=1)
        n += _is_working(last, rest, hol)
    level = "hold" if days < _WO_LEFT_RED else "fitup" if days < _WO_LEFT_AMBER else "done"
    # whole days, rounded up like the date; the colour goes by the exact figure
    return (level, f"{n:,} working day{'' if n == 1 else 's'}",
            f"Lasts until {last:%d %b} at {need:,.1f} dia-inch a day")


def _overview_wo_left(ready: float, asof: date) -> None:
    """How long the issued work orders keep the fitters busy. Admin only, and only
    where Targets & plan has the dates that give the daily rate."""
    if st.session_state.get("permission", "") != "all":
        return
    p = next((x for x in _fab_load(db.get_settings()) if x["source"] == "tracking"), None)
    b = _fab_burndown(p, asof) if p else None
    if b is None or not b["fitup"]["left"]:
        return
    # `ready` is the WO fit-up balance on the same page; the rest of the open fit-up is
    # either in a work order that can't start yet, or in none at all
    x = _q(f"""SELECT
          coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')<>''),0) AS held,
          coalesce(sum(joint_size) FILTER (WHERE coalesce(trim(wo_no),'')=''),0)  AS no_wo
        FROM spools
        WHERE shop_field='S' AND NOT coalesce(fitup_date ~ '{_ISO}', false)
          AND NOT {_IS_STRAIGHT_SQL}
          AND NOT (lower(coalesce(status,''))='issued'
                   AND upper(trim(coalesce(workable,'')))='Y')""", ttl=30).iloc[0]
    held, no_wo = float(x["held"]), float(x["no_wo"])
    level, head, sub = _wo_left(
        ready, b["fitup"]["need"], no_wo, asof,
        {int(d) for d in str(p.get("rest") or "").split(",") if d},
        _parse_dates(p.get("holidays") or "")[0])
    flag = {"hold": "Issue new WO", "fitup": "Prepare new WO", "done": "Enough WO"}[level]
    cells = "".join(
        f'<div style="flex:1 1 150px"><div style="font-size:.95rem;color:var(--muted)">{lab}</div>'
        f'<div style="font-size:1.3rem;font-weight:600;color:var(--text)">{v:,.2f}</div></div>'
        for lab, v in (("Ready to fit up", ready), ("In a WO, not workable yet", held),
                       ("No WO yet", no_wo)))
    st.markdown(
        f'<div style="background:var(--panel);border:1px solid var(--line);'
        f'border-left:4px solid var(--st_{level});border-radius:8px;padding:.9rem 1.1rem;'
        f'margin:.2rem 0 1rem">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;'
        f'flex-wrap:wrap"><span style="font-size:1.25rem;font-weight:600;color:var(--ink)">WO left for fit-up'
        f'</span><span style="font-size:.9rem;font-weight:600;color:var(--text);'
        f'border:1px solid var(--st_{level});border-radius:8px;padding:2px 10px">{flag}</span></div>'
        f'<div style="font-size:1.9rem;font-weight:600;line-height:1.25;color:var(--ink);margin:.3rem 0 .1rem">{head}</div>'
        f'<div style="font-size:1rem;color:var(--muted)">{sub}</div>'
        f'<div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:.8rem;padding-top:.7rem;'
        f'border-top:1px solid var(--line)">{cells}</div></div>',
        unsafe_allow_html=True)


def _fab_daily(df: pd.DataFrame) -> tuple[dict, list[str]]:
    """Typed daily figures -> {date: [fit-up, welding]}, plus what's wrong."""
    out, bad = {}, []
    for r in df.to_dict("records"):
        d, f, w = r.get("Date"), r.get("Fit-up"), r.get("Welding")
        f, w = (0.0 if v is None or pd.isna(v) else float(v) for v in (f, w))
        if d is None or pd.isna(d):
            if f or w:
                bad.append("a row has dia-inch but no date")
            continue
        k = pd.to_datetime(d).date().isoformat()
        if k in out:
            bad.append(f"{k} is there twice")
        if f < 0 or w < 0:
            bad.append(f"{k} has a figure below zero")
        if f or w:
            out[k] = [f, w]
    return dict(sorted(out.items())), bad


def page_fab_plan() -> None:
    st.header("Shop fab plan")
    st.caption("Targets behind **Shop fab progress** on Overview, one line per project.")
    if msg := st.session_state.pop("_fab_msg", None):
        st.success(msg)
    cfg = db.get_settings()
    ps = _fab_load(cfg)
    if ps:
        rows = []
        for p in ps:
            b = _fab_burndown(p, _today())
            rows.append({"Project": p["name"], "Start": p["start"], "Target": p["target"],
                         "Actual from": "Typed" if p["source"] == "typed" else "Tracking",
                         "Total DI": b["total"] if b else None,
                         "Target / day": b["per_day"] if b else None,
                         "Fit-up done": b["fitup"]["done"] if b else None,
                         "Welding done": b["welding"]["done"] if b else None,
                         "On Overview": "No" if not p.get("show", True) else
                                        "Everyone" if p.get("client") else "Team only"})
        show_table(pd.DataFrame(rows), "shop_fab_plan")

    st.subheader("Add or change a project")
    by_id = {p["id"]: p for p in ps}
    pick = st.selectbox("Project", [*by_id, ""], key="fab_pick",
                        format_func=lambda i: by_id[i]["name"] if i else "＋ New project")
    cur = by_id.get(pick, {})
    # one project at most follows the tracking in this app; the others are typed
    tracked = next((p for p in ps if p["source"] == "tracking" and p["id"] != pick), None)
    # keyed per project, and per save, so every form opens on the saved values
    k = f"fab_{pick or 'new'}_{st.session_state.get('_fab_rev', 0)}_"
    c = st.columns(2)
    name = c[0].text_input("Project name", cur.get("name", ""), key=k + "name",
                           placeholder="NAEC-756 Wings")
    srcs = ["typed"] if tracked else ["tracking", "typed"]
    src = c[1].selectbox(
        "Actual from", srcs, key=k + "src",
        index=srcs.index(cur.get("source", srcs[0])),
        format_func=lambda v: "This app's tracking" if v == "tracking" else "Figures I type",
        help="This app's tracking: every shop joint in the app, updated by itself. Figures I "
             "type: for a project whose tracking isn't in the app yet.")
    base = cur or ({"start": cfg.get("plan_start"), "target": cfg.get("target_date")}
                   if src == "tracking" else {})
    c = st.columns(3)
    start = c[0].date_input("Start", date.fromisoformat(base["start"]) if base.get("start")
                            else _today(), key=k + src + "start", format="YYYY-MM-DD")
    target = c[1].date_input("Target completion",
                             date.fromisoformat(base["target"]) if base.get("target")
                             else _today() + timedelta(days=60),
                             key=k + src + "target", format="YYYY-MM-DD")
    rest = c[2].multiselect(
        "Weekly rest days", list(range(7)),
        [int(x) for x in str(cur.get("rest", cfg.get("rest", "6")) or "").split(",") if x],
        key=k + "rest", format_func=lambda i: _WD[i])
    total = None
    if src == "typed":
        total = st.number_input("Total dia-inch", min_value=0.0, step=1.0, format="%.2f",
                                value=float(cur.get("total") or 0), key=k + "total")
    hol_text = st.text_area(
        "Public holidays (one date per line, YYYY-MM-DD)",
        "\n".join(x for x in (cur.get("holidays", cfg.get("holidays")) or "").split(",") if x),
        key=k + "hol", height=120)
    show = st.checkbox("Show on Overview", value=cur.get("show", True), key=k + "show")
    client = st.checkbox("Also show it to view-only accounts, such as a client's",
                         value=bool(cur.get("client")), key=k + "client", disabled=not show)
    vo = db.query("SELECT username, permission FROM user_credentials ORDER BY username", ttl=0)
    vo = [u for u, x in zip(vo["username"], vo["permission"]) if _view_only(x)]
    st.caption(f"View-only accounts now: {', '.join(vo) or 'none'}")
    if src == "tracking":
        st.caption("These dates, rest days and holidays are the ones on **Targets & plan**: "
                   "changing them here changes them there, and in the reports.")
    c = st.columns([1, 1, 3])
    if c[0].button("Save", type="primary", key=k + "save"):
        hol_set, bad = _parse_dates(hol_text)
        name = name.strip()
        new = {"name": name, "source": src, "show": show, "client": client,
               "start": start.isoformat(), "target": target.isoformat(),
               "rest": ",".join(map(str, sorted(rest))),
               "holidays": ",".join(sorted(d.isoformat() for d in hol_set))}
        if src == "typed":
            new.update(total=total, daily=cur.get("daily") or {})
        err = None
        if not name:
            err = "Give the project a name."
        elif any(p["name"].lower() == name.lower() and p["id"] != pick for p in ps):
            err = "There is already a project with this name."
        elif bad:
            err = f"Not valid dates, fix and save again: {', '.join(bad)}"
        elif target <= start:
            err = "Target completion must be a date **after** the start."
        elif _wdays(start, target, set(rest), hol_set) <= 0:
            err = "There are no working days between the start and the target date."
        elif src == "typed" and not total:
            err = "Enter the total dia-inch."
        if err:
            st.error(err)
        else:
            if cur:
                new["id"] = pick
                ps[ps.index(cur)] = new
            else:
                n = max([int(i[1:]) for i in by_id if re.fullmatch(r"p\d+", i)] or [0]) + 1
                new["id"] = f"p{n}"
                ps.append(new)
            _fab_save(ps, "Save project", f"{name} · {start} → {target}",
                      {"plan_start": new["start"], "target_date": new["target"],
                       "rest": new["rest"], "holidays": new["holidays"]}
                      if src == "tracking" else None)
            if src == "tracking":       # that page's form keeps its own copy otherwise
                for x in ("tp_start", "tp_target", "tp_rest", "tp_hol"):
                    st.session_state.pop(x, None)
            st.session_state["_fab_rev"] = st.session_state.get("_fab_rev", 0) + 1
            st.session_state["_fab_msg"] = f"Saved {name}."
            st.rerun()
    if cur:
        sure = c[2].checkbox("Yes, remove this project from Shop fab progress", key=k + "sure")
        if c[1].button("Remove", key=k + "del", disabled=not sure):
            _fab_save([p for p in ps if p["id"] != pick], "Remove project", cur["name"])
            st.session_state.pop("fab_pick", None)
            st.session_state["_fab_msg"] = (f"Removed {cur['name']}. Tracking and "
                                            "Targets & plan are not changed.")
            st.rerun()

    # ---- typed daily output
    if cur.get("source") == "typed":
        st.subheader(f"Daily output: {cur['name']}")
        d0 = pd.DataFrame([{"Date": date.fromisoformat(d), "Fit-up": v[0], "Welding": v[1]}
                           for d, v in (cur.get("daily") or {}).items()],
                          columns=["Date", "Fit-up", "Welding"])
        d0 = d0.astype({"Fit-up": float, "Welding": float})
        d0["Date"] = pd.to_datetime(d0["Date"])
        ed = st.data_editor(
            d0, num_rows="dynamic", use_container_width=True, hide_index=True, key=k + "daily",
            column_config={
                "Date": st.column_config.DateColumn("Date", format="YYYY-MM-DD", required=True),
                "Fit-up": st.column_config.NumberColumn("Fit-up (dia-inch)", min_value=0.0),
                "Welding": st.column_config.NumberColumn("Welding (dia-inch)", min_value=0.0)})
        if st.button("Save daily output", type="primary", key=k + "daily_save"):
            daily, bad = _fab_daily(ed)
            if bad:
                st.error("Fix and save again: " + "; ".join(bad))
            else:
                cur["daily"] = daily
                _fab_save(ps, "Save daily output", f"{cur['name']} · {len(daily)} day(s)")
                st.session_state["_fab_rev"] = st.session_state.get("_fab_rev", 0) + 1
                st.session_state["_fab_msg"] = f"Saved {len(daily)} day(s) for {cur['name']}."
                st.rerun()


def page_targets() -> None:
    st.header("Targets & plan")
    perm = st.session_state.get("permission", "")
    can_edit = perm == "all" or "Targets" in perm or "Project Summary" in perm
    cfg = db.get_settings()

    lo_row = _q(
        f"SELECT min(substr(fitup_date,1,10)) lo FROM spools WHERE fitup_date ~ '{_ISO}'",
        ttl=300,
    ).iloc[0]
    d_start = pd.to_datetime(cfg.get("plan_start") or lo_row["lo"] or _today()).date()
    d_target = (pd.to_datetime(cfg["target_date"]).date()
                if cfg.get("target_date") else _today() + timedelta(days=60))
    d_scope = cfg.get("scope", "issued")
    _rr = cfg.get("rest")   # '' = deliberately no rest days; missing = default Sunday
    d_rest = [int(x) for x in _rr.split(",") if x] if _rr is not None else [6]
    d_hol_text = "\n".join(x for x in (cfg.get("holidays") or "").split(",") if x)

    # seed the form widgets from the saved plan the first time this browser
    # session opens the page; keyed widgets then keep their value on every
    # rerun / page switch (previously they reset and looked "unsaved").
    for _k, _v in {"tp_start": d_start, "tp_target": d_target, "tp_scope": d_scope,
                   "tp_rest": d_rest, "tp_hol": d_hol_text,
                   "tp_lag": _weld_lag(cfg, 1000)}.items():
        st.session_state.setdefault(_k, _v)

    with st.form("plan"):
        c = st.columns(4)
        plan_start = c[0].date_input("Plan start", key="tp_start", format="YYYY-MM-DD")
        target_date = c[1].date_input("Target completion", key="tp_target",
                                      format="YYYY-MM-DD")
        scope = c[2].selectbox(
            "Scope", ["issued", "all"], key="tp_scope",
            format_func=lambda v: "Issued work orders" if v == "issued" else "All shop",
        )
        rest = c[3].multiselect("Weekly rest days", options=list(range(7)),
                                key="tp_rest", format_func=lambda i: _WD[i])
        hol_text = st.text_area(
            "Public holidays (one date per line, YYYY-MM-DD)",
            key="tp_hol", height=120, placeholder="2026-01-01\n2026-05-01",
        )
        weld_lag = st.number_input(
            "Welding behind fit-up (working days)", min_value=0, max_value=60, step=1,
            key="tp_lag",
            help="Splits the plan line of the S-curve in two: fit-up finishes this many "
                 "working days before the target, welding starts this many days after the "
                 "plan start. 0 = one plan line. Target/day and delay figures don't change.")
        if st.form_submit_button("Save plan", type="primary", disabled=not can_edit):
            hol_set, bad = _parse_dates(hol_text)
            if bad:
                st.error(f"Not valid dates, fix and re-save: {', '.join(bad)}")
            elif target_date <= plan_start:
                st.error("Target completion must be a date **after** the plan start.")
            else:
                db.set_settings({
                    "plan_start": plan_start.isoformat(),
                    "target_date": target_date.isoformat(),
                    "scope": scope, "rest": ",".join(map(str, rest)),
                    "holidays": ",".join(sorted(d.isoformat() for d in hol_set)),
                    "weld_lag": int(weld_lag),
                })
                _log_edit("Targets & plan", "Save plan",
                          f"start {plan_start.isoformat()} · target {target_date.isoformat()} · "
                          f"scope {scope} · rest days {','.join(map(str, rest)) or 'none'} · "
                          f"{len(hol_set)} holiday(s) · welding {int(weld_lag)} day(s) behind")
                st.cache_data.clear()
                st.success("Plan saved.")
                st.rerun()

    st.caption(
        f"Saved plan: **{cfg.get('plan_start', '—')} → {cfg.get('target_date', '—')}** · "
        f"scope **{cfg.get('scope', '—')}** · "
        f"rest **{cfg.get('rest') or 'none'}** · "
        f"holidays **{cfg.get('holidays') or 'none'}**"
    )
    if not can_edit:
        st.caption("View only — needs the 'Targets & plan' grant (or 'all') to change the plan.")

    rest_s = set(rest)
    hol_s, _ = _parse_dates(hol_text)
    today = _today()
    scope_where = ("AND lower(coalesce(status,''))='issued' "
                   "AND upper(trim(coalesce(workable,'')))='Y'") if scope == "issued" else ""
    scope_di = float(_q(
        f"SELECT coalesce(sum(joint_size),0) v FROM spools WHERE shop_field='S' {scope_where}",
        ttl=60,
    ).iloc[0]["v"])

    def series(col: str) -> pd.DataFrame:
        return _q(
            f"""SELECT substr({col},1,10) AS dt, sum(joint_size) AS di
                FROM spools
                WHERE shop_field='S' AND {col} ~ '{_ISO}' {scope_where}
                GROUP BY 1 ORDER BY 1""",
            ttl=60,
        )

    total_wd = _wdays(plan_start, target_date, rest_s, hol_s)
    elapsed_wd = _wdays(plan_start, min(today, target_date), rest_s, hol_s)
    remain_wd = _wdays(today + timedelta(days=1), target_date, rest_s, hol_s)

    if total_wd <= 0:
        st.error(
            f"No working days between plan start (**{plan_start.isoformat()}**) and "
            f"target completion (**{target_date.isoformat()}**). "
            "The target must be after the plan start — fix the dates above (and check "
            "rest days / holidays), then **Save plan**."
        )
        return
    planned_per_day = scope_di / total_wd

    if target_date < today:
        st.warning(f"Target date {target_date.isoformat()} is in the past — "
                   "'required/day' figures are not meaningful.")
    hol_in_window = sum(1 for d in hol_s if plan_start <= d <= target_date)
    st.caption(f"Scope: **{scope_di:,.2f}** dia-inch · working days total **{total_wd}**, "
               f"elapsed **{elapsed_wd}**, remaining **{remain_wd}** "
               f"(weekly rest: {', '.join(_WD[i] for i in sorted(rest_s)) or 'none'}; "
               f"{hol_in_window} public holiday(s) in window)")

    rows, charts = [], {}
    for name, col in [("Fit-up", "fitup_date"), ("Welding", "welding_date")]:
        sdf = series(col)
        done = float(sdf["di"].sum())
        balance = max(scope_di - done, 0.0)
        planned_to_date = min(planned_per_day * elapsed_wd, scope_di)
        delay = planned_to_date - done
        required_now = balance / remain_wd if remain_wd > 0 else float("nan")
        achieved = done / elapsed_wd if elapsed_wd > 0 else 0.0
        if achieved > 0 and balance > 0:
            proj = _add_wdays(today, math.ceil(balance / achieved), rest_s, hol_s).isoformat()
        elif balance <= 0:
            proj = "done"
        else:
            proj = "—"
        rows.append({
            "Discipline": name,
            "Scope": round(scope_di, 2),
            "Done": round(done, 2),
            "Balance": round(balance, 2),
            "Target/day": round(planned_per_day, 2),
            "Required/day now": None if remain_wd == 0 else round(required_now, 2),
            "Achieved/day": round(achieved, 2),
            "Planned to date": round(planned_to_date, 2),
            "Delay qty": round(delay, 2),
            "Projected finish": proj,
            "Status": "BEHIND" if delay > 0.01 else "on track",
        })
        charts[name] = (sdf, planned_per_day)

    rep = pd.DataFrame(rows)
    _num = [c for c in rep.columns if pd.api.types.is_numeric_dtype(rep[c])]
    st.subheader("Plan vs actual")
    st.dataframe(
        rep.style.map(
            lambda v: "color:#f87171;font-weight:bold" if v == "BEHIND" else "color:#34d399",
            subset=["Status"],
        ),
        use_container_width=True, hide_index=True,
        column_config={c: st.column_config.NumberColumn(c, format="%.2f") for c in _num},
    )
    planned_today = float(rep["Planned to date"].iloc[0])   # same for both disciplines
    st.caption(f"Planned qty as of today ({today.isoformat()}) = "
               f"Target/day × elapsed working days = "
               f"{planned_per_day:,.2f} × {elapsed_wd} = **{planned_today:,.2f}** dia-inch")
    b = st.columns(3)
    b[0].metric("Planned qty as of today (dia-inch)", f"{planned_today:,.2f}", border=True)
    for i, r in rep.iterrows():
        b[i + 1].metric(f"{r['Discipline']} delay qty (dia-inch)",
                        f"{r['Delay qty']:,.2f}", r["Status"],
                        delta_color="inverse", border=True)

    # ---- recovery plan : hold the target date, find the catch-up rate ----
    st.subheader("Recovery plan — hold the target date")
    if not rep["Status"].eq("BEHIND").any():
        st.success(f"On or ahead of plan. Nothing to recover — target "
                   f"{target_date.isoformat()} is achievable at the current pace.")
    elif remain_wd <= 0:
        st.error("Target date has passed — no working days left to recover into. "
                 "Set a new target completion date.")
    else:
        crew = db.query(
            "SELECT total_welders, total_fitters FROM manpower_reports "
            "WHERE coalesce(trim(date),'')<>'' ORDER BY date DESC LIMIT 1", ttl=60,
        )
        cur = {"Fit-up": 0, "Welding": 0}
        if not crew.empty:
            cur["Fit-up"] = int(crew.iloc[0]["total_fitters"] or 0)
            cur["Welding"] = int(crew.iloc[0]["total_welders"] or 0)

        # average output per person per day, from manpower_reports (same basis
        # as the dashboard's "Avg fit-up / fitter" and "Avg welding / welder")
        ph = _q(
            f"""
            SELECT
              (SELECT avg(CASE WHEN mr.total_fitters>0 THEN fd.d/mr.total_fitters END)
                 FROM (SELECT substr(fitup_date,1,10) dt, sum(joint_size) d FROM spools
                       WHERE shop_field='S' AND fitup_date ~ '{_ISO}' GROUP BY 1) fd
                 JOIN manpower_reports mr ON fd.dt = mr.date
                 WHERE mr.total_fitters > 0)                       AS fit_per_head,
              (SELECT avg(CASE WHEN mr.total_welders>0 THEN wd.d/mr.total_welders END)
                 FROM (SELECT substr(welding_date,1,10) dt, sum(joint_size) d FROM spools
                       WHERE shop_field='S' AND welding_date ~ '{_ISO}' GROUP BY 1) wd
                 JOIN manpower_reports mr ON wd.dt = mr.date
                 WHERE mr.total_welders > 0)                       AS weld_per_head
            """,
            ttl=60,
        ).iloc[0]
        per_head_by = {
            "Fit-up": float(ph["fit_per_head"] or 0),
            "Welding": float(ph["weld_per_head"] or 0),
        }

        rec_rows, headline = [], []
        for r in rep.to_dict("records"):
            disc = r["Discipline"]
            bal = float(r["Balance"])
            rate = bal / remain_wd
            ach = float(r["Achieved/day"])
            uplift = rate / ach if ach > 0 else float("nan")
            crew_now = cur[disc]
            per_head = per_head_by[disc]           # dia-inch / person / day
            crew_need = math.ceil(rate / per_head) if per_head > 0 else None
            rec_rows.append({
                "Discipline": disc,
                "Balance": round(bal, 2),
                "Days left": remain_wd,
                "Recovery rate/day": round(rate, 2),
                "Current rate/day": round(ach, 2),
                "Uplift needed": None if ach == 0 else round(uplift, 2),
                "Dia-inch / person / day": round(per_head, 2) if per_head else None,
                "Crew now": crew_now or None,
                "Crew needed": crew_need,
                "Extra crew": (max(crew_need - crew_now, 0)
                               if (crew_need is not None and crew_now) else None),
            })
            if r["Status"] == "BEHIND":
                if crew_need is not None and crew_now:
                    extra = (f", ~{crew_need} {'fitters' if disc == 'Fit-up' else 'welders'}"
                             f" (+{max(crew_need - crew_now, 0)})")
                elif crew_need is not None:
                    extra = f", ~{crew_need} {'fitters' if disc == 'Fit-up' else 'welders'}"
                else:
                    extra = " (no manpower history — add daily counts to size the crew)"
                headline.append(f"**{disc}** → {rate:,.1f}/day "
                                f"({uplift:.1f}× current){extra}")
        st.markdown(f"To finish by **{target_date.isoformat()}** ({remain_wd} working "
                    f"days left): " + " &nbsp;·&nbsp; ".join(headline))
        rr = pd.DataFrame(rec_rows)
        st.dataframe(
            rr, use_container_width=True, hide_index=True,
            column_config={c: st.column_config.NumberColumn(c, format="%.2f")
                           for c in ("Balance", "Recovery rate/day", "Current rate/day",
                                     "Uplift needed", "Dia-inch / person / day")},
        )
        st.caption("Recovery rate = balance ÷ working days left. "
                   "Crew needed = recovery rate ÷ average dia-inch per person per day "
                   "(from `manpower_reports`, same basis as the dashboard's "
                   "*Avg fit-up / fitter* and *Avg welding / welder*).")

    end = max(target_date, today)
    idx = pd.date_range(plan_start, end, freq="D")
    for name, (sdf, ppd) in charts.items():
        with st.expander(f"{name}: planned vs actual vs recovery"):
            act = (sdf.assign(dt=pd.to_datetime(sdf["dt"])).set_index("dt")["di"]
                   .reindex(idx, fill_value=0).cumsum())
            planned = [scope_di * _plan_share(_wdays(plan_start, min(x.date(), target_date),
                                                     rest_s, hol_s), total_wd,
                                              _weld_lag({"weld_lag": weld_lag}, total_wd),
                                              name == "Welding")
                      for x in idx]
            frame = {"Planned": planned, "Actual": act.values}
            done_n = float(act.get(pd.Timestamp(today), act.iloc[-1] if len(act) else 0.0))
            bal_n = max(scope_di - done_n, 0.0)
            if remain_wd > 0 and bal_n > 0.5 and target_date >= today:
                rr_n = bal_n / remain_wd
                frame["Recovery"] = [
                    None if x.date() < today else
                    scope_di if x.date() > target_date else
                    min(done_n + rr_n * _wdays(today + timedelta(days=1), x.date(),
                                               rest_s, hol_s), scope_di)
                    for x in idx
                ]
            st.line_chart(pd.DataFrame(frame, index=idx))


_WO_TOTALS_SQL = """
SELECT
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S')                                   AS total_db,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S' AND lower(coalesce(status,''))='issued')      AS issued,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S' AND upper(trim(coalesce(workable,'')))='Y')   AS workable,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S' AND upper(trim(coalesce(workable,'')))='N')   AS non_workable,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S' AND lower(coalesce(status,''))='unissued')    AS unissued,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S' AND lower(coalesce(status,''))='hold')        AS hold,
  (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S' AND lower(coalesce(status,''))='os')          AS os
"""

# Dates count only when they're real ISO dates on or before today, the same
# test the Overview uses - so "cumulative" here equals Fit-up / Welding done
# there. Inspection is counted among joints that are actually done, so it
# reads "inspected X of Y" rather than a gap that is just the cumulative
# total whenever no inspection has been recorded.
_PROGRESS_SQL = f"""
WITH j AS (
    SELECT joint_size,
           substr(fitup_date,1,10)   AS fu,
           substr(welding_date,1,10) AS wd,
           coalesce(fitup_date ~ '{_ISO}'   AND substr(fitup_date,1,10)   <= :today, false) AS fu_done,
           coalesce(welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :today, false) AS wd_done,
           coalesce(fitup_inspection_date ~ '{_ISO}'
             AND substr(fitup_inspection_date,1,10) <= :today, false)                       AS fu_insp,
           coalesce(welding_inspection_date ~ '{_ISO}'
             AND substr(welding_inspection_date,1,10) <= :today, false)                     AS wd_insp
    FROM spools WHERE shop_field='S'
)
SELECT
  coalesce(sum(joint_size) FILTER (WHERE fu = :today),0)          AS today_fitup,
  coalesce(sum(joint_size) FILTER (WHERE wd = :today),0)          AS today_weld,
  coalesce(sum(joint_size) FILTER (WHERE fu_done),0)              AS cum_fitup,
  coalesce(sum(joint_size) FILTER (WHERE wd_done),0)              AS cum_weld,
  coalesce(sum(joint_size) FILTER (WHERE fu_done AND fu_insp),0)  AS fitup_insp,
  coalesce(sum(joint_size) FILTER (WHERE wd_done AND wd_insp),0)  AS weld_insp
FROM j
"""

# One row per issued, workable work order. Same scope and done-test as the
# Overview's `wo` CTE (ISO date on/before today, straight pipe counts as done),
# so the balances here equal the Overview's WO fit-up / welding balance -
# this page used to compute them three different ways in three places.
_WO_TABLE_SQL = f"""
WITH j AS (
    SELECT coalesce(nullif(trim(wo_no),''),'(blank)') AS wo,
           trim(iso_dwg_no) AS i, trim(line_no) AS l, trim(iso_run_no) AS r,
           trim(dwg_spool_no) AS sp,
           batch_no, area, material_group, joint_size,
           {_IS_STRAIGHT_SQL}                                                        AS straight,
           coalesce(fitup_date ~ '{_ISO}'   AND substr(fitup_date,1,10)   <= :today, false) AS fu,
           coalesce(welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :today, false) AS wd,
           coalesce(site_delivery_date ~ '{_ISO}'
             AND substr(site_delivery_date,1,10) <= :today, false)                  AS dl,
           greatest(CASE WHEN fitup_date ~ '{_ISO}' AND substr(fitup_date,1,10) <= :today
                         THEN substr(fitup_date,1,10) END,
                    CASE WHEN welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :today
                         THEN substr(welding_date,1,10) END)                        AS act
    FROM spools
    WHERE shop_field='S' AND lower(coalesce(status,''))='issued'
      AND upper(trim(coalesce(workable,'')))='Y'
),
s AS (   -- spool level: welded = every shop joint welded (straight pipe needs none)
    SELECT wo, bool_and(wd OR straight) AS welded, bool_or(dl) AS delivered
    FROM j GROUP BY wo, i, l, r, sp
),
w AS (
    SELECT wo, count(*) AS spools,
           count(*) FILTER (WHERE welded)    AS spools_welded,
           count(*) FILTER (WHERE delivered) AS spools_delivered
    FROM s GROUP BY wo
)
SELECT j.wo                                                         AS "WO No",
       string_agg(DISTINCT nullif(trim(batch_no),''), ', ')         AS "Batch",
       string_agg(DISTINCT nullif(trim(area),''), ', ')             AS "Area",
       string_agg(DISTINCT nullif(trim(material_group),''), ', ')   AS "Material Group",
       w.spools                                                     AS "Spools",
       w.spools_welded                                              AS "Spools welded",
       w.spools_delivered                                           AS "Delivered to site",
       round(coalesce(sum(joint_size),0),2)                         AS "Total Dia Inch",
       round(coalesce(sum(joint_size) FILTER (WHERE NOT (fu OR straight)),0),2) AS "Balance Fit-Up",
       round(coalesce(sum(joint_size) FILTER (WHERE NOT (wd OR straight)),0),2) AS "Balance Welding",
       max(act)                                                     AS "Last activity"
FROM j JOIN w USING (wo)
GROUP BY j.wo, w.spools, w.spools_welded, w.spools_delivered
ORDER BY "Balance Welding" DESC, "Balance Fit-Up" DESC, j.wo
"""

def _period_figures(s_: str, e_: str) -> pd.Series:
    """Key figures for one date range (inclusive). Shared by Weekly report
    and Monthly report so a fix to one applies to both."""
    return _q(
        f"""WITH sp AS (
              SELECT iso_dwg_no, line_no, iso_run_no, dwg_spool_no,
                     sum(joint_size) AS di,
                     bool_and(coalesce(welding_date ~ '{_ISO}', false))    AS welded,
                     max(CASE WHEN welding_date ~ '{_ISO}'
                              THEN substr(welding_date,1,10) END)          AS last_weld
                FROM spools WHERE shop_field='S'
               GROUP BY 1, 2, 3, 4
            )
            SELECT
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S'
                 AND fitup_date ~ '{_ISO}'
                 AND substr(fitup_date,1,10) BETWEEN :s AND :e)              AS fitup_di,
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S'
                 AND welding_date ~ '{_ISO}'
                 AND substr(welding_date,1,10) BETWEEN :s AND :e)            AS welding_di,
              (SELECT count(*) FROM sp WHERE welded AND last_weld BETWEEN :s AND :e)   AS spools_done,
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S'
                 AND site_delivery_date ~ '{_ISO}'
                 AND substr(site_delivery_date,1,10) BETWEEN :s AND :e)      AS site_di,
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S'
                 AND delivery_date ~ '{_ISO}'
                 AND substr(delivery_date,1,10) BETWEEN :s AND :e)           AS paint_di,
              (SELECT count(*) FROM spools WHERE shop_field='S' AND irn_date ~ '{_ISO}'
                 AND substr(irn_date,1,10) BETWEEN :s AND :e)                AS irn_joints,
              (SELECT coalesce(sum(total_fitters),0) FROM manpower_reports
                 WHERE date BETWEEN :s AND :e)                               AS fitter_days,
              (SELECT coalesce(sum(total_welders),0) FROM manpower_reports
                 WHERE date BETWEEN :s AND :e)                               AS welder_days
        """,
        {"s": s_, "e": e_}, ttl=30,
    ).iloc[0].astype(float)


def _project_to_date(e_: str) -> pd.Series:
    """Cumulative fit-up/welding vs the whole job, as at date e_ (inclusive).
    Shared by Weekly report and Monthly report."""
    return _q(
        f"""SELECT
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S')  AS total_di,
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S'
                 AND fitup_date ~ '{_ISO}' AND substr(fitup_date,1,10) <= :e)        AS fitup_di,
              (SELECT coalesce(sum(joint_size),0) FROM spools WHERE shop_field='S'
                 AND welding_date ~ '{_ISO}' AND substr(welding_date,1,10) <= :e)    AS welding_di
        """,
        {"e": e_}, ttl=60,
    ).iloc[0].astype(float)


def _period_group(s_: str, e_: str, dim: str, label_: str) -> pd.DataFrame:
    """Fit-up/welding dia-inch in one date range, grouped by a spool column
    (wo_no / batch_no / area). Shared by Weekly report and Monthly report."""
    g = _q(
        f"""SELECT {dim} AS grp,
                   coalesce(sum(CASE WHEN fitup_date ~ '{_ISO}'
                        AND substr(fitup_date,1,10) BETWEEN :s AND :e
                        THEN joint_size END), 0) AS fitup_di,
                   coalesce(sum(CASE WHEN welding_date ~ '{_ISO}'
                        AND substr(welding_date,1,10) BETWEEN :s AND :e
                        THEN joint_size END), 0) AS welding_di
              FROM spools WHERE shop_field='S' AND coalesce({dim},'')<>''
             GROUP BY {dim}
            HAVING coalesce(sum(CASE WHEN fitup_date ~ '{_ISO}'
                        AND substr(fitup_date,1,10) BETWEEN :s AND :e
                        THEN joint_size END), 0) > 0
                OR coalesce(sum(CASE WHEN welding_date ~ '{_ISO}'
                        AND substr(welding_date,1,10) BETWEEN :s AND :e
                        THEN joint_size END), 0) > 0
             ORDER BY grp""",
        {"s": s_, "e": e_}, ttl=30,
    )
    if g.empty:
        return g
    return g.rename(columns={"grp": label_, "fitup_di": "Fit-up (dia-inch)",
                             "welding_di": "Welding (dia-inch)"})


def _period_delta(now: float, before: float, dp: int = 2, *, vs: str = "last period") -> str | None:
    """st.metric delta vs the same figure in the previous period. Streamlit
    reads the sign off the string for the arrow/colour, so keep the +/-."""
    if not now and not before:
        return None                       # nothing either period - no arrow
    gap = now - before
    if abs(gap) < 10 ** -dp:
        return f"same as {vs}"
    pc = f" ({gap / before * 100:+,.0f}%)" if before else ""
    return f"{gap:+,.{dp}f}{pc} vs {vs}"


def _daily_di(s_: str, e_: str) -> pd.DataFrame:
    """Fit-up / welding dia-inch, fitters and welders, one row a day."""
    daily = _q(
        """SELECT d::date AS day,
                   coalesce((SELECT sum(joint_size) FROM spools
                             WHERE shop_field='S' AND substr(fitup_date,1,10)=d::date::text), 0)   AS fitup_di,
                   coalesce((SELECT sum(joint_size) FROM spools
                             WHERE shop_field='S' AND substr(welding_date,1,10)=d::date::text), 0) AS welding_di,
                   coalesce((SELECT total_fitters FROM manpower_reports WHERE date=d::date::text), 0) AS fitters,
                   coalesce((SELECT total_welders FROM manpower_reports WHERE date=d::date::text), 0) AS welders
              FROM generate_series(CAST(:s AS date), CAST(:e AS date), interval '1 day') d
             ORDER BY d""",
        {"s": s_, "e": e_}, ttl=30,
    )
    daily["day"] = pd.to_datetime(daily["day"])
    for c_ in ("fitup_di", "welding_di", "fitters", "welders"):
        daily[c_] = daily[c_].astype(float)
    return daily


def _daily_breakdown_chart(s_: str, e_: str, *, rotate: bool = False) -> pd.DataFrame:
    """The 'Daily fit-up vs welding' bar chart + returns the underlying daily
    DataFrame (for the on-screen table and Excel export). Shared by Weekly
    report and Monthly report."""
    daily = _daily_di(s_, e_)

    # xOffset needs a discrete axis to band the two bars per day against - on
    # a continuous temporal one (day:T) Vega-Lite's automatic tick placement
    # doesn't line up with the offset bands, and at typical chart widths it
    # draws two ticks per day ("Mon 21  Mon 21  Tue 22  Tue 22 ..."). Ordinal,
    # with an explicit sort so Fri doesn't alphabetise before Mon.
    melt = daily.melt(id_vars="day", value_vars=["fitup_di", "welding_di"],
                      var_name="metric", value_name="di")
    melt["metric"] = melt["metric"].map({"fitup_di": "Fit-up", "welding_di": "Welding"})
    melt["day_label"] = melt["day"].dt.strftime("%a %d")
    day_order = daily["day"].dt.strftime("%a %d").tolist()
    x_axis = alt.Axis(labelAngle=-60) if rotate else alt.Axis()
    chart = alt.Chart(melt).mark_bar().encode(
        x=alt.X("day_label:O", title=None, sort=day_order, axis=x_axis),
        y=alt.Y("di:Q", title="Dia-inch"),
        xOffset="metric:N",
        color=alt.Color("metric:N", title=None,
                        scale=alt.Scale(domain=["Fit-up", "Welding"],
                                        range=["#5ea0ff", "#22c55e"])),
        tooltip=[alt.Tooltip("day:T", title="Day", format="%a %d %b"),
                 "metric:N", alt.Tooltip("di:Q", format=",.2f")],
    ).properties(height=260, title="Daily fit-up vs welding")
    st.altair_chart(dark_alt(chart), use_container_width=True)
    return daily


def _plan_cfg() -> dict:
    """Rest days, holidays and the per-day planned dia-inch from Targets &
    plan (per_day is None when no plan is set). Same parsing the Weekly /
    Monthly plan-vs-actual uses."""
    cfg = db.get_settings()
    _rr = cfg.get("rest")
    rest_s = set(int(x) for x in _rr.split(",") if x) if _rr is not None else {6}
    hol_s, _ = _parse_dates(cfg.get("holidays") or "")
    out = {"rest": rest_s, "holidays": hol_s, "per_day": None}
    if cfg.get("plan_start") and cfg.get("target_date"):
        out["start"] = pd.to_datetime(cfg["plan_start"]).date()
        out["target"] = pd.to_datetime(cfg["target_date"]).date()
        scope_where = ("AND lower(coalesce(status,''))='issued' "
                       "AND upper(trim(coalesce(workable,'')))='Y'"
                       if cfg.get("scope", "issued") == "issued" else "")
        scope_di = float(_q(
            f"SELECT coalesce(sum(joint_size),0) v FROM spools WHERE shop_field='S' {scope_where}",
            ttl=60).iloc[0]["v"])
        total_wd = _wdays(out["start"], out["target"], rest_s, hol_s)
        if total_wd > 0:
            out["per_day"] = scope_di / total_wd
    return out


def _daily_panel(name: str, stage: str, di: float, joints: int, tgt: float | None, prev: float,
                 prev_lbl: str, who: str, crew: int, prev_crew: int, live: bool) -> str:
    """The Fit-up / Welding panel of one day. `live` = the day isn't over yet."""
    pill, pill_stage, bar = "", "scope", ""
    if tgt:
        gap = di - tgt
        pill, pill_stage = (("Target met", "done") if abs(gap) < 0.005 else
                            (f"{gap:,.2f} above target", "done") if gap > 0 else
                            (f"{-gap:,.2f} {'to go today' if live else 'below target'}",
                             "scope" if live else "hold"))
        pc = di / tgt * 100
        bar = ('<div style="height:12px;background:var(--line);border-radius:6px;overflow:hidden;'
               f'margin:.6rem 0 .35rem"><div style="width:{min(pc, 100):.1f}%;height:12px;'
               f'background:var(--st_{stage})"></div></div>'
               f'<div style="font-size:.85rem;color:var(--muted)">{pc:.0f}% of the day\'s target '
               f'({tgt:,.2f} dia-inch)</div>')
    rate = lambda d, n: f"{d / n:,.2f}" if n else "—"
    cells = (_ov_cell("Previous working day", f"{prev:,.2f}", prev_lbl)
             + _ov_cell(f"{who}s", f"{crew:,}" if crew else "—",
                        "" if crew else "none in Manpower")
             + _ov_cell(f"Per {who.lower()}", rate(di, crew),
                        f"{rate(prev, prev_crew)} on {prev_lbl}" if prev_crew else "dia-inch"))
    return _ov_card(stage, name, pill, pill_stage,
                    _ov_big(f"{di:,.2f}", f"dia-inch · {joints:,} joint{'' if joints == 1 else 's'}")
                    + bar, cells)


def _daily_trend(day: date, plan: dict) -> None:
    """Fit-up and welding of the last seven working days, up to `day`, with the
    target a day. A rest day shows only if there was work on it."""
    d = _daily_di((day - timedelta(days=20)).isoformat(), day.isoformat())
    on = d["day"].map(lambda x: _is_working(x.date(), plan["rest"], plan["holidays"]))
    d = d[on | (d["fitup_di"] + d["welding_di"] > 0) | (d["day"].dt.date == day)].tail(7)
    m = d.melt(id_vars="day", value_vars=["fitup_di", "welding_di"], var_name="k", value_name="di")
    m["k"] = m["k"].map({"fitup_di": "Fit-up", "welding_di": "Welding"})
    m["lab"] = m["day"].dt.strftime("%a %d %b")
    tok = _TOK_DARK if is_dark() else _TOK_LIGHT
    ch = alt.Chart(m).mark_bar(cornerRadiusEnd=3).encode(
        x=alt.X("lab:O", title=None, sort=d["day"].dt.strftime("%a %d %b").tolist(),
                axis=alt.Axis(labelAngle=0, labelOverlap=False, labelLimit=60,
                              labelExpr="split(datum.label, ' ', 2)")),
        y=alt.Y("di:Q", title="Dia-inch"), xOffset="k:N",
        color=alt.Color("k:N", title=None, legend=alt.Legend(orient="top"), scale=alt.Scale(
            domain=["Fit-up", "Welding"], range=[tok["st_fitup"], tok["st_weld"]])),
        tooltip=[alt.Tooltip("lab:N", title="Day"), alt.Tooltip("k:N", title="Activity"),
                 alt.Tooltip("di:Q", title="Dia-inch", format=",.2f")])
    if plan["per_day"]:
        ch = ch + alt.Chart(pd.DataFrame({"t": [plan["per_day"]]})).mark_rule(
            strokeDash=[6, 4], strokeWidth=2, color=tok["muted"]).encode(
            y="t:Q", tooltip=[alt.Tooltip("t:Q", title="Target a day", format=",.2f")])
    st.subheader("Last 7 working days")
    st.altair_chart(dark_alt(ch.properties(height=230)), use_container_width=True)
    if plan["per_day"]:
        st.caption(f"Dashed line = target a day, {plan['per_day']:,.2f} dia-inch each for "
                   "fit-up and welding.")


def page_daily() -> None:
    st.header("Daily report")
    _ensure_daily_concerns(db._conn_name())
    _ensure_qr_schema(db._conn_name())       # fitup_by / welding_by / welder_no

    today = _today()
    plan = _plan_cfg()
    admin = st.session_state.get("permission", "") == "all"
    c = st.columns([1, 1.2, 1.8, 1.2], vertical_alignment="center")
    quick = c[0].selectbox("Day", ["Today", "Yesterday", "Custom"],
                           label_visibility="collapsed")
    if quick == "Today":
        day = today
    elif quick == "Yesterday":
        day = today - timedelta(days=1)
    else:
        day = c[1].date_input("Day", value=today, max_value=today,
                              format="DD/MM/YYYY", label_visibility="collapsed")
    s = day.isoformat()
    label = f"{day:%A, %d %b %Y}"
    c[2].markdown(f"### {label}")
    working = _is_working(day, plan["rest"], plan["holidays"])
    # one line on how to read the day; also printed on the Excel
    note = " ".join(x for x in (
        "" if working else "Rest day or holiday, so any work shown is overtime.",
        "The day isn't over yet, so figures are as of now." if day == today else "") if x)
    if note:
        st.caption(note)

    # compare with the previous WORKING day: against plain "yesterday", every
    # Monday would be measured against an empty Sunday
    prev = day - timedelta(days=1)
    for _ in range(14):
        if _is_working(prev, plan["rest"], plan["holidays"]):
            break
        prev -= timedelta(days=1)
    kf = _period_figures(s, s)
    pf = _period_figures(prev.isoformat(), prev.isoformat())

    # ---- the joints behind the figures
    jdf = _q(
        """SELECT substr(fitup_date,1,10) = :d AS is_fu,
                  substr(welding_date,1,10) = :d AS is_wd,
                  coalesce(wo_no,'') AS wo, coalesce(iso_dwg_no,'') AS iso,
                  coalesce(iso_run_no,'') AS page, coalesce(dwg_spool_no,'') AS spool,
                  coalesce(joint_no,'') AS joint, coalesce(joint_size,0) AS size,
                  coalesce(fitup_by,'') AS fitup_by, coalesce(welding_by,'') AS welding_by,
                  coalesce(welder_no,'') AS welder_no
             FROM spools
            WHERE shop_field='S'
              AND (substr(fitup_date,1,10) = :d OR substr(welding_date,1,10) = :d)
            ORDER BY wo, iso, page, spool, joint""",
        {"d": s}, ttl=30)
    rows = []
    for r in jdf.itertuples(index=False):
        base = {"WO no": r.wo.removesuffix(".0"),      # an Excel import stores 1 as 1.0
                "ISO DWG NO": r.iso, "Page": r.page, "Spool": r.spool,
                "Joint": r.joint, "Size (dia-inch)": float(r.size)}
        if r.is_fu:
            rows.append({"Activity": "Fit-up", **base, "By": r.fitup_by, "Welder no": ""})
        if r.is_wd:
            rows.append({"Activity": "Welding", **base, "By": r.welding_by,
                         "Welder no": r.welder_no})
    worked = pd.DataFrame(rows, columns=["Activity", "WO no", "ISO DWG NO", "Page", "Spool",
                                         "Joint", "Size (dia-inch)", "By", "Welder no"])
    n_fu = int((worked["Activity"] == "Fit-up").sum())
    n_wd = int((worked["Activity"] == "Welding").sum())

    # ---- fit-up and welding, against the plan's target for the day
    planned = plan["per_day"] and plan["start"] <= day <= plan["target"] and working
    tgt = plan["per_day"] if planned else None
    acts = (("Fit-up", "fitup", "fitup_di", n_fu, "Fitter", "fitter_days"),
            ("Welding", "weld", "welding_di", n_wd, "Welder", "welder_days"))
    for c_, (name, stage, di, n, who, crew) in zip(st.columns(2), acts):
        c_.markdown(_daily_panel(name, stage, kf[di], n, tgt, pf[di], f"{prev:%a %d %b}", who,
                                 int(kf[crew]), int(pf[crew]), day == today),
                    unsafe_allow_html=True)
    if working and not planned:
        st.caption("No plan covers this day. Set one on **Targets & plan** to see the target.")

    # ---- the rest of the day's output, in one row
    other = [("Spools completed", kf["spools_done"], pf["spools_done"], "#,##0", "weld"),
             ("IRN (joints)", kf["irn_joints"], pf["irn_joints"], "#,##0", "irn"),
             ("To painting (dia-inch)", kf["paint_di"], pf["paint_di"], "#,##0.00", "paint"),
             ("To site (dia-inch)", kf["site_di"], pf["site_di"], "#,##0.00", "done")]
    num = lambda v, f: f"{v:,.2f}" if f.endswith(".00") else f"{v:,.0f}"
    st.markdown('<div class="tp-flow">' + "".join(
        f'<div style="background:var(--panel);border:1px solid var(--line);'
        f'border-left:4px solid var(--st_{st_});border-radius:10px;padding:.6rem .9rem">'
        f'<div style="font-size:.88rem;color:var(--muted)">{a}</div>'
        f'<div style="font-size:1.4rem;font-weight:600;color:var(--ink)">{num(v, f)}</div>'
        f'<div style="font-size:.8rem;color:var(--muted)">{num(w, f)} on {prev:%a %d %b}</div></div>'
        for a, v, w, f, st_ in other) + "</div>", unsafe_allow_html=True)

    # ---- areas of concern
    st.subheader("Areas of concern")
    concern_df = db.query(
        """SELECT date AS "Date", category AS "Category", note AS "Concern",
                  coalesce(raised_by,'') AS "Raised by"
             FROM daily_concerns WHERE date = :d ORDER BY category""",
        {"d": s}, ttl=30)
    if concern_df.empty:
        st.caption("No concerns logged for this day. They're logged on **Daily concerns**.")
    else:
        st.dataframe(concern_df.drop(columns=["Date"]), use_container_width=True, hide_index=True)

    _daily_trend(day, plan)

    # ---- project to date at the end of the day
    ptd = _project_to_date(s)
    tot = float(ptd["total_di"])
    todate = [("Fit-up", "fitup", float(ptd["fitup_di"])), ("Welding", "weld", float(ptd["welding_di"]))]
    st.subheader("Project to date")
    body = "".join(
        f'<div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;'
        f'margin-top:.6rem;color:var(--ink)"><b>{a} {_pct(v, tot):.1f}%</b>'
        f'<span style="color:var(--muted)">{v:,.2f} of {tot:,.2f} dia-inch</span></div>'
        f'<div style="height:10px;background:var(--line);border-radius:6px;margin:.25rem 0">'
        f'<div style="width:{_pct(v, tot):.1f}%;height:10px;border-radius:6px;'
        f'background:var(--st_{k})"></div></div>' for a, k, v in todate)
    cells = "".join(_ov_cell(f"Balance {a.lower()}", f"{tot - v:,.2f}", "dia-inch") for a, _, v in todate)
    sched = _overview_schedule(day)
    if sched:
        cells += _ov_cell("Target date", f"{sched['target']:%d %b %Y}",
                          f"{sched['remain_wd']} working days left")
        if admin:                            # a projection is for admins only, as on Overview
            w = sched["welding"]["proj"]
            cells += _ov_cell("Projected welding finish", "Done" if w == "done" else
                              f"{w:%d %b %Y}" if w else "—", "at the average so far")
    st.markdown(_ov_card("scope", "Shop dia-inch", "", "scope", body, cells), unsafe_allow_html=True)

    # ---- the details: joints, then the same work by group
    groups = {"By work order": _period_group(s, s, "wo_no", "WO no"),
              "By batch": _period_group(s, s, "batch_no", "Batch no"),
              "By area": _period_group(s, s, "area", "Area"),
              "By line no": _period_group(s, s, "line_no", "Line no")}
    if not groups["By work order"].empty:
        groups["By work order"] = groups["By work order"].assign(
            **{"WO no": lambda x: x["WO no"].astype(str).str.removesuffix(".0")})
    st.subheader("Details")
    tabs = st.tabs([f"Fit-up joints ({n_fu})", f"Welding joints ({n_wd})", *groups])
    for tab, act in zip(tabs, ("Fit-up", "Welding")):
        with tab:
            part = worked[worked["Activity"] == act].drop(columns=["Activity"])
            if act == "Fit-up":
                part = part.drop(columns=["Welder no"])
            if part.empty:
                st.caption(f"No {act.lower()} recorded on this day.")
            else:
                show_table(part, f"daily_{act.lower()}", money=("Size (dia-inch)",))
    for tab, df_g in zip(tabs[2:], groups.values()):
        with tab:
            if df_g.empty:
                st.caption("No activity on this day.")
            else:
                st.dataframe(df_g, use_container_width=True, hide_index=True,
                             column_config=num2_cfg(df_g))

    name_ = next((p["name"] for p in _fab_load(db.get_settings()) if p["source"] == "tracking"), "")
    c[3].download_button(
        "⬇ Excel (A4)",
        data=daily_report.build(
            label, name_, note, f"{day:%a %d %b}", f"{prev:%a %d %b}",
            [{"name": name, "di": float(kf[di]), "joints": n, "target": round(tgt, 2) if tgt else None,
              "crew": int(kf[crew]), "who": who.lower()} for name, _, di, n, who, crew in acts],
            [(a, v, w, f) for a, v, w, f, _ in other], [(a, v, tot) for a, _, v in todate],
            groups, worked, concern_df),
        file_name=f"daily_report_{s}_{reports.stamp()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary", use_container_width=True,
        help="First sheet prints on one A4 page. The joints are on the sheets after it.",
    )


def page_weekly() -> None:
    st.header("🗓️ Weekly report")
    _ensure_daily_concerns(db._conn_name())

    cfg = db.get_settings()
    today = _today()
    this_mon = today - timedelta(days=today.weekday())

    c = st.columns([1, 1.4, 2])
    quick = c[0].selectbox("Week", ["This week", "Last week", "Custom"],
                           label_visibility="collapsed")
    if quick == "This week":
        wk_start = this_mon
    elif quick == "Last week":
        wk_start = this_mon - timedelta(days=7)
    else:
        wk_start = c[1].date_input("Any day in the week", value=this_mon,
                                   format="DD/MM/YYYY", label_visibility="collapsed")
    wk_start = wk_start - timedelta(days=wk_start.weekday())      # snap to Monday
    wk_end = wk_start + timedelta(days=6)
    s, e = wk_start.isoformat(), wk_end.isoformat()
    label = f"{wk_start:%d %b} – {wk_end:%d %b %Y}"
    c[2].markdown(f"### {label}")
    if wk_end > today:
        st.caption("This week isn't finished yet — figures are partial, as of today.")

    kf = _period_figures(s, e)
    prev_start = wk_start - timedelta(days=7)
    pf = _period_figures(prev_start.isoformat(), (prev_start + timedelta(days=6)).isoformat())
    partial = wk_end > today
    _d = lambda now, before, dp=2: _period_delta(now, before, dp, vs="last week")

    st.subheader("Key figures")
    st.caption(f"Arrows compare with the previous week "
               f"({prev_start:%d %b} – {prev_start + timedelta(days=6):%d %b})."
               + ("  This week is still running, so it's being compared against a "
                  "full week." if partial else ""))
    a = st.columns(4)
    a[0].metric("Fit-up (dia-inch)", f"{kf['fitup_di']:,.2f}",
                _d(kf["fitup_di"], pf["fitup_di"]), border=True)
    a[1].metric("Welding (dia-inch)", f"{kf['welding_di']:,.2f}",
                _d(kf["welding_di"], pf["welding_di"]), border=True)
    a[2].metric("Spools completed", f"{int(kf['spools_done']):,}",
                _d(kf["spools_done"], pf["spools_done"], 0), border=True)
    a[3].metric("IRN'd (joints)", f"{int(kf['irn_joints']):,}",
                _d(kf["irn_joints"], pf["irn_joints"], 0), border=True)
    b = st.columns(4)
    b[0].metric("Delivered to painting (dia-inch)", f"{kf['paint_di']:,.2f}",
                _d(kf["paint_di"], pf["paint_di"]), border=True)
    b[1].metric("Delivered to site (dia-inch)", f"{kf['site_di']:,.2f}",
                _d(kf["site_di"], pf["site_di"]), border=True)
    b[2].metric("Fitter man-days", f"{int(kf['fitter_days']):,}",
                _d(kf["fitter_days"], pf["fitter_days"], 0), border=True)
    b[3].metric("Welder man-days", f"{int(kf['welder_days']):,}",
                _d(kf["welder_days"], pf["welder_days"], 0), border=True)

    st.subheader("Productivity")
    _rate = lambda di, days: (di / days) if days else None
    f_now, f_prev = _rate(kf["fitup_di"], kf["fitter_days"]), _rate(pf["fitup_di"], pf["fitter_days"])
    w_now, w_prev = _rate(kf["welding_di"], kf["welder_days"]), _rate(pf["welding_di"], pf["welder_days"])
    p = st.columns(2)
    p[0].metric("Dia-inch / fitter / day", f"{f_now:.2f}" if f_now is not None else "—",
                _d(f_now, f_prev) if (f_now is not None and f_prev is not None) else None,
                border=True)
    p[1].metric("Dia-inch / welder / day", f"{w_now:.2f}" if w_now is not None else "—",
                _d(w_now, w_prev) if (w_now is not None and w_prev is not None) else None,
                border=True)

    # ---- project to date, as at the end of this week ----------------------
    ptd = _project_to_date(e)
    tot_di = float(ptd["total_di"])
    st.subheader("Project to date")
    st.caption(f"Cumulative as at {wk_end:%d %b %Y} — the week above in context of "
               "the whole job (shop dia-inch).")
    q_ = st.columns(4)
    q_[0].metric("Cumulative fit-up", f"{ptd['fitup_di']:,.2f}",
                 f"{ptd['fitup_di'] / tot_di * 100:.1f}% of project" if tot_di else None,
                 delta_color="off", border=True)
    q_[1].metric("Cumulative welding", f"{ptd['welding_di']:,.2f}",
                 f"{ptd['welding_di'] / tot_di * 100:.1f}% of project" if tot_di else None,
                 delta_color="off", border=True)
    q_[2].metric("Balance welding", f"{tot_di - ptd['welding_di']:,.2f}",
                 delta_color="off", border=True,
                 help="Total shop dia-inch still to weld at the end of this week.")
    # A part-finished week makes a nonsense of this - mid-week it reads far too
    # pessimistic, and "This week" is the default view - so while the week is
    # still running the pace comes from the last full week instead.
    rate_di = pf["welding_di"] if partial else kf["welding_di"]
    rate_src = "last full week" if partial else "this week"
    q_[3].metric(f"Weeks left at {rate_src}'s rate",
                 f"{(tot_di - ptd['welding_di']) / rate_di:,.1f}" if rate_di else "—",
                 delta_color="off", border=True,
                 help=f"Balance welding divided by {rate_src}'s welding — how many more "
                      "weeks the remaining work would take at that pace.")

    # ---- plan vs actual for the week, using the Targets & plan settings ----
    plan_row = None
    if cfg.get("plan_start") and cfg.get("target_date"):
        plan_start = pd.to_datetime(cfg["plan_start"]).date()
        target_date = pd.to_datetime(cfg["target_date"]).date()
        scope = cfg.get("scope", "issued")
        _rr = cfg.get("rest")
        rest_s = set(int(x) for x in _rr.split(",") if x) if _rr is not None else {6}
        hol_s, _ = _parse_dates(cfg.get("holidays") or "")
        scope_where = ("AND lower(coalesce(status,''))='issued' "
                       "AND upper(trim(coalesce(workable,'')))='Y'") if scope == "issued" else ""
        scope_di = float(_q(
            f"SELECT coalesce(sum(joint_size),0) v FROM spools WHERE shop_field='S' {scope_where}",
            ttl=60,
        ).iloc[0]["v"])
        total_wd = _wdays(plan_start, target_date, rest_s, hol_s)
        if total_wd > 0 and wk_start <= target_date and wk_end >= plan_start:
            planned_per_day = scope_di / total_wd
            week_wd = _wdays(max(wk_start, plan_start), min(wk_end, target_date), rest_s, hol_s)
            planned_week_di = planned_per_day * week_wd
            # one plan curve, but both trades are measured against it - fit-up
            # has to keep pace too, and reporting only welding hid a fit-up
            # shortfall until it showed up as a welding one a week later.
            plan_row = pd.DataFrame([
                {"Metric": m,
                 "Working days this week": week_wd,
                 "Planned (dia-inch)": round(planned_week_di, 2),
                 "Actual (dia-inch)": round(actual, 2),
                 "Delta": round(actual - planned_week_di, 2),
                 "Status": ("BEHIND" if actual - planned_week_di < -0.01
                            else "on / ahead of plan")}
                for m, actual in (("Fit-up", kf["fitup_di"]),
                                  ("Welding", kf["welding_di"]))
            ])
    st.subheader("Plan vs actual")
    if plan_row is not None:
        st.dataframe(
            plan_row.style.map(
                lambda v: "color:#f87171;font-weight:bold" if v == "BEHIND" else "color:#34d399",
                subset=["Status"],
            ),
            use_container_width=True, hide_index=True,
            column_config=num2_cfg(plan_row),   # else the dia-inch read 2846.670000
        )
    else:
        st.info("No plan covers this week — set one on **Targets & plan**.")

    # ---- daily breakdown --------------------------------------------------
    st.subheader("Daily breakdown")
    daily = _daily_breakdown_chart(s, e)

    dv = daily.copy()
    dv["Day"] = dv["day"].dt.strftime("%a %d %b")
    dv = dv[["Day", "fitup_di", "welding_di", "fitters", "welders"]].rename(columns={
        "fitup_di": "Fit-up (dia-inch)", "welding_di": "Welding (dia-inch)",
        "fitters": "Fitters", "welders": "Welders",
    })
    show_table(dv, "weekly_daily")

    # ---- by work order / batch / area -------------------------------------
    st.subheader("Activity this week — by group")
    wo_df = _period_group(s, e, "wo_no", "WO no")
    batch_df = _period_group(s, e, "batch_no", "Batch no")
    area_df = _period_group(s, e, "area", "Area")
    line_df = _period_group(s, e, "line_no", "Line no")
    t1, t2, t3, t4 = st.tabs(["By work order", "By batch", "By area", "By line no"])
    for tab, df_g in ((t1, wo_df), (t2, batch_df), (t3, area_df), (t4, line_df)):
        with tab:
            if df_g.empty:
                st.caption("No activity this week.")
            else:
                st.dataframe(df_g, use_container_width=True, hide_index=True,
                            column_config=num2_cfg(df_g))

    # ---- areas of concern this week ---------------------------------------
    st.subheader("Areas of concern this week")
    concern_df = db.query(
        """SELECT date AS "Date", category AS "Category", note AS "Concern",
                  coalesce(raised_by,'') AS "Raised by"
             FROM daily_concerns WHERE date BETWEEN :s AND :e
            ORDER BY date, category""",
        {"s": s, "e": e}, ttl=30,
    )
    if concern_df.empty:
        st.caption("No concerns logged this week.")
    else:
        st.dataframe(concern_df, use_container_width=True, hide_index=True)
        by_cat = (concern_df["Category"].value_counts()
                  .rename_axis("Category").reset_index(name="Count"))
        st.caption("By category: " + ", ".join(
            f"{r['Category']} ({r['Count']})" for _, r in by_cat.iterrows()))

    st.divider()
    _vs = lambda now, before, dp=2: f"{now - before:+,.{dp}f}"
    key_rows = [
        ("Week", label),
        ("Compared with", f"{prev_start:%d %b} – {prev_start + timedelta(days=6):%d %b %Y}"),
        ("Fit-up (dia-inch)", f"{kf['fitup_di']:,.2f}"),
        ("  vs last week", _vs(kf["fitup_di"], pf["fitup_di"])),
        ("Welding (dia-inch)", f"{kf['welding_di']:,.2f}"),
        ("  vs last week", _vs(kf["welding_di"], pf["welding_di"])),
        ("Spools completed", f"{int(kf['spools_done']):,}"),
        ("  vs last week", _vs(kf["spools_done"], pf["spools_done"], 0)),
        ("IRN'd (joints)", f"{int(kf['irn_joints']):,}"),
        ("Delivered to painting (dia-inch)", f"{kf['paint_di']:,.2f}"),
        ("Delivered to site (dia-inch)", f"{kf['site_di']:,.2f}"),
        ("Fitter man-days", f"{int(kf['fitter_days']):,}"),
        ("Welder man-days", f"{int(kf['welder_days']):,}"),
        ("Concerns logged", f"{len(concern_df):,}"),
        ("Cumulative fit-up (dia-inch)", f"{ptd['fitup_di']:,.2f}"),
        ("Cumulative welding (dia-inch)", f"{ptd['welding_di']:,.2f}"),
        ("Project complete (welding)",
         f"{ptd['welding_di'] / tot_di * 100:.1f}%" if tot_di else "—"),
        ("Balance welding (dia-inch)", f"{tot_di - ptd['welding_di']:,.2f}"),
    ]
    if plan_row is not None:
        for _, r0 in plan_row.iterrows():
            key_rows += [
                (f"{r0['Metric']} planned this week (dia-inch)",
                 f"{r0['Planned (dia-inch)']:,.2f}"),
                (f"{r0['Metric']} vs plan (delta)", f"{r0['Delta']:,.2f}"),
                (f"{r0['Metric']} status", str(r0["Status"])),
            ]
    st.download_button(
        "⬇ Weekly report (.xlsx)",
        data=reports.build_weekly_report_xlsx(label, key_rows, dv, wo_df, batch_df, area_df,
                                              concern_df, line=line_df),
        file_name=f"weekly_report_{wk_start.isoformat()}_{reports.stamp()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )


def page_monthly() -> None:
    st.header("📅 Monthly report")
    _ensure_daily_concerns(db._conn_name())

    cfg = db.get_settings()
    today = _today()
    this_mo = today.replace(day=1)

    def _month_end(mo_start: date) -> date:
        nxt = (date(mo_start.year + 1, 1, 1) if mo_start.month == 12
               else date(mo_start.year, mo_start.month + 1, 1))
        return nxt - timedelta(days=1)

    c = st.columns([1, 1.4, 2])
    quick = c[0].selectbox("Month", ["This month", "Last month", "Custom"],
                           label_visibility="collapsed")
    if quick == "This month":
        mo_start = this_mo
    elif quick == "Last month":
        mo_start = (this_mo - timedelta(days=1)).replace(day=1)
    else:
        picked = c[1].date_input("Any day in the month", value=this_mo,
                                 format="DD/MM/YYYY", label_visibility="collapsed")
        mo_start = picked.replace(day=1)
    mo_end = _month_end(mo_start)
    s, e = mo_start.isoformat(), mo_end.isoformat()
    label = f"{mo_start:%B %Y}"
    c[2].markdown(f"### {label}")
    if mo_end > today:
        st.caption("This month isn't finished yet — figures are partial, as of today.")

    kf = _period_figures(s, e)
    prev_start = (mo_start - timedelta(days=1)).replace(day=1)
    prev_end = _month_end(prev_start)
    pf = _period_figures(prev_start.isoformat(), prev_end.isoformat())
    partial = mo_end > today
    _d = lambda now, before, dp=2: _period_delta(now, before, dp, vs="last month")

    st.subheader("Key figures")
    st.caption(f"Arrows compare with the previous month "
               f"({prev_start:%B %Y})."
               + ("  This month is still running, so it's being compared against a "
                  "full month." if partial else ""))
    a = st.columns(4)
    a[0].metric("Fit-up (dia-inch)", f"{kf['fitup_di']:,.2f}",
                _d(kf["fitup_di"], pf["fitup_di"]), border=True)
    a[1].metric("Welding (dia-inch)", f"{kf['welding_di']:,.2f}",
                _d(kf["welding_di"], pf["welding_di"]), border=True)
    a[2].metric("Spools completed", f"{int(kf['spools_done']):,}",
                _d(kf["spools_done"], pf["spools_done"], 0), border=True)
    a[3].metric("IRN'd (joints)", f"{int(kf['irn_joints']):,}",
                _d(kf["irn_joints"], pf["irn_joints"], 0), border=True)
    b = st.columns(4)
    b[0].metric("Delivered to painting (dia-inch)", f"{kf['paint_di']:,.2f}",
                _d(kf["paint_di"], pf["paint_di"]), border=True)
    b[1].metric("Delivered to site (dia-inch)", f"{kf['site_di']:,.2f}",
                _d(kf["site_di"], pf["site_di"]), border=True)
    b[2].metric("Fitter man-days", f"{int(kf['fitter_days']):,}",
                _d(kf["fitter_days"], pf["fitter_days"], 0), border=True)
    b[3].metric("Welder man-days", f"{int(kf['welder_days']):,}",
                _d(kf["welder_days"], pf["welder_days"], 0), border=True)

    st.subheader("Productivity")
    _rate = lambda di, days: (di / days) if days else None
    f_now, f_prev = _rate(kf["fitup_di"], kf["fitter_days"]), _rate(pf["fitup_di"], pf["fitter_days"])
    w_now, w_prev = _rate(kf["welding_di"], kf["welder_days"]), _rate(pf["welding_di"], pf["welder_days"])
    p = st.columns(2)
    p[0].metric("Dia-inch / fitter / day", f"{f_now:.2f}" if f_now is not None else "—",
                _d(f_now, f_prev) if (f_now is not None and f_prev is not None) else None,
                border=True)
    p[1].metric("Dia-inch / welder / day", f"{w_now:.2f}" if w_now is not None else "—",
                _d(w_now, w_prev) if (w_now is not None and w_prev is not None) else None,
                border=True)

    # ---- project to date, as at the end of this month ---------------------
    ptd = _project_to_date(e)
    tot_di = float(ptd["total_di"])
    st.subheader("Project to date")
    st.caption(f"Cumulative as at {mo_end:%d %b %Y} — the month above in context of "
               "the whole job (shop dia-inch).")
    q_ = st.columns(4)
    q_[0].metric("Cumulative fit-up", f"{ptd['fitup_di']:,.2f}",
                 f"{ptd['fitup_di'] / tot_di * 100:.1f}% of project" if tot_di else None,
                 delta_color="off", border=True)
    q_[1].metric("Cumulative welding", f"{ptd['welding_di']:,.2f}",
                 f"{ptd['welding_di'] / tot_di * 100:.1f}% of project" if tot_di else None,
                 delta_color="off", border=True)
    q_[2].metric("Balance welding", f"{tot_di - ptd['welding_di']:,.2f}",
                 delta_color="off", border=True,
                 help="Total shop dia-inch still to weld at the end of this month.")
    # A part-finished month makes a nonsense of this - mid-month it otherwise
    # reads far too pessimistic, and "This month" is the default view - so
    # while the month is still running the pace comes from the last full
    # month instead.
    rate_di = pf["welding_di"] if partial else kf["welding_di"]
    rate_src = "last full month" if partial else "this month"
    q_[3].metric(f"Months left at {rate_src}'s rate",
                 f"{(tot_di - ptd['welding_di']) / rate_di:,.1f}" if rate_di else "—",
                 delta_color="off", border=True,
                 help=f"Balance welding divided by {rate_src}'s welding — how many more "
                      "months the remaining work would take at that pace.")

    # ---- plan vs actual for the month, using the Targets & plan settings --
    plan_row = None
    if cfg.get("plan_start") and cfg.get("target_date"):
        plan_start = pd.to_datetime(cfg["plan_start"]).date()
        target_date = pd.to_datetime(cfg["target_date"]).date()
        scope = cfg.get("scope", "issued")
        _rr = cfg.get("rest")
        rest_s = set(int(x) for x in _rr.split(",") if x) if _rr is not None else {6}
        hol_s, _ = _parse_dates(cfg.get("holidays") or "")
        scope_where = ("AND lower(coalesce(status,''))='issued' "
                       "AND upper(trim(coalesce(workable,'')))='Y'") if scope == "issued" else ""
        scope_di = float(_q(
            f"SELECT coalesce(sum(joint_size),0) v FROM spools WHERE shop_field='S' {scope_where}",
            ttl=60,
        ).iloc[0]["v"])
        total_wd = _wdays(plan_start, target_date, rest_s, hol_s)
        if total_wd > 0 and mo_start <= target_date and mo_end >= plan_start:
            planned_per_day = scope_di / total_wd
            month_wd = _wdays(max(mo_start, plan_start), min(mo_end, target_date), rest_s, hol_s)
            planned_month_di = planned_per_day * month_wd
            # one plan curve, but both trades are measured against it - fit-up
            # has to keep pace too, and reporting only welding hid a fit-up
            # shortfall until it showed up as a welding one later.
            plan_row = pd.DataFrame([
                {"Metric": m,
                 "Working days this month": month_wd,
                 "Planned (dia-inch)": round(planned_month_di, 2),
                 "Actual (dia-inch)": round(actual, 2),
                 "Delta": round(actual - planned_month_di, 2),
                 "Status": ("BEHIND" if actual - planned_month_di < -0.01
                            else "on / ahead of plan")}
                for m, actual in (("Fit-up", kf["fitup_di"]),
                                  ("Welding", kf["welding_di"]))
            ])
    st.subheader("Plan vs actual")
    if plan_row is not None:
        st.dataframe(
            plan_row.style.map(
                lambda v: "color:#f87171;font-weight:bold" if v == "BEHIND" else "color:#34d399",
                subset=["Status"],
            ),
            use_container_width=True, hide_index=True,
            column_config=num2_cfg(plan_row),
        )
    else:
        st.info("No plan covers this month — set one on **Targets & plan**.")

    # ---- daily breakdown ---------------------------------------------------
    st.subheader("Daily breakdown")
    # up to 31 bars, so the day labels are rotated to stay legible - the
    # 7-bar weekly chart doesn't need that.
    daily = _daily_breakdown_chart(s, e, rotate=True)

    dv = daily.copy()
    dv["Day"] = dv["day"].dt.strftime("%a %d %b")
    dv = dv[["Day", "fitup_di", "welding_di", "fitters", "welders"]].rename(columns={
        "fitup_di": "Fit-up (dia-inch)", "welding_di": "Welding (dia-inch)",
        "fitters": "Fitters", "welders": "Welders",
    })
    show_table(dv, "monthly_daily")

    # ---- by work order / batch / area --------------------------------------
    st.subheader("Activity this month — by group")
    wo_df = _period_group(s, e, "wo_no", "WO no")
    batch_df = _period_group(s, e, "batch_no", "Batch no")
    area_df = _period_group(s, e, "area", "Area")
    line_df = _period_group(s, e, "line_no", "Line no")
    t1, t2, t3, t4 = st.tabs(["By work order", "By batch", "By area", "By line no"])
    for tab, df_g in ((t1, wo_df), (t2, batch_df), (t3, area_df), (t4, line_df)):
        with tab:
            if df_g.empty:
                st.caption("No activity this month.")
            else:
                st.dataframe(df_g, use_container_width=True, hide_index=True,
                            column_config=num2_cfg(df_g))

    # ---- areas of concern this month ---------------------------------------
    st.subheader("Areas of concern this month")
    concern_df = db.query(
        """SELECT date AS "Date", category AS "Category", note AS "Concern",
                  coalesce(raised_by,'') AS "Raised by"
             FROM daily_concerns WHERE date BETWEEN :s AND :e
            ORDER BY date, category""",
        {"s": s, "e": e}, ttl=30,
    )
    if concern_df.empty:
        st.caption("No concerns logged this month.")
    else:
        st.dataframe(concern_df, use_container_width=True, hide_index=True)
        by_cat = (concern_df["Category"].value_counts()
                  .rename_axis("Category").reset_index(name="Count"))
        st.caption("By category: " + ", ".join(
            f"{r['Category']} ({r['Count']})" for _, r in by_cat.iterrows()))

    st.divider()
    _vs = lambda now, before, dp=2: f"{now - before:+,.{dp}f}"
    key_rows = [
        ("Month", label),
        ("Compared with", f"{prev_start:%B %Y}"),
        ("Fit-up (dia-inch)", f"{kf['fitup_di']:,.2f}"),
        ("  vs last month", _vs(kf["fitup_di"], pf["fitup_di"])),
        ("Welding (dia-inch)", f"{kf['welding_di']:,.2f}"),
        ("  vs last month", _vs(kf["welding_di"], pf["welding_di"])),
        ("Spools completed", f"{int(kf['spools_done']):,}"),
        ("  vs last month", _vs(kf["spools_done"], pf["spools_done"], 0)),
        ("IRN'd (joints)", f"{int(kf['irn_joints']):,}"),
        ("Delivered to painting (dia-inch)", f"{kf['paint_di']:,.2f}"),
        ("Delivered to site (dia-inch)", f"{kf['site_di']:,.2f}"),
        ("Fitter man-days", f"{int(kf['fitter_days']):,}"),
        ("Welder man-days", f"{int(kf['welder_days']):,}"),
        ("Concerns logged", f"{len(concern_df):,}"),
        ("Cumulative fit-up (dia-inch)", f"{ptd['fitup_di']:,.2f}"),
        ("Cumulative welding (dia-inch)", f"{ptd['welding_di']:,.2f}"),
        ("Project complete (welding)",
         f"{ptd['welding_di'] / tot_di * 100:.1f}%" if tot_di else "—"),
        ("Balance welding (dia-inch)", f"{tot_di - ptd['welding_di']:,.2f}"),
    ]
    if plan_row is not None:
        for _, r0 in plan_row.iterrows():
            key_rows += [
                (f"{r0['Metric']} planned this month (dia-inch)",
                 f"{r0['Planned (dia-inch)']:,.2f}"),
                (f"{r0['Metric']} vs plan (delta)", f"{r0['Delta']:,.2f}"),
                (f"{r0['Metric']} status", str(r0["Status"])),
            ]
    st.download_button(
        "⬇ Monthly report (.xlsx)",
        data=reports.build_weekly_report_xlsx(label, key_rows, dv, wo_df, batch_df, area_df,
                                              concern_df, title="MONTHLY REPORT",
                                              line=line_df),
        file_name=f"monthly_report_{mo_start.isoformat()}_{reports.stamp()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )


def page_wo_summary() -> None:
    st.header("Work order summary")
    _ensure_spool_type(db._conn_name())
    today = _today()
    STALL_DAYS = 7          # open WO with no fit-up / welding for this long

    wo = _q(_WO_TABLE_SQL, {"today": today.isoformat()}, ttl=30)
    for cc in ("Total Dia Inch", "Balance Fit-Up", "Balance Welding"):
        wo[cc] = wo[cc].astype(float)
    for cc in ("Spools", "Spools welded", "Delivered to site"):
        wo[cc] = wo[cc].fillna(0).astype(int)
    tot = wo["Total Dia Inch"].where(wo["Total Dia Inch"] > 0)
    for pc, bc in (("Fit-up %", "Balance Fit-Up"), ("Welding %", "Balance Welding")):
        wo[pc] = ((1 - wo[bc] / tot) * 100).round(0).fillna(0)
        # never read 100% while a balance remains (rounding can swallow it)
        wo.loc[wo[bc] > 0.005, pc] = wo.loc[wo[bc] > 0.005, pc].clip(upper=99)
    closed = (wo["Balance Fit-Up"] <= 0.005) & (wo["Balance Welding"] <= 0.005)
    last = pd.to_datetime(wo["Last activity"], errors="coerce")
    # days since the WO last saw fit-up or welding - open WOs only; a closed
    # WO isn't "idle", it's finished
    wo["Days idle"] = [None if c or pd.isna(d) else (today - d.date()).days
                       for c, d in zip(closed, last)]
    wo["Last activity"] = last.dt.strftime("%Y-%m-%d").fillna("")
    stalled = (~closed) & (pd.to_numeric(wo["Days idle"], errors="coerce") >= STALL_DAYS)
    wo.insert(0, "Status", ["✅ closed" if c else "🔧 open" for c in closed])
    wo = wo[["Status", "WO No", "Batch", "Area", "Material Group",
             "Spools", "Spools welded", "Delivered to site",
             "Total Dia Inch", "Balance Fit-Up", "Fit-up %",
             "Balance Welding", "Welding %", "Last activity", "Days idle"]]

    st.subheader("Work order issuance — issued, workable WOs")
    st.caption("Same scope and balances as the Overview's *WO fit-up / welding "
               "balance*. A date counts once it's a real date on or before today; "
               "straight pipe needs no fit-up or welding.")
    k = st.container(key="kf_wosum").columns(4)
    k[0].metric("Work orders", f"{len(wo):,}",
                f"{int(closed.sum())} closed · {int((~closed).sum())} open",
                delta_color="off", border=True)
    k[1].metric(f"Stalled ≥ {STALL_DAYS} days", f"{int(stalled.sum()):,}", border=True,
                help=f"Open work orders with no fit-up or welding in the last "
                     f"{STALL_DAYS} days. A WO with no activity at all yet isn't "
                     "counted - there's no start to measure idle time from.")
    k[2].metric("Balance fit-up", f"{wo['Balance Fit-Up'].sum():,.2f}", border=True)
    k[3].metric("Balance welding", f"{wo['Balance Welding'].sum():,.2f}", border=True)

    f1, f2 = st.columns([3, 1], vertical_alignment="bottom")
    q = f1.text_input("Search", placeholder="WO no, batch, area or material",
                      label_visibility="collapsed").strip().lower()
    only_open = f2.toggle("Hide closed work orders", value=False)
    view = wo[~closed] if only_open else wo
    if q:
        hay = view[["WO No", "Batch", "Area", "Material Group"]].fillna("").astype(str) \
            .agg(" ".join, axis=1).str.lower()
        view = view[hay.str.contains(q, regex=False)]
    idle_col = list(view.columns).index("Days idle")

    def _row_style(r):
        out = (["background-color:rgba(34,197,94,.14)"] if r["Status"] == "✅ closed"
               else [""]) * len(r)
        d = pd.to_numeric(r["Days idle"], errors="coerce")
        if r["Status"] != "✅ closed" and pd.notna(d) and d >= STALL_DAYS:
            out[idle_col] = "color:#f43f5e;font-weight:700"
        return out

    show_table(view, "work_order_issuance", styler=view.style.apply(_row_style, axis=1),
               progress=("Fit-up %", "Welding %"),
               money=("Total Dia Inch", "Balance Fit-Up", "Balance Welding"))

    # ---- progress summary ----
    p = _q(_PROGRESS_SQL, {"today": today.isoformat()}, ttl=30).iloc[0]
    cum_fu, cum_wd = float(p["cum_fitup"]), float(p["cum_weld"])
    insp = lambda n, of: (f"{n:,.2f} of {of:,.2f} ({n / of * 100:.0f}%)" if of
                          else f"{n:,.2f}")
    # spool statuses from the same classification as the Classified report. The
    # old 5-bucket tally lumped fully-welded "awaiting IRN" and "ready to
    # release" spools into Under fabrication (469 there vs 98 here).
    ss = reports.summarize(reports.classify(_all_spools(db._conn_name(), _naec_only())))
    by_status = dict(zip(ss["Spool Status"], ss["Pipe Spools"]))
    prog = pd.DataFrame(
        [("Today's date", today.strftime("%d-%m-%Y (%A)")),
         ("Today's fit-up (dia-inch)", f"{float(p['today_fitup']):,.2f}"),
         ("Today's welding (dia-inch)", f"{float(p['today_weld']):,.2f}"),
         ("Cumulative fit-up (dia-inch)", f"{cum_fu:,.2f}"),
         ("Cumulative welding (dia-inch)", f"{cum_wd:,.2f}"),
         ("Fit-up inspected (dia-inch)", insp(float(p["fitup_insp"]), cum_fu)),
         ("Welding inspected (dia-inch)", insp(float(p["weld_insp"]), cum_wd))]
        + [(f"Spool: {s_.lower()}", f"{int(by_status.get(s_, 0)):,}")
           for s_ in reports._STATUS_ORDER],
        columns=["Description", "Value"])
    st.subheader("Progress summary")
    if float(p["fitup_insp"]) == 0 and float(p["weld_insp"]) == 0 and (cum_fu or cum_wd):
        st.caption("No fit-up or welding inspection dates recorded yet. QC enters "
                   "them on **QC update**, which needs the *QC Update* permission "
                   "(Users page).")
    st.dataframe(prog, use_container_width=True, hide_index=True)

    # ---- work order totals ----
    t = _q(_WO_TOTALS_SQL, ttl=30).iloc[0]
    totals = pd.DataFrame([
        ("Total dia-inch in database", t["total_db"]),
        ("Total dia-inch issued work order", t["issued"]),
        ("Total workable dia-inch", t["workable"]),
        ("Non-workable dia-inch", t["non_workable"]),
        ("Total dia-inch unissued work order", t["unissued"]),
        ("Total dia-inch hold work order", t["hold"]),
        ("Total dia-inch outstanding materials (OS)", t["os"]),
    ], columns=["Description", "Value"])
    totals["Value"] = totals["Value"].astype(float).round(2)
    st.subheader("Work order summary")
    st.dataframe(totals, use_container_width=True, hide_index=True,
                 column_config=num2_cfg(totals))

    st.download_button(
        "⬇ Export to Excel",
        data=reports.build_full_backup_xlsx({
            "Progress Summary": prog,
            "Work Order Issuance": wo,
            "Work Order Summary": totals,
        }),
        file_name=f"work_order_summary_{reports.stamp()}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

def _clear_dates_ui(col: str, joints: pd.DataFrame, *, iso: str, line: str,
                    jlabel) -> None:
    """Undo an accidental save from Update progress. col is 'fitup_date',
    'welding_date' or 'irn'. Fit-Up can't be cleared while the joint is
    already welded (clear welding first). Fit-Up/Welding also clear who did
    it and the QR scan-history row, otherwise the unique (qr_id, joint,
    activity) guard would block that joint from ever being scanned again.

    `joints` already covers every page/spool picked, so a clear spans the
    same selection the user is looking at. jlabel() names a row the same way
    the update pickers do, so labels stay unambiguous when one joint no.
    occurs on several spools."""
    from sqlalchemy import text as _t
    label = {"fitup_date": "fit-up date", "welding_date": "welding date",
             "irn": "IRN date / report no"}[col]
    # shop_field='S' matches the scope the joints preview was built from, so a
    # clear never reaches field-side joints the user wasn't shown.
    where_row = ("shop_field='S' AND iso_dwg_no=:i AND line_no=:l "
                 "AND iso_run_no=:p AND dwg_spool_no=:s")
    # Confirm/pick state is keyed to the current selection, so it can't stay
    # armed from a previous one and let a stray tap clear the wrong rows.
    scope = re.sub(r"\W+", "_", iso + line + "".join(
        sorted({f"{p}{s}" for p, s in zip(joints.iso_run_no, joints.dwg_spool_no)})))[-40:]
    with st.expander(f"🗑 Clear a saved {label} (entered by mistake)"):
        rows = pd.DataFrame()
        if col == "irn":
            has = joints[(joints.irn_date != "") | (joints.irn_report_no != "")]
            if has.empty:
                st.caption("No IRN saved on the spool(s) picked.")
                return
            st.caption("Clears the IRN date and report no. on every joint of the "
                       f"{has.groupby(['iso_run_no', 'dwg_spool_no']).ngroups} "
                       "spool(s) picked above.")
        else:
            if col == "fitup_date":
                rows = joints[(joints.fitup_date != "") & (joints.welding_date == "")]
                blocked = joints[joints.welding_date != ""]
                if not blocked.empty:
                    st.caption("Already welded — clear the welding date first: "
                               + ", ".join(jlabel(r) for r in blocked.itertuples()))
            else:
                rows = joints[joints.welding_date != ""]
            if rows.empty:
                st.caption("No saved dates to clear here.")
                return
            opts = {jlabel(r): (r.iso_run_no, r.dwg_spool_no, r.joint_no)
                    for r in rows.itertuples()}
            targets = st.multiselect("Joint(s) to clear", list(opts),
                                     key=f"clr_j_{col}_{scope}")
        ok = st.checkbox("Confirm — remove the saved value", key=f"clr_ok_{col}_{scope}")
        if not st.button("Clear", key=f"clr_btn_{col}_{scope}",
                         disabled=not ok or (col != "irn" and not targets)):
            return
        if col == "irn":
            pairs = sorted({(p, s) for p, s in zip(has.iso_run_no, has.dwg_spool_no)})
            db.execute_many(
                f"""UPDATE spools SET irn_date = NULL, irn_report_no = NULL
                     WHERE {where_row}""",
                [{"i": iso, "l": line, "p": p, "s": s} for p, s in pairs],
            )
            _old = {(r.iso_run_no, r.dwg_spool_no):
                    f"{r.irn_date or '∅'} / {r.irn_report_no or '∅'}" for r in has.itertuples()}
            detail = "; ".join(f"{_ekey(p, s)}: IRN {_old.get((p, s), '?')} → ∅"
                               for p, s in pairs)
            n_rows = len(pairs)
        else:
            activity = "Fit-Up" if col == "fitup_date" else "Welding"
            by_sql = ("fitup_by = NULL" if col == "fitup_date"
                      else "welding_by = NULL, welder_no = NULL")
            where = f"{where_row} AND joint_no=:j"
            with db.engine().begin() as cx:
                for lbl in targets:
                    p_, s_, j_ = opts[lbl]
                    prm = {"i": iso, "l": line, "p": p_, "s": s_, "j": j_}
                    cx.execute(_t(
                        "DELETE FROM field_updates WHERE activity = :a AND joint_no = :j "
                        f"AND qr_id IN (SELECT qr_id FROM spools WHERE {where} "
                        "AND qr_id IS NOT NULL)"), {**prm, "a": activity})
                    cx.execute(_t(f"UPDATE spools SET {col} = NULL, {by_sql} WHERE {where}"), prm)
            _old = {(r.iso_run_no, r.dwg_spool_no, r.joint_no): getattr(r, col)
                    for r in rows.itertuples()}
            detail = "; ".join(f"{_ekey(*opts[x])}: {col} {_old.get(opts[x]) or '∅'} → ∅"
                               for x in targets) + " (scan record removed too)"
            n_rows = len(targets)
        _log_edit("Update progress", f"Clear {label}", f"{iso} / line {line} — {detail}", n_rows)
        st.cache_data.clear()
        st.success(f"Cleared the saved {label}.")
        st.rerun()


_QC_BASE = "FROM spools WHERE shop_field='S'"


def _spool_picker(key_prefix: str, *, extra_help: str = ""):
    """ISO -> LINE -> PAGE(s) -> SPOOL(s) -> the joints under them.

    Shared by Update progress and QC update so the two behave identically.
    Returns None while the selection is incomplete, else
    (iso, line, pages, pairs, joints, sp_lbl, jlabel, multi_spool).
    Widget keys are prefixed so the two pages keep separate state."""
    base = _QC_BASE
    iso_opts = _q(
        f"SELECT DISTINCT iso_dwg_no {base} AND coalesce(iso_dwg_no,'')<>'' ORDER BY 1",
        ttl=0,
    )["iso_dwg_no"].tolist()
    iso = st.selectbox("ISO DWG NO", [""] + iso_opts, key=f"{key_prefix}_iso")
    if not iso:
        return None

    line_opts = _q(
        f"SELECT DISTINCT line_no {base} AND iso_dwg_no=:i AND coalesce(line_no,'')<>'' ORDER BY 1",
        {"i": iso}, ttl=0,
    )["line_no"].tolist()
    line = st.selectbox("LINE NO", [""] + line_opts, key=f"{key_prefix}_line")
    if not line:
        return None

    page_opts = _q(
        f"SELECT DISTINCT iso_run_no {base} AND iso_dwg_no=:i AND line_no=:l "
        f"AND coalesce(iso_run_no,'')<>'' ORDER BY 1",
        {"i": iso, "l": line}, ttl=0,
    )["iso_run_no"].tolist()
    pc = st.columns([4, 1])
    all_pages = pc[1].checkbox("All pages", key=f"{key_prefix}_all_pages")
    pages = pc[0].multiselect("PAGE NO (iso run no)", page_opts,
                              default=page_opts if all_pages else [],
                              disabled=all_pages, key=f"{key_prefix}_pages",
                              help="Pick as many pages as you need — spools from "
                                   "all of them are offered below.")
    if all_pages:
        pages = page_opts
    if not pages:
        return None

    # Spool options are concrete (page, spool) pairs: the same DWG SPOOL NO can
    # exist on more than one page, so a bare name would be ambiguous once
    # several pages are in play.
    sp_rows = _q(
        f"SELECT DISTINCT iso_run_no, dwg_spool_no {base} AND iso_dwg_no=:i AND line_no=:l "
        f"AND iso_run_no = ANY(:pp) AND coalesce(dwg_spool_no,'')<>'' ORDER BY 1, 2",
        {"i": iso, "l": line, "pp": pages}, ttl=0,
    )
    multi_page = len(pages) > 1
    sp_lbl = lambda p, s: (f"{p} · {s}" if multi_page else str(s))
    pair_of = {sp_lbl(r.iso_run_no, r.dwg_spool_no): (r.iso_run_no, r.dwg_spool_no)
               for r in sp_rows.itertuples()}
    sc_ = st.columns([4, 1])
    all_spools = sc_[1].checkbox("All spools", key=f"{key_prefix}_all_spools")
    picked_lbls = sc_[0].multiselect(
        "DWG SPOOL NO", list(pair_of),
        default=list(pair_of) if all_spools else [], disabled=all_spools,
        key=f"{key_prefix}_spools",
        help="Pick as many spools as you need." + extra_help)
    if all_spools:
        picked_lbls = list(pair_of)
    if not picked_lbls:
        return None
    pairs = [pair_of[x] for x in picked_lbls]

    jq = _q(
        f"""SELECT iso_run_no, dwg_spool_no, joint_no, joint_size,
                   coalesce(item_1,'')         AS item_1,
                   coalesce(sch_rating_1,'')   AS sch_rating_1,
                   coalesce(item_2,'')         AS item_2,
                   coalesce(sch_rating_2,'')   AS sch_rating_2,
                   coalesce(fitup_date,'')              AS fitup_date,
                   coalesce(welding_date,'')            AS welding_date,
                   coalesce(irn_date,'')                AS irn_date,
                   coalesce(irn_report_no,'')           AS irn_report_no,
                   coalesce(fitup_inspection_date,'')   AS fitup_inspection_date,
                   coalesce(welding_inspection_date,'') AS welding_inspection_date,
                   coalesce(heat_no_1,'')               AS heat_no_1,
                   coalesce(heat_no_2,'')               AS heat_no_2,
                   coalesce(root_welder_no,'')          AS root_welder_no,
                   coalesce(capping_welder_no,'')       AS capping_welder_no,
                   coalesce(spool_type,'')              AS spool_type,
                   coalesce(wo_no,'')          AS wo_no,
                   coalesce(batch_no,'')       AS batch_no,
                   coalesce(area,'')           AS area,
                   coalesce(system_no,'')      AS system_no,
                   coalesce(test_pack_no,'')   AS test_pack_no,
                   coalesce(material_group,'') AS material_group,
                   coalesce(status,'')         AS status
            {base} AND iso_dwg_no=:i AND line_no=:l
              AND iso_run_no = ANY(:pp) AND dwg_spool_no = ANY(:ss)
            ORDER BY iso_run_no, dwg_spool_no, joint_no""",
        {"i": iso, "l": line, "pp": pages, "ss": sorted({s for _, s in pairs})}, ttl=0,
    )
    # ANY(:pp) x ANY(:ss) is a cross product, so trim it back to the exact
    # page/spool pairs that were actually ticked.
    want = set(pairs)
    joints = jq[[(p, s) in want
                 for p, s in zip(jq["iso_run_no"], jq["dwg_spool_no"])]].reset_index(drop=True)
    if joints.empty:
        st.info("No joints for this selection.")
        return None

    _uniq = lambda c: ", ".join(sorted({x for x in joints[c] if x})) or "—"
    st.markdown(
        f"**WO no:** {_uniq('wo_no')} &nbsp;·&nbsp; "
        f"**Batch:** {_uniq('batch_no')} &nbsp;·&nbsp; "
        f"**Area:** {_uniq('area')} &nbsp;·&nbsp; "
        f"**System:** {_uniq('system_no')} &nbsp;·&nbsp; "
        f"**Test pack:** {_uniq('test_pack_no')} &nbsp;·&nbsp; "
        f"**Material:** {_uniq('material_group')} &nbsp;·&nbsp; "
        f"**Status:** {_uniq('status')} &nbsp;·&nbsp; "
        f"**Spools:** {len(pairs)} &nbsp;·&nbsp; **Joints:** {len(joints)}"
    )

    # One joint no. can occur on several spools, so qualify it when more than
    # one spool is in play. Joint FIRST: these become multiselect chips, which
    # truncate at about 12 characters, and leading with the page would leave a
    # row of identical "31 OF 60 · SPOO…" you can't tell apart.
    multi_spool = len(pairs) > 1

    def jlabel(r) -> str:
        if multi_spool:
            return f"{r.joint_no} · {sp_lbl(r.iso_run_no, r.dwg_spool_no)}"
        return str(r.joint_no)

    return iso, line, pages, pairs, joints, sp_lbl, jlabel, multi_spool


def page_update() -> None:
    st.header("Update progress")
    _ensure_qr_schema(db._conn_name())
    perm = st.session_state.get("permission", "")

    modes = []
    if perm == "all" or "Update Fit-Up" in perm:
        modes.append("Fit-Up date")
    if perm == "all" or "Update Welding" in perm:
        modes.append("Welding date")
    if perm == "all" or "Update IRN" in perm:
        modes.append("IRN")
    if not modes:
        st.warning("Your account has no update permission "
                   "(needs 'Update Fit-Up', 'Update Welding', or 'Update IRN').")
        return
    mode = st.radio("What to update", modes, horizontal=True)
    is_irn = mode == "IRN"
    col = "fitup_date" if mode == "Fit-Up date" else "welding_date"

    picked = _spool_picker("upd", extra_help=(
        "  The IRN date and report no. are applied to every joint of each."
        if is_irn else ""))
    if picked is None:
        return
    iso, line, pages, pairs, joints, sp_lbl, jlabel, multi_spool = picked

    _show = ["Update"] + (["iso_run_no", "dwg_spool_no"] if multi_spool else [])
    _show += ["joint_no", "joint_size", "item_1", "sch_rating_1", "item_2",
              "sch_rating_2", "fitup_date", "welding_date", "irn_date", "irn_report_no"]
    # tint for the rows that will be written - the mode's stage colour, so the
    # joints about to change stand out from the whole selection
    _tint = {"Fit-Up date": "rgba(245,158,11,.24)", "Welding date": "rgba(47,111,235,.22)",
             "IRN": "rgba(139,92,246,.22)"}[mode]

    def _joint_table(status: list[str]) -> None:
        """The selection's joints, with an Update column and the rows that
        the save will write highlighted; done joints greyed, blocked ones red."""
        t = joints.assign(Update=status)[_show]
        # joints to update first, then not picked, blocked, done - so on a
        # drawing that's nearly finished the one joint left isn't buried
        # under a screenful of greyed-out "done" rows. Stable: joint order
        # is kept within each group.
        _rank = lambda u: (0 if u.startswith("▶") else 3 if u.startswith("✓")
                           else 2 if u.startswith("✗") else 1)
        t = t.iloc[sorted(range(len(t)), key=lambda i: _rank(t["Update"].iat[i]))]

        def _style(r):
            u = r["Update"]
            if u.startswith("▶"):
                return [f"background-color:{_tint};font-weight:600"] * len(r)
            if u.startswith("✓"):
                return ["color:#94a3b8"] * len(r)
            if u.startswith("✗"):
                return ["color:#f43f5e"] * len(r)
            return [""] * len(r)
        n = sum(1 for x in status if x.startswith("▶"))
        st.caption(f"**{n}** joint(s) highlighted will be updated · ✓ already done "
                   "(greyed) · ✗ can't be updated yet.")
        st.dataframe(t.style.apply(_style, axis=1), use_container_width=True,
                     hide_index=True)

    # Writes stay inside the same shop-only scope as `base`, which every picker
    # and the joints preview use - otherwise a save would also stamp field-side
    # joints the user was never shown.
    where_row = ("shop_field='S' AND iso_dwg_no=:i AND line_no=:l "
                 "AND iso_run_no=:p AND dwg_spool_no=:s")

    if is_irn:
        _spools_of = lambda sel: ", ".join(sorted({
            sp_lbl(p, s) for p, s in zip(sel["iso_run_no"], sel["dwg_spool_no"])}))
        # An IRN says the work is finished, so it needs every joint of the
        # spool fit-up AND welded. This used to be a caption only, and the
        # save went ahead regardless - you could IRN a spool nobody had
        # welded. Straight pipe is exempt: it's release-ready without those
        # dates, the same exception the rest of the app makes for it.
        ready, blocked = [], []
        for (p_, s_), g in joints.groupby(["iso_run_no", "dwg_spool_no"], sort=False):
            done = bool((g.fitup_date != "").all() and (g.welding_date != "").all())
            (ready if (done or reports._is_straight_pipe(g)) else blocked).append((p_, s_))
        _ready = set(ready)
        _joint_table([
            ("▶ IRN — overwrites existing" if (p_, s_) in _ready and irn_d
             else "▶ IRN" if (p_, s_) in _ready
             else "✗ Needs fit-up + welding")
            for p_, s_, irn_d in zip(joints.iso_run_no, joints.dwg_spool_no, joints.irn_date)])
        if blocked:
            st.warning("Not fit-up + welded yet, so these can't be IRN'd: "
                       + ", ".join(sp_lbl(p, s) for p, s in blocked))
        already = joints[joints.irn_date != ""]
        if not already.empty:
            st.caption(f"Already IRN'd: {_spools_of(already)}")
        _clear_dates_ui("irn", joints, iso=iso, line=line, jlabel=jlabel)
        irn_date_in = st.date_input("IRN Date", value=_today(), format="DD/MM/YYYY", max_value=_today())
        irn_report = st.text_input("IRN Report No")
        if not ready:
            st.info("None of the spools picked are ready for an IRN.")
            return
        if st.button(f"Save IRN for {len(ready)} spool(s)", type="primary"):
            if not irn_report.strip():
                st.warning("Enter an IRN report no.")
                return
            db.execute_many(
                f"""UPDATE spools SET irn_date = :d, irn_report_no = :r
                     WHERE {where_row}""",
                [{"d": irn_date_in.isoformat(), "r": irn_report.strip(),
                  "i": iso, "l": line, "p": p, "s": s} for p, s in ready],
            )
            _log_edit("Update progress", "Save IRN",
                      f"{iso} / line {line} — irn_date → {irn_date_in.isoformat()}, "
                      f"irn_report_no → {irn_report.strip()}: "
                      + ", ".join(_ekey(p, s) for p, s in ready), len(ready))
            st.cache_data.clear()
            st.success(f"Updated IRN date/report no for {len(ready)} spool(s)."
                       + (f"  {len(blocked)} skipped — not fit-up + welded."
                          if blocked else ""))
            st.rerun()
        return

    if col == "fitup_date":
        elig = joints[joints.fitup_date == ""]
        locked = joints[joints.fitup_date != ""]
    else:
        elig = joints[(joints.fitup_date != "") & (joints.welding_date == "")]
        locked = joints[joints.welding_date != ""]
        no_fitup = joints[joints.fitup_date == ""]
        if not no_fitup.empty:
            st.caption("Fit-Up required first: "
                       + ", ".join(jlabel(r) for r in no_fitup.itertuples()))

    opts = {jlabel(r): (r.iso_run_no, r.dwg_spool_no, r.joint_no)
            for r in elig.itertuples()}
    # The joint picker sits below the table, but the table needs to know
    # what it holds to highlight it - so the picker is keyed to this exact
    # selection and its current value read first. Labels that stopped being
    # eligible (just saved, say) are dropped before the widget is built.
    scope = re.sub(r"\W+", "_", iso + line + "".join(
        sorted({f"{p}{s}" for p, s in zip(joints.iso_run_no, joints.dwg_spool_no)})))[-40:]
    pick_key = f"upd_pick_{col}_{scope}"
    if pick_key in st.session_state:
        st.session_state[pick_key] = [x for x in st.session_state[pick_key] if x in opts]
    chosen = {opts[x] for x in st.session_state.get(pick_key, list(opts))}
    elig_keys = set(opts.values())
    status = []
    for r in joints.itertuples():
        k = (r.iso_run_no, r.dwg_spool_no, r.joint_no)
        if k in chosen:
            status.append("▶ Update")
        elif k in elig_keys:
            status.append("Ready (not picked)")
        elif getattr(r, col):
            status.append("✓ Done")
        else:
            status.append("✗ Needs fit-up")
    _joint_table(status)

    if not locked.empty:
        st.caption(f"Already set (locked), {len(locked)} joint(s): "
                   + ", ".join(jlabel(r) for r in locked.itertuples()))
    _clear_dates_ui(col, joints, iso=iso, line=line, jlabel=jlabel)
    if elig.empty:
        st.info("No joints available to update here.")
        return

    picked = st.multiselect(f"Joint(s) to update — {len(opts)} ready",
                            list(opts), key=pick_key,
                            default=None if pick_key in st.session_state else list(opts))
    d = st.date_input("Date", value=_today(), format="DD/MM/YYYY", max_value=_today())
    if st.button(f"Save {mode.lower()} for {len(picked)} joint(s)", type="primary"):
        if not picked:
            st.warning("Select at least one joint.")
            return
        rows = [opts[x] for x in picked]
        db.execute_many(
            f"""UPDATE spools SET {col} = :d
                 WHERE {where_row} AND joint_no=:j""",
            [{"d": d.isoformat(), "i": iso, "l": line, "p": p, "s": s, "j": j}
             for p, s, j in rows],
        )
        _log_edit("Update progress", f"Save {mode.lower()}",
                  f"{iso} / line {line} — {col} ∅ → {d.isoformat()}: "
                  + ", ".join(_ekey(p, s, j) for p, s, j in rows), len(rows))
        st.cache_data.clear()
        st.success(f"Updated {col} for {len(rows)} joint(s) across "
                   f"{len({(p, s) for p, s, _ in rows})} spool(s).")
        st.rerun()


# QC entry is per JOINT, not per spool: heat numbers and welder stencils
# differ joint to joint, so unlike Update progress (one date, many joints)
# this is an editable grid. The inspection date IS usually one value for the
# lot, so it gets a "fill the column" helper above the table.
_QC_GROUPS = {
    "Fit-up inspection": [
        ("fitup_inspection_date", "Fit-up insp. date", "date"),
        ("heat_no_1", "Heat no. 1  (Item 1)", "text"),
        ("heat_no_2", "Heat no. 2  (Item 2)", "text"),
    ],
    "Welding inspection": [
        ("welding_inspection_date", "Welding insp. date", "date"),
        ("root_welder_no", "Root welder no.", "text"),
        ("capping_welder_no", "Capping welder no.", "text"),
    ],
}


def page_qc_update() -> None:
    st.header("🔍 QC update")
    perm = st.session_state.get("permission", "")
    if not (perm == "all" or "QC Update" in perm):
        st.warning("Needs the 'QC Update' permission.")
        return
    st.caption("QC sign-off per joint. Pick the spools, fill the grid, save. "
               "Fit-up / welding **progress** dates live on Update progress — "
               "these are the **inspection** ones.")

    group = st.radio("What to update", list(_QC_GROUPS), horizontal=True)
    fields = _QC_GROUPS[group]
    date_col = fields[0][0]

    picked = _spool_picker("qc")
    if picked is None:
        return
    iso, line, pages, pairs, joints, sp_lbl, jlabel, multi_spool = picked

    # the progress date this inspection follows - inspecting a joint that was
    # never fitted up / welded is almost always the wrong row
    prereq = "fitup_date" if group == "Fit-up inspection" else "welding_date"
    missing = joints[joints[prereq] == ""]
    if not missing.empty:
        st.caption(f"No {prereq.replace('_', ' ')} yet on "
                   f"{len(missing)} joint(s): "
                   + ", ".join(jlabel(r) for r in missing.itertuples())[:300])

    ident = (["iso_run_no", "dwg_spool_no"] if multi_spool else []) + ["joint_no"]
    ctx = ["item_1", "sch_rating_1", "item_2", "sch_rating_2"]
    cols = [c for c, _, _ in fields]
    grid = joints[ident + ctx + cols].copy()

    fill = st.columns([1, 1, 3])
    fill_date = fill[0].date_input(f"Set {fields[0][1]}", value=_today(),
                                   max_value=_today(), format="DD/MM/YYYY",
                                   key="qc_fill_date")
    if fill[1].button("Fill the column", key="qc_fill_btn",
                      help="Writes that date into every row below. Nothing is "
                           "saved until you press Save."):
        st.session_state["qc_fill"] = fill_date.isoformat()
    if st.session_state.get("qc_fill"):
        grid[date_col] = st.session_state["qc_fill"]

    labels = {c: lbl for c, lbl, _ in fields}
    labels |= {"iso_run_no": "Page", "dwg_spool_no": "Spool", "joint_no": "Joint",
               "item_1": "Item 1", "sch_rating_1": "Sch 1",
               "item_2": "Item 2", "sch_rating_2": "Sch 2"}
    edited = st.data_editor(
        grid, hide_index=True, use_container_width=True, key="qc_grid",
        disabled=ident + ctx,
        column_config={c: st.column_config.TextColumn(
            labels[c], help=("YYYY-MM-DD" if kind == "date" else None))
            for c, _, kind in fields} | {
            c: st.column_config.TextColumn(labels[c]) for c in ident + ctx},
    )

    bad = [f"{labels[c]} on {grid.iloc[i]['joint_no']}"
           for c, _, kind in fields if kind == "date"
           for i, v in enumerate(edited[c])
           if str(v).strip() and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v).strip())]
    if bad:
        st.warning("Dates must be YYYY-MM-DD — fix: " + ", ".join(bad[:6]))

    # only write cells that differ from what's SAVED (joints), not from the
    # grid: "Fill the column" pre-writes the grid, so diffing against it made
    # a filled-but-untouched date look unchanged and it never saved
    changed = []
    for i in range(len(grid)):
        diff = {c: str(edited.iloc[i][c] or "").strip() for c, _, _ in fields
                if str(edited.iloc[i][c] or "").strip() != str(joints.iloc[i][c] or "").strip()}
        if diff:
            r = joints.iloc[i]
            changed.append((r["iso_run_no"], r["dwg_spool_no"], r["joint_no"], diff))

    st.caption(f"{len(changed)} joint(s) edited.")
    if st.button(f"Save {group.lower()} for {len(changed)} joint(s)",
                 type="primary", disabled=not changed or bool(bad)):
        for p_, s_, j_, diff in changed:
            sets = ", ".join(f"{c} = :{c}" for c in diff)
            db.execute(
                f"""UPDATE spools SET {sets}
                     WHERE shop_field='S' AND iso_dwg_no=:i AND line_no=:l
                       AND iso_run_no=:p AND dwg_spool_no=:s AND joint_no=:j""",
                {**{c: (v or None) for c, v in diff.items()},
                 "i": iso, "l": line, "p": p_, "s": s_, "j": j_},
            )
        _old = {(joints.iloc[i]["iso_run_no"], joints.iloc[i]["dwg_spool_no"],
                 joints.iloc[i]["joint_no"]): joints.iloc[i] for i in range(len(joints))}
        _log_edit("QC update", f"Save {group.lower()}",
                  f"{iso} / line {line} — " + "; ".join(
                      f"{_ekey(p_, s_, j_)}: " + ", ".join(
                          f"{c} {str(_old[(p_, s_, j_)][c] or '').strip() or '∅'} → {v or '∅'}"
                          for c, v in diff.items())
                      for p_, s_, j_, diff in changed), len(changed))
        st.session_state.pop("qc_fill", None)
        st.session_state.pop("qc_grid", None)
        st.cache_data.clear()
        st.success(f"Saved {group.lower()} for {len(changed)} joint(s).")
        st.rerun()


# =====================================================================
# QR scan -> update progress   (draft)
#   * a fitter / welder registers his name + PIN once   (Field workers)
#   * the office prints one QR per SPOOL                 (QR labels)
#     - work order / batch / ISO dwg / line / page / dwg spool / material
#   * on the floor he scans the spool, ticks the joints he just did,
#     picks Fit-Up / Welding, keys his PIN, confirms.
#   * a per-joint guarded UPDATE + UNIQUE(qr_id, joint_no, activity) on
#     field_updates make a repeat a no-op ("cannot double entry").
# =====================================================================
def _qr_schema_ready() -> bool:
    """Everything _ensure_qr_schema makes is already there."""
    try:
        return bool(db.query(
            """SELECT (SELECT count(*) FROM information_schema.columns
                        WHERE table_schema='public' AND table_name='spools'
                          AND column_name IN ('qr_id','fitup_by','welding_by','welder_no',
                                              'fitup_insp_by','welding_insp_by')) = 6
                  AND (SELECT count(*) FROM information_schema.columns
                        WHERE table_schema='public' AND table_name='field_updates'
                          AND column_name IN ('qr_id','joint_no')) = 2
                  AND (SELECT count(*) FROM pg_class
                        WHERE relnamespace = 'public'::regnamespace AND relrowsecurity
                          AND relname IN ('field_workers','field_updates','field_pin_fails')) = 3
                  AND (SELECT count(*) FROM pg_indexes WHERE schemaname='public'
                          AND indexname IN ('idx_spools_qr_id','uq_field_workers_name_trade',
                              'uq_field_updates_joint_activity','idx_field_pin_fails_worker')) = 4
                  AND EXISTS (SELECT 1 FROM pg_constraint
                        WHERE conname = 'field_updates_activity_check'
                          AND position('Welding inspection' in pg_get_constraintdef(oid)) > 0)
                  AS ok""", ttl=0).iloc[0]["ok"])
    except Exception:
        return False


@st.cache_resource
def _ensure_qr_schema(conn_name: str) -> bool:
    """Idempotent DDL so the QR feature works even if supabase/qr_feature.sql
    wasn't (re-)run. Runs once per connected project (conn_name is part of
    the cache key, else a multi-project deployment only ever provisions
    whichever database happened to be connected first). Safe to fail
    silently."""
    # On a database that's already set up there is nothing to do - and the
    # ALTER TABLEs below would wait for every open reader of spools, hanging
    # this page and everyone queued behind it after each app restart.
    if _qr_schema_ready():
        return True
    stmts = [
        "ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS qr_id text",
        "ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS fitup_by text",
        "ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS welding_by text",
        "ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS welder_no text",
        # who signed off each inspection, mirroring fitup_by / welding_by
        "ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS fitup_insp_by text",
        "ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS welding_insp_by text",
        "DROP INDEX IF EXISTS public.uq_spools_qr_id",          # was UNIQUE in v1
        "CREATE INDEX IF NOT EXISTS idx_spools_qr_id ON public.spools (qr_id)",
        """CREATE TABLE IF NOT EXISTS public.field_workers (
             id bigint generated always as identity primary key,
             name text not null, trade text not null,
             stamp_no text, phone text, pin text not null,
             active boolean not null default true,
             registered_at timestamptz not null default now())""",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_field_workers_name_trade "
        "ON public.field_workers (lower(name), trade)",
        """CREATE TABLE IF NOT EXISTS public.field_updates (
             id bigint generated always as identity primary key,
             spool_id bigint not null, qr_id text, joint_no text,
             activity text not null, work_date text not null,
             worker_id bigint, worker_name text, stamp_no text,
             source text not null default 'qr', app_user text,
             recorded_at timestamptz not null default now())""",
        "ALTER TABLE public.field_workers ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE public.field_updates ENABLE ROW LEVEL SECURITY",
        "ALTER TABLE public.field_updates ADD COLUMN IF NOT EXISTS qr_id text",
        "ALTER TABLE public.field_updates ADD COLUMN IF NOT EXISTS joint_no text",
        # QC sign-off added two activities; the original CHECK only allowed
        # Fit-Up and Welding, so a QC scan failed outright on any database
        # built before this. Dropped and re-added, so it self-heals.
        "ALTER TABLE public.field_updates "
        "DROP CONSTRAINT IF EXISTS field_updates_activity_check",
        "ALTER TABLE public.field_updates ADD CONSTRAINT field_updates_activity_check "
        "CHECK (activity IN ('Fit-Up','Welding','Fit-Up inspection','Welding inspection'))",
        "DROP INDEX IF EXISTS public.uq_field_updates_joint_activity",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_field_updates_joint_activity "
        "ON public.field_updates (qr_id, joint_no, activity) WHERE qr_id IS NOT NULL",
        # wrong-PIN log for the scan lockout (see _pin_lock_left)
        """CREATE TABLE IF NOT EXISTS public.field_pin_fails (
             worker_id bigint not null,
             failed_at timestamptz not null default now())""",
        "CREATE INDEX IF NOT EXISTS idx_field_pin_fails_worker "
        "ON public.field_pin_fails (worker_id, failed_at)",
        "ALTER TABLE public.field_pin_fails ENABLE ROW LEVEL SECURITY",
    ]
    for s in stmts:
        try:
            db.execute(s)
        except Exception:
            pass
    return True


@st.cache_resource
def _ensure_security(conn_name: str) -> bool:
    """Close Supabase Security Advisor findings, once per connected project.

    Supabase exposes every table in `public` through its REST API, where the
    publishable anon key can read and write any table that has Row Level
    Security off. Tables made by schema.sql have it on, but the ones this app
    creates while running (spools snapshots, daily_concerns, project_settings,
    qc_wcs_docs) didn't - flagged "RLS Disabled in Public" (ERROR). So: switch
    RLS on for every public table that lacks it. No policies are added, so the
    API gets nothing; the app is unaffected because it connects as `postgres`,
    which bypasses RLS. Also pins set_updated_at()'s search_path ("Function
    Search Path Mutable"); now() is in pg_catalog, found even with ''.
    Built with quote_ident, not format('%I'): db.execute passes a params
    dict, so psycopg2 would read a '%' as a placeholder."""
    stmts = [
        """DO $$
           DECLARE r record;
           BEGIN
             FOR r IN SELECT c.relname
                        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
                         AND NOT c.relrowsecurity
             LOOP
               EXECUTE 'ALTER TABLE public.' || quote_ident(r.relname)
                    || ' ENABLE ROW LEVEL SECURITY';
             END LOOP;
           END $$""",
        """DO $$
           BEGIN
             IF to_regprocedure('public.set_updated_at()') IS NOT NULL THEN
               ALTER FUNCTION public.set_updated_at() SET search_path = '';
             END IF;
           END $$""",
    ]
    for s in stmts:
        try:
            db.execute(s)
        except Exception:
            pass
    return True


@st.cache_resource
def _ensure_spool_type(conn_name: str) -> bool:
    """Idempotent DDL: spools.spool_type (Straight Pipe | Fabricated Spool),
    distinguishing straight pipe from fabricated spool. Runs once per connected
    project (conn_name is part of the cache key, else a multi-project
    deployment only ever provisions whichever database happened to be
    connected first)."""
    try:
        if db.query("SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
                    "AND table_name='spools' AND column_name='spool_type'", ttl=0).empty:
            db.execute("ALTER TABLE public.spools ADD COLUMN IF NOT EXISTS spool_type text")
    except Exception:
        pass
    return True


PIN_MAX_FAILS = 5      # wrong PINs in a row ...
PIN_LOCK_MIN = 15      # ... lock that worker's scan sign-off for this long


def _pin_lock_left(worker_id: int) -> int:
    """Minutes left on a worker's PIN lockout (0 = not locked).

    Kept in the database, not session state: every QR scan opens a fresh
    session, so a per-session counter would reset on each scan. Locked once
    PIN_MAX_FAILS wrong tries fall inside the last PIN_LOCK_MIN minutes;
    no fails are logged while locked, so it lifts PIN_LOCK_MIN minutes after
    the last one."""
    r = db.query(
        f"""SELECT count(*) AS n,
                   ceil(extract(epoch FROM max(failed_at)
                        + interval '{PIN_LOCK_MIN} minutes' - now()) / 60) AS left_min
              FROM field_pin_fails
             WHERE worker_id = :w
               AND failed_at > now() - interval '{PIN_LOCK_MIN} minutes'""",
        {"w": int(worker_id)}, ttl=0,
    ).iloc[0]
    return max(1, int(r["left_min"])) if int(r["n"]) >= PIN_MAX_FAILS else 0


def _pin_fail(worker_id: int) -> int:
    """Log a wrong PIN; returns tries left before the lockout (0 = now locked)."""
    db.execute("INSERT INTO field_pin_fails (worker_id) VALUES (:w)", {"w": int(worker_id)})
    db.execute("DELETE FROM field_pin_fails WHERE failed_at < now() - interval '1 day'")
    n = int(db.query(
        f"""SELECT count(*) AS n FROM field_pin_fails WHERE worker_id = :w
              AND failed_at > now() - interval '{PIN_LOCK_MIN} minutes'""",
        {"w": int(worker_id)}, ttl=0,
    ).iloc[0]["n"])
    return max(0, PIN_MAX_FAILS - n)


def _pin_clear(worker_id: int) -> None:
    db.execute("DELETE FROM field_pin_fails WHERE worker_id = :w", {"w": int(worker_id)})


def _field_workers(trade_needed: str) -> pd.DataFrame:
    return db.query(
        """SELECT id, name, trade, coalesce(stamp_no,'') AS stamp_no, pin
             FROM field_workers
            WHERE active AND (trade = :t OR trade = 'Both')
            ORDER BY name""",
        {"t": trade_needed}, ttl=0,
    )


def _register_worker_form(*, key: str, fixed_trade: str | None = None,
                          expanded_key: str | None = None,
                          prefill_name_key: str | None = None) -> None:
    """Shared 'register a fitter / welder' form (roster page + inline on scan).

    expanded_key: session_state key the caller's st.expander reads for its
    `expanded=` state, so the box stays open across the rerun below instead
    of snapping shut.
    prefill_name_key: session_state key of a 'your name' box to pre-fill with
    the name just registered, so the worker can carry straight on.

    Outcome messages have to survive a rerun and be placed where a phone can
    actually see them. st.rerun() throws away everything rendered in the run
    that called it, and a message written after the form lands below the
    Register button - off-screen on a six-field phone form. Either way the
    form clears and nothing visibly changes, which reads as a dead button:
    a real report of "registration not saved" turned out to be a 3-digit PIN
    being rejected by a warning the user never saw. So every outcome is
    stashed and rendered on the next run, above the fields."""
    if expanded_key is not None:
        st.session_state.setdefault(expanded_key, False)

    # Every outcome (saved, rejected, failed) is stashed and shown on the NEXT
    # run, at the top of the box above the fields. Rendering it after the form
    # put it below the Register button - off-screen on a phone, where the form
    # is six fields tall - so a rejected attempt looked like a dead button.
    msg_key = f"{key}_msg"
    shown = st.session_state.pop(msg_key, None)
    if shown:
        kind, txt = shown
        {"ok": st.success, "warn": st.warning, "err": st.error}.get(kind, st.info)(txt)

    def _finish(kind: str, txt: str) -> None:
        st.session_state[msg_key] = (kind, txt)
        try:                       # server-side trail, for diagnosing by phone
            db.execute("INSERT INTO user_log (username) VALUES (:u)",
                       {"u": f"{st.session_state.get('user', '?')} "
                             f"[register {kind}] {txt[:90]}"})
        except Exception:
            pass
        st.rerun()

    with st.form(key, clear_on_submit=True):
        c = st.columns(2)
        name = c[0].text_input("Full name")
        trade = (fixed_trade if fixed_trade
                 else c[1].selectbox("Trade", ["Fitter", "Welder", "Both", "QC"]))
        c2 = st.columns(2)
        stamp = c2[0].text_input(
            "Welder No." if fixed_trade in ("Fitter", "QC")
            else "Welder No. (required for welders)",
            help="Welders only — a fitter or QC inspector can leave this blank.")
        phone = c2[1].text_input("Phone (optional)")
        c3 = st.columns(2)
        pin1 = c3[0].text_input("Choose a PIN (4-6 digits)", type="password", max_chars=6)
        pin2 = c3[1].text_input("Confirm PIN", type="password", max_chars=6)
        go = st.form_submit_button("Register", type="primary")
    if not go:
        return
    if expanded_key is not None:
        st.session_state[expanded_key] = True   # keep it open through the rerun below
    nm = (name or "").strip()
    sn = (stamp or "").strip()
    p1, p2 = (pin1 or "").strip(), (pin2 or "").strip()
    if not nm:
        _finish("warn", "Not registered — enter your full name, then tap Register again.")
    elif trade in ("Welder", "Both") and not sn:
        _finish("warn", f"Not registered — {nm} is a {trade.lower()}, so a Welder No. "
                        "is required. Fill it in and tap Register again.")
    elif not p1.isdigit():
        _finish("warn", "Not registered — the PIN must be numbers only. "
                        "Enter a 4 to 6 digit PIN and tap Register again.")
    elif not 4 <= len(p1) <= 6:
        _finish("warn", f"Not registered — your PIN is {len(p1)} digit(s). It must be "
                        "4 to 6 digits. Enter it again and tap Register.")
    elif p1 != p2:
        _finish("warn", "Not registered — the two PINs don't match. "
                        "Type the same PIN in both boxes and tap Register again.")
    else:
        try:
            db.execute(
                """INSERT INTO field_workers (name, trade, stamp_no, phone, pin)
                   VALUES (:n, :t, :s, :ph, :pin)""",
                {"n": nm, "t": trade, "s": sn,
                 "ph": phone.strip() or None, "pin": p1},
            )
            st.cache_data.clear()
            if prefill_name_key:
                st.session_state[prefill_name_key] = nm
            _log_edit("Field workers", "Register worker", f"{nm} ({trade})", 1)
            _finish("ok", f"Registered {nm} ({trade}). You can enter your name below now.")
        except Exception as e:
            if "uq_field_workers" in str(e) or "duplicate" in str(e).lower():
                _finish("err", f"{nm} is already registered as {trade} — no need to "
                               "register again, just type the name below.")
            else:
                _finish("err", f"Could not register: {e}")


def _scan_history(code: str) -> None:
    h = db.query(
        """SELECT activity,
                  coalesce(joint_no,'')    AS joint,
                  work_date,
                  coalesce(worker_name,'') AS worker,
                  coalesce(stamp_no,'')    AS "Welder No.",
                  to_char(recorded_at AT TIME ZONE 'Asia/Kuala_Lumpur',
                          'YYYY-MM-DD HH24:MI') AS recorded
             FROM field_updates WHERE qr_id = :c
            ORDER BY recorded_at""",
        {"c": code}, ttl=0,
    )
    if not h.empty:
        st.caption("Scan history for this spool")
        st.dataframe(h, use_container_width=True, hide_index=True)


def page_scan() -> None:
    st.header("📲 Scan & update")
    _ensure_qr_schema(db._conn_name())

    code = (st.query_params.get("scan")
            or st.session_state.get("pending_scan") or "").strip()
    code = st.text_input("Spool QR code", value=code,
                         help="Scanned from the phone camera, or type the code "
                              "printed under the QR.").strip().upper()
    if not code:
        st.info("Scan a spool's QR label with your phone camera, or key its code above.")
        return

    try:
        js = db.query(
            """SELECT id, joint_no, joint_size,
                      coalesce(wo_no,'')          AS wo_no,
                      coalesce(batch_no,'')       AS batch_no,
                      coalesce(iso_dwg_no,'')     AS iso_dwg_no,
                      coalesce(line_no,'')        AS line_no,
                      coalesce(iso_run_no,'')     AS iso_run_no,
                      coalesce(dwg_spool_no,'')   AS dwg_spool_no,
                      coalesce(area,'')           AS area,
                      coalesce(service,'')        AS service,
                      coalesce(material_group,'') AS material_group,
                      coalesce(paint_system,'')   AS paint_system,
                      coalesce(fitup_date,'')     AS fitup_date,
                      coalesce(welding_date,'')   AS welding_date,
                      coalesce(fitup_by,'')       AS fitup_by,
                      coalesce(welding_by,'')     AS welding_by,
                      coalesce(fitup_inspection_date,'')   AS fitup_inspection_date,
                      coalesce(welding_inspection_date,'') AS welding_inspection_date,
                      coalesce(fitup_insp_by,'')           AS fitup_insp_by,
                      coalesce(welding_insp_by,'')         AS welding_insp_by
                 FROM spools WHERE qr_id = :c
                ORDER BY joint_no""",
            {"c": code}, ttl=0,
        )
    except Exception as e:
        if "qr_id" in str(e).lower():
            st.error("This database isn't set up for QR yet. Run "
                     "**supabase/qr_feature.sql** in Supabase, then assign codes "
                     "on the **QR labels** page.")
        else:
            st.error(f"Lookup failed: {e}")
        return

    if js.empty:
        try:
            total = int(db.query("SELECT count(*) n FROM spools "
                                 "WHERE coalesce(qr_id,'')<>''", ttl=0).iloc[0]["n"])
        except Exception:
            total = 0
        if total == 0:
            st.warning("No QR codes have been assigned yet. On the **QR labels** "
                       "page (admin) click **Assign / top-up codes**, then build "
                       "and print a fresh sheet.")
        else:
            st.error(f"Code **{code}** isn't in the database ({total:,} spools do "
                     "have codes). Make sure the label came from **this** site's "
                     "QR labels page — not an older or sample sheet — or re-assign "
                     "and reprint.")
        return

    uniq = lambda col: ", ".join(sorted({x for x in js[col] if x})) or "—"
    _psize = ", ".join(sorted(
        {f"{float(x):g}" for x in js["joint_size"] if pd.notna(x)},
        key=lambda s: float(s))) or "—"
    _info = [
        ("ISO", uniq("iso_dwg_no")),
        ("SPOOL NO.", uniq("dwg_spool_no")),
        ("AREA", uniq("area")),
        ("SERVICE", uniq("service")),
        ("PIPE SIZE", _psize),
        ("RUN / ISO NO", uniq("iso_run_no")),
        ("PAINT CODE", uniq("paint_system")),
        ("WO", uniq("wo_no")),
        ("LINE", uniq("line_no")),
        ("BATCH", uniq("batch_no")),
        ("MATERIAL", uniq("material_group")),
    ]
    _rows = "".join(
        "<tr>"
        "<td style='padding:4px 16px 4px 0;color:var(--muted);font-size:.82rem;"
        "font-weight:700;letter-spacing:.06em;white-space:nowrap;"
        "vertical-align:baseline'>" + lbl + "</td>"
        "<td style='padding:4px 0;color:var(--ink);font-size:1.2rem;"
        "font-weight:700;line-height:1.35'>" + html.escape(str(val)) + "</td>"
        "</tr>"
        for lbl, val in _info
    )
    st.markdown(
        "<table style='border-collapse:collapse;margin:.1rem 0 .6rem'>"
        + _rows + "</table>",
        unsafe_allow_html=True,
    )
    _show_drawings(sorted({x for x in js["iso_dwg_no"] if x}),
                   sorted({x for x in js["iso_run_no"] if x}))

    n = len(js)
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Fit-Up", f"{int((js['fitup_date'] != '').sum())}/{n}")
    m2.metric("Welding", f"{int((js['welding_date'] != '').sum())}/{n}")
    m3.metric("Fit-Up insp.", f"{int((js['fitup_inspection_date'] != '').sum())}/{n}")
    m4.metric("Weld insp.", f"{int((js['welding_inspection_date'] != '').sum())}/{n}")

    # This page is used on a phone, so the table stays narrow: the four
    # metrics above carry inspection status, and the scan-history expander
    # below names who signed off what.
    view = js[["joint_no", "joint_size", "fitup_date", "fitup_by",
               "welding_date", "welding_by"]].copy()
    view["joint_size"] = pd.to_numeric(view["joint_size"], errors="coerce")
    view.columns = ["Joint", "Size", "Fit-Up", "Fitter", "Welding", "Welder"]
    st.dataframe(view, use_container_width=True, hide_index=True)

    # Who is updating — the activity follows their trade:
    #   Fitter -> Fit-Up,  Welder -> Welding,  Both -> choose,
    #   QC -> inspection of work a fitter/welder already recorded.
    allw = db.query(
        "SELECT id, name, trade, coalesce(stamp_no,'') AS stamp_no, pin "
        "FROM field_workers WHERE active ORDER BY name", ttl=0,
    )
    reg_off = _worker_reg_off()
    if not reg_off:
        with st.expander("➕ New fitter / welder? Register your name",
                         expanded=st.session_state.get("reg_scan_expanded", False)):
            _register_worker_form(key="reg_scan", expanded_key="reg_scan_expanded",
                                  prefill_name_key="scan_who_text")
    if allw.empty:
        st.warning("No active fitter / welder."
                   + ("" if reg_off else " Register above, then it appears here."))
        return

    # Tap-to-fill recent names - this is server-side (who last used the app,
    # not this device), so unlike a browser-remembered value it still works
    # even though a fresh QR scan opens a brand-new, blank browser tab/session
    # every time (that's why the text box itself can't "stay" pre-filled).
    recent = db.query(
        """SELECT worker_name, max(recorded_at) AS last_at
             FROM field_updates WHERE coalesce(worker_name,'') <> ''
            GROUP BY worker_name ORDER BY last_at DESC LIMIT 5""",
        ttl=15,
    )["worker_name"].tolist()
    if recent:
        st.caption("Recent")
        rc = st.columns(len(recent))
        for i, nm in enumerate(recent):
            if rc[i].button(nm, key=f"recent_{i}", use_container_width=True):
                st.session_state["scan_who_text"] = nm
                st.rerun()

    # A plain text box (not a combo/selectbox) so the phone keyboard always
    # opens; matched against the roster as you type. key= (not value=) is
    # what makes Streamlit remember what was typed across reruns in this
    # same browser tab.
    _names = allw["name"].tolist()
    q = st.text_input("Your name", key="scan_who_text",
                      placeholder="Type your name, or tap a recent name above…").strip()
    who = None
    if q:
        exact = [n for n in _names if n.lower() == q.lower()]
        matches = exact or [n for n in _names if q.lower() in n.lower()]
        if len(matches) == 1:
            who = matches[0]
            st.caption(f"✓ {who}")
        elif matches:
            who = st.radio("Which one is you?", matches, key="scan_who_pick")
        else:
            st.warning(f"No fitter/welder matches \"{q}\". Check spelling"
                       + ("." if reg_off else ", or register above."))
    if not who:
        st.info("Type your name above to continue.")
        _scan_history(code)
        return
    wrow = allw.loc[allw["name"] == who].iloc[0]
    wtrade = str(wrow["trade"])

    if wtrade == "Fitter":
        activity = "Fit-Up"
    elif wtrade == "Welder":
        activity = "Welding"
    elif wtrade == "QC":
        # QC signs off the INSPECTION of work a fitter/welder already did
        activity = st.radio("Inspection just completed",
                            ["Fit-Up inspection", "Welding inspection"],
                            horizontal=True)
    else:                                        # Both
        activity = st.radio("Activity just completed", ["Fit-Up", "Welding"],
                            horizontal=True)
    st.caption(f"**{who}** · {wtrade} → recording **{activity}**")

    # each activity: the column it fills, and the one that must already be
    # filled before it can be (you can't inspect a joint nobody has worked)
    _ACT = {
        "Fit-Up":             ("fitup_date", None),
        "Welding":            ("welding_date", "fitup_date"),
        "Fit-Up inspection":  ("fitup_inspection_date", "fitup_date"),
        "Welding inspection": ("welding_inspection_date", "welding_date"),
    }
    col, needs = _ACT[activity]
    done_word = {"fitup_date": "fitted-up", "welding_date": "welded",
                 "fitup_inspection_date": "fit-up inspected",
                 "welding_inspection_date": "welding inspected"}[col]
    if needs is None:
        elig = js.loc[js[col] == "", "joint_no"].tolist()
    else:
        elig = js.loc[(js[needs] != "") & (js[col] == ""), "joint_no"].tolist()
        pend = js.loc[js[needs] == "", "joint_no"].tolist()
        if pend:
            st.caption(f"{'Fit-Up' if needs == 'fitup_date' else 'Welding'} "
                       "needed first: " + ", ".join(map(str, pend)))
    none_msg = f"No joints on this spool are waiting to be {done_word}."

    if not elig:
        st.info(none_msg)
        _scan_history(code)
        return

    picked = st.multiselect(f"Joints to mark {activity} complete", elig, default=elig)
    pin = st.text_input("Your PIN", type="password", max_chars=6)
    wd = st.date_input("Date completed", value=_today(), format="DD/MM/YYYY", max_value=_today())

    if st.button(f"✅ Confirm {activity} for {len(picked)} joint(s)", type="primary",
                 use_container_width=True, disabled=not picked):
        wid = int(wrow["id"])
        left = _pin_lock_left(wid)
        if left:
            st.error(f"Too many wrong PINs for {who} — locked for {left} more "
                     f"minute(s). Ask an admin to unlock it on Field workers.")
            return
        if (pin or "").strip() != str(wrow["pin"]):
            tries = _pin_fail(wid)
            if tries:
                st.error(f"Wrong PIN. {tries} tr{'y' if tries == 1 else 'ies'} left "
                         f"before a {PIN_LOCK_MIN}-minute lock.")
            else:
                st.error(f"Wrong PIN. {who} is now locked for {PIN_LOCK_MIN} minutes.")
            return
        _pin_clear(wid)

        seq = f" AND coalesce({needs},'') <> '' " if needs else ""
        by_col = {"fitup_date": "fitup_by", "welding_date": "welding_by",
                  "fitup_inspection_date": "fitup_insp_by",
                  "welding_inspection_date": "welding_insp_by"}[col]
        # also stamp the welder's Welder No. onto the spool, beside
        # capping_welder_no, when it's a welding update
        extra_set = ", welder_no = :sn" if activity == "Welding" else ""
        one = (
            f"WITH upd AS ( UPDATE spools SET {col} = :d, {by_col} = :wn{extra_set} "
            f"WHERE qr_id = :c AND joint_no = :j AND coalesce({col},'') = '' {seq} "
            "RETURNING id ) "
            "INSERT INTO field_updates (spool_id, qr_id, joint_no, activity, "
            "work_date, worker_id, worker_name, stamp_no, source, app_user) "
            "SELECT id, :c, :j, :a, :d, :wid, :wn, :sn, 'qr', :au FROM upd"
        )
        b = {"d": wd.isoformat(), "c": code, "a": activity, "wid": int(wrow["id"]),
             "wn": who, "sn": (wrow["stamp_no"] or None),
             "au": st.session_state.get("user")}
        saved, skipped = [], []
        for j in picked:
            try:
                got = db.write(one, {**b, "j": j})
            except Exception as e:
                msg = str(e).lower()
                if "uq_field_updates" in msg or "duplicate key" in msg:
                    got = 0
                else:
                    st.error(f"Joint {j}: {e}")
                    continue
            (saved if got else skipped).append(str(j))
        if saved:
            st.success(f"{activity} recorded for joint(s) {', '.join(saved)} "
                       f"by {who} on {wd:%d/%m/%Y}. Terima kasih!")
        if skipped:
            st.warning("Already recorded, left as-is (no double entry): "
                       + ", ".join(skipped))
        st.cache_data.clear()
        st.rerun()

    _scan_history(code)


def _worker_reg_off() -> bool:
    """Admin switch on Field workers: temporarily no new registrations."""
    return db.get_settings().get("worker_reg_off") == "1"


def page_field_workers() -> None:
    st.header("🦺 Field workers")
    _ensure_qr_schema(db._conn_name())
    st.caption("The shop-floor roster. Fitters and welders can also self-register "
               "from the Scan & update screen; the name + PIN signs every scan.")
    is_admin = st.session_state.get("permission", "") == "all"

    st.subheader("Register")
    reg_off = _worker_reg_off()
    if is_admin:
        # temporary stop on new names - here and on the Scan & update screen
        _off = st.toggle("Disable registration (temporary)", value=reg_off,
                         help="Hides the register form here and on Scan & update. "
                              "Already-registered active workers can still scan.")
        if _off != reg_off:
            db.set_settings({"worker_reg_off": "1" if _off else ""})
            _log_edit("Field workers", "Registration " + ("disabled" if _off else "enabled"))
            st.rerun()
    if reg_off:
        st.info("Registration is disabled. An admin can switch it back on here.")
    else:
        _register_worker_form(key="reg_fw")

    st.divider()
    st.subheader("Registered")
    df = db.query(
        """SELECT id, name, trade,
                  coalesce(stamp_no,'') AS "Welder No.",
                  coalesce(phone,'')    AS phone, pin, active,
                  to_char(registered_at AT TIME ZONE 'Asia/Kuala_Lumpur',
                          'YYYY-MM-DD') AS since
             FROM field_workers ORDER BY active DESC, name""",
        ttl=0,
    )
    if df.empty:
        st.info("Nobody registered yet.")
        return
    show_pin = is_admin and st.checkbox("Show PINs", value=False)
    disp = df.drop(columns=["id"])
    if not show_pin:
        disp = disp.assign(pin="••••")
    st.dataframe(disp, use_container_width=True, hide_index=True)

    if is_admin:
        st.markdown("**Admin**")
        labels = (df["name"] + "  ·  " + df["trade"]).tolist()
        cc = st.columns([3, 1, 1, 1])
        pick = cc[0].selectbox("Worker", labels, label_visibility="collapsed")
        sel = df.iloc[labels.index(pick)]
        lock_left = _pin_lock_left(int(sel["id"]))
        if cc[3].button("🔓 Unlock PIN", use_container_width=True, disabled=not lock_left,
                        help=(f"Locked — {lock_left} min left" if lock_left
                              else "Not locked")):
            _pin_clear(int(sel["id"]))
            _log_edit("Field workers", "Unlock PIN", pick, 1)
            st.toast(f"Unlocked {sel['name']}.")
            st.rerun()
        if lock_left:
            st.warning(f"{sel['name']} is locked out of scan sign-off for "
                       f"{lock_left} more minute(s) after {PIN_MAX_FAILS} wrong PINs.")
        if cc[1].button("Toggle active", use_container_width=True):
            db.execute("UPDATE field_workers SET active = NOT active WHERE id = :i",
                       {"i": int(sel["id"])})
            _log_edit("Field workers", "Toggle active",
                      f"{pick}: active {bool(sel['active'])} → {not bool(sel['active'])}", 1)
            st.cache_data.clear()
            st.rerun()
        if cc[2].button("🗑 Delete", use_container_width=True):
            try:
                db.execute("DELETE FROM field_workers WHERE id = :i",
                           {"i": int(sel["id"])})
                _log_edit("Field workers", "Delete worker", pick, 1)
                st.cache_data.clear()
                st.rerun()
            except Exception:
                st.error("Can't delete — this worker already has scan history. "
                         "Toggle them inactive instead.")


# the fields that make one spool = one QR
# A spool = these four fields (same definition the dashboard uses). WO /
# batch / material are shown on the label but NOT part of the key - they
# can differ joint-to-joint and would otherwise split one spool into many.
_SPOOL_KEY = ("iso_dwg_no", "line_no", "iso_run_no", "dwg_spool_no")


def _qr_scope(alias: str = "") -> str:
    """Rows that get a QR label: shop spools, plus straight pipe (Spool type)
    even when it's field-run - it's still a physical piece that gets tracked
    and delivered. `alias` qualifies the columns for self-joins (s / g)."""
    p = f"{alias}." if alias else ""
    straight = f"coalesce(upper(trim({p}spool_type)) LIKE 'STRAIGHT%', false)"
    return f"({p}shop_field='S' OR {straight})"


def page_qr_labels() -> None:
    st.header("🏷️ QR labels")
    _ensure_qr_schema(db._conn_name())
    _ensure_spool_type(db._conn_name())   # _qr_scope reads spools.spool_type
    st.caption("One QR per spool (ISO dwg · line · page · dwg spool) — shop "
               "spools and every straight pipe (Spool type), shop or field. The "
               "label also prints WO / batch / material. Scanning it lists every "
               "joint on that spool to update.")

    settings = db.get_settings()
    is_admin = st.session_state.get("permission", "") == "all"
    saved_url = settings.get("app_url", "")
    if not is_admin:
        st.caption("App URL, kiosk mode and wipe & re-code are admin-only.")
    typed = saved_url if not is_admin else st.text_input(
        "App URL (goes inside every QR)", value=saved_url,
        placeholder="https://your-app.streamlit.app",
        help="Just the site address — no ?theme=… or other bits. Anything after "
             "the domain is stripped automatically.",
    )
    base = qr.clean_base(typed)               # drop any pasted ?query / #fragment
    if is_admin and base and base != typed.strip():
        st.caption(f"Will use: `{base}`")
    if is_admin and base and base != saved_url and st.button("Save app URL"):
        db.set_settings({"app_url": base})
        _log_edit("QR labels", "Save app URL", f"{saved_url or '∅'} → {base}")
        st.success(f"Saved `{base}`.")
        st.rerun()
    elif is_admin and saved_url and qr.clean_base(saved_url) != saved_url:
        st.warning(f"The saved URL has extra bits — click **Save app URL** to "
                   f"fix it to `{qr.clean_base(saved_url)}`, then rebuild the sheet.")

    # -- kiosk sign-in: bake &k=<token> into every QR so the phone never
    #    sees the login screen (auto-signs-in as a scan-only account) ------
    if is_admin:
        with st.expander("📵 Skip the login screen on the shop floor (kiosk mode)",
                         expanded=bool(settings.get("kiosk_token"))):
            st.caption("Bakes a token into every QR that auto-signs-in as the "
                       "account below — no username / password on the phone. Use it "
                       "**only** with an account that has just the shop-floor QR "
                       "grant: anyone who photographs a label can open the scan tab "
                       "as that account (each scan is still signed with the "
                       "worker's own name + PIN). Re-print the labels after you "
                       "enable or regenerate.")
            _users = db.query("SELECT username, permission FROM user_credentials "
                              "ORDER BY username", ttl=0)
            _scan_only = [u for u, p in zip(_users["username"], _users["permission"])
                          if {t.strip() for t in str(p).split(",")} == {"Field Scan"}]
            _opts = _scan_only or list(_users["username"])
            cur_user = settings.get("kiosk_user", "")
            idx = _opts.index(cur_user) if cur_user in _opts else 0
            ku = st.selectbox("Auto-sign-in as", _opts, index=idx,
                              help="Recommended: an account with only 'Shop-floor QR scan'.")
            cc = st.columns(2)
            if cc[0].button("Enable / regenerate token", type="primary"):
                db.set_settings({"kiosk_token": qr.new_code(16), "kiosk_user": ku})
                _log_edit("QR labels", "Kiosk enabled / token regenerated", f"sign in as {ku}")
                st.cache_data.clear()
                st.success("Kiosk enabled. Re-build and re-print the label sheet.")
                st.rerun()
            if settings.get("kiosk_token"):
                if cc[1].button("Disable kiosk"):
                    db.set_settings({"kiosk_token": "", "kiosk_user": ""})
                    _log_edit("QR labels", "Kiosk disabled")
                    st.cache_data.clear()
                    st.success("Kiosk disabled. Labels now open the login screen.")
                    st.rerun()
                st.info(f"Active — QRs auto-sign-in as **{settings.get('kiosk_user','?')}**.")

    kiosk_token = settings.get("kiosk_token", "")

    gcond = " AND ".join(f"coalesce(s.{c},'') = coalesce(g.{c},'')" for c in _SPOOL_KEY)
    grp = ", ".join(_SPOOL_KEY)

    stat = _q(
        f"""WITH g AS (
              SELECT {grp}, bool_or(coalesce(qr_id,'')<>'') AS coded
                FROM spools WHERE {_qr_scope()} GROUP BY {grp}
            )
            SELECT count(*) FILTER (WHERE coded)          AS have,
                   count(*) FILTER (WHERE NOT coded)      AS miss,
                   count(*)                                AS total
              FROM g""",
        ttl=0,
    ).iloc[0]
    have, miss = int(stat["have"]), int(stat["miss"])
    # joints that belong to a coded spool but have no code yet (added by re-import)
    partial = int(db.query(
        f"""SELECT count(*) n FROM spools s
             WHERE {_qr_scope('s')} AND coalesce(s.qr_id,'')=''
               AND EXISTS (SELECT 1 FROM spools g
                           WHERE {_qr_scope('g')} AND coalesce(g.qr_id,'')<>''
                             AND {gcond})""",
        ttl=0,
    ).iloc[0]["n"])

    st.write(f"Spools with a code: **{have}**  ·  without: **{miss}**"
             + (f"  ·  loose joints to top up: **{partial}**" if partial else ""))

    if (miss or partial) and st.button(
            f"Assign / top-up codes ({miss} new, {partial} joints)", type="primary"):
        filled = 0
        if partial:
            filled = db.write(
                f"""UPDATE spools s SET qr_id = x.code
                      FROM (SELECT {grp}, max(qr_id) AS code FROM spools
                             WHERE {_qr_scope()} AND coalesce(qr_id,'')<>''
                             GROUP BY {grp}) x
                     WHERE {_qr_scope('s')} AND coalesce(s.qr_id,'')=''
                       AND {" AND ".join(f"coalesce(s.{c},'')=coalesce(x.{c},'')" for c in _SPOOL_KEY)}"""
            )
        groups = _q(
            f"""SELECT {", ".join(f"coalesce({c},'') AS {c}" for c in _SPOOL_KEY)}
                  FROM spools WHERE {_qr_scope()}
                 GROUP BY {grp} HAVING bool_and(coalesce(qr_id,'')='')""",
            ttl=0,
        )
        if not groups.empty:
            cond = " AND ".join(f"coalesce({c},'') = :{c}" for c in _SPOOL_KEY)
            try:
                db.execute_many(
                    f"UPDATE spools SET qr_id = :qc "
                    f"WHERE {_qr_scope()} AND coalesce(qr_id,'')='' AND {cond}",
                    [{**{c: row[c] for c in _SPOOL_KEY}, "qc": qr.new_code()}
                     for _, row in groups.iterrows()],
                )
            except Exception as e:
                if "unique" in str(e).lower() or "uq_spools_qr_id" in str(e):
                    st.error("An old unique index on qr_id is still on the "
                             "database. Re-run **supabase/qr_feature.sql** in "
                             "Supabase, then try again.")
                    return
                raise
        _log_edit("QR labels", "Assign / top-up codes",
                  f"{len(groups)} new spool code(s), {filled} joint(s) topped up",
                  len(groups) + filled)
        st.cache_data.clear()
        st.success(f"Coded {len(groups)} new spool(s)"
                   + (f", topped up {filled} joint(s)." if filled else "."))
        st.rerun()

    if is_admin:
        with st.expander("Re-code every spool (wipe and start over)"):
            st.caption("Use this if the codes were built with a different spool "
                       "grouping (e.g. one QR per joint). It clears every shop / "
                       "straight-pipe qr_id and assigns one fresh code per spool. Scan history stays "
                       "readable but stops linking to the joint. Re-print afterwards.")
            if st.button("♻ Wipe & re-code all shop + straight-pipe spools"):
                try:
                    db.execute("DROP INDEX IF EXISTS public.uq_spools_qr_id")
                except Exception:
                    pass
                db.write(f"UPDATE spools SET qr_id = NULL WHERE {_qr_scope()}")
                fresh = db.query(
                    f"""SELECT {", ".join(f"coalesce({c},'') AS {c}" for c in _SPOOL_KEY)}
                          FROM spools WHERE {_qr_scope()} GROUP BY {grp}""",
                    ttl=0,
                )
                cond = " AND ".join(f"coalesce({c},'') = :{c}" for c in _SPOOL_KEY)
                db.execute_many(
                    f"UPDATE spools SET qr_id = :qc "
                    f"WHERE {_qr_scope()} AND coalesce(qr_id,'')='' AND {cond}",
                    [{**{c: row[c] for c in _SPOOL_KEY}, "qc": qr.new_code()}
                     for _, row in fresh.iterrows()],
                )
                _log_edit("QR labels", "Wipe & re-code all spools",
                          f"{len(fresh)} spool(s) given fresh codes", len(fresh))
                st.cache_data.clear()
                st.success(f"Re-coded {len(fresh)} spool(s). Rebuild and re-print.")
                st.rerun()

    st.divider()
    st.subheader("Print sheet")
    scope = st.radio("Which spools",
                     ["By work order", "By batch", "By ISO drawing",
                      "Straight pipe only", "All (shop + straight pipe)"],
                     horizontal=True)
    filt, params = "", {}
    if scope == "Straight pipe only":
        filt = f"AND {_IS_STRAIGHT_SQL}"
    _pick_from = lambda c: _q(
        f"SELECT DISTINCT {c} v FROM spools WHERE {_qr_scope()} "
        f"AND coalesce({c},'')<>'' ORDER BY 1", ttl=0)["v"].tolist()
    if scope == "By work order":
        params = {"v": st.selectbox("WO no", _pick_from("wo_no"))}
        filt = "AND wo_no = :v"
    elif scope == "By batch":
        params = {"v": st.selectbox("Batch no", _pick_from("batch_no"))}
        filt = "AND batch_no = :v"
    elif scope == "By ISO drawing":
        params = {"v": st.selectbox("ISO DWG NO", _pick_from("iso_dwg_no"))}
        filt = "AND iso_dwg_no = :v"

    rows = _q(
        f"""SELECT qr_id,
                   string_agg(DISTINCT nullif(wo_no,''), ', ')          AS wo,
                   string_agg(DISTINCT nullif(batch_no,''), ', ')       AS batch,
                   string_agg(DISTINCT nullif(iso_dwg_no,''), ', ')     AS iso,
                   string_agg(DISTINCT nullif(line_no,''), ', ')        AS line,
                   string_agg(DISTINCT nullif(iso_run_no,''), ', ')     AS page,
                   string_agg(DISTINCT nullif(dwg_spool_no,''), ', ')   AS spool,
                   string_agg(DISTINCT nullif(area,''), ', ')           AS area,
                   string_agg(DISTINCT nullif(service,''), ', ')        AS service,
                   string_agg(DISTINCT nullif(material_group,''), ', ') AS material,
                   string_agg(DISTINCT nullif(paint_system,''), ', ')   AS paint,
                   to_char(max(joint_size), 'FM999990.###')             AS size,
                   count(*)                                              AS joints
              FROM spools
             WHERE {_qr_scope()} AND coalesce(qr_id,'')<>'' {filt}
             GROUP BY qr_id
             ORDER BY 4, 7""",
        params, ttl=0,
    )
    st.write(f"{len(rows)} label(s) ready — PDF is one sticker per page "
             f"({qr.LABEL_W_CM} × {qr.LABEL_H_CM} cm). Print at 100% / actual size.")

    if not rows.empty and st.button("Build label PDF", type="primary"):
        if not base:
            st.warning("Set the App URL first — without it the QR codes open nothing.")
        else:
            try:
                pdf = qr.labels_pdf(rows.to_dict("records"), base,
                                    kiosk_token=kiosk_token)
                st.download_button("⬇ Download labels (PDF)", pdf,
                                   file_name=f"qr_labels_{reports.stamp()}.pdf",
                                   mime="application/pdf", type="primary")
            except ModuleNotFoundError:
                st.error("The server doesn't have the 'qrcode' package yet. Add "
                         "`qrcode[pil]` to requirements.txt and redeploy.")


def page_delivery() -> None:
    st.header("Delivery")
    _ensure_spool_type(db._conn_name())   # the worklist reads spools.spool_type
    perm = st.session_state.get("permission", "")

    modes = []
    if perm == "all" or "Painting Delivery" in perm:
        modes.append("Painting delivery")
    if perm == "all" or "Site Delivery" in perm:
        modes.append("Site delivery")
    if not modes:
        st.warning("Needs 'Painting Delivery' or 'Site Delivery' permission.")
        return
    mode = st.radio("What to update", modes, horizontal=True)
    _delivery_worklist("painting" if mode == "Painting delivery" else "site")


def _delivery_worklist(kind: str) -> None:
    painting = kind == "painting"
    do_col, dt_col = (("delivery_order_no", "delivery_date") if painting
                      else ("site_do_no", "site_delivery_date"))
    do_label = "Painting DO no" if painting else "Site DO no"
    verb = "painting delivery" if painting else "site delivery"

    if painting:
        st.caption("Spools that **need painting** (Paint status = Yes) and haven't "
                   "been sent yet. Paint status ≠ Yes = no painting, not shown here.")
        pending_cond = "needs_paint AND NOT any_paint_sent"
    else:
        st.caption("Spools ready for **site**: already sent to painting **or** no "
                   "painting needed (Paint status ≠ Yes), and not yet sent to site.")
        pending_cond = "NOT any_site_sent AND (any_paint_sent OR NOT needs_paint)"

    only_welded = st.toggle("Only welding-complete spools", value=True,
                            help="Straight pipe doesn't need welding to be ready, so it "
                                 "always shows regardless of this toggle.")
    where_welded = "AND (is_straight OR all_welded)" if only_welded else ""

    # narrow a long worklist down before ticking
    fc = st.columns(2)
    f_iso = fc[0].multiselect("Filter ISO DWG NO", _distinct(db._conn_name(), "iso_dwg_no", _naec_only()),
                              key=f"{kind}_f_iso")
    f_spool = fc[1].multiselect("Filter DWG SPOOL NO", _distinct(db._conn_name(), "dwg_spool_no", _naec_only()),
                                key=f"{kind}_f_spool")
    where_filter, fparams = "", {}
    if f_iso:
        where_filter += " AND iso_dwg_no = ANY(:f_iso)"
        fparams["f_iso"] = f_iso
    if f_spool:
        where_filter += " AND dwg_spool_no = ANY(:f_spool)"
        fparams["f_spool"] = f_spool
    df = _q(
        f"""
        WITH base AS (
            -- aggregated over EVERY row of the spool first, then filtered below -
            -- filtering rows before aggregating (the old query's WHERE {{pending}}
            -- before GROUP BY) let one odd joint's row silently drop other joints
            -- out of the "all welded" / delivered checks for the whole spool.
            SELECT trim(iso_dwg_no) AS iso_dwg_no, trim(line_no) AS line_no,
                   trim(iso_run_no) AS iso_run_no, trim(dwg_spool_no) AS dwg_spool_no,
                   coalesce(max(nullif(trim(paint_system),'')),'')        AS paint_system,
                   max(nullif(trim(delivery_date),''))                   AS painting_date,
                   coalesce(max(nullif(trim(irn_report_no),'')),'')      AS irn_report_no,
                   -- counted over the shop side only for a fabricated spool,
                   -- the same scope as all_welded below: its field tie-in
                   -- joints aren't part of what's being delivered from the
                   -- shop, so they mustn't inflate the row or the selection
                   -- total. Straight pipe can be field-run, so it counts whole.
                   count(*) FILTER (WHERE shop_field='S'
                                       OR {_IS_STRAIGHT_SQL})              AS joints,
                   round(sum(joint_size) FILTER (WHERE shop_field='S'
                                       OR {_IS_STRAIGHT_SQL})::numeric, 2) AS dia_inch,
                   bool_or(shop_field='S')                                AS any_shop,
                   bool_or(coalesce(trim(delivery_date),'')<>'')          AS any_paint_sent,
                   bool_or(coalesce(trim(site_delivery_date),'')<>'')     AS any_site_sent,
                   bool_or(upper(trim(coalesce(paint_status,''))) = 'YES') AS needs_paint,
                   -- explicit spool_type wins, first non-blank in id order when a
                   -- spool's joints disagree; blank counts as Fabricated Spool
                   -- (mirrors reports._is_straight_pipe)
                   coalesce(
                     upper(trim(
                       (array_agg(nullif(trim(spool_type), '') ORDER BY id)
                          FILTER (WHERE nullif(trim(spool_type), '') IS NOT NULL))[1]
                     )) LIKE 'STRAIGHT%',
                     false
                   )                                                     AS is_straight,
                   -- fabricated (non-straight) spools only need their SHOP-side
                   -- joints welded, same as classify() (sdf[shop_field=='S']) -
                   -- a field-side tie-in joint with no dates shouldn't block it
                   coalesce(bool_and(coalesce(trim(welding_date),'')<>'')
                            FILTER (WHERE shop_field='S'), false)         AS all_welded
            FROM spools
            -- iso_dwg_no / dwg_spool_no are part of the group key, so filtering
            -- on them here can't partially drop a spool's joints
            WHERE 1=1 {where_filter}
            -- trimmed, like classify()'s spool_key, so stray whitespace on one
            -- joint's row doesn't split one physical spool into two groups here
            GROUP BY trim(iso_dwg_no), trim(line_no), trim(iso_run_no), trim(dwg_spool_no)
        )
        SELECT iso_dwg_no, line_no, iso_run_no AS page_no, dwg_spool_no,
               CASE WHEN is_straight THEN 'Straight Pipe' ELSE 'Fabricated Spool' END
                                                                    AS spool_type,
               irn_report_no, paint_system, painting_date, joints, dia_inch,
               (is_straight OR all_welded) AS welded
        FROM base
        WHERE (any_shop OR is_straight) AND ({pending_cond}) {where_welded}
        ORDER BY 1,2,3,4
        """,
        fparams,
        ttl=0,
    )
    if df.empty:
        st.success(f"Nothing pending {verb}.")
    else:
        df["dia_inch"] = df["dia_inch"].astype(float)
        df["joints"] = df["joints"].astype(int)
        tick_all = st.checkbox(f"Tick all {len(df)} spool(s) listed", key=f"{kind}_all")
        df.insert(0, "Send", tick_all)

        edited = st.data_editor(
            df, hide_index=True, use_container_width=True, key=f"{kind}_worklist",
            column_config={"Send": st.column_config.CheckboxColumn("Send", default=False)},
            disabled=[c for c in df.columns if c != "Send"],
        )
        picked = edited[edited["Send"]]
        st.write(f"**{len(picked)}** spool(s) selected · "
                 f"**{picked['dia_inch'].sum():,.2f}** dia-inch · "
                 f"**{int(picked['joints'].sum())}** joint(s)")

        c = st.columns(2)
        do_no = c[0].text_input(do_label, key=f"{kind}_do")
        d = c[1].date_input("Delivery date", value=_today(), format="YYYY-MM-DD", max_value=_today())
        confirm = st.checkbox(f"Confirm — record {verb} for the ticked spools",
                              key=f"{kind}_confirm")
        if st.button(f"Record {verb}", type="primary", disabled=not confirm):
            if picked.empty or not do_no.strip():
                st.warning("Tick at least one spool and enter a DO no.")
                return
            db.execute_many(
                f"""UPDATE spools SET {do_col}=:do, {dt_col}=:d
                    WHERE trim(iso_dwg_no)=:i AND trim(line_no)=:l
                      AND trim(iso_run_no)=:p AND trim(dwg_spool_no)=:s""",
                [{"do": do_no.strip(), "d": d.isoformat(), "i": r.iso_dwg_no,
                  "l": r.line_no, "p": r.page_no, "s": r.dwg_spool_no}
                 for r in picked.itertuples()],
            )
            _log_edit("Delivery", f"Record {verb}",
                      f"{do_col} → {do_no.strip()}, {dt_col} → {d.isoformat()}: " + "; ".join(
                          f"{r.iso_dwg_no} / line {r.line_no} / {_ekey(r.page_no, r.dwg_spool_no)}"
                          for r in picked.itertuples()), len(picked))
            st.cache_data.clear()
            # Disarm before the rerun. "Tick all", the DO box and Confirm are
            # all keyed, so they'd otherwise come back still set - the next
            # worklist would render with every remaining spool pre-ticked and
            # the Record button live, one stray tap from stamping the lot.
            for _k in (f"{kind}_all", f"{kind}_do", f"{kind}_confirm",
                       f"{kind}_worklist"):
                st.session_state.pop(_k, None)
            st.success(f"Recorded {verb} DO {do_no.strip()} for {len(picked)} spool(s).")
            st.rerun()

    with st.expander(f"Already sent ({'painting' if painting else 'site'})"):
        st.dataframe(
            _q(
                f"""SELECT iso_dwg_no, line_no, iso_run_no AS page_no, dwg_spool_no,
                           CASE WHEN bool_or({_IS_STRAIGHT_SQL}) THEN 'Straight Pipe'
                                ELSE 'Fabricated Spool' END       AS spool_type,
                           coalesce(max(nullif(trim(irn_report_no),'')),'') AS irn_report_no,
                           max({do_col}) AS do_no, max({dt_col}) AS date,
                           count(*) AS joints
                    FROM spools
                    WHERE (shop_field='S' OR {_IS_STRAIGHT_SQL})
                      AND coalesce(trim({dt_col}),'')<>''
                    GROUP BY 1,2,3,4 ORDER BY 8 DESC, 1""",
                ttl=0,
            ),
            use_container_width=True, hide_index=True,
        )


@st.cache_data(ttl=120)
def _distinct(conn_name: str, col: str, naec: bool) -> list:   # conn_name / naec key the cache
    return [x for x in db.query(_scoped(
        f"SELECT DISTINCT {col} FROM spools WHERE coalesce(trim({col}::text),'')<>'' "
        f"ORDER BY 1", naec), ttl=120)[col].tolist()]


@st.cache_data(ttl=30)
def _all_spools(conn_name: str, naec: bool) -> pd.DataFrame:   # conn_name / naec key the cache
    return db.query(_scoped("SELECT * FROM spools", naec), ttl=30)


@st.cache_data(ttl=600, show_spinner="Classifying spools & building exports…")
def _classify_payload(conn_name: str, naec: bool):
    """conn_name and naec key the cache. Heavy work (classify + two formatted xlsx workbooks) done once, cached.
    Cleared by st.cache_data.clear() after any spools import/restore."""
    full = db.query("SELECT * FROM spools", ttl=600)
    df = db.query(_scoped("SELECT * FROM spools", True), ttl=600) if naec else full
    classified = reports.classify(df)
    preview = classified[[c for c in reports._CLASSIFIED_COLS if c in classified.columns]]
    return (
        reports.summarize(classified),
        preview,
        reports.build_classified_xlsx(df),
        reports.build_master_xlsx(full),      # every scope: it gets re-imported
        int(len(df)),
        datetime.now(MYT),
    )


def page_reports() -> None:
    st.header("Classified report & master database")
    _ensure_spool_type(db._conn_name())
    summary, preview, x_classified, x_master, nrows, built = _classify_payload(db._conn_name(), _naec_only())
    n_spools = int(summary["Pipe Spools"].sum()) if not summary.empty else 0

    top = st.columns([4, 1], vertical_alignment="center")
    top[0].caption(f"**{n_spools:,}** pipe spools · **{nrows:,}** joint rows · built "
                   f"{built:%d %b %Y, %H:%M} MYT — refreshes every 10 min, or "
                   "rebuild now for the latest updates.")
    if top[1].button("Rebuild", icon=":material/refresh:", use_container_width=True):
        _classify_payload.clear()
        st.rerun()

    # downloads first: they're what this page is for
    ts = reports.stamp()
    _XL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    c1, c2 = st.columns(2)
    for col, title, desc, data, fname in (
        (c1, ":material/summarize: Classified report",
         "Spool status per pipe spool, ready to send: **Summary**, **Shop and Field**, "
         "**Under Fabrication Summary**, **All Spools**, **Pipe Spool Summary** and "
         "one sheet per status.",
         x_classified, f"classified_spools_{ts}.xlsx"),
        (c2, ":material/database: Master database",
         "Every joint in the database with report headers, in the desktop app's "
         "column order — for backup, re-import or sharing the full data.",
         x_master, f"spool_tracking_{ts}.xlsx"),
    ):
        # button straight under the title, so both line up whatever the
        # length of the description beneath
        with col.container(border=True):
            st.markdown(f"#### {title}")
            st.download_button("Download .xlsx", data=data, file_name=fname, mime=_XL,
                               icon=":material/download:", type="primary",
                               use_container_width=True)
            st.markdown(desc)
            st.caption(f"`{fname}`")

    st.subheader("Spool status summary")
    t_, c_ = st.columns([3, 2])
    t_.dataframe(
        summary, use_container_width=True, hide_index=True,
        column_config={
            "Dia-Inch": st.column_config.NumberColumn(format="%.2f"),
            "% Spools": st.column_config.NumberColumn(format="%.1f%%"),
            "% Dia-Inch": st.column_config.NumberColumn(format="%.1f%%"),
        },
    )
    c_.bar_chart(summary.set_index("Spool Status")["Pipe Spools"], height=260)

    with st.expander("Preview: classified rows"):
        st.dataframe(preview, use_container_width=True, hide_index=True)

_WCS_DDL = """
CREATE TABLE IF NOT EXISTS qc_wcs_docs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    filename    text NOT NULL, mime text, size_bytes bigint, data bytea NOT NULL,
    note text, uploaded_by text,
    uploaded_at timestamptz NOT NULL DEFAULT now()
)
"""
_WCS_MAX_MB = 25


@st.cache_data(ttl=600, show_spinner="Fetching document…")
def _wcs_bytes(conn_name: str, doc_id: int) -> bytes:   # conn_name: per-project cache
    # raw engine, not db.query() — Streamlit's SQL-connection cache can't
    # serialize a DataFrame that holds a bytea column.
    from sqlalchemy import text as _t
    with db.engine().connect() as cx:
        row = cx.execute(_t("SELECT data FROM qc_wcs_docs WHERE id = :i"),
                         {"i": doc_id}).first()
    return bytes(row[0]) if row and row[0] is not None else b""


def page_qc_wcs() -> None:
    st.header("QC WCS documents")
    perm = st.session_state.get("permission", "")
    can_upload = perm == "all" or "QC WCS" in perm

    from sqlalchemy import text as _t
    with db.engine().begin() as cx:
        cx.execute(_t(_WCS_DDL))
        cx.execute(_t("ALTER TABLE qc_wcs_docs ENABLE ROW LEVEL SECURITY"))

    if can_upload:
        with st.form("wcs_upload", clear_on_submit=True):
            files = st.file_uploader(
                "Add document(s)", accept_multiple_files=True,
                type=["pdf", "xlsx", "xls", "docx", "doc", "jpg", "jpeg", "png",
                      "zip", "csv", "txt"],
            )
            note = st.text_input("Note / reference (optional)")
            go = st.form_submit_button("⬆  Upload", type="primary",
                                       use_container_width=True)
        if go:
            if not files:
                st.warning("Choose at least one file.")
            else:
                ok = 0
                for f in files:
                    b = f.getvalue()
                    if len(b) > _WCS_MAX_MB * 1024 * 1024:
                        st.error(f"{f.name}: {len(b)/1e6:.1f} MB exceeds the "
                                 f"{_WCS_MAX_MB} MB limit — skipped.")
                        continue
                    db.execute(
                        """INSERT INTO qc_wcs_docs
                             (filename, mime, size_bytes, data, note, uploaded_by)
                           VALUES (:fn, :mt, :sz, :dt, :nt, :ub)""",
                        {"fn": f.name, "mt": f.type, "sz": len(b), "dt": b,
                         "nt": note.strip() or None, "ub": st.session_state["user"]},
                    )
                    ok += 1
                if ok:
                    _log_edit("QC WCS", "Upload", f"{ok} file(s)"
                              + (f" · note: {note.strip()}" if note.strip() else ""), ok)
                    st.cache_data.clear()
                    st.success(f"Uploaded {ok} file(s) — time-stamped "
                               f"{pd.Timestamp.now(tz='Asia/Kuala_Lumpur'):%Y-%m-%d %H:%M} MYT.")
                    st.rerun()
    else:
        st.caption("Download only — needs the **QC WCS uploads** grant to add documents.")

    meta = db.query(
        """SELECT id, filename, coalesce(note,'') AS note,
                  coalesce(uploaded_by,'') AS uploaded_by,
                  to_char(uploaded_at AT TIME ZONE 'Asia/Kuala_Lumpur',
                          'YYYY-MM-DD HH24:MI') AS uploaded_at,
                  size_bytes
           FROM qc_wcs_docs ORDER BY uploaded_at DESC, id DESC""",
        ttl=0,
    )
    st.subheader(f"Documents ({len(meta)})")
    if meta.empty:
        st.info("No documents uploaded yet.")
        return

    q = st.text_input("Filter by file name")
    view = meta[meta["filename"].str.contains(q.strip(), case=False, na=False)] if q.strip() else meta

    disp = view.assign(size=(view["size_bytes"] / 1024).round(0).astype("Int64").astype(str) + " KB")
    st.dataframe(
        disp[["filename", "note", "uploaded_by", "uploaded_at", "size"]],
        use_container_width=True, hide_index=True,
        column_config={"uploaded_at": st.column_config.TextColumn("uploaded (date & time)")},
    )

    st.subheader("Download")
    if view.empty:
        st.caption("No match.")
        return
    sel = st.selectbox(
        "Document", view["id"].tolist(),
        format_func=lambda i: view.loc[view["id"] == i, "filename"].iloc[0],
    )
    row = view[view["id"] == sel].iloc[0]
    st.download_button(
        f"⬇  Download  {row['filename']}", data=_wcs_bytes(db._conn_name(), int(sel)),
        file_name=row["filename"], mime="application/octet-stream",
        type="primary", use_container_width=True,
    )
    st.caption(f"Uploaded by **{row['uploaded_by'] or '—'}** on **{row['uploaded_at']}** · "
               f"{int(row['size_bytes'] / 1024):,} KB")
    if can_upload and st.button(f"🗑  Delete  {row['filename']}"):
        db.execute("DELETE FROM qc_wcs_docs WHERE id = :i", {"i": int(sel)})
        _log_edit("QC WCS", "Delete document", str(row["filename"]), 1)
        st.cache_data.clear()
        st.success(f"Deleted {row['filename']}.")
        st.rerun()


# ------------------------------------------------------------ ISO drawings
# PDFs per ISO DWG NO (several sheets allowed), stored in the database (same approach as QC WCS),
# shown on Scan & update so the shop floor can see the drawing from the QR.
_DWG_MAX_MB = 25


@st.cache_resource
def _ensure_dwg_table(conn_name: str) -> bool:
    """Create iso_drawings once per project; RLS only when not already on
    (ALTER TABLE's exclusive lock would otherwise queue behind readers)."""
    from sqlalchemy import text as _t
    with db.engine().begin() as cx:
        cx.execute(_t("""CREATE TABLE IF NOT EXISTS public.iso_drawings (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            iso_dwg_no  text NOT NULL,
            filename    text NOT NULL,
            size_bytes  bigint,
            data        bytea NOT NULL,
            uploaded_by text,
            uploaded_at timestamptz NOT NULL DEFAULT now())"""))
        cx.execute(_t("CREATE INDEX IF NOT EXISTS idx_iso_drawings_iso "
                      "ON public.iso_drawings (iso_dwg_no)"))
        if not cx.execute(_t("SELECT relrowsecurity FROM pg_class WHERE oid = "
                             "'public.iso_drawings'::regclass")).scalar():
            cx.execute(_t("ALTER TABLE public.iso_drawings ENABLE ROW LEVEL SECURITY"))
    return True


def _norm_key(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())


def _iso_parts(name: str) -> list[str]:
    """The drawings behind an ISO DWG NO. A tie-in joint sits on two, written
    10"-P75561-A1A1-CS/16"-P75560-A1A1-CS; a plain name is its own only part."""
    parts = [p.strip() for p in str(name).split("/")]
    # a slash inside one number (3/4"-...) leaves a stub: not a tie-in
    return parts if all(len(_norm_key(p)) >= 6 for p in parts) else [str(name)]


def _sheets_for(runs: list[str], n_pages: int) -> list[int]:
    """Sheet numbers (1-based) of an n-page drawing that the ISO RUN NO values
    name: '1 OF 1/6 OF 6' is sheet 6 of a 6-page file, sheet 1 of a 1-page one."""
    found = {(int(a), int(b)) for r in runs
             for a, b in re.findall(r"(\d+)\s*OF\s*(\d+)", str(r).upper())}
    return sorted(a for a, b in found if b == n_pages and 1 <= a <= n_pages)


def _match_iso(filename: str, isos: list[str]) -> str | None:
    """The ISO DWG NO a file name contains (ignoring spaces, dashes, quotes,
    case); the longest wins, so 'P7556' doesn't beat 'P75561'."""
    f = _norm_key(filename.rsplit(".", 1)[0])
    hits = [i for i in isos if _norm_key(i) and _norm_key(i) in f]
    return max(hits, key=lambda i: len(_norm_key(i))) if hits else None


@st.cache_data(ttl=600, show_spinner="Fetching drawing…")
def _dwg_bytes(conn_name: str, dwg_id: int) -> bytes:
    # raw engine: the SQL-connection cache can't serialize a bytea DataFrame
    from sqlalchemy import text as _t
    with db.engine().connect() as cx:
        row = cx.execute(_t("SELECT data FROM iso_drawings WHERE id = :i"),
                         {"i": dwg_id}).first()
    return bytes(row[0]) if row and row[0] is not None else b""


@st.cache_data(ttl=600, show_spinner="Rendering drawing…")
def _dwg_images(conn_name: str, dwg_id: int, max_pages: int = 4,
                runs: tuple[str, ...] = ()) -> list[tuple[int, bytes]]:
    """PDF pages as (page number, PNG) - phones don't show an embedded PDF, but
    an image opens full-screen and pinch-zooms. With `runs` (ISO RUN NO), only
    the sheets they name; the first max_pages when none fits this file.
    Empty if PyMuPDF isn't installed."""
    try:
        import fitz
    except ImportError:
        return []
    out = []
    with fitz.open(stream=_dwg_bytes(conn_name, dwg_id), filetype="pdf") as doc:
        pages = (_sheets_for(list(runs), len(doc))
                 or range(1, min(len(doc), max_pages) + 1))
        for n in pages:
            out.append((n, doc[n - 1].get_pixmap(dpi=150).tobytes("png")))
    return out


def _show_drawings(isos: list[str], runs: list[str] | None = None) -> None:
    """Drawing viewer for the Scan & update page (collapsed - saves phone data)."""
    _ensure_dwg_table(db._conn_name())
    isos = sorted({p for i in isos if i for p in [i, *_iso_parts(i)]})
    if not isos:
        return
    d = db.query(
        "SELECT id, iso_dwg_no, filename FROM iso_drawings "
        "WHERE iso_dwg_no = ANY(:i) ORDER BY iso_dwg_no, filename", {"i": isos}, ttl=30)
    with st.expander(f"📄 ISO drawing ({len(d)})" if len(d) else
                     "📄 ISO drawing — none uploaded"):
        if d.empty:
            st.caption("No drawing uploaded for this ISO yet (admin: **ISO "
                       "drawings** page).")
            return
        cn = db._conn_name()
        for _, r in d.iterrows():
            imgs = _dwg_images(cn, int(r["id"]), runs=tuple(sorted(runs or [])))
            for n, png in imgs:
                st.image(png, use_container_width=True,
                         caption=f"{r['filename']} · page {n}"
                                 " — tap ⛶ for full screen, pinch to zoom")
            st.download_button(f"⬇ Open PDF  {r['filename']}",
                               _dwg_bytes(cn, int(r["id"])),
                               file_name=r["filename"], mime="application/pdf",
                               key=f"dwg_dl_{r['id']}", use_container_width=True)


def page_iso_drawings() -> None:
    st.header("ISO drawings")
    _ensure_dwg_table(db._conn_name())
    is_admin = st.session_state.get("permission", "") == "all"
    st.caption("PDFs per ISO DWG NO — an ISO can have several (sheets, "
               "details). Scanning a spool QR shows them all on Scan & update. "
               "Uploading a file with the same name as one already on that ISO "
               "replaces it (new revision); a different name is added.")

    isos = db.query("SELECT DISTINCT iso_dwg_no v FROM spools "
                    "WHERE coalesce(iso_dwg_no,'')<>'' ORDER BY 1", ttl=60)["v"].tolist()
    # a tie-in name (A/B) shows the drawings of A and B, so list those instead
    isos = sorted({p for i in isos for p in _iso_parts(i)})

    if is_admin:
        with st.form("dwg_upload", clear_on_submit=True):
            files = st.file_uploader("Drawing PDF(s) — file name must contain the "
                                     "ISO DWG NO", type=["pdf"],
                                     accept_multiple_files=True)
            force = st.selectbox("ISO DWG NO", ["(match from file name)"] + isos,
                                 help="Pick an ISO to attach ALL the selected "
                                      "files to it, whatever their names.")
            go = st.form_submit_button("⬆ Upload", type="primary",
                                       use_container_width=True)
        if go and files:
            ok, skipped = [], []
            for f in files:
                b = f.getvalue()
                iso = (force if force != "(match from file name)"
                       else _match_iso(f.name, isos))
                if not iso:
                    skipped.append(f"{f.name} — no ISO DWG NO found in the name")
                    continue
                if len(b) > _DWG_MAX_MB * 1024 * 1024:
                    skipped.append(f"{f.name} — over {_DWG_MAX_MB} MB")
                    continue
                db.transaction([
                    ("DELETE FROM iso_drawings WHERE iso_dwg_no = :i "
                     "AND lower(filename) = lower(:fn)", {"i": iso, "fn": f.name}),
                    ("""INSERT INTO iso_drawings (iso_dwg_no, filename, size_bytes,
                                                  data, uploaded_by)
                        VALUES (:i, :fn, :sz, :dt, :ub)""",
                     {"i": iso, "fn": f.name, "sz": len(b), "dt": b,
                      "ub": st.session_state.get("user")}),
                ])
                ok.append(f"{f.name} → {iso}")
            if ok:
                _log_edit("ISO drawings", "Upload", "; ".join(ok), len(ok))
            st.cache_data.clear()
            if ok:
                st.success("Uploaded:\n\n" + "\n\n".join(ok))
            if skipped:
                st.warning("Skipped:\n\n" + "\n\n".join(skipped))
    else:
        st.caption("View only — an admin uploads drawings.")

    meta = db.query(
        """SELECT id, iso_dwg_no, filename, coalesce(uploaded_by,'') AS uploaded_by,
                  to_char(uploaded_at AT TIME ZONE 'Asia/Kuala_Lumpur',
                          'YYYY-MM-DD HH24:MI') AS uploaded_at, size_bytes
             FROM iso_drawings ORDER BY iso_dwg_no, filename""", ttl=0)
    have = set(meta["iso_dwg_no"])
    st.subheader(f"Drawings ({len(meta)} files · {len(have & set(isos))} of {len(isos)} ISOs)")
    missing = [i for i in isos if i not in have]
    if missing:
        with st.expander(f"ISOs without a drawing ({len(missing)})"):
            st.write(", ".join(missing))
    if meta.empty:
        return
    q = st.text_input("Filter by ISO / file name")
    view = (meta[meta["iso_dwg_no"].str.contains(q, case=False, regex=False)
                 | meta["filename"].str.contains(q, case=False, regex=False)]
            if q.strip() else meta)
    st.dataframe(view.assign(size=(view["size_bytes"] / 1024).round(0)
                             .astype("Int64").astype(str) + " KB")
                 [["iso_dwg_no", "filename", "uploaded_by", "uploaded_at", "size"]],
                 use_container_width=True, hide_index=True)
    if view.empty:
        return
    sel = st.selectbox("Drawing", view["id"].tolist(),
                       format_func=lambda i: "  ·  ".join(
                           view.loc[view["id"] == i, ["iso_dwg_no", "filename"]].iloc[0]))
    row = view[view["id"] == sel].iloc[0]
    cn = db._conn_name()
    for _, png in _dwg_images(cn, int(sel), max_pages=20):
        st.image(png, use_container_width=True)
    st.download_button(f"⬇ Download {row['filename']}", _dwg_bytes(cn, int(sel)),
                       file_name=row["filename"], mime="application/pdf")
    if is_admin and st.button(f"🗑 Delete {row['filename']}"):
        db.execute("DELETE FROM iso_drawings WHERE id = :i", {"i": int(sel)})
        _log_edit("ISO drawings", "Delete drawing", f"{row['iso_dwg_no']} · {row['filename']}", 1)
        st.cache_data.clear()
        st.rerun()


def _upsert_inventory(df: pd.DataFrame) -> tuple[int, int]:
    """For each row: update the matching item (by item code + material +
    size + sch/rating) to the file's quantity, or insert it if new.
    Returns (updated, inserted)."""
    updated = inserted = 0
    for _, row in df.iterrows():
        params = {
            "ic": row.get("item_code"), "mg": row.get("material_grade"),
            "sz": row.get("size"), "sr": row.get("sch_rating"),
            "pn": row.get("part_name"), "de": row.get("description"),
            "qty": float(row.get("quantity") or 0),
        }
        n = db.write(
            """UPDATE inventory SET quantity = :qty,
                      part_name = coalesce(:pn, part_name),
                      description = coalesce(:de, description),
                      updated_at = now()
               WHERE coalesce(item_code,'')      = coalesce(:ic,'')
                 AND coalesce(material_grade,'')  = coalesce(:mg,'')
                 AND coalesce(size,'')            = coalesce(:sz,'')
                 AND coalesce(sch_rating,'')      = coalesce(:sr,'')""",
            params,
        )
        if n:
            updated += 1
        else:
            db.execute(
                """INSERT INTO inventory
                     (item_code, material_grade, size, sch_rating, part_name,
                      description, quantity)
                   VALUES (:ic, :mg, :sz, :sr, :pn, :de, :qty)""",
                params,
            )
            inserted += 1
    return updated, inserted


@st.cache_resource
def _ensure_bom_wo_no(conn_name: str) -> bool:
    """Idempotent DDL: bom.wo_no, added later than the rest of bom. Runs
    once per connected project (conn_name is part of the cache key, else a
    multi-project deployment only ever provisions whichever database
    happened to be connected first)."""
    try:
        db.execute("ALTER TABLE public.bom ADD COLUMN IF NOT EXISTS wo_no text")
        db.execute("CREATE INDEX IF NOT EXISTS idx_bom_wo_no ON public.bom (wo_no)")
    except Exception:
        pass
    return True


_CONCERN_CATEGORIES = ["Material", "Manpower", "Equipment", "Quality", "Schedule",
                       "ISO Drawing", "Other"]


@st.cache_resource
def _ensure_daily_concerns(conn_name: str) -> bool:
    """Idempotent DDL: daily_concerns (site issues/blockers logged per day,
    several per day allowed, compiled into the Weekly report). Runs once
    per connected project (conn_name is part of the cache key, else a
    multi-project deployment only ever provisions whichever database
    happened to be connected first)."""
    stmts = [
        """CREATE TABLE IF NOT EXISTS public.daily_concerns (
             id bigint generated always as identity primary key,
             date text not null, category text not null, note text not null,
             raised_by text, created_at timestamptz not null default now())""",
        "CREATE INDEX IF NOT EXISTS idx_daily_concerns_date ON public.daily_concerns (date)",
        "ALTER TABLE public.daily_concerns ENABLE ROW LEVEL SECURITY",
    ]
    for s in stmts:
        try:
            db.execute(s)
        except Exception:
            pass
    return True


def _upsert_bom(df: pd.DataFrame) -> tuple[int, int]:
    """For each row: update the matching BOM line (by ISO drawing + WO no +
    item code + material + size + sch/rating) to the file's quantity/
    status, or insert it if new. Returns (updated, inserted)."""
    updated = inserted = 0
    for _, row in df.iterrows():
        params = {
            "iso": row.get("iso_drawing_number"), "wo": row.get("wo_no"),
            "st": row.get("status"),
            "ic": row.get("item_code"), "mg": row.get("material_grade"),
            "sz": row.get("size"), "sr": row.get("sch_rating"),
            "pn": row.get("part_name"), "de": row.get("description"),
            "qty": float(row.get("quantity") or 0),
        }
        n = db.write(
            """UPDATE bom SET quantity = :qty, status = coalesce(:st, status),
                      part_name = coalesce(:pn, part_name),
                      description = coalesce(:de, description)
               WHERE coalesce(iso_drawing_number,'') = coalesce(:iso,'')
                 AND coalesce(wo_no,'')               = coalesce(:wo,'')
                 AND coalesce(item_code,'')           = coalesce(:ic,'')
                 AND coalesce(material_grade,'')       = coalesce(:mg,'')
                 AND coalesce(size,'')                 = coalesce(:sz,'')
                 AND coalesce(sch_rating,'')           = coalesce(:sr,'')""",
            params,
        )
        if n:
            updated += 1
        else:
            db.execute(
                """INSERT INTO bom
                     (iso_drawing_number, wo_no, status, item_code, material_grade,
                      size, sch_rating, part_name, description, quantity)
                   VALUES (:iso, :wo, :st, :ic, :mg, :sz, :sr, :pn, :de, :qty)""",
                params,
            )
            inserted += 1
    return updated, inserted


def _read_excel_upload(up):
    """Read an uploaded file as an Excel workbook -> DataFrame, or None (with
    a friendly st.error already shown) if it isn't actually a valid .xlsx -
    wrong format (.xls/.csv renamed), corrupted, or an empty/partial upload.
    Without this, a bad file crashes the whole page with a raw
    zipfile.BadZipFile traceback."""
    try:
        return pd.read_excel(up, engine="openpyxl")
    except Exception:
        st.error(
            "Couldn't read that file as an Excel workbook. Make sure it's a real "
            "**.xlsx** file (not .xls, .csv, or a renamed file) and that it isn't "
            "corrupted — try opening it in Excel and using **Save As → .xlsx** "
            "again, then re-upload."
        )
        return None


def _material_import_ui(*, table: str, template_fn, parse_fn, upsert_fn,
                        key_desc: str, upload_key: str) -> None:
    """Shared 'download template -> upload -> merge or replace' block for
    the Inventory / BOM tabs."""
    st.caption("Download the template, fill it in, and upload it back.")
    st.download_button(
        "⬇ Download import template (.xlsx)", data=template_fn(),
        file_name=f"{table}_template.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=f"{upload_key}_tpl",
    )
    up = st.file_uploader("Excel file (.xlsx)", type=["xlsx"], key=upload_key)
    if up is None:
        return
    raw = _read_excel_upload(up)
    if raw is None:
        return
    clean, missing = parse_fn(raw)
    st.write(f"File has **{len(raw):,}** row(s) → **{len(clean):,}** with an item code.")
    if missing:
        st.warning(f"Headers not found (blank for those): {', '.join(missing)}")
    st.dataframe(clean.head(20), use_container_width=True, hide_index=True)

    mode = st.radio(
        "How to import", [f"Merge (add new / update matching {table})",
                          f"Replace all {table}"],
        horizontal=True, key=f"{upload_key}_mode",
        help=f"Merge matches existing rows by {key_desc} and sets their quantity "
             "(and status, for BOM) to the file's value; anything new is added. "
             "Replace wipes the table first.",
    )
    live_n = int(db.query(f"SELECT count(*) n FROM {table}", ttl=0).iloc[0]["n"])

    if mode.startswith("Replace"):
        confirm = st.checkbox(
            f"I understand this deletes all {live_n:,} current row(s) and "
            f"replaces them with {len(clean):,} from this file",
            key=f"{upload_key}_confirm",
        )
        if st.button(f"🚚 Replace {table} now", type="primary",
                     disabled=not confirm or clean.empty, key=f"{upload_key}_replace"):
            eng = db.engine()
            try:
                with eng.begin() as cx:
                    _empty_table(cx, table)
                    clean.to_sql(table, cx, if_exists="append", index=False,
                                chunksize=500, method="multi")
            except Exception as exc:          # whole transaction rolled back
                st.error(_BUSY_MSG.replace("spools", table)
                         if "lock" in str(exc).lower() or "cancel" in str(exc).lower()
                         else "Replace failed — **nothing was changed.** "
                              f"({type(exc).__name__})")
                return
            _log_edit("Inventory", f"Replace {table} from Excel",
                      f"{live_n:,} row(s) → {len(clean):,} row(s)", len(clean))
            st.cache_data.clear()
            st.success(f"Replaced {table} with {len(clean):,} row(s).")
            st.rerun()
    else:
        if st.button(f"🔀 Merge into {table}", type="primary", disabled=clean.empty,
                    key=f"{upload_key}_merge"):
            updated, inserted = upsert_fn(clean)
            _log_edit("Inventory", f"Merge Excel into {table}",
                      f"{updated} updated, {inserted} added", updated + inserted)
            st.cache_data.clear()
            st.success(f"Updated {updated:,} item(s), added {inserted:,} new.")
            st.rerun()


def page_inventory() -> None:
    st.header("Inventory")
    _ensure_bom_wo_no(db._conn_name())
    t_bom, t_stock, t_short = st.tabs(
        ["📋 Bill of materials", "📦 Stock", "⚠️ BOM vs inventory shortage"])

    with t_bom:
        bom = db.query(
            "SELECT iso_drawing_number, status, wo_no, item_code, part_name, "
            "description, material_grade, size, sch_rating, quantity FROM bom "
            "ORDER BY iso_drawing_number, item_code", ttl=30,
        )
        if "quantity" in bom.columns:
            bom["quantity"] = pd.to_numeric(bom["quantity"], errors="coerce")
        if not bom.empty:
            f = st.columns([1, 1, 2])
            statuses = f[0].multiselect("Status", sorted(bom["status"].dropna().unique()))
            wos = f[1].multiselect("WO no", sorted(bom["wo_no"].dropna().unique()))
            q = f[2].text_input("Search ISO drawing / item code / description",
                                placeholder="e.g. FDCX-K3204-004 or elbow",
                                key="bom_search")
            view = bom
            if statuses:
                view = view[view["status"].isin(statuses)]
            if wos:
                view = view[view["wo_no"].isin(wos)]
            if q.strip():
                needle = q.strip().lower()
                view = view[
                    view["iso_drawing_number"].str.lower().str.contains(needle, na=False)
                    | view["item_code"].str.lower().str.contains(needle, na=False)
                    | view["description"].str.lower().str.contains(needle, na=False)
                ]
            st.caption(f"{len(view):,} of {len(bom):,} line(s)")
            show_table(view, "bom")
        else:
            st.info("No BOM lines yet — import one below.")

        st.subheader("Import from Excel")
        _material_import_ui(
            table="bom", template_fn=reports.build_bom_template_xlsx,
            parse_fn=reports.bom_df_from_excel, upsert_fn=_upsert_bom,
            key_desc="ISO drawing + item code + material + size + sch/rating",
            upload_key="bom_upload",
        )

    with t_stock:
        inv = db.query("SELECT * FROM inventory ORDER BY item_code")
        if "quantity" in inv.columns:
            inv["quantity"] = pd.to_numeric(inv["quantity"], errors="coerce")
        show_table(inv, "inventory")

        st.subheader("Import from Excel")
        _material_import_ui(
            table="inventory", template_fn=reports.build_inventory_template_xlsx,
            parse_fn=reports.inventory_df_from_excel, upsert_fn=_upsert_inventory,
            key_desc="item code + material + size + sch/rating",
            upload_key="inv_upload",
        )

    with t_short:
        scope = st.radio(
            "Material needed for", ["Issued work orders", "All BOM (incl. not-yet-issued)"],
            horizontal=True,
            help="'Issued work orders' is what's actually being fabricated now — the "
                 "shortage that matters today. The other view also counts BOM lines "
                 "that haven't been issued yet, for planning ahead.",
        )
        status_where = ("AND lower(coalesce(status,''))='issued'"
                        if scope == "Issued work orders"
                        else "AND lower(coalesce(status,''))<>'hold'")
        short = db.query(
            f"""
            WITH need AS (
                SELECT material_grade, part_name, item_code, description, size, sch_rating,
                       sum(quantity) AS qty_bom
                FROM bom
                WHERE coalesce(quantity,0) > 0 {status_where}
                GROUP BY 1,2,3,4,5,6
            )
            SELECT n.item_code, n.part_name, n.description, n.material_grade,
                   n.size, n.sch_rating,
                   n.qty_bom,
                   coalesce(sum(i.quantity),0) AS qty_stock,
                   n.qty_bom - coalesce(sum(i.quantity),0) AS shortage
            FROM need n
            LEFT JOIN inventory i
              ON  coalesce(i.item_code,'')     = coalesce(n.item_code,'')
              AND coalesce(i.material_grade,'')= coalesce(n.material_grade,'')
              AND coalesce(i.size,'')          = coalesce(n.size,'')
              AND coalesce(i.sch_rating,'')    = coalesce(n.sch_rating,'')
            GROUP BY 1,2,3,4,5,6,7
            HAVING n.qty_bom - coalesce(sum(i.quantity),0) > 0.001
            ORDER BY shortage DESC
            """,
            ttl=30,
        )
        for c in ("qty_bom", "qty_stock", "shortage"):
            if c in short.columns:
                short[c] = pd.to_numeric(short[c], errors="coerce")

        q = st.text_input("Search item code / description",
                          placeholder="e.g. PS00001 or elbow", key="short_search")
        view = short
        if q.strip():
            needle = q.strip().lower()
            view = short[
                short["item_code"].str.lower().str.contains(needle, na=False)
                | short["description"].str.lower().str.contains(needle, na=False)
                | short["part_name"].str.lower().str.contains(needle, na=False)
            ]

        m = st.columns(2)
        m[0].metric("Shortage line items", f"{len(view):,}", border=True)
        m[1].metric("Total shortage qty", f"{view['shortage'].sum():,.2f}", border=True)

        if short.empty:
            st.success("No shortage — inventory covers " + scope.lower() + ".")
        elif view.empty:
            st.info("No shortage line matches that search.")
        else:
            show_table(
                view.rename(columns={
                    "item_code": "Item code", "part_name": "Part name",
                    "description": "Description", "material_grade": "Material",
                    "size": "Size", "sch_rating": "Sch/rating",
                    "qty_bom": "BOM qty", "qty_stock": "In stock", "shortage": "Shortage",
                }),
                "bom_shortage",
            )


# gated tab  ->  {checkbox label: permission token}
GATED_TABS = {
    "Targets & plan": {"Targets & plan": "Targets"},
    "Update progress": {"Fit-Up updates": "Update Fit-Up",
                        "Welding updates": "Update Welding",
                        "IRN updates": "Update IRN"},
    "QC update": {"QC inspection entry": "QC Update"},
    "Scan & update (QR)": {"Shop-floor QR scan (this tab only)": "Field Scan"},
    "Delivery": {"Painting delivery": "Painting Delivery",
                 "Site delivery": "Site Delivery"},
    "Manpower & Daily concerns": {"Manpower entry": "Manpower Report"},
    "Classified report & master database": {"Classified report & master database": "Generate Reports"},
    "QC WCS": {"QC WCS uploads": "QC WCS"},
    "Inventory": {"Inventory": "Inventory"},
    "QR labels": {"Assign codes & print labels": "QR Labels"},
}
_ALWAYS_TABS = [p for p, t in PAGE_PERMS.items()
                if not t and p not in ("Data admin", "Users")]


def _perm_to_areas(perm: str) -> str:
    if perm == "all":
        return "Full access"
    hits = [lbl for grp in GATED_TABS.values() for lbl, tok in grp.items()
            if tok in perm]
    return ", ".join(hits) if hits else "View only"


def page_users() -> None:
    st.header("Users & access")
    if st.session_state.get("permission") != "all":
        st.warning("Admin only (needs the 'all' permission).")
        return

    st.caption("Every user can open the view-only tabs ("
               + ", ".join(_ALWAYS_TABS)
               + "). The tabs below are the ones you can grant per user. "
               "Exception: an account with **only** the shop-floor QR scan "
               "grant sees the Scan & update tab and nothing else.")

    users = db.query(
        "SELECT username, permission FROM user_credentials ORDER BY username",
        ttl=0,
    )
    disp = users.assign(access=users["permission"].map(_perm_to_areas))
    st.dataframe(disp[["username", "access", "permission"]],
                 use_container_width=True, hide_index=True)

    st.subheader("Add / edit a user's access")
    pick = st.selectbox("User", ["＋ new user"] + list(users["username"]))
    editing = pick != "＋ new user"
    row = users[users["username"] == pick].iloc[0] if editing else None
    cur_perm = row["permission"] if editing else ""
    if editing:
        st.info(f"**{pick}** — current access: **{_perm_to_areas(cur_perm)}**  "
                f"(`{cur_perm}`)")

    with st.form("user_form"):
        c = st.columns(2)
        uname = c[0].text_input("Username", value=pick if editing else "",
                                disabled=editing)
        pw = c[1].text_input(
            "Password" + (" — leave blank to keep current" if editing else ""),
            value="", type="password",
        )
        full = st.checkbox("Full access (every tab)", value=(cur_perm == "all"),
                           key=f"full_{pick}")
        st.write("**Grant these tabs:**")
        chosen: list[str] = []
        for tab, grp in GATED_TABS.items():
            st.caption(tab)
            cols = st.columns(len(grp))
            for i, (lbl, tok) in enumerate(grp.items()):
                if cols[i].checkbox(lbl, value=(tok in cur_perm), disabled=full,
                                    key=f"perm_{pick}_{tok}"):
                    chosen.append(tok)
        saved = st.form_submit_button("Save", type="primary")

    if saved:
        uname_v = (pick if editing else uname).strip()
        new_pw = pw.strip()
        if not uname_v:
            st.error("Username is required.")
        elif not new_pw and not editing:
            st.error("Password is required for a new user.")
        elif new_pw and (len(new_pw) < signin.PW_MIN_LEN or new_pw.isdigit()):
            st.error(f"Use at least {signin.PW_MIN_LEN} characters, not numbers only.")
        else:
            perm = "all" if full else (",".join(chosen) if chosen else "view-only")
            if new_pw:
                signin.set_password(uname_v, new_pw, perm)
            else:                                  # access only, password untouched
                db.execute("UPDATE user_credentials SET permission = :perm WHERE username = :u",
                           {"u": uname_v, "perm": perm})
            _log_edit("Users", "Edit user" if editing else "Add user",
                      f"{uname_v}: access " + (f"{cur_perm or '∅'} → " if editing else "")
                      + perm + ("; password changed" if editing and pw.strip() else ""), 1)
            st.cache_data.clear()
            st.success(f"Saved '{uname_v}' — access: {_perm_to_areas(perm)}"
                       + ("" if pw.strip() or not editing else " (password unchanged)"))
            st.rerun()

    st.subheader("Delete a user")
    d1, d2 = st.columns([3, 1])
    victim = d1.selectbox("User", [u for u in users["username"]
                                   if u != st.session_state["user"]])
    if d2.button("🗑 Delete", disabled=not victim):
        signin.delete_user(victim)
        _log_edit("Users", "Delete user", victim, 1)
        st.cache_data.clear()
        st.success(f"Deleted '{victim}'.")
        st.rerun()

    st.caption("Passwords can't be shown. If a user forgets theirs, set a new one "
               "above. Changes take effect at the user's next sign-in.")


def _split_activity(raw: str) -> tuple[str, str]:
    m = re.match(r"^(.*?)\s*\[(.+)\]\s*$", str(raw or ""))
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return str(raw or "").strip(), "sign-in"


def page_activity() -> None:
    st.header("User activity")
    if st.session_state.get("permission") != "all":
        st.warning("Admin only (needs the 'all' permission).")
        return
    t_edit, t_sign = st.tabs(["Edit log", "Sign-ins & older activity"])
    with t_edit:
        _edit_log_view()
    with t_sign:
        _signin_log_view()


def _edit_log_view() -> None:
    _ensure_edit_log(db._conn_name())
    st.caption("Every office save: who, which page, what changed (old → new where "
               "known). It can't be cleared from the app. QR scans are listed under "
               "each spool's scan history instead.")
    f = st.columns([1, 1, 1, 2])
    since = f[0].date_input("Since", value=_today() - timedelta(days=30),
                            max_value=_today(), format="YYYY-MM-DD", key="el_since")
    df = db.query(
        """SELECT id,
                  to_char(at AT TIME ZONE 'Asia/Kuala_Lumpur',
                          'YYYY-MM-DD HH24:MI:SS') AS "when (MYT)",
                  coalesce(app_user,'?') AS "user", page, action,
                  rows_affected AS "rows", coalesce(detail,'') AS detail
             FROM edit_log
            WHERE at >= CAST(:s AS date)::timestamp AT TIME ZONE 'Asia/Kuala_Lumpur'
            ORDER BY id DESC LIMIT 5000""",
        {"s": since.isoformat()}, ttl=0,
    )
    if df.empty:
        st.info("No edits recorded in this period.")
        return
    df["rows"] = pd.to_numeric(df["rows"], errors="coerce").astype("Int64")   # 1, not 1.0
    fu = f[1].multiselect("User", sorted(df["user"].unique()), key="el_user")
    fp = f[2].multiselect("Page", sorted(df["page"].unique()), key="el_page")
    q = f[3].text_input("Search details (ISO, spool, DO no, …)", key="el_q")
    v = df
    if fu:
        v = v[v["user"].isin(fu)]
    if fp:
        v = v[v["page"].isin(fp)]
    if q.strip():
        v = v[v["detail"].str.contains(q.strip(), case=False, regex=False)
              | v["action"].str.contains(q.strip(), case=False, regex=False)]
    st.write(f"**{len(v):,}** edit(s)")
    show_table(v.drop(columns=["id"]), "edit_log", dp2=False)


def _signin_log_view() -> None:
    df = db.query(
        """SELECT id, username AS raw,
                  to_char(login_time AT TIME ZONE 'Asia/Kuala_Lumpur',
                          'YYYY-MM-DD HH24:MI:SS') AS ts,
                  (login_time AT TIME ZONE 'Asia/Kuala_Lumpur')::date AS d
           FROM user_log ORDER BY id DESC LIMIT 3000""",
        ttl=0,
    )
    if df.empty:
        st.info("No activity recorded yet.")
        return
    df[["user", "action"]] = df["raw"].apply(lambda r: pd.Series(_split_activity(r)))

    c = st.columns(3)
    c[0].metric("Events (last 3000)", f"{len(df):,}", border=True)
    c[1].metric("Distinct users", f"{df['user'].nunique():,}", border=True)
    c[2].metric("Sign-ins", f"{int((df['action'] == 'sign-in').sum()):,}", border=True)

    f = st.columns(3)
    fu = f[0].multiselect("User", sorted(df["user"].unique()))
    fa = f[1].multiselect("Action", sorted(df["action"].unique()))
    since = f[2].date_input("Since", value=None, format="YYYY-MM-DD")
    v = df
    if fu:
        v = v[v["user"].isin(fu)]
    if fa:
        v = v[v["action"].isin(fa)]
    if since:
        v = v[v["d"] >= since]

    st.subheader(f"Log ({len(v):,})")
    show_table(
        v[["ts", "user", "action"]].rename(columns={"ts": "when (MYT)"}),
        "user_activity",
    )

    st.subheader("Per user")
    summ = (df.groupby("user")
            .agg(events=("id", "count"),
                 sign_ins=("action", lambda s: int((s == "sign-in").sum())),
                 last_activity=("ts", "max"))
            .reset_index().sort_values("last_activity", ascending=False))
    st.dataframe(summ, use_container_width=True, hide_index=True)

    st.divider()
    with st.expander("🗑 Reset activity log"):
        total_n = int(db.query("SELECT count(*) n FROM user_log", ttl=0).iloc[0]["n"])
        st.caption(f"`user_log` currently holds **{total_n:,}** row(s). This only "
                   "clears the sign-in/activity history — it doesn't touch spools, "
                   "manpower, or anything else, and the **Edit log** tab is kept.")
        mode = st.radio("What to clear", ["Everything", "Older than a date"],
                        horizontal=True, key="act_reset_mode")
        cutoff = None
        if mode == "Older than a date":
            cutoff = st.date_input("Delete entries before", key="act_reset_cutoff",
                                   value=_today() - timedelta(days=90),
                                   format="YYYY-MM-DD")
            n_to_del = int(db.query(
                "SELECT count(*) n FROM user_log WHERE login_time < :c",
                {"c": cutoff.isoformat()}, ttl=0,
            ).iloc[0]["n"])
        else:
            n_to_del = total_n
        confirm = st.checkbox(
            f"I understand this permanently deletes {n_to_del:,} row(s)",
            key="act_reset_confirm",
        )
        if st.button("🗑 Reset activity log", type="primary",
                     disabled=not (confirm and n_to_del)):
            if cutoff is None:
                db.execute("DELETE FROM user_log")
            else:
                db.execute("DELETE FROM user_log WHERE login_time < :c",
                          {"c": cutoff.isoformat()})
            _log_edit("Activity", "Reset sign-in log",
                      "everything" if cutoff is None else f"before {cutoff.isoformat()}",
                      n_to_del)
            st.cache_data.clear()
            st.success(f"Deleted {n_to_del:,} row(s).")
            st.rerun()


_SNAP_PREFIX = "backup_spools_"


def _empty_table(cx, table: str = "spools") -> None:
    """Empty a table inside the caller's transaction (spools Excel import and
    snapshot restore, BOM / Inventory replace).
    `table` is always one of our own table names, never user input.

    DELETE, not TRUNCATE. TRUNCATE needs the table to itself, so it queued
    behind anyone merely reading spools (another user on Overview, a report
    building) and Supabase's 2-minute statement_timeout cancelled it -
    "QueryCanceled" on Replace spools. DELETE doesn't wait for readers: they
    keep seeing the old rows until this transaction commits, then the new
    ones. No foreign keys point at spools, so the result is the same.
    lock_timeout caps any remaining wait (a writer holding a row) at 20 s
    instead of 2 min; the caller turns that into a "nothing changed" message.

    The id numbering is deliberately NOT restarted (TRUNCATE's RESTART
    IDENTITY did). Unlike that, setval() and ALTER SEQUENCE ... RESTART are
    not undone when the transaction rolls back - tested - so an import that
    failed after the reset would bring the old rows back with the counter at
    1, and the next insert would collide with an existing id. Nothing relies
    on ids starting at 1 (field_updates.spool_id is a soft link), so new rows
    just continue the numbering."""
    from sqlalchemy import text as _t
    cx.execute(_t("SET LOCAL lock_timeout = '20s'"))
    cx.execute(_t(f"DELETE FROM public.{table}"))


# What the shop saves in the app day to day. An Excel import replaces every
# row, so a file exported before those saves would silently blank them.
_PROGRESS_COLS = (
    "fitup_date", "welding_date", "fitup_inspection_date", "welding_inspection_date",
    "irn_date", "irn_report_no", "delivery_date", "delivery_order_no",
    "site_delivery_date", "site_do_no", "heat_no_1", "heat_no_2",
    "root_welder_no", "capping_welder_no", "welder_no", "fitup_insp_by", "welding_insp_by",
)
_JOINT_KEY = ("iso_dwg_no", "line_no", "iso_run_no", "dwg_spool_no", "joint_no")


def _import_losses(live: pd.DataFrame, new: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(blanked, gone): saved values the file has no value for, one row per
    joint and column; and joints with a fit-up / welding date that are not in
    the file at all (renamed or removed), which can't be carried over."""
    norm = lambda d, c: (d[c] if c in d.columns else pd.Series("", index=d.index)
                         ).fillna("").astype(str).str.strip()
    key = lambda d: pd.Series(list(zip(*(norm(d, c) for c in _JOINT_KEY))),
                              index=d.index, dtype=object)
    lk, nk = key(live), key(new)
    cols = [c for c in _PROGRESS_COLS if c in live.columns]
    have = {c: dict(zip(nk, norm(new, c))) for c in cols}
    known = set(nk)
    blanked = [(*k, c, v) for c in cols for k, v in zip(lk, norm(live, c))
               if v and k in known and not have[c].get(k)]
    dated = (norm(live, "fitup_date") != "") | (norm(live, "welding_date") != "")
    gone = [k for k, d in zip(lk, dated) if d and k not in known]
    return (pd.DataFrame(blanked, columns=[*_JOINT_KEY, "column", "saved value"]),
            pd.DataFrame(gone, columns=list(_JOINT_KEY)))


_BUSY_MSG = ("Couldn't replace the spools table — it was busy (someone was saving "
             "to it at the same moment). **Nothing was changed.** Try again in a minute.")


def page_admin() -> None:
    st.header("Data admin")
    if st.session_state.get("permission") != "all":
        st.warning("Admin only (needs the 'all' permission).")
        return
    _ensure_qr_schema(db._conn_name())          # keep qr_id / fitup_by / welding_by in place
    _ensure_spool_type(db._conn_name())         # keep spool_type in place

    eng = db.engine()
    from sqlalchemy import text as _t

    _ensure_edit_log(db._conn_name())           # edit_log goes in the backup workbook

    # ---------------- backup ----------------
    st.subheader("Backup")
    live = db.query("SELECT count(*) c FROM spools", ttl=0).iloc[0]["c"]
    st.caption(f"`spools` currently holds **{live:,}** rows.")

    c1, c2 = st.columns(2)
    with c1:
        if st.button("📸 In-database snapshot of spools"):
            name = _SNAP_PREFIX + pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
            with eng.begin() as cx:
                cx.execute(_t(f'CREATE TABLE public."{name}" AS SELECT * FROM public.spools'))
                # a full copy of spools - keep it off the public REST API
                cx.execute(_t(f'ALTER TABLE public."{name}" ENABLE ROW LEVEL SECURITY'))
            _log_edit("Data admin", "Create snapshot", name, int(live))
            st.success(f"Created snapshot table `{name}`.")
    with c2:
        tables = {
            t: db.query(f"SELECT * FROM {t}", ttl=0)
            for t in ["spools", "manpower_reports", "bom", "inventory",
                      "user_log", "user_sessions", "edit_log"]
        }
        # users and their access, never the password column
        tables["user_credentials"] = db.query(
            "SELECT username, permission, created_at FROM user_credentials", ttl=0)
        st.download_button(
            "⬇ Full backup workbook (.xlsx)",
            data=reports.build_full_backup_xlsx(tables),
            file_name=f"team_piping_backup_{reports.stamp()}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    snaps = db.query(
        """SELECT table_name FROM information_schema.tables
           WHERE table_schema='public' AND table_name LIKE :p
           ORDER BY table_name DESC""",
        {"p": _SNAP_PREFIX + "%"}, ttl=0,
    )["table_name"].tolist()
    if snaps:
        st.write("**Existing snapshots**")
        pick = st.selectbox("Snapshot", snaps)
        n = db.query(f'SELECT count(*) c FROM public."{pick}"', ttl=0).iloc[0]["c"]
        cc1, cc2 = st.columns(2)
        if cc1.button(f"♻ Restore `{pick}` ({n:,} rows) into spools"):
            cols = db.query(
                """SELECT column_name FROM information_schema.columns
                   WHERE table_schema='public' AND table_name='spools'
                     AND column_name <> 'id'
                   ORDER BY ordinal_position""", ttl=0,
            )["column_name"].tolist()
            collist = ", ".join(f'"{c}"' for c in cols)
            try:
                with eng.begin() as cx:
                    _empty_table(cx)
                    cx.execute(_t(
                        f'INSERT INTO public.spools ({collist}) '
                        f'SELECT {collist} FROM public."{pick}"'
                    ))
            except Exception as exc:          # whole transaction rolled back
                st.error(_BUSY_MSG if "lock" in str(exc).lower() or "cancel" in str(exc).lower()
                         else "Restore failed — **nothing was changed.** "
                              f"({type(exc).__name__})")
            else:
                _log_edit("Data admin", "Restore snapshot into spools",
                          f"{pick}: spools {int(live):,} → {int(n):,} row(s)", int(n))
                st.cache_data.clear()
                st.success(f"Restored {n:,} rows from `{pick}`.")
        if cc2.button(f"🗑 Drop `{pick}`"):
            with eng.begin() as cx:
                cx.execute(_t(f'DROP TABLE public."{pick}"'))
            _log_edit("Data admin", "Drop snapshot", f"{pick} ({int(n):,} rows)")
            st.success(f"Dropped `{pick}`.")
            st.rerun()

    st.info("Supabase also keeps automated daily backups — dashboard → Database → Backups. "
            "An encrypted off-site copy is made every night on GitHub (Actions → "
            "Nightly database backup); restore steps are in `supabase/BACKUP.md`.")

    # ---------------- spool type ----------------
    st.divider()
    st.subheader("Spool type")
    st.caption("Straight Pipe or Fabricated Spool — drives Classified spools and "
               "Work order summary. Set in bulk via the master Excel import "
               "(`SPOOL TYPE` column) or one spool at a time here.")
    sp_base = "FROM spools WHERE shop_field='S'"
    sp_iso_opts = db.query(
        f"SELECT DISTINCT iso_dwg_no {sp_base} AND coalesce(iso_dwg_no,'')<>'' ORDER BY 1",
        ttl=0,
    )["iso_dwg_no"].tolist()
    sp_iso = st.selectbox("ISO DWG NO", [""] + sp_iso_opts, key="sptype_iso")
    if sp_iso:
        sp_line_opts = db.query(
            f"SELECT DISTINCT line_no {sp_base} AND iso_dwg_no=:i AND coalesce(line_no,'')<>'' ORDER BY 1",
            {"i": sp_iso}, ttl=0,
        )["line_no"].tolist()
        sp_line = st.selectbox("LINE NO", [""] + sp_line_opts, key="sptype_line")
        if sp_line:
            sp_page_opts = db.query(
                f"SELECT DISTINCT iso_run_no {sp_base} AND iso_dwg_no=:i AND line_no=:l "
                f"AND coalesce(iso_run_no,'')<>'' ORDER BY 1",
                {"i": sp_iso, "l": sp_line}, ttl=0,
            )["iso_run_no"].tolist()
            sp_page = st.selectbox("PAGE NO (iso run no)", [""] + sp_page_opts, key="sptype_page")
            if sp_page:
                sp_spool_opts = db.query(
                    f"SELECT DISTINCT dwg_spool_no {sp_base} AND iso_dwg_no=:i AND line_no=:l "
                    f"AND iso_run_no=:p AND coalesce(dwg_spool_no,'')<>'' ORDER BY 1",
                    {"i": sp_iso, "l": sp_line, "p": sp_page}, ttl=0,
                )["dwg_spool_no"].tolist()
                sp_spool = st.selectbox("DWG SPOOL NO", [""] + sp_spool_opts, key="sptype_spool")
                if sp_spool:
                    sp_choice = st.radio("Set as", ["Straight Pipe", "Fabricated Spool"],
                                          horizontal=True, key="sptype_choice")
                    if st.button("Apply to this spool", type="primary", key="sptype_apply"):
                        db.execute(
                            "UPDATE spools SET spool_type=:t WHERE iso_dwg_no=:i AND line_no=:l "
                            "AND iso_run_no=:p AND dwg_spool_no=:s",
                            {"t": sp_choice, "i": sp_iso, "l": sp_line, "p": sp_page, "s": sp_spool},
                        )
                        _log_edit("Data admin", "Set spool type",
                                  f"{sp_iso} / line {sp_line} / {_ekey(sp_page, sp_spool)} → {sp_choice}")
                        st.cache_data.clear()
                        _classify_payload.clear()
                        st.success(f"Set {sp_spool} to {sp_choice}.")
                        st.rerun()

    # ---------------- import ----------------
    st.divider()
    st.subheader("Import spools from Excel")
    st.caption("Master-format sheet (headers `WO NO`, `ISO DWG NO.`, …). "
               "This **replaces every row** in `spools`.")
    up = st.file_uploader("Excel file (.xlsx)", type=["xlsx"])
    if up is not None and (raw := _read_excel_upload(up)) is not None:
        clean, missing = reports.spools_df_from_excel(raw)
        st.write(f"File has **{len(raw):,}** rows → **{len(clean.columns)}** mapped columns.")
        if missing:
            st.warning(f"Headers not found (those columns import as blank): {', '.join(missing)}")
        st.dataframe(clean.head(20), use_container_width=True, hide_index=True)

        blanked, gone = _import_losses(db.query("SELECT * FROM spools", ttl=0), clean)
        keep_saved = True
        if not blanked.empty:
            st.warning(f"**{len(blanked):,}** value(s) saved in the app are blank in this file "
                       "- it was probably exported before they were entered.")
            with st.expander("Show them"):
                st.dataframe(blanked, use_container_width=True, hide_index=True)
            keep_saved = st.checkbox("Keep the values saved in the app where this file is "
                                     "blank (recommended)", value=True)
        if not gone.empty:
            st.warning(f"**{len(gone):,}** joint(s) with a fit-up or welding date are not in "
                       "this file, so their dates will be removed. Check for a renamed "
                       "joint or spool number.")
            st.dataframe(gone, use_container_width=True, hide_index=True)

        auto_snap = st.checkbox("Take an in-database snapshot first", value=True)
        confirm = st.checkbox(
            f"I understand this DELETES all {live:,} current rows and replaces them "
            f"with {len(clean):,} rows from this file"
        )
        if st.button("🚚 Replace spools now", type="primary", disabled=not confirm):
            has_qr = not db.query(
                "SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
                "AND table_name='spools' AND column_name='qr_id'", ttl=0,
            ).empty
            relinked = names_kept = saved_kept = 0
            try:
              with eng.begin() as cx:
                if auto_snap:
                    sname = _SNAP_PREFIX + pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
                    cx.execute(_t(f'CREATE TABLE public."{sname}" AS SELECT * FROM public.spools'))
                    cx.execute(_t(f'ALTER TABLE public."{sname}" ENABLE ROW LEVEL SECURITY'))
                _kk = ("iso_dwg_no", "line_no", "iso_run_no", "dwg_spool_no")
                _jk = _kk + ("joint_no",)
                if has_qr:
                    # carry printed spool QR codes over the re-import, by spool key
                    cx.execute(_t(
                        "CREATE TEMP TABLE _qr_keep ON COMMIT DROP AS "
                        f"SELECT DISTINCT {', '.join(_kk)}, qr_id "
                        "FROM public.spools WHERE coalesce(qr_id,'') <> ''"
                    ))
                    # and the fitter / welder names, by joint key
                    cx.execute(_t(
                        "CREATE TEMP TABLE _by_keep ON COMMIT DROP AS "
                        f"SELECT DISTINCT {', '.join(_jk)}, fitup_by, welding_by "
                        "FROM public.spools "
                        "WHERE coalesce(fitup_by,'')<>'' OR coalesce(welding_by,'')<>''"
                    ))
                if keep_saved:
                    cx.execute(_t(
                        "CREATE TEMP TABLE _prog_keep ON COMMIT DROP AS "
                        f"SELECT DISTINCT ON ({', '.join(_jk)}) {', '.join(_jk)}, "
                        f"{', '.join(_PROGRESS_COLS)} FROM public.spools "
                        f"ORDER BY {', '.join(_jk)}, welding_date DESC NULLS LAST"
                    ))
                _empty_table(cx)
                clean.to_sql("spools", cx, if_exists="append", index=False,
                             chunksize=1000, method="multi")
                if keep_saved:
                    _mk = " AND ".join(
                        f"coalesce(trim(s.{c}),'') = coalesce(trim(k.{c}),'')" for c in _jk)
                    _set = ", ".join(
                        f"{c} = coalesce(nullif(trim(s.{c}),''), k.{c})" for c in _PROGRESS_COLS)
                    _any = " OR ".join(
                        f"(coalesce(trim(s.{c}),'') = '' AND coalesce(trim(k.{c}),'') <> '')"
                        for c in _PROGRESS_COLS)
                    saved_kept = cx.execute(_t(
                        f"UPDATE public.spools s SET {_set} "
                        f"FROM _prog_keep k WHERE {_mk} AND ({_any})"
                    )).rowcount
                if has_qr:
                    _m = " AND ".join(
                        f"coalesce(s.{c},'') = coalesce(k.{c},'')" for c in _kk)
                    relinked = cx.execute(_t(
                        "UPDATE public.spools s SET qr_id = k.qr_id "
                        f"FROM _qr_keep k WHERE s.qr_id IS NULL AND {_m}"
                    )).rowcount
                    _mj = " AND ".join(
                        f"coalesce(s.{c},'') = coalesce(k.{c},'')" for c in _jk)
                    names_kept = cx.execute(_t(
                        "UPDATE public.spools s "
                        "SET fitup_by = k.fitup_by, welding_by = k.welding_by "
                        f"FROM _by_keep k WHERE {_mj}"
                    )).rowcount
            except Exception as exc:          # whole transaction rolled back
                st.error(_BUSY_MSG if "lock" in str(exc).lower() or "cancel" in str(exc).lower()
                         else "Import failed — **nothing was changed.** "
                              f"({type(exc).__name__})")
                return
            _log_edit("Data admin", "Replace spools from Excel",
                      f"spools {int(live):,} → {len(clean):,} row(s)"
                      + (f"; snapshot {sname}" if auto_snap else "; no snapshot")
                      + f"; {relinked:,} QR code(s) re-linked, {names_kept:,} name(s) kept"
                      + f", {saved_kept:,} joint(s) kept saved values",
                      len(clean))
            st.cache_data.clear()
            st.success(f"Imported {len(clean):,} rows into spools"
                       + (f"; snapshot `{sname}` kept." if auto_snap else ".")
                       + (f" Re-linked {relinked:,} QR code(s)." if relinked else "")
                       + (f" Kept {names_kept:,} fitter/welder name(s)." if names_kept else "")
                       + (f" Kept saved dates on {saved_kept:,} joint(s)." if saved_kept else ""))


def page_manpower() -> None:
    st.header("Manpower reports")
    # A save reruns the page to refresh the list, which wipes any message put up
    # before it. So the message waits in the session and is shown here, after.
    _done = st.session_state.pop("mp_notice", None)
    if _done:
        st.success(_done, icon=":material/check_circle:")
        st.toast(_done, icon=":material/check_circle:")
    perm = st.session_state.get("permission", "")
    can_edit = perm == "all" or "Manpower Report" in perm

    if can_edit:
        st.subheader("Add / update a day")
        with st.form("mp"):
            c = st.columns(3)
            d = c[0].date_input("Date", value=_today(), format="YYYY-MM-DD", max_value=_today())
            w = c[1].number_input("Total welders", min_value=0, step=1, value=0)
            fi = c[2].number_input("Total fitters", min_value=0, step=1, value=0)
            saved = st.form_submit_button("Save", type="primary")
        if saved:
            _prev = db.query("SELECT total_welders, total_fitters FROM manpower_reports "
                             "WHERE date = :d", {"d": d.isoformat()}, ttl=0)
            _log_edit("Manpower", "Save day", f"{d.isoformat()}: welders "
                      + (f"{int(_prev.iloc[0]['total_welders'])} → " if not _prev.empty else "")
                      + f"{int(w)}, fitters "
                      + (f"{int(_prev.iloc[0]['total_fitters'])} → " if not _prev.empty else "")
                      + f"{int(fi)}", 1)
            db.execute(
                """INSERT INTO manpower_reports (date, total_welders, total_fitters)
                   VALUES (:d, :w, :f)
                   ON CONFLICT (date) DO UPDATE
                     SET total_welders = EXCLUDED.total_welders,
                         total_fitters = EXCLUDED.total_fitters""",
                {"d": d.isoformat(), "w": int(w), "f": int(fi)},
            )
            st.cache_data.clear()
            _n = lambda k, one: f"{int(k)} {one}{'' if int(k) == 1 else 's'}"
            st.session_state["mp_notice"] = (
                f"Manpower {'saved' if _prev.empty else 'updated'} for {d:%d %b %Y}: "
                f"{_n(w, 'welder')}, {_n(fi, 'fitter')}"
                + ("." if _prev.empty else
                   f" (was {_n(_prev.iloc[0]['total_welders'] or 0, 'welder')}, "
                   f"{_n(_prev.iloc[0]['total_fitters'] or 0, 'fitter')})."))
            st.rerun()
    else:
        st.caption("View only — needs the 'Manpower Report' permission to edit.")

    df = db.query(
        "SELECT date, total_welders, total_fitters, "
        "coalesce(total_welders,0)+coalesce(total_fitters,0) AS total "
        "FROM manpower_reports ORDER BY date DESC",
        ttl=0,
    )
    st.subheader("Records")
    st.dataframe(df, use_container_width=True, hide_index=True)

    if not df.empty:
        chart = df.copy()
        chart["date"] = pd.to_datetime(chart["date"], errors="coerce")
        st.bar_chart(chart.set_index("date")[["total_welders", "total_fitters"]])

    if can_edit and not df.empty:
        c1, c2 = st.columns([3, 1])
        target = c1.selectbox("Delete a record", df["date"].tolist())
        if c2.button("🗑 Delete", disabled=not target):
            db.execute("DELETE FROM manpower_reports WHERE date = :d", {"d": target})
            _log_edit("Manpower", "Delete day", str(target), 1)
            st.cache_data.clear()
            st.session_state["mp_notice"] = f"Manpower record for {target} deleted."
            st.rerun()


def page_concerns() -> None:
    st.header("Daily concerns")
    _ensure_daily_concerns(db._conn_name())
    perm = st.session_state.get("permission", "")
    can_edit = perm == "all" or "Manpower Report" in perm
    st.caption("Site issues / blockers logged per day — compiled into the Daily, Weekly "
               "and Monthly reports.")

    if can_edit:
        with st.form("concern", clear_on_submit=True):
            cc = st.columns([1, 1, 3])
            cdate = cc[0].date_input("Date", value=_today(), max_value=_today(), format="YYYY-MM-DD",
                                     key="concern_date")
            ccat = cc[1].selectbox("Category", _CONCERN_CATEGORIES, key="concern_cat")
            cnote = cc[2].text_area("Concern", key="concern_note", height=68)
            cadd = st.form_submit_button("Add concern", type="primary")
        if cadd:
            if not cnote.strip():
                st.warning("Enter a concern.")
            else:
                db.execute(
                    """INSERT INTO daily_concerns (date, category, note, raised_by)
                       VALUES (:d, :c, :n, :u)""",
                    {"d": cdate.isoformat(), "c": ccat, "n": cnote.strip(),
                     "u": st.session_state.get("user")},
                )
                _log_edit("Daily concerns", "Add concern", f"{cdate.isoformat()} · {ccat} · {cnote.strip()}", 1)
                st.cache_data.clear()
                st.success(f"Logged a {ccat.lower()} concern for {cdate.isoformat()}.")
                st.rerun()
    else:
        st.caption("View only — needs the 'Manpower Report' permission to edit.")

    cdf = db.query(
        """SELECT id, date, category, note, coalesce(raised_by,'') AS "raised by"
             FROM daily_concerns ORDER BY date DESC, id DESC""",
        ttl=0,
    )
    if cdf.empty:
        st.caption("No concerns logged yet.")
    else:
        st.dataframe(cdf.drop(columns=["id"]), use_container_width=True, hide_index=True)
        if can_edit:
            c1, c2 = st.columns([3, 1])
            ids = cdf["id"].astype(int).tolist()
            label_of = {int(r["id"]): f"{r['date']} · {r['category']} · {r['note'][:40]}"
                       for _, r in cdf.iterrows()}
            pick_id = c1.selectbox("Delete a concern", ids, format_func=lambda i: label_of[i],
                                   key="concern_del_pick")
            if c2.button("🗑 Delete", key="concern_del_btn", disabled=not ids):
                db.execute("DELETE FROM daily_concerns WHERE id = :i", {"i": pick_id})
                _log_edit("Daily concerns", "Delete concern", label_of.get(pick_id, str(pick_id)), 1)
                st.cache_data.clear()
                st.success("Deleted.")
                st.rerun()



# --------------------------------------------------------------- navigation
# Native st.navigation, hidden, with the sidebar drawn from st.page_link in
# groups. Replaces a CSS-styled st.radio whose pill styling silently fell
# apart on a newer Streamlit (plain radio dots on the deployed app) - page
# links are first-class widgets, so there's no DOM-depth CSS to break, and
# each page gets its own URL (bookmarks, browser Back).
_PAGE_FUNCS = {
    "Overview": page_overview,
    "Targets & plan": page_targets,
    "Work order summary": page_wo_summary,
    "Daily report": page_daily,
    "Weekly report": page_weekly,
    "Monthly report": page_monthly,
    "Update progress": page_update,
    "QC update": page_qc_update,
    "Scan & update": page_scan,
    "Field workers": page_field_workers,
    "QR labels": page_qr_labels,
    "Delivery": page_delivery,
    "Classified report & master database": page_reports,
    "QC WCS": page_qc_wcs,
    "ISO drawings": page_iso_drawings,
    "Inventory": page_inventory,
    "Manpower": page_manpower,
    "Daily concerns": page_concerns,
    "Shop fab plan": page_fab_plan,
    "Activity": page_activity,
    "Data admin": page_admin,
    "Users": page_users,
}
# display groups, in order; every page in PAGE_PERMS sits in exactly one
_NAV_GROUPS = {
    "Dashboards": ["Overview", "Targets & plan", "Work order summary",
                   "Daily report", "Weekly report", "Monthly report"],
    "Shop floor": ["Update progress", "QC update", "Scan & update",
                   "Field workers", "QR labels"],
    "Records":    ["Delivery", "Classified report & master database", "QC WCS",
                   "ISO drawings", "Inventory", "Manpower", "Daily concerns"],
    "Admin":      ["Shop fab plan", "Activity", "Data admin", "Users"],
}
# Material line icons: render the same on every device, unlike emoji
_NAV_ICONS = {
    "Overview": ":material/space_dashboard:",
    "Targets & plan": ":material/flag:",
    "Work order summary": ":material/assignment:",
    "Daily report": ":material/today:",
    "Weekly report": ":material/date_range:",
    "Monthly report": ":material/calendar_month:",
    "Update progress": ":material/edit_note:",
    "QC update": ":material/fact_check:",
    "Scan & update": ":material/qr_code_scanner:",
    "Field workers": ":material/engineering:",
    "QR labels": ":material/qr_code_2:",
    "Delivery": ":material/local_shipping:",
    "Classified report & master database": ":material/summarize:",
    "QC WCS": ":material/verified:",
    "ISO drawings": ":material/architecture:",
    "Inventory": ":material/inventory_2:",
    "Manpower": ":material/groups:",
    "Daily concerns": ":material/report:",
    "Shop fab plan": ":material/trending_down:",
    "Activity": ":material/history:",
    "Data admin": ":material/database:",
    "Users": ":material/manage_accounts:",
}
assert (set(_PAGE_FUNCS) == set(PAGE_PERMS) == set(_PAGE_NAMES)
        == {n for g in _NAV_GROUPS.values() for n in g})

# pages whose figures or lists follow the scope switch (see _naec_only)
_SCOPED_PAGES = {
    "Overview", "Targets & plan", "Work order summary", "Daily report", "Weekly report",
    "Monthly report", "Update progress", "QC update", "QR labels", "Delivery",
    "Classified report & master database",
}
assert _SCOPED_PAGES <= set(_PAGE_FUNCS)

_perm = st.session_state.get("permission", "")
_visible = [p for p in PAGE_PERMS if can_see(p, _perm)] or ["Overview"]
# only permitted pages are registered, so a URL to anything else can't open
# it - Streamlit falls back to the default page instead
_pages = {
    n: st.Page(_PAGE_FUNCS[n], title=n, icon=_NAV_ICONS[n],
               url_path=_page_slug(n),
               default=(n == _visible[0]))
    for n in _visible
}
# RLS on every public table, once per project (defined mid-file, so it's
# called here, after every function exists - not up by the login gate)
_ensure_security(db._conn_name())
pg = st.navigation(list(_pages.values()), position="hidden")

# A scanned spool QR (?scan=<code>, stashed into pending_scan up top so it
# survives the login / wake round-trip) sends the user to Scan & update -
# once per code, so they can still navigate away; leaving the page drops
# the pending scan and the ?scan= param, same as picking another tab did.
_sc = st.session_state.get("pending_scan")
if _sc and "Scan & update" in _pages:
    if st.session_state.get("_scan_routed") != _sc:
        st.session_state["_scan_routed"] = _sc
        if pg.title != "Scan & update":
            st.switch_page(_pages["Scan & update"])
    elif pg.title == "Scan & update":
        if st.query_params.get("scan") != _sc:
            st.query_params["scan"] = _sc          # heal URL after login / wake
    else:
        st.session_state["_scan_dismissed"] = st.session_state.pop("pending_scan", None)
        for _drop in (lambda: st.query_params.pop("scan", None),
                      lambda: st.query_params.__delitem__("scan")):
            try:
                _drop()
                break
            except Exception:
                pass

# page asked for by URL before signing in (see pending_path up top). A
# pending scan wins - that's an explicit QR action. Pages the user may not
# open aren't registered, so they simply don't match and Overview stays.
_pp = st.session_state.pop("pending_path", None)
if _pp and not st.session_state.get("pending_scan"):
    _target = next((x for x in _pages.values() if x.url_path == _pp), None)
    if _target is not None and _target.title != pg.title:
        st.switch_page(_target)

with st.sidebar:
    for _grp, _names in _NAV_GROUPS.items():
        _shown = [n for n in _names if n in _pages]
        if not _shown:                    # e.g. a shop-floor account sees one group
            continue
        st.markdown(f"<div class='tp-navgrp'>{_grp}</div>", unsafe_allow_html=True)
        for n in _shown:
            # Streamlit marks the current page link only with a generated
            # class, so the active one is wrapped in a keyed container to
            # give the CSS a stable hook (.st-key-tp_nav_on)
            (st.container(key="tp_nav_on") if n == pg.title else st).page_link(
                _pages[n], label=n, icon=_NAV_ICONS[n])

    # account card: who / which project, then theme + sign out side by side
    _u = str(st.session_state.get("user", ""))
    _sub = " · ".join(x for x in (st.session_state.get("project"),
                                  "kiosk" if st.session_state.get("kiosk") else None) if x)
    st.markdown(
        "<div class='tp-acct'>"
        f"<div class='tp-av'>{html.escape(_u[:1].upper() or '?')}</div>"
        f"<div class='tp-who'><b>{html.escape(_u)}</b>"
        + (f"<span>{html.escape(_sub)}</span>" if _sub else "")
        + "</div></div>",
        unsafe_allow_html=True,
    )
    if _perm == "all":
        st.toggle("NAEC scope only", value=True, key="naec_only",
                  help="On: dashboards, reports and work lists count NAEC joints "
                       "only. Off: every scope in the database. Only your own view "
                       "changes; other accounts always see NAEC scope.")
    _c1, _c2 = st.columns([1, 1.15], vertical_alignment="center")
    with _c1:
        _cur = "Dark" if is_dark() else "Light"
        _pick = st.segmented_control(
            "Appearance", ["Light", "Dark"], default=_cur,
            format_func=lambda o: ":material/light_mode:" if o == "Light"
                                  else ":material/dark_mode:",
            selection_mode="single", key="theme_seg", label_visibility="collapsed",
        ) or _cur
        _new = _pick.lower()
        # only persist on a real user pick - not the first-load default
        # reconciliation, which would otherwise write ?theme= and rerun on
        # every fresh session (and race with the ?scan= param)
        if _new != ("dark" if is_dark() else "light"):
            st.session_state["theme_choice"] = _new
            st.query_params["theme"] = _new
            st.rerun()
    with _c2.container(key="tp_signout"):
        if st.button("Sign out", icon=":material/logout:", use_container_width=True):
            st.cache_data.clear()
            st.session_state.clear()
            st.session_state["just_logged_out"] = True
            try:                   # drop &k / &scan so a kiosk QR doesn't re-auth
                st.query_params.clear()
            except Exception:
                pass
            st.rerun()

if pg.title in _SCOPED_PAGES and _naec_only():
    _hid = db.query(
        f"""SELECT coalesce(sum(joint_size) FILTER (WHERE {_DOMINANT_SQL}),0)     AS dom,
                   coalesce(sum(joint_size) FILTER (WHERE NOT {_DOMINANT_SQL}),0) AS unk,
                   count(*) FILTER (WHERE NOT {_DOMINANT_SQL})                    AS unk_n
              FROM spools WHERE shop_field='S' AND NOT ({_NAEC_SQL})""", ttl=60).iloc[0]
    _msg = "NAEC scope only"
    if _perm == "all" and (float(_hid["dom"]) or int(_hid["unk_n"])):
        _msg += f" · not counted: Dominant {float(_hid['dom']):,.2f} shop dia-inch"
        if int(_hid["unk_n"]):
            _msg += (f", and {int(_hid['unk_n'])} shop joint(s) with no scope marked "
                     f"({float(_hid['unk']):,.2f})")
    st.caption(_msg)

pg.run()
