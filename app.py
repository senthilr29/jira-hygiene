"""Streamlit UI for Vendasta team dashboards (sprint hygiene + open epics).

Run with:  ./venv/bin/streamlit run app.py
"""

import re
from collections import Counter, defaultdict
from datetime import datetime

import pandas as pd
import streamlit as st

QUARTER_LABEL_PATTERN = re.compile(r"^([A-Z]+)-(Q[1-4])$", re.IGNORECASE)

QUARTER_STYLE = {
    "Q1": ("#0747A6", "#DEEBFF"),
    "Q2": ("#006644", "#DCFCE7"),
    "Q3": ("#FF8B00", "#FFF4E6"),
    "Q4": ("#5243AA", "#EAE6FF"),
}


def extract_quarter(labels):
    for lbl in labels or []:
        m = QUARTER_LABEL_PATTERN.match(lbl)
        if m:
            return m.group(2).upper()
    return None


def quarter_badge(quarter):
    fg, bg = QUARTER_STYLE.get(quarter, ("#172B4D", "#F4F5F7"))
    return (f"<span style='background:{bg};color:{fg};padding:4px 12px;border-radius:4px;"
            f"font-weight:700;font-size:12px;letter-spacing:0.5px'>"
            f"🎯 {quarter} GOAL</span>")


# Epic category — derived from labels.
# card_bg/card_border are the tints applied to the whole epic card.
EPIC_CATEGORY = {
    "engineering": {
        "label_match": "engn_epic",
        "color":       "#D45500",   # deep orange accent
        "bg":          "#FFE4B8",   # badge bg
        "card_bg":     "#FFEDD5",   # noticeably orange card
        "card_border": "#FB923C",
        "icon":        "⚙️",
        "name":        "Engineering",
    },
    "product": {
        "label_match": "Product-Roadmap",
        "color":       "#0747A6",   # deep Atlassian blue accent
        "bg":          "#B3D4FF",   # badge bg
        "card_bg":     "#DBE9FF",   # noticeably blue card
        "card_border": "#4C9AFF",
        "icon":        "📦",
        "name":        "Product",
    },
}


ENGINEERING_LABELS = {"engn-epic", "engn_epic", "engn epic"}


def extract_category(labels):
    """Any `engn-epic` variant → engineering. Everything else → product."""
    lower = {l.lower() for l in (labels or [])}
    if lower & ENGINEERING_LABELS:
        return "engineering"
    return "product"


def category_badge(category_key):
    cfg = EPIC_CATEGORY[category_key]
    return (f"<span style='background:{cfg['bg']};color:{cfg['color']};padding:4px 12px;"
            f"border-radius:4px;font-weight:700;font-size:12px;letter-spacing:0.5px'>"
            f"{cfg['icon']} {cfg['name'].upper()}</span>")

from jira_hygiene import (
    DOMAIN, EMAIL, TOKEN,
    adf_text, discover_custom_fields, scan_epics, scan_project,
)

st.set_page_config(page_title="Team Dashboard", page_icon="🧭", layout="wide",
                   initial_sidebar_state="collapsed")

# ====================================================================
# Atlassian-style theming — heavy CSS to hide Streamlit chrome
# ====================================================================
st.markdown(
    """
<style>
/* Hide Streamlit defaults */
#MainMenu, header[data-testid="stHeader"], footer { visibility: hidden; height: 0; }
.stDeployButton { display: none; }
[data-testid="stToolbar"] { display: none; }
[data-testid="stDecoration"] { display: none; }

/* Main container — tighter and full-width like a real app */
.main .block-container, [data-testid="stMain"] .block-container {
    padding-top: 0 !important;
    padding-left: 32px;
    padding-right: 32px;
    max-width: 1400px;
}

/* Atlassian color palette + typography */
html, body, [class*="css"], .stApp {
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Helvetica Neue", Arial, sans-serif !important;
    color: #172B4D;
    background: #FAFBFC;
}

/* Custom top nav bar */
.top-nav {
    background: #0747A6;
    color: white;
    padding: 12px 32px;
    margin: 0 -32px 24px -32px;
    display: flex;
    align-items: center;
    gap: 16px;
    box-shadow: 0 1px 3px rgba(9,30,66,0.13);
}
.top-nav-logo {
    font-size: 18px;
    font-weight: 700;
    letter-spacing: -0.3px;
}
.top-nav-sub {
    color: #B3D4FF;
    font-size: 13px;
}

/* Tabs — Atlassian "underline tab" style */
.stTabs [data-baseweb="tab-list"] {
    gap: 0;
    border-bottom: 2px solid #DFE1E6;
    padding-bottom: 0;
    margin-bottom: 18px;
}
.stTabs [data-baseweb="tab"] {
    height: 44px;
    padding: 0 16px;
    font-weight: 600;
    font-size: 14px;
    color: #5E6C84;
    background: transparent !important;
    border-radius: 0;
}
.stTabs [aria-selected="true"] {
    color: #0052CC !important;
    border-bottom: 2px solid #0052CC !important;
    margin-bottom: -2px;
}
.stTabs [data-baseweb="tab-highlight"] { background: transparent !important; }

/* Buttons — Atlassian primary */
.stButton > button[kind="primary"] {
    background: #0052CC;
    color: white;
    border: none;
    border-radius: 3px;
    font-weight: 500;
    box-shadow: none;
}
.stButton > button[kind="primary"]:hover { background: #0747A6; }
.stButton > button {
    background: #F4F5F7;
    color: #172B4D;
    border: none;
    border-radius: 3px;
    font-weight: 500;
}
.stButton > button:hover { background: #DFE1E6; }

/* Inputs */
.stSelectbox > div > div, .stTextInput > div > div > input {
    background: white;
    border: 2px solid #DFE1E6;
    border-radius: 3px;
}
.stSelectbox label, .stTextInput label, .stMultiSelect label {
    color: #172B4D !important;
    font-weight: 600 !important;
    font-size: 13px !important;
    margin-bottom: 2px !important;
}
/* Make the currently-selected dropdown value clearly readable */
.stSelectbox [data-baseweb="select"] > div {
    color: #172B4D !important;
    font-weight: 500 !important;
}

/* Headings */
h1, h2, h3, h4 { color: #172B4D !important; font-weight: 600 !important; letter-spacing: -0.3px; }
h3 { font-size: 18px !important; }
h4 { font-size: 15px !important; color: #5E6C84 !important; }

/* Captions */
.stCaption, [data-testid="stCaptionContainer"] {
    color: #6B778C !important;
    font-size: 12px !important;
}

/* Expanders look like Jira section toggles */
.stExpander {
    border: 1px solid #DFE1E6;
    border-radius: 3px;
    background: white;
}

/* DataFrame cleanup */
[data-testid="stDataFrame"] {
    border: 1px solid #DFE1E6;
    border-radius: 3px;
}
</style>
""",
    unsafe_allow_html=True,
)

# Custom top nav
st.markdown(
    f"""
<div class="top-nav">
  <div class="top-nav-logo">🧭 Team Dashboard</div>
  <div class="top-nav-sub">{DOMAIN} • Redmagic + Scheduling</div>
</div>
""",
    unsafe_allow_html=True,
)

# Two teams, mapped to Jira project keys.
TEAMS = [
    {"label": "Redmagic", "project": "REP", "icon": "🔴"},
    {"label": "Scheduling", "project": "VS", "icon": "📅"},
]


# ====================================================================
# Caching wrappers
# ====================================================================

@st.cache_data(ttl=300, show_spinner="Fetching sprint hygiene from Jira…")
def run_hygiene():
    sprint_f, points_f, ac_f = discover_custom_fields()
    reports = {t["project"]: scan_project(t["project"], sprint_f, points_f, ac_f) for t in TEAMS}
    return reports, datetime.now()


@st.cache_data(ttl=300, show_spinner="Fetching open epics from Jira…")
def run_epics(project_key):
    return scan_epics(project_key), datetime.now()


# ====================================================================
# Shared helpers
# ====================================================================

def jira_link(key):
    return f"https://{DOMAIN}/browse/{key}"


def humanize(seconds):
    if seconds < 60:
        return f"{int(seconds)}s ago"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    return f"{int(seconds // 3600)}h ago"


def assignee_name(field_value):
    if not field_value:
        return "Unassigned"
    return field_value.get("displayName") or "Unassigned"


def refresh_bar(label, fetched_at, key):
    age = (datetime.now() - fetched_at).total_seconds()
    info, btn = st.columns([5, 1])
    with info:
        st.markdown(
            f"<div style='padding:8px 14px;background:white;border:1px solid #DFE1E6;border-radius:3px;font-size:12px;color:#5E6C84'>"
            f"🕒 {label} fetched <strong style='color:#172B4D'>{humanize(age)}</strong> "
            f"at {fetched_at.strftime('%H:%M:%S')}"
            f"</div>",
            unsafe_allow_html=True,
        )
    with btn:
        if st.button("🔄 Re-run", type="primary", use_container_width=True, key=key):
            st.cache_data.clear()
            st.rerun()


# ====================================================================
# Hygiene view (existing, refactored per-team)
# ====================================================================

ACTION_GROUPS = [
    {"title": "Needs an owner", "emoji": "🚨", "color": "red",
     "blurb": "Assign these before the next standup.",
     "match": {"Unassigned"}},
    {"title": "Missing acceptance criteria", "emoji": "📝", "color": "orange",
     "blurb": "Stories and Tasks without AC — devs can't start with confidence.",
     "match": {"No acceptance criteria"}},
    {"title": "Missing estimates", "emoji": "📏", "color": "orange",
     "blurb": "No story points (Stories) or hours (Tasks / Spikes / RFCs).",
     "match": {"No story points", "No hours estimate"}},
    {"title": "Weak descriptions", "emoji": "📄", "color": "blue",
     "blurb": "Descriptions are missing or look templated.",
     "match": {"Missing/weak description"}},
    {"title": "No parent / epic", "emoji": "🔗", "color": "blue",
     "blurb": "Stories / Tasks not linked to a parent or epic.",
     "match": {"No parent/epic"}},
]


def render_hygiene_section(group, flagged_rows):
    matched = [r for r in flagged_rows if group["match"] & set(r["problems"])]
    if not matched:
        return

    badge_bg = {"red": "#fee2e2", "orange": "#fef3c7", "blue": "#dbeafe"}[group["color"]]
    badge_fg = {"red": "#991b1b", "orange": "#92400e", "blue": "#1e40af"}[group["color"]]
    st.markdown(
        f"<div style='display:flex;align-items:center;gap:8px;margin-top:8px;'>"
        f"<span style='font-size:22px'>{group['emoji']}</span>"
        f"<span style='font-size:18px;font-weight:600'>{group['title']}</span>"
        f"<span style='background:{badge_bg};color:{badge_fg};padding:2px 10px;border-radius:12px;font-size:13px;font-weight:600'>"
        f"{len(matched)}</span></div>",
        unsafe_allow_html=True,
    )
    st.caption(group["blurb"])

    by_assignee = defaultdict(list)
    for r in matched:
        by_assignee[r["assignee"]].append(r)
    for assignee, items in sorted(by_assignee.items(), key=lambda kv: -len(kv[1])):
        label = f"**🔴 Unassigned** · {len(items)} ticket{'s' if len(items) != 1 else ''}" \
            if assignee == "Unassigned" else \
            f"**{assignee}** · {len(items)} ticket{'s' if len(items) != 1 else ''}"
        with st.expander(label, expanded=(len(by_assignee) <= 3)):
            for r in items:
                summary = r["summary"][:60] + ("…" if len(r["summary"]) > 60 else "")
                st.markdown(f"- [**{r['key']}**]({jira_link(r['key'])}) · _{r['assignee']}_ — {summary}")


def render_hygiene_for_team(project_key):
    reports, fetched_at = run_hygiene()
    refresh_bar("Sprint hygiene", fetched_at, key=f"refresh_hyg_{project_key}")
    report = reports[project_key]

    rows = report["rows"]
    flagged = [r for r in rows if r["problems"]]
    clean = len(rows) - len(flagged)
    pct_clean = round(100 * clean / len(rows)) if rows else 0

    st.markdown(f"#### {report['sprint']}")

    if not flagged:
        st.success(f"🎉 All {len(rows)} tickets in this sprint are clean. Nothing to action.")
        return

    unassigned = sum(1 for r in flagged if "Unassigned" in r["problems"])
    no_ac = sum(1 for r in flagged if "No acceptance criteria" in r["problems"])
    no_est = sum(1 for r in flagged if {"No story points", "No hours estimate"} & set(r["problems"]))
    headline_parts = []
    if unassigned:
        headline_parts.append(f"**{unassigned} unassigned**")
    if no_ac:
        headline_parts.append(f"**{no_ac} missing AC**")
    if no_est:
        headline_parts.append(f"**{no_est} without estimates**")
    headline = ", ".join(headline_parts) or f"**{len(flagged)} tickets need attention**"

    skipped = report.get("skipped", 0)
    ignored = f" • ignored {skipped} won't-do" if skipped else ""

    st.markdown(
        f"<div style='background:#fef9c3;padding:14px 18px;border-radius:8px;border-left:4px solid #ca8a04;font-size:15px'>"
        f"📋 This sprint has {headline}. "
        f"<span style='color:#666'>({clean} of {len(rows)} clean — {pct_clean}%{ignored})</span>"
        f"</div>",
        unsafe_allow_html=True,
    )
    st.write("")
    for g in ACTION_GROUPS:
        render_hygiene_section(g, flagged)

    with st.expander("See all flagged tickets in one table", expanded=False):
        df = pd.DataFrame([{
            "Key": r["key"], "Type": r["type"], "Assignee": r["assignee"],
            "Summary": r["summary"], "Issues": " • ".join(r["problems"]),
            "Open": jira_link(r["key"]),
        } for r in flagged])
        st.dataframe(
            df,
            column_config={
                "Open": st.column_config.LinkColumn("Open", display_text="↗"),
                "Summary": st.column_config.TextColumn("Summary", width="large"),
            },
            use_container_width=True, hide_index=True,
        )
        st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8"),
                           file_name=f"hygiene_{project_key}.csv",
                           mime="text/csv", key=f"csv_{project_key}")


# ====================================================================
# Epic Tracking view
# ====================================================================

# Map a Jira statusCategory.key to a (bg, fg, label) tuple.
CATEGORY_STYLE = {
    "new":           ("#e2e8f0", "#334155", "To Do"),
    "indeterminate": ("#dbeafe", "#1e40af", "In Progress"),
    "done":          ("#dcfce7", "#166534", "Done"),
    "undefined":     ("#f1f5f9", "#475569", "Unknown"),
}


def category_style(status_field):
    if not status_field:
        return CATEGORY_STYLE["undefined"]
    cat = (status_field.get("statusCategory") or {}).get("key") or "undefined"
    return CATEGORY_STYLE.get(cat, CATEGORY_STYLE["undefined"])


def chip(label, bg, fg, weight=600, size=12):
    return (f"<span style='background:{bg};color:{fg};padding:3px 12px;border-radius:12px;"
            f"font-size:{size}px;font-weight:{weight};margin-right:6px;display:inline-block'>{label}</span>")


def progress_bar(done, in_progress, todo, total):
    if total == 0:
        return ""
    pct_done = round(100 * done / total)
    pct_ip = round(100 * in_progress / total)
    pct_todo = 100 - pct_done - pct_ip
    return (
        f"<div style='background:#e2e8f0;border-radius:8px;height:10px;overflow:hidden;display:flex'>"
        f"<div style='background:#16a34a;width:{pct_done}%' title='{done} done'></div>"
        f"<div style='background:#2563eb;width:{pct_ip}%' title='{in_progress} in progress'></div>"
        f"<div style='background:#cbd5e1;width:{pct_todo}%' title='{todo} to do'></div>"
        f"</div>"
    )


def render_epic_card(epic, children):
    f = epic["fields"]
    status_name = (f.get("status") or {}).get("name", "Unknown")
    bg, fg, _ = category_style(f.get("status"))

    assignee = assignee_name(f.get("assignee"))
    priority = (f.get("priority") or {}).get("name", "—")
    updated = (f.get("updated") or "")[:10]
    created = (f.get("created") or "")[:10]
    duedate = f.get("duedate") or "—"
    quarter = extract_quarter(f.get("labels"))
    category_key = extract_category(f.get("labels"))

    desc_text = adf_text(f.get("description")).strip()
    desc_preview = (desc_text[:280] + ("…" if len(desc_text) > 280 else "")) if desc_text else ""

    # Categorize children by status category
    done = ip = todo = 0
    by_status_name = Counter()
    for c in children:
        sf = c["fields"].get("status") or {}
        cat = (sf.get("statusCategory") or {}).get("key", "undefined")
        if cat == "done":
            done += 1
        elif cat == "indeterminate":
            ip += 1
        else:
            todo += 1
        by_status_name[sf.get("name", "Unknown")] += 1

    total = len(children)
    pct = round(100 * done / total) if total else 0

    # Category tints the whole card; quarter still adds an accent border if no category.
    if category_key:
        cfg = EPIC_CATEGORY[category_key]
        card_bg = cfg["card_bg"]
        card_border_width = "2px"
        card_border = cfg["card_border"]
        left_accent = f"border-left:8px solid {cfg['color']};"
    else:
        card_bg = "white"
        card_border_width = "1px"
        card_border = "#DFE1E6"
        left_accent = ""
        if quarter:
            q_fg, _ = QUARTER_STYLE.get(quarter, ("#172B4D", "#F4F5F7"))
            left_accent = f"border-left:5px solid {q_fg};"

    card_html = f"""
<div style="background:{card_bg};border:{card_border_width} solid {card_border};{left_accent}border-radius:10px;padding:18px 22px;margin-bottom:14px;box-shadow:0 1px 2px rgba(0,0,0,0.04)">
  <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;gap:8px;flex-wrap:wrap">
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
      <a href="{jira_link(epic['key'])}" target="_blank" style="font-family:ui-monospace,monospace;font-weight:600;color:#0f172a;text-decoration:none;font-size:13px;border:1px solid #e2e8f0;padding:2px 8px;border-radius:6px;background:white">{epic['key']} ↗</a>
      {category_badge(category_key) if category_key else ""}
      {quarter_badge(quarter) if quarter else ""}
    </div>
    <div>{chip(status_name, bg, fg)}</div>
  </div>
  <div style="font-size:17px;font-weight:600;color:#0f172a;line-height:1.35;margin-bottom:8px">
    <a href="{jira_link(epic['key'])}" target="_blank" style="color:inherit;text-decoration:none">{f.get('summary', '')}</a>
  </div>
"""

    if desc_preview:
        card_html += (
            f"<div style='color:#475569;font-size:13.5px;line-height:1.5;margin-bottom:12px'>{desc_preview}</div>"
        )

    card_html += f"""
  <div style="display:flex;flex-wrap:wrap;gap:18px;color:#475569;font-size:13px;margin-bottom:14px">
    <span><strong style='color:#0f172a'>Owner:</strong> {assignee}</span>
    <span><strong style='color:#0f172a'>Priority:</strong> {priority}</span>
    <span><strong style='color:#0f172a'>Updated:</strong> {updated}</span>
    <span><strong style='color:#0f172a'>Due:</strong> {duedate}</span>
  </div>
"""

    if total == 0:
        card_html += (
            "<div style='color:#94a3b8;font-size:13px;font-style:italic'>📭 No child tickets yet.</div>"
        )
    else:
        # Progress bar + summary line
        card_html += f"""
  <div style="display:flex;align-items:center;gap:14px;margin-bottom:10px">
    <div style="flex:1">{progress_bar(done, ip, todo, total)}</div>
    <div style="font-size:13px;color:#0f172a;font-weight:600;white-space:nowrap">{done}/{total} done · {pct}%</div>
  </div>
"""
        # Status chips with counts
        chips_html = ""
        for name, n in sorted(by_status_name.items(), key=lambda kv: -kv[1]):
            cat_bg, cat_fg, _ = category_style({"statusCategory": _category_for_status_name(name, children)})
            chips_html += chip(f"{n} · {name}", cat_bg, cat_fg)
        card_html += f"<div style='margin-bottom:6px'>{chips_html}</div>"

    card_html += "</div>"

    st.html(card_html)

    if total > 0:
        with st.expander(f"📋 View {total} child tickets"):
            df = pd.DataFrame([{
                "Key": c["key"],
                "Type": (c["fields"].get("issuetype") or {}).get("name", ""),
                "Status": (c["fields"].get("status") or {}).get("name", ""),
                "Assignee": assignee_name(c["fields"].get("assignee")),
                "Summary": c["fields"].get("summary", ""),
                "Open": jira_link(c["key"]),
            } for c in children])
            st.dataframe(
                df,
                column_config={
                    "Open": st.column_config.LinkColumn("Open in Jira", display_text="↗"),
                    "Summary": st.column_config.TextColumn("Summary", width="large"),
                },
                use_container_width=True, hide_index=True,
            )


def _category_for_status_name(name, children):
    """Find a child whose status name matches and return its statusCategory dict."""
    for c in children:
        sf = c["fields"].get("status") or {}
        if sf.get("name") == name:
            return sf.get("statusCategory") or {}
    return {}


def epic_group_order(epic):
    """Sort key: Product Q1 → Q2 → Q3 → Q4 → Product (no quarter) → Engineering."""
    labels = epic["fields"].get("labels") or []
    cat = extract_category(labels)
    if cat == "engineering":
        return 5
    qtr = extract_quarter(labels)
    if qtr:
        return int(qtr[1]) - 1   # Q1→0, Q2→1, Q3→2, Q4→3
    return 4                     # Product without a quarter label


def render_epics_for_team(project_key):
    data, fetched_at = run_epics(project_key)
    refresh_bar("Epic data", fetched_at, key=f"refresh_epics_{project_key}")

    epics = list(data["epics"])
    # Stable sort: first by updated desc (newest within group), then by group order.
    epics.sort(key=lambda e: e["fields"].get("updated") or "", reverse=True)
    epics.sort(key=epic_group_order)
    children_by_epic = data["children"]

    if not epics:
        st.info("No open epics for this team.")
        return

    total_children = sum(len(v) for v in children_by_epic.values())
    total_done = 0
    for kids in children_by_epic.values():
        for c in kids:
            if ((c["fields"].get("status") or {}).get("statusCategory") or {}).get("key") == "done":
                total_done += 1
    in_progress_epics = sum(
        1 for e in epics
        if ((e["fields"].get("status") or {}).get("statusCategory") or {}).get("key") == "indeterminate"
    )

    # Summary header
    pct_overall = round(100 * total_done / total_children) if total_children else 0
    st.html(
        f"""<div style="background:linear-gradient(135deg,#f8fafc 0%,#f1f5f9 100%);border:1px solid #e2e8f0;border-radius:10px;padding:18px 22px;margin-bottom:18px"><div style="display:flex;gap:36px;flex-wrap:wrap"><div><div style='color:#64748b;font-size:12px;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px'>Open epics</div><div style='font-size:26px;font-weight:700;color:#0f172a'>{len(epics)}</div></div><div><div style='color:#64748b;font-size:12px;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px'>In progress</div><div style='font-size:26px;font-weight:700;color:#2563eb'>{in_progress_epics}</div></div><div><div style='color:#64748b;font-size:12px;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px'>Total children</div><div style='font-size:26px;font-weight:700;color:#0f172a'>{total_children}</div></div><div><div style='color:#64748b;font-size:12px;text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px'>Children done</div><div style='font-size:26px;font-weight:700;color:#16a34a'>{total_done} ({pct_overall}%)</div></div></div></div>"""
    )

    # Filters
    f1, f2, f3, f4, f5 = st.columns([1.4, 1.4, 1.2, 1.4, 2])
    with f1:
        cat_options = ["All categories", "Engineering only", "Product only"]
        cat_filter = st.selectbox("⚙️ Category", cat_options, key=f"epic_cat_{project_key}")
    with f2:
        quarters_present = sorted({extract_quarter(e["fields"].get("labels")) for e in epics if extract_quarter(e["fields"].get("labels"))})
        quarter_options = ["All quarters", "Quarterly goals only"] + [f"{q} only" for q in quarters_present]
        quarter_filter = st.selectbox("🎯 Quarter", quarter_options, key=f"epic_qtr_{project_key}")
    with f3:
        statuses = ["All statuses"] + sorted({(e["fields"].get("status") or {}).get("name", "") for e in epics})
        status_filter = st.selectbox("📊 Status", statuses, key=f"epic_status_{project_key}")
    with f4:
        owners = ["All owners"] + sorted({assignee_name(e["fields"].get("assignee")) for e in epics})
        owner_filter = st.selectbox("👤 Owner", owners, key=f"epic_owner_{project_key}")
    with f5:
        search = st.text_input("🔎 Search", key=f"epic_search_{project_key}",
                               placeholder="Type to search epic titles…")

    visible = epics
    if cat_filter == "Engineering only":
        visible = [e for e in visible if extract_category(e["fields"].get("labels")) == "engineering"]
    elif cat_filter == "Product only":
        visible = [e for e in visible if extract_category(e["fields"].get("labels")) == "product"]

    if quarter_filter == "Quarterly goals only":
        visible = [e for e in visible if extract_quarter(e["fields"].get("labels"))]
    elif quarter_filter.endswith(" only"):
        q = quarter_filter.split(" ")[0]
        visible = [e for e in visible if extract_quarter(e["fields"].get("labels")) == q]
    if status_filter != "All statuses":
        visible = [e for e in visible if (e["fields"].get("status") or {}).get("name") == status_filter]
    if owner_filter != "All owners":
        visible = [e for e in visible if assignee_name(e["fields"].get("assignee")) == owner_filter]
    if search:
        s = search.lower()
        visible = [e for e in visible if s in (e["fields"].get("summary") or "").lower()]

    st.caption(f"Showing {len(visible)} of {len(epics)} epics")

    for epic in visible:
        render_epic_card(epic, children_by_epic.get(epic["key"], []))


# ====================================================================
# Header + top-level tabs
# ====================================================================

if not EMAIL or not TOKEN:
    st.error("JIRA_EMAIL and JIRA_API_TOKEN must be set in .env")
    st.stop()

team_tabs = st.tabs([f"{t['icon']} {t['label']}" for t in TEAMS])

for tab, team in zip(team_tabs, TEAMS):
    with tab:
        view_tabs = st.tabs(["🧹 Sprint Hygiene", "📊 Epic Tracking"])
        with view_tabs[0]:
            render_hygiene_for_team(team["project"])
        with view_tabs[1]:
            render_epics_for_team(team["project"])
