from dotenv import load_dotenv
load_dotenv()

import streamlit as st
import pandas as pd
import datetime
import plotly.express as px
import plotly.graph_objects as go
import sys
import os
import pathlib

# Ensure backend modules can be imported
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.db import get_db_connection
from backend.changelog import has_value, is_voided
from backend.signal_feed import (
    NEW_WITHIN_DAYS as SIGNAL_NEW_DAYS,
    load_rules as signal_rules,
    signals_all,
    signals_for,
    summary as signal_summary,
)
from backend.score_snapshots import (
    notch_map as rating_notch_map,
    read_quarter_as_snapshot,
    read_snapshot,
    record_snapshot,
    severity_params,
    snapshot_stamps,
)
from backend.severity import (
    CRITICAL as SEV_CRITICAL,
    MATERIAL as SEV_MATERIAL,
    MINOR as SEV_MINOR,
    compare_snapshots,
    group_pooled as group_pooled_alerts,
    summary as severity_summary,
)
from backend.score_history import (
    COLUMNS as HISTORY_COLUMNS,
    carried_note as _carried_note_for,
    read_market as _rows_for_history,
    ensure_history,
    all_points as all_quarter_points,
    read_quarter,
    record_quarter,
    stored_quarters,
    trend_for_all,
)
from backend.scoring.quarter_history import (
    countdown as quarter_countdown,
    recent_quarters,
)
from backend.source_health import source_health
from backend.configurations import (
    DEFAULT_NAME as CONFIG_DEFAULT_NAME,
    assign as assign_configuration,
    catalogue as scoring_catalogue,
    create_configuration,
    weights_of as configuration_weights,
)
from backend.scoring.configured import (
    TOTAL_BP as CONFIG_TOTAL_BP,
    default_weights as config_default_weights,
    dimension_totals as config_dimension_totals,
    governance_share as config_governance_share,
    indicator_scores,
    validate_weights as validate_config_weights,
    weighted_composite,
)
from backend.score_snapshots import rating_actions as rating_actions_between
from backend.score_snapshots import restate as restate_snapshots
from backend.source_verification import (
    LINK_LABELS as SOURCE_LINK_LABELS,
    NEEDS_ATTENTION as SOURCE_NEEDS_ATTENTION,
    content_label as source_content_label,
    latest_checks as latest_source_checks,
    run as run_source_verification,
)
from backend.attention import (
    INDICATORS as ATTENTION_INDICATORS,
    INPUT as ATTENTION_INPUT,
    REVIEW as ATTENTION_REVIEW,
    indicator_status,
    status_text,
)
from backend.source_comparison import (
    GROUPS as SOURCE_GROUPS,
    by_source_rows,
    columns_for,
)
from backend.operating_reference_inputs import (
    FX_SOURCE_PRIORITY,
    INPUT_INDICATORS as OR_INPUT_INDICATORS,
    WGI_SCORED,
    gather_all as gather_operating_reference,
    reserves_resolutions as backend_reserves_resolutions,
)
from backend.governance import dimensions as wgi_dimensions, wgi_rows

from backend.expropriation import (
    compute_suggested_flag,
    count_precedents,
    flag_validity,
    precedent_window_start,
)
from backend.scoring.convertibility import ENTRY_REGISTRATION_CAP
from backend.scoring.operating_reference import DIMENSIONS, EXPROPRIATION_CAP
from backend.scoring.engine import calculate_operating_reference
from backend.scoring.rating_history import (
    AgencyAction,
    classify_transitions,
    notch_axis,
    split_unmappable,
)
from backend.excel_export import excel_bytes
from backend.scoring.band_score import (
    # Aliased: the sovereign section binds a local `band_rows` for its own
    # band table, and at module scope that would shadow the import.
    band_rows as seeded_band_rows,
    interval_text,
    score_from_bands,
    score_from_bands as score_reserves_cover,
)
from backend.scoring.depreciation import (
    UNIT_BREAK_FACTOR,
    month_end_rates,
    rolling_depreciations,
    worst_depreciation,
)
from backend.scoring.oxford_rating_fallback import (
    build_fallback as build_oxford_fallback,
    equivalence as oxford_equivalence,
)
from backend.scoring.sovereign_selection import AgencyRating, select_sovereign_rating
from backend.imports.repatriation_detail import (
    assessment_for as repatriation_assessment,
    questions_for as repatriation_questions,
    sources_for as repatriation_sources,
)
from backend.repatriation_prompt import build_prompt as _repatriation_prompt_text
from backend.scoring.repatriation import (
    ANSWERS as REPATRIATION_ANSWERS,
    QUESTIONS as REPATRIATION_QUESTIONS,
    assess as repatriation_assess,
    parse_answer as repatriation_parse,
)
from backend.scoring.te_cover import IMPLAUSIBLE_FACTOR
from backend.scoring.trend import (
    DETERIORATING as TREND_DETERIORATING,
    IMPROVING as TREND_IMPROVING,
    STABLE as TREND_STABLE,
)

# frontend/ is not a package, and Streamlit puts the script's own
# directory on sys.path - but a test importing app.py by path would not,
# so it is added explicitly rather than relying on how this is launched.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import methodology  # noqa: E402  frontend/methodology.py
import welcome  # noqa: E402  frontend/welcome.py

# Setup Page Configuration
st.set_page_config(
    page_title="Country Risk Dashboard",
    page_icon="🌍",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Row clicks on the "All Countries" table navigate here. Two triggers feed
# the same pre-seeding logic below, both handled before the sidebar widgets
# they pre-select (the "nav_page" key and the stored "country_code") are instantiated -
# Streamlit only honors a session_state assignment for a widget's key if
# it happens before that widget's own call in this script run:
# 1. URL query params (?nav=profile&country=XXX) - kept for direct links.
# 2. "_pending_nav_country" - set by the All Countries table's row-click
#    handler (st.dataframe's on_select), which runs *after* the sidebar
#    widgets in that same script pass, so it can't set their session_state
#    keys directly - it stashes the target country here and calls
#    st.rerun(), and this block picks it up on the fresh run that follows.
_qp = st.query_params
if _qp.get("nav") == "profile" and "country" in _qp:
    st.session_state["nav_page"] = "Country Risk Profile"
    st.session_state["country_code"] = _qp["country"]
    st.query_params.clear()
elif "_pending_nav_country" in st.session_state:
    st.session_state["nav_page"] = "Country Risk Profile"
    st.session_state["country_code"] = st.session_state.pop("_pending_nav_country")

# The firm's mark at the top of the sidebar, above everything else - the same
# placement as the compliance dashboard, so the two tools read as one set. The
# file is found by glob rather than named with an extension, so replacing the
# logo is dropping a new file into assets/.
_LOGO = next((pathlib.Path(__file__).resolve().parent.parent / "assets")
             .glob("africinvestgrp_logo.*"), None)
if _LOGO is not None:
    st.sidebar.image(str(_LOGO), width="stretch")
    st.sidebar.markdown("<br>", unsafe_allow_html=True)


# Appearance. LIGHT IS THE DEFAULT.
#
# Streamlit's own base theme comes from .streamlit/config.toml and cannot be
# changed at runtime, so this toggle restyles the surfaces this app controls -
# the page background, the header, the metric cards - and, importantly,
# switches the Plotly template with them.
#
# That last part is the whole point. Every chart used to be hardcoded to
# plotly_dark while the page rendered light, so the app looked broken in a way
# no amount of layout work would have fixed. Template and palette are now
# chosen together and cannot drift apart.
_dark = st.sidebar.toggle(
    "Dark appearance", value=False,
    help="Restyles the dashboard surfaces and switches the charts to match. "
         "Streamlit's own widgets follow Settings \N{RIGHTWARDS ARROW} Appearance.")

PLOTLY_TEMPLATE = "plotly_dark" if _dark else "plotly_white"

# One palette, referenced by both the CSS below and the charts, so a colour
# can never be right in one and wrong in the other.
PALETTE = {
    "page_bg":      "#0d0d1e" if _dark else "#ffffff",
    "surface":      "#1a1a2e" if _dark else "#f7f8fa",
    "surface_line": "#2e2e54" if _dark else "#e3e6ec",
    "text":         "#e8e8f0" if _dark else "#1c1e26",
    "text_muted":   "#9aa0b4" if _dark else "#5b6172",
    "header_from":  "#1e1e38" if _dark else "#1e3a5f",
    "header_to":    "#0d0d1e" if _dark else "#2b5c8a",
    "marker_edge":  "#16162a" if _dark else "#ffffff",
}

# The palette, published to CSS as custom properties.
#
# Kept separate from the stylesheet below on purpose: that block is full of
# literal CSS braces, and making it an f-string turns every one of them into a
# Python expression. One small f-string here, var(--name) there.
st.markdown(
    "<style>:root {"
    f"--page-bg:{PALETTE['page_bg']};"
    f"--surface:{PALETTE['surface']};"
    f"--surface-line:{PALETTE['surface_line']};"
    f"--text:{PALETTE['text']};"
    f"--text-muted:{PALETTE['text_muted']};"
    f"--header-from:{PALETTE['header_from']};"
    f"--header-to:{PALETTE['header_to']};"
    "}</style>",
    unsafe_allow_html=True,
)

# Apply sleek, premium dark-mode styles with custom styling
st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;700&display=swap');
    
    /* Font family overrides */
    html, body, [class*="css"] {
        font-family: 'Outfit', sans-serif;
    }
    
    /* Sleek gradient background header */
    .dashboard-header {
        background: linear-gradient(135deg, var(--header-from) 0%, var(--header-to) 100%);
        padding: 1.1rem 1.6rem;
        border-radius: 14px;
        margin-bottom: 1rem;
        border: 1px solid var(--surface-line);
        box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
    }
    
    .header-title {
        color: #ffffff;
        font-size: 1.6rem;
        font-weight: 700;
        margin-bottom: 0.2rem;
    }
    
    .header-subtitle {
        color: #b0b0d6;
        font-size: 0.9rem;
        font-weight: 300;
    }
    
    /* Custom cards for metrics */
    /* Card text comes from the palette, like the card background.
       .metric-value was hardcoded #ffffff, which was fine while the card
       background was hardcoded dark - and became white-on-white the moment
       the background started following the appearance toggle. The composite
       score, effective date and calculated-at all vanished in light mode.
       Foreground and background have to come from the same source. */
    .metric-card {
        background-color: var(--surface);
        border: 1px solid var(--surface-line);
        padding: 1.5rem;
        border-radius: 12px;
        box-shadow: 0 4px 20px rgba(0,0,0,0.25);
        transition: transform 0.2s ease, border-color 0.2s ease;
    }
    
    .metric-card:hover {
        border-color: #5858cf;
        transform: translateY(-2px);
    }
    
    .metric-title {
        font-size: 0.9rem;
        color: var(--text-muted);
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 1px;
    }
    
    .metric-value {
        font-size: 2.2rem;
        font-weight: 700;
        color: var(--text);
        margin: 0.5rem 0;
    }
    
    .metric-badge {
        display: inline-block;
        padding: 0.25rem 0.6rem;
        border-radius: 20px;
        font-size: 0.8rem;
        font-weight: 600;
    }
    
    .badge-low { background-color: #1b4d3e; color: #7cfc00; }
    .badge-medium { background-color: #634b17; color: #ffbf00; }
    .badge-high { background-color: #5c1d1d; color: #ff4d4d; }

    .override-active {
        background-color: #1a2a4a;
        border-left: 5px solid #0099ff;
        padding: 1rem;
        border-radius: 8px;
        color: #99d6ff;
        margin-bottom: 1.5rem;
        font-size: 0.95rem;
    }

    /* Score strip [2026-09-11]: one row of compact cards opening every
       profile section, so the score is read before the detail. Surface and
       text from the palette, like .metric-card, so both themes stay legible;
       the left rule carries the status. */
    /* One row per strip. The explicit bottom margin is the gap to the next
       element: Streamlit's own gap is cancelled by the negative margin it
       puts under every markdown block, which is what made strips overlap
       the tables, warnings and charts below them. */
    .score-strip {
        display: flex;
        flex-wrap: wrap;
        align-items: stretch;
        gap: 0.75rem;
        margin: 0.2rem 0 1.6rem 0;
    }
    .score-strip .score-card {
        flex: 1 1 0;
        min-width: 11rem;
    }
    /* A card alone in its row keeps a card's width instead of stretching
       across the page (the header, since its other cards were removed). */
    .score-strip .score-card:only-child {
        flex: 0 1 24rem;
    }
    .score-card {
        background-color: var(--surface);
        border: 1px solid var(--surface-line);
        border-left: 4px solid var(--surface-line);
        padding: 0.7rem 0.9rem;
        border-radius: 10px;
    }
    .score-card .sc-title {
        font-size: 0.72rem;
        color: var(--text-muted);
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 0.6px;
    }
    .score-card .sc-value {
        font-size: 1.55rem;
        font-weight: 700;
        color: var(--text);
        line-height: 1.25;
        margin: 0.15rem 0;
    }
    .score-card .sc-sub {
        font-size: 0.8rem;
        color: var(--text-muted);
        line-height: 1.3;
    }
    .score-card.tone-score  { border-left-color: #5858cf; }
    .score-card.tone-ok     { border-left-color: #2e9e6a; }
    .score-card.tone-review { border-left-color: #d49a1f; }
    .score-card.tone-input  { border-left-color: #d9534f; }

    /* Expropriation flag - deliberately louder than the boxes above.
       This is display-only per SPEC.md §7 (not part of the composite),
       but it's the one thing on the profile that should grab attention
       first when set. */
    .expropriation-flag-active {
        background-color: #5c1d1d;
        border: 2px solid #ff4d4d;
        padding: 1.25rem 1.5rem;
        border-radius: 12px;
        color: #ffffff;
        margin-bottom: 1.5rem;
        font-size: 1.05rem;
        font-weight: 700;
        box-shadow: 0 4px 20px rgba(255, 77, 77, 0.35);
    }

    .expropriation-flag-quiet {
        background-color: var(--surface);
        border-left: 3px solid #3a3a5c;
        padding: 0.6rem 1rem;
        border-radius: 8px;
        color: var(--text-muted);
        margin-bottom: 1.5rem;
        font-size: 0.85rem;
    }

    </style>
    """,
    unsafe_allow_html=True
)

# Database lookup utilities
_MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _period_of(iso_date):
    """'2026-06-30' -> 'Jun 2026'.

    Oxford Economics points are stored dated to the LAST day of their period
    (see backend/ingestion/oxford_economics.py), so the month is the period
    that closed. Returns "" for anything unparseable, so a missing value
    renders blank rather than raising inside a table cell.
    """
    if not isinstance(iso_date, str) or len(iso_date) < 7:
        return ""
    try:
        return f"{_MONTH_NAMES[int(iso_date[5:7]) - 1]} {iso_date[:4]}"
    except (ValueError, IndexError):
        return ""


# How long a computed view of the register is reused for.
#
# These are expensive reads, not state: every analyst write clears them
# explicitly (run_command / run_commands) and so does the refresh button, so
# a long life cannot show a stale answer after a change made in the app. It
# only decides how often someone pays the rebuild for data that arrived from
# outside - an ingestion run in another terminal.
CACHE_TTL_SECONDS = 1800


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def run_query(query, params=None):
    """One read, cached by (query, params).

    CACHED because Streamlit reruns the whole script on every interaction, and
    a page re-asks the same questions each time: the country profile alone makes
    fifteen reads of the latest-observations view, and every one of them was
    paid again when a section was expanded or a tab was clicked.

    Safe to cache because nothing here is state: every analyst write goes
    through run_command / run_commands, which clear this alongside the other
    caches, and the refresh button clears it too. The TTL only decides how long
    data that arrived from OUTSIDE the app - an ingestion run in another
    terminal - can go unnoticed.

    Streamlit returns a copy of a cached DataFrame, so a caller that edits the
    result cannot corrupt the cache.
    """
    conn = get_db_connection()
    try:
        return pd.read_sql_query(query, conn, params=params)
    finally:
        conn.close()


# The welcome screen, once per browser tab [user, 2026-12-15]. Sent as early as
# the query helper exists, so the page loads behind it.
welcome.show(st, run_query("SELECT iso_code FROM countries;")["iso_code"])

def run_command(sql, params=None):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
        conn.commit()
    finally:
        conn.close()
    # Every analyst write can move a dimension, so the gathered inputs are
    # recomputed on the next read rather than served from the cache.
    _operating_reference_all.clear()
    _by_source_all.clear()
    _quarterly_trends.clear()
    _reserves_resolutions.clear()
    _fx_volatility_all.clear()
    _signals_all.clear()
    run_query.clear()


def run_commands(statements):
    """Several writes that belong together, committed together or not at all.

    Dimension K is saved as two judgements and one fact under one as-of date;
    a failure after the first insert must not leave a half-recorded K.
    """
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            for sql, params in statements:
                cur.execute(sql, params)
        conn.commit()
    finally:
        conn.close()
    _operating_reference_all.clear()
    _by_source_all.clear()
    _quarterly_trends.clear()
    _reserves_resolutions.clear()
    _fx_volatility_all.clear()
    _signals_all.clear()
    run_query.clear()


@st.cache_data(ttl=CACHE_TTL_SECONDS,
               show_spinner="Reading the register\N{HORIZONTAL ELLIPSIS}")
def _operating_reference_all():
    """Every market's Operating Reference inputs, dimensions and composite.

    The SAME gatherer the scoring engine stores from
    (backend/operating_reference_inputs.py), so the composite on screen and
    the stored one are one calculation. It reads every source for 54 markets
    - a few seconds - so the RESULT is cached (plain data, never a
    connection). Any analyst write clears it; a new ingestion run shows within
    five minutes.
    """
    conn = get_db_connection()
    try:
        return gather_operating_reference(conn)
    finally:
        conn.close()


@st.cache_data(ttl=CACHE_TTL_SECONDS,
               show_spinner="Reading the score history\N{HORIZONTAL ELLIPSIS}")
def _quarterly_trends():
    """Every market's trend, read from its own composite by quarter.

    The quarters are computed once and STORED (backend/quarterly_composites.py):
    each one reconstructs the whole register at a past quarter-end, which takes
    about ten seconds, and the answer never changes afterwards because the data
    it reads is append-only and dated. A quarter already stored costs one query.
    """
    conn = get_db_connection()
    try:
        # Builds any quarter not yet stored - only on a fresh database or the
        # first load of a new quarter. NOTHING is drawn in here [2026-12-12]: a
        # cached function that calls a Streamlit element (it used to toast
        # "Built the composite history") has that element REPLAYED on later
        # cache hits, and Streamlit 1.64 refuses to replay it inside a layout
        # block the function did not create - CacheReplayClosureError, the
        # profile page down on the first day of every quarter.
        ensure_history(conn, selected_methodology)
        return trend_for_all(conn, selected_methodology, _operating_reference_all())
    finally:
        conn.close()


@st.cache_data(ttl=CACHE_TTL_SECONDS,
               show_spinner="Reading every market's signals\N{HORIZONTAL ELLIPSIS}")
def _signals_all():
    """{iso: [signal]} for the whole register - plain dicts, never a connection."""
    conn = get_db_connection()
    try:
        return signals_all(conn)
    finally:
        conn.close()


@st.cache_data(ttl=CACHE_TTL_SECONDS,
               show_spinner="Measuring currency volatility\N{HORIZONTAL ELLIPSIS}")
def _fx_volatility_all():
    """{iso: (volatility %, score)} for every market, from its own series.

    Per SOURCE, so the same single-series rule the profile uses applies here:
    the register table and the country page must not disagree about a market's
    volatility, and they would if one spliced two feeds and the other did not.
    """
    from backend.scoring.fx_volatility import (
        annualised_volatility, choose_series, infer_frequency,
        score_volatility, window_for_period)

    cfg = run_query(
        """
        SELECT b.lower_bound, b.upper_bound, b.score, c.lookback_window_days
        FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id
        WHERE c.indicator_code = 'FX_VOLATILITY'
        ORDER BY COALESCE(b.lower_bound, -999999);
        """)
    bands = cfg.to_dict("records") if not cfg.empty else []
    days = int(cfg["lookback_window_days"].iloc[0]) if not cfg.empty else 365

    rates_df = run_query(
        """
        SELECT qo.country_code, sim.source_code, qo.as_of_date, qo.value
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim
          ON qo.source_indicator_mapping_id = sim.id
        WHERE sim.indicator_code = 'FX_RATE_USD'
        ORDER BY qo.country_code, qo.as_of_date;
        """)
    out = {}
    if rates_df.empty:
        return out
    for iso, frame in rates_df.groupby("country_code"):
        by_source = {src: list(zip(g["as_of_date"], g["value"]))
                     for src, g in frame.groupby("source_code")}
        _, rates = choose_series(by_source, FX_SOURCE_PRIORITY)
        if not rates:
            continue
        frequency = infer_frequency(rates)
        if not frequency:
            continue
        value = annualised_volatility(
            rates, window=window_for_period(rates, days), frequency=frequency)
        if value is not None:
            out[iso] = (value, score_volatility(value, bands))
    return out


@st.cache_data(ttl=CACHE_TTL_SECONDS,
               show_spinner="Comparing the sources\N{HORIZONTAL ELLIPSIS}")
def _by_source_all():
    """Every market's figure from every source, one row each.

    Around fifteen scans of v_latest_quantitative_observations plus a
    volatility computation per source, so the RESULT is cached exactly as the
    gatherer's is - and cleared by the same writes, since an analyst entry can
    change what a column shows.
    """
    conn = get_db_connection()
    try:
        return by_source_rows(conn, _operating_reference_all())
    finally:
        conn.close()


def _quarter_countdown_notice():
    """How long this quarter has left, red when the window is closing.

    [user, 2026-09-27] The quarter that is running is the one being scored: when
    it closes, whatever was last calculated inside it becomes history and cannot
    be revised. So the last days before a quarter-end are the window for
    refreshing the sources, and the notice turns red inside them.

    Everything here is computed from the day, never dated in code: on 1 January
    2027 it counts down to the end of Q1 2027 without being told.
    """
    c = quarter_countdown(datetime.date.today())
    days = c["days_left"]
    when = ("today" if days == 0 else "tomorrow" if days == 1
            else f"in {days} days")
    if c["urgent"]:
        st.error(
            f"**{c['label']} ends {when}** ({c['end']:%d %b %Y}). Whatever is "
            f"calculated last inside this quarter is what the register keeps for "
            f"it. Refresh the sources and recalculate from **Data Ingestion Audit** "
            f"before it closes \N{EM DASH} after that the next figures belong to "
            f"{c['next_label']}.")
    else:
        st.info(
            f"**{c['label']} ends {when}** ({c['end']:%d %b %Y}). The last "
            f"calculation inside a quarter is the one it keeps.")


def _composite_band(value):
    """(band, qualitative assessment) for a composite, from tier_thresholds."""
    if value is None:
        return None, None
    tiers = run_query(
        "SELECT tier_name, lower_bound, upper_bound, qualitative_assessment "
        "FROM tier_thresholds WHERE methodology_version = ?;", (selected_methodology,))
    for t in tiers.itertuples():
        if t.lower_bound <= value <= t.upper_bound:
            return t.tier_name, t.qualitative_assessment
    return None, None


_TREND_TONE = {"Improving": "ok", "Stable": "neutral", "Deteriorating": "input"}


def _trend_marker_card(inputs, key):
    """This indicator, now against a year earlier - for the section it lives in.

    key is rating / reserves / currency. The comparison is twelve months back
    (seed: TREND_WINDOW_DAYS), and the card says what was compared.

    NOT the market's trend. That is read from the composite's own history by
    quarter (backend/score_history.py) and shown once, in the header. These
    cards answer a narrower question - did THIS indicator move over the year -
    which is what someone reading the reserves section wants to know, and they
    stay in their sections for that reason [user, 2026-09-28].
    """
    if inputs is None:
        return None
    t = inputs["trend"]
    m = t["markers"][key]
    dash = "\N{EM DASH}"
    arrow = " \N{RIGHTWARDS ARROW} "
    since = t.get("compared_with") or dash

    def num(v, fmt):
        return dash if v is None else fmt.format(v)

    if key == "rating":
        title = "Rating, against a year earlier"
        sub = (f"{m['then'] or dash} ({m['outlook_then'] or 'no outlook'}) on {since}" + arrow
               + f"{m['now'] or dash} ({m['outlook_now'] or 'no outlook'}) now")
    elif key == "reserves":
        title = "Reserve cover, against a year earlier"
        sub = (f"{num(m['then'], '{:.2f}')} months ({m.get('then_as_of') or dash})" + arrow
               + f"{num(m['now'], '{:.2f}')} ({m.get('now_as_of') or dash}) \N{MIDDLE DOT} same source, "
               f"a year apart \N{MIDDLE DOT} moves on more than {num(m['threshold'], '{:g}')} month"
               + (" \N{MIDDLE DOT} LATEST FIGURE PREDATES THE WINDOW" if m.get("dated") else ""))
    else:
        title = "Currency, against a year earlier"
        sub = (f"worst {DEPRECIATION_WINDOW_MONTHS}-month depreciation "
               f"{num(m['then'], '{:.1f}')}% a year earlier" + arrow
               + f"{num(m['now'], '{:.1f}')}% now \N{MIDDLE DOT} breach above "
               f"{num(m['threshold'], '{:g}')}%")
    return {"title": title, "value": m["value"] or "not computable",
            "sub": sub if m["value"] else sub + " \N{MIDDLE DOT} a figure is missing",
            "tone": _TREND_TONE.get(m["value"], "neutral")}

def _dimension_cards(inputs):
    """The four dimension cards - I, J, K, L - each saying what it rests on."""
    dash = "\N{EM DASH}"
    dot = " \N{MIDDLE DOT} "

    def sc(v):
        return dash if v is None else f"{v:.0f}"

    c = inputs["components"]
    r = c["rating"]
    ps = c["political_stability"] or {}
    if r["score"] is None:
        i_sub = f"no rating \N{EM DASH} political stability {sc(ps.get('score'))} alone (rule 2)"
    else:
        i_sub = (f"rating {r['value']} {sc(r['score'])}"
                 + (" (analyst)" if r["basis"] == "ANALYST"
                    else " (IMF debt distress)" if r["basis"] == "LIC_DSA" else "")
                 + (" OUT OF DATE" if r["stale"] else "")
                 + dot + f"political stability {sc(ps.get('score'))}")
    res = c["reserves"]
    j_sub = (f"reserves {sc(res['score'])}" + dot + f"currency {sc(c.get('currency'))}"
             + (" (reserves out of date)" if res.get("status") == "STALE_FALLBACK" else ""))
    rep = c.get("repatriation") or {}
    if inputs["K"] is None:
        k_sub = "not assessed \N{EM DASH} analyst entry needed"
    elif c.get("k_source") == "REPATRIATION_SHEET":
        k_sub = (f"repatriation risk assessment, {rep.get('as_of_date')}"
                 + (dot + "FLOOR, Q2 not confirmed" if rep.get("floor") else ""))
    else:
        k_sub = (f"convertibility {c['convertibility']}" + dot + f"transfer {c['transfer']}"
                 # The cap is named only where it BINDS: a K of 2 with
                 # registration required is not "capped at 4".
                 + (dot + f"capped at {ENTRY_REGISTRATION_CAP}, registration"
                    if c["entry_registration"]
                    and min(c["convertibility"], c["transfer"]) > inputs["K"] else ""))
    rq, rl = c["regulatory_quality"] or {}, c["rule_of_law"] or {}
    l_sub = f"regulatory quality {sc(rq.get('score'))}" + dot + f"rule of law {sc(rl.get('score'))}"

    def card(letter, title, sub):
        v = inputs[letter]
        flagged = ((letter == "I" and r["stale"])
                   or (letter == "K" and c.get("k_source") == "REPATRIATION_SHEET"
                       and rep.get("floor")))
        return {"title": title,
                "value": f"{v} / 5" if v is not None else dash,
                "sub": sub,
                "tone": "input" if v is None else "review" if flagged else "score"}

    return [card("I", "Sovereign", i_sub), card("J", "External & currency", j_sub),
            card("K", "Convertibility & transfer", k_sub), card("L", "Regulatory", l_sub)]




@st.dialog("Edit indicator value")
def _edit_indicator_dialog(country_code, indicator_code, indicator_name):
    """A modal for correcting one indicator, or filling a gap in it.

    Editing writes an analyst_overrides row carrying the value it replaced.
    The observation underneath is never touched, so what the source published
    stays exactly what the source published and the change is reversible from
    the Change Log.

    The date defaults to TODAY because the register resolves by recency: an
    edit dated today outranks anything published so far, while one dated in
    the past corrects that period only and a later source value will
    supersede it.
    """
    # MEASURED only. What is being replaced is what the register ASSERTS, and
    # the register does not assert a projection: Oxford publishes Algeria's
    # reserve cover out to December 2026, and the newest row by date was that
    # forecast while the section above the button scored the measured March
    # figure. The analyst then saw one number on the card and a different one
    # in the box offering to change it.
    current = run_query(
        """
        SELECT v.effective_value, v.as_of_date, v.source_type,
               COALESCE(ds.name, sim.source_code) AS source_name
        FROM v_effective_observations v
        LEFT JOIN quantitative_observations qo
               ON qo.id = v.active_quantitative_observation_id
        LEFT JOIN source_indicator_mappings sim
               ON sim.id = qo.source_indicator_mapping_id
        LEFT JOIN data_sources ds ON ds.code = sim.source_code
        WHERE v.country_code = ? AND v.indicator_code = ?
          AND COALESCE(qo.is_forecast, 0) = 0
        ORDER BY v.as_of_date DESC LIMIT 1;
        """,
        (country_code, indicator_code),
    )
    # An analyst value carries no is_forecast, so the filter above never hides
    # one; only a source projection is set aside, and it is still named, since
    # "nothing held" and "nothing measured yet" are different statements.
    projected = run_query(
        """
        SELECT qo.as_of_date, qo.value
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim
          ON sim.id = qo.source_indicator_mapping_id
        WHERE qo.country_code = ? AND sim.indicator_code = ?
          AND qo.is_forecast = 1
        ORDER BY qo.as_of_date DESC LIMIT 1;
        """,
        (country_code, indicator_code),
    )

    st.markdown(f"**{indicator_name}**")
    if current.empty:
        st.caption("No measured value held \u2014 this will create one.")
        prior_value = None
    else:
        row = current.iloc[0]
        prior_value = row["effective_value"]
        origin = row["source_name"] or {
            "ASSESSMENT": "analyst assessment",
            "OVERRIDE": "analyst override"}.get(row["source_type"], "\u2014")
        st.caption(f"Currently **{prior_value}** as of {row['as_of_date']} "
                   f"\u00b7 from {origin}")
    if not projected.empty:
        _p = projected.iloc[0]
        st.caption(f"The source also publishes **{_p['value']}** for "
                   f"{_p['as_of_date']}, which is a projection and is not scored.")

    # A rating is chosen, never typed: see _allowed_values.
    choices = _allowed_values(indicator_code)
    with st.form(f"edit_{indicator_code}"):
        if choices:
            picked = st.selectbox(
                "New value", list(choices), index=None,
                placeholder="Choose a value\N{HORIZONTAL ELLIPSIS}")
            new_value = choices.get(picked, "")
            if indicator_code == "SOVEREIGN_RISK":
                st.caption(
                    "All three agencies' conventional grades, best first. Fitch "
                    "uses S&P's scale. Enter the rating as the agency publishes "
                    "it \N{EM DASH} the register converts and bands it.")
        else:
            new_value = st.text_input(
                "New value", placeholder="e.g. 4.61")
        edit_date = st.date_input("As-of date", datetime.date.today())
        reason = st.text_area(
            "Reason (required)",
            placeholder="Why is this being changed? Cite the source if it came from "
                        "your own research.")
        c_save, c_cancel = st.columns(2)
        saved = c_save.form_submit_button("Save", width="stretch")
        cancelled = c_cancel.form_submit_button("Cancel", width="stretch")

    if cancelled:
        st.rerun()
    if saved:
        if not (new_value or "").strip():
            st.error("A value is required.")
        elif not reason.strip():
            st.error("A reason is mandatory \u2014 it is what makes the change auditable.")
        else:
            # The value being replaced ON THAT DATE, snapshotted so the change
            # log can say what it was and undo can explain itself.
            same_date = run_query(
                """
                SELECT effective_value FROM v_effective_observations
                WHERE country_code = ? AND indicator_code = ? AND as_of_date = ?;
                """,
                (country_code, indicator_code, edit_date.isoformat()),
            )
            overridden = (same_date["effective_value"].values[0]
                          if not same_date.empty else None)
            run_command(
                """
                INSERT INTO analyst_overrides
                  (country_code, indicator_code, as_of_date, override_value,
                   overridden_value, justification, analyst_id)
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (country_code, indicator_code, edit_date, new_value.strip(),
                 overridden, reason, ANALYST_ID),
            )
            st.success("Saved.")
            st.rerun()


def _allowed_values(indicator_code):
    """Values an analyst may choose for this indicator, or None for free text.

    Ratings come from sovereign_rating_scale - every conventional grade for
    S&P, Fitch and Moody's, ordered best first - so the choice cannot be
    misspelled onto a scale that does not have it. Other categorical
    indicators offer their own seeded band values. Returns {label: value}.
    """
    if indicator_code == "SOVEREIGN_RISK":
        df = run_query(
            "SELECT agency_scale, rating, notch FROM sovereign_rating_scale "
            "ORDER BY notch DESC, agency_scale;")
        if df.empty:
            return None
        options = {}
        for row in df.itertuples():
            # Fitch is not a separate column: SPEC section 3 puts it on S&P's
            # scale, and the seed follows that.
            scale = "S&P / Fitch" if row.agency_scale == "S&P" else row.agency_scale
            options[f"{row.rating}  \N{EM DASH}  {scale}"] = row.rating
        return options

    df = run_query(
        """
        SELECT DISTINCT b.input_value_exact, b.score
        FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id
        WHERE c.indicator_code = ? AND b.input_value_exact IS NOT NULL
        ORDER BY b.score DESC;
        """,
        (indicator_code,)
    )
    if df.empty:
        return None
    return {f"{r.input_value_exact}  \N{EM DASH}  scores {r.score:.0f}": r.input_value_exact
            for r in df.itertuples()}


def _edit_button(indicator_code, indicator_name, key_suffix=""):
    """The Edit control that sits at the top of a section.

    One per indicator rather than a single edit page: the analyst notices a
    wrong value while looking at it, and making her go elsewhere to fix it is
    how stale values survive.
    """
    if st.button("\N{PENCIL} Edit", key=f"edit_btn_{indicator_code}{key_suffix}"):
        _edit_indicator_dialog(selected_country_code, indicator_code, indicator_name)


def _actuals_note(frame, labels=None, code_col="indicator_code"):
    """Where each series' ACTUALS END, and at what resolution. Read, not typed.

    [user, 2026-09-29: "you started projections from January 2026 ... you missed
    two recent quarters that are present as actual data"]. They had not been
    missed - the series on that chart end their measured span at 2025Q4, while
    the sovereign risk score beside them runs to 2026Q2 - but nothing on the
    page said so, and a dashed line leaving Dec 2025 for Dec 2026 is
    indistinguishable from a register that is two quarters behind.

    Oxford's historical end is PER SERIES and PER MARKET, and the resolution is
    too (`pick_frequency`), so neither can be stated once for the section. Both
    come off the rows being plotted.
    """
    if frame is None or frame.empty:
        return None
    labels = labels or {}
    parts = []
    for code, rows in (frame.groupby(code_col) if code_col in frame.columns
                       else [(None, frame)]):
        actual = rows[rows["is_forecast"] == 0]
        if actual.empty:
            parts.append(f"**{labels.get(code, code)}**: no measured value \N{EM DASH} "
                         "everything held is a projection")
            continue
        last = actual.sort_values("as_of_date").iloc[-1]
        # frequency is stored per row; older rows predate it, so it is stated
        # only where the source recorded it.
        resolution = last.get("frequency") if "frequency" in actual.columns else None
        shape = f", {str(resolution).lower()}" if resolution else ""
        tail = "" if len(rows) == len(actual) else ", projected after"
        parts.append(f"**{labels.get(code, code)}**: actual to "
                     f"{_period_of(last['as_of_date'])}{shape}{tail}")
    return "Oxford publishes a different historical end per series \N{EM DASH} " \
           + "; ".join(parts) + "."


def _add_measured_and_forecast(fig, frame, name, color=None, x="as_of_date",
                               y="value", forecast_col="is_forecast",
                               hovertemplate=None):
    """Plot one series solid where measured, dashed where projected.

    Sources ship projections inside the same series as actuals - Oxford
    always, FRED for the last year or two of every annual series - and the
    two must not read alike. Dropping the projections instead is worse: the
    line just stops, and a market whose recent years are entirely forecast
    looks like a market that stopped reporting.

    The dashed run starts AT the last measured point, so the two segments
    meet rather than leaving a gap the width of one period. Both carry the
    same colour and one legend entry, because they are one series.
    """
    if frame is None or frame.empty:
        return
    frame = frame.sort_values(x)
    measured = frame[frame[forecast_col] == 0]
    forecast = frame[frame[forecast_col] == 1]

    line = dict(width=2.5)
    if color:
        line["color"] = color

    # A caller that knows its units passes a hovertemplate; the name is
    # prefixed here so every series labels itself the same way.
    hover = (f"<b>{name}</b><br>{hovertemplate}") if hovertemplate else None

    # Markers only where points are sparse enough to be read individually.
    # Frankfurter returns ~1,000 daily quotes for a three-year window, and
    # markers on that many points draw a solid smear over the line.
    DENSE = 120
    mode = "lines" if len(frame) > DENSE else "lines+markers"

    if not measured.empty:
        fig.add_trace(go.Scatter(
            x=pd.to_datetime(measured[x]), y=measured[y].astype(float),
            mode=mode, name=name, line=dict(**line),
            legendgroup=name,
            **({"hovertemplate": hover} if hover else {}),
        ))
    if not forecast.empty:
        # Bridge from the last measured point so the dashed run continues
        # the solid one instead of floating away from it.
        bridge = measured.tail(1)
        joined = pd.concat([bridge, forecast]) if not measured.empty else forecast
        fig.add_trace(go.Scatter(
            x=pd.to_datetime(joined[x]), y=joined[y].astype(float),
            mode="lines+markers",
            name=f"{name} (projection)",
            line=dict(dash="dash", **line),
            marker=dict(symbol="circle-open"),
            legendgroup=name,
            # One legend entry per series: the projection run joins its
            # series' entry, and its dashes say what it is. It gets its own
            # entry only when there is no measured run to join.
            showlegend=measured.empty,
            **({"hovertemplate": f"<b>{name} (projection)</b><br>{hovertemplate}"}
               if hovertemplate else {}),
        ))



# How far two sources' coverage may drift apart before their figures stop
# being comparable at all. 45 days is a month and a half: enough that a
# monthly source one publication behind a daily one is still treated as
# like-for-like, little enough that a genuinely stale feed is caught.
# Named here rather than written into an `if` so the reasoning travels with
# the number and one edit changes every use.
COMPARABILITY_LAG_DAYS = 45

# How far apart two feeds' QUOTES may sit, on the dates they both cover,
# before the difference stops being rounding and starts being a conflict.
#
# 1% is generous for an exchange rate: independent central-bank compilations
# of the same currency normally sit within a few tenths of a percent, and
# the IMF's end-of-period convention against a daily close explains that
# much on its own. Beyond 1% the two are not quoting the same thing.
QUOTE_AGREEMENT_PCT = 1.0


def _coverage(frames_by_source):
    """{source: DataFrame} -> {source: (first_date, last_date, n)}.

    Every span comes from the data. Nothing about a source's coverage is
    written down anywhere in this file.
    """
    out = {}
    for src, frame in frames_by_source.items():
        if frame is None or frame.empty:
            continue
        dates = [str(d)[:10] for d in frame["as_of_date"]]
        out[src] = (min(dates), max(dates), len(dates))
    return out


def _shared_window(coverage):
    """The period every source covers: latest start, earliest end.

    None when they do not overlap at all - which is a real answer, not a
    missing one, and the caller must say so rather than compare anyway.
    """
    if len(coverage) < 2:
        return None
    start = max(c[0] for c in coverage.values())
    end = min(c[1] for c in coverage.values())
    return (start, end) if start <= end else None


def _measured_agreement(frames_by_source, window=None):
    """How closely two sources agree ON THE DATES THEY SHARE.

    Returns (mean_abs_pct, max_abs_pct, n_shared_dates), or None when fewer
    than two sources share any date.

    This exists because the note used to CLAIM the sources agree closely.
    A claim about data belongs in the data, not in a sentence somebody typed
    once - if these two ever diverge, the number moves and the note says so
    by itself.

    The difference is expressed against the MIDPOINT of the two values, so
    it is symmetric: neither source is treated as the truth the other is
    measured against.
    """
    series = {}
    for src, frame in frames_by_source.items():
        if frame is None or frame.empty:
            continue
        by_date = {}
        for d, v in zip(frame["as_of_date"], frame["value"]):
            d = str(d)[:10]
            if window and not (window[0] <= d <= window[1]):
                continue
            try:
                by_date[d] = float(v)
            except (TypeError, ValueError):
                continue
        if by_date:
            series[src] = by_date
    if len(series) < 2:
        return None

    names = sorted(series)
    a, b = series[names[0]], series[names[1]]
    shared = sorted(set(a) & set(b))
    diffs = []
    for d in shared:
        midpoint = (a[d] + b[d]) / 2
        if midpoint:
            diffs.append(abs(a[d] - b[d]) / abs(midpoint) * 100)
    if not diffs:
        return None
    return (sum(diffs) / len(diffs), max(diffs), len(diffs))




# ---- Profile layout [2026-09-11] ---------------------------------------
#
# Section charts are 300px, not Plotly's default 450: the charts were the
# single largest cause of scrolling on the profile, and at 300 two sit side
# by side legibly.
CHART_HEIGHT = 320

# Legends BELOW the plot. Above it they collided with the title - both
# Reserves charts, and the Oxford ratings chart with four entries. Plotly
# widens the bottom margin to fit a legend placed here, so the plot area
# shrinks rather than the legend overlapping it.
LEGEND_BELOW = dict(orientation="h", yanchor="top", y=-0.2, x=0,
                    font=dict(size=11))
CHART_MARGIN = dict(t=44, b=10, l=10, r=10)

# The twelve-month volatility shown BESIDE the scored figure, as context.
# The SCORED window is methodology and comes from seed data
# (methodology_indicator_configs); this one is a display convention - "the
# last year" - and scores nothing.
CONTEXT_VOL_DAYS = 365

# The Operating Reference v1.0 measures depreciation over rolling THREE-month
# windows ("the worst rolling three-month depreciation in the last 12
# months"). The 12-month lookback and the band table are seed data under
# FX_DEPRECIATION_3M; the window length is the document's definition of the
# indicator itself, so it sits here, named, and every label on screen is
# built from it.
DEPRECIATION_WINDOW_MONTHS = 3


def _volatility_window_days():
    """The FX volatility lookback, from the seed. None if it is not seeded."""
    df = run_query(
        "SELECT lookback_window_days FROM methodology_indicator_configs "
        "WHERE indicator_code = 'FX_VOLATILITY' AND lookback_window_days IS NOT NULL "
        "LIMIT 1;")
    if df.empty or pd.isna(df["lookback_window_days"].iloc[0]):
        return None
    return int(df["lookback_window_days"].iloc[0])


def _window_label(days):
    """1095 -> '3 years', 365 -> '1 year', anything else -> 'N days'."""
    if not days:
        return "\N{EM DASH}"
    if days % 365 == 0:
        n = days // 365
        return f"{n} year{'s' if n != 1 else ''}"
    return f"{days} days"


def _download_table(frame, stem, key, sheet_name="Data", label="Download as Excel"):
    """A download button under a table. Silent when there is nothing to send."""
    if frame is None or len(frame) == 0:
        return
    st.download_button(
        f"\N{DOWNWARDS ARROW} {label}",
        data=excel_bytes(frame, sheet_name),
        file_name=f"{stem}_{datetime.date.today().isoformat()}.xlsx",
        mime=("application/vnd.openxmlformats-officedocument."
              "spreadsheetml.sheet"),
        key=key)


def _score_strip(cards):
    """One row of compact cards that opens a profile section.

    Each card is {title, value, sub, tone}; tone is one of score / ok /
    review / input / neutral and colours the card's left rule. None entries
    are skipped, so a section can list optional cards without branching.

    Values are HTML-escaped: they come from source data, and a rating or a
    country name with an ampersand must not break the markup. No '$' may
    appear in card text - Streamlit's markdown would read it as maths.
    """
    import html as _html
    cards = [c for c in cards if c]
    if not cards:
        return
    # ONE markdown block for the whole row, not one per st.columns cell:
    # separate blocks each carried Streamlit's negative bottom margin and
    # could not match heights, so the row overlapped what came next.
    items = "".join(
        f'<div class="score-card tone-{card.get("tone", "neutral")}">'
        f'<div class="sc-title">{_html.escape(str(card["title"]))}</div>'
        f'<div class="sc-value">{_html.escape(str(card["value"]))}</div>'
        f'<div class="sc-sub">{_html.escape(str(card.get("sub", "")))}</div>'
        f'</div>'
        for card in cards)
    st.markdown(f'<div class="score-strip">{items}</div>', unsafe_allow_html=True)

# Band tables read from seed data, never restated here. Both helpers take
# whatever rows the database holds, so editing a threshold in db/seed.sql
# changes the score, the wording under it and the table in "About these
# indicators" together - the spreadsheet failure this register exists to
# stop was a stated rule and a displayed number drifting apart.
def _bands_for(indicator_code):
    df = run_query(
        """
        SELECT b.lower_bound, b.upper_bound, b.input_value_exact, b.score
        FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id
        WHERE c.indicator_code = ?
        ORDER BY COALESCE(b.lower_bound, -999999);
        """,
        (indicator_code,)
    )
    return df.to_dict("records") if not df.empty else []


def _reserves_gate_text():
    """The reserves freshness gate in words, from the seeded window.

    Typed as "24 months" in two panels while the number itself lives in
    db/seed.sql - so editing the seed used to leave the explanation behind.
    """
    df = run_query(
        """
        SELECT c.lookback_window_days
        FROM methodology_indicator_configs c
        WHERE c.indicator_code = 'RESERVES_MONTHS_IMPORT'
          AND c.lookback_window_days IS NOT NULL
        LIMIT 1;
        """
    )
    if df.empty or pd.isna(df["lookback_window_days"].iloc[0]):
        return "the methodology window"
    return _window_label(int(df["lookback_window_days"].iloc[0]))


def _fallback_max_age_days():
    """How old Oxford's rating figure may be and still stand in for an agency.

    Seed data (v1.3.0-sovereign-fallback-draft), never a literal here. None
    means no row is seeded, and the gate is then not applied at all rather
    than silently invented.
    """
    df = run_query(
        """
        SELECT c.lookback_window_days
        FROM methodology_indicator_configs c
        WHERE c.methodology_version = 'v1.3.0-sovereign-fallback-draft'
          AND c.indicator_code = 'SOVEREIGN_RATING_CREDR';
        """
    )
    if df.empty or pd.isna(df["lookback_window_days"].iloc[0]):
        return None
    return int(df["lookback_window_days"].iloc[0])


def _depreciation_config():
    """(bands, lookback months) for FX_DEPRECIATION_3M, from the seed.

    The lookback is stored in days like every other window (365) and read here
    as months, since the measure works on calendar months.
    """
    bands = _bands_for("FX_DEPRECIATION_3M")
    df = run_query(
        "SELECT lookback_window_days FROM methodology_indicator_configs "
        "WHERE indicator_code = 'FX_DEPRECIATION_3M';")
    if df.empty or pd.isna(df["lookback_window_days"].iloc[0]):
        return bands, None
    return bands, max(1, round(int(df["lookback_window_days"].iloc[0]) * 12 / 365))


def _dep36_months():
    """The cumulative-depreciation window in months, from the seed (1095 days)."""
    df = run_query("SELECT lookback_window_days FROM methodology_indicator_configs "
                   "WHERE indicator_code = 'FX_DEPRECIATION_36M';")
    if df.empty or pd.isna(df["lookback_window_days"].iloc[0]):
        return None
    return round(int(df["lookback_window_days"].iloc[0]) * 12 / 365)


def _month_label(year_month):
    """'2025-12' -> 'Dec 2025'."""
    try:
        return datetime.date(int(year_month[:4]), int(year_month[5:7]), 1).strftime("%b %Y")
    except (TypeError, ValueError):
        return str(year_month)


def _expropriation_window_years():
    """The precedent window in years, from seed data (Operating Reference rule 5).

    Stored as days like every window; 9131 days reads back as 25 calendar years.
    """
    df = run_query(
        "SELECT lookback_window_days FROM methodology_indicator_configs "
        "WHERE methodology_version = 'v1.6.0-expropriation-draft' "
        "AND indicator_code = 'EXPROPRIATION_RISK';")
    if df.empty or pd.isna(df["lookback_window_days"].iloc[0]):
        # Only reachable on a database that was never bootstrapped with the
        # current seed; the Operating Reference's own window stands in.
        return 25
    return max(1, round(int(df["lookback_window_days"].iloc[0]) / 365.25))


def _reserves_bands():
    return _bands_for("RESERVES_MONTHS_IMPORT")


def _reserves_band_text(score):
    """The interval a score came from: '6 to 8 months'."""
    for band in _reserves_bands():
        if abs(float(band["score"]) - float(score)) < 1e-9:
            return interval_text(band, "months")
    return ""


def _rating_band_markdown(bands, scale_rows):
    """The sovereign band table, grouped: 46 rating rows are unreadable.

    Ratings are ordered by their notch from sovereign_rating_scale, so each
    score reads as a range ("BBB- to AAA") rather than a list. Both the
    grouping and the order come from data.
    """
    notch = {r["rating"]: r["notch"] for r in scale_rows
             if r.get("agency_scale") == "S&P"}
    by_score = {}
    for band in bands:
        value = band.get("input_value_exact")
        if value is None or value not in notch:
            continue            # 'Old' and 'NA' are states, not ratings
        by_score.setdefault(float(band["score"]), []).append(value)
    if not by_score:
        return ""
    lines = ["| Score | S&P / Fitch rating |", "|---|---|"]
    for score in sorted(by_score, reverse=True):
        ordered = sorted(by_score[score], key=lambda r: notch[r])
        label = ordered[0] if len(ordered) == 1 else f"{ordered[-1]} to {ordered[0]}"
        lines.append(f"| **{score:.0f}** | {label} |")
    return "\n".join(lines)


def _band_table_markdown(bands, unit="", zero_note=None):
    """A band table for an explainer panel, straight from the seeded rows."""
    rows = seeded_band_rows(bands, unit)
    if not rows:
        return ""
    lines = ["| Score | Value |", "|---|---|"]
    lines += [f"| **{score}** | {text} |" for score, text in rows]
    if zero_note:
        lines.append(f"| **0** | {zero_note} |")
    lines.append("")
    lines.append("Intervals include their lower value and exclude their upper "
                 "one, so a figure on a boundary belongs to the higher band.")
    return "\n".join(lines)


# Reserves-cover resolution lives in backend/operating_reference_inputs.py
# since 2026-09-17, so the register, the profile and the composite read one
# rule: Oxford's goods-basis ratio first, FRED / IMF AFRREO as the flagged
# fallback, the analyst able to override.
_RESERVES_STATUS_TEXT = {
    "PRIMARY": "\u2713 Oxford",
    "ANALYST": "\u2713 Analyst",
    "FALLBACK": "\u26a0 Fallback",
    "STALE_FALLBACK": "\u26a0 Out of date",
    "INPUT_NEEDED": "\u270e Input needed",
}
_RESERVES_SOURCE_TEXT = {
    "FRED": "FRED",
    "WORLD_BANK": "World Bank",
    "TRADING_ECONOMICS_CALC": "calculated",
    "OXFORD_ECONOMICS": "Oxford",
}


def _reserves_status_text(res):
    """Where the figure came from. A pooled market is labelled, not blanked.

    The union is named alongside the source, so the register table still
    says "this is a national estimate for a member of a currency union"
    without withholding the number the source publishes.
    """
    text = _RESERVES_STATUS_TEXT.get(res["status"], res["status"])
    if res["status"] in ("FALLBACK", "STALE_FALLBACK") and res.get("source"):
        text += ": " + _RESERVES_SOURCE_TEXT.get(res["source"], res["source"])
    if res.get("pool") and res["value"] is not None:
        text += f" \N{MIDDLE DOT} national estimate, pooled at the {res['pool']}"
    return text


@st.cache_data(ttl=CACHE_TTL_SECONDS,
               show_spinner="Resolving reserve cover\N{HORIZONTAL ELLIPSIS}")
def _reserves_resolutions():
    """Every market's reserves cover, resolved - see reserves_resolutions().

    CACHED: this reads the whole register and was being recomputed on every
    rerun, which is every filter change on All Countries - seven seconds a
    click. Cleared by the same writes that clear the gatherer.
    """
    conn = get_db_connection()
    try:
        return backend_reserves_resolutions(conn)
    finally:
        conn.close()


# HEADER
st.markdown(
    """
    <div class="dashboard-header">
        <div class="header-title">🌍 Country Risk Register & Dashboard</div>
        <div class="header-subtitle">Internal risk monitoring, transparent methodologies, and complete audit trail.</div>
    </div>
    """,
    unsafe_allow_html=True
)

# Sidebar filters

# Fetch countries & methodologies
countries_df = run_query("SELECT iso_code, name FROM countries ORDER BY name;")
# Only methodologies that can actually SCORE a country are offered.
#
# A methodology needs tier thresholds to turn a composite into a band, so
# their absence is what distinguishes a scoring methodology from a version
# that exists only to hold a band table - v1.1.0-fx-volatility-draft parks
# the FX volatility bands in seed data without being scored from. Without
# this filter it sorted to the top (newest first) and became the default,
# and every country rendered with a null composite.
methodologies_df = run_query(
    """
    SELECT m.version, m.name
    FROM methodologies m
    WHERE EXISTS (SELECT 1 FROM tier_thresholds t
                  WHERE t.methodology_version = m.version)
    ORDER BY m.created_at DESC;
    """
)

if countries_df.empty or methodologies_df.empty:
    st.error("No reference data found. Please run the seed.sql database seeds first.")
    st.stop()

# The methodology is DERIVED, not chosen.
#
# There is exactly one version that can score - a methodology needs tier
# thresholds to turn a composite into a band, and the only other version
# exists solely to hold the FX volatility band table. Offering a dropdown
# with one real option asked the analyst to make a choice that does not
# exist, and offering the draft alongside it was actively dangerous: it
# sorted newest-first, became the default, and rendered every composite
# null. The filter above (tier_thresholds EXISTS) is what keeps that from
# recurring; this line just takes the newest that qualifies.
selected_methodology = methodologies_df["version"].iloc[0]

# Navigation - "All Countries" first so it's the default landing view.
#
# The Analyst Entry Center is gone. Everything an analyst entered there -
# the expropriation flag, the event log, Transfer & Repatriation - now sits
# in the Country Risk Profile beside the indicator it concerns, because
# that is where the analyst is looking when they notice something is wrong.
# A separate data-entry page meant leaving the evidence to go and type.
#
# Change Log is its own page rather than a panel: it is per-country history
# plus undo, and it needs the room.
# Page order [user, 2026-12-12]. "Change Log" is now "Old Edits".
PAGES = ["All Countries", "Country Risk Profile", "Old Edits", "Configuration",
         "History", "Signals", "Data Ingestion Audit"]
page = st.sidebar.radio("Navigate Page", PAGES, key="nav_page")

# The chosen market [user, 2026-12-12]. ONE stored selection, read here so
# every page sees the same market, and a picker at the TOP of each page that
# is about one market (_country_picker) - not a sidebar dropdown that implied
# it filtered every page. Pages about the whole register show none. Still a
# plain dropdown, one click away: switching market is the most common thing
# anyone does here, which is why it was never a two-step button.
_COUNTRY_CODES = list(countries_df["iso_code"])
if st.session_state.get("country_code") not in _COUNTRY_CODES:
    st.session_state["country_code"] = _COUNTRY_CODES[0]
selected_country_code = st.session_state["country_code"]


def _country_label(code):
    return countries_df[countries_df["iso_code"] == code]["name"].values[0]


def _sync_country(widget_key):
    st.session_state["country_code"] = st.session_state[widget_key]


def _missing_label(key):
    """A dimension letter (the default) or an indicator key (a configuration)."""
    dims = dict(DIMENSIONS)
    if key in dims:
        return dims[key]
    labels = dict(zip(*[run_query("SELECT score_key, label FROM scoring_indicators;")[c]
                        for c in ("score_key", "label")]))
    return labels.get(key, key)


def _config_names():
    """{configuration id: name}, the default under None. Through run_query, so
    it is cached and cleared with every write - never a connection left open."""
    frame = run_query("SELECT id, name FROM scoring_configurations;")
    out = {None: CONFIG_DEFAULT_NAME}
    out.update(dict(zip(frame["id"], frame["name"])) if not frame.empty else {})
    return out


def _recalculate_and_snapshot():
    """After a configuration is applied, reset or undone: store the composites,
    rewrite the current quarter, and record a snapshot - so the stored score,
    the History page and Signals all see the change at once."""
    conn = get_db_connection()
    try:
        calculate_operating_reference(datetime.date.today(), selected_methodology, conn=conn)
        gathered = gather_operating_reference(conn)
        record_quarter(conn, selected_methodology, gathered)
        record_snapshot(conn, selected_methodology, gathered)
    finally:
        conn.close()
    _operating_reference_all.clear()
    _by_source_all.clear()
    _quarterly_trends.clear()
    _reserves_resolutions.clear()
    _fx_volatility_all.clear()
    _signals_all.clear()
    run_query.clear()


def _country_picker(widget_key):
    """The market dropdown, at the top of a single-market page.

    Each page has its own widget key: Streamlit forgets a widget's state when
    the page that drew it is not drawn, so the selection lives in
    session_state["country_code"] and every picker is seeded from it before it
    is drawn. The change callback runs BEFORE the rerun, so the whole page,
    including what was read above the picker, shows the new market.
    """
    st.session_state[widget_key] = st.session_state["country_code"]
    _col, _ = st.columns([1, 3])
    _col.selectbox("Country", options=_COUNTRY_CODES, format_func=_country_label,
                   key=widget_key, on_change=_sync_country, args=(widget_key,))

# The analyst identity every write is stamped with. Still the placeholder
# UUID (SPEC.md, "Known issues": the audit trail is not real until identity
# is), but now referenced from ONE constant instead of being retyped at each
# INSERT, so there is a single line to change when identity arrives.
ANALYST_ID = "00000000-0000-0000-0000-000000000000"


if page == "All Countries":
    st.title("🌍 All Countries")
    st.caption(f"{len(countries_df)} markets · four scored dimensions, expropriation flag, composite · click a row for the country profile")

    # One row per market, from the Operating Reference gatherer: the four
    # dimensions and the composite are computed live from the sources and
    # the analyst entries, so a K saved a moment ago shows here at once.
    # A market missing any dimension has no composite, and says which.
    _or_all = _operating_reference_all()
    base_df = run_query("SELECT iso_code, name, region FROM countries ORDER BY name;")

    def _or(iso, *path):
        node = _or_all.get(iso)
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        return node

    for _letter in "IJKL":
        base_df[f"dim_{_letter}"] = base_df["iso_code"].map(
            lambda i, _l=_letter: _or(i, _l))
    base_df["overall_score"] = base_df["iso_code"].map(
        lambda i: _or(i, "composite", "value"))
    base_df["tier_name"] = base_df["overall_score"].map(
        lambda v: _composite_band(v)[0] if pd.notna(v) else None)
    base_df["missing"] = base_df["iso_code"].map(
        lambda i: ", ".join(_missing_label(m) for m in (_or(i, "composite", "missing") or [])))
    # Which configuration scored each market, and the default formula's score
    # beside it [docs/configuration_panel.md, comparability].
    _cfg_names = _config_names()
    base_df["configuration"] = base_df["iso_code"].map(
        lambda i: _cfg_names.get(_or(i, "configuration"), CONFIG_DEFAULT_NAME))
    base_df["default_score"] = base_df["iso_code"].map(
        lambda i: _or(i, "default_composite", "value"))
    # Trend and appetite tier read the COMPOSITE'S OWN HISTORY, by quarter
    # [user, 2026-09-27] - the same verdict the profile header shows. The
    # gatherer still computes its three input markers; they are no longer what
    # the register reports as the trend.
    _q_trends = _quarterly_trends()
    base_df["trend"] = base_df["iso_code"].map(
        lambda i: (_q_trends.get(i) or {}).get("trend"))
    base_df["dep36"] = base_df["iso_code"].map(lambda i: _or(i, "components", "depreciation_36m", "value"))
    base_df["dep36_score"] = base_df["iso_code"].map(lambda i: _or(i, "components", "depreciation_36m", "score"))
    base_df["vol_score"] = base_df["iso_code"].map(lambda i: _or(i, "components", "volatility", "score"))
    base_df["currency_score"] = base_df["iso_code"].map(lambda i: _or(i, "components", "currency"))
    base_df["appetite_tier"] = base_df["iso_code"].map(
        lambda i: (_q_trends.get(i) or {}).get("appetite_tier"))
    base_df["score_history"] = base_df["iso_code"].map(
        lambda i: " · ".join(
            f"{label} {value:.1f}" for label, value in
            ((_q_trends.get(i) or {}).get("points") or []) if value is not None))
    base_df["capped"] = base_df["iso_code"].map(
        lambda i: bool(_or(i, "composite", "capped")))

    flags_df = run_query("SELECT country_code, flag FROM v_latest_expropriation_flags;")
    # Recorded precedents in the Operating Reference window, per market: a Y
    # flag without one "is not valid" (rule 5), and the register says so.
    _exp_years_reg = _expropriation_window_years()
    _today = datetime.date.today()
    _precedents = run_query(
        "SELECT country_code, COUNT(*) AS precedents FROM expropriation_events "
        "WHERE voided_at IS NULL AND event_date >= ? AND event_date <= ? "
        "GROUP BY country_code;",
        (precedent_window_start(_today, _exp_years_reg).isoformat(), _today.isoformat()))
    if not flags_df.empty:
        flags_df = flags_df.merge(_precedents, how="left", on="country_code")

    # FX reserves cover, RESOLVED - the same resolution the profile shows.
    #
    # Oxford's latest measured figure where it is fresh enough, else the FRED
    # fallback, else nothing. A currency-union member is resolved the same way
    # as any other market since 2026-09-14 - its figure is a national estimate,
    # and the status column says so rather than withholding the number. A
    # market with no usable source is left for the analyst.
    _res_map = _reserves_resolutions()
    reserves_df = pd.DataFrame([
        {"country_code": iso,
         "reserves_months": r["value"],
         "reserves_as_of": r["as_of_date"],
         "reserves_status": _reserves_status_text(r),
         "reserves_flag": r["flag"],
         # For the coverage count: the register HOLDS a figure even where
         # it is not the one that stands (a pooled member's national
         # estimate is reference, but it is data held).
         "reserves_held": (r["status"] == "ANALYST"
                           or any(c.get("value") is not None
                                  for c in r["considered"]))}
        for iso, r in _res_map.items()])

    # The indicators actually collected, one row per country.
    #
    # LATEST MEASURED value per indicator - is_forecast = 0 - because Oxford
    # ships projections in the same series and the newest ROW is often a
    # forecast. Showing that in a register table would put a projection
    # beside measured figures with nothing to tell them apart.
    live_df = run_query(
        """
        WITH measured AS (
            SELECT qo.country_code, sim.indicator_code, qo.as_of_date, qo.value,
                   ROW_NUMBER() OVER (
                       PARTITION BY qo.country_code, sim.indicator_code
                       ORDER BY qo.as_of_date DESC
                   ) AS rn
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE qo.is_forecast = 0
              AND sim.indicator_code IN (
                  'RESERVES_FX_USD', 'GDP_GROWTH', 'INFLATION',
                  'SOVEREIGN_RATING_EPRE', 'TRADE_CREDIT_RISK', 'FX_RISK_EPRE')
        )
        SELECT country_code, indicator_code, value
        FROM measured WHERE rn = 1;
        """
    )
    live_pivot = (live_df.pivot_table(index="country_code", columns="indicator_code",
                                      values="value", aggfunc="first")
                  if not live_df.empty else pd.DataFrame())

    # The weakest agency rating actually observed, per country.
    rating_df = run_query(
        """
        SELECT r.country_code,
               GROUP_CONCAT(r.agency || ' ' || r.rating, ' / ') AS ratings
        FROM v_latest_sovereign_ratings r
        GROUP BY r.country_code;
        """
    )

    # FX volatility is DERIVED, not stored, so it is computed from the
    # effective rate series - the same function the profile page uses, so the
    # two can never disagree. CACHED: it reads the daily series for every
    # market and was recomputed on every rerun, which is every filter click.
    vol_by_country = _fx_volatility_all()

    # Depreciation is the gatherer's - the figure dimension J is built from.
    dep_by_country = {
        iso: (d["value"], d["score"])
        for iso, d in ((i, _or(i, "components", "depreciation"))
                       for i in _or_all) if d and d["value"] is not None}

    reg_df = base_df
    reg_df = reg_df.merge(flags_df, how="left", left_on="iso_code", right_on="country_code")
    reg_df = reg_df.merge(
        reserves_df.rename(columns={"country_code": "_res_iso"}) if not reserves_df.empty
        else pd.DataFrame(columns=["_res_iso", "reserves_months", "reserves_as_of",
                                   "reserves_status", "reserves_flag", "reserves_held"]),
        how="left", left_on="iso_code", right_on="_res_iso")
    if not live_pivot.empty:
        reg_df = reg_df.merge(live_pivot, how="left", left_on="iso_code",
                              right_index=True)
    if not rating_df.empty:
        reg_df = reg_df.merge(rating_df.rename(columns={"country_code": "_rt_iso"}),
                              how="left", left_on="iso_code", right_on="_rt_iso")
    reg_df["fx_volatility"] = reg_df["iso_code"].map(
        lambda i: vol_by_country.get(i, (None, None))[0])
    reg_df["fx_vol_score"] = reg_df["iso_code"].map(
        lambda i: vol_by_country.get(i, (None, None))[1])
    reg_df["fx_depreciation"] = reg_df["iso_code"].map(
        lambda i: dep_by_country.get(i, (None, None))[0])
    reg_df["fx_dep_score"] = reg_df["iso_code"].map(
        lambda i: dep_by_country.get(i, (None, None))[1])

    # How much of this market the register actually holds. Coverage varies
    # enormously across 54 countries - some carry every indicator, some three
    # - and that is real information about how much any figure can be relied
    # on, so it is a column rather than something to discover by scrolling.
    _COVERAGE_COLS = ["RESERVES_FX_USD", "GDP_GROWTH", "INFLATION",
                      "SOVEREIGN_RATING_EPRE", "TRADE_CREDIT_RISK", "FX_RISK_EPRE"]
    def _coverage(row):
        n = sum(1 for c in _COVERAGE_COLS
                if c in reg_df.columns and pd.notna(row.get(c)))
        n += 1 if pd.notna(row.get("fx_volatility")) else 0
        n += 1 if isinstance(row.get("ratings"), str) and row.get("ratings") else 0
        n += 1 if row.get("reserves_held") is True else 0
        return n
    reg_df["coverage"] = reg_df.apply(_coverage, axis=1)
    reg_df = reg_df.sort_values(by="overall_score", na_position="last")


    # ---- Filters -----------------------------------------------------------
    #
    # Reorganised 2026-09-27 [user]. The register had ONE filter of this kind,
    # on reserves, and it was the most used control on the page; the single
    # flat "needs attention" list that briefly replaced it answered "is
    # something wrong here?" when the question people bring is "which markets'
    # RESERVES need me?". So every indicator that can have a state now has the
    # reserves filter's own three choices, and the banner that summed them up
    # is gone - the worklist is the filter, not a paragraph above it.
    #
    # Dropped with it: "Data coverage", which counted indicators rather than
    # answering anything, and "FX volatility", which filtered on a figure the
    # methodology deliberately does not score.
    for _c in ("flag", "precedents"):
        if _c not in reg_df.columns:
            reg_df[_c] = pd.NA
    reg_df["status"] = reg_df["iso_code"].map(
        lambda i: indicator_status(_or_all.get(i) or {}))
    reg_df["status_text"] = reg_df["iso_code"].map(
        lambda i: status_text(_or_all.get(i) or {}))

    # Band and tier options come from the seeded tables in their own order, so
    # a band renamed or a tier added in db/seed.sql appears here by itself.
    _band_names = run_query(
        "SELECT tier_name FROM tier_thresholds WHERE methodology_version = ? "
        "ORDER BY lower_bound DESC;", (selected_methodology,))["tier_name"].tolist()
    _tier_names = run_query(
        "SELECT tier_name FROM appetite_tiers WHERE methodology_version = ? "
        "ORDER BY sort_order;", (selected_methodology,))["tier_name"].tolist()
    if not _tier_names:
        _tier_names = sorted(reg_df["appetite_tier"].dropna().unique().tolist())

    # One 4-column grid throughout, in two groups: FIND (which markets am I
    # looking at) and WORKLIST (which of them need me). Ten controls in a
    # ragged stack read as a wall; the same ten on one grid, with a line and a
    # label between the groups, read as two questions.
    f1, f2, f3, f4 = st.columns(4)
    with f1:
        search_text = st.text_input("Search country", placeholder="Name or ISO code...")
    with f2:
        regions = sorted({str(r).split("/")[0].strip()
                          for r in reg_df["region"].dropna()})
        region_filter = st.multiselect("Region / bloc", regions,
                                       placeholder="All regions")
    with f3:
        band_filter = st.multiselect("Risk band", _band_names, placeholder="Any band")
    with f4:
        tier_filter = st.multiselect("Appetite tier", _tier_names,
                                     placeholder="Any tier")

    f5, f6, _f7, _f8 = st.columns(4)
    with f5:
        trend_filter = st.multiselect(
            "Trend", [TREND_IMPROVING, TREND_STABLE, TREND_DETERIORATING],
            placeholder="Any trend")
    with f6:
        exp_filter = st.selectbox(
            "Expropriation flag",
            ["Any", "Y \N{EM DASH} valid, caps the composite",
             "Y \N{EM DASH} not valid, no precedent", "N", "Not recorded"],
            help="A Y with no recorded precedent inside the methodology window "
                 "is not valid and does not cap the composite - it is an "
                 "assertion waiting for its evidence.")

    # One status filter per indicator, each reading the same three choices, each
    # counting its own markets so the control IS the worklist.
    st.markdown(
        "<div style='margin:0.9rem 0 0.2rem;font-size:0.78rem;letter-spacing:.05em;"
        "text-transform:uppercase;opacity:.65'>Worklist — what needs a "
        "person</div>", unsafe_allow_html=True)
    _status_filters = {}
    _status_cols = st.columns(len(ATTENTION_INDICATORS))
    for _col, (_key, (_label, _)) in zip(_status_cols, ATTENTION_INDICATORS.items()):
        _counts = {}
        for _s in reg_df["status"]:
            _counts[_s[_key]] = _counts.get(_s[_key], 0) + 1
        with _col:
            _status_filters[_key] = st.selectbox(
                _label,
                ["All",
                 f"Needs review ({_counts.get(ATTENTION_REVIEW, 0)})",
                 f"Needs input ({_counts.get(ATTENTION_INPUT, 0)})"],
                key=f"status_filter_{_key}",
                help="Needs review: a value stands on a weaker basis than usual "
                     "- a fallback source, a rating that is not an agency's "
                     "current judgement, one limb of two, a floor rather than a "
                     "finding. Needs input: no figure at all, so somebody has to "
                     "enter one.")

    filtered_df = reg_df
    if search_text.strip():
        q = search_text.strip().lower()
        filtered_df = filtered_df[
            filtered_df["name"].str.lower().str.contains(q, na=False)
            | filtered_df["iso_code"].str.lower().str.contains(q, na=False)
        ]
    if region_filter:
        filtered_df = filtered_df[filtered_df["region"].apply(
            lambda r: str(r).split("/")[0].strip() in region_filter)]
    if band_filter:
        filtered_df = filtered_df[filtered_df["tier_name"].isin(band_filter)]
    if tier_filter:
        filtered_df = filtered_df[filtered_df["appetite_tier"].isin(tier_filter)]
    if trend_filter:
        filtered_df = filtered_df[filtered_df["trend"].isin(trend_filter)]
    if exp_filter != "Any":
        _is_y = filtered_df["flag"] == 1
        _has_precedent = pd.to_numeric(filtered_df["precedents"],
                                       errors="coerce").fillna(0) > 0
        if exp_filter.startswith("Y") and "not valid" in exp_filter:
            filtered_df = filtered_df[_is_y & ~_has_precedent]
        elif exp_filter.startswith("Y"):
            filtered_df = filtered_df[_is_y & _has_precedent]
        elif exp_filter == "N":
            filtered_df = filtered_df[filtered_df["flag"] == 0]
        else:
            filtered_df = filtered_df[filtered_df["flag"].isna()]
    for _key, _choice in _status_filters.items():
        if _choice.startswith("All"):
            continue
        _want = ATTENTION_REVIEW if _choice.startswith("Needs review") else ATTENTION_INPUT
        filtered_df = filtered_df[filtered_df["status"].map(
            lambda s, _k=_key, _w=_want: s.get(_k) == _w)]

    if filtered_df.empty:
        st.info("No countries match the current filters.")
    else:
        # Plain st.dataframe, same treatment as the "Underlying Indicator
        # Scores" table on the Country Risk Profile page - no custom HTML/
        # CSS, so Streamlit's own theme engine handles light/dark for free
        # instead of a hand-maintained color scheme that can break against it.
        def _num(name, digits):
            # Any of these columns can be absent, or hold only None, until its
            # source has loaded - an all-None column is object dtype and
            # .round() raises on it, which crashed this page on a fresh
            # install. to_numeric turns missing values into NaN: shown blank.
            return pd.to_numeric(filtered_df.get(name, pd.Series(dtype=float)),
                                 errors="coerce").round(digits)

        def _dim_col(name):
            # Round to whole scores (1-5) and use the nullable Int64 dtype
            # so missing values render as blank instead of "4.0"/NaN.
            return _num(name, 0).astype("Int64")

        # Reorganised 2026-09-28 [user: "put only the indicators taken into
        # consideration in the scoring, as main or fallback, and the scores
        # relevant to the scoring"].
        #
        # The order is the reading order: the VERDICT first - how bad, which
        # way, what it means for process, and whether a flag caps it - then one
        # GROUP PER DIMENSION, each running inputs -> the score they produce.
        # Nothing that does not feed a score is here any more: the coverage
        # count, the reserve stock, GDP, inflation, the agency strings, EPRE and
        # trade credit all live in "Indicators by source" below, where each
        # publisher's own figure can be compared.
        #
        # Reserve cover and the rating each carry a BASIS column, because both
        # can come from a fallback and a low score is unreadable without knowing
        # which: "3.68 on Oxford" and "3.68, out of date" are different facts.
        _rating_of = lambda iso, key: ((_or(iso, "components", "rating") or {}).get(key))

        _RATING_BASIS = {
            "RECENT_WINDOW": "Agency, current",
            "VINTAGE_POOL": "Agency, in window",
            "STALE_AGENCY": "Agency, out of date",
            "LIC_DSA": "IMF debt distress",
            "ANALYST": "Analyst entry",
            "OXFORD_FALLBACK": "Oxford CREDR",
            "OXFORD_FALLBACK_STALE": "Oxford CREDR, out of date",
        }

        def _rating_basis(iso):
            if _or(iso, "components", "rating_gap") == "NO_RATING":
                return "Political stability alone"
            basis = _rating_of(iso, "basis")
            return _RATING_BASIS.get(basis, basis or "")

        def _component(name, key):
            return filtered_df["iso_code"].map(
                lambda i: (_or(i, "components", name) or {}).get(key))

        display_df = pd.DataFrame({
            # ---- what the register concludes ----------------------------
            "Country": filtered_df["name"],
            "Region": filtered_df["region"].fillna(""),
            "Composite": _num("overall_score", 1),
            "Band": filtered_df["tier_name"].fillna(""),
            "Trend": filtered_df["trend"].fillna(""),
            "Appetite tier": filtered_df["appetite_tier"].fillna(""),
            # SQLite returns the flag as the INTEGER 0/1, which a
            # {True: "Y", False: "N"} lookup never matches - every market
            # read "None". No confirmed flag shows blank.
            "Expropriation": filtered_df.apply(
                lambda r: ((f"Y - caps at {EXPROPRIATION_CAP}" if r.get("capped")
                            else "Y" if pd.notna(r.get("precedents")) and r.get("precedents") > 0
                            else "Y - not valid, no precedent")
                           if r.get("flag") == 1 else ("N" if r.get("flag") == 0 else "")),
                axis=1),

            # ---- sovereign: rating and political stability ---------------
            "Rating": filtered_df["iso_code"].map(
                lambda i: _rating_of(i, "value") or ""),
            "Rating basis": filtered_df["iso_code"].map(_rating_basis),
            "Political stability": pd.to_numeric(
                _component("political_stability", "value"), errors="coerce").round(1),
            "Sovereign": _dim_col("dim_I"),

            # ---- external & currency: cover and the two depreciations ----
            "Reserve cover (mo)": _num("reserves_months", 2),
            "Cover basis": filtered_df.get(
                "reserves_status", pd.Series(dtype=object)).fillna(""),
            "Cover as of": filtered_df.get(
                "reserves_as_of", pd.Series(dtype=object)).map(_period_of).fillna(""),
            f"Worst {DEPRECIATION_WINDOW_MONTHS}m depreciation %": _num("fx_depreciation", 1),
            f"{_dep36_months()}m depreciation %": _num("dep36", 1),
            "Currency": _dim_col("currency_score"),
            "External & currency": _dim_col("dim_J"),

            # ---- convertibility & transfer -------------------------------
            "Convertibility & transfer": _dim_col("dim_K"),

            # ---- regulatory: the two governance scores -------------------
            "Regulatory quality": pd.to_numeric(
                _component("regulatory_quality", "value"), errors="coerce").round(1),
            "Rule of law": pd.to_numeric(
                _component("rule_of_law", "value"), errors="coerce").round(1),
            "Regulatory": _dim_col("dim_L"),

            # ---- what needs a person -------------------------------------
            "Needs attention": filtered_df["status_text"],
        })
        # Which configuration scored each market, and the default formula's
        # score beside it - shown only while some market is on a custom one
        # (docs/configuration_panel.md, comparability).
        if (filtered_df["configuration"] != CONFIG_DEFAULT_NAME).any():
            _at = list(display_df.columns).index("Band") + 1
            display_df.insert(_at, "Default composite", _num("default_score", 1).values)
            display_df.insert(_at, "Scored by", filtered_df["configuration"].values)

        _download_table(display_df, "country_risk_register", "dl_register",
                        sheet_name="Register",
                        label="Download this table as Excel")
        event = st.dataframe(
            display_df,
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
        )

        selected_rows = event.selection.rows if event and event.selection else []
        if selected_rows:
            selected_iso = filtered_df.iloc[selected_rows[0]]["iso_code"]
            st.session_state["_pending_nav_country"] = selected_iso
            st.rerun()

        st.caption(
            "Click a row to open that country's profile. **Composite** follows the Operating Reference: the "
            f"mean of the four dimensions rounded to one decimal, capped at {EXPROPRIATION_CAP} where a VALID "
            "expropriation flag stands. A market missing any dimension has no composite at all. "
            "**Trend** reads the composite's own history by quarter and reports the most recent change; "
            "**Appetite tier** follows from the composite and that trend. **Needs attention** names any "
            "indicator that needs review (a value on a weaker basis) or input (no value at all). "
            "**Reserve cover (mo)** is the RESOLVED months of cover: Oxford's latest *measured* figure where it is "
            "recent enough, otherwise the newest fallback (FRED, calculated from reserves and imports, World Bank), "
            "and an out-of-date figure only as a flagged last resort. **Cover basis** says which \u2014 a currency-union "
            "member is marked as a national estimate with its union named, and \u270e marks a market waiting for an "
            "analyst entry. Every figure that does NOT feed a score is in **Indicators by source** below."
        )

    # ---- Column reference ----------------------------------------------
    #
    # Directly under the table it describes [user, 2026-09-27]. It used to sit
    # below the source comparison, three screens from the columns it explains.
    with st.expander("Column reference"):
        st.markdown(
            "The table reads left to right as **the verdict, then why**: what the register "
            "concludes, then one group per dimension running *inputs \N{RIGHTWARDS ARROW} the "
            "score they produce*. Only what feeds a score is here; every other figure each "
            "publisher gives is in **Indicators by source** below.\n\n"
            "**What the register concludes**\n\n"
            f"- **Composite** \N{EM DASH} the average of the four dimension scores rounded to one "
            f"decimal, capped at {EXPROPRIATION_CAP} by a valid expropriation flag; blank until "
            f"all four exist\n"
            "- **Band** \N{EM DASH} the composite's descriptive band, from the seeded table\n"
            "- **Trend** \N{EM DASH} the composite's own history by quarter: the verdict takes the "
            "most recent quarter whose score DIFFERS, so a market that fell and has since held "
            "still reads Deteriorating. Blank until two quarters can be compared\n"
            "- **Appetite tier** \N{EM DASH} the process consequence, from the composite and that "
            "trend\n"
            "- **Expropriation** \N{EM DASH} the officer-confirmed flag. A Y with no recorded "
            f"precedent is *not valid* and does not cap; a valid one holds the composite at "
            f"{EXPROPRIATION_CAP}\n\n"
            "**Sovereign**\n\n"
            "- **Rating** and **Rating basis** \N{EM DASH} the rating the score is built on, and "
            "where it came from: *Agency, current* (an agency acted in the last three months, so "
            "only those recent actions are compared), *Agency, in window* (the weakest rating "
            "still inside the currency window), *IMF debt distress* (rule 2's "
            "fallback where no agency rating is current), *Analyst entry*, or "
            "*Political stability alone* where nothing rates the sovereign at all\n"
            "- **Political stability** \N{EM DASH} the World Bank governance score, 0\N{EN DASH}100\n"
            "- **Sovereign** \N{EM DASH} ROUNDDOWN of the average of the rating band and political "
            "stability\n\n"
            "**External & currency**\n\n"
            "- **Reserve cover (mo)**, **Cover basis**, **Cover as of** \N{EM DASH} months of "
            f"import cover, RESOLVED: Oxford's latest *measured* figure if no more than "
            f"{_reserves_gate_text()} old, else the newest fallback within that window (FRED, "
            "calculated, World Bank), else the newest out-of-date figure, flagged. The basis says "
            "which, and the date says how recent \N{EM DASH} it varies from this quarter to years "
            "old\n"
            f"- **Worst {DEPRECIATION_WINDOW_MONTHS}m depreciation %** and "
            f"**{_dep36_months()}m depreciation %** \N{EM DASH} share of value lost against the "
            f"USD on month-end rates\n"
            "- **Currency** \N{EM DASH} the rounded-down average of those two depreciation scores "
            "(one alone where the other cannot be measured); volatility is shown on the profile, "
            "not scored\n"
            "- **External & currency** \N{EM DASH} ROUNDDOWN of the average of reserve cover and "
            "currency\n\n"
            "**Convertibility & transfer**\n\n"
            "- the repatriation risk assessment's score, or a later analyst judgement. The three "
            "question scores and their evidence are on the country profile\n\n"
            "**Regulatory**\n\n"
            "- **Regulatory quality** and **Rule of law** \N{EM DASH} World Bank governance "
            "scores, 0\N{EN DASH}100\n"
            "- **Regulatory** \N{EM DASH} ROUNDDOWN of their average\n\n"
            "**Needs attention** \N{EM DASH} per indicator, the same two states the worklist "
            "filters offer. *Needs review*: a fallback or out-of-date reserves basis, a sovereign "
            "on the IMF DSA or an out-of-date rating, a currency measured on one limb of two, a "
            "floor convertibility score. *Needs input*: no figure at all."
        )

    # ---- Indicators by source ------------------------------------------
    #
    # Replaced the reserves-only comparison on 2026-09-27 [user]: "a table that
    # specifies the raw number of each indicator ... this table will serve as a
    # comparison between the sources". The reserves panel was the same idea
    # built once, for one indicator - every dimension has sources that
    # disagree, and the sovereign one has three agencies whose disagreement IS
    # the methodology (the weakest counts), so it is split by agency here.
    #
    # Nothing in this table scores anything. It is each publisher's own figure,
    # so a disagreement is visible rather than resolved out of sight.
    _by_source_box = st.expander(
        "Indicators by source — every publisher's own figure, side by side",
        expanded=False)
    with _by_source_box:
        _group_labels = {SOURCE_GROUPS[g]["label"]: g for g in SOURCE_GROUPS}
        _picked_labels = st.multiselect(
            "Indicator groups", list(_group_labels),
            placeholder="All groups",
            help="Each group's columns are one indicator as each source publishes "
                 "it. Narrow to one group to read the headings without their group "
                 "prefix.")
        _picked = [_group_labels[label] for label in _picked_labels] or list(SOURCE_GROUPS)
        _cols = columns_for(_picked)
        _bare_heads = len(_picked) == 1

        def _head(heading):
            return heading.split(" - ", 1)[1] if _bare_heads and " - " in heading else heading

        # Where the methodology bands a figure, the BAND travels with it -
        # "3.68 (3)" [user, 2026-09-27]. Three sources publishing 3.68, 4.89 and
        # 5.32 months look like a spread of numbers; with the band beside each,
        # the reader sees at once that they would score 3, 4 and 4. Every band
        # table here is read from the seed, never restated.
        _banded = {"res_oxford": _reserves_bands(), "res_fred": _reserves_bands(),
                   "res_wdi": _reserves_bands(), "res_imf": _reserves_bands(),
                   "res_calc": _reserves_bands(),
                   "dep3": _bands_for("FX_DEPRECIATION_3M"),
                   "dep36": _bands_for("FX_DEPRECIATION_36M"),
                   "wgi_ps": _bands_for("WGI_GOVERNANCE_SCORE"),
                   "wgi_rq": _bands_for("WGI_GOVERNANCE_SCORE"),
                   "wgi_rl": _bands_for("WGI_GOVERNANCE_SCORE"),
                   "wgi_va": _bands_for("WGI_GOVERNANCE_SCORE"),
                   "wgi_ge": _bands_for("WGI_GOVERNANCE_SCORE"),
                   "wgi_cc": _bands_for("WGI_GOVERNANCE_SCORE")}

        def _cell(key, value):
            if value is None:
                return None
            if not isinstance(value, float):
                return value
            bands = _banded.get(key)
            if not bands:
                return round(value, 2)
            score = score_from_bands(value, bands)
            return (f"{value:,.2f} ({score:g})" if score is not None
                    else f"{value:,.2f}")

        _keep_iso = set(filtered_df["iso_code"])
        _src_rows = []
        for _row in _by_source_all():
            if _row["iso_code"] not in _keep_iso:
                continue
            _out = {"Country": _row["name"]}
            for _key, _heading, _basis in _cols:
                _out[_head(_heading)] = _cell(_key, _row.get(_key))
            _src_rows.append(_out)
        _src_df = pd.DataFrame(_src_rows)
        # A column of strings and Nones is object dtype, and Streamlit prints the
        # literal "None" in every empty cell - which reads as a value. Missing must
        # look missing: text columns blank, numeric columns left as NaN (blank too).
        for _col in _src_df.columns:
            _present = _src_df[_col].dropna()
            if _present.empty:
                _src_df[_col] = ""
            elif _present.map(lambda v: isinstance(v, str)).all():
                _src_df[_col] = _src_df[_col].fillna("")
            else:
                _src_df[_col] = pd.to_numeric(_src_df[_col], errors="coerce")

        if _src_df.empty:
            st.info("No markets match the current filters.")
        else:
            _download_table(_src_df, "indicators_by_source", "dl_by_source",
                            sheet_name="By source",
                            label="Download this table as Excel")
            st.dataframe(_src_df, width="stretch", hide_index=True)
            st.caption(
                "The same markets as the table above \N{EM DASH} the filters apply to both. Blank means "
                "the source does not publish that market, not zero. Ratings are as published, so "
                "Fitch's own scale appears where Fitch rates; the register scores the WEAKEST of the "
                "three, which is visible here as the disagreement between the columns.")
            with st.expander("What each column measures"):
                st.markdown("\n".join(
                    f"- **{_head(_heading)}** \N{EM DASH} {_basis}" for _, _heading, _basis in _cols))

    # ---- Methodology ----------------------------------------------------
    #
    # One indicator at a time [user, 2026-09-27]: "under this table you need to
    # specify the methodology used for every indicator ... add a filter for the
    # section". Every number in the text below - band tables, windows, caps -
    # is rendered from seed data by frontend/methodology.py, so a threshold
    # edited in db/seed.sql changes the score and this explanation together.
    st.divider()
    _methodology_box = st.expander(
        "Methodology — how each indicator is produced",
        expanded=False)
    with _methodology_box:

        def _methodology_context():
            _param = run_query(
                "SELECT value FROM methodology_parameters "
                "WHERE name = 'RATING_CURRENT_MONTHS' LIMIT 1;")
            _months = (None if _param.empty or pd.isna(_param["value"].iloc[0])
                       else int(float(_param["value"].iloc[0])))
            _rating_bands = run_query(
                """
                SELECT b.input_value_exact, b.score
                FROM methodology_indicator_bands b
                JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
                WHERE c.indicator_code = 'SOVEREIGN_RISK';
                """).to_dict("records")
            _scale = run_query(
                "SELECT agency_scale, rating, notch, sp_equivalent FROM "
                "sovereign_rating_scale;").to_dict("records")
            _dsa = sorted((b for b in _bands_for("LIC_DSA_RISK")
                           if b.get("input_value_exact")),
                          key=lambda b: -float(b["score"]))
            _tiers = run_query(
                "SELECT tier_name, max_composite, requires_trend, description "
                "FROM appetite_tiers WHERE methodology_version = ? ORDER BY sort_order;",
                (selected_methodology,))
            _bands = run_query(
                "SELECT tier_name, lower_bound, upper_bound, qualitative_assessment "
                "FROM tier_thresholds WHERE methodology_version = ? "
                "ORDER BY lower_bound DESC;", (selected_methodology,))
            _band_lines = ["| Band | Composite | Assessment |", "|---|---|---|"]
            _band_lines += [
                f"| **{t.tier_name}** | {t.lower_bound:g} to {t.upper_bound:g} | "
                f"{t.qualitative_assessment or ''} |" for t in _bands.itertuples()]
            _tier_lines = ["| Tier | Applies when |", "|---|---|"]
            _tier_lines += [
                f"| **{t.tier_name}** | composite at or below {t.max_composite:g}"
                + (f", trend {t.requires_trend}" if t.requires_trend else "")
                + " |" for t in _tiers.itertuples()]
            return {
                "rating_months": (f"{_months} months" if _months
                                  else "the seeded eligibility window"),
                "dsa_bands": ", ".join(
                    f"{b['input_value_exact']} \N{RIGHTWARDS ARROW} {int(b['score'])}"
                    for b in _dsa) or "the seeded band table",
                "rating_bands": _rating_band_markdown(_rating_bands, _scale),
                "reserves_gate": _reserves_gate_text(),
                "reserves_bands": _band_table_markdown(
                    _reserves_bands(), "months",
                    zero_note="no figure from any source \N{EM DASH} analyst entry needed"),
                "implausible_factor": f"{IMPLAUSIBLE_FACTOR:g}",
                "dep_window": DEPRECIATION_WINDOW_MONTHS,
                "dep_lookback": _window_label(_depreciation_config()[1] and
                                              round(_depreciation_config()[1] * 365 / 12)),
                "dep36_months": _window_label(
                    round((_dep36_months() or 0) * 365 / 12)),
                "dep3_bands": _band_table_markdown(_bands_for("FX_DEPRECIATION_3M"), "%"),
                "dep36_bands": _band_table_markdown(_bands_for("FX_DEPRECIATION_36M"), "%"),
                "unit_break_factor": f"{UNIT_BREAK_FACTOR:g}",
                # The volatility window, read from the seed here rather than
            # borrowed from the register table's own variables - that is
            # what broke when the volatility computation moved into its
            # own cached function.
            "vol_years": _window_label(_volatility_window_days()),
                "wgi_bands": _band_table_markdown(_bands_for("WGI_GOVERNANCE_SCORE")),
                "exprop_years": f"{_exp_years_reg} years",
                "cap": EXPROPRIATION_CAP,
                "composite_bands": "\n".join(_band_lines),
                "tier_table": "\n".join(_tier_lines),
            }

        _meth_pick = st.selectbox(
            "Indicator", methodology.section_names(), key="meth_indicator",
            help="One indicator's method at a time - the whole methodology on one "
                 "screen is a document nobody reads to the end.")
        st.markdown(methodology.render(_meth_pick, _methodology_context()))
        st.caption(
            "Every band table, window and cap above is read from the methodology seed data, so it "
            "cannot disagree with the score it explains.")

# ----------------- PAGE 1: COUNTRY RISK PROFILE -----------------

elif page == "Country Risk Profile":
    _country_row = countries_df[countries_df["iso_code"] == selected_country_code]
    _country_name = (_country_row["name"].values[0] if not _country_row.empty
                     else selected_country_code)
    # One heading: the market first, then what the page is.
    st.header(f"🔎 {_country_name} \N{EM DASH} Country Risk Profile")
    _country_picker("pick_country_profile")

    # ---- Header strip: the Operating Reference, computed live ------------
    # The composite and its four dimensions come from the same gatherer the
    # engine stores from. A missing dimension never blanks the page: every
    # section below is driven by source data, and the strip says what is
    # missing instead.
    _or_inputs = _operating_reference_all().get(selected_country_code)
    _stored = run_query(
        "SELECT COUNT(*) AS n FROM composite_scores "
        "WHERE country_code = ? AND methodology_version = ?;",
        (selected_country_code, selected_methodology))
    has_composite = bool(int(_stored["n"].iloc[0]))

    flag_df = run_query(
        """
        SELECT flag, notes, as_of_date
        FROM v_latest_expropriation_flags
        WHERE country_code = ?;
        """,
        (selected_country_code,)
    )
    _exp_years = _expropriation_window_years()
    _conn = get_db_connection()
    try:
        suggested_flag = compute_suggested_flag(
            _conn, selected_country_code, datetime.date.today(),
            window_years=_exp_years)
        _header_precedents = count_precedents(
            _conn, selected_country_code, datetime.date.today(),
            window_years=_exp_years)
    finally:
        _conn.close()
    confirmed_flag = (bool(flag_df["flag"].values[0])
                      if not flag_df.empty else None)
    flag_as_of = flag_df["as_of_date"].values[0] if not flag_df.empty else None
    diverges = confirmed_flag is not None and confirmed_flag != suggested_flag

    if _or_inputs is not None:
        _n = _or_inputs["composite"]
        tier_name, _assessment = _composite_band(_n["value"])
        _band_tone = ("input" if _n["value"] is None or tier_name == "High risk"
                      else "review" if tier_name == "Moderate" else "ok")
        _missing_names = dict(DIMENSIONS)

        # The trend comes from the COMPOSITE'S OWN HISTORY, by quarter
        # [user, 2026-09-27], not from a vote of three input markers. The
        # verdict takes the most recent quarter whose score DIFFERS, so a
        # market that fell two quarters ago and has held since still reads
        # Deteriorating rather than Stable.
        _q = _quarterly_trends().get(selected_country_code) or {}
        _q_points = _q.get("points") or []
        _q_shown = " \N{MIDDLE DOT} ".join(
            f"{label} {value:.1f}" if value is not None else f"{label} \N{EM DASH}"
            for label, value in _q_points)

        # Two cards only [user]: the appetite tier card is gone and the four
        # dimensions moved behind one click, so the page opens on the score
        # and where it is going rather than on seven boxes.
        _score_strip([
            {"title": "Composite risk score",
             "value": f"{_n['value']:.1f} / 5" if _n["value"] is not None else "\N{EM DASH}",
             "sub": ((f"band: {tier_name}"
                      + (f" \N{MIDDLE DOT} capped from {_n['uncapped']:.1f} by the flag"
                         if _n["capped"] else ""))
                     if _n["value"] is not None else
                     "incomplete \N{EM DASH} " + ", ".join(
                         _missing_label(m).lower() for m in _n["missing"])
                     + " missing")
                    + (f" \N{MIDDLE DOT} custom configuration "
                       f"\N{LEFT DOUBLE QUOTATION MARK}{_config_names().get(_or_inputs['configuration'], '')}"
                       f"\N{RIGHT DOUBLE QUOTATION MARK}, default formula "
                       + (f"{_or_inputs['default_composite']['value']:.1f}"
                          if _or_inputs['default_composite']['value'] is not None else "none")
                       + (f", partial \N{EM DASH} {_n['coverage'] * 100:.0f}% of weight"
                          if _n.get("partial") else "")
                       if _or_inputs.get("configuration") is not None else ""),
             "tone": _band_tone},
            {"title": "Trend",
             "value": _q.get("trend") or "\N{EM DASH}",
             "sub": (_q_shown if _q.get("trend") else
                     (_q_shown + " \N{MIDDLE DOT} not enough history to compare"
                      if _q_points else "no score history yet")),
             "tone": _TREND_TONE.get(_q.get("trend"), "neutral")},
        ])

        if _n["value"] is not None and isinstance(_assessment, str) and _assessment:
            st.caption(f"**{tier_name}.** {_assessment}")
        elif _n["value"] is None:
            st.caption(
                "No composite until all four dimensions exist \N{EM DASH} the Operating "
                "Reference averages four, and an average of fewer would look complete. "
                + ("Convertibility & transfer is an analyst judgement: enter it in its "
                   "section below." if "K" in _n["missing"] else ""))

        # Everything behind ONE click: the four dimensions and the quarterly
        # history the trend is read from.
        with st.expander("Details \N{EM DASH} the four dimensions and how the trend was read",
                         expanded=False):
            _score_strip(_dimension_cards(_or_inputs))
            if _or_inputs["components"]["rating_gap"] == "NO_RATING" and _or_inputs["I"] is not None:
                st.caption("**Gap recorded (rule 2):** no sovereign rating from any source "
                           "\N{EM DASH} the sovereign dimension is scored on political "
                           "stability alone.")
            # Built from THIS market's own history, so it describes what
            # happened here rather than what usually happens.
            _scored_points = [pt for pt in _q_points if pt[1] is not None]
            if _q.get("trend") and _q.get("compared_with"):
                if _q["trend"] == "Stable":
                    st.caption(
                        f"**Stable** \N{EM DASH} the composite has read {_q['to']:.1f} in every "
                        f"quarter back to **{_q['compared_with']}**.")
                else:
                    _stepped = (len(_scored_points) > 2
                                and _scored_points[-2][1] == _q["to"])
                    st.caption(
                        f"**{_q['trend']}** \N{EM DASH} the composite moved from {_q['from']:.1f} "
                        f"to {_q['to']:.1f} against **{_q['compared_with']}**, the most recent "
                        f"quarter whose score differs"
                        + (", stepping back over the quarters in between that did not move"
                           if _stepped else "")
                        + ".")
            elif _scored_points:
                st.caption(
                    f"No trend yet \N{EM DASH} the register holds {len(_scored_points)} scored "
                    f"quarter(s) for this market, and a trend needs two that can be compared.")
            st.caption(
                "The full history \N{EM DASH} quarter closes and every recalculation between "
                "them \N{EM DASH} is in **Historical Risk Trend** at the foot of this page.")

    # An ACTIVE flag keeps its loud banner: it is the one thing on the
    # profile that should grab attention first.
    _header_validity = flag_validity(confirmed_flag, _header_precedents)
    if _header_validity == "NOT_VALID_NO_PRECEDENT":
        # Operating Reference rule 5: a flag with no recorded precedent is
        # not valid. Shown - never deleted - so the gap gets closed.
        st.warning(
            f"\U0001F6A9 **Expropriation flag Y \N{EM DASH} not valid.** No precedent is "
            f"recorded in the last {_exp_years} years, and under the Operating Reference "
            f"a flag without one does not stand. It stays on the record and will not cap "
            f"the composite until a precedent is logged in the Expropriation section.")
    elif confirmed_flag:
        divergence_note = (" \u26a0\ufe0f Differs from the computed suggestion."
                           if diverges else "")
        st.markdown(
            f"""
            <div class="expropriation-flag-active">
                \U0001F6A9 EXPROPRIATION FLAG ACTIVE (as of {flag_as_of}) \N{EM DASH} the composite
                is capped at {EXPROPRIATION_CAP}<br/>
                <span style="font-weight:400; font-size:0.85rem;">{divergence_note}</span>
            </div>
            """,
            unsafe_allow_html=True
        )

    # RESERVES - everything about reserves in one place: months of
    # import cover (the scored input) and the stock in US$ (context and
    # cross-check). Currency volatility is a SEPARATE section below;
    # the two were previously side by side as "FX regime inputs", which
    # implied a single finished grid that does not exist yet.

    # Seven sections, ordered as requested:
    #   overview -> sovereign -> reserves -> currency & trade -> governance
    #   -> expropriation -> repatriation
    #
    # The summary strip that used to sit here is gone: it repeated the
    # composite card directly above it and the section values directly below
    # it, which is two kinds of redundancy in one band of screen.
    #
    # Expropriation and Repatriation are their own sections rather than an
    # "analyst input" bucket - they are subjects, not a data-entry mode, and
    # editing now happens inside each section instead of in one place.
    (tab_over, tab_sov, tab_res, tab_cur,
     tab_gov, tab_exp, tab_rep) = st.tabs([
        "Overview", "Sovereign risk rating", "Reserves",
        "Currency & trade risk", "Governance", "Expropriation",
        "Convertibility & transfer",
    ])

    with tab_over:
        # What the register holds for this country, and where each value came
        # from. Every other tab answers a risk question; this one answers
        # "what do we actually have, and can I trace it" - which is the
        # question the rest of the page cannot answer because each section
        # only sees its own indicators.
        #
        # The IMF debt-distress rating scores a market only where no agency
        # rating is current (rule 2), so whether it is an input is this
        # market's own fact, read from the composite's components.
        _rating_basis_here = (((_or_inputs or {}).get("components") or {})
                              .get("rating") or {}).get("basis")
        _scored_codes = OR_INPUT_INDICATORS + (
            ("LIC_DSA_RISK",) if _rating_basis_here == "LIC_DSA" else ())
        ov_df = run_query(
            """
            -- MEASURED FIRST, then newest. The previous version took
            -- MAX(as_of_date) with no regard for is_forecast, so Oxford's
            -- 2026-12-31 projections sat in the "As of" column on
            -- 2026-09-10 looking like current readings.
            --
            -- A projection still appears when it is all the register has -
            -- several markets have no measured Oxford reserves figure at
            -- any date - but the Basis column then says so.
            WITH enriched AS (
                SELECT v.indicator_code, v.effective_value, v.as_of_date,
                       v.source_type, v.active_quantitative_observation_id,
                       -- Analyst entries carry no is_forecast: an assessment
                       -- is a judgement about now, not a projection.
                       --
                       -- The date test repeats v_latest_quantitative_observations'
                       -- read-time rule, because this reads the raw table
                       -- directly to reach the flag.
                       CASE WHEN COALESCE(qo.is_forecast, 0) = 1
                                 OR v.as_of_date > date('now')
                            THEN 1 ELSE 0 END AS is_forecast
                FROM v_effective_observations v
                LEFT JOIN quantitative_observations qo
                       ON qo.id = v.active_quantitative_observation_id
                WHERE v.country_code = ?
            ),
            ranked AS (
                SELECT *, ROW_NUMBER() OVER (
                    PARTITION BY indicator_code
                    ORDER BY is_forecast ASC, as_of_date DESC
                ) AS rn
                FROM enriched
            )
            SELECT idef.name                              AS "Indicator",
                   r.effective_value                      AS "Value",
                   r.as_of_date                           AS "As of",
                   CASE WHEN r.is_forecast = 1
                        THEN 'Projection' ELSE 'Measured' END AS "Basis",
                   COALESCE(ds.name, sim.source_code,
                            CASE r.source_type
                              WHEN 'ASSESSMENT' THEN 'Analyst assessment'
                              WHEN 'OVERRIDE'   THEN 'Analyst override'
                              ELSE '—' END)               AS "Source",
                   CASE WHEN r.indicator_code IN ({or_inputs})
                        THEN 'scored' ELSE 'reference' END AS "Role"
            FROM ranked r
            JOIN indicator_definitions idef ON idef.code = r.indicator_code
            LEFT JOIN quantitative_observations qo
                   ON qo.id = r.active_quantitative_observation_id
            LEFT JOIN source_indicator_mappings sim
                   ON sim.id = qo.source_indicator_mapping_id
            LEFT JOIN data_sources ds ON ds.code = sim.source_code
            WHERE r.rn = 1
            ORDER BY "Role" DESC, idef.name;
            """.replace("{or_inputs}", ",".join("?" for _ in _scored_codes)),
            # country binds inside the CTE, so it comes first and once; the
            # Operating Reference input list binds in the CASE after it.
            (selected_country_code, *_scored_codes)
        )

        # Values are mixed by nature - 3.6666 sits beside "B-" and "Low" -
        # so only the numbers are formatted, to two decimals, and a whole
        # number keeps its plain form. Display only: the stored value is
        # untouched.
        def _2dp(value):
            try:
                number = float(value)
            except (TypeError, ValueError):
                return value
            if pd.isna(number):
                return value
            return f"{number:.0f}" if number == int(number) else f"{number:.2f}"

        if not ov_df.empty and "Value" in ov_df.columns:
            ov_df["Value"] = ov_df["Value"].map(_2dp)

        held = len(ov_df)
        scored_n = int((ov_df["Role"] == "scored").sum()) if held else 0
        # The agencies are LISTED from the data, not named in a caption: this
        # line read "S&P and Moody's" and was wrong the day a source carrying
        # Fitch arrived.
        rat = run_query(
            "SELECT COUNT(*) AS n, GROUP_CONCAT(DISTINCT agency) AS agencies "
            "FROM v_latest_sovereign_ratings WHERE country_code = ?;",
            (selected_country_code,))
        _agencies_held = (str(rat["agencies"].values[0]).replace(",", ", ")
                          if not rat.empty and rat["agencies"].values[0] else "")
        _score_strip([
            {"title": "Indicators held", "value": str(held),
             "sub": "with at least one value", "tone": "neutral"},
            {"title": "Feeding the composite", "value": str(scored_n),
             "sub": "the rest are reference only", "tone": "score"},
            {"title": "Agency ratings", "value": str(int(rat["n"].values[0])),
             "sub": (f"{_agencies_held}, as observed" if _agencies_held
                     else "none observed"), "tone": "neutral"},
        ])

        if ov_df.empty:
            st.info("No values held for this country yet.")
        else:
            st.dataframe(ov_df, width="stretch", hide_index=True)
            _download_table(ov_df, f"{selected_country_code}_indicators",
                            "dl_overview", sheet_name="Indicators")
            projected = int((ov_df["Basis"] == "Projection").sum())
            st.caption(
                "**Source** names who published each value \N{EM DASH} an analyst entry says "
                "so explicitly. **Role** says whether it feeds the composite or is "
                "carried for reference. **Basis** distinguishes a measurement from a "
                "projection: sources ship both in the same series, and each row here is "
                "the most recent MEASURED value the register holds, falling back to a "
                "projection only where there is nothing measured at all."
            )
            if projected:
                st.warning(
                    f"**{projected} of these {len(ov_df)} values are projections, not "
                    "measurements.** They are shown because the register holds no "
                    "measured value for that indicator in this market \N{EM DASH} not "
                    "because they are current. Check the **Basis** column before "
                    "quoting any figure from this table."
                )

    with tab_sov:
        _edit_button("SOVEREIGN_RISK", "Sovereign risk")
        # A rating that stands because its source can no longer UPDATE it
        # [2026-12-12: TheGlobalEconomy withdrew its rating pages]. The rating
        # is still the agency's latest known action and keeps scoring under the
        # usual date rules - but a newer action would never reach the register,
        # so the reader is told which agencies are no longer being watched.
        # Built from data_sources.retired_on, so a source retired later is
        # covered without touching this code.
        _orphaned = run_query(
            """
            SELECT r.agency, r.rating, r.as_of_date, d.name AS source, d.retired_on
            FROM v_latest_sovereign_ratings r
            JOIN data_sources d ON d.code = r.source_code
            WHERE r.country_code = ? AND d.retired_on IS NOT NULL
            ORDER BY r.agency;
            """, (selected_country_code,))
        if not _orphaned.empty:
            _parts = "; ".join(
                f"{a['agency']} {a['rating']} (action dated {a['as_of_date']})"
                for a in _orphaned.to_dict("records"))
            _src = _orphaned.iloc[0]
            st.warning(
                f"**No longer updated:** {_parts}. These come from {_src['source']}, "
                f"which stopped publishing ratings on {_src['retired_on']}. They still "
                "count under the usual date rules, but a newer action by "
                + ("this agency" if len(_orphaned) == 1 else "these agencies")
                + " would not arrive by itself \N{EM DASH} check the agency and enter "
                "it with **Edit** if it has changed.")
        # A scraped rating HELD for review (backend/ingestion/wikipedia_ratings.py):
        # newer than what stands, but a larger move than a single action usually
        # makes, from a source anyone can edit. It is not scored. Shown until it
        # is no longer newer than what stands, or an analyst entry dated on or
        # after it has been made - confirming it IS that entry.
        _held = run_query(
            """
            SELECT DISTINCT h.agency, h.rating, h.outlook, h.as_of_date,
                   h.previous_rating, h.previous_as_of_date, h.reason, h.source_url,
                   d.name AS source
            FROM sovereign_rating_held h
            JOIN data_sources d ON d.code = h.source_code
            LEFT JOIN v_latest_sovereign_ratings r
              ON r.country_code = h.country_code AND r.agency = h.agency
            WHERE h.country_code = ?
              AND (r.as_of_date IS NULL OR h.as_of_date > r.as_of_date)
              AND NOT EXISTS (
                  SELECT 1 FROM analyst_overrides o
                  WHERE o.country_code = h.country_code
                    AND o.indicator_code = 'SOVEREIGN_RISK'
                    AND o.voided_at IS NULL
                    AND o.as_of_date >= h.as_of_date)
            ORDER BY h.agency, h.as_of_date DESC;
            """, (selected_country_code,))
        for _h in _held.to_dict("records"):
            _link = (f" [Source cited]({_h['source_url']})."
                     if has_value(_h.get("source_url")) else "")
            st.warning(
                f"**Held for review, not scored:** {_h['source']} shows "
                f"{_h['agency']} **{_h['rating']}** dated {_h['as_of_date']}, "
                f"against {_h['previous_rating']} ({_h['previous_as_of_date']}) on "
                f"record \N{EM DASH} {_h['reason']}.{_link} If the agency confirms "
                "it, enter it with **Edit**; until then the rating on record "
                "stands.")
        # The selection rule's own constants, so the words on screen
        # follow the rule rather than restate it.
        from backend.scoring.sovereign_selection import RECENCY_WINDOW_DAYS

        # SPEC section 3's history window. Actions before this still load: the
        # one immediately before it anchors the first in-window transition, so
        # a downgrade in early 2020 is not misreported as a first observation.
        RATINGS_SINCE = datetime.date(2020, 1, 1)

        # Validated against the app's dark chart surface (#16162a): CVD
        # separation dE 26.8, both >=3:1 contrast. Fixed per agency, so adding
        # Fitch later never repaints the other two.
        AGENCY_COLORS = {"S&P": "#3987e5", "Moody's": "#d95926", "Fitch": "#199e70"}

        # One row per (agency, action date) - the newest ingestion run wins,
        # so re-scraping the same action never doubles it in the history.
        ratings_df = run_query(
            """
            WITH ranked AS (
                SELECT o.agency, o.rating, o.outlook, o.as_of_date,
                       ROW_NUMBER() OVER (
                           PARTITION BY o.agency, o.as_of_date
                           ORDER BY ir.retrieved_at DESC
                       ) AS rn
                FROM sovereign_rating_observations o
                JOIN ingestion_runs ir ON ir.id = o.ingestion_run_id
                WHERE o.country_code = ?
            )
            SELECT agency, rating, outlook, as_of_date
            FROM ranked WHERE rn = 1
            ORDER BY as_of_date ASC, agency ASC;
            """,
            (selected_country_code,)
        )

        # ---- COMPUTE everything first ----------------------------------
        # The section renders score-first, so nothing is drawn until every
        # figure the strip needs exists. `actions` must exist on both
        # branches: the EPRE fallback notice below tests it.
        actions, transitions, unmappable = [], [], []
        latest_by_agency, band_score_of, selection = {}, {}, None
        credr_band, credr_raw, credr_as_of, credr_date = {}, None, None, None
        credr_hist_df = pd.DataFrame()
        fig_ratings = None

        # The band table and Oxford's CREDR load whether or not any agency
        # rating exists - they are precisely what the SPEC section 3 fallback
        # needs when none does. Inside the "ratings exist" branch, where they
        # used to live, the fallback could never fire.
        band_rows = run_query(
            """
            SELECT b.input_value_exact, b.score
            FROM methodology_indicator_bands b
            JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
            WHERE c.indicator_code = 'SOVEREIGN_RISK';
            """
        ).to_dict("records")
        band_score_of = {
            b["input_value_exact"]: b["score"] for b in band_rows
            if b["input_value_exact"] is not None
        }
        # Both score columns: a scale without epre_score cannot convert EPRE.
        oxford_scale = run_query(
            "SELECT agency_scale, rating, notch, sp_equivalent, epre_score, "
            "credr_score FROM sovereign_rating_scale;").to_dict("records")

        # Latest MEASURED CREDR - is_forecast = 0, because every Oxford annual
        # series runs years past today and ends on a projection.
        credr_df = run_query(
            """
            SELECT qo.as_of_date, qo.value
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code = 'SOVEREIGN_RATING_CREDR'
              AND qo.country_code = ? AND qo.is_forecast = 0
            ORDER BY qo.as_of_date DESC LIMIT 1;
            """,
            (selected_country_code,)
        )
        if not credr_df.empty:
            credr_raw = float(credr_df["value"].values[0])
            credr_band = oxford_equivalence(credr_raw, oxford_scale) or {}
            credr_as_of = _period_of(credr_df["as_of_date"].values[0])
            credr_date = str(credr_df["as_of_date"].values[0])[:10]

        if not ratings_df.empty:
            scale_rows = oxford_scale

            actions = [
                AgencyAction(
                    agency=r["agency"],
                    rating=r["rating"],
                    outlook=r["outlook"] if pd.notna(r["outlook"]) else None,
                    as_of_date=datetime.date.fromisoformat(r["as_of_date"]),
                )
                for _, r in ratings_df.iterrows()
            ]
            _, unmappable = split_unmappable(actions, scale_rows)

            # Latest action per agency = current rating.
            for a in actions:
                held = latest_by_agency.get(a.agency)
                if held is None or a.as_of_date > held.as_of_date:
                    latest_by_agency[a.agency] = a

            transitions = classify_transitions(actions, scale_rows, since=RATINGS_SINCE)

            # ---- History chart (built here, drawn below) ------------------
            # Step, not a linear interpolation: a rating holds at its level
            # until the agency changes it. Both agencies share one notch axis,
            # which is what SPEC section 3's Moody's->S&P conversion is for.
            fig_ratings = go.Figure()
            plotted_notches = set()
            today = datetime.date.today()

            for agency in sorted({t.agency for t in transitions}):
                agency_transitions = [t for t in transitions if t.agency == agency]
                first = agency_transitions[0]
                if first.from_notch is not None:
                    xs = [RATINGS_SINCE]
                    ys = [first.from_notch]
                    hover = [(first.from_rating, first.from_outlook or "not stated")]
                    sizes = [0]
                else:
                    xs, ys, hover, sizes = [], [], [], []
                for t in agency_transitions:
                    xs.append(t.as_of_date)
                    ys.append(t.to_notch)
                    hover.append((t.to_rating, t.to_outlook or "not stated"))
                    sizes.append(9)
                # Carry the current rating to today - it is still in force.
                xs.append(today)
                ys.append(ys[-1])
                hover.append(hover[-1])
                sizes.append(0)

                plotted_notches.update(ys)
                fig_ratings.add_trace(go.Scatter(
                    x=pd.to_datetime(xs),
                    y=ys,
                    mode="lines+markers",
                    name=agency,
                    line=dict(shape="hv", width=2, color=AGENCY_COLORS.get(agency)),
                    # Surface-coloured ring: when two agencies act to the same
                    # notch (Ghana, Dec 2022) the markers coincide.
                    marker=dict(size=sizes, color=AGENCY_COLORS.get(agency),
                                line=dict(width=2, color=PALETTE["marker_edge"])),
                    customdata=hover,
                    hovertemplate=(
                        "<b>%{customdata[0]}</b><br>Outlook: %{customdata[1]}"
                        "<br>%{x|%d %b %Y}<extra>" + agency + "</extra>"
                    ),
                ))

            # Oxford's average on the same notch axis, as the rating it
            # names. Dashed and stepped so it cannot pass for a rating action.
            credr_hist_df = run_query(
                """
                SELECT qo.as_of_date, qo.value
                FROM v_latest_quantitative_observations qo
                JOIN source_indicator_mappings sim
                  ON qo.source_indicator_mapping_id = sim.id
                WHERE sim.indicator_code = 'SOVEREIGN_RATING_CREDR'
                  AND qo.country_code = ? AND qo.is_forecast = 0
                  AND qo.as_of_date >= ?
                ORDER BY qo.as_of_date ASC;
                """,
                (selected_country_code, RATINGS_SINCE.isoformat()),
            )
            if not credr_hist_df.empty:
                from backend.scoring.credr import credr_to_rating_band, round_credr
                scale_records = run_query(
                    "SELECT agency_scale, rating, notch, credr_score "
                    "FROM sovereign_rating_scale;"
                ).to_dict("records")
                notch_of = {r["rating"]: r["notch"] for r in scale_records
                            if r["agency_scale"] == "S&P"}
                ox_x, ox_y, ox_hover = [], [], []
                for date, raw_score in zip(credr_hist_df["as_of_date"],
                                           credr_hist_df["value"]):
                    rounded = round_credr(float(raw_score), scale_records)
                    eq = credr_to_rating_band(rounded, scale_records)
                    if not eq or not eq["sp"]:
                        continue
                    rating = eq["sp"][0]
                    if rating not in notch_of:
                        continue
                    ox_x.append(date)
                    ox_y.append(notch_of[rating])
                    ox_hover.append((eq["label"], float(raw_score)))
                if ox_x:
                    ox_x.append(today.isoformat())
                    ox_y.append(ox_y[-1])
                    ox_hover.append(ox_hover[-1])
                    plotted_notches.update(ox_y)
                    fig_ratings.add_trace(go.Scatter(
                        x=pd.to_datetime(ox_x),
                        y=ox_y,
                        mode="lines+markers",
                        name="Oxford (avg of 3)",
                        line=dict(shape="hv", width=2, dash="dash", color="#e0a458"),
                        marker=dict(size=7, symbol="diamond", color="#e0a458",
                                    line=dict(width=2, color=PALETTE["marker_edge"])),
                        customdata=ox_hover,
                        hovertemplate=(
                            "<b>%{customdata[0]}</b><br>Oxford average "
                            "%{customdata[1]:.2f} of 20"
                            "<br>%{x|%Y}<extra>Oxford Economics</extra>"),
                    ))

            if plotted_notches:
                tick_values, tick_labels = notch_axis(
                    scale_rows, range(min(plotted_notches), max(plotted_notches) + 1)
                )
                fig_ratings.update_layout(
                    title=f"Rating history since {RATINGS_SINCE.year} (S&P-equivalent)",
                    xaxis_title=None,
                    yaxis_title=None,
                    yaxis=dict(
                        tickmode="array",
                        tickvals=tick_values,
                        ticktext=tick_labels,
                        range=[min(plotted_notches) - 0.5, max(plotted_notches) + 0.5],
                    ),
                    hovermode="x unified",
                    template=PLOTLY_TEMPLATE,
                    height=CHART_HEIGHT,
                    legend=LEGEND_BELOW,
                    margin=CHART_MARGIN,
                )
            else:
                fig_ratings = None

        # Oxford's EPRE sovereign score: supporting information everywhere,
        # and the FALLBACK where no agency rating is observed (Algeria).
        # SHOWN AS A NUMBER, NEVER CONVERTED TO A LETTER as a rating: Oxford's
        # own 1-10 table does not describe this series (it puts Ethiopia, in
        # selective default, at BB+/BB). CREDR is the series that behaves
        # like a rating.
        epre_hist_df = run_query(
            """
            SELECT qo.value, qo.as_of_date, qo.is_forecast, qo.frequency
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code = 'SOVEREIGN_RATING_EPRE'
              AND qo.country_code = ?
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,)
        )
        epre_value, epre_as_of, epre_band, fig_epre = None, None, {}, None
        if not epre_hist_df.empty:
            from backend.scoring.epre import epre_to_rating_band, round_epre
            epre_scale = run_query(
                "SELECT agency_scale, rating, notch, epre_score "
                "FROM sovereign_rating_scale;").to_dict("records")
            measured_epre = epre_hist_df[epre_hist_df["is_forecast"] == 0]
            latest_epre = (measured_epre.iloc[-1] if not measured_epre.empty
                           else epre_hist_df.iloc[-1])
            epre_value = float(latest_epre["value"])
            epre_as_of = _period_of(latest_epre["as_of_date"])
            epre_band = epre_to_rating_band(round_epre(epre_value), epre_scale) or {}

            if len(epre_hist_df) > 1:
                fig_epre = go.Figure()
                _add_measured_and_forecast(fig_epre, epre_hist_df, "Oxford EPRE",
                                           color="#e0a458")
                # Rating equivalence on the y-axis, so the score reads as a
                # credit level rather than an abstract number.
                ticks, tlabels = [], []
                for score in range(1, 11):
                    b = epre_to_rating_band(score, epre_scale)
                    if b:
                        ticks.append(score)
                        tlabels.append(f"{score} \N{BULLET} {b['label']}")
                fig_epre.update_layout(
                    title="Oxford sovereign risk (EPRE) \N{EM DASH} lower is better",
                    xaxis_title=None, yaxis_title=None,
                    yaxis=dict(tickmode="array", tickvals=ticks, ticktext=tlabels,
                               autorange="reversed"),
                    template=PLOTLY_TEMPLATE,
                    height=CHART_HEIGHT,
                    legend=LEGEND_BELOW,
                    margin=CHART_MARGIN,
                )

        # SPEC section 3 selection. Oxford is the LAST resort: it is
        # consulted only when no agency rating clears the eligibility floor
        # (1 January of last year), and never overrides a current rating from
        # any source. Built from CREDR, never from EPRE - Oxford's published
        # EPRE table puts Ethiopia, in selective default, at BB+/BB, while
        # CREDR reads 1.0 for the same market. [Instruction, 2026-09-14.]
        _fb_max_age = _fallback_max_age_days()
        oxford_fallback = build_oxford_fallback(
            credr_raw, oxford_scale,
            as_of_date=(datetime.date.fromisoformat(credr_date)
                        if credr_date else None),
            max_age_days=_fb_max_age)
        # Oxford has a figure but it has aged out of the gate. It is still
        # used where nothing else exists - flagged, never quietly.
        _credr_too_old = oxford_fallback is not None and oxford_fallback.is_stale
        if band_rows:
            selection = select_sovereign_rating(
                [
                    AgencyRating(agency=a.agency, rating=a.rating,
                                 outlook=a.outlook, as_of_date=a.as_of_date)
                    for a in latest_by_agency.values()
                ],
                band_rows,
                oxford_fallback=oxford_fallback,
            )

        # What SCORES is rule 2, as the shared calculation resolves it
        # [decision 2026-09-17]: a rating an agency acted on within the seeded
        # window, else the IMF LIC-DSA, else nothing (political stability
        # alone). Oxford's figures and older agency ratings are shown below as
        # information and never score.
        _r = ((_or_inputs or {}).get("components") or {}).get("rating") or {}
        _basis = _r.get("basis")
        _current_months = run_query(
            "SELECT value FROM methodology_parameters WHERE name = 'RATING_CURRENT_MONTHS' LIMIT 1;")
        _cm = int(_current_months["value"].iloc[0]) if not _current_months.empty else None
        _today = datetime.date.today()
        _floor = (datetime.date((_today.year * 12 + _today.month - 1 - _cm) // 12,
                                (_today.year * 12 + _today.month - 1 - _cm) % 12 + 1,
                                min(_today.day, 28)) if _cm else None)
        _basis_text = {
            "RECENT_WINDOW": "weakest current agency rating",
            "VINTAGE_POOL": "weakest current agency rating",
            "LIC_DSA": "IMF LIC-DSA risk of debt distress \N{EM DASH} no current agency rating",
            "ANALYST": "analyst entry",
        }

        # ---- 1. SCORE FIRST ----------------------------------------------
        _score_strip([
            (_dimension_cards(_or_inputs)[0] if _or_inputs is not None else None),
            _trend_marker_card(_or_inputs, "rating"),
            {"title": "Rating band (1\N{EN DASH}5)",
             "value": f"{_r['score']}" if _r.get("score") is not None else "\N{EM DASH}",
             "sub": (f"{_r['value']} \N{MIDDLE DOT} {_basis_text.get(_basis, _basis)}"
                     + (f" \N{MIDDLE DOT} {_r['as_of_date']}" if _r.get("as_of_date") else "")
                     if _r.get("score") is not None else
                     "no current rating and no IMF DSA \N{EM DASH} political stability alone"),
             "tone": ("review" if _basis == "LIC_DSA" else "score" if _r.get("score") is not None
                      else "input")},
        ])
        _score_strip([
            {"title": "Agency ratings held",
             "value": selection.value if selection is not None and actions else "\N{EM DASH}",
             "sub": (" \N{MIDDLE DOT} ".join(
                        f"{a} {latest_by_agency[a].rating} ({latest_by_agency[a].as_of_date.year}"
                        + (", not current" if _floor and latest_by_agency[a].as_of_date < _floor else "")
                        + ")"
                        for a in sorted(latest_by_agency)) or "no agency rating"),
             "tone": "neutral"},
            ({"title": "Oxford average of 3 (CREDR)",
              "value": credr_band.get("label", "\N{EM DASH}"),
              "sub": f"{credr_raw:.2f} of 20 \N{MIDDLE DOT} {credr_as_of} \N{MIDDLE DOT} information, not scored",
              "tone": "neutral"} if credr_raw is not None else None),
            ({"title": "Oxford sovereign risk (EPRE)",
              # Built outside the f-string: an escape inside an f-string
              # expression is a syntax error before Python 3.12, and the
              # setup guide allows 3.11.
              "value": (f"{epre_value:.1f}/10 \N{RIGHTWARDS ARROW} "
                        + (epre_band.get("label") or "\N{EM DASH}")),
              "sub": f"{epre_as_of} \N{MIDDLE DOT} Oxford's published table \N{MIDDLE DOT} never scored",
              "tone": "neutral"} if epre_value is not None else None),
        ])

        # Each agency's current rating in one line, under the strip.
        if latest_by_agency:
            st.caption(" \N{MIDDLE DOT} ".join(
                f"**{a}** {latest_by_agency[a].rating} (outlook "
                f"{latest_by_agency[a].outlook or 'not stated'}, last action "
                f"{latest_by_agency[a].as_of_date.isoformat()}, bands to "
                f"{band_score_of.get(latest_by_agency[a].rating, chr(8212))})"
                + (" \N{EM DASH} **not current**, not used"
                   if _floor and latest_by_agency[a].as_of_date < _floor else "")
                for a in sorted(latest_by_agency)))

        if _basis == "LIC_DSA":
            st.warning(
                f"**Scored on the IMF debt-distress rating, not an agency rating.** No agency has "
                f"acted within {_cm} months, so under the Operating Reference (rule 2) the IMF "
                f"LIC-DSA risk of external debt distress stands in: **{_r['value']}** (DSA published "
                f"{_r['as_of_date']}). A current agency action, or an analyst entry, replaces it.")
        elif _r.get("score") is None:
            st.info(
                f"**No current agency rating and no IMF LIC-DSA for this market.** Under the "
                f"Operating Reference (rule 2) the sovereign dimension rests on political "
                f"stability alone, and the gap is recorded. Use **Edit** above to enter a rating.")

        # ---- 2. Charts, side by side ---------------------------------------
        c_left, c_right = st.columns([3, 2])
        with c_left:
            if fig_ratings is not None:
                st.plotly_chart(fig_ratings, width="stretch")
            else:
                st.caption("No agency rating history to chart for this market.")
        with c_right:
            if fig_epre is not None:
                st.plotly_chart(fig_epre, width="stretch")
                _epre_note = _actuals_note(
                    epre_hist_df, {None: "Oxford sovereign risk"}, code_col="_none")
                if _epre_note:
                    st.caption(_epre_note)
            elif epre_value is None:
                st.caption("Oxford publishes no EPRE score for this market.")

        # ---- 3. Detail, folded -------------------------------------------
        if actions:
            changes = [t for t in transitions if t.kind != "INITIAL"]
            upgrades = sum(1 for t in changes if t.kind == "UPGRADE")
            downgrades = sum(1 for t in changes if t.kind == "DOWNGRADE")
            with st.expander(
                    f"Rating actions since {RATINGS_SINCE.year} \N{EM DASH} "
                    f"{len(transitions)} ({upgrades} upgrade{'s' if upgrades != 1 else ''}, "
                    f"{downgrades} downgrade{'s' if downgrades != 1 else ''})",
                    expanded=False):
                # Direction from notch order (backend/scoring/rating_history.py),
                # not band score, which cannot see a move inside a band.
                LABELS = {
                    "UPGRADE": "\u2b06\ufe0f Upgrade",
                    "DOWNGRADE": "\u2b07\ufe0f Downgrade",
                    "OUTLOOK_CHANGE": "\u2194\ufe0f Outlook change",
                    "AFFIRMATION": "= Affirmation",
                    "INITIAL": "\u2022 First observed",
                }
                if transitions:
                    _transitions_df = pd.DataFrame([{
                        "Date": t.as_of_date.isoformat(),
                        "Agency": t.agency,
                        "Action": LABELS.get(t.kind, t.kind),
                        "From": t.from_rating or "\N{EM DASH}",
                        "To": t.to_rating,
                        "Notches": f"{t.notches:+d}" if t.notches else "\N{EM DASH}",
                        "Outlook": t.to_outlook or "not stated",
                    } for t in sorted(transitions, key=lambda x: x.as_of_date,
                                      reverse=True)])
                    st.dataframe(_transitions_df, width="stretch",
                                 hide_index=True)
                    _download_table(_transitions_df,
                                    f"{selected_country_code}_rating_history",
                                    "dl_ratings", sheet_name="Rating history")
                else:
                    st.caption(f"No agency has acted on this rating since "
                               f"{RATINGS_SINCE.isoformat()}.")

        with st.expander("How to read this section", expanded=False):
            notes = [
                "**How the score is chosen:** the weakest current agency rating. A "
                "rating is current when the agency acted within the last "
                + (f"{_cm} months" if _cm else "eligibility window")
                + ". Where any agency has acted within the last "
                f"{round(RECENCY_WINDOW_DAYS / 30)} months, only those recent "
                "ratings are compared. With no current rating the IMF's LIC-DSA risk "
                "of debt distress stands in; with neither, the sovereign dimension "
                "rests on political stability alone."
            ]
            notes.append(
                "**This market:** "
                + (f"{_r['value']}, {_basis_text.get(_basis, _basis)}"
                   + (f" ({_r['agency']})" if _r.get("agency") else "")
                   + (f", dated {_r['as_of_date']}" if _r.get("as_of_date") else "")
                   + f" \N{EM DASH} scores {_r['score']}."
                   if _r.get("score") is not None else
                   "no current agency rating and no IMF LIC-DSA, so political "
                   "stability alone."))
            notes.append(
                "**Agency chart:** each line steps when the agency acts; hover a point "
                "for the rating and outlook. Click a source in the legend to hide it, "
                "double-click to isolate it.")
            if not credr_hist_df.empty:
                notes.append(
                    "**Oxford's dashed line** is its average of Moody's, S&P and Fitch, "
                    "published annually and shown as the rating that average names \N{EM DASH} "
                    "so it sits above the weakest agency by construction. Its raw score "
                    "is in the tooltip. At the very bottom it cannot separate CC, C and "
                    "default: Oxford collapses them where the agencies keep them apart.")
            if epre_value is not None:
                notes.append(
                    f"**EPRE:** Oxford's stated equivalent for {epre_value:.1f} is "
                    f"{epre_band.get('label', chr(8212))}"
                    + (f" (Moody's {'/'.join(epre_band['moodys'][:2])})"
                       if epre_band.get("moodys") else "")
                    + ". That equivalence is Oxford's own published table and it "
                    "disagrees with the agencies wherever both exist \N{EM DASH} treat it "
                    "as Oxford's judgment, not a rating. The EPRE axis is inverted so "
                    "better credit sits higher, matching the agency chart.")
            if unmappable:
                notes.append("**Not plotted** (no notch on the rating scale): "
                             + ", ".join(sorted({f"{a.agency} {a.rating}"
                                                 for a in unmappable})))
            st.markdown("\n\n".join(notes))

        with st.expander("About these indicators", expanded=False):
            _rating_table = _rating_band_markdown(band_rows, oxford_scale)
            if _rating_table:
                st.markdown("**What each score means**\n\n" + _rating_table)
                st.caption(
                    "Moody's ratings are converted to their S&P equivalent first "
                    "(Aaa=AAA, Ba1=BB+, B1=B+, Caa1=CCC+), so all three agencies "
                    "sit on one scale.")
            st.markdown(
                "**Agency ratings (S&P, Moody's, Fitch)** \u2014 from TradingEconomics "
                "(S&P) and Wikipedia's [List of countries by credit rating]"
                "(https://en.wikipedia.org/wiki/List_of_countries_by_credit_rating) "
                "(all three, each action dated and cited; text licensed "
                "[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)). "
                "Anyone can edit Wikipedia, so a rating with no date or off the "
                "agency's scale is refused, and one that would move a market by more "
                "notches than a single action usually does is held for review "
                "instead of scored. Earlier ratings also came from TheGlobalEconomy, "
                "which discontinued its rating pages in December 2026; they stay on "
                "the record with their own dates. The newest dated action per agency "
                "counts, whoever published it. The register scores the WEAKEST of the three; a selection "
                "missing an agency is labelled incomplete, because the unobserved "
                "one could be the weakest.\n\n"
                "**Oxford CREDR \u2014 \"Credit rating, average\"** (units AAA=20). A "
                "20-point scale where AAA=20 and CC/C/D=1, and the Oxford series that "
                "actually tracks the agencies: Ethiopia returns 1.00 against S&P's SD, "
                "Mauritius 11.00 against BBB\u2212. It is FRACTIONAL because it averages "
                "three agencies.\n\n"
                "**Oxford EPRE \u2014 Sovereign risk score (1\u201310, 1 = lowest risk).** "
                "Oxford's glossary: *\"risk that a government will default on its debt. "
                "It varies between 1 (AAA rating) and 10 (default) and is based on the "
                "average of the sovereign ratings provided by Moody's, S&P and "
                "Fitch.\"*\n\n"
                "Two cautions. Oxford AVERAGES the three agencies where this register "
                "takes the WEAKEST, which is systematically more optimistic. And "
                "Oxford's published EPRE\u2192rating table does not match the data: "
                "checked against observed ratings across the register it places "
                "Ethiopia, in selective default, around BB+/BB. The equivalence shown "
                "is Oxford's own, labelled as such."
            )
    with tab_res:
        _edit_button("RESERVES_MONTHS_IMPORT", "FX reserves (months of import cover)")
        import json as _json
        from backend.scoring.te_cover import (
            IMPLAUSIBLE_FACTOR, calculate_te_cover, end_of_period_rate, parse_unit,
            plausibility, to_usd_millions)

        # ---- COMPUTE everything first -----------------------------------
        # Which figure stands, and whether an analyst should look at it -
        # the same resolution the All Countries table shows.
        res = _reserves_resolutions().get(selected_country_code)

        # Oxford's months of cover, measured and projected (projections are
        # drawn dashed, never used as the headline).
        reserves_df = run_query(
            """
            SELECT qo.as_of_date, qo.value, qo.is_forecast, qo.source_vintage
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code = 'RESERVES_MONTHS_IMPORT'
              AND qo.country_code = ?
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,)
        )

        def _latest_measured(indicator, source):
            return run_query(
                """
                SELECT qo.as_of_date, qo.value
                FROM v_latest_quantitative_observations qo
                JOIN source_indicator_mappings sim
                  ON qo.source_indicator_mapping_id = sim.id
                WHERE sim.indicator_code = ? AND sim.source_code = ?
                  AND qo.country_code = ? AND qo.is_forecast = 0
                ORDER BY qo.as_of_date DESC LIMIT 1;
                """,
                (indicator, source, selected_country_code))

        # Ready-made ratios, shown AS PUBLISHED - nothing computed here.
        fred_gs = _latest_measured("RESERVES_MONTHS_IMPORT_GS", "FRED")
        imf_ara = _latest_measured("RESERVES_MONTHS_IMPORT_IMF", "IMF_DATAMAPPER")
        # The series the Operating Reference names. Shown, never scored: it
        # measures total reserves (gold and SDRs included) over goods AND
        # services imports, where the scored figure is foreign exchange over
        # goods, and the two put 21 of 33 shared markets in different bands.
        wdi_res = _latest_measured("RESERVES_MONTHS_IMPORT_WDI", "WORLD_BANK")
        # A vintage older than this is called out rather than shown plainly:
        # the series carries figures from the 1990s for several markets.
        _wdi_year = (str(wdi_res["as_of_date"].iloc[0])[:4] if not wdi_res.empty else "")
        _wdi_stale = bool(_wdi_year) and int(_wdi_year) < datetime.date.today().year - 2

        # The reserves STOCK: Oxford's series (US$ millions) and what
        # TradingEconomics reports, in its own currency and scale.
        oxf_stock = run_query(
            """
            SELECT qo.as_of_date, qo.value, qo.is_forecast
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code = 'RESERVES_FX_USD'
              AND sim.source_code = 'OXFORD_ECONOMICS' AND qo.country_code = ?
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,))
        te_df = run_query(
            """
            SELECT sim.indicator_code, qo.as_of_date, qo.value, qo.unit, qo.frequency
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.source_code = 'TRADING_ECONOMICS_MACRO'
              AND qo.country_code = ? AND qo.is_forecast = 0
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,))

        # The market's own currency and its Frankfurter rates, for turning a
        # TradingEconomics figure into US$ millions.
        _ccy = run_query(
            "SELECT source_params FROM source_indicator_mappings "
            "WHERE source_code = 'FRANKFURTER' AND indicator_code = 'FX_RATE_USD';")
        currency = None
        if not _ccy.empty:
            try:
                currency = (_json.loads(_ccy["source_params"].iloc[0])
                            .get("CurrencyByCountry", {}).get(selected_country_code))
            except (TypeError, ValueError):
                currency = None
        _fx = run_query(
            """
            SELECT qo.as_of_date, qo.value
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code = 'FX_RATE_USD' AND sim.source_code = 'FRANKFURTER'
              AND qo.country_code = ? AND qo.is_forecast = 0
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,))
        fx_rates = list(zip(_fx["as_of_date"], _fx["value"]))

        te_res = te_df[te_df["indicator_code"] == "RESERVES_FX_REPORTED"]
        te_imp = te_df[te_df["indicator_code"] == "IMPORTS_GOODS_REPORTED"]
        oxf_measured = (oxf_stock[oxf_stock["is_forecast"] == 0]
                        if not oxf_stock.empty else oxf_stock)

        # Reserves for the calculation: TradingEconomics first, Oxford's
        # measured stock otherwise (by decision, 2026-09-11). Imports:
        # TradingEconomics' LATEST period, as agreed.
        reserves_input = None
        if not te_res.empty:
            _r = te_res.iloc[-1]
            reserves_input = {"value": float(_r["value"]), "unit": _r["unit"],
                              "frequency": _r["frequency"], "as_of_date": _r["as_of_date"],
                              "source": "TRADING_ECONOMICS_MACRO"}
        elif not oxf_measured.empty:
            _r = oxf_measured.iloc[-1]
            reserves_input = {"value": float(_r["value"]), "unit": "USD Million",
                              "frequency": None, "as_of_date": _r["as_of_date"],
                              "source": "OXFORD_ECONOMICS"}
        imports_input = None
        if not te_imp.empty:
            _r = te_imp.iloc[-1]
            imports_input = {"value": float(_r["value"]), "unit": _r["unit"],
                             "frequency": _r["frequency"], "as_of_date": _r["as_of_date"]}
        te_calc = (calculate_te_cover(reserves_input, imports_input, currency, fx_rates)
                   if imports_input else None)

        # Checked against every PUBLISHED ratio for this market. Far from all
        # of them is what a unit or scale mislabel at the source looks like,
        # and a number that is almost certainly wrong must not sit in the
        # strip as a finding.
        _published = []
        if not reserves_df.empty:
            _om = reserves_df[reserves_df["is_forecast"] == 0]
            if not _om.empty:
                _published.append(float(_om["value"].iloc[-1]))
        for _pdf in (fred_gs, imf_ara):
            if not _pdf.empty:
                _published.append(float(_pdf["value"].iloc[0]))
        te_verdict, te_factor = plausibility(
            te_calc["value"] if te_calc else None, _published)
        _pool = (res or {}).get("pool")

        # TradingEconomics reserves in US$ millions, for the stock chart and
        # the cross-check - each converted at the rate on its own date.
        te_points = []
        for _r in te_res.itertuples():
            _pu = parse_unit(_r.unit)
            if _pu is None or (_pu[0] != "USD" and _pu[0] != currency):
                continue
            _rate = None if _pu[0] == "USD" else end_of_period_rate(fx_rates, _r.as_of_date)
            _usd = to_usd_millions(float(_r.value), _r.unit, _rate)
            if _usd is not None:
                te_points.append((_r.as_of_date, _usd, _r.value, _r.unit))

        # ---- 1. SCORE FIRST ----------------------------------------------
        _tone = {"OK": "ok", "REVIEW": "review", "INPUT_NEEDED": "input"}
        res_card = None
        if res:
            _v = (f"{res['value']:.2f}" if res["value"] is not None
                  else "\N{EM DASH}")
            res_card = {
                "title": "Months of import cover",
                "value": _v,
                "sub": (_reserves_status_text(res)
                        + (f" \N{MIDDLE DOT} {_period_of(res['as_of_date'])}"
                           if res["as_of_date"] else "")
                        ),
                "tone": _tone.get(res["flag"], "neutral"),
            }
        te_ok = te_calc is not None and te_calc["value"] is not None
        te_shown = te_ok and te_verdict != "implausible"
        if te_shown:
            _te_sub = ("national estimate \N{MIDDLE DOT} reserves pooled at the " + _pool
                       if _pool else
                       "reserves \N{DIVISION SIGN} monthly goods imports \N{MIDDLE DOT} display only")
        elif te_ok:
            _te_sub = "implausible \N{EM DASH} likely a unit mislabel at the source"
        else:
            _te_sub = ("not calculable \N{EM DASH} see below" if te_calc
                       else "TradingEconomics lists no imports")
        # The reserves score, alone on the first line. Bands are seed data
        # (v1.2.0-reserves-draft): >8 months = 5, 6-8 = 4, 4-6 = 3, 2-4 = 2,
        # 0-2 = 1. A market with no usable figure from ANY source shows 0 -
        # the register holds nothing, which is a different statement from
        # "low cover" and is why 0 is not a row in the band table.
        _res_score = None
        if res and res["value"] is not None:
            _res_score = score_reserves_cover(float(res["value"]), _reserves_bands())
        if _res_score is not None:
            # A currency-union member is scored on the same bands as everyone
            # else [instruction 2026-09-14]; the note under the figure says
            # the reserves behind it sit at the union.
            _res_score_value, _res_score_sub, _res_tone = (
                f"{_res_score:.0f}", _reserves_band_text(_res_score), "score")
        else:
            _res_score_value, _res_score_sub, _res_tone = (
                "0", "no figure from any source \N{MIDDLE DOT} analyst entry needed", "input")
        _score_strip([
            {"title": "Reserves score (1\N{EN DASH}5)",
             "value": _res_score_value,
             "sub": _res_score_sub + " \N{MIDDLE DOT} half of external & currency",
             "tone": _res_tone},
            _trend_marker_card(_or_inputs, "reserves"),
        ])
        _score_strip([
            res_card,
            {"title": "Calculated (TradingEconomics)",
             "value": f"{te_calc['value']:.2f}" if te_shown else "\N{EM DASH}",
             "sub": _te_sub,
             "tone": "review" if (te_ok and not te_shown) else "neutral"},
            ({"title": "FRED ready-made",
              "value": f"{float(fred_gs['value'].iloc[0]):.2f}",
              "sub": (f"{_period_of(fred_gs['as_of_date'].iloc[0])} \N{MIDDLE DOT} goods and "
                      f"services \N{MIDDLE DOT} as published"),
              "tone": "neutral"} if not fred_gs.empty else None),
            ({"title": "IMF ratio (ARA)",
              "value": f"{float(imf_ara['value'].iloc[0]):.2f}",
              "sub": f"{str(imf_ara['as_of_date'].iloc[0])[:4]} \N{MIDDLE DOT} annual \N{MIDDLE DOT} IMF's own",
              "tone": "neutral"} if not imf_ara.empty else None),
            # The World Bank series the Operating Reference names. Its YEAR is
            # part of the reading, not decoration: several markets last
            # reported in the 1990s, and such a figure must never look current.
            ({"title": "World Bank (WDI)",
              "value": f"{float(wdi_res['value'].iloc[0]):.2f}",
              "sub": (f"{_wdi_year} \N{MIDDLE DOT} goods and services, gold and SDRs "
                      f"included \N{MIDDLE DOT} "
                      + ("STALE vintage \N{EM DASH} not scored" if _wdi_stale
                         else "not scored")),
              "tone": "review" if _wdi_stale else "neutral"}
             if not wdi_res.empty else None),
        ])

        # The resolver's verdict, visible whenever it asks for attention -
        # the flag exists to prompt the analyst, so it is not folded away.
        if res:
            if res["status"] == "FALLBACK":
                st.warning("\u26a0 **Review suggested.** " + res["reason"])
            elif res["status"] == "STALE_FALLBACK":
                st.error("\u26a0 **Out of date \N{EM DASH} indicative only.** " + res["reason"])
            elif res["status"] == "INPUT_NEEDED":
                st.error("\u270e **Analyst input needed.** " + res["reason"]
                         + " Use **Edit** above to enter the figure; it stands until "
                           "a newer source value arrives.")
            # The caveat that used to withhold the number now travels with
            # it: the figure is shown and scored like any other market, and
            # the reader is told what backs it.
            if res.get("pool"):
                st.info(
                    f"\u26a0 **Pooled reserves.** Reserves are pooled at the "
                    f"{res['pool']}. A national months-of-cover figure for a "
                    f"member is not a national fact, so the figure above is a "
                    f"national estimate. Enter the union-level cover with "
                    f"**Edit** if one should stand for this market.")
            if res.get("superseded_analyst"):
                _sa = res["superseded_analyst"]
                st.caption(f"An analyst entry of {_sa['value']} dated "
                           f"{_sa['as_of_date']} is superseded by the newer source "
                           f"figure \N{EM DASH} newest as-of date wins.")

        # ---- 2. Charts, side by side ---------------------------------------
        c_cover, c_stock = st.columns(2)
        with c_cover:
            if not reserves_df.empty:
                fig_res = go.Figure()
                # Measured solid, Oxford's projections dashed.
                _add_measured_and_forecast(fig_res, reserves_df, "Oxford Economics")
                fig_res.update_layout(
                    title="Months of import cover \N{EM DASH} Oxford (goods basis)",
                    xaxis_title=None, yaxis_title=None,
                    template=PLOTLY_TEMPLATE,
                    height=CHART_HEIGHT,
                    legend=LEGEND_BELOW,
                    margin=CHART_MARGIN,
                )
                st.plotly_chart(fig_res, width="stretch")
            else:
                st.caption("Oxford Economics publishes no months-of-cover series "
                           "for this market.")
        with c_stock:
            if not oxf_stock.empty or te_points:
                fig_stock = go.Figure()
                # Oxford's line for the history; TradingEconomics' points on
                # top - its pages carry no history, so its line grows one
                # point per scrape.
                if not oxf_stock.empty:
                    _add_measured_and_forecast(fig_stock, oxf_stock, "Oxford Economics")
                if te_points:
                    fig_stock.add_trace(go.Scatter(
                        x=pd.to_datetime([p[0] for p in te_points]),
                        y=[p[1] for p in te_points],
                        mode="markers", name="TradingEconomics",
                        marker=dict(size=11, symbol="diamond", color="#e0a458",
                                    line=dict(width=2, color=PALETTE["marker_edge"])),
                        customdata=[f"{p[2]:,.0f} {p[3]}" for p in te_points],
                        hovertemplate=("%{y:,.0f} USD mn<br>published as %{customdata}"
                                       "<extra>TradingEconomics</extra>"),
                    ))
                fig_stock.update_layout(
                    title="Reserves stock, USD millions",
                    xaxis_title=None, yaxis_title=None,
                    template=PLOTLY_TEMPLATE,
                    height=CHART_HEIGHT,
                    legend=LEGEND_BELOW,
                    margin=CHART_MARGIN,
                )
                st.plotly_chart(fig_stock, width="stretch")
            else:
                st.caption("No reserves stock from Oxford or TradingEconomics for "
                           "this market.")

        # ---- 3. The formula, and the stock cross-check ----------------------
        c_calc, c_cross = st.columns(2)
        with c_calc:
            st.markdown("**Calculated from TradingEconomics** \N{EM DASH} display only")
            if te_ok and te_verdict == "implausible":
                st.warning(
                    f"**Not shown as a finding.** This result is "
                    + (f"{te_factor:.0f}\N{MULTIPLICATION SIGN} away from" if te_factor
                       else "inconsistent with")
                    + f" every published ratio for this market (the check allows "
                    f"{IMPLAUSIBLE_FACTOR:.0f}\N{MULTIPLICATION SIGN}). A gap that size is "
                    f"almost always a unit or scale mislabel at the source. The inputs "
                    f"below are exactly as published \N{EM DASH} check which one is out of "
                    f"line before relying on either.")
            if te_ok and _pool:
                st.caption(f"Reserves are pooled at the {_pool}: the reserves input below "
                           f"is a national estimate \N{EM DASH} reserves held at the "
                           f"union are not a national fact.")
            if te_ok:
                # The arithmetic with the real figures in it, converted step
                # by step - st.code so it renders exactly as typed.
                _src = ("TradingEconomics" if te_calc["reserves_source"] == "TRADING_ECONOMICS_MACRO"
                        else "Oxford Economics")
                def _rate(x):
                    # 4 decimals for a small rate (2.9454 TND), 2 for a large
                    # one (1,733.11 MWK) - enough to check, short enough to fit.
                    return f"{x:,.4f}" if x < 10 else f"{x:,.2f}"

                # One fact per line, each figure's date and source on a line
                # of its own: the combined lines ran off the block's edge.
                lines = ["months of cover = reserves / monthly imports of goods", ""]
                lines.append(f"reserves = {reserves_input['value']:,.1f} {reserves_input['unit']}")
                if te_calc["reserves_rate"]:
                    lines.append(f"           / {_rate(te_calc['reserves_rate'])} {currency} per USD")
                    lines.append(f"           = {te_calc['reserves_usd_mn']:,.1f} USD mn")
                lines.append(f"           {_period_of(te_calc['reserves_as_of'])} \N{MIDDLE DOT} {_src}")
                lines.append("")
                _freq = str(imports_input.get("frequency") or "").lower()
                _div = {"quarterly": 3, "yearly": 12, "annual": 12}.get(_freq, 1)
                lines.append(f"imports  = {imports_input['value']:,.1f} {imports_input['unit']}"
                             f", {_freq or 'per period'}")
                if _div > 1:
                    lines.append(f"           / {_div} months")
                if te_calc["imports_rate"]:
                    lines.append(f"           / {_rate(te_calc['imports_rate'])} {currency} per USD")
                lines.append(f"           = {te_calc['imports_monthly_usd_mn']:,.1f} USD mn per month")
                lines.append(f"           {_period_of(te_calc['imports_as_of'])} \N{MIDDLE DOT} TradingEconomics")
                lines.append("")
                lines.append(f"cover    = {te_calc['reserves_usd_mn']:,.1f} / "
                             f"{te_calc['imports_monthly_usd_mn']:,.1f}")
                lines.append(f"         = {te_calc['value']:.2f} months")
                st.code("\n".join(lines), language="text")
                if te_calc["reserves_as_of"] != te_calc["imports_as_of"]:
                    st.caption(
                        f"Latest reserves ({_period_of(te_calc['reserves_as_of'])}) paired "
                        f"with the latest imports ({_period_of(te_calc['imports_as_of'])}), "
                        "as agreed \N{EM DASH} the two are published on different calendars.")
            elif te_calc is not None:
                st.caption(te_calc["reason"])
            else:
                st.caption("TradingEconomics lists no imports figure for this market, "
                           "so there is nothing to calculate from.")
        with c_cross:
            st.markdown("**Stock of reserves, USD millions** \N{EM DASH} cross-check")
            x1, x2 = st.columns(2)
            with x1:
                if not oxf_measured.empty:
                    _o = oxf_measured.iloc[-1]
                    st.metric("Oxford (USD mn)", f"{float(_o['value']):,.0f}")
                    st.caption(f"{_period_of(_o['as_of_date'])} \N{MIDDLE DOT} measured")
                else:
                    st.metric("Oxford (USD mn)", "\N{EM DASH}")
                    st.caption("no Oxford data")
            with x2:
                if te_points:
                    _t = te_points[-1]
                    st.metric("TradingEconomics (USD mn)", f"{_t[1]:,.0f}")
                    st.caption(f"{_period_of(_t[0])} \N{MIDDLE DOT} published as "
                               f"{_t[2]:,.0f} {_t[3]}")
                else:
                    st.metric("TradingEconomics (USD mn)", "\N{EM DASH}")
                    st.caption("not listed for this market")
            # Divergence only where both cover the SAME month - comparing
            # different months would call a period a disagreement.
            if te_points and not oxf_measured.empty:
                _ox_by = dict(zip(oxf_measured["as_of_date"], oxf_measured["value"]))
                _common = [p for p in te_points if p[0] in _ox_by]
                if _common:
                    _d, _usd = _common[-1][0], _common[-1][1]
                    _a = float(_ox_by[_d])
                    _gap = (_usd - _a) / _a * 100 if _a else None
                    if _gap is not None:
                        st.caption(f"Same month ({_period_of(_d)}): TradingEconomics is "
                                   f"**{_gap:+.1f}%** against Oxford.")

        # ---- 4. Detail, folded -------------------------------------------
        with st.expander("How to read this section", expanded=False):
            notes = []
            if res:
                notes.append("**Which figure stands:** " + res["reason"])
                if res["considered"]:
                    notes.append("**Sources considered:** " + "; ".join(
                        f"{c['source']} {c['value']:.2f} as of {str(c['as_of_date'])[:10]} "
                        f"({c['verdict']})" for c in res["considered"]
                        if c.get("value") is not None))
            if not reserves_df.empty:
                # Oxford is REQUESTED monthly but up-samples: it repeats each
                # period's figure across its months. Inferred from the
                # repetition by the ingestor, because the API states it nowhere.
                from backend.ingestion.oxford_economics import OxfordEconomicsIngestor
                resolution = OxfordEconomicsIngestor.native_resolution(
                    reserves_df.to_dict("records"))
                vintages = ", ".join(sorted(set(reserves_df["source_vintage"].dropna())))
                note = {
                    "annual": "Oxford publishes this market annually, so every month of a "
                              "year repeats that year's figure.",
                    "quarterly": "Oxford publishes this market quarterly, so each set of "
                                 "three months repeats that quarter's figure.",
                }.get(resolution, "")
                notes.append(f"**Oxford's chart:** requested monthly. {note} Measured "
                             f"solid, projections dashed. Source vintage {vintages}.")
            notes.append(
                "**TradingEconomics** figures are stored exactly as published \N{EM DASH} "
                "in the market's own currency, scale and period \N{EM DASH} and converted "
                "here, at read time: reserves at the exchange rate on their date, "
                "imports at the average rate over their period, a quarter's imports "
                "divided by three. Negative imports (a debit sign convention some "
                "markets use) are refused rather than flipped. Display only \N{EM DASH} "
                "never scored.")
            st.markdown("\n\n".join(notes))

        with st.expander("About these indicators", expanded=False):
            st.markdown(
                "**What each score means**\n\n"
                + _band_table_markdown(
                    _reserves_bands(), "months",
                    zero_note="no figure from any source \N{EM DASH} analyst entry needed"))
            st.markdown(
                "**Months of import cover \N{EM DASH} Oxford Economics** (primary). Oxford's "
                "glossary: *\"The stock of foreign exchange reserves expressed in terms "
                "of goods imports. This shows how many months of imports could be "
                "purchased using the available reserves.\"* Oxford's own denominator "
                "formula varies by country.\n\n"
                "**Fallback \N{EM DASH} FRED ready-made ratio** (IMF AFRREO, \"Net Reserves by "
                "Months of Imported Goods AND Services\"), used only where Oxford is "
                f"missing or more than {_reserves_gate_text()} old, and flagged for review. It is a "
                "different measure, not a second opinion: the two can differ by several "
                "months for the same country and year, in either direction.\n\n"
                "**Pooled reserves.** WAEMU members hold their reserves at the BCEAO, "
                "CEMAC members at the BEAC. A member's figure is therefore a national "
                "estimate: it is shown and scored like any other market's, with that "
                "caveat beside it, and the analyst can enter the union-level cover "
                "instead.\n\n"
                "**Calculated \N{EM DASH} TradingEconomics**: foreign-currency reserves / "
                "(imports of goods / 12), with TradingEconomics' reserves where it "
                "publishes them and Oxford's otherwise. Display only.\n\n"
                "**IMF ratio (ARA)** \N{EM DASH} the IMF's own \"Reserve/(Import/12)\" from "
                "its reserve-adequacy dataset: annual, nine register markets, "
                "additional information only.\n\n"
                "The reserves score is half of the external & currency dimension. The other "
                "half is the currency score, the rounded-down average of the worst "
                f"{DEPRECIATION_WINDOW_MONTHS}-month and the cumulative {_dep36_months()}-month "
                "depreciation scores."
            )
    with tab_cur:
        _edit_button("FX_CONVERTIBILITY_RISK", "FX convertibility / volatility")
        # ---- A rate that did not move [2026-12-12, user] -------------------
        # Not a declared peg, and the monthly average held inside the IMF's
        # stabilised-arrangement band: the currency score is withheld until an
        # analyst reviews it (backend/scoring/administered.py). The review is an
        # analyst assessment - dated, justified, undoable in Old Edits.
        _cr = ((_or_inputs or {}).get("components") or {}).get("currency_review") or {}
        if _cr.get("status"):
            _band = run_query("SELECT value FROM methodology_parameters "
                              "WHERE name = 'FX_STABILISED_BAND_PCT' LIMIT 1;")
            _band_v = float(_band["value"].iloc[0]) if not _band.empty else None
            _what = (f"The {_cr.get('currency') or 'currency'} rate's monthly average "
                     f"stayed within {_cr['range_pct']:.1f}% over the last "
                     f"{_cr.get('months')} months"
                     + (f" \N{EM DASH} inside the IMF's {_band_v:g}% stabilised-arrangement "
                        "band" if _band_v is not None else "")
                     + ", and the currency is not a declared peg.")
            if _cr["status"] == "WITHHELD":
                st.error(
                    "**Currency score withheld \N{EM DASH} the rate did not move.** " + _what
                    + " A flat official rate is most likely administered: scoring it would "
                    "reward the administration, not the currency. The composite stays "
                    "incomplete until you review it below.")
            elif _cr["status"] == "CONFIRMED":
                st.info("**Flat rate confirmed as genuine** by an analyst on "
                        f"{(_cr.get('review') or {}).get('as_of_date')}: "
                        f"{(_cr.get('review') or {}).get('justification')}. " + _what)
            else:
                st.warning(
                    f"**Currency scored {_cr.get('score_override')} by an analyst** on "
                    f"{(_cr.get('review') or {}).get('as_of_date')}, from a market rate: "
                    f"{(_cr.get('review') or {}).get('justification')}. " + _what)
            with st.expander("Review this currency", expanded=_cr["status"] == "WITHHELD"):
                _choice = st.radio(
                    "Decision",
                    ["The official rate is genuinely stable \N{EM DASH} score it as measured",
                     "Score the currency myself, from a sourced market rate"],
                    key=f"cur_review_choice_{selected_country_code}")
                _own = None
                if _choice.startswith("Score"):
                    _own = st.selectbox(
                        "Currency score (1 = worst, 5 = best)", [1, 2, 3, 4, 5],
                        key=f"cur_review_score_{selected_country_code}")
                _why = st.text_area(
                    "Source and reason (required)",
                    placeholder="The market rate you used, who publishes it, and its date",
                    key=f"cur_review_why_{selected_country_code}")
                if st.button("Save review", disabled=not _why.strip(),
                             key=f"cur_review_save_{selected_country_code}"):
                    run_command(
                        "INSERT INTO analyst_assessments (country_code, indicator_code, "
                        "as_of_date, value, justification, analyst_id) VALUES (?, ?, ?, ?, ?, ?);",
                        (selected_country_code, "CURRENCY_RATE_REVIEW",
                         datetime.date.today().isoformat(),
                         "CONFIRMED" if _own is None else str(_own), _why.strip(), ANALYST_ID))
                    st.toast("Review saved. Undo it from Old Edits.", icon="✅")
                    st.rerun()
        from backend.scoring.fx_volatility import (
            PEG_RANGE_PCT, annualised_volatility, choose_series, infer_frequency,
            looks_pegged, observations_per_year, score_volatility,
            total_range_pct, window_for_period)

        fx_rates_df = run_query(
            """
            SELECT sim.source_code, qo.as_of_date, qo.value, qo.is_forecast
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code = 'FX_RATE_USD' AND qo.country_code = ?
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,)
        )
        # MEASURED quotes only for anything computed from this series. An
        # exchange rate is a spot observation: a row dated after today is bad
        # data, and letting one through fabricates a return (South Africa had
        # a Frankfurter row dated 2026-09-30, written on 2026-09-09).
        fx_measured_df = (fx_rates_df[fx_rates_df["is_forecast"] == 0]
                          if not fx_rates_df.empty else fx_rates_df)

        # Bands AND the scored window come from seed data. The window is
        # THREE years since 2026-09-11, by decision; it is read, never
        # assumed, and every sentence below names it from this value.
        vol_cfg_df = run_query(
            """
            SELECT b.lower_bound, b.upper_bound, b.score, c.lookback_window_days
            FROM methodology_indicator_bands b
            JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id
            WHERE c.indicator_code = 'FX_VOLATILITY'
            ORDER BY COALESCE(b.lower_bound, -999999);
            """
        )
        bands = vol_cfg_df.to_dict("records") if not vol_cfg_df.empty else []
        lookback_days = (int(vol_cfg_df["lookback_window_days"].iloc[0])
                         if not vol_cfg_df.empty else None)
        window_label = _window_label(lookback_days)

        # ONE SOURCE, never the spliced effective series: v_effective_
        # observations resolves per DATE, so a monthly IMF quote would land
        # inside the daily Frankfurter series and fabricate a return down and
        # one back up (Angola read 2.5% spliced, 2.1% on Frankfurter alone).
        # Priority still chooses WHICH source; it applies to the whole series.
        _by_source = {}
        for _src in FX_SOURCE_PRIORITY:
            _frame = fx_measured_df[fx_measured_df["source_code"] == _src]
            if not _frame.empty:
                _by_source[_src] = list(zip(_frame["as_of_date"], _frame["value"]))
        vol_source, rates = choose_series(_by_source, FX_SOURCE_PRIORITY)
        vol_freq = infer_frequency(rates) if rates else None
        volatility = (annualised_volatility(
            rates, window=window_for_period(rates, lookback_days),
            frequency=vol_freq) if vol_freq and lookback_days else None)
        vol_score = score_volatility(volatility, bands)
        # The twelve-month figure: same series, same method, context only.
        vol_context = (annualised_volatility(
            rates, window=window_for_period(rates, CONTEXT_VOL_DAYS),
            frequency=vol_freq) if vol_freq else None)
        used = {"FRANKFURTER": "Frankfurter", "IMF_ER": "IMF"}.get(
            vol_source, vol_source or "none")
        per_year = observations_per_year(rates) if rates else None

        # Worst rolling depreciation - the Operating Reference's currency
        # input. Same single series as volatility (Frankfurter, the IMF as
        # fallback, never spliced), month-end rates, complete months only.
        dep_bands, dep_months = _depreciation_config()
        dep_ends = month_end_rates(rates) if rates else {}
        dep = (worst_depreciation(dep_ends, window_months=DEPRECIATION_WINDOW_MONTHS,
                                  lookback_months=dep_months)
               if dep_ends and dep_months else None)
        dep_score = score_from_bands(dep["value"], dep_bands) if dep else None
        # The IMF monthly official rate is the series the Operating Reference
        # names. Where it is not the scored source it is measured on its own
        # and shown beside the score, so any disagreement is visible.
        dep_imf = None
        if vol_source != "IMF_ER" and _by_source.get("IMF_ER") and dep_months:
            dep_imf = worst_depreciation(
                month_end_rates(_by_source["IMF_ER"]),
                window_months=DEPRECIATION_WINDOW_MONTHS, lookback_months=dep_months)

        # Per-source figures over the SCORED window, each on its own series.
        per_source = {}
        for src in FX_SOURCE_PRIORITY:
            frame = fx_measured_df[fx_measured_df["source_code"] == src]
            if frame.empty:
                continue
            src_rates = list(zip(frame["as_of_date"], frame["value"]))
            src_freq = infer_frequency(src_rates)
            if not src_freq or not lookback_days:
                continue
            src_vol = annualised_volatility(
                src_rates, window=window_for_period(src_rates, lookback_days),
                frequency=src_freq)
            if src_vol is not None:
                per_source[src] = (src_vol, score_volatility(src_vol, bands))

        # The provisional value the composite is still scored from.
        fx_vol_df = run_query(
            """
            SELECT classification, valid_from FROM fx_convertibility_regimes
            WHERE country_code = ? AND valid_from <= CURRENT_DATE
              AND (valid_to IS NULL OR valid_to >= CURRENT_DATE)
            ORDER BY created_at DESC LIMIT 1;
            """,
            (selected_country_code,)
        )
        wb_class = (str(fx_vol_df["classification"].values[0])
                    if not fx_vol_df.empty else None)

        # Oxford's forward-looking ratings. THREE SCALES, THREE DIRECTIONS:
        #   FX risk EPRE  1-10, 1 = LOWEST risk
        #   Trade credit  0-7,  7 = LOWEST risk
        #   this register 1-5,  5 = LOWEST risk
        oxford_risk_df = run_query(
            """
            SELECT sim.indicator_code, qo.value, qo.as_of_date, qo.is_forecast,
                   qo.frequency
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON qo.source_indicator_mapping_id = sim.id
            WHERE sim.indicator_code IN ('FX_RISK_EPRE', 'TRADE_CREDIT_RISK')
              AND qo.country_code = ?
            ORDER BY qo.as_of_date ASC;
            """,
            (selected_country_code,)
        )

        # ---- 1. SCORE FIRST ----------------------------------------------
        # The currency score [decision 2026-09-17]: the rounded-down average of
        # three measures, read from the shared calculation so this section and
        # the composite can never disagree.
        _cc = (_or_inputs or {}).get("components", {})
        _d36 = _cc.get("depreciation_36m") or {}
        _vol = _cc.get("volatility") or {}
        _sc = lambda v: f"{v:.0f}" if v is not None else "\N{EM DASH}"
        _score_strip([
            {"title": "Currency score (1\N{EN DASH}5)",
             "value": _sc(_cc.get("currency")),
             "sub": ((f"{DEPRECIATION_WINDOW_MONTHS}-month {_sc(dep_score)} \N{MIDDLE DOT} "
                      f"{_dep36_months()}-month {_sc(_d36.get('score'))} \N{MIDDLE DOT} "
                      + ("average, rounded down" if _d36.get("score") is not None and dep_score is not None
                         else "one measure alone - the other cannot be measured")
                      + " \N{MIDDLE DOT} half of external & currency")
                     if _cc.get("currency") is not None else
                     "not computable \N{EM DASH} neither depreciation can be measured"),
             "tone": "score" if _cc.get("currency") is not None else "input"},
            _trend_marker_card(_or_inputs, "currency"),
        ])
        # The score sits alone; the evidence for it follows.
        _score_strip([
            ({"title": f"Worst {DEPRECIATION_WINDOW_MONTHS}-month depreciation \N{MIDDLE DOT} scores {_sc(dep_score)}",
              "value": f"{dep['value']:.1f}%",
              "sub": ((f"{_month_label(dep['start_month'])} \N{RIGHTWARDS ARROW} "
                       f"{_month_label(dep['end_month'])} \N{MIDDLE DOT} {used}, month-end")
                      if dep["value"] > 0 else
                      f"the currency did not lose value in any window \N{MIDDLE DOT} {used}"),
              "tone": "neutral"} if dep else None),
            {"title": f"Cumulative {_dep36_months()}-month depreciation \N{MIDDLE DOT} scores {_sc(_d36.get('score'))}",
             "value": f"{_d36['value']:.1f}%" if _d36.get("value") is not None else "\N{EM DASH}",
             "sub": (f"{_month_label(_d36['start_month'])} \N{RIGHTWARDS ARROW} "
                     f"{_month_label(_d36['end_month'])} \N{MIDDLE DOT} {used}, month-end"
                     if _d36.get("value") is not None else
                     (f"the currency was redenominated in "
                      f"{_month_label(_d36['unit_change']['to_month'])} \N{EM DASH} rates before "
                      f"that are a different unit and are not measured against"
                      if _d36.get("unit_change") else
                      "no rate far enough back \N{EM DASH} the series is too short")),
             "tone": "neutral" if _d36.get("value") is not None else "input"},
            {"title": f"Annualised volatility, {window_label}",
             "value": f"{volatility:.1f}%" if volatility is not None else "\N{EM DASH}",
             "sub": (f"to {_period_of(rates[-1][0])} \N{MIDDLE DOT} {used} \N{MIDDLE DOT} shown, not scored"
                     if rates else "no exchange-rate series"),
             "tone": "neutral"},
            ({"title": "IMF monthly official rate",
              "value": f"{dep_imf['value']:.1f}%",
              "sub": (f"worst {DEPRECIATION_WINDOW_MONTHS}-month, to {_month_label(dep_imf['anchor_month'])} "
                      f"\N{MIDDLE DOT} cross-check, not scored"),
              "tone": "neutral"} if dep_imf else None),
            {"title": f"Annualised volatility, {_window_label(CONTEXT_VOL_DAYS)}",
             "value": f"{vol_context:.1f}%" if vol_context is not None else "\N{EM DASH}",
             "sub": "same series and method \N{MIDDLE DOT} context only, not scored",
             "tone": "neutral"},
            # The workbook classification card was removed on 2026-09-14:
            # those classifications are being revised, and showing one beside
            # a measured figure invited reading it as current.
        ])

        # ---- 1b. Rolling depreciation, with her band lines ---------------
        # Every measurable window ending in the last two lookbacks, so the
        # scored year sits in context; windows older than the scored lookback
        # are drawn faded. Band lines come from the seeded table.
        if dep_ends and dep_months:
            _chart_windows = rolling_depreciations(
                dep_ends, window_months=DEPRECIATION_WINDOW_MONTHS,
                lookback_months=dep_months * 2)
            if _chart_windows:
                # Solid = a window the score is drawn from; faded = earlier
                # context. Taken from the same function the score uses, so the
                # chart cannot shade a different year than the one scored.
                _scored_ends = {w["end_month"] for w in rolling_depreciations(
                    dep_ends, window_months=DEPRECIATION_WINDOW_MONTHS,
                    lookback_months=dep_months)}
                fig_dep = go.Figure()
                fig_dep.add_trace(go.Bar(
                    x=[_month_label(w["end_month"]) for w in _chart_windows],
                    y=[round(w["value"], 2) for w in _chart_windows],
                    marker_opacity=[1.0 if w["end_month"] in _scored_ends else 0.35
                                    for w in _chart_windows],
                    name=f"{DEPRECIATION_WINDOW_MONTHS}-month depreciation",
                    hovertemplate="%{x}: %{y:.1f}%<extra></extra>",
                ))
                for _edge in sorted({b["lower_bound"] for b in dep_bands
                                     if b.get("lower_bound") is not None
                                     and not pd.isna(b["lower_bound"])}):
                    fig_dep.add_hline(y=float(_edge), line_dash="dot", line_width=1,
                                      annotation_text=f"{float(_edge):g}%",
                                      annotation_position="top left")
                fig_dep.update_layout(
                    title=(f"Rolling {DEPRECIATION_WINDOW_MONTHS}-month depreciation, "
                           f"% of value lost"),
                    xaxis_title=None, yaxis_title=None, showlegend=False,
                    template=PLOTLY_TEMPLATE, height=CHART_HEIGHT, margin=CHART_MARGIN)
                st.plotly_chart(fig_dep, width="stretch")

        # ---- 2. Exchange rate beside the per-source figures ---------------
        labels = {"FRANKFURTER": "Frankfurter \N{EM DASH} daily (primary)",
                  "IMF_ER": "IMF \N{EM DASH} monthly (fallback)"}

        # A PEG is a different object from a float, and the page has to say so
        # [user, 2026-09-27: Djibouti and Eritrea "the IMF source is a straight
        # line and Frankfurter is very volatile ... is there a mistake in the
        # extraction?"]. There is not. Frankfurter serves a USD pair by dividing
        # two euro legs - verified live, EUR/DJF 206.62 / EUR/USD 1.1635 =
        # 177.586, served as USD/DJF 177.59 - and the legs are not snapped at
        # the same instant, so the quotient carries a wobble the parity does
        # not. Annualised it reads as several percent of risk on a rate that
        # did not move, and on an auto-scaled axis it fills the whole plot.
        _series_by_source = {
            src: [(row.as_of_date, float(row.value))
                  for row in frame.itertuples() if row.value is not None]
            for src, frame in (fx_measured_df.groupby("source_code")
                               if not fx_measured_df.empty else [])}
        _spreads = {src: total_range_pct(points)
                    for src, points in _series_by_source.items()}
        _pegged = bool(_series_by_source) and all(
            looks_pegged(points) for points in _series_by_source.values())

        c_chart, c_side = st.columns([3, 2])
        with c_chart:
            if len(fx_rates_df) > 1:
                fig_fx = go.Figure()
                for src, label in (("FRANKFURTER", labels["FRANKFURTER"]),
                                   ("IMF_ER", labels["IMF_ER"])):
                    # One plain trace per source, Plotly's own hover label.
                    # MEASURED rows only - a future-dated spot rate is bad data
                    # and stays visible on the Data Ingestion Audit page.
                    frame = fx_measured_df[fx_measured_df["source_code"] == src]
                    if not frame.empty:
                        fig_fx.add_trace(go.Scatter(
                            x=pd.to_datetime(frame["as_of_date"]),
                            y=frame["value"].astype(float),
                            mode="lines", name=label,
                        ))
                fig_fx.update_layout(
                    title="Exchange rate, local currency per USD",
                    xaxis_title=None, yaxis_title=None,
                    template=PLOTLY_TEMPLATE,
                    height=CHART_HEIGHT,
                    legend=LEGEND_BELOW,
                    margin=CHART_MARGIN,
                )
                if _pegged:
                    # Widen the axis to the peg tolerance so a parity reads as
                    # the flat line it is. Auto-scale is right for a currency
                    # that moves and actively misleading for one that does not.
                    _mid = (sum(v for pts in _series_by_source.values() for _, v in pts)
                            / sum(len(pts) for pts in _series_by_source.values()))
                    _pad = _mid * PEG_RANGE_PCT / 100
                    fig_fx.update_yaxes(range=[_mid - _pad, _mid + _pad])
                st.plotly_chart(fig_fx, width="stretch")
            else:
                st.caption("No exchange-rate series for this market.")
        with c_side:
            # Each source's own span, measured rows only, so a stale feed
            # shows as an interval rather than a figure that looks wrong.
            src_span = _coverage({src: fx_measured_df[
                fx_measured_df["source_code"] == src] for src in per_source})
            if per_source:
                st.markdown(f"**Volatility by source** \N{EM DASH} {window_label} window, "
                            f"context only")
                for src, (v, sc) in sorted(per_source.items()):
                    st.metric(labels.get(src, src), f"{v:.1f}%",
                              help=f"Volatility computed on this source's own series, "
                                   f"over its own most recent {window_label}.")
                    span_txt = ""
                    if src in src_span:
                        first, last, n = src_span[src]
                        span_txt = (f" \N{MIDDLE DOT} covers {_period_of(first)} "
                                    f"\N{RIGHTWARDS ARROW} {_period_of(last)}")
                    # Per-source cross-check, never scored.
                    st.caption("not scored" + span_txt)
            if len(per_source) == 1 and next(iter(per_source)) != "FRANKFURTER":
                st.caption("Only one source carries this currency, so there is "
                           "nothing to cross-check against here.")
            if _pegged:
                # Everything in this note is measured from the series on screen:
                # which source is flat, how wide the other one's band is, and
                # around what level. Nothing about it is typed.
                _flat = [src for src, spread in _spreads.items()
                         if spread is not None and spread < 0.05]
                _widest = max(((src, spread) for src, spread in _spreads.items()
                               if spread is not None), key=lambda p: p[1],
                              default=(None, None))
                _levels = [value for points in _series_by_source.values()
                           for _, value in points]
                # "Did not move", not "is pegged": a flat series is an
                # observation, while an exchange-rate regime is a claim about
                # policy - Somalia's quote is flat because the economy is
                # dollarised, not because anyone announced a parity.
                _note = ["**This rate did not move over the window \N{EM DASH} the "
                         "volatility above is arithmetic, not movement.**"]
                if _flat:
                    _note.append(
                        "The "
                        + " and ".join(labels.get(src, src).split(" \N{EM DASH} ")[0]
                                       for src in _flat)
                        + " series is the official rate and does not change across "
                          "the window.")
                if _widest[0] and _widest[1] and _widest[1] >= 0.05:
                    _note.append(
                        f"{labels.get(_widest[0], _widest[0]).split(' ')[0]} spans "
                        f"{_widest[1]:.1f}% end to end around "
                        f"{sum(_levels) / len(_levels):,.2f} per USD. It quotes this "
                        "currency as a euro cross \N{EM DASH} the USD pair is one euro "
                        "leg divided by another \N{EM DASH} and the two legs are not "
                        "quoted at the same moment, so the quotient moves where the "
                        "parity does not.")
                st.warning(" ".join(_note))

        # ---- 3. Are the two figures comparable? (visible) -----------------
        if len(per_source) > 1:
            vals = [v for v, _ in per_source.values()]
            scores = {sc for _, sc in per_source.values()}
            # Everything below is DERIVED, re-read from the data every run:
            # which source is fresher, by how much, what window they share,
            # and how closely they agree over it.
            src_frames = {src: fx_measured_df[fx_measured_df["source_code"] == src]
                          for src in per_source}
            coverage = _coverage(src_frames)
            shared = _shared_window(coverage)
            agreement = _measured_agreement(src_frames, shared)

            lag_days = None
            if len(coverage) == 2:
                try:
                    ends = sorted(datetime.date.fromisoformat(c[1])
                                  for c in coverage.values())
                    lag_days = (ends[1] - ends[0]).days
                except ValueError:
                    lag_days = None

            # The overlap MEASUREMENT only; each branch draws its own
            # conclusion, because "it is the period" cannot be said in a
            # branch that has just established the periods match.
            quotes_agree = None
            if agreement is not None:
                mean_gap, worst_gap, n_shared = agreement
                quotes_agree = mean_gap <= QUOTE_AGREEMENT_PCT
                agreement_sentence = (
                    f"Over the **{n_shared} dates they both cover**, the two "
                    f"exchange-rate series differ by **{mean_gap:.2f}% on average** "
                    f"(worst {worst_gap:.2f}%) \N{EM DASH} "
                    + ("effectively the same rate."
                       if quotes_agree else
                       "**so they disagree about the rate itself**, not only about "
                       "which period they cover.")
                )
            else:
                agreement_sentence = (
                    "**They share no dates at all**, so whether they agree cannot be "
                    "checked from what the register holds \N{EM DASH} and the difference "
                    "between the two figures above cannot be attributed to either the "
                    "period or the sources."
                )

            # A different SCORE is what reaches a committee paper, so it is
            # named on its own rather than buried in the percentages.
            score_sentence = ""
            if len(scores) > 1 and None not in scores:
                score_sentence = (
                    f"\n\n**They also land on different scores** "
                    f"({', '.join(f'{sc:.0f}' for sc in sorted(scores, reverse=True))}"
                    f" on the 1\N{EN DASH}5 scale). Only the score from the fresher series "
                    f"is shown at the top of this section; the other is not a competing "
                    f"reading of the same period."
                )

            if lag_days is not None and lag_days > COMPARABILITY_LAG_DAYS:
                fresh = max(coverage, key=lambda k: coverage[k][1])
                stale = min(coverage, key=lambda k: coverage[k][1])
                gap_pp = max(vals) - min(vals)
                st.warning(
                    f"**Different periods \N{EM DASH} these two figures are not "
                    f"comparable.**\n\n"
                    f"\N{BULLET} {labels.get(fresh, fresh).split(' \N{EM DASH}')[0]}: "
                    f"{_period_of(coverage[fresh][0])} \N{RIGHTWARDS ARROW} "
                    f"{_period_of(coverage[fresh][1])}\n"
                    f"\N{BULLET} {labels.get(stale, stale).split(' \N{EM DASH}')[0]}: "
                    f"{_period_of(coverage[stale][0])} \N{RIGHTWARDS ARROW} "
                    f"{_period_of(coverage[stale][1])} \N{EM DASH} ending "
                    f"**{lag_days} days earlier**\n\n"
                    f"Each figure is the volatility of its OWN most recent "
                    f"{window_label}, so they describe different stretches of time. "
                    f"The **{gap_pp:.1f} pp** difference between them is therefore "
                    f"**probably the period, not a disagreement between the "
                    f"sources**.\n\n"
                    f"**{labels.get(FX_SOURCE_PRIORITY[0], FX_SOURCE_PRIORITY[0]).split(' ')[0]} "
                    f"is the primary source for this indicator** and is what the "
                    f"headline above uses; the other is carried as a fallback and a "
                    f"cross-check, never as a competing answer.{score_sentence}"
                )
                # The overlap evidence, one click away: the verdict above is
                # what decides how the figures are read; this is its proof.
                with st.expander("The evidence \N{EM DASH} do the two feeds agree where "
                                 "they overlap?", expanded=False):
                    st.markdown(
                        agreement_sentence
                        + (" That supports the reading above: where these feeds can be "
                           "compared they agree, so the difference comes from the window."
                           if quotes_agree else
                           " **That weakens the reading above** \N{EM DASH} if the feeds "
                           "also conflict on shared dates, the period is not the whole story."
                           if quotes_agree is False else ""))
            else:
                st.info(
                    f"**Same period \N{EM DASH} these two are comparable.** Both series end "
                    f"within {lag_days} days of each other, so the two figures "
                    f"describe the same stretch of time. They differ by "
                    f"**{max(vals) - min(vals):.2f} pp** and "
                    + ("agree on the score." if len(scores) == 1
                       else "**disagree on the score** \N{EM DASH} which cannot be blamed on "
                            "the period here, so it is worth resolving before either "
                            "is relied on.")
                    + (f"\n\n{agreement_sentence}" if agreement_sentence else "")
                    + (
                        # Same window, same rates, different answer: what is
                        # left is how often each feed is sampled.
                        " So the difference is neither the period nor the rates: it is "
                        "**how often each source publishes**. Frankfurter quotes daily "
                        "and the IMF month-end, and a monthly series cannot see "
                        "movement that happens and reverses within a month. Daily "
                        "sampling is the more complete measure, which is why "
                        "Frankfurter is primary."
                        if quotes_agree else ""
                      )
                    + "\n\n**Frankfurter is the primary source** for this indicator; "
                      "the IMF is a fallback and a cross-check."
                )

        # ---- 4. Oxford's ratings: chart beside its two figures -------------
        if not oxford_risk_df.empty:
            st.markdown("**Oxford risk ratings** \N{EM DASH} forward-looking judgment, "
                        "not measurement")
            measured = oxford_risk_df[oxford_risk_df["is_forecast"] == 0]
            o_chart, o_side = st.columns([3, 2])
            with o_chart:
                if len(oxford_risk_df) > 2:
                    fig_ox = go.Figure()
                    names = {"FX_RISK_EPRE": "Exchange rate risk (1\N{EN DASH}10, lower is better)",
                             "TRADE_CREDIT_RISK": "Trade credit risk (0\N{EN DASH}7, higher is better)"}
                    # Projections kept and dashed, not filtered out.
                    for code, frame in oxford_risk_df.groupby("indicator_code"):
                        _add_measured_and_forecast(fig_ox, frame, names.get(code, code))
                    fig_ox.update_layout(
                        title="Oxford risk ratings over time",
                        xaxis_title=None, yaxis_title=None,
                        template=PLOTLY_TEMPLATE,
                        height=CHART_HEIGHT,
                        legend=LEGEND_BELOW,
                        margin=CHART_MARGIN,
                    )
                    st.plotly_chart(fig_ox, width="stretch")
                    _note = _actuals_note(oxford_risk_df, names)
                    if _note:
                        st.caption(_note)
            with o_side:
                for code, label, scale_note in (
                        ("FX_RISK_EPRE", "Exchange rate risk (Oxford EPRE)",
                         "1\N{EN DASH}10, **1 = lowest risk** \N{EM DASH} opposite to this register"),
                        ("TRADE_CREDIT_RISK", "Trade credit risk (Coface)",
                         "0\N{EN DASH}7, **7 = lowest risk** \N{EM DASH} corporate, not sovereign"),
                ):
                    rows = measured[measured["indicator_code"] == code]
                    if rows.empty:
                        st.metric(label, "\N{EM DASH}")
                        st.caption("not published for this market")
                    else:
                        latest = rows.iloc[-1]
                        st.metric(label, f"{float(latest['value']):.1f}")
                        st.caption(f"as of {_period_of(latest['as_of_date'])} "
                                   f"\N{MIDDLE DOT} {scale_note}")

        # ---- 5. Detail, folded -------------------------------------------
        with st.expander("How to read this section", expanded=False):
            notes = []
            if rates:
                notes.append(
                    f"**The currency score** is the average of two scores, rounded down: the "
                    f"worst rolling {DEPRECIATION_WINDOW_MONTHS}-month depreciation over the last "
                    f"{dep_months} complete months, which catches a shock, and the cumulative "
                    f"{_dep36_months()}-month depreciation, which catches a slow crawl \N{EM DASH} both on "
                    f"the one {used} series. Where one cannot be measured the other stands alone. It is "
                    f"half of the external & currency dimension; reserve cover is the other half.")
                notes.append(
                    f"**Volatility** is measured on the same "
                    f"series over the last {window_label} ({(vol_freq or chr(8212)).lower()}"
                    + (f", {per_year:.0f} observations a year" if per_year else "")
                    + f"), with the {_window_label(CONTEXT_VOL_DAYS)} figure beside it.")
            notes.append(
                "**Depreciation and volatility answer different questions.** Depreciation "
                "measures how much value a currency lost; volatility measures how hard it "
                "swings. A currency that falls sharply and recovers within the window can "
                "show little depreciation and high volatility \N{EM DASH} which is why "
                "volatility stays on the page as context. It is not part of the score.")
            if (fx_rates_df["source_code"] == "FRANKFURTER").any() if not fx_rates_df.empty else False:
                notes.append(
                    "**Two independent compilations**, so agreement between them is "
                    "evidence rather than an echo. Frankfurter v2 draws on 86 central "
                    "banks and carries every currency in this register DAILY, which "
                    "is what makes the volatility measure possible at all \N{EM DASH} the "
                    "IMF's series is month-end, and a monthly series can only support "
                    "the \u221a12 approximation. Click a legend entry to hide a source, "
                    "double-click to isolate it.")
            if not oxford_risk_df.empty:
                notes.append(
                    "**Oxford's two ratings share one chart** because both happen to span "
                    "a similar range, NOT because they are comparable \N{EM DASH} they run "
                    "in opposite directions. A falling exchange-rate line means less "
                    "risk; a falling trade-credit line means more. Projections are dashed.")
            st.markdown("\n\n".join(notes))

        with st.expander("How the depreciation is calculated", expanded=False):
            st.markdown("**What each depreciation score means** \N{EM DASH} worst "
                        f"{DEPRECIATION_WINDOW_MONTHS}-month window\n\n"
                        + _band_table_markdown(dep_bands, "%"))
            st.markdown(f"**Cumulative {_dep36_months()}-month depreciation** \N{EM DASH} the latest "
                        f"complete month-end rate against the month-end {_dep36_months()} months "
                        f"earlier, same series\n\n"
                        + _band_table_markdown(_bands_for("FX_DEPRECIATION_36M"), "%"))
            st.markdown(
                f"The Operating Reference scores the **worst rolling "
                f"{DEPRECIATION_WINDOW_MONTHS}-month depreciation against the US dollar in the "
                f"last {dep_months} months**.\n\n"
                f"1. Take ONE source's exchange rate, local currency per USD \N{EM DASH} "
                f"Frankfurter where it has the series, else the IMF monthly official rate. Never "
                f"spliced.\n"
                f"2. Keep the **month-end** rate for each complete month. The current month is "
                f"left out until it ends, and no monthly average is used: an average smooths away "
                f"the moves this measures.\n"
                f"3. For every {DEPRECIATION_WINDOW_MONTHS}-month window, the share of its value "
                f"the currency lost: 1 \N{MINUS SIGN} rate at the start \N{DIVISION SIGN} rate at "
                f"the end. A dollar going from 100 to 125 local units is a 20% loss.\n"
                f"4. The score is the worst window ending in the last {dep_months} complete "
                f"months. A window whose start or end month has no rate is skipped, never "
                f"bridged \N{EM DASH} a gap in a source is not a move in a currency.\n\n"
                f"Appreciation reads negative and scores 5. Currency-union members share one "
                f"exchange rate, so every member of a union carries the same figure.")

        with st.expander("How the volatility is calculated", expanded=False):
            st.markdown("**What each score means**\n\n"
                        + _band_table_markdown(bands, "%"))
            st.markdown(
                "Annualised standard deviation of the exchange rate's **log returns** "
                f"over the methodology's window \N{EM DASH} currently **{window_label}**, "
                "read from seed data.\n\n"
                "1. Take ONE source's series, local currency per US dollar \N{EM DASH} "
                "Frankfurter where it has enough data, else the IMF. Never spliced.\n"
                "2. Compute log returns between consecutive observations. Returns that "
                "span a GAP in the series are dropped \u2014 a return across a four-month "
                "hole covers four months of movement while counting as one period, "
                "which inflates the deviation.\n"
                "3. Take the standard deviation of the window.\n"
                "4. Annualise by \u221a(observations per year), **counted from the series "
                "itself**, not from a table. Central banks do not share a publication "
                "calendar: Kenya, Egypt, Rwanda and Tanzania publish every calendar "
                "day (~365/yr), the CFA franc, Tunisia and Morocco on trading days "
                "(~260). Both are \"daily\", and annualising a calendar-day series by "
                "\u221a252 understates it by about 17%.\n\n"
                "It measures **instability, not drift**. A currency that falls 30% and "
                "recovers has moved enormously and drifted nowhere; comparing this "
                "year's average to last year's would call that stable.\n\n"
                # The bands themselves are in the table at the top of this
                # panel, read from seed data. Typing them again here is how
                # the two come to disagree.
                f"The bands are listed above, from seed data rather than code. "
                f"Volatility is shown as context and is not scored. Its bands were "
                f"calibrated on a one-year window; whether they suit the {window_label} "
                f"window is a question for the methodology review."
            )

        with st.expander("About the Oxford risk ratings", expanded=False):
            st.markdown(
                "**Exchange rate risk rating, EPRE (1\u201310, 1 = lowest risk)** \u2014 "
                "Oxford's glossary: *\"The exchange rate risk rating looks at whether "
                "there could be a significant movement in the exchange rate.\"* "
                "Forward-looking judgment, unlike the measured volatility above.\n\n"
                "**Trade credit risk rating (0\u20137, 7 = lowest risk)** \u2014 Oxford's "
                "glossary: *\"The trade credit risk measures the risk of default by "
                "private sector creditors and is based on the risk rating provided by "
                "Coface. They base their assessment on the 'average level of "
                "short-term non-payment risk associated with companies in a particular "
                "country. It reflects the extent to which a country's economic, "
                "financial, and political outlook influences financial commitments of "
                "local companies.' The scale of TRADR is more difficult to interpret "
                "since Coface provides a ranking from A1 to D that we translate to a "
                "scale from 0 to 7 (where 7 is the lowest risk).\"*\n\n"
                "Note this is CORPORATE default risk, not sovereign \u2014 a different "
                "question from the sovereign rating, and not a substitute for it.\n\n"
                "**Three scales, three directions.** FX risk and sovereign EPRE run "
                "1\u201310 with 1 best; trade credit runs 0\u20137 with 7 best; this register "
                "runs 1\u20135 with 5 best. None is comparable to another without "
                "converting."
            )
    with tab_gov:
        # The six WGI dimensions [2026-12-12]. Three score (WGI_SCORED, read from
        # the scoring module so this page cannot disagree with it); three are
        # shown only. Each carries the World Bank's own 90% interval and source
        # count, and a year-on-year change is called significant only when the
        # two intervals do not overlap - backend/governance.py.
        _gconn = get_db_connection()
        try:
            _wgi_all_rows = wgi_rows(_gconn, selected_country_code)
        finally:
            _gconn.close()
        _wgi = wgi_dimensions(_wgi_all_rows)
        _wgi_bands = _bands_for("WGI_GOVERNANCE_SCORE")
        _sig_text = {"improved": "a significant improvement",
                     "declined": "a significant decline",
                     "within margin": "within the margin of error"}

        def _wgi_card(d):
            _band = score_from_bands(d["score"], _wgi_bands)
            _bits = []
            if _band is not None:
                # "would score" where it does not: a band beside a dimension that
                # is not in the composite must not read as if it counted.
                _bits.append(("scores " if d["code"] in WGI_SCORED else "would score ")
                             + f"{_band:.0f}")
            _bits.append(str(d["year"]))
            if d["lb"] is not None and d["ub"] is not None:
                _bits.append(f"90% range {d['lb']:.0f}\N{EN DASH}{d['ub']:.0f}")
            if d["sources"] is not None:
                _bits.append(f"{d['sources']} sources")
            if d["change"] is not None:
                _bits.append(f"{d['change']:+.1f} since {d['previous']['year']}, "
                             f"{_sig_text.get(d['significance'], 'not compared')}")
            return {"title": d["name"] + " (WGI)", "value": f"{d['score']:.1f} / 100",
                    "sub": " \N{MIDDLE DOT} ".join(_bits),
                    "tone": "score" if d["code"] in WGI_SCORED else "neutral"}

        # ---- 1. SCORE FIRST ----------------------------------------------
        _score_strip([_dimension_cards(_or_inputs)[3] if _or_inputs is not None else
                      {"title": "L \N{MIDDLE DOT} Regulatory", "value": "\N{EM DASH}",
                       "sub": "no data", "tone": "input"}])

        if not _wgi:
            st.caption("Governance indicators: not available for this country yet.")
        else:
            _scored = [d for d in _wgi if d["code"] in WGI_SCORED]
            _shown = [d for d in _wgi if d["code"] not in WGI_SCORED]
            if _scored:
                st.caption("**Scored** \N{EM DASH} "
                           + "; ".join(f"{d['name']}: {WGI_SCORED[d['code']]}" for d in _scored))
                _score_strip([_wgi_card(d) for d in _scored])
            if _shown:
                st.caption("**Shown, not scored** \N{EM DASH} the other World Bank "
                           "dimensions. Adding any of them to the composite would move "
                           "every market's score, so that is a methodology decision.")
                _score_strip([_wgi_card(d) for d in _shown])

            # ---- 2. THE MARGIN OF ERROR, IN ONE TABLE --------------------
            _gov_df = pd.DataFrame([{
                "Dimension": d["name"],
                "Year": d["year"],
                "Score (0-100)": round(d["score"], 1),
                "90% range, low": None if d["lb"] is None else round(d["lb"], 1),
                "90% range, high": None if d["ub"] is None else round(d["ub"], 1),
                "Sources": d["sources"],
                "Band score (1-5)": score_from_bands(d["score"], _wgi_bands),
                "Change vs previous year": (None if d["change"] is None
                                            else round(d["change"], 1)),
                "Change is": _sig_text.get(d["significance"], ""),
                "Role": WGI_SCORED.get(d["code"], "shown, not scored"),
            } for d in _wgi])
            st.dataframe(_gov_df, width="stretch", hide_index=True)
            _download_table(_gov_df, f"{selected_country_code}_governance_wgi",
                            "dl_governance", sheet_name="WGI")

            # ---- 3. HISTORY ----------------------------------------------
            # Dimension scores only: the interval and source-count series are
            # detail, never lines of their own.
            _hist = pd.DataFrame(_wgi_all_rows)
            _hist = _hist[(_hist["category"] != "WGI detail")
                          & _hist["code"].str.endswith("_WGI")]
            if not _hist.empty:
                fig_wgi = go.Figure()
                for d in _wgi:
                    group = _hist[_hist["code"] == d["code"]]
                    fig_wgi.add_trace(go.Scatter(
                        x=pd.to_datetime(group["as_of_date"]).dt.year,
                        y=group["value"].astype(float),
                        mode="lines+markers",
                        name=d["name"] + ("" if d["code"] in WGI_SCORED else " (not scored)"),
                        line=dict(dash="solid" if d["code"] in WGI_SCORED else "dot"),
                    ))
                fig_wgi.update_layout(
                    title="WGI governance scores over time (0\N{EN DASH}100)",
                    xaxis_title=None, yaxis_title=None,
                    yaxis=dict(range=[0, 100]),
                    template=PLOTLY_TEMPLATE,
                    height=CHART_HEIGHT,
                    legend=LEGEND_BELOW,
                    margin=CHART_MARGIN,
                )
                st.plotly_chart(fig_wgi, width="stretch")

        with st.expander("How to read this section", expanded=False):
            st.markdown(
                "**The score** is the regulatory dimension: the regulatory quality and rule of law "
                "scores averaged and rounded down. Political stability is the other half "
                "of the sovereign dimension, beside the sovereign rating. The other World "
                "Bank dimensions are shown for context and do not move any score.\n\n"
                "**The 90% range** is the World Bank's own margin of error: the true score "
                "lies inside it with 90% confidence. **Sources** is how many data sources the "
                "estimate rests on \N{EM DASH} fewer sources, wider range, weaker evidence.\n\n"
                "**A change is significant** only when this year's range sits entirely above "
                "(improvement) or entirely below (decline) last year's, which is the World "
                "Bank's own test. A move inside overlapping ranges is reported as within the "
                "margin of error, however large it looks.")

        with st.expander("About these indicators", expanded=False):
            st.markdown(
                "**What each governance score means** \N{EM DASH} one table, applied to the "
                "World Bank's absolute 0\N{EN DASH}100 score of every dimension that scores\n\n"
                + _band_table_markdown(_wgi_bands))
            st.markdown(
                "**Worldwide Governance Indicators** (World Bank). Six dimensions in three "
                "groups, absolute 0\N{EN DASH}100 scale, higher is better. Definitions as "
                "the World Bank's methodology paper gives them:\n\n"
                "*How governments are selected, monitored and replaced*\n"
                "• **Voice and Accountability** \N{EM DASH} citizens' ability to take part "
                "in selecting their government, electoral integrity, access to information, "
                "oversight bodies and the media.\n"
                "• **Political Stability** \N{EM DASH} the likelihood of instability, or of "
                "authority being challenged or changed by violent, coercive or unconstitutional "
                "means.\n\n"
                "*The government's capacity to make and carry out sound policy*\n"
                "• **Government Effectiveness** \N{EM DASH} the quality of public services "
                "and the civil service, of policy-making and its implementation, and the "
                "credibility of the government's commitment to it.\n"
                "• **Regulatory Quality** \N{EM DASH} the government's ability to design and "
                "implement policies and regulations that promote private-sector development.\n\n"
                "*Respect for the institutions that govern economic and social life*\n"
                "• **Rule of Law** \N{EM DASH} whether agents respect and follow the rules: "
                "contract enforcement, property rights, the police, courts, crime and violence.\n"
                "• **Control of Corruption** \N{EM DASH} the use of public power for private "
                "gain, petty and grand, and capture of the state by elites and private "
                "interests.")
            st.markdown(
                "**About the absolute score.** Since its 2025 revision the World Bank places "
                "every country on a fixed 0\N{EN DASH}100 scale, anchored between two "
                "constructed benchmark countries \N{EM DASH} the best and worst possible \N{EM DASH} "
                "so a score can be compared across countries and years. It is NOT a "
                "percentile: the percentile ranks were retired in that revision. History has "
                "been recalculated on the new method, so earlier years are comparable.\n\n"
                "**The World Bank reports the six separately and does not combine them** into "
                "one index: many of its sources feed more than one dimension, so an average "
                "partly counts the same evidence twice. Worth keeping in mind before adding "
                "more of them to a composite.")

    # ---- Expropriation: flag AND events, one section ----------------------
    # One subject: the events are the evidence, the flag is the assertion
    # derived from them, and reading either without the other misleads.
    with tab_exp:
        # Operating Reference rule 5: precedents "within 25 years" - the window
        # is seed data, read once here and used by every figure below.
        _exp_years = _expropriation_window_years()
        _conn = get_db_connection()
        try:
            suggested_flag = compute_suggested_flag(
                _conn, selected_country_code, datetime.date.today(),
                window_years=_exp_years)
            _precedent_count = count_precedents(
                _conn, selected_country_code, datetime.date.today(),
                window_years=_exp_years)
        finally:
            _conn.close()

        current_flag_df = run_query(
            """
            SELECT flag, notes, as_of_date
            FROM v_latest_expropriation_flags WHERE country_code = ?;
            """,
            (selected_country_code,)
        )
        events_df = run_query(
            """
            SELECT event_date, instrument, sector, source_citation, reasons,
                   compensation_status, target, arbitration_status, arbitration_outcome
            FROM expropriation_events
            WHERE country_code = ? AND voided_at IS NULL
            ORDER BY event_date DESC;
            """,
            (selected_country_code,)
        )
        asserted = (bool(current_flag_df["flag"].values[0])
                    if not current_flag_df.empty else None)

        # ---- 1. THE FLAG FIRST -------------------------------------------
        _score_strip([
            {"title": "Register asserts",
             "value": ("Yes" if asserted else "No") if asserted is not None else "\N{EM DASH}",
             "sub": ((f"as of {current_flag_df['as_of_date'].values[0]} \N{MIDDLE DOT} "
                      + ("NOT VALID, no recorded precedent"
                         if flag_validity(asserted, _precedent_count) == "NOT_VALID_NO_PRECEDENT"
                         else "officer-confirmed"))
                     if asserted is not None else "no flag confirmed yet"),
             # Red when set: the one flag on the profile that should grab
             # attention first.
             "tone": "input" if asserted else ("ok" if asserted is False else "neutral")},
            {"title": "Computed suggestion",
             "value": "Yes" if suggested_flag else "No",
             "sub": (f"from recorded precedents, last {_exp_years} years "
                     f"\N{MIDDLE DOT} a suggestion only"),
             "tone": "neutral"},
            {"title": "Precedents in the window",
             "value": str(_precedent_count),
             "sub": (f"last {_exp_years} years \N{MIDDLE DOT} {len(events_df)} logged in all"),
             "tone": "neutral"},
        ])
        if flag_validity(asserted, _precedent_count) == "NOT_VALID_NO_PRECEDENT":
            st.error(
                f"**This flag is not valid.** The register asserts Y, but no precedent is "
                f"recorded in the last {_exp_years} years. Under the Operating Reference a flag "
                f"with no recorded precedent does not stand: it stays on the record and does "
                f"not cap the composite until one is logged below, with its event, sector, "
                f"source and date.")
        if asserted is not None:
            if (asserted != suggested_flag
                    and flag_validity(asserted, _precedent_count) != "NOT_VALID_NO_PRECEDENT"):
                st.warning(
                    f"**The confirmed flag differs from the logged events.** "
                    f"Register says {'Yes' if asserted else 'No'}, the events suggest "
                    f"{'Yes' if suggested_flag else 'No'}. That is legitimate \N{EM DASH} an "
                    "officer may know something the event log does not \N{EM DASH} and "
                    "saving a flag that disagrees asks for the reason, which is kept "
                    "with it in Old Edits."
                )
            # The stored note is no longer printed here: it carried the
            # workbook transcription text. It remains on the record and in
            # the Change Log.

        # The events ARE the evidence for the flag above, so they are on the
        # page rather than behind a collapsed panel.
        st.markdown(f"**Logged events ({len(events_df)})**")
        if events_df.empty:
            st.caption("No events logged for this country yet.")
        else:
            _events_view = events_df.rename(columns={
                "event_date": "Date", "instrument": "Event", "sector": "Sector",
                "source_citation": "Source", "reasons": "Reasons",
                "compensation_status": "Compensation", "target": "Target",
                "arbitration_status": "Arbitration",
                "arbitration_outcome": "Arbitration outcome"})
            # Event, sector, source and date are what the Operating Reference
            # requires of a precedent, so they always show. Columns kept from
            # the old nine-field form show only where a row carries one.
            _cols = ["Date", "Event", "Sector", "Source", "Reasons", "Compensation"]
            for _extra in ("Target", "Arbitration", "Arbitration outcome"):
                if _events_view[_extra].notna().any():
                    _cols.append(_extra)
            st.dataframe(_events_view[_cols].fillna(""), width="stretch",
                         hide_index=True)
            _download_table(_events_view[_cols].fillna(""),
                            f"{selected_country_code}_expropriation_events",
                            "dl_events", sheet_name="Events")

        # ONE form group, not two tabs: the flag and the event that justifies
        # it are the same decision, and a tab meant answering half of it out
        # of sight of the other half.
        st.markdown("---")
        c_flag, c_event = st.columns(2)

        with c_flag:
            st.markdown("**Confirm the flag**")
            # Deliberately NOT st.form: a form submits before it re-renders,
            # so a reason box that appears only on disagreement could never
            # appear in time. Plain widgets rerun on each change, which is
            # what makes the box show the moment the answer contradicts the
            # logged events.
            flag_choice = st.radio(
                f"Expropriation in the last {_exp_years} years?", ["No", "Yes"],
                # Opens on what the register asserts today - it used to open
                # on "No" whatever was recorded, so a save made for the date
                # alone would quietly clear an active flag.
                index=1 if asserted else 0,
                horizontal=True, key=f"exprop_flag_choice_{selected_country_code}")
            flag_as_of = st.date_input("As-of date", datetime.date.today(),
                                       key=f"exprop_flag_date_{selected_country_code}")
            _diverges = (flag_choice == "Yes") != suggested_flag
            flag_notes = ""
            if _diverges:
                # The one case the register cannot explain by itself: the
                # events say one thing and the officer says another. Asked
                # for here, and nowhere else [instruction 2026-09-14].
                flag_notes = st.text_area(
                    "Reason (required)",
                    placeholder=(f"The logged events suggest "
                                 f"{'Yes' if suggested_flag else 'No'}. "
                                 f"Why does the register say "
                                 f"{flag_choice}?"),
                    key=f"exprop_flag_notes_{selected_country_code}")
            if st.button("Save flag", key=f"exprop_save_flag_{selected_country_code}"):
                if _diverges and not flag_notes.strip():
                    st.error("A reason is required when the flag differs from "
                             "the logged events.")
                else:
                    run_command(
                        """
                        INSERT INTO expropriation_flags
                          (country_code, flag, notes, as_of_date, created_by)
                        VALUES (?, ?, ?, ?, ?);
                        """,
                        (selected_country_code, flag_choice == "Yes",
                         flag_notes.strip() or None, flag_as_of, ANALYST_ID),
                    )
                    st.success(f"Flag saved ({flag_choice}) as of {flag_as_of}.")
                    st.rerun()

        with c_event:
            st.markdown("**Add a precedent**")
            with st.form("expropriation_event_form"):
                instrument = st.text_input(
                    "Event",
                    placeholder="e.g. oil pipeline seized from XYZ Energy")
                # Operating Reference rule 5: "Record the event, year, sector
                # and source." Required - a flag rests on its precedent, and an
                # untraceable precedent cannot carry it. Free text rather than
                # an invented sector list.
                sector = st.text_input("Sector", placeholder="e.g. Mining")
                source_citation = st.text_input(
                    "Source",
                    placeholder="e.g. UNCTAD Investment Dispute Settlement Navigator, case name")
                reasons = st.text_input(
                    "Reasons (optional)",
                    placeholder="e.g. licence revoked over alleged tax arrears")
                # NOT STATED is first and is the default: a source that records a
                # taking very often says nothing about compensation, and picking
                # NONE to fill the box would assert something the source does not.
                compensation_status = st.selectbox(
                    "Compensation status",
                    ["NOT STATED", "NONE", "PARTIAL", "FULL", "DISPUTED"])
                # The flag asks about a window of years, which no event can
                # answer without a date. Defaults to today.
                event_date = st.date_input("Date", datetime.date.today())
                if st.form_submit_button("Log precedent"):
                    _missing = [label for label, value in (
                        ("event", instrument), ("sector", sector),
                        ("source", source_citation)) if not value.strip()]
                    if _missing:
                        st.error("Required: " + ", ".join(_missing) + ".")
                    else:
                        run_command(
                            """
                            INSERT INTO expropriation_events
                              (country_code, event_date, instrument, sector,
                               source_citation, reasons, compensation_status,
                               created_by)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                            """,
                            (selected_country_code, event_date, instrument.strip(),
                             sector.strip(), source_citation.strip(),
                             reasons.strip() or None, compensation_status, ANALYST_ID),
                        )
                        st.success(f"Event logged for {event_date}.")
                        st.rerun()

    # ---- Convertibility & transfer (dimension K) ---------------------------
    #
    # Operating Reference v1.0: "the one judgement score". No free source exists
    # - the evidence is IMF Article IV staff reports and the Group's own
    # remittance record - so it is entered by an analyst on the document's
    # written rubric. Recorded as two judgements and one fact; K is DERIVED
    # (backend/scoring/convertibility.py): the weaker judgement, capped where
    # entry registration is required. Starts empty for every market
    # [decision 2026-09-17]; the old workbook transfer score is not carried in.
    with tab_rep:
        # The whole repatriation methodology, on the market it scores
        # [user, 2026-09-27]. Dimension K has been the assessment's Risk Score
        # since 2026-09-17, but only the score was imported: the three question
        # scores, what each was decided on and the sources behind them stayed in
        # a workbook nobody opens beside the register. An analyst asked to
        # revise a score could not see what she was revising.
        #
        # Four things, in the order the work happens: what the score is, what it
        # rests on, a prompt to go and check it, and the form to revise it.
        _conn = get_db_connection()
        try:
            _assessment = repatriation_assessment(_conn, selected_country_code)
            _questions = repatriation_questions(_conn, selected_country_code)
            _sources = repatriation_sources(_conn, selected_country_code)
        finally:
            _conn.close()

        _raw_bands = _bands_for("REPATRIATION_RAW_TOTAL")

        # A later analyst entry supersedes the workbook, on as-of date like
        # every other value in the register.
        _q_entries = run_query(
            """
            SELECT indicator_code, value, as_of_date, justification
            FROM v_latest_analyst_assessments
            WHERE country_code = ?
              AND indicator_code IN ('REPATRIATION_Q1', 'REPATRIATION_Q2',
                                     'REPATRIATION_Q3')
            ORDER BY as_of_date DESC;
            """,
            (selected_country_code,))
        _entered = {}
        for _row in _q_entries.itertuples():
            _entered.setdefault(_row.indicator_code, _row)
        _entered_date = max((r.as_of_date for r in _entered.values()), default=None)
        _from_analyst = bool(_entered) and (
            _assessment is None or str(_entered_date) >= str(_assessment["as_of_date"]))

        def _current_answer(key):
            """This market's current Q1/Q2/Q3: the analyst's if newer, else the
            workbook's."""
            if _from_analyst:
                row = _entered.get(f"REPATRIATION_{key.upper()}")
                if row is not None:
                    return row.value
            return (_assessment or {}).get(key)

        _current = {key: _current_answer(key) for key, _label, _ask in REPATRIATION_QUESTIONS}
        _result = repatriation_assess(_current["q1"], _current["q2"], _current["q3"],
                                      _raw_bands)

        # ---- 1. SCORE FIRST ----------------------------------------------
        _k_used = _dimension_cards(_or_inputs)[2] if _or_inputs is not None else None
        _assessment_card = {
            "title": "Repatriation assessment",
            "value": (f"{_result['score']:.0f} / 5" if _result["score"] is not None
                      else "\N{EM DASH}"),
            "sub": ((f"raw total {_result['total']:g} of 6"
                     + (" \N{MIDDLE DOT} FLOOR, a question is unanswered"
                        if _result["floor"] else "")
                     + " \N{MIDDLE DOT} "
                     + ("analyst entry, " + str(_entered_date) if _from_analyst
                        else f"workbook, {(_assessment or {}).get('as_of_date', '')}"))
                    if _assessment or _from_analyst else "not assessed"),
            "tone": "input" if _result["floor"] else "neutral"}
        _score_strip([c for c in (_k_used, _assessment_card) if c])

        if _assessment is None and not _from_analyst:
            st.info(
                "No repatriation assessment is held for this market. The workbook is "
                "imported by `python -m backend.imports.repatriation_detail`; until then "
                "the three questions can be answered directly below.")
        if _result["floor"]:
            st.warning(
                "**Floor, not a finding.** A question could not be answered from reliable "
                "sources, so the raw total is the lowest it could be and the score the best "
                "case consistent with the evidence. Thin evidence is not low risk.")

        # ---- 2. WHAT THE SCORE RESTS ON ----------------------------------
        _answers_df = pd.DataFrame([
            {"Question": label,
             "Score": ("n/c" if repatriation_parse(_current[key]) is None
                       else f"{repatriation_parse(_current[key])}"),
             "What it means": REPATRIATION_ANSWERS[key].get(
                 repatriation_parse(_current[key]), "not confirmed"),
             "Assessment": next(
                 (str(q["assessment"]) for q in _questions
                  if q["question"].lower().startswith(key)
                  or key.upper() in str(q["question"]).upper()), ""),
             "Scope": next(
                 (q["scope"] for q in _questions
                  if q["question"].lower().startswith(key)
                  or key.upper() in str(q["question"]).upper()), "")}
            for key, label, ask in REPATRIATION_QUESTIONS])
        # Scope earns its column only where a judgement was written for
        # something other than this market - otherwise it repeats the country
        # name three times and pushes the assessment off the screen.
        if set(_answers_df["Scope"]) <= {_country_name, ""}:
            _answers_df = _answers_df.drop(columns=["Scope"])
        st.markdown("**The three questions**")
        _download_table(_answers_df, f"repatriation_{selected_country_code}",
                        f"dl_repat_q_{selected_country_code}",
                        sheet_name="Assessment",
                        label="Download this assessment as Excel")
        st.dataframe(_answers_df, width="stretch", hide_index=True,
                     column_config={
                         "Assessment": st.column_config.TextColumn(width="large"),
                         "What it means": st.column_config.TextColumn(width="medium")})
        st.caption(
            "Lower is better on all three: the assessment counts concerns rather than "
            "measuring a strength. "
            + " · ".join(f"**{label}** {ask}"
                                     for _k, label, ask in REPATRIATION_QUESTIONS))

        # Rows the market shares with its bloc or its neighbours, where the
        # assessment wrote one judgement covering several markets.
        _shared = [q for q in _questions if q["is_bloc"]]
        if _shared:
            with st.expander(f"Inherited assessment rows ({len(_shared)})", expanded=False):
                st.dataframe(pd.DataFrame([
                    {"Scope": q["scope"], "Question": q["question"],
                     "Score": q["score"], "Assessment": q["assessment"]}
                    for q in _shared]), width="stretch", hide_index=True)
                st.caption(
                    "The assessment is bloc-aware: a member of a currency union inherits "
                    "its bloc's baseline unless its own row says otherwise, and some "
                    "judgements were written once for several markets at a time.")

        if _assessment:
            _facts = [("Bloc", _assessment["bloc"]),
                      ("Risk label", _assessment["risk_label"]),
                      ("Direction", _assessment["trend"]),
                      ("Evidence vintage", _assessment["evidence_vintage"]),
                      ("IMF Article IV report", _assessment["imf_report"]),
                      ("IMF exchange-system finding", _assessment["imf_finding"]),
                      ("Override bar (Article VIII restriction)", _assessment["override_bar"]),
                      ("Override applied", _assessment["override_applied"]),
                      ("Bloc deviation", _assessment["bloc_deviation"]),
                      ("Sector concentration", _assessment["sector_flag"]),
                      ("Revision 2 change", _assessment["revision_change"])]
            _facts = [(k, v) for k, v in _facts if v]
            with st.expander("What the assessment records about this market", expanded=False):
                st.markdown("\n".join(f"- **{k}** \N{EM DASH} {v}" for k, v in _facts))
                if _assessment["basis"]:
                    st.markdown(f"**Basis (verbatim):** {_assessment['basis']}")

        # ---- 3. SOURCES, AND THE PROMPT TO RE-CHECK THEM -----------------
        if _sources:
            # Each citation beside its latest link check [2026-12-12] -
            # backend/source_verification.py. Nothing here changes a citation
            # or an answer; it says whether the source still opens and still
            # mentions what is cited.
            _vconn = get_db_connection()
            try:
                _checks = latest_source_checks(_vconn)
            finally:
                _vconn.close()
            _rows_src = []
            for s in _sources:
                _ck = _checks.get(((s["url"] or "").strip(), s["supports"] or ""))
                _rows_src.append({
                    "What it supports": s["supports"], "Source": s["source"],
                    "Date": s["source_date"], "URL": s["url"],
                    "Link": (SOURCE_LINK_LABELS.get(_ck["link_status"], _ck["link_status"])
                             if _ck else "not checked yet"),
                    "Page mentions": (source_content_label(_ck["content_status"],
                                                           _ck["terms"], _ck["terms_found"])
                                      if _ck else ""),
                    "Checked": (str(_ck["checked_at"])[:10] if _ck else ""),
                    "Archived copy": (_ck["archive_url"] if _ck and has_value(_ck["archive_url"])
                                      else None),
                    "Note": (_ck["note"] if _ck and has_value(_ck["note"]) else ""),
                    "Scope": s["scope"]})
            _src_df = pd.DataFrame(_rows_src)
            _gone = [r for r in _rows_src if r["Link"] in (
                SOURCE_LINK_LABELS["MISSING"], SOURCE_LINK_LABELS["UNREACHABLE"])]
            if _gone:
                st.warning(
                    f"**{len(_gone)} of the {len(_rows_src)} sources behind this assessment "
                    "no longer open:** "
                    + "; ".join(f"{r['Source']} ({r['What it supports']})" for r in _gone)
                    + ". Where the Wayback Machine holds a copy, it is linked in the sources "
                    "table below. The assessment and its score are unchanged \N{EM DASH} "
                    "whether they still stand is your judgement.")
            with st.expander(f"Sources behind this assessment ({len(_sources)})",
                             expanded=bool(_gone)):
                _download_table(_src_df, f"repatriation_sources_{selected_country_code}",
                                f"dl_repat_src_{selected_country_code}",
                                sheet_name="Sources")
                st.dataframe(_src_df, width="stretch", hide_index=True,
                             column_config={"URL": st.column_config.LinkColumn(),
                                            "Archived copy": st.column_config.LinkColumn()})
                st.caption(
                    "**Link** is what the address did at the last check. **Page mentions** "
                    "is whether the page contains the figures, decree numbers and acronyms "
                    "the citation quotes \N{EM DASH} it shows the page mentions them, not "
                    "that they support the score. Sites that refuse automated checks, or "
                    "whose robots.txt does not permit them, are marked for a manual look. "
                    "The check runs from **Data Ingestion Audit**.")

        with st.expander("Check this market for changes \N{EM DASH} prompt to copy",
                         expanded=False):
            st.markdown(
                "Paste this into a new conversation with your AI research assistant, together "
                "with the assessment "
                "table above (the Excel download). It names **only the sources this "
                "market's own assessment cites**, so the answer comes back on the same "
                "evidence base rather than a new one.")
            st.code(_repatriation_prompt_text(_country_name, _assessment, _current,
                                              _result, _sources), language=None)

        # ---- 4. REVISE IT -------------------------------------------------
        st.markdown("**Revise the assessment**")
        _edit_key = f"repat_edit_{selected_country_code}"
        if st.session_state.get(_edit_key):
            with st.form(f"repat_form_{selected_country_code}"):
                st.caption(
                    "Opens on what the register holds now, so an amendment is an "
                    "amendment. The score follows from the answers through the "
                    "assessment's own band table - it is never typed.")
                _new = {}
                for key, label, ask in REPATRIATION_QUESTIONS:
                    _now = repatriation_parse(_current[key])
                    _choices = [None, 0, 1, 2]
                    _new[key] = st.radio(
                        label, _choices,
                        index=_choices.index(_now) if _now in _choices else 0,
                        format_func=lambda v, _k=key: (
                            "n/c \N{EM DASH} not confirmed from reliable sources"
                            if v is None else REPATRIATION_ANSWERS[_k][v]),
                        key=f"repat_{key}_{selected_country_code}",
                        help=ask)
                _preview = repatriation_assess(_new["q1"], _new["q2"], _new["q3"],
                                               _raw_bands)
                st.markdown(
                    f"Raw total **{_preview['total']:g}** \N{RIGHTWARDS ARROW} score "
                    f"**{_preview['score']:.0f} / 5**"
                    + (" (floor \N{EM DASH} a question is unanswered)"
                       if _preview["floor"] else ""))
                _repat_date = st.date_input("As-of date", datetime.date.today(),
                                            key=f"repat_date_{selected_country_code}")
                _repat_why = st.text_area(
                    "What changed, and on what evidence (required)",
                    value=str((_assessment or {}).get("basis") or ""),
                    height=140,
                    key=f"repat_why_{selected_country_code}",
                    help="Opens on the current basis so it can be amended rather than "
                         "retyped. Name the source and its date.")
                _c1, _c2 = st.columns([1, 1])
                _save = _c1.form_submit_button("Save revision", type="primary")
                _cancel = _c2.form_submit_button("Cancel")
                if _cancel:
                    st.session_state[_edit_key] = False
                    st.rerun()
                if _save:
                    if not _repat_why.strip():
                        st.error("The evidence is what makes the revision auditable.")
                    else:
                        _insert = ("INSERT INTO analyst_assessments (country_code, "
                                   "indicator_code, as_of_date, value, justification, "
                                   "analyst_id) VALUES (?, ?, ?, ?, ?, ?);")
                        _day = _repat_date.isoformat()
                        _why = _repat_why.strip()
                        _statements = [
                            (_insert, (selected_country_code, f"REPATRIATION_{key.upper()}",
                                       _day,
                                       "n/c" if _new[key] is None else str(_new[key]),
                                       _why, ANALYST_ID))
                            for key, _l, _a in REPATRIATION_QUESTIONS]
                        # The score the composite reads, derived from the answers
                        # through the seeded band table - never entered.
                        _statements.append(
                            (_insert, (selected_country_code, "REPATRIATION_RISK_SCORE",
                                       _day, f"{_preview['score']:.0f}",
                                       (f"Q1 {_new['q1']}, Q2 {_new['q2']}, Q3 {_new['q3']}; "
                                        f"raw total {_preview['total']:g} -> score "
                                        f"{_preview['score']:.0f}. {_why}"), ANALYST_ID)))
                        run_commands(_statements)
                        st.session_state[_edit_key] = False
                        st.toast(f"Saved: convertibility & transfer = "
                                 f"{_preview['score']:.0f} as of {_day}.")
                        st.rerun()
        else:
            if st.button("\N{PENCIL} Edit", key=f"repat_edit_btn_{selected_country_code}"):
                st.session_state[_edit_key] = True
                st.rerun()
            st.caption(
                "Edit opens the form on the current answers and the current basis. Every "
                "revision is an entry in Old Edits and can be undone there.")

        # The rubric entry that used to sit here is gone [user, 2026-09-28]:
        # dimension K is the repatriation assessment's score, and a second form
        # offering a different instrument invited two answers to one question.
        # CONVERTIBILITY_JUDGEMENT / TRANSFER_JUDGEMENT rows already recorded
        # stay in the database and on the Change Log; nothing was deleted.
        with st.expander("How this score is produced", expanded=False):
            # The band table is rendered from the seed, so this explanation
            # cannot disagree with the conversion the form just performed.
            _raw_rows = seeded_band_rows(_raw_bands, "")
            _band_table = ""
            if _raw_rows:
                _band_table = ("| Raw total | Score |\n|---|---|\n"
                               + "\n".join(f"| {text} | **{score}** |"
                                           for score, text in _raw_rows))
            st.markdown(
                "**Three questions, one score.** Each is answered 0, 1 or 2 where **lower "
                "is better** \N{EM DASH} the assessment counts concerns rather than "
                "measuring a strength \N{EM DASH} and the total converts through the "
                "assessment's own band table.\n\n"
                + _band_table)
            st.markdown("\n\n".join(
                f"**{label}** \N{EM DASH} {ask}"
                for _k, label, ask in REPATRIATION_QUESTIONS))
            st.markdown(
                "**\"n/c\" is not a zero.** Where practice cannot be confirmed the question "
                "is left unanswered, the total is a floor, and the score is the best case "
                "consistent with the evidence.\n\n"
                "**Evidence** is the exchange-arrangements section of the market's most "
                "recent IMF Article IV staff report, its own monetary authority, and "
                "corroborating sources \N{EM DASH} all listed above with their dates. Every "
                "revision is an entry in Old Edits and can be undone there.")

    # ---- Edit any indicator ----------------------------------------------
    #
    # One place listing every indicator the register holds for this country
    # with its CURRENT effective value, and a form to change it or fill a
    # gap.
    #
    # An edit NEVER touches an observation. It writes an analyst_overrides
    # row carrying the value it replaced, so the source data underneath
    # stays exactly what the source published, and the change is reversible
    # from the Change Log.
    #
    # RECENCY WINS, by instruction: a later source value supersedes an
    # earlier override. That is why the form dates an edit today by default
    # — an edit dated today outranks anything published so far, while an
    # edit dated in the past corrects that period only.



    # The composite over time. Kept below the section tabs, by instruction -
    # it is about the SCORE rather than any one indicator, so it does not
    # belong inside a section, and it only means anything where a composite
    # exists at all.
    if has_composite:
            with st.expander("\N{CHART WITH UPWARDS TREND} Historical Risk Trend",
                             expanded=False):
                # ONE history, not two [user, 2026-09-28]. This chart used to
                # plot only the dates the engine happened to store a composite
                # on - two points, a day apart - while the quarterly history sat
                # in a second chart under the header. They are the same series
                # seen twice, so they are one chart now:
                #
                #   * every QUARTER the register holds, closed quarters
                #     recomputed from the data as it stood at their end, and
                #   * every RECALCULATION in between, at the date it was run.
                #
                # The quarter closes are marked, because those are the points
                # the trend is read from - the last calculation inside a quarter
                # is the one that becomes its history.
                _conn = get_db_connection()
                try:
                    _quarter_rows = _rows_for_history(_conn, selected_methodology,
                                                      selected_country_code)
                finally:
                    _conn.close()
                _runs_df = run_query(
                    """
                    SELECT as_of_date, overall_score
                    FROM composite_scores
                    WHERE country_code = ? AND methodology_version = ?
                    ORDER BY as_of_date ASC;
                    """,
                    (selected_country_code, selected_methodology))

                _points = {}
                for _row in _quarter_rows:
                    if _row["composite"] is not None:
                        _points[_row["quarter_end"]] = {
                            "value": _row["composite"], "label": _row["quarter"],
                            "quarter_close": True}
                for _row in _runs_df.itertuples():
                    if _row.overall_score is None:
                        continue
                    _points.setdefault(str(_row.as_of_date),
                                       {"value": _row.overall_score, "label": None,
                                        "quarter_close": False})
                _series = sorted(_points.items())

                if _series:
                    _x = pd.to_datetime([d for d, _ in _series])
                    _y = [p["value"] for _, p in _series]
                    _closes = [(d, p) for d, p in _series if p["quarter_close"]]
                    fig_trend = go.Figure()
                    fig_trend.add_trace(go.Scatter(
                        x=_x, y=_y, mode="lines+markers", name="Composite",
                        line=dict(color="#5858cf", width=3), marker=dict(size=7),
                        hovertemplate="%{x|%d %b %Y}: %{y:.1f}<extra></extra>"))
                    if _closes:
                        fig_trend.add_trace(go.Scatter(
                            x=pd.to_datetime([d for d, _ in _closes]),
                            y=[p["value"] for _, p in _closes],
                            mode="markers+text", name="Quarter close",
                            text=[p["label"] for _, p in _closes],
                            textposition="top center",
                            marker=dict(size=13, symbol="diamond",
                                        color="rgba(0,0,0,0)",
                                        line=dict(color="#5858cf", width=2)),
                            hovertemplate="%{text}: %{y:.1f}<extra></extra>"))
                    fig_trend.update_layout(
                        title="Risk level over time",
                        xaxis_title=None, yaxis_title="Composite (1\N{EN DASH}5)",
                        yaxis=dict(range=[0.8, 5.4]),
                        template=PLOTLY_TEMPLATE, height=CHART_HEIGHT,
                        legend=LEGEND_BELOW, margin=CHART_MARGIN)
                    st.plotly_chart(fig_trend, width="stretch")
                    st.caption(
                        f"{len(_closes)} quarter close(s) and {len(_series) - len(_closes)} "
                        f"other recalculation(s). A diamond is the figure that stands as that "
                        f"quarter's history; the points between are recalculations made inside "
                        f"a quarter, each superseded by the next until the quarter closed. "
                        + _carried_note_for(_quarter_rows))
                else:
                    st.info(
                        "No score history yet for this market \N{EM DASH} it has had no "
                        "composite to record. The register builds a quarter's figure from "
                        "the data as it stood at that quarter's end, so history appears as "
                        "soon as the four dimensions do.")



# ----------------- PAGE: HISTORY -----------------
#
# What the register knew, quarter by quarter [user, 2026-09-27]. The scores
# page answers "what is this market now"; this one answers "what did we score
# it last quarter, and off what data" - which is the question a committee asks
# when a number has moved.
#
# A quarter is added by being calculated: the current quarter's row is rewritten
# by whatever calculation runs last inside it, and the moment the calendar turns
# it closes and a new one begins. Nothing here is dated in code.

elif page == "Signals":
    st.title("🚦 Signals")
    # [user, 2026-12-12] Every market, graded. After a refresh the analyst sees
    # every deterioration and every improvement in the register, Critical
    # first, and filters down to a market from there - not one market at a time.
    # Grading: backend/severity.py; thresholds: seed (methodology_parameters,
    # signal_rules). Computed fresh on every load, never stored, so a signal
    # disappears by itself when the next observation makes it untrue.
    _sig_defs = run_query("SELECT code, name FROM indicator_definitions;")
    _sig_names = dict(zip(_sig_defs["code"], _sig_defs["name"]))
    _sig_sources = run_query("SELECT code, name FROM data_sources;")
    _sig_source_names = dict(zip(_sig_sources["code"], _sig_sources["name"]))
    _name_of = dict(zip(countries_df["iso_code"], countries_df["name"]))
    _TIER_LABEL = {SEV_CRITICAL: "Critical", SEV_MATERIAL: "Material", SEV_MINOR: "Minor"}
    _TIER_ICON = {SEV_CRITICAL: "\N{LARGE RED SQUARE}", SEV_MATERIAL: "\N{LARGE ORANGE SQUARE}",
                  SEV_MINOR: "\N{WHITE LARGE SQUARE}"}

    _sconn = get_db_connection()
    try:
        _stamps = snapshot_stamps(_sconn, selected_methodology)
        _sev_params = severity_params(_sconn, selected_methodology)
        _notches = rating_notch_map(_sconn)
        # Closed quarters only, newest first: the running quarter's row is the
        # latest calculation itself.
        _quarters = sorted((q for q in stored_quarters(_sconn, selected_methodology)
                            if q != recent_quarters(datetime.date.today(), 1)[0]["key"]),
                           reverse=True)
        _sig_rules = signal_rules(_sconn)
    finally:
        _sconn.close()

    # ---- Filters, shared by both lists -----------------------------------
    _f1, _f2, _f3 = st.columns([3, 2, 2])
    _markets = _f1.multiselect(
        "Markets", options=list(countries_df["iso_code"]), format_func=_country_label,
        placeholder="All markets", key="sig_markets")
    _tiers = _f2.multiselect(
        "Tiers", options=[SEV_CRITICAL, SEV_MATERIAL, SEV_MINOR],
        default=[SEV_CRITICAL, SEV_MATERIAL], format_func=lambda t: _TIER_LABEL[t],
        key="sig_tiers")
    _direction = _f3.radio("Direction", ["Both", "Deteriorations", "Improvements"],
                           horizontal=True, key="sig_direction")

    def _keep(iso, tier, worse):
        # `iso` is a tuple for a currency-union row: kept when any member is.
        members = iso if isinstance(iso, tuple) else (iso,)
        return ((not _markets or any(m in _markets for m in members))
                and (tier in _tiers)
                and (_direction == "Both"
                     or (_direction == "Deteriorations" and worse)
                     or (_direction == "Improvements" and not worse)))

    # ---- 1. SINCE THE LAST REFRESH -----------------------------------------
    st.subheader("Since the last refresh \N{EM DASH} what the scores did")
    _modes = ["The previous refresh"] + [f"End of {q[:4]} Q{q[-1]}" for q in _quarters]
    _mode = st.selectbox("Compare the latest calculation with", _modes, key="sig_compare")
    _changes, _compare_note = [], ""
    if not _stamps:
        st.info("No calculation has been recorded yet. Run **Refresh all sources and "
                "recalculate** on Data Ingestion Audit.")
    else:
        _rconn = get_db_connection()
        try:
            _after = read_snapshot(_rconn, selected_methodology, _stamps[0])
            if _mode == "The previous refresh":
                if len(_stamps) < 2:
                    _before = None
                    st.info(
                        f"**One calculation recorded so far** ({_stamps[0][:16].replace('T', ' ')} "
                        "UTC). This list fills in after the next refresh; meanwhile, compare "
                        "with the end of a quarter above.")
                else:
                    _before = read_snapshot(_rconn, selected_methodology, _stamps[1])
                    _before_day = _stamps[1][:10]
                    _compare_note = (f"{_stamps[1][:16].replace('T', ' ')} \N{RIGHTWARDS ARROW} "
                                     f"{_stamps[0][:16].replace('T', ' ')} UTC")
            else:
                _q = _quarters[_modes.index(_mode) - 1]
                _before = read_quarter_as_snapshot(_rconn, selected_methodology, _q)
                _qe = _rconn.execute(
                    "SELECT MAX(quarter_end) FROM quarterly_scores WHERE quarter = ?;",
                    (_q,)).fetchone()
                _before_day = str(_qe[0])[:10] if _qe and _qe[0] else _stamps[0][:10]
                _compare_note = (f"end of {_q[:4]} Q{_q[-1]} \N{RIGHTWARDS ARROW} latest "
                                 f"calculation ({_stamps[0][:16].replace('T', ' ')} UTC). A "
                                 "stored quarter carries no appetite tier, so tier changes "
                                 "are not judged against it.")
            # What each agency ACTUALLY did between the two dates - ratings are
            # graded on these, never on the selection switching agency.
            _actions = (rating_actions_between(_rconn, _before_day, _stamps[0][:10])
                        if _before is not None else {})
        finally:
            _rconn.close()
        _method_effects = []
        if _before is not None:
            _rsconn = get_db_connection()
            try:
                _before, _method_effects = restate_snapshots(
                    _rsconn, selected_methodology, _before, _after)
            finally:
                _rsconn.close()
            _changes = compare_snapshots(_before, _after, _sev_params, _notches,
                                         actions=_actions)

    def _fmt_input(v):
        """2.2517553536096413 -> 2.25; 3.0 -> 3; text and missing as they are."""
        if v is None or not has_value(v):
            return "none"
        if isinstance(v, (int, float)):
            return f"{v:.0f}" if float(v).is_integer() else f"{v:.2f}"
        return str(v)

    if _changes:
        _counts = severity_summary(_changes)
        _score_strip([
            {"title": "Critical", "value": str(_counts[SEV_CRITICAL]),
             "sub": "escalate now", "tone": "input"},
            {"title": "Material", "value": str(_counts[SEV_MATERIAL]),
             "sub": "review this cycle", "tone": "review"},
            {"title": "Minor", "value": str(_counts[SEV_MINOR]),
             "sub": "inputs moved, no score changed", "tone": "neutral"},
        ])
        st.caption(_compare_note)
        _data = [c for c in _changes if c["attribution"] == "data"
                 and _keep(c["iso"], c["severity"], c["direction"] == "deterioration")]
        if not _data:
            st.success("No market matches these filters.")
        else:
            _chg_df = pd.DataFrame([{
                "": ("\N{LARGE RED CIRCLE}" if c["direction"] == "deterioration"
                     else "\N{LARGE GREEN CIRCLE}" if c["direction"] == "improvement"
                     else "\N{WHITE CIRCLE}"),
                "Tier": f"{_TIER_ICON[c['severity']]} {_TIER_LABEL[c['severity']]}",
                "Market": _name_of.get(c["iso"], c["iso"]),
                "Composite": ("" if c["composite_before"] is None and c["composite_after"] is None
                              else f"{c['composite_before']} \N{RIGHTWARDS ARROW} "
                                   f"{c['composite_after']}"),
                "Band": (f"{c['band_before']} \N{RIGHTWARDS ARROW} {c['band_after']}"
                         if c["band_before"] != c["band_after"] else (c["band_after"] or "")),
                "Why this tier": "; ".join(c["reasons"]),
                "Inputs that moved": "; ".join(
                    f"{i['label']}: {_fmt_input(i['before'])} \N{RIGHTWARDS ARROW} "
                    f"{_fmt_input(i['after'])}"
                    for i in c["inputs"]),
            } for c in _data])
            st.dataframe(_chg_df, width="stretch", hide_index=True,
                         column_config={"": st.column_config.TextColumn(width="small"),
                                        "Why this tier": st.column_config.TextColumn(width="large"),
                                        "Inputs that moved": st.column_config.TextColumn(width="large")})
            _download_table(_chg_df, "signals_score_changes", "dl_sig_changes",
                            sheet_name="Score changes")
        if _method_effects:
            st.info(
                f"**{len(_method_effects)} market(s) changed scoring configuration** between "
                "the two calculations. Above, each is graded on its earlier data RE-SCORED "
                "under its new configuration \N{EM DASH} what happened in the country. "
                "What the configuration change alone moved:")
            st.dataframe(pd.DataFrame([{
                "Market": _name_of.get(m["iso"], m["iso"]),
                "Configuration": f"{m['configuration_before']} \N{RIGHTWARDS ARROW} "
                                 f"{m['configuration_after']}",
                "Composite, same data": f"{m['composite_before']} \N{RIGHTWARDS ARROW} "
                                        f"{m['restated']}",
                "Band, same data": f"{m['band_before']} \N{RIGHTWARDS ARROW} {m['band_restated']}"}
                for m in _method_effects]), width="stretch", hide_index=True)
        _method = [c for c in _changes if c["attribution"] == "configuration"]
        if _method:
            st.warning(
                f"**{len(_method)} market(s) moved because the scoring configuration changed**, "
                "not because anything happened in the country. They are kept apart from the "
                "alerts above: a reweighting is a method effect.")
            st.dataframe(pd.DataFrame([{
                "Market": _name_of.get(c["iso"], c["iso"]),
                "Composite": f"{c['composite_before']} \N{RIGHTWARDS ARROW} {c['composite_after']}",
                "Band": f"{c['band_before']} \N{RIGHTWARDS ARROW} {c['band_after']}"}
                for c in _method]), width="stretch", hide_index=True)
    elif _stamps and _before is not None:
        st.success("No score or scored input changed between the two calculations.")

    # ---- 2. INDICATOR ALERTS, EVERY MARKET ----------------------------------
    st.subheader("Indicator alerts \N{EM DASH} what the data did")
    _all_sig = _signals_all()
    # Pooled reserves move together: two or more members of one reserve pool
    # (BCEAO, BEAC) raising a reserve-cover alert are ONE union row.
    _pool_df = run_query("SELECT iso_code, reserves_pool FROM countries;")
    _pool_of = {i: p for i, p in zip(_pool_df["iso_code"], _pool_df["reserves_pool"])
                if has_value(p)}
    _flat = group_pooled_alerts(
        [(iso, s) for iso, sigs in _all_sig.items() for s in sigs], _pool_of,
        {code: r.get("concept") for code, r in _sig_rules.items()})
    _UNION = {"BCEAO": "WAEMU (BCEAO)", "BEAC": "CEMAC (BEAC)"}

    def _market_label(key):
        if isinstance(key, tuple):
            pool = _pool_of.get(key[0])
            return (f"{_UNION.get(pool, pool)} \N{MIDDLE DOT} "
                    + ", ".join(sorted(_name_of.get(i, i) for i in key)))
        return _name_of.get(key, key)
    _sig_counts_all = {t: sum(1 for _, s in _flat if s.get("severity") == t)
                       for t in (SEV_CRITICAL, SEV_MATERIAL, SEV_MINOR)}
    st.caption(
        f"Across the register: **{_sig_counts_all[SEV_CRITICAL]}** Critical, "
        f"**{_sig_counts_all[SEV_MATERIAL]}** Material, **{_sig_counts_all[SEV_MINOR]}** "
        "Minor. Each indicator is compared with its own value one window earlier "
        "(**What raises an alert**, below).")
    _shown = sorted(((iso, s) for iso, s in _flat
                     if _keep(iso, s.get("severity"), s["verdict"] == "RED")),
                    key=lambda t: ({SEV_CRITICAL: 0, SEV_MATERIAL: 1}.get(t[1].get("severity"), 2),
                                   t[1]["verdict"] != "RED", _market_label(t[0])))
    if not _shown:
        st.success("No indicator alert matches these filters.")
    else:
        _sig_df = pd.DataFrame([{
            "": "\N{LARGE RED CIRCLE}" if s["verdict"] == "RED" else "\N{LARGE GREEN CIRCLE}",
            "Tier": (f"{_TIER_ICON.get(s.get('severity'), '')} "
                     f"{_TIER_LABEL.get(s.get('severity'), '')}"),
            "Market": _market_label(iso),
            "Indicator": s["name"],
            "What moved": ("; ".join(f"{_name_of.get(m, m)} {h}"
                                     for m, h, _t in s.get("member_moves") or [])
                           or s["headline"]),
            "Why this tier": "; ".join(s.get("severity_reasons") or []),
            # Other sources of the same concept, folded into this row
            # (signal_rules.concept) - the scored figure leads.
            "Also seen in": "; ".join(
                f"{_sig_source_names.get(a.get('source'), a.get('source') or '')}: "
                f"{a.get('headline') or ''}" for a in (s.get("also") or [])),
            "Role": "Scored" if s.get("role") == "scored" else "Context",
            "Source": _sig_source_names.get(s.get("source"), s.get("source") or ""),
            "New": "Yes" if s.get("new") else ""}
            for iso, s in _shown])
        st.dataframe(_sig_df, width="stretch", hide_index=True,
                     column_config={"": st.column_config.TextColumn(width="small"),
                                    "What moved": st.column_config.TextColumn(width="large"),
                                    "Why this tier": st.column_config.TextColumn(width="large")})
        _download_table(_sig_df, "signals_indicators", "dl_sig_indicators",
                        sheet_name="Indicator alerts",
                        label="Download these alerts as Excel")
        st.caption(
            "Red is a deterioration, green an improvement \N{EM DASH} which is which is the "
            "indicator's own business. **New** marks a value that reached the register in the "
            f"last {SIGNAL_NEW_DAYS} days.")

    # ---- 3. HOW ALERTS ARE GRADED ------------------------------------------
    with st.expander("How alerts are graded \N{EM DASH} Critical, Material, Minor",
                     expanded=False):
        _p = _sev_params
        st.markdown(
            "Every change is judged on **two separate questions**, the way a risk matrix "
            "crosses impact with likelihood:\n\n"
            "1. **Materiality \N{EM DASH} does it matter?** Does it change a decision (the "
            "composite's band, the appetite tier, a dimension score), or cross a threshold "
            "the literature recognises?\n"
            "2. **Significance \N{EM DASH} is it real?** Is the move larger than the "
            "indicator's own normal variation, or outside the World Bank's margin of error?\n\n"
            "The three tiers follow the traffic-light structure used for key risk indicators: "
            "within appetite, act and escalate to management, escalate to the top.")
        st.markdown(
            "**\N{LARGE RED SQUARE} Critical \N{EM DASH} escalate now**\n"
            "- the composite's **band** or the **appetite tier** changes \N{EM DASH} that "
            "changes what needs committee pre-approval;\n"
            f"- the composite moves by **{_p.get('SEVERITY_COMPOSITE_CRITICAL', 0):g} or more** "
            "in one refresh, as displayed (one decimal);\n"
            f"- a **currency crash** (Frankel & Rose): a depreciation against the USD of at "
            f"least {_p.get('CURRENCY_CRASH_PCT', 0):g}% over twelve months that is also at "
            f"least {_p.get('CURRENCY_CRASH_ACCELERATION_PP', 0):g} points faster than the "
            "twelve months before;\n"
            f"- **reserve cover crosses {_p.get('RESERVES_CRITICAL_MONTHS', 0):g} months** of "
            "imports \N{EM DASH} the IMF's long-standing rule of thumb, which the IMF itself "
            "notes is too lenient for pegged regimes \N{EM DASH} with a move that is itself "
            "unusual;\n"
            f"- a **rating action of {_p.get('RATING_CRITICAL_NOTCHES', 0):g} notches or more**, "
            "or into or out of distress (CCC+ / Caa1 or below), or a default;\n"
            "- a **valid expropriation flag** is set.")
        st.markdown(
            "**\N{LARGE ORANGE SQUARE} Material \N{EM DASH} review this cycle**\n"
            "- a **dimension score** moves;\n"
            f"- an indicator moves **more than {_p.get('SEVERITY_ROBUST_Z_MATERIAL', 0):g} times "
            "its typical move** over the same window. *Typical* is measured from that "
            "indicator's own history: 1.4826 \N{MULTIPLICATION SIGN} the median absolute "
            "deviation of its past moves \N{EM DASH} a standard deviation that a few past "
            f"crises cannot inflate. At least {_p.get('SEVERITY_MIN_HISTORY', 0):g} past moves "
            "are needed; with fewer, a move is not called unusual;\n"
            "- a **governance score** change outside the World Bank's 90% intervals (the two "
            "years' ranges do not overlap) \N{EM DASH} the World Bank's own test;\n"
            "- a **one-notch** rating action;\n"
            "- a recognised level crossed by a move that is itself within normal variation "
            "\N{EM DASH} a breach is never filed as Minor.")
        st.markdown(
            "**\N{WHITE LARGE SQUARE} Minor \N{EM DASH} for information**\n"
            "- an indicator passed its alert threshold, but the move is within its normal "
            "range or margin of error and no score changed.")
        st.markdown(
            "**Two things to know.**\n"
            "- *Rounding.* One dimension point moves the unrounded composite by exactly 0.25. "
            "Displayed to one decimal that reads as 0.2 or 0.3 depending on where it started "
            "(2.75 \N{RIGHTWARDS ARROW} 2.5 reads 2.8 \N{RIGHTWARDS ARROW} 2.5; 3.25 "
            "\N{RIGHTWARDS ARROW} 3.5 reads 3.3 \N{RIGHTWARDS ARROW} 3.5), so with the "
            "threshold on the displayed composite some single-point moves are Critical and "
            "some Material.\n"
            "- *A change of scoring configuration is not an alert.* When the indicators or "
            "weights used for scoring change, scores move without anything happening in the "
            "country; those markets are listed apart, as a method effect.")
        st.markdown(
            "**References.** "
            "[Key risk indicator thresholds and escalation (Umbrex)]"
            "(https://umbrex.com/resources/frameworks/risk-management-frameworks/key-risk-indicator-framework/) "
            "\N{MIDDLE DOT} [Currency crash definition \N{EM DASH} Frankel, IMF Staff Papers 2005]"
            "(https://www.imf.org/external/pubs/ft/staffp/2005/02/pdf/frankel.pdf) "
            "\N{MIDDLE DOT} [Currency crises, Reserve Bank of Australia RDP 2002-08]"
            "(https://www.rba.gov.au/publications/rdp/2002/2002-08/some-characteristics-of-currency-crises.html) "
            "\N{MIDDLE DOT} [IMF: assessing the need for foreign currency reserves]"
            "(https://www.imf.org/en/news/articles/2015/09/28/04/53/sopol040711b) "
            "\N{MIDDLE DOT} [IMF: reserve adequacy in low-income countries]"
            "(https://www.imf.org/en/publications/occasional-papers/issues/2016/12/31/assessing-reserve-adequacy-in-low-income-countries-26062/index.md) "
            "\N{MIDDLE DOT} [World Bank WGI 2026 methodology (significance test)]"
            "(https://www.worldbank.org/content/dam/sites/govindicators/doc/The%20Worldwide%20Governance%20Indicators%202026%20Methodology.pdf)")
        st.caption("Every threshold above is read from the seed (`methodology_parameters`, "
                   "`signal_rules`), so changing one is a seed edit, never a code change.")

    # ---- 4. WHAT RAISES AN INDICATOR ALERT ---------------------------------
    # The unit each banded indicator is measured in, for the band tables below.
    _band_units = {"RESERVES_MONTHS_IMPORT": "months", "INFLATION": "%",
                   "GDP_GROWTH": "%", "POLITICAL_STABILITY_WGI": "",
                   "REGULATORY_QUALITY_WGI": "", "RULE_OF_LAW_WGI": ""}
    with st.expander("What raises an indicator alert", expanded=False):
        _rules_df = pd.DataFrame([
            {"Indicator": _sig_names.get(code, code),
             "Good direction": "higher" if rule["direction"] == "UP_GOOD" else "lower",
             "Compared with": f"{rule['window_days']} days earlier",
             "Deterioration": ("\N{EM DASH}" if rule["red_move"] is None
                               else f"{rule['red_move']:g}"
                                    + ("%" if rule["measure"] == "PCT" else "")),
             "Improvement": ("\N{EM DASH}" if rule["green_move"] is None
                             else f"{rule['green_move']:g}"
                                  + ("%" if rule["measure"] == "PCT" else "")),
             "Band change alerts": "yes" if rule["watch_bands"] else "no",
             "Is it real?": ("World Bank 90% intervals"
                             if rule.get("significance_test") == "WGI_INTERVAL"
                             else "twice its typical move"),
             "Critical level": ("" if rule.get("critical_level") is None
                                else f"{rule['critical_level']:g}"),
             "Role": "Scored" if rule["role"] == "scored" else "Context",
             "Why this size": rule["note"] or ""}
            for code, rule in sorted(_sig_rules.items(),
                                     key=lambda kv: (kv[1]["role"] != "scored",
                                                     _sig_names.get(kv[0], kv[0])))])
        st.dataframe(_rules_df, width="stretch", hide_index=True,
                     column_config={"Why this size": st.column_config.TextColumn(width="large")})
        st.caption(
            "Every row is in `signal_rules` in the seed. An alert is raised when the move "
            "passes the threshold OR crosses a scoring band; its TIER is then set by the "
            "grading above. The comparison is against the value one window earlier, and "
            "where none exists that far back there is no alert. A series whose newest value "
            "is older than its window has stopped publishing: that is reported on the "
            "register's worklist as missing data, never here as a move.")
        _band_codes = []
        for code, rule in _sig_rules.items():
            if not rule["watch_bands"]:
                continue
            table_code = rule["band_indicator"] or code
            if table_code not in [c for c, _u in _band_codes]:
                _band_codes.append((table_code, _band_units.get(code, "")))
        if _band_codes:
            st.markdown("**What the bands are** \N{EM DASH} the scores a crossing moves between")
            _band_cols = st.columns(min(len(_band_codes), 3))
            for _n, (_code, _unit) in enumerate(_band_codes):
                with _band_cols[_n % len(_band_cols)]:
                    st.markdown(f"*{_sig_names.get(_code, _code)}*")
                    _rows_for_band = seeded_band_rows(_bands_for(_code), _unit)
                    st.markdown(
                        ("| Score | Value |\n|---|---|\n"
                         + "\n".join(f"| **{score}** | {text} |"
                                     for score, text in _rows_for_band))
                        if _rows_for_band else "no band table seeded")
            st.caption(
                "5 is always the lowest risk. Intervals include their lower value and "
                "exclude their upper one, so a figure on a boundary belongs to the higher "
                "band \N{EM DASH} the same rule the composite is scored with.")

elif page == "History":
    st.title("🗂 History")


    _hist_quarters = recent_quarters(datetime.date.today())
    _quarter_labels = {q["key"]: q["label"] for q in _hist_quarters}
    _hist_conn = get_db_connection()
    try:
        _built = ensure_history(_hist_conn, selected_methodology)
        _held = stored_quarters(_hist_conn, selected_methodology)
    finally:
        _hist_conn.close()
    if _built:
        _quarterly_trends.clear()

    _quarter_countdown_notice()

    if not _held:
        st.info("No quarters recorded yet.")
        st.stop()

    # Newest first: the quarter people ask about is almost always the last one.
    _options = [q for q in sorted(_held, reverse=True)]
    _pick = st.selectbox(
        "Quarter", _options,
        format_func=lambda key: (
            _quarter_labels.get(key, key)
            + (" \N{MIDDLE DOT} in progress" if _hist_quarters and key == _hist_quarters[-1]["key"]
               else "")),
        key="history_quarter")

    _hist_conn = get_db_connection()
    try:
        _hist_rows = read_quarter(_hist_conn, selected_methodology, _pick)
    finally:
        _hist_conn.close()

    if not _hist_rows:
        st.info("Nothing recorded for that quarter.")
        st.stop()

    _as_of = {r["as_of_date"] for r in _hist_rows}
    _scored = [r for r in _hist_rows if r["composite"] is not None]
    st.caption(
        f"The register as it stood on **{', '.join(sorted(_as_of))}** \N{EM DASH} "
        f"{len(_scored)} of {len(_hist_rows)} markets scored. Each figure is the one "
        "that produced that quarter's score, read from the data published by then; "
        "the convertibility assessment and the expropriation flag are single "
        "judgements with no quarterly history, so they are the current ones and every "
        "row says so.")

    # Stored codes are for the database; the page is for a reader. Each is
    # translated once, here, and anything not in the map passes through as
    # itself rather than being dropped - a new basis must appear, not vanish.
    _HIST_WORDS = {
        "rating_basis": {"RECENT_WINDOW": "Agency, current",
                         "VINTAGE_POOL": "Agency, within window",
                         "LIC_DSA": "IMF debt distress (rule 2)",
                         "ANALYST": "Analyst entry",
                         "STALE_AGENCY": "Agency, out of date",
                         "OXFORD_FALLBACK": "Oxford CREDR",
                         "OXFORD_FALLBACK_STALE": "Oxford CREDR, out of date"},
        "reserves_status": {"PRIMARY": "Oxford (primary)", "ANALYST": "Analyst entry",
                            "FALLBACK": "Fallback basis", "STALE_FALLBACK": "Out of date",
                            "INPUT_NEEDED": "No figure"},
        "reserves_source": {"OXFORD_ECONOMICS": "Oxford", "FRED": "FRED",
                            "WORLD_BANK": "World Bank",
                            "TRADING_ECONOMICS_CALC": "Calculated"},
        "flag_validity": {"NO_FLAG": "", "VALID": "Valid - caps the composite",
                          "NOT_VALID_NO_PRECEDENT": "Not valid - no precedent"},
        "k_source": {"REPATRIATION_SHEET": "Repatriation assessment",
                     "RUBRIC": "Analyst rubric judgement"},
        "expropriation_flag": {1: "Y", 0: "N", 1.0: "Y", 0.0: "N"},
    }

    def _hist_value(column, value):
        words = _HIST_WORDS.get(column)
        if words and value is not None and value in words:
            return words[value]
        return value

    _hist_df = pd.DataFrame([
        {"Country": row["country"],
         **{heading: _hist_value(column, row[column])
            for column, heading in HISTORY_COLUMNS}}
        for row in _hist_rows])
    # NULLABLE dtypes, not plain float: Streamlit prints a NaN in a plain
    # numeric column as the word "None", which reads as a value. Int64/Float64
    # render missing as empty, which is what it is.
    for _col in _hist_df.columns:
        _present = _hist_df[_col].dropna()
        if _present.empty:
            _hist_df[_col] = ""
        elif _present.map(lambda v: isinstance(v, str)).all():
            _hist_df[_col] = _hist_df[_col].fillna("")
        else:
            _numbers = pd.to_numeric(_hist_df[_col], errors="coerce").round(2)
            _whole = bool((_numbers.dropna() % 1 == 0).all())
            _hist_df[_col] = _numbers.astype("Int64" if _whole else "Float64")

    _download_table(_hist_df, f"register_{_pick}", f"dl_history_{_pick}",
                    sheet_name=_pick, label="Download this quarter as Excel")
    st.dataframe(_hist_df, width="stretch", hide_index=True)

    # How the register moved, quarter over quarter, in one picture.
    with st.expander("Every market's composite, quarter by quarter", expanded=False):
        _hist_conn = get_db_connection()
        try:
            _all_points = all_quarter_points(_hist_conn, selected_methodology)
        finally:
            _hist_conn.close()
        _wide = pd.DataFrame([
            {"Country": countries_df.set_index("iso_code")["name"].get(iso, iso),
             **{label: value for label, value in points}}
            for iso, points in _all_points.items()]).sort_values("Country")
        # Every stored quarter, oldest first - not the trend's window: this
        # view is the register's whole recorded history and grows by one column
        # a quarter.
        _moves = [c for c in _wide.columns if c != "Country"]
        if len(_moves) > 1:
            _first, _last = _wide[_moves[0]], _wide[_moves[-1]]
            _wide["Change"] = pd.to_numeric(_last, errors="coerce") - \
                pd.to_numeric(_first, errors="coerce")
        _download_table(_wide, "composite_by_quarter", "dl_hist_wide",
                        sheet_name="By quarter")
        st.dataframe(_wide, width="stretch", hide_index=True)
        st.caption(
            "Blank means the register held no composite for that market in that "
            "quarter \N{EM DASH} a dimension it could not score \N{EM DASH} never a zero.")

elif page == "Old Edits":
    st.title("\N{CLIPBOARD} Old Edits")
    _country_picker("pick_country_old_edits")
    log_country = selected_country_code
    st.caption(
        "Everything an analyst has entered for this market. Undo restores whatever "
        "the entry replaced \N{EM DASH} it does not delete the record that the entry was made."
    )

    show_voided = st.checkbox("Show undone entries", value=False)
    void_clause = "" if show_voided else " AND voided_at IS NULL"

    # Each of the four analyst-writable tables, normalised into one shape so
    # they can share a single renderer and a single undo path.
    SOURCES = [
        ("Override", "analyst_overrides", f"""
            SELECT id, created_at, indicator_code AS subject, as_of_date,
                   override_value AS new_value, overridden_value AS old_value,
                   justification AS reason, analyst_id AS who, voided_at, voided_by
            FROM analyst_overrides WHERE country_code = ?{void_clause}
        """),
        ("Assessment", "analyst_assessments", f"""
            SELECT id, created_at, indicator_code AS subject, as_of_date,
                   value AS new_value, NULL AS old_value,
                   justification AS reason, analyst_id AS who, voided_at, voided_by
            FROM analyst_assessments WHERE country_code = ?{void_clause}
        """),
        ("Expropriation flag", "expropriation_flags", f"""
            SELECT id, created_at, 'EXPROPRIATION_FLAG' AS subject, as_of_date,
                   CASE WHEN flag = 1 THEN 'Yes' ELSE 'No' END AS new_value,
                   NULL AS old_value, notes AS reason, created_by AS who,
                   voided_at, voided_by
            FROM expropriation_flags WHERE country_code = ?{void_clause}
        """),
        ("Scoring configuration", "configuration_assignments", f"""
            SELECT a.id, a.created_at, 'SCORING_CONFIGURATION' AS subject, a.as_of_date,
                   COALESCE(c.name, '{CONFIG_DEFAULT_NAME}') AS new_value,
                   NULL AS old_value, a.reason AS reason, a.created_by AS who,
                   a.voided_at, a.voided_by
            FROM configuration_assignments a
            LEFT JOIN scoring_configurations c ON c.id = a.configuration_id
            WHERE a.country_code = ?{void_clause.replace("voided_at", "a.voided_at")}
        """),
        ("Expropriation event", "expropriation_events", f"""
            SELECT id, created_at, 'EXPROPRIATION_EVENT' AS subject,
                   event_date AS as_of_date, instrument AS new_value,
                   NULL AS old_value, source_citation AS reason,
                   created_by AS who, voided_at, voided_by
            FROM expropriation_events WHERE country_code = ?{void_clause}
        """),
    ]

    entries = []
    for label, table, sql in SOURCES:
        frame = run_query(sql, (log_country,))
        for _, row in frame.iterrows():
            entries.append({"kind": label, "table": table, **row.to_dict()})

    entries.sort(key=lambda e: str(e.get("created_at") or ""), reverse=True)

    if not entries:
        st.info("No analyst entries recorded for this country yet.")
    else:
        active = sum(1 for e in entries if not is_voided(e.get("voided_at")))
        st.caption(f"{len(entries)} entries \N{EM DASH} {active} active"
                   + (f", {len(entries) - active} undone" if len(entries) - active else ""))

        for e in entries:
            # NOT bool(...): row.to_dict() turns a SQL NULL into float('nan'),
            # which is truthy, and that marked every live entry as undone.
            voided = is_voided(e.get("voided_at"))
            head = (f"{'\N{CROSS MARK} ' if voided else ''}{e['kind']} \N{BULLET} "
                    f"{e['subject']} \N{BULLET} {str(e.get('created_at'))[:19]}")
            with st.container(border=True):
                cols = st.columns([5, 1])
                with cols[0]:
                    st.markdown(f"**{head}**")
                    old, new = e.get("old_value"), e.get("new_value")
                    # has_value, not `is not None`: a NULL arrives here as NaN.
                    if has_value(old):
                        st.markdown(f"`{old}` \N{RIGHTWARDS ARROW} `{new}` "
                                    f"(as of {e.get('as_of_date')})")
                    else:
                        st.markdown(f"set to `{new}` (as of {e.get('as_of_date')})")
                    if e.get("reason"):
                        st.caption(str(e["reason"]))
                    if voided:
                        st.caption(f"Undone at {str(e['voided_at'])[:19]}")
                with cols[1]:
                    if not voided:
                        if st.button("Undo", key=f"undo_{e['table']}_{e['id']}",
                                     width="stretch"):
                            run_command(
                                f"UPDATE {e['table']} SET voided_at = ?, voided_by = ? "
                                f"WHERE id = ?;",
                                (datetime.datetime.now(datetime.timezone.utc)
                                 .strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                                 ANALYST_ID, e["id"]),
                            )
                            if e["table"] == "configuration_assignments":
                                # The scores move with the configuration.
                                _recalculate_and_snapshot()
                            # st.toast, not st.success: the rerun below wipes
                            # the page before a success banner is ever painted,
                            # so the undo looked like it had done nothing.
                            st.toast("Undone. The value it replaced is effective again.",
                                     icon="↩")
                            st.rerun()
                    else:
                        if st.button("Redo", key=f"redo_{e['table']}_{e['id']}",
                                     width="stretch"):
                            run_command(
                                f"UPDATE {e['table']} SET voided_at = NULL, "
                                f"voided_by = NULL WHERE id = ?;",
                                (e["id"],),
                            )
                            if e["table"] == "configuration_assignments":
                                _recalculate_and_snapshot()
                            st.toast("Restored.", icon="↻")
                            st.rerun()

elif page == "Configuration":
    st.title("\N{GEAR} Configuration")
    # [user, 2026-12-12] docs/configuration_panel.md is the design. Arithmetic:
    # backend/scoring/configured.py; storage and undo: backend/configurations.py.
    st.caption(
        "Choose which indicators score a market and how much each weighs, preview the "
        "effect, and apply it to one market, a set, or all of them. Every change is "
        "recorded in **Old Edits** and can be undone; **Reset to default** returns markets "
        "to the Operating Reference formula.")
    _cat = run_query("SELECT * FROM scoring_indicators ORDER BY sort_order, score_key;")
    # Cleaned as read: to_dict() turns a NULL note or band table into NaN, which
    # is truthy - `note or ""` would pass NaN straight through (SPEC.md, the
    # undo trap).
    _cat_rows = [{**c,
                  "note": c["note"] if has_value(c.get("note")) else "",
                  "band_table": c["band_table"] if has_value(c.get("band_table")) else None,
                  "eligible": int(c["eligible"]),
                  "default_weight_bp": int(c["default_weight_bp"])}
                 for c in _cat.to_dict("records")]
    _gathered_all = _operating_reference_all()
    _names_cfg = _config_names()
    _cfg_params = run_query(
        "SELECT name, value FROM methodology_parameters WHERE methodology_version = ?;",
        (selected_methodology,))
    _cfg_p = dict(zip(_cfg_params["name"], _cfg_params["value"]))
    _min_cov = float(_cfg_p.get("CONFIG_MIN_COVERAGE", 0.8))
    _labels = dict(zip(_cat["score_key"], _cat["label"]))
    _dim_names = dict(DIMENSIONS)

    # ---- 1. WHAT SCORES WHAT NOW ------------------------------------------
    _on = {}
    for _iso, _rec in _gathered_all.items():
        _on.setdefault(_rec.get("configuration"), []).append(_iso)
    st.dataframe(pd.DataFrame([{
        "Configuration": _names_cfg.get(cid, cid),
        "Markets": len(isos),
        "Which": ", ".join(sorted(_country_label(i) for i in isos)) if cid is not None
                 else ("every other market" if len(_on) > 1 else "every market")}
        for cid, isos in sorted(_on.items(), key=lambda kv: kv[0] is not None)]),
        width="stretch", hide_index=True)

    # ---- 2. SCOPE ------------------------------------------------------------
    _scope = st.radio("Apply to", ["This market", "A set of markets", "All markets"],
                      horizontal=True, key="cfg_scope")
    if _scope == "This market":
        _country_picker("pick_country_config")
        _isos = [selected_country_code]
    elif _scope == "A set of markets":
        _isos = st.multiselect("Markets", options=_COUNTRY_CODES, format_func=_country_label,
                               key="cfg_set")
    else:
        _isos = list(_COUNTRY_CODES)

    # Start from the configuration the scope is on, when it is one; else from
    # the default's equivalent weights.
    _current = {(_gathered_all.get(i) or {}).get("configuration") for i in _isos}
    if len(_current) == 1 and next(iter(_current)) is not None:
        _start_cfg = next(iter(_current))
        _vconn = get_db_connection()
        try:
            _start = configuration_weights(_vconn, _start_cfg)
        finally:
            _vconn.close()
        _start_label = f"the configuration in force, \N{LEFT DOUBLE QUOTATION MARK}{_names_cfg.get(_start_cfg)}\N{RIGHT DOUBLE QUOTATION MARK}"
    else:
        _start_cfg = None
        _start = config_default_weights(_cat_rows)
        _start_label = ("the default's equivalent weights" if len(_current) <= 1
                        else "the default's equivalent weights (the markets selected are "
                             "on different configurations)")
    st.caption(f"Starting from {_start_label}.")

    # ---- 3. THE WEIGHTS -------------------------------------------------------
    _editor_df = pd.DataFrame([{
        "Include": bool(_start.get(c["score_key"], 0)) if c["eligible"] else False,
        "Indicator": c["label"],
        "Dimension": f"{c['dimension']} \N{MIDDLE DOT} {_dim_names.get(c['dimension'], '')}",
        "Weight %": round(_start.get(c["score_key"], 0) / 100, 2),
        "Default %": round(int(c["default_weight_bp"]) / 100, 2),
        "Note": ("" if c["eligible"] else "Cannot be weighted: ") + (c["note"] or ""),
        "_key": c["score_key"], "_eligible": bool(c["eligible"])}
        for c in _cat_rows])
    _ekey = f"cfg_editor_{_scope}_{'-'.join(sorted(_isos))[:200]}_{_start_cfg}"
    _edited = st.data_editor(
        _editor_df, key=_ekey, hide_index=True, width="stretch",
        disabled=["Indicator", "Dimension", "Default %", "Note"],
        column_order=["Include", "Indicator", "Dimension", "Weight %", "Default %", "Note"],
        column_config={
            "Include": st.column_config.CheckboxColumn(width="small"),
            "Weight %": st.column_config.NumberColumn(min_value=0.0, max_value=100.0,
                                                      step=0.01, format="%.2f"),
            "Default %": st.column_config.NumberColumn(format="%.2f"),
            "Note": st.column_config.TextColumn(width="large")})
    _weights = {}
    for _r in _edited.to_dict("records"):
        if _r["Include"] and _r["_eligible"]:
            _weights[_r["_key"]] = int(round(float(_r["Weight %"] or 0) * 100))
        elif _r["Include"] and not _r["_eligible"]:
            st.warning(f"**{_r['Indicator']}** cannot be weighted and is left out: "
                       f"{_r['Note']}")
    _total = sum(_weights.values())
    _errors = validate_config_weights(_weights, _cat_rows)
    _dims = config_dimension_totals(_weights, _cat_rows)
    _gov = config_governance_share(_weights, _cat_rows)
    _gov_default = config_governance_share(config_default_weights(_cat_rows), _cat_rows)
    _score_strip([
        {"title": "Total", "value": f"{_total / 100:.2f}%",
         "sub": "must be exactly 100.00%",
         "tone": "ok" if _total == CONFIG_TOTAL_BP else "input"},
        *[{"title": f"{d} \N{MIDDLE DOT} {_dim_names[d]}",
           "value": f"{_dims.get(d, 0) / 100:.2f}%", "sub": "of the weight",
           "tone": "neutral"} for d in "IJKL"],
    ])
    for _e in _errors:
        st.error(_e)
    if _gov > _gov_default:
        st.warning(
            f"**Governance carries {_gov / 100:.2f}% of the weight**, against "
            f"{_gov_default / 100:.2f}% in the default. The World Bank warns that its "
            "governance dimensions share sources, so weight spread across several of them "
            "partly counts the same evidence more than once.")
    if any(k == "fx_volatility_12m" for k in _weights):
        st.info("FX volatility is scored on **draft bands**, over the last "
                f"{_cfg_p.get('CONFIG_VOLATILITY_WINDOW_DAYS', 365):.0f} days. Its bands "
                "await confirmation by the risk function.")

    # ---- 4. PREVIEW ------------------------------------------------------------
    if _isos and not _errors:
        _prev = []
        for _iso in _isos:
            _rec = _gathered_all.get(_iso) or {}
            _new = weighted_composite(indicator_scores(_rec), _weights, _min_cov,
                                      (_rec.get("components") or {}).get("flag_validity"))
            _now = (_rec.get("composite") or {}).get("value")
            _dflt = (_rec.get("default_composite") or {}).get("value")
            _prev.append({
                "Market": _country_label(_iso),
                "Default formula": _dflt,
                "Now": _now,
                "With these weights": _new["value"],
                "Band now": _composite_band(_now)[0] or "",
                "Band after": _composite_band(_new["value"])[0] or "",
                "Coverage": f"{_new['coverage'] * 100:.0f}%",
                "Notes": ("no composite: below the coverage floor" if _new["value"] is None
                          else ("partial \N{EM DASH} missing " + ", ".join(
                              _labels.get(m, m) for m in _new["missing"]))
                          if _new["partial"] else "")
                         + (" \N{MIDDLE DOT} capped by the expropriation flag"
                            if _new["capped"] else "")})
        _prev_df = pd.DataFrame(_prev)
        _moved = sum(1 for p_ in _prev if p_["Band now"] != p_["Band after"])
        st.markdown(f"**Preview** \N{EM DASH} {len(_prev)} market(s); **{_moved}** would "
                    "change band. Nothing is saved until you apply.")
        st.dataframe(_prev_df, width="stretch", hide_index=True,
                     column_config={c: st.column_config.NumberColumn(format="%.1f")
                                    for c in ("Default formula", "Now", "With these weights")})
        _download_table(_prev_df, "configuration_preview", "dl_cfg_preview",
                        sheet_name="Preview")

    # ---- 5. APPLY, OR RESET -----------------------------------------------------
    _c1, _c2 = st.columns(2)
    _cfg_name = _c1.text_input("Name for this configuration",
                               placeholder="e.g. Governance-weighted, Q1 review",
                               key="cfg_name")
    _cfg_reason = _c2.text_input("Reason (required)", key="cfg_reason")
    _b1, _b2 = st.columns(2)
    _can_apply = bool(_isos) and not _errors and bool(_cfg_reason.strip())
    if _b1.button(f"Apply to {len(_isos)} market(s)", type="primary",
                  disabled=not _can_apply, key="cfg_apply"):
        _wconn = get_db_connection()
        try:
            _cid = create_configuration(_wconn, _cfg_name, _weights, _cfg_reason, ANALYST_ID)
            assign_configuration(_wconn, _isos, _cid, _cfg_reason, ANALYST_ID)
            _wconn.commit()
        finally:
            _wconn.close()
        with st.spinner("Recalculating the scores\N{HORIZONTAL ELLIPSIS}"):
            _recalculate_and_snapshot()
        st.toast(f"Applied to {len(_isos)} market(s). Undo it from Old Edits.", icon="✅")
        st.rerun()
    if _b2.button(f"Reset {len(_isos)} market(s) to default",
                  disabled=not (_isos and _cfg_reason.strip()), key="cfg_reset"):
        _wconn = get_db_connection()
        try:
            assign_configuration(_wconn, _isos, None, _cfg_reason, ANALYST_ID)
            _wconn.commit()
        finally:
            _wconn.close()
        with st.spinner("Recalculating the scores\N{HORIZONTAL ELLIPSIS}"):
            _recalculate_and_snapshot()
        st.toast(f"{len(_isos)} market(s) back on the default formula.", icon="↩")
        st.rerun()
    if not _cfg_reason.strip():
        st.caption("A reason is required to apply or reset \N{EM DASH} it is kept with the "
                   "change in Old Edits.")

    # ---- 6. THE RULES USED ------------------------------------------------------
    with st.expander("Rules used", expanded=False):
        st.markdown(
            "**The default** is the Operating Reference formula, unchanged: each dimension "
            "is the rounded-down average of its inputs, the composite the average of the "
            "four dimensions, rounded half-up to one decimal. Its equivalent weights "
            "(the *Default %* column) are 25% per dimension.\n\n"
            "**A custom configuration** is a weighted average of the selected indicators' "
            "1\N{EN DASH}5 band scores, rounded half-up to one decimal. There is no "
            "per-dimension round-down: that rule settles the average of two equal inputs "
            "and has no clean meaning with arbitrary weights.\n\n"
            f"**Coverage floor.** The indicators present must carry at least "
            f"**{_min_cov * 100:.0f}%** of the weight. Their weights are then scaled up to "
            "fill the gap and the score is labelled *partial*, naming what is missing; "
            "below the floor there is no composite. One unpublished input must not blank a "
            "market, but the gap stays in view \N{EM DASH} the least transparent markets are "
            "often the riskiest.\n\n"
            "**The expropriation cap applies in every configuration**, outside the weights: "
            "a valid flag caps the composite whatever the other indicators say.\n\n"
            "**Weights** are entered as percentages with two decimals and must total exactly "
            "100.00% (stored in basis points, so 6.25% is exact).\n\n"
            "**One indicator per concept.** The sovereign rating and its IMF debt-distress "
            "substitute are one input; reserve cover is the one resolved figure, not its "
            "individual sources.\n\n"
            f"**FX volatility**, when weighted, is measured over the last "
            f"**{_cfg_p.get('CONFIG_VOLATILITY_WINDOW_DAYS', 365):.0f} days** \N{EM DASH} the "
            "one-year observation period of market-risk practice \N{EM DASH} on draft bands; "
            "the three-year figure stays on screen as context, and long-horizon currency "
            "crises are counted once, by the cumulative depreciation the default already "
            "scores.\n\n"
            "**Comparability.** Every score names the configuration that produced it; All "
            "Countries shows the default formula's score beside any custom one. The "
            "supervisor's run workbook always uses the default formula.\n\n"
            "**History and Signals.** Stored quarters are never rewritten. A custom market's "
            "trend compares its past quarters re-scored under its configuration, and Signals "
            "separates what a configuration change moved from what happened in the country.\n\n"
            "**Recording.** Applying or resetting needs a reason, is recorded per market in "
            "Old Edits, and can be undone there; the scores are recalculated at once.")
        st.caption("The full design, with the problems anticipated and how each is handled: "
                   "docs/configuration_panel.md.")

elif page == "Data Ingestion Audit":
    st.title("🗄️ Ingestion Logging & Ingestor Trigger")

    # Filled in once the ingestor list below exists; placed here so the
    # button and the quarter-end countdown are the first things on the page.
    _refresh_box = st.container()

    # Option to trigger a manual sync
    with st.expander("🔄 Ingestor Execution", expanded=True):
        # One trigger per source, all reporting the same way.
        #
        # Ingestors are imported INSIDE the handler, not at module scope:
        # each pulls its own third-party dependencies (bs4/lxml for
        # TradingEconomics, httpx for the rest), and a missing one would
        # otherwise take down the whole dashboard at import time instead of
        # failing the single button that needs it.
        # (label, module, class, source_code, blurb). "ratings" marks a
        # source that writes sovereign_rating_observations instead of
        # quantitative_observations - counting the wrong table would report
        # 0 new rows on a run that actually worked.
        INGESTORS = [
            ("World Bank",
             "backend.ingestion.world_bank", "WorldBankIngestor",
             "WORLD_BANK", "observations",
             "GDP growth and inflation, annual, for context; and the WDI months of import "
             "cover, one of the fallbacks for reserve cover."),
            ("World Bank WGI",
             "backend.ingestion.wgi", "WGIIngestor",
             "WORLD_BANK_WGI", "observations",
             "Governance scores, annual. Political stability feeds the sovereign dimension; regulatory quality and rule of law, the regulatory dimension."),

            ("Oxford Economics",
             "backend.ingestion.oxford_economics", "OxfordEconomicsIngestor",
             "OXFORD_ECONOMICS", "observations",
             "FX reserves in months of import cover - the primary reserves source. Also the "
             "reserve stock and Oxford's own risk ratings, shown for context. Needs "
             "OE_API_KEY in .env."),
            ("TradingEconomics",
             "backend.ingestion.trading_economics", "TradingEconomicsRatingsIngestor",
             "TRADING_ECONOMICS", "ratings",
             "Sovereign ratings, S&P. No Fitch, and Moody's no longer appears on "
             "its pages."),
            ("Wikipedia ratings",
             "backend.ingestion.wikipedia_ratings", "WikipediaRatingsIngestor",
             "WIKIPEDIA", "ratings",
             "S&P, Moody's and Fitch from Wikipedia's dated, cited list - the feed "
             "of Fitch and Moody's. Undated or off-scale ratings are refused; a "
             "jump of more than the seeded notches is held for review."),
            ("IMF",
             "backend.ingestion.imf_il", "ImfInternationalLiquidityIngestor",
             "IMF_IL", "observations",
             "FX reserves in US\\$, monthly. Free, no key. Cross-checks Oxford. "
             "Coverage is counted live in the column to the right."),
            ("IMF FX",
             "backend.ingestion.imf_er", "ImfExchangeRateIngestor",
             "IMF_ER", "observations",
             "Official exchange rates, monthly. The fallback and cross-check for the "
             "depreciation and volatility measures."),
            ("Frankfurter",
             "backend.ingestion.frankfurter", "FrankfurterIngestor",
             "FRANKFURTER", "observations",
             "Exchange rates, DAILY, 86 central banks. PRIMARY FX source: the two "
             "scored depreciations and the volatility are both measured on it."),
            ("FRED",
             "backend.ingestion.fred", "FredIngestor",
             "FRED", "observations",
             "Ready-made months of cover (IMF AFRREO, goods AND services), plus "
             "reserves and imports. Per-country series ids. Needs FRED_API_KEY "
             "in .env."),
            ("TradingEconomics macro",
             "backend.ingestion.trading_economics_macro", "TradingEconomicsMacroIngestor",
             "TRADING_ECONOMICS_MACRO", "observations",
             "Reserves and imports of goods, stored as published in each market's "
             "own currency. Display only. Scraped."),
            ("IMF DataMapper",
             "backend.ingestion.imf_datamapper", "ImfDataMapperIngestor",
             "IMF_DATAMAPPER", "observations",
             "The IMF's own Reserve/(Import/12) ratio, annual. "
             "Additional information only. Free, no key."),
        ]

        _COUNT_SQL = {
            "observations": (
                "SELECT COUNT(*) AS n FROM quantitative_observations qo "
                "JOIN source_indicator_mappings sim "
                "  ON qo.source_indicator_mapping_id = sim.id "
                "WHERE sim.source_code = ?;"
            ),
            "ratings": (
                "SELECT COUNT(*) AS n FROM sovereign_rating_observations "
                "WHERE source_code = ?;"
            ),

        }

        def _run_ingestor(module_path, class_name, source_code, writes):
            """Run one ingestor and report what the run actually recorded.

            Success is read back from ingestion_runs, not inferred from the
            absence of an exception: BaseIngestor.run_sync catches its own
            failures and writes status FAILED, so a green message based on
            "no exception reached me" would be a lie for exactly the runs
            worth knowing about.
            """
            import importlib

            count_sql = _COUNT_SQL[writes]
            before = run_query(count_sql, (source_code,))["n"].iloc[0]

            module = importlib.import_module(module_path)
            getattr(module, class_name)().run_sync()

            after = run_query(count_sql, (source_code,))["n"].iloc[0]

            run = run_query(
                "SELECT id, status, retrieved_at, raw_payload_ref FROM ingestion_runs "
                "WHERE source_code = ? ORDER BY retrieved_at DESC LIMIT 1;",
                (source_code,),
            )
            return run, int(after - before)

        # ---- Refresh everything, then recalculate ---------------------------
        #
        # [user, 2026-09-27] One button at the top: pull every source, show what
        # failed, recalculate the composites and write them into the quarter that
        # is running. It is the action the quarter-end countdown above asks for, so
        # it sits next to it.
        #
        # The per-source buttons below stay. This runs them all in order using the
        # same helper, so a run started here is logged, counted and reported exactly
        # as a single-source run is - there is no second path that could disagree.
        with _refresh_box:
            _quarter_countdown_notice()

            # ---- Source health ---------------------------------------------
            #
            # [user, 2026-12-12: "will these fixes be sustainable for a year at
            # least? the analyst will have the dashboard running"] Scraped
            # sources will break again; this is what makes a break visible the
            # day it happens, without reading the run log. Thresholds and
            # retirement are seed data (data_sources), the states are
            # backend/source_health.py.
            _health = source_health(
                run_query("SELECT code, name, refresh_expected_days, retired_on "
                          "FROM data_sources;").to_dict("records"),
                run_query("SELECT source_code, status, retrieved_at "
                          "FROM ingestion_runs;").to_dict("records"),
                datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
            _failing = [h for h in _health if h["state"] == "FAILING"]
            _overdue = [h for h in _health if h["state"] == "OVERDUE"]
            if _failing:
                st.error(
                    "**Failing: " + ", ".join(h["name"] for h in _failing) + ".** "
                    "Nothing new is arriving from "
                    + ("this source" if len(_failing) == 1 else "these sources")
                    + "; the register still holds and scores what the last good run "
                    "brought, and every value keeps its own date. Try the refresh "
                    "below; if it fails again, the source has most likely changed and "
                    "needs a developer \N{EM DASH} the detail is in Source health.")
            if _overdue:
                st.warning(
                    "**Not refreshed recently: "
                    + ", ".join(h["name"] for h in _overdue) + ".** Run the refresh "
                    "below.")
            if not _failing and not _overdue:
                st.success("Every active source ran successfully on its last refresh.")
            _icons = {"FAILING": "\N{CROSS MARK} Failing",
                      "OVERDUE": "\N{WARNING SIGN} Overdue",
                      "NEVER_RUN": "\N{WHITE CIRCLE} Never run",
                      "OK": "\N{WHITE HEAVY CHECK MARK} OK",
                      "RETIRED": "\N{BLACK SQUARE FOR STOP} Discontinued"}
            with st.expander("Source health", expanded=bool(_failing)):
                _health_df = pd.DataFrame([{
                    "Source": h["name"],
                    "State": _icons[h["state"]],
                    "Last successful run": h["last_success"] or "",
                    "Days since": h["days_since_success"],
                    "Expected every (days)": h["refresh_expected_days"],
                    "What it means": h["message"],
                } for h in _health])
                st.dataframe(_health_df, width="stretch", hide_index=True)
                _download_table(_health_df, "source_health", "dl_source_health",
                                sheet_name="Source health")

            _rc1, _rc2 = st.columns([1, 3])
            _go = _rc1.button("\N{CLOCKWISE OPEN CIRCLE ARROW} Refresh all sources "
                              "and recalculate", type="primary",
                              key="refresh_everything")
            _rc2.caption(
                f"Runs all {len(INGESTORS)} ingestors in order, then recalculates every "
                "market's composite and records it against the current quarter. Takes "
                "several minutes: the scrapers fetch one market at a time. A source that "
                "fails does not stop the others \N{EM DASH} it is reported here and in the "
                "run log below.")
            if _go:
                _results = []
                _log = st.empty()
                _bar = st.progress(0.0)
                for _n, (_label, _module, _cls, _code, _writes, _blurb) in enumerate(INGESTORS):
                    _log.caption(f"Running **{_label}** \N{HORIZONTAL ELLIPSIS} "
                                 f"({_n + 1} of {len(INGESTORS)})")
                    try:
                        _run, _added = _run_ingestor(_module, _cls, _code, _writes)
                        _status = (_run["status"].iloc[0] if not _run.empty else "UNKNOWN")
                        _detail = ""
                        if _status != "SUCCESS" and not _run.empty:
                            _detail = str(_run["raw_payload_ref"].iloc[0] or "")[:400]
                    except Exception as _err:            # a missing dependency, a bad key
                        _status, _added, _detail = "FAILED", 0, f"{type(_err).__name__}: {_err}"
                    _results.append({"Source": _label, "Result": _status,
                                     "New rows": _added, "Detail": _detail})
                    _bar.progress((_n + 1) / len(INGESTORS))
                _log.empty()

                # Recalculate from what was just ingested, and write the current
                # quarter. record_quarter REPLACES that quarter's rows, so running
                # this twice in one quarter leaves one row per market, the newer.
                _conn = get_db_connection()
                try:
                    _engine = calculate_operating_reference(
                        datetime.date.today(), selected_methodology, conn=_conn)
                    _gathered = gather_operating_reference(_conn)
                    _quarter = record_quarter(_conn, selected_methodology, _gathered)
                    # A refresh can BACKFILL: a source that starts publishing a
                    # finer series adds points dated inside quarters already
                    # recorded. The history is a reconstruction from dated data, so
                    # every quarter in the window is recomputed rather than left
                    # describing data the register no longer holds.
                    _rebuilt = ensure_history(_conn, selected_methodology,
                                              rebuild=True)
                    # What Signals compares: this calculation, kept, against the
                    # one before it (backend/score_snapshots.py).
                    record_snapshot(_conn, selected_methodology, _gathered)
                finally:
                    _conn.close()
                _operating_reference_all.clear()
                _by_source_all.clear()
                _quarterly_trends.clear()
                _reserves_resolutions.clear()
                _fx_volatility_all.clear()
                _signals_all.clear()
                run_query.clear()

                _failed = [r for r in _results if r["Result"] != "SUCCESS"]
                _rows_added = sum(r["New rows"] for r in _results)
                if _failed:
                    st.warning(
                        f"**{len(_failed)} of {len(_results)} sources failed.** The rest "
                        f"ran: {_rows_added} new observations. Scores were recalculated "
                        "from what the register holds, which now includes everything that "
                        "did arrive.")
                else:
                    st.success(f"All {len(_results)} sources ran \N{EM DASH} "
                               f"{_rows_added} new observations.")
                st.info(
                    f"Recalculated: **{len(_engine['stored'])}** markets scored, "
                    f"**{len(_engine['incomplete'])}** incomplete, recorded against "
                    f"**{_quarter}**, and {len(_rebuilt)} quarter(s) of history "
                    f"rebuilt from the data as it now stands.")
                st.dataframe(pd.DataFrame(_results), width="stretch", hide_index=True)
                st.caption(
                    "A failure here is also a row in the run log below, with its "
                    "traceback in the raw payload \N{EM DASH} nothing about a failed run "
                    "is only on this screen.")


        # ONE ROW PER SOURCE, not five columns side by side.
        #
        # Five ingestors in five st.columns gave each about 250px for a
        # heading, a description, a button and a result - everything wrapped
        # and nothing was scannable. A row per source reads like what this
        # page is: an operations console, where the question is "when did
        # each feed last run, how much does it cover, and can I re-run it".
        #
        # Coverage is counted live rather than described, because it moves:
        # a source that covered 20 markets before Angola and the other 26
        # were added covers a different share now.
        coverage_df = run_query(
            """
            SELECT s.source_code, COUNT(DISTINCT q.country_code) AS n
            FROM quantitative_observations q
            JOIN source_indicator_mappings s
              ON q.source_indicator_mapping_id = s.id
            GROUP BY s.source_code
            UNION ALL
            SELECT source_code, COUNT(DISTINCT country_code)
            FROM sovereign_rating_observations
            GROUP BY source_code;
            """
        )
        coverage = dict(zip(coverage_df["source_code"], coverage_df["n"])) \
            if not coverage_df.empty else {}

        last_runs = run_query(
            """
            SELECT ir.source_code, ir.status, ir.retrieved_at
            FROM ingestion_runs ir
            JOIN (SELECT source_code, MAX(retrieved_at) AS m
                    FROM ingestion_runs GROUP BY source_code) x
              ON ir.source_code = x.source_code AND ir.retrieved_at = x.m;
            """
        )
        last = {r["source_code"]: r for _, r in last_runs.iterrows()} \
            if not last_runs.empty else {}
        total_countries = len(countries_df)

        hdr = st.columns([3, 4, 2, 3, 2])
        for col, label in zip(hdr, ["Source", "Feeds", "Coverage", "Last run", ""]):
            col.markdown(f"**{label}**" if label else "")
        st.markdown("<hr style='margin:2px 0 8px 0'>", unsafe_allow_html=True)

        for label, module_path, class_name, source_code, writes, blurb in INGESTORS:
            c_name, c_feeds, c_cov, c_run, c_btn = st.columns([3, 4, 2, 3, 2])
            c_name.markdown(f"**{label}**")
            c_feeds.caption(blurb)

            n = coverage.get(source_code)
            c_cov.markdown(f"{n}/{total_countries}" if n is not None else "\N{EM DASH}")

            row = last.get(source_code)
            if row is None:
                c_run.caption("never run")
            else:
                icon = {"SUCCESS": "\N{WHITE HEAVY CHECK MARK}",
                        "FAILED": "\N{CROSS MARK}"}.get(
                            row["status"], "\N{HOURGLASS WITH FLOWING SAND}")
                c_run.caption(f"{icon} {str(row['retrieved_at'])[:16].replace('T', ' ')}")

            if c_btn.button("Run", key=f"sync_{source_code}", width="stretch"):
                with st.spinner(f"{label}: calling the API and writing observations..."):
                    try:
                        run, inserted = _run_ingestor(
                            module_path, class_name, source_code, writes)
                    except Exception as exc:
                        st.error(f"{label} sync failed: {exc}")
                    else:
                        if run.empty:
                            st.warning(f"{label}: no ingestion run was recorded.")
                        elif run["status"].iloc[0] == "SUCCESS":
                            st.success(
                                f"{label}: success \N{EM DASH} {inserted} new "
                                f"{'rating' if writes == 'ratings' else 'observation'}(s)."
                            )
                        else:
                            st.error(f"{label}: finished with status "
                                     f"{run['status'].iloc[0]}. See the log below.")
                        if not run.empty:
                            with st.popover("Run log"):
                                st.code(run["raw_payload_ref"].iloc[0] or "No payload logged.")
                        st.rerun()

        st.caption(
            "Every ingestor writes observations only. Nothing here changes what the register "
            "asserts — that needs an accepted review decision."
        )

    # ---- Convertibility & transfer sources: link and content check ---------
    # [user, 2026-12-12: "verify the convertibility and transfer sections
    # sources"] backend/source_verification.py. Run on demand - it visits every
    # cited page once, so it is not part of "Refresh all"; the Source health
    # panel turns amber when it has not run for a quarter. It never changes a
    # citation, an answer or a score.
    with st.expander("\N{LINK SYMBOL} Convertibility & transfer sources \N{EM DASH} "
                     "link and content check", expanded=False):
        _vconn = get_db_connection()
        try:
            _all_checks = latest_source_checks(_vconn)
        finally:
            _vconn.close()
        _vc1, _vc2 = st.columns([1, 3])
        _go_check = _vc1.button("Check all source links", key="run_source_check")
        _vc2.caption(
            "Opens every citation behind the convertibility assessments once, where the "
            "site's robots.txt permits it, and records whether it still exists and still "
            "mentions what is cited. Sites that refuse automated checks are marked for a "
            "manual look, never forced. Takes a few minutes.")
        if _go_check:
            with st.spinner("Checking every cited source\N{HORIZONTAL ELLIPSIS}"):
                try:
                    _res = run_source_verification()
                    st.toast(f"Source check {_res['status']}: "
                             + ", ".join(f"{SOURCE_LINK_LABELS.get(k, k)} {v}"
                                         for k, v in sorted(_res["counts"].items())))
                except Exception as _err:
                    st.error(f"The source check failed: {type(_err).__name__}: {_err}")
            run_query.clear()
            st.rerun()
        if not _all_checks:
            st.info("No check has been run yet.")
        else:
            _vdf = pd.DataFrame([{
                "Scope": c["scope"], "Source": c["source"],
                "What it supports": c["supports"],
                "Link": SOURCE_LINK_LABELS.get(c["link_status"], c["link_status"]),
                "Page mentions": source_content_label(c["content_status"], c["terms"],
                                                      c["terms_found"]),
                "Archived copy": c["archive_url"] if has_value(c["archive_url"]) else None,
                "Archived copy mentions": (source_content_label(
                    c["archive_content_status"], c["terms"], c["terms_found"])
                    if has_value(c["archive_content_status"]) else ""),
                "Note": c["note"] if has_value(c["note"]) else "",
                "URL": c["url"], "Checked": str(c["checked_at"])[:10],
            } for c in _all_checks.values()])
            _counts = _vdf["Link"].value_counts()
            st.markdown(" \N{MIDDLE DOT} ".join(f"**{k}**: {v}" for k, v in _counts.items()))
            _attention = _vdf[_vdf["Link"].isin(
                [SOURCE_LINK_LABELS[k] for k in SOURCE_NEEDS_ATTENTION])
                | _vdf["Page mentions"].str.startswith("none of")]
            _show_all = st.toggle("Show every citation, not only those needing a look",
                                  key="source_check_all")
            _view = _vdf if _show_all else _attention
            st.dataframe(_view.sort_values(["Link", "Scope"]), width="stretch",
                         hide_index=True,
                         column_config={"URL": st.column_config.LinkColumn(),
                                        "Archived copy": st.column_config.LinkColumn()})
            _download_table(_vdf.sort_values(["Link", "Scope"]), "source_link_check",
                            "dl_source_check", sheet_name="Source check")
            st.caption(
                f"{len(_attention)} of {len(_vdf)} citations need a look: the link is gone, "
                "the site would not let it be checked, or the page does not mention what is "
                "cited. **Page mentions** shows the page contains the cited figures and "
                "names, not that they support the score \N{EM DASH} that stays your judgement.")


    # Ingestion Runs Log Table
    with st.expander("📋 Ingestion Logs", expanded=False):
        runs_df = run_query(
            """
            SELECT ir.id, ds.name as source_name, ir.retrieved_at, ir.status,
                   ir.raw_payload_ref
            FROM ingestion_runs ir
            LEFT JOIN data_sources ds ON ir.source_code = ds.code
            ORDER BY ir.retrieved_at DESC
            LIMIT 40;
            """
        )

        if runs_df.empty:
            st.info("No ingestion logs recorded yet.")
        else:
            # A run is inserted RUNNING and set SUCCESS or FAILED at the end,
            # so that a process which dies leaves a row that does not claim
            # success. A row still RUNNING long after it started did not
            # finish - which is different information from either outcome,
            # and used to be reported as FAILED while the fetch was still
            # perfectly healthy.
            STALE_MINUTES = 30
            now = datetime.datetime.now(datetime.timezone.utc)

            def _status_label(row):
                if row["status"] != "RUNNING":
                    return {"SUCCESS": "\N{WHITE HEAVY CHECK MARK} Success",
                            "FAILED": "\N{CROSS MARK} Failed"}.get(
                                row["status"], row["status"])
                try:
                    started = pd.Timestamp(row["retrieved_at"]).tz_localize(None)
                    age = (now.replace(tzinfo=None) - started).total_seconds() / 60
                except Exception:
                    age = 0
                return ("\N{HOURGLASS WITH FLOWING SAND} Interrupted"
                        if age > STALE_MINUTES else "\N{HOURGLASS WITH FLOWING SAND} In progress")

            display_runs = runs_df.copy()
            display_runs["Status"] = display_runs.apply(_status_label, axis=1)
            display_runs = display_runs.rename(columns={
                "source_name": "Source", "retrieved_at": "Started"})
            st.dataframe(display_runs[["Source", "Started", "Status"]],
                         width="stretch", hide_index=True)
            _download_table(display_runs[["Source", "Started", "Status"]],
                            "ingestion_runs", "dl_runs", sheet_name="Runs")
            st.caption(
                "**In progress** means the run is still going \N{EM DASH} not that it failed. "
                f"A run still showing in progress after {STALE_MINUTES} minutes is "
                "reported as **Interrupted**: the process stopped without recording "
                "an outcome, which is worth knowing and is not the same as either "
                "success or failure."
            )
        
            # Details view for individual logs
            st.markdown("### 🔍 Inspect Raw API Payload References")
            selected_run_id = st.selectbox("Select Log ID to View Raw API Response", options=runs_df["id"])
        
            run_payload = runs_df[runs_df["id"] == selected_run_id]["raw_payload_ref"].values[0]
            st.text_area("Raw API Payloads / logs", value=run_payload if run_payload else "No payload logged.", height=300)
