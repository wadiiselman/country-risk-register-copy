from dotenv import load_dotenv
load_dotenv()

import streamlit as st
import pandas as pd
import datetime
import plotly.express as px
import plotly.graph_objects as go
import sys
import os

# Ensure backend modules can be imported
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.db import get_db_connection
from backend.scoring.engine import ScoringEngine
from backend.expropriation import compute_suggested_flag
from backend.scoring.rating_history import (
    AgencyAction,
    classify_transitions,
    notch_axis,
    split_unmappable,
)
from backend.scoring.sovereign_selection import AgencyRating, select_sovereign_rating

# Setup Page Configuration
st.set_page_config(
    page_title="Country Risk Dashboard",
    page_icon="🌍",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Row clicks on the "All Countries" table navigate here. Two triggers feed
# the same pre-seeding logic below, both handled before the sidebar widgets
# they pre-select (keys "nav_page" / "country_select") are instantiated -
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
    st.session_state["country_select"] = _qp["country"]
    st.query_params.clear()
elif "_pending_nav_country" in st.session_state:
    st.session_state["nav_page"] = "Country Risk Profile"
    st.session_state["country_select"] = st.session_state.pop("_pending_nav_country")

st.sidebar.markdown("### \N{BAR CHART} Macroeconomic Risk Dashboard")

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


def run_query(query, params=None):
    conn = get_db_connection()
    try:
        df = pd.read_sql_query(query, conn, params=params)
        return df
    finally:
        conn.close()

def run_command(sql, params=None):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
        conn.commit()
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
page = st.sidebar.radio(
    "Navigate Page",
    ["All Countries", "Country Risk Profile", "Change Log", "Data Ingestion Audit"],
    key="nav_page"
)

# The country is a plain dropdown, in the sidebar, always visible.
#
# It was briefly a two-step "Change country" button on the profile page.
# That was worse: switching market is the single most common thing anyone
# does here, and it cost a click and a page state to get to a list that
# could simply be shown.
selected_country_code = st.sidebar.selectbox(
    "Country",
    options=list(countries_df["iso_code"]),
    format_func=lambda x: countries_df[countries_df["iso_code"] == x]["name"].values[0],
    key="country_select",
)

# The analyst identity every write is stamped with. Still the placeholder
# UUID (SPEC.md, "Known issues": the audit trail is not real until identity
# is), but now referenced from ONE constant instead of being retyped at each
# INSERT, so there is a single line to change when identity arrives.
ANALYST_ID = "00000000-0000-0000-0000-000000000000"

# ----------------- PAGE 0: ALL COUNTRIES (default landing view) -----------------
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
        ORDER BY v.as_of_date DESC LIMIT 1;
        """,
        (country_code, indicator_code),
    )

    st.markdown(f"**{indicator_name}**")
    if current.empty:
        st.caption("No value held \u2014 this will create one.")
        prior_value = None
    else:
        row = current.iloc[0]
        prior_value = row["effective_value"]
        origin = row["source_name"] or {
            "ASSESSMENT": "analyst assessment",
            "OVERRIDE": "analyst override"}.get(row["source_type"], "\u2014")
        st.caption(f"Currently **{prior_value}** as of {row['as_of_date']} "
                   f"\u00b7 from {origin}")

    with st.form(f"edit_{indicator_code}"):
        new_value = st.text_input(
            "New value",
            placeholder="e.g. 4.61, or a rating such as B- for categorical indicators")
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
        if not new_value.strip():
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


def _edit_button(indicator_code, indicator_name, key_suffix=""):
    """The Edit control that sits at the top of a section.

    One per indicator rather than a single edit page: the analyst notices a
    wrong value while looking at it, and making her go elsewhere to fix it is
    how stale values survive.
    """
    if st.button("\N{PENCIL} Edit", key=f"edit_btn_{indicator_code}{key_suffix}"):
        _edit_indicator_dialog(selected_country_code, indicator_code, indicator_name)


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


def _window_label(days):
    """1095 -> '3 years', 365 -> '1 year', anything else -> 'N days'."""
    if not days:
        return "\N{EM DASH}"
    if days % 365 == 0:
        n = days // 365
        return f"{n} year{'s' if n != 1 else ''}"
    return f"{days} days"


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

# Reserves-cover resolution, shared by the register and the profile.
#
# The ORDER of candidates is the rule agreed on 2026-09-11: Oxford's goods-
# basis ratio first (the measure SPEC section 5 names), then FRED / IMF AFRREO
# on a goods-AND-services basis as a flagged fallback. Basis before freshness:
# the fallback is used only when Oxford is missing or older than the window.
_RESERVES_CANDIDATE_ORDER = [
    ("RESERVES_MONTHS_IMPORT", "OXFORD_ECONOMICS", "goods"),
    ("RESERVES_MONTHS_IMPORT_GS", "FRED", "goods and services"),
]
_RESERVES_PRIMARY = "OXFORD_ECONOMICS"

_RESERVES_STATUS_TEXT = {
    "PRIMARY": "\u2713 Oxford",
    "ANALYST": "\u2713 Analyst",
    "FALLBACK": "\u26a0 FRED fallback",
    "INPUT_NEEDED": "\u270e Input needed",
}


def _reserves_status_text(res):
    if res["status"] == "POOLED":
        return f"\u26a0 Pooled ({res['pool']})"
    return _RESERVES_STATUS_TEXT.get(res["status"], res["status"])


def _reserves_resolutions():
    """Every market's reserves cover, resolved in one pass.

    Three bulk queries rather than three per country: the register renders
    all 54 markets on every rerun, and Streamlit reruns the whole script on
    every click.

    The freshness window is read from seed data. If it is missing, nothing
    is resolved - returning {} rather than inventing a window, because a
    gate hard-coded here would be a band value hiding in Python.
    """
    from backend.scoring.reserves_resolver import resolve_reserves_cover

    cfg = run_query(
        "SELECT lookback_window_days FROM methodology_indicator_configs "
        "WHERE indicator_code = 'RESERVES_MONTHS_IMPORT' LIMIT 1;")
    if cfg.empty:
        return {}
    window = int(cfg["lookback_window_days"].iloc[0])

    # Latest MEASURED point per (country, source mapping).
    latest = run_query(
        """
        SELECT country_code, indicator_code, source_code, as_of_date, value
        FROM (
            SELECT qo.country_code, sim.indicator_code, sim.source_code,
                   qo.as_of_date, qo.value,
                   ROW_NUMBER() OVER (
                       PARTITION BY qo.country_code, sim.id
                       ORDER BY qo.as_of_date DESC) AS rn
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim
              ON sim.id = qo.source_indicator_mapping_id
            WHERE qo.is_forecast = 0
              AND sim.indicator_code IN ('RESERVES_MONTHS_IMPORT',
                                         'RESERVES_MONTHS_IMPORT_GS')
        ) WHERE rn = 1;
        """)
    # The newest ACTIVE analyst entry per country - voided entries are
    # undone and must not count.
    analyst = run_query(
        """
        SELECT country_code, as_of_date, override_value
        FROM (
            SELECT country_code, as_of_date, override_value,
                   ROW_NUMBER() OVER (
                       PARTITION BY country_code
                       ORDER BY as_of_date DESC, created_at DESC) AS rn
            FROM analyst_overrides
            WHERE indicator_code = 'RESERVES_MONTHS_IMPORT'
              AND voided_at IS NULL
        ) WHERE rn = 1;
        """)
    pools = run_query("SELECT iso_code, reserves_pool FROM countries;")

    by_key = {(r.country_code, r.indicator_code, r.source_code):
              (r.as_of_date, r.value) for r in latest.itertuples()}
    analyst_by = {}
    for r in analyst.itertuples():
        try:
            analyst_by[r.country_code] = {"as_of_date": r.as_of_date,
                                          "value": float(r.override_value)}
        except (TypeError, ValueError):
            pass            # a non-numeric entry cannot stand for a ratio

    out = {}
    for r in pools.itertuples():
        iso = r.iso_code
        candidates = []
        for ind, src, basis in _RESERVES_CANDIDATE_ORDER:
            if (iso, ind, src) in by_key:
                d, v = by_key[(iso, ind, src)]
                candidates.append({"source": src, "as_of_date": d,
                                   "value": float(v), "basis": basis})
        pool = r.reserves_pool if isinstance(r.reserves_pool, str) else None
        out[iso] = resolve_reserves_cover(
            candidates, max_age_days=window, primary_source=_RESERVES_PRIMARY,
            analyst=analyst_by.get(iso), pool=pool)
    return out


if page == "All Countries":
    st.title("🌍 All Countries")
    st.caption(f"{len(countries_df)} markets · four scored dimensions, expropriation flag, composite · click a row for the country profile")

    # Base row per country: latest composite score (if any) for the
    # selected methodology, plus its computed appetite tier via the same
    # range join the profile page uses.
    base_df = run_query(
        """
        WITH latest AS (
            -- SQLite has no DISTINCT ON; ROW_NUMBER() ... = 1 is the
            -- portable spelling of "latest row per country_code", and is
            -- the same construct the v_latest_* views already use.
            SELECT id, country_code, overall_score, as_of_date
            FROM (
                SELECT id, country_code, overall_score, as_of_date,
                       ROW_NUMBER() OVER (
                           PARTITION BY country_code ORDER BY as_of_date DESC
                       ) AS rn
                FROM composite_scores
                WHERE methodology_version = ?
            )
            WHERE rn = 1
        )
        SELECT c.iso_code, c.name, c.region,
               l.id AS score_id, l.overall_score, l.as_of_date,
               tt.tier_name
        FROM countries c
        LEFT JOIN latest l ON l.country_code = c.iso_code
        LEFT JOIN tier_thresholds tt
          ON tt.methodology_version = ?
         AND l.overall_score >= tt.lower_bound AND l.overall_score <= tt.upper_bound
        ORDER BY c.name;
        """,
        (selected_methodology, selected_methodology)
    )

    score_ids = [str(x) for x in base_df["score_id"].dropna().unique()]

    # Sovereign / FX / Transfer / Regulatory - the four SPEC.md §6
    # dimensions - resolved from composite_score_inputs via the same
    # quantitative_observation_id/analyst_assessment_id/analyst_override_id
    # chain the profile page's "Underlying Indicator Scores" table uses,
    # fetched once across all countries (not 27 separate queries) and
    # pivoted below.
    if score_ids:
        # SQLite has no LATERAL, and no psycopg2-style tuple adaptation for
        # "IN". The lateral only ever produced one scalar per row, so it
        # becomes a plain CASE in an inner SELECT, filtered by the outer one
        # (a column computed in a SELECT cannot be referenced from that same
        # SELECT's WHERE clause); the id list gets one placeholder each.
        id_placeholders = ",".join("?" for _ in score_ids)
        dims_long_df = run_query(
            f"""
            SELECT country_code, indicator_code, indicator_score, is_imputed, analyst_override_id
            FROM (
                SELECT
                    cs.country_code,
                    csi.normalized_value AS indicator_score,
                    csi.is_imputed,
                    csi.analyst_override_id,
                    CASE
                    WHEN csi.quantitative_observation_id IS NOT NULL THEN
                        (SELECT indicator_code FROM source_indicator_mappings WHERE id = (SELECT source_indicator_mapping_id FROM quantitative_observations WHERE id = csi.quantitative_observation_id))
                    WHEN csi.analyst_assessment_id IS NOT NULL THEN
                        (SELECT indicator_code FROM analyst_assessments WHERE id = csi.analyst_assessment_id)
                    WHEN csi.analyst_override_id IS NOT NULL THEN
                        (SELECT indicator_code FROM analyst_overrides WHERE id = csi.analyst_override_id)
                    -- FX_CONVERTIBILITY_RISK is resolved via
                    -- fx_convertibility_regimes directly in engine.py
                    -- (derive_fx_convertibility_value) - there's no FK from
                    -- composite_score_inputs back to that table, unlike
                    -- every other indicator type, so all three id columns
                    -- above are NULL for it specifically. It's the only
                    -- indicator this can happen for today (EXPROPRIATION_RISK
                    -- had the same gap but is no longer in
                    -- methodology_indicator_configs at all), so "all three
                    -- null" identifies it by elimination. The profile page's
                    -- own indicator table has this identical gap, silently -
                    -- not fixed there in this change.
                    WHEN csi.quantitative_observation_id IS NULL AND csi.analyst_assessment_id IS NULL AND csi.analyst_override_id IS NULL THEN
                        'FX_CONVERTIBILITY_RISK'
                    ELSE NULL
                    END AS indicator_code
                FROM composite_score_inputs csi
                JOIN composite_scores cs ON csi.composite_score_id = cs.id
                WHERE cs.id IN ({id_placeholders})
            )
            WHERE indicator_code IN ('SOVEREIGN_RISK', 'FX_CONVERTIBILITY_RISK', 'TRANSFER_REPATRIATION', 'REGULATORY_RISK');
            """,
            tuple(score_ids)
        )
    else:
        dims_long_df = pd.DataFrame(columns=["country_code", "indicator_code", "indicator_score", "is_imputed", "analyst_override_id"])

    dims_pivot = dims_long_df.pivot_table(index="country_code", columns="indicator_code", values="indicator_score", aggfunc="first")
    status_df = dims_long_df.groupby("country_code").agg(
        any_imputed=("is_imputed", "any"),
        any_override=("analyst_override_id", lambda s: s.notna().any())
    ) if not dims_long_df.empty else pd.DataFrame(columns=["any_imputed", "any_override"])

    flags_df = run_query("SELECT country_code, flag FROM v_latest_expropriation_flags;")

    # FX reserves cover, RESOLVED - the same resolution the profile shows.
    #
    # Oxford's latest measured figure where it is fresh enough, else the FRED
    # fallback, else nothing: a pooled CFA-franc market has no national
    # figure (SPEC section 5), and a market with no usable source is left for
    # the analyst. The status column says which, so a blank is never
    # ambiguous.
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

    # FX volatility is DERIVED, not stored, so it is computed here from the
    # effective rate series - the same function the profile page uses, so the
    # two can never disagree.
    from backend.scoring.fx_volatility import (
        annualised_volatility, choose_series, infer_frequency,
        score_volatility, window_from_days)

    vol_cfg = run_query(
        """
        SELECT b.lower_bound, b.upper_bound, b.score, c.lookback_window_days
        FROM methodology_indicator_bands b
        JOIN methodology_indicator_configs c ON b.indicator_config_id = c.id
        WHERE c.indicator_code = 'FX_VOLATILITY'
        ORDER BY COALESCE(b.lower_bound, -999999);
        """
    )
    vol_bands = vol_cfg.to_dict("records") if not vol_cfg.empty else []
    vol_days = int(vol_cfg["lookback_window_days"].iloc[0]) if not vol_cfg.empty else 365

    # Per SOURCE, so the same single-series rule the profile uses applies
    # here: the register table and the country page must not disagree about
    # a country's volatility, and they would if one spliced and the other
    # did not.
    fx_all = run_query(
        """
        SELECT qo.country_code, sim.source_code, qo.as_of_date, qo.value
        FROM v_latest_quantitative_observations qo
        JOIN source_indicator_mappings sim
          ON qo.source_indicator_mapping_id = sim.id
        WHERE sim.indicator_code = 'FX_RATE_USD'
        ORDER BY qo.country_code, qo.as_of_date;
        """
    )
    vol_by_country = {}
    if not fx_all.empty:
        for iso, frame in fx_all.groupby("country_code"):
            by_source = {src: list(zip(g["as_of_date"], g["value"]))
                         for src, g in frame.groupby("source_code")}
            _, rates = choose_series(by_source, ["FRANKFURTER", "IMF_ER"])
            if not rates:
                continue
            freq = infer_frequency(rates)
            if not freq:
                continue
            v = annualised_volatility(
                rates, window=window_from_days(vol_days, freq), frequency=freq)
            if v is not None:
                vol_by_country[iso] = (v, score_volatility(v, vol_bands))

    reg_df = base_df.merge(dims_pivot, how="left", left_on="iso_code", right_index=True)
    reg_df = reg_df.merge(status_df, how="left", left_on="iso_code", right_index=True)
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


    # Filters
    # Filters, in two rows. With 54 markets the register is no longer a list
    # you can read end to end, and the questions people bring to it are
    # "which markets are volatile", "which do we barely have data for" -
    # neither of which the composite answers.
    # Appetite tier and Status filters removed with their columns: both rest
    # on the workbook and are pending confirmation with the supervisor, and
    # a filter on a hidden value would narrow the table invisibly.
    filt_col1, filt_col2, filt_col3 = st.columns([2, 1, 1])
    with filt_col1:
        search_text = st.text_input("Search country", placeholder="Name or ISO code...")
    with filt_col2:
        res_filter = st.selectbox(
            "Reserves cover",
            ["Any", "Needs analyst input", "Needs review", "OK"],
            help="Needs analyst input: no usable figure from any source. "
                 "Needs review: the figure comes from the FRED fallback (a "
                 "different basis) or the market's reserves are pooled at the "
                 "BCEAO/BEAC.")
    with filt_col3:
        cov_filter = st.selectbox(
            "Data coverage",
            ["Any", "Complete (9/9)", "Partial (5-8)", "Thin (<5)"],
            help="How many of the nine collected indicators this market has.")

    f2a, f2b = st.columns([3, 1])
    with f2a:
        regions = sorted({str(r).split("/")[0].strip()
                          for r in reg_df["region"].dropna()})
        region_filter = st.multiselect("Region / bloc", regions,
                                       placeholder="All regions")
    with f2b:
        vol_filter = st.selectbox(
            "FX volatility",
            ["Any", "Low (<5%)", "Moderate (5-15%)", "High (>15%)", "Not available"])

    # The analyst's worklist, stated up front. The flag exists to prompt
    # input, and a count nobody sees until they filter prompts nothing.
    _n_input = int((reg_df["reserves_flag"] == "INPUT_NEEDED").sum())
    _n_review = int((reg_df["reserves_flag"] == "REVIEW").sum())
    if _n_input or _n_review:
        st.info(
            f"**Reserves cover needs attention:** {_n_input} market(s) have no "
            f"usable figure from any source and need an analyst entry; "
            f"{_n_review} rest on a fallback basis or pooled reserves and should "
            f"be reviewed. Use the **Reserves cover** filter to work through them."
        )

    filtered_df = reg_df
    if search_text.strip():
        q = search_text.strip().lower()
        filtered_df = filtered_df[
            filtered_df["name"].str.lower().str.contains(q, na=False)
            | filtered_df["iso_code"].str.lower().str.contains(q, na=False)
        ]
    if res_filter != "Any":
        _want = {"Needs analyst input": "INPUT_NEEDED", "Needs review": "REVIEW",
                 "OK": "OK"}[res_filter]
        filtered_df = filtered_df[filtered_df["reserves_flag"] == _want]
    if region_filter:
        filtered_df = filtered_df[filtered_df["region"].apply(
            lambda r: str(r).split("/")[0].strip() in region_filter)]
    if vol_filter != "Any":
        v = filtered_df["fx_volatility"]
        if vol_filter == "Low (<5%)":
            filtered_df = filtered_df[v < 5]
        elif vol_filter == "Moderate (5-15%)":
            filtered_df = filtered_df[(v >= 5) & (v < 15)]
        elif vol_filter == "High (>15%)":
            filtered_df = filtered_df[v >= 15]
        else:
            filtered_df = filtered_df[v.isna()]
    if cov_filter != "Any":
        cvg = filtered_df["coverage"]
        if cov_filter == "Complete (9/9)":
            filtered_df = filtered_df[cvg >= 9]
        elif cov_filter == "Partial (5-8)":
            filtered_df = filtered_df[(cvg >= 5) & (cvg < 9)]
        else:
            filtered_df = filtered_df[cvg < 5]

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

        display_df = pd.DataFrame({
            "Country": filtered_df["name"],
            "Region": filtered_df["region"].fillna(""),
            "Sovereign Risk": _dim_col("SOVEREIGN_RISK"),
            "FX Regime": _dim_col("FX_CONVERTIBILITY_RISK"),
            "Transfer & Repatriation": _dim_col("TRANSFER_REPATRIATION"),
            "Regulatory Change": _dim_col("REGULATORY_RISK"),
            # SQLite returns the flag as the INTEGER 0/1, which a
            # {True: "Y", False: "N"} lookup never matches - every market
            # read "None". No confirmed flag shows blank.
            "Expropriation": filtered_df["flag"].map(
                lambda f: "Y" if f == 1 else ("N" if f == 0 else "")),
            "FX Reserves (mo)": _num("reserves_months", 2),
            "Reserves As Of": filtered_df.get(
                "reserves_as_of", pd.Series(dtype=object)).map(_period_of).fillna(""),
            "Reserves status": filtered_df.get(
                "reserves_status", pd.Series(dtype=object)).fillna(""),
            "FX vol %": _num("fx_volatility", 1),
            "Reserves USDmn": _num("RESERVES_FX_USD", 0),
            "GDP %": _num("GDP_GROWTH", 1),
            "CPI %": _num("INFLATION", 1),
            "Agency ratings": (filtered_df["ratings"].fillna("")
                               if "ratings" in filtered_df.columns
                               else pd.Series(dtype=object)),
            "Oxford EPRE": _num("SOVEREIGN_RATING_EPRE", 1),
            "Trade credit": _num("TRADE_CREDIT_RISK", 0),
            "Data": _num("coverage", 0).astype("Int64"),
            "Composite": _num("overall_score", 2),
            "As Of Date": filtered_df["as_of_date"],
        })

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
            "Click a row to open that country's profile. Composite is the score as actually stored — currently a "
            "6-input weighted average (GDP_GROWTH and INFLATION are still included alongside the 4 dimensions shown "
            "here, a known divergence from the methodology), so it will not equal the mean of the 4 visible columns. "
            "FX Reserves is the RESOLVED months of cover: Oxford's latest *measured* figure where it is recent "
            "enough, otherwise the FRED fallback. **Reserves status** says which \u2014 a pooled CFA-franc market "
            "shows no national figure by design, and \u270e marks a market waiting for an analyst entry."
        )

    with st.expander("Column reference"):
        st.markdown(
            "- **Sovereign Risk** — weakest S&P/Fitch/Moody's rating\n"
            "- **FX Regime** — currency volatility proxy, PROVISIONAL (half of the real grid — reserves are "
            "shown separately, and in the two columns to the right)\n"
            "- **Transfer & Repatriation** — analyst judgment, no external source\n"
            "- **Regulatory Change** — WGI-style regulatory quality label\n"
            "- **Expropriation** — officer-confirmed Y/N flag\n"
            "- **FX Reserves (mo)** — months of import cover, RESOLVED: Oxford's latest *measured* figure "
            "if no more than 24 months old, else the FRED fallback. Projections are never used.\n"
            "- **Reserves As Of** — which month that figure is from. It varies by country, so a stale "
            "reading is visible rather than implied. Note Oxford publishes this series quarterly or "
            "annually depending on the market and repeats the value across months, so consecutive months "
            "often carry the same number.\n"
            "- **Reserves status** — \u2713 Oxford (primary) · \u2713 Analyst (an entry newer than any "
            "source) · \u26a0 FRED fallback (goods-and-services basis, review) · \u26a0 Pooled "
            "(BCEAO/BEAC, no national figure) · \u270e Input needed (no usable source)\n"
            "- **Composite** — the stored score (currently 6 inputs — see the note above)"
        )

# ----------------- PAGE 1: COUNTRY RISK PROFILE -----------------

elif page == "Country Risk Profile":
    _country_row = countries_df[countries_df["iso_code"] == selected_country_code]
    _country_name = (_country_row["name"].values[0] if not _country_row.empty
                     else selected_country_code)
    # One heading: the market first, then what the page is.
    st.header(f"🔎 {_country_name} \N{EM DASH} Country Risk Profile")

    # Query latest score for selected country and methodology
    latest_score_df = run_query(
        """
        SELECT cs.id, cs.overall_score, cs.as_of_date, cs.calculated_at, tt.tier_name
        FROM composite_scores cs
        LEFT JOIN tier_thresholds tt 
          ON tt.methodology_version = cs.methodology_version
         AND cs.overall_score >= tt.lower_bound 
         AND cs.overall_score <= tt.upper_bound
        WHERE cs.country_code = ? AND cs.methodology_version = ?
        ORDER BY cs.as_of_date DESC
        LIMIT 1;
        """,
        (selected_country_code, selected_methodology)
    )

    if latest_score_df.empty:
        # A missing composite is NOT a reason to render an empty page. Every
        # section below this point is driven by ingested source data and has
        # nothing to do with the composite; gating them on it hid ~4,900
        # observations across Angola, DR Congo and Zimbabwe.
        has_composite = False
        st.info(
            "**No composite score for this country yet.** Its indicators are shown "
            "below from the live sources. The composite needs the four scored inputs, "
            "and this market is missing at least one of them."
        )
    else:
        has_composite = True
        score_id = latest_score_df["id"].values[0]
        overall_score = float(latest_score_df["overall_score"].values[0])
        as_of_date = latest_score_df["as_of_date"].values[0]
        calculated_at = pd.Timestamp(latest_score_df["calculated_at"].values[0])
        # pd.isna(), not truthy "or": a missing tier can come through as
        # float NaN (tier_thresholds has no matching range for this exact
        # score), and NaN is truthy in Python - "x or 'Unknown'" would let
        # it through unchanged and crash the "in" checks below.
        _raw_tier_name = latest_score_df["tier_name"].values[0]
        tier_name = "Unknown" if pd.isna(_raw_tier_name) else _raw_tier_name

        # Determine Tier Colors (SPEC.md §6 band names, as seeded in
        # tier_thresholds: Severe / High risk / Moderate / Good / Excellent).
        tier_class = "badge-low"
        if "Moderate" in tier_name:
            tier_class = "badge-medium"
        elif "Severe" in tier_name or "High risk" in tier_name:
            tier_class = "badge-high"

        # ---- Header strip [2026-09-11] --------------------------------
        # Was three tall cards, a caption and an expropriation banner: about
        # 400px before the first section, on every tab. Now one strip with
        # the same facts. The expropriation flag is SPEC section 2/7's
        # separate flag - shown beside the composite, never averaged in.
        flag_df = run_query(
            """
            SELECT flag, notes, as_of_date
            FROM v_latest_expropriation_flags
            WHERE country_code = ?;
            """,
            (selected_country_code,)
        )
        # values[0] from a DataFrame is not guaranteed to be a date; the
        # suggestion needs a real one.
        as_of_date_normalized = pd.Timestamp(as_of_date).date()
        _conn = get_db_connection()
        try:
            suggested_flag = compute_suggested_flag(
                _conn, selected_country_code, as_of_date_normalized)
        finally:
            _conn.close()
        confirmed_flag = (bool(flag_df["flag"].values[0])
                          if not flag_df.empty else None)
        flag_as_of = flag_df["as_of_date"].values[0] if not flag_df.empty else None
        diverges = confirmed_flag is not None and confirmed_flag != suggested_flag

        _band_tone = ("review" if "Moderate" in tier_name
                      else "input" if ("Severe" in tier_name or "High risk" in tier_name)
                      else "ok")
        _score_strip([
            {"title": "Composite risk score",
             "value": f"{overall_score:.2f} / 5",
             "sub": f"band: {tier_name}",
             "tone": _band_tone},
            # Effective date, Calculated at and the Expropriation flag card
            # were removed on 2026-09-11 by instruction, pending a decision on
            # whether they come back. The values are still computed above; an
            # ACTIVE expropriation flag still shows its banner below.
        ])

        # An ACTIVE flag keeps its loud banner: it is the one thing on the
        # profile that should grab attention first.
        if confirmed_flag:
            flag_notes = flag_df["notes"].values[0] or "No notes recorded."
            divergence_note = (" \u26a0\ufe0f Differs from the computed suggestion."
                               if diverges else "")
            st.markdown(
                f"""
                <div class="expropriation-flag-active">
                    \U0001F6A9 EXPROPRIATION FLAG ACTIVE (as of {flag_as_of})<br/>
                    <span style="font-weight:400; font-size:0.95rem;">{flag_notes}</span>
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
        "Currency & trade risk", "Governance", "Expropriation", "Repatriation",
    ])

    with tab_over:
        # What the register holds for this country, and where each value came
        # from. Every other tab answers a risk question; this one answers
        # "what do we actually have, and can I trace it" - which is the
        # question the rest of the page cannot answer because each section
        # only sees its own indicators.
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
                   CASE WHEN mic.indicator_code IS NULL
                        THEN 'reference' ELSE 'scored' END AS "Role"
            FROM ranked r
            JOIN indicator_definitions idef ON idef.code = r.indicator_code
            LEFT JOIN quantitative_observations qo
                   ON qo.id = r.active_quantitative_observation_id
            LEFT JOIN source_indicator_mappings sim
                   ON sim.id = qo.source_indicator_mapping_id
            LEFT JOIN data_sources ds ON ds.code = sim.source_code
            LEFT JOIN methodology_indicator_configs mic
                   ON mic.indicator_code = r.indicator_code
                  AND mic.methodology_version = ?
            WHERE r.rn = 1
            ORDER BY "Role" DESC, idef.name;
            """,
            # country binds inside the CTE now, so it comes first and once.
            (selected_country_code, selected_methodology)
        )

        held = len(ov_df)
        scored_n = int((ov_df["Role"] == "scored").sum()) if held else 0
        rat = run_query(
            "SELECT COUNT(*) AS n FROM v_latest_sovereign_ratings "
            "WHERE country_code = ?;", (selected_country_code,))
        _score_strip([
            {"title": "Indicators held", "value": str(held),
             "sub": "with at least one value", "tone": "neutral"},
            {"title": "Feeding the composite", "value": str(scored_n),
             "sub": "the rest are reference only", "tone": "score"},
            {"title": "Agency ratings", "value": str(int(rat["n"].values[0])),
             "sub": "S&P and Moody's, as observed", "tone": "neutral"},
        ])

        if ov_df.empty:
            st.info("No values held for this country yet.")
        else:
            st.dataframe(ov_df, width="stretch", hide_index=True)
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
        # The selection rule's own constants, so the words on screen
        # follow the rule rather than restate it.
        from backend.scoring.sovereign_selection import (
            RECENCY_WINDOW_DAYS, VINTAGE_FLOOR)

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
        credr_band, credr_raw, credr_as_of = {}, None, None
        credr_hist_df = pd.DataFrame()
        fig_ratings = None

        if not ratings_df.empty:
            scale_df = run_query(
                "SELECT agency_scale, rating, notch, sp_equivalent FROM sovereign_rating_scale;"
            )
            sovereign_bands_df = run_query(
                """
                SELECT b.input_value_exact, b.score
                FROM methodology_indicator_bands b
                JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
                WHERE c.indicator_code = 'SOVEREIGN_RISK' AND c.methodology_version = ?;
                """,
                (selected_methodology,)
            )
            scale_rows = scale_df.to_dict("records")
            band_rows = sovereign_bands_df.to_dict("records")
            band_score_of = {
                b["input_value_exact"]: b["score"] for b in band_rows
                if b["input_value_exact"] is not None
            }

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

            # SPEC section 3 selection - the weakest eligible rating, computed
            # the same way the register would if it were wired to this source.
            selection = select_sovereign_rating(
                [
                    AgencyRating(agency=a.agency, rating=a.rating,
                                 outlook=a.outlook, as_of_date=a.as_of_date)
                    for a in latest_by_agency.values()
                ],
                band_rows,
            )

            # Oxford's own view, beside the agencies it averages. NOT scored:
            # Oxford AVERAGES the three agencies where the methodology takes
            # the WEAKEST - a systematically more optimistic statement.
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
                from backend.scoring.credr import credr_to_rating_band, round_credr
                _credr_scale = run_query(
                    "SELECT agency_scale, rating, notch, credr_score "
                    "FROM sovereign_rating_scale;").to_dict("records")
                credr_raw = float(credr_df["value"].values[0])
                credr_band = credr_to_rating_band(round_credr(credr_raw), _credr_scale) or {}
                credr_as_of = _period_of(credr_df["as_of_date"].values[0])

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
            SELECT qo.value, qo.as_of_date, qo.is_forecast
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

        # ---- 1. SCORE FIRST ----------------------------------------------
        _sel_score = None
        if selection is not None and selection.score is not None:
            try:
                _sel_score = f"{float(selection.score):.0f}"
            except (TypeError, ValueError):
                _sel_score = str(selection.score)
        _score_strip([
            {"title": "Sovereign score (1\N{EN DASH}5)",
             "value": _sel_score or "\N{EM DASH}",
             "sub": ("weakest agency rating"
                     if actions else "no agency rating observed"),
             "tone": "score"},
            {"title": "Weakest agency rating",
             "value": selection.value if selection is not None else "\N{EM DASH}",
             "sub": (" \N{MIDDLE DOT} ".join(
                        f"{a} {latest_by_agency[a].rating} ({latest_by_agency[a].as_of_date.year}"
                        + (", old" if latest_by_agency[a].as_of_date < VINTAGE_FLOOR else "")
                        + ")"
                        for a in sorted(latest_by_agency)) or "\N{EM DASH}"),
             "tone": "neutral"},
            ({"title": "Oxford average of 3 (CREDR)",
              "value": credr_band.get("label", "\N{EM DASH}"),
              "sub": f"{credr_raw:.2f} of 20 \N{MIDDLE DOT} {credr_as_of} \N{MIDDLE DOT} not scored",
              "tone": "neutral"} if credr_raw is not None else None),
            ({"title": "Oxford sovereign risk (EPRE)",
              "value": f"{epre_value:.1f} / 10",
              "sub": f"{epre_as_of} \N{MIDDLE DOT} 1 = lowest risk \N{MIDDLE DOT} not scored",
              "tone": "neutral"} if epre_value is not None else None),
        ])

        # Each agency's current rating in one line, under the strip - the
        # outlook and last action that used to take a column each.
        if latest_by_agency:
            st.caption(" \N{MIDDLE DOT} ".join(
                f"**{a}** {latest_by_agency[a].rating} (outlook "
                f"{latest_by_agency[a].outlook or 'not stated'}, last action "
                f"{latest_by_agency[a].as_of_date.isoformat()}, bands to "
                f"{band_score_of.get(latest_by_agency[a].rating, chr(8212))})"
                + (" \N{EM DASH} **old**, not used"
                   if latest_by_agency[a].as_of_date < VINTAGE_FLOOR else "")
                for a in sorted(latest_by_agency)))

        if not actions:
            # Visible, not folded: it changes what the score above means.
            st.info(
                "**No agency rating is observed for this market**, so Oxford's EPRE "
                "score is the fallback: the only sovereign risk read available. "
                "Both S&P and Moody's leave some markets unrated \N{EM DASH} a real "
                "state, not a gap in ingestion, scored as 'NA'."
            )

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
                    st.dataframe(pd.DataFrame([{
                        "Date": t.as_of_date.isoformat(),
                        "Agency": t.agency,
                        "Action": LABELS.get(t.kind, t.kind),
                        "From": t.from_rating or "\N{EM DASH}",
                        "To": t.to_rating,
                        "Notches": f"{t.notches:+d}" if t.notches else "\N{EM DASH}",
                        "Outlook": t.to_outlook or "not stated",
                    } for t in sorted(transitions, key=lambda x: x.as_of_date,
                                      reverse=True)]),
                        width="stretch", hide_index=True)
                else:
                    st.caption(f"No agency has acted on this rating since "
                               f"{RATINGS_SINCE.isoformat()}.")

        with st.expander("How to read this section", expanded=False):
            notes = [
                f"**How the score is chosen:** the weakest agency rating. Ratings "
                f"last acted on before {VINTAGE_FLOOR.year} are marked **old** and "
                f"not used. Where any agency has acted within the last "
                f"{round(RECENCY_WINDOW_DAYS / 30)} months, only those recent "
                f"ratings are compared. With no current rating the market scores "
                f"'Old'; with none at all, 'NA'."
            ]
            if selection is not None:
                notes.append(f"**This market:** {selection.rationale}")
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
            st.markdown(
                "**Agency ratings (S&P, Moody's)** \u2014 as observed from "
                "TradingEconomics. The register scores the WEAKEST of S&P, Fitch and "
                "Moody's; TradingEconomics carries no Fitch, so a selection built on "
                "it can understate risk and is labelled incomplete when it does.\n\n"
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
            if res["value"] is not None:
                _v = f"{res['value']:.2f}"
            elif res["status"] == "POOLED":
                _v = "Pooled"
            else:
                _v = "\N{EM DASH}"
            res_card = {
                "title": "Months of import cover",
                "value": _v,
                "sub": (_reserves_status_text(res)
                        + (f" \N{MIDDLE DOT} {_period_of(res['as_of_date'])}"
                           if res["as_of_date"] else "")
                        + " \N{MIDDLE DOT} not scored yet"),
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
        ])

        # The resolver's verdict, visible whenever it asks for attention -
        # the flag exists to prompt the analyst, so it is not folded away.
        if res:
            if res["status"] == "FALLBACK":
                st.warning("\u26a0 **Review suggested.** " + res["reason"])
            elif res["status"] == "POOLED":
                st.info("\u26a0 **Pooled reserves.** " + res["reason"])
            elif res["status"] == "INPUT_NEEDED":
                st.error("\u270e **Analyst input needed.** " + res["reason"]
                         + " Use **Edit** above to enter the figure; it stands until "
                           "a newer source value arrives.")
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
                "**Months of import cover \N{EM DASH} Oxford Economics** (primary). Oxford's "
                "glossary: *\"The stock of foreign exchange reserves expressed in terms "
                "of goods imports. This shows how many months of imports could be "
                "purchased using the available reserves.\"* Oxford's own denominator "
                "formula varies by country.\n\n"
                "**Fallback \N{EM DASH} FRED ready-made ratio** (IMF AFRREO, \"Net Reserves by "
                "Months of Imported Goods AND Services\"), used only where Oxford is "
                "missing or more than 24 months old, and flagged for review. It is a "
                "different measure, not a second opinion: the two can differ by several "
                "months for the same country and year, in either direction.\n\n"
                "**Pooled reserves.** WAEMU members hold their reserves at the BCEAO, "
                "CEMAC members at the BEAC. A national figure for a member is not a "
                "national fact, so none stands; the analyst can "
                "enter the union-level cover.\n\n"
                "**Calculated \N{EM DASH} TradingEconomics**: foreign-currency reserves / "
                "(imports of goods / 12), with TradingEconomics' reserves where it "
                "publishes them and Oxford's otherwise. Display only.\n\n"
                "**IMF ratio (ARA)** \N{EM DASH} the IMF's own \"Reserve/(Import/12)\" from "
                "its reserve-adequacy dataset: annual, nine register markets, "
                "additional information only.\n\n"
                "Reserves are not yet part of the composite score."
            )
    with tab_cur:
        _edit_button("FX_CONVERTIBILITY_RISK", "FX convertibility / volatility")
        from backend.scoring.fx_volatility import (
            annualised_volatility, choose_series, infer_frequency,
            observations_per_year, score_volatility, window_from_days)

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
        for _src in ("FRANKFURTER", "IMF_ER"):
            _frame = fx_measured_df[fx_measured_df["source_code"] == _src]
            if not _frame.empty:
                _by_source[_src] = list(zip(_frame["as_of_date"], _frame["value"]))
        vol_source, rates = choose_series(_by_source, ["FRANKFURTER", "IMF_ER"])
        vol_freq = infer_frequency(rates) if rates else None
        volatility = (annualised_volatility(
            rates, window=window_from_days(lookback_days, vol_freq),
            frequency=vol_freq) if vol_freq and lookback_days else None)
        vol_score = score_volatility(volatility, bands)
        # The twelve-month figure: same series, same method, context only.
        vol_context = (annualised_volatility(
            rates, window=window_from_days(CONTEXT_VOL_DAYS, vol_freq),
            frequency=vol_freq) if vol_freq else None)
        used = {"FRANKFURTER": "Frankfurter", "IMF_ER": "IMF"}.get(
            vol_source, vol_source or "none")
        per_year = observations_per_year(rates) if rates else None

        # Per-source figures over the SCORED window, each on its own series.
        per_source = {}
        for src in ("FRANKFURTER", "IMF_ER"):
            frame = fx_measured_df[fx_measured_df["source_code"] == src]
            if frame.empty:
                continue
            src_rates = list(zip(frame["as_of_date"], frame["value"]))
            src_freq = infer_frequency(src_rates)
            if not src_freq or not lookback_days:
                continue
            src_vol = annualised_volatility(
                src_rates, window=window_from_days(lookback_days, src_freq),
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
            SELECT sim.indicator_code, qo.value, qo.as_of_date, qo.is_forecast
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
        _score_strip([
            {"title": "Volatility score (1\N{EN DASH}5)",
             "value": f"{vol_score:.0f}" if vol_score is not None else "\N{EM DASH}",
             "sub": f"{window_label} window \N{MIDDLE DOT} measured \N{MIDDLE DOT} not yet in the composite",
             "tone": "score"},
            {"title": f"Annualised volatility, {window_label}",
             "value": f"{volatility:.1f}%" if volatility is not None else "\N{EM DASH}",
             "sub": (f"to {_period_of(rates[-1][0])} \N{MIDDLE DOT} {used} \N{MIDDLE DOT} "
                     f"{(vol_freq or chr(8212)).lower()}" if rates
                     else "no exchange-rate series"),
             "tone": "neutral"},
            {"title": "Annualised volatility, 12 months",
             "value": f"{vol_context:.1f}%" if vol_context is not None else "\N{EM DASH}",
             "sub": "same series and method \N{MIDDLE DOT} context only, not scored",
             "tone": "neutral"},
            {"title": "Workbook classification",
             "value": wb_class or "\N{EM DASH}",
             "sub": (f"PROVISIONAL \N{MIDDLE DOT} scored today \N{MIDDLE DOT} "
                     f"since {fx_vol_df['valid_from'].values[0]}" if wb_class
                     else "not assessed"),
             "tone": "review" if wb_class else "neutral"},
        ])

        # ---- 2. Exchange rate beside the per-source figures ---------------
        labels = {"FRANKFURTER": "Frankfurter \N{EM DASH} daily (primary)",
                  "IMF_ER": "IMF \N{EM DASH} monthly (fallback)"}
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
                st.plotly_chart(fig_fx, width="stretch")
            else:
                st.caption("No exchange-rate series for this market.")
        with c_side:
            # Each source's own span, measured rows only, so a stale feed
            # shows as an interval rather than a figure that looks wrong.
            src_span = _coverage({src: fx_measured_df[
                fx_measured_df["source_code"] == src] for src in per_source})
            if per_source:
                st.markdown(f"**By source** \N{EM DASH} {window_label} window")
                for src, (v, sc) in sorted(per_source.items()):
                    st.metric(labels.get(src, src), f"{v:.1f}%",
                              help=f"Volatility computed on this source's own series, "
                                   f"over its own most recent {window_label}.")
                    span_txt = ""
                    if src in src_span:
                        first, last, n = src_span[src]
                        span_txt = (f" \N{MIDDLE DOT} covers {_period_of(first)} "
                                    f"\N{RIGHTWARDS ARROW} {_period_of(last)}")
                    st.caption((f"score {sc:.0f}" if sc is not None else "no score")
                               + span_txt)
            if len(per_source) == 1 and next(iter(per_source)) != "FRANKFURTER":
                st.caption("Only one source carries this currency, so there is "
                           "nothing to cross-check against here.")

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
                    f"**Frankfurter is the primary source for this indicator** and "
                    f"is what the headline above uses; the IMF is carried as a "
                    f"fallback and a cross-check, never as a competing "
                    f"answer.{score_sentence}"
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
                    f"**The score** is the volatility of the {used} series over the "
                    f"last {window_label} ({(vol_freq or chr(8212)).lower()}"
                    + (f", {per_year:.0f} observations a year" if per_year else "")
                    + ") \N{EM DASH} one series, never spliced. The 12-month figure uses "
                    "the same series and method, as context.")
            notes.append(
                "**Measured as INSTABILITY, not net drift.** A currency that falls 30% "
                "and recovers has moved enormously while drifting nowhere \N{EM DASH} "
                "comparing this year's average to last year's would call that stable. "
                "The composite is still scored from the workbook classification; "
                "replacing it with this figure is a methodology decision, not an "
                "ingestion one.")
            if (fx_rates_df["source_code"] == "FRANKFURTER").any() if not fx_rates_df.empty else False:
                notes.append(
                    "**Two independent compilations**, so agreement between them is "
                    "evidence rather than an echo. Frankfurter v2 draws on 86 central "
                    "banks and carries all 22 of this register's currencies DAILY, which "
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

        with st.expander("How the volatility is calculated", expanded=False):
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
                "Bands (seed data, not code): <5% \u2192 5, 5\u201310% \u2192 4, 10\u201315% \u2192 3, "
                "15\u201325% \u2192 2, >25% \u2192 1. Not yet part of the composite. They were "
                "set with a twelve-month window in mind; whether they suit three years "
                "is a question for the methodology review."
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
        _edit_button("REGULATORY_RISK", "Regulatory risk")
        wgi_latest_df = run_query(
            """
            -- v_latest_quantitative_observations, NOT the raw table: the raw
            -- table is append-only and renders each value once per run - the
            -- reason every WGI score once appeared twice.
            SELECT idef.code, idef.name, qo.value, qo.as_of_date
            FROM v_latest_quantitative_observations qo
            JOIN source_indicator_mappings sim ON qo.source_indicator_mapping_id = sim.id
            JOIN indicator_definitions idef ON sim.indicator_code = idef.code
            WHERE sim.source_code = 'WORLD_BANK_WGI' AND qo.country_code = ?
              AND qo.as_of_date = (
                  SELECT MAX(as_of_date) FROM v_latest_quantitative_observations qo2
                  WHERE qo2.source_indicator_mapping_id = qo.source_indicator_mapping_id
                    AND qo2.country_code = qo.country_code
              )
            ORDER BY idef.name;
            """,
            (selected_country_code,)
        )

        # The scored input: the register's REGULATORY_RISK label, banded by
        # the methodology's own table - one source of truth for the score.
        reg_eff = run_query(
            """
            SELECT effective_value, as_of_date FROM v_effective_observations
            WHERE country_code = ? AND indicator_code = 'REGULATORY_RISK'
            ORDER BY as_of_date DESC LIMIT 1;
            """,
            (selected_country_code,))
        reg_label = (str(reg_eff["effective_value"].iloc[0])
                     if not reg_eff.empty else None)
        reg_score = None
        if reg_label:
            _b = run_query(
                """
                SELECT b.score FROM methodology_indicator_bands b
                JOIN methodology_indicator_configs c ON c.id = b.indicator_config_id
                WHERE c.indicator_code = 'REGULATORY_RISK'
                  AND c.methodology_version = ? AND b.input_value_exact = ?
                LIMIT 1;
                """,
                (selected_methodology, reg_label))
            if not _b.empty:
                reg_score = float(_b["score"].iloc[0])

        # ---- 1. SCORE FIRST ----------------------------------------------
        cards = [{
            "title": "Regulatory score (1\N{EN DASH}5)",
            "value": f"{reg_score:.0f}" if reg_score is not None else "\N{EM DASH}",
            "sub": (f"register label: {reg_label} \N{MIDDLE DOT} workbook, pending WGI bands"
                    if reg_label else "not assessed for this market"),
            "tone": "score",
        }]
        for _, row in wgi_latest_df.iterrows():
            cards.append({
                "title": row["name"].split(" - WGI")[0] + " (WGI)",
                "value": f"{float(row['value']):.1f}",
                "sub": (f"{pd.Timestamp(row['as_of_date']).year} \N{MIDDLE DOT} 0\N{EN DASH}100, "
                        f"higher is better \N{MIDDLE DOT} reference"),
                "tone": "neutral",
            })
        _score_strip(cards)

        if wgi_latest_df.empty:
            st.caption("Governance indicators: not available for this country yet.")
        else:
            wgi_history_df = run_query(
                """
                SELECT idef.name, qo.value, qo.as_of_date
                FROM v_latest_quantitative_observations qo
                JOIN source_indicator_mappings sim ON qo.source_indicator_mapping_id = sim.id
                JOIN indicator_definitions idef ON sim.indicator_code = idef.code
                WHERE sim.source_code = 'WORLD_BANK_WGI' AND qo.country_code = ?
                ORDER BY qo.as_of_date ASC;
                """,
                (selected_country_code,)
            )
            if not wgi_history_df.empty:
                fig_wgi = go.Figure()
                for indicator_name, group in wgi_history_df.groupby("name"):
                    fig_wgi.add_trace(go.Scatter(
                        x=pd.to_datetime(group["as_of_date"]).dt.year,
                        y=group["value"].astype(float),
                        mode="lines+markers",
                        name=indicator_name.split(" - WGI")[0],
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
                "**The score** comes from the register's REGULATORY_RISK label, banded "
                "by the methodology's own table. It is still the workbook-transcribed "
                "value.\n\n"
                "**The WGI figures** are the World Bank's absolute governance scores, "
                "0\N{EN DASH}100 \N{EM DASH} reference only, not yet part of the composite "
                "(bands pending), and never drawn on the same axis as the 1\N{EN DASH}5 "
                "risk scores.")

        with st.expander("About these indicators", expanded=False):
            st.markdown(
                "**Worldwide Governance Indicators** (World Bank), on the absolute "
                "0\u2013100 governance-score scale \u2014 higher is better.\n\n"
                "\u2022 **Regulatory Quality** \u2014 perceptions of the government's ability "
                "to formulate and implement sound policies and regulations that permit "
                "and promote private sector development.\n"
                "\u2022 **Rule of Law** \u2014 confidence in and abidance by the rules of "
                "society: contract enforcement, property rights, the police and "
                "courts.\n"
                "\u2022 **Political Stability and Absence of Violence** \u2014 likelihood of "
                "political instability or politically motivated violence.\n\n"
                "**NOT a percentile.** The World Bank retired the percentile-rank codes "
                "in its 2025 methodology revision and replaced them with absolute "
                "scores over the same 0\u2013100 range \u2014 a different scale that happens "
                "to look identical. These are ingested for reference and are not yet "
                "scored: the register's REGULATORY_RISK bands are keyed to qualitative "
                "labels, and feeding an absolute score into a label table would match "
                "the wrong row."
            )

    # ---- Expropriation: flag AND events, one section ----------------------
    # One subject: the events are the evidence, the flag is the assertion
    # derived from them, and reading either without the other misleads.
    with tab_exp:
        _conn = get_db_connection()
        try:
            suggested_flag = compute_suggested_flag(
                _conn, selected_country_code, datetime.date.today())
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
            SELECT event_date, instrument, target, compensation_status,
                   arbitration_status, arbitration_outcome, source_citation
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
             "sub": (f"as of {current_flag_df['as_of_date'].values[0]} \N{MIDDLE DOT} "
                     f"officer-confirmed" if asserted is not None
                     else "no flag confirmed yet"),
             # Red when set: the one flag on the profile that should grab
             # attention first.
             "tone": "input" if asserted else ("ok" if asserted is False else "neutral")},
            {"title": "Computed suggestion",
             "value": "Yes" if suggested_flag else "No",
             "sub": "from logged events, last 10 years \N{MIDDLE DOT} a suggestion only",
             "tone": "neutral"},
            {"title": "Logged events",
             "value": str(len(events_df)),
             "sub": "the evidence behind the suggestion",
             "tone": "neutral"},
        ])
        st.info("**Manual entry \N{EM DASH} not from any source.** This value is set by an "
                "analyst; there is no feed for it. Every change is recorded in the "
                "Change Log and can be undone there.")

        if asserted is not None:
            if asserted != suggested_flag:
                st.warning(
                    f"**The confirmed flag differs from the computed suggestion.** "
                    f"Register says {'Yes' if asserted else 'No'}, the events suggest "
                    f"{'Yes' if suggested_flag else 'No'}. That is legitimate \N{EM DASH} an "
                    "officer may know something the event log does not \N{EM DASH} but the "
                    "reason belongs in the notes."
                )
            notes = current_flag_df["notes"].values[0]
            if notes:
                st.caption(f"Notes: {notes}")

        with st.expander(f"Logged events ({len(events_df)}) \N{EM DASH} the evidence "
                         f"behind the suggestion", expanded=False):
            if events_df.empty:
                st.caption("No events logged for this country.")
            else:
                st.dataframe(events_df, width="stretch", hide_index=True)

        st.markdown("---")
        tab_flag, tab_event = st.tabs(["Confirm the flag", "Log an event"])

        with tab_flag:
            with st.form("expropriation_flag_form"):
                flag_choice = st.radio("Expropriation in the last 10 years?",
                                       ["No", "Yes"], horizontal=True)
                flag_as_of = st.date_input("As-of date", datetime.date.today())
                flag_notes = st.text_area(
                    "Notes",
                    placeholder="Required if this differs from the computed suggestion...")
                if st.form_submit_button("Save flag"):
                    diverges = (flag_choice == "Yes") != suggested_flag
                    if diverges and not flag_notes.strip():
                        st.error("Notes are required when the flag differs from the "
                                 "computed suggestion.")
                    else:
                        run_command(
                            """
                            INSERT INTO expropriation_flags
                              (country_code, flag, notes, as_of_date, created_by)
                            VALUES (?, ?, ?, ?, ?);
                            """,
                            (selected_country_code, flag_choice == "Yes",
                             flag_notes if flag_notes.strip() else None,
                             flag_as_of, ANALYST_ID),
                        )
                        st.success(f"Flag saved ({flag_choice}) as of {flag_as_of}.")
                        st.rerun()

        with tab_event:
            with st.form("expropriation_event_form"):
                event_date = st.date_input("Event date", datetime.date.today())
                instrument = st.text_input("Instrument / asset expropriated",
                                           placeholder="e.g. oil pipeline, port facility")
                target = st.text_input("Target (company / owner affected)",
                                       placeholder="e.g. XYZ Energy Corp")
                compensation_status = st.selectbox(
                    "Compensation status", ["NONE", "PARTIAL", "FULL", "DISPUTED"])
                arbitration_status = st.selectbox(
                    "Arbitration status", ["NONE", "PENDING", "CONCLUDED"])
                arbitration_outcome = st.text_input(
                    "Arbitration outcome / notes", placeholder="e.g. ICSID award pending")
                source_citation = st.text_input(
                    "Source citation (required)",
                    placeholder="e.g. Reuters, 2024-03-01, https://...")
                if st.form_submit_button("Log event"):
                    if not instrument.strip():
                        st.error("Instrument is required.")
                    elif not source_citation.strip():
                        st.error("Source citation is required — this event feeds the "
                                 "flag's computed suggestion and must be traceable.")
                    else:
                        run_command(
                            """
                            INSERT INTO expropriation_events
                              (country_code, event_date, instrument, target,
                               compensation_status, arbitration_status,
                               arbitration_outcome, source_citation, created_by)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                            """,
                            (selected_country_code, event_date, instrument,
                             target.strip() or None, compensation_status,
                             arbitration_status, arbitration_outcome.strip() or None,
                             source_citation, ANALYST_ID),
                        )
                        st.success(f"Event logged for {event_date}.")
                        st.rerun()

    # ---- Transfer & Repatriation ----------------------------------------
    #
    # The one dimension SPEC.md says will always be analyst judgment and
    # never an external source, so it has no ingestion and no cross-check.


    with tab_rep:
        tr_df = run_query(
            """
            SELECT as_of_date, value, justification
            FROM v_latest_analyst_assessments
            WHERE country_code = ? AND indicator_code = 'TRANSFER_REPATRIATION'
            ORDER BY as_of_date DESC LIMIT 1;
            """,
            (selected_country_code,)
        )
        # ---- 1. SCORE FIRST ----------------------------------------------
        _score_strip([
            {"title": "Transfer & repatriation score",
             "value": (f"{tr_df['value'].values[0]} / 5" if not tr_df.empty
                       else "\N{EM DASH}"),
             "sub": ("5 = best, lowest risk \N{MIDDLE DOT} analyst judgment"
                     if not tr_df.empty else "not assessed for this market yet"),
             # An unassessed market is flagged for input, like reserves.
             "tone": "score" if not tr_df.empty else "input"},
            {"title": "Last assessed",
             "value": (str(tr_df["as_of_date"].values[0]) if not tr_df.empty
                       else "\N{EM DASH}"),
             "sub": "by an analyst \N{MIDDLE DOT} no external source exists",
             "tone": "neutral"},
        ])
        st.info("**Manual entry \N{EM DASH} not from any source.** This value is set by an "
                "analyst; there is no feed for it. Every change is recorded in the "
                "Change Log and can be undone there.")
        if not tr_df.empty and tr_df["justification"].values[0]:
            st.caption(f"Rationale: {tr_df['justification'].values[0]}")
        st.caption(
            "Analyst judgment by design \N{EM DASH} there is no external source for this "
            "dimension and none is expected."
        )
        with st.form("transfer_repatriation_form"):
            tr_val = str(st.selectbox("Risk score (5 = best / lowest risk)",
                                      [5, 4, 3, 2, 1]))
            tr_date = st.date_input("As-of date", datetime.date.today(), key="tr_date")
            tr_just = st.text_area("Justification (required)",
                                   placeholder="Explain the rationale...")
            if st.form_submit_button("Save assessment"):
                if not tr_just.strip():
                    st.error("Justification is mandatory — it is the audit trail.")
                else:
                    # ONE insert. The old Entry Center form wrote a placeholder
                    # row and then the real one (SPEC.md, "Known issues"),
                    # leaving two rows per submission.
                    run_command(
                        """
                        INSERT INTO analyst_assessments
                          (country_code, indicator_code, as_of_date, value,
                           justification, analyst_id)
                        VALUES (?, 'TRANSFER_REPATRIATION', ?, ?, ?, ?);
                        """,
                        (selected_country_code, tr_date, tr_val, tr_just, ANALYST_ID),
                    )
                    st.success(f"Saved Transfer & Repatriation = {tr_val} as of {tr_date}.")
                    st.rerun()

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
            with st.expander("📈 Historical Risk Trend", expanded=False):
                history_df = run_query(
                    """
                    SELECT as_of_date, overall_score 
                    FROM composite_scores
                    WHERE country_code = ? AND methodology_version = ?
                    ORDER BY as_of_date ASC;
                    """,
                    (selected_country_code, selected_methodology)
                )

                if not history_df.empty:
                    fig_trend = go.Figure()
                    fig_trend.add_trace(go.Scatter(
                        # SQLite returns as_of_date as an ISO string; without this
                        # plotly would treat the axis as categorical labels rather
                        # than dates, spacing unevenly-dated scores evenly.
                        x=pd.to_datetime(history_df["as_of_date"]),
                        y=history_df["overall_score"],
                        mode='lines+markers',
                        name='Composite Score',
                        line=dict(color='#5858cf', width=3),
                        marker=dict(size=8)
                    ))
                    fig_trend.update_layout(
                        title="Risk Level Profile over Time",
                        xaxis_title="As-Of Date",
                        yaxis_title="Overall Score",
                        yaxis=dict(range=[1, 5]),
                        template=PLOTLY_TEMPLATE
                    )
                    st.plotly_chart(fig_trend, width="stretch")
                else:
                    st.info("No historical trends available.")



elif page == "Change Log":
    st.title("\N{CLIPBOARD} Change Log")

    log_country = st.selectbox(
        "Country",
        options=list(countries_df["iso_code"]),
        format_func=lambda x: countries_df[countries_df["iso_code"] == x]["name"].values[0],
        index=(list(countries_df["iso_code"]).index(selected_country_code)
               if selected_country_code in list(countries_df["iso_code"]) else 0),
        key="changelog_country",
    )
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
        active = sum(1 for e in entries if not e.get("voided_at"))
        st.caption(f"{len(entries)} entries \N{EM DASH} {active} active"
                   + (f", {len(entries) - active} undone" if len(entries) - active else ""))

        for e in entries:
            voided = bool(e.get("voided_at"))
            head = (f"{'\N{CROSS MARK} ' if voided else ''}{e['kind']} \N{BULLET} "
                    f"{e['subject']} \N{BULLET} {str(e.get('created_at'))[:19]}")
            with st.container(border=True):
                cols = st.columns([5, 1])
                with cols[0]:
                    st.markdown(f"**{head}**")
                    old, new = e.get("old_value"), e.get("new_value")
                    if old is not None and str(old) != "None":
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
                            st.success("Undone. The value it replaced is effective again.")
                            st.rerun()
                    else:
                        if st.button("Redo", key=f"redo_{e['table']}_{e['id']}",
                                     width="stretch"):
                            run_command(
                                f"UPDATE {e['table']} SET voided_at = NULL, "
                                f"voided_by = NULL WHERE id = ?;",
                                (e["id"],),
                            )
                            st.success("Restored.")
                            st.rerun()

elif page == "Data Ingestion Audit":
    st.title("🗄️ Ingestion Logging & Ingestor Trigger")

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
             "GDP growth and inflation, annual."),
            ("World Bank WGI",
             "backend.ingestion.wgi", "WGIIngestor",
             "WORLD_BANK_WGI", "observations",
             "Governance scores, annual. Reference only - not in the composite."),
            ("Oxford Economics",
             "backend.ingestion.oxford_economics", "OxfordEconomicsIngestor",
             "OXFORD_ECONOMICS", "observations",
             "FX reserves in months of import cover, quarterly. Needs OE_API_KEY in .env."),
            ("TradingEconomics",
             "backend.ingestion.trading_economics", "TradingEconomicsRatingsIngestor",
             "TRADING_ECONOMICS", "ratings",
             "Sovereign ratings, S&P and Moody's only - no Fitch."),
            ("IMF",
             "backend.ingestion.imf_il", "ImfInternationalLiquidityIngestor",
             "IMF_IL", "observations",
             "FX reserves in US\\$, monthly. Free, no key. Cross-checks Oxford; "
             "20 of 27 markets."),
            ("IMF FX",
             "backend.ingestion.imf_er", "ImfExchangeRateIngestor",
             "IMF_ER", "observations",
             "Exchange rates, monthly, all 27. Feeds the volatility measure."),
            ("Frankfurter",
             "backend.ingestion.frankfurter", "FrankfurterIngestor",
             "FRANKFURTER", "observations",
             "Exchange rates, DAILY, 86 central banks. PRIMARY FX source - its "
             "daily publication is what makes the volatility measure possible."),
            ("FRED",
             "backend.ingestion.fred", "FredIngestor",
             "FRED", "observations",
             "Ready-made months of cover (IMF AFRREO, goods AND services) for 43 "
             "markets, plus reserves and imports for 8. Per-country series ids. "
             "Needs FRED_API_KEY in .env."),
            ("TradingEconomics macro",
             "backend.ingestion.trading_economics_macro", "TradingEconomicsMacroIngestor",
             "TRADING_ECONOMICS_MACRO", "observations",
             "Reserves (21 markets) and imports of goods (46), stored as published "
             "in each market's own currency. Display only. Scraped."),
            ("IMF DataMapper",
             "backend.ingestion.imf_datamapper", "ImfDataMapperIngestor",
             "IMF_DATAMAPPER", "observations",
             "The IMF's own Reserve/(Import/12) ratio, annual, 9 markets. "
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
            SELECT 'TRADING_ECONOMICS',
                   COUNT(DISTINCT country_code) FROM sovereign_rating_observations;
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
