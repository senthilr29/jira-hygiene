"""Vendasta Team Dashboard — Linear-inspired Reflex app, wired to live Jira data."""

import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import reflex as rx

# Allow importing jira_hygiene.py from the parent directory.
sys.path.insert(0, str(Path(__file__).parent.parent))
import jira_hygiene as jh  # noqa: E402


# ====================================================================
# Design tokens (Linear-inspired)
# ====================================================================
BG_SIDEBAR   = "#1A1A1F"
BG_SIDEBAR_2 = "#222226"
BG_HOVER     = "#27272D"
BG_MAIN      = "#FAFAFA"
BG_CARD      = "#FFFFFF"

TEXT_INV     = "#FFFFFF"
TEXT_INV_MUT = "#A1A1AA"
TEXT_INV_DIM = "#71717A"
TEXT_FG      = "#09090B"
TEXT_MUTED   = "#71717A"
TEXT_DIM     = "#A1A1AA"

BORDER       = "#E4E4E7"
BORDER_DARK  = "#2E2E33"

ACCENT       = "#5E6AD2"
ACCENT_HOVER = "#4F5BC8"
ACCENT_GLOW  = "rgba(94,106,210,0.18)"
SUCCESS      = "#10B981"
WARN         = "#F59E0B"
DANGER       = "#EF4444"

ENG_FG       = "#A16207"
ENG_BG       = "#FEF3C7"
ENG_BORDER   = "#F59E0B"
QTR_FG       = "#3730A3"
QTR_BG       = "#E0E7FF"


TEAMS = [
    {"id": "redmagic",   "project": "REP", "label": "Redmagic",   "subtitle": "Reputation",        "icon": "flame"},
    {"id": "scheduling", "project": "VS",  "label": "Scheduling", "subtitle": "Vendasta Calendar", "icon": "calendar-days"},
]


# ====================================================================
# Helpers reused from the Streamlit app
# ====================================================================
import re

QUARTER_LABEL_PATTERN = re.compile(r"^([A-Z]+)-(Q[1-4])$", re.IGNORECASE)
ENGINEERING_LABELS = {"engn-epic", "engn_epic", "engn epic"}


def extract_quarter(labels):
    for lbl in labels or []:
        m = QUARTER_LABEL_PATTERN.match(lbl)
        if m:
            return m.group(2).upper()
    return ""


def extract_category(labels):
    lower = {l.lower() for l in (labels or [])}
    if lower & ENGINEERING_LABELS:
        return "engineering"
    return "product"


def epic_sort_key(epic_dict):
    cat = epic_dict["category"]
    if cat == "engineering":
        return 5
    q = epic_dict["quarter"]
    if q:
        return int(q[1]) - 1
    return 4


# ====================================================================
# Typed models for State
# ====================================================================
class EpicRowData(rx.PropsBase):
    key: str = ""
    title: str = ""
    summary_preview: str = ""
    category: str = "product"      # "engineering" | "product"
    quarter: str = ""              # "Q1"..."Q4" or ""
    status: str = ""
    is_in_progress: bool = False
    owner: str = "Unassigned"
    priority: str = "—"
    updated: str = ""
    done: int = 0
    in_progress: int = 0
    todo: int = 0
    total: int = 0
    pct: int = 0
    jira_url: str = ""


class HygieneTicketData(rx.PropsBase):
    key: str = ""
    type: str = ""
    assignee: str = ""
    summary: str = ""
    problems_str: str = ""
    jira_url: str = ""


class HygieneGroupAssigneeData(rx.PropsBase):
    assignee: str = ""
    count: int = 0
    tickets: list[HygieneTicketData] = []


class HygieneGroupData(rx.PropsBase):
    title: str = ""
    emoji: str = ""
    color: str = "blue"   # red | orange | blue
    blurb: str = ""
    total: int = 0
    by_assignee: list[HygieneGroupAssigneeData] = []


class TeamData(rx.PropsBase):
    project_key: str = ""
    sprint_name: str = ""
    # Hygiene summary
    total_tickets: int = 0
    clean_tickets: int = 0
    flagged_tickets: int = 0
    skipped: int = 0
    pct_clean: int = 0
    headline_unassigned: int = 0
    headline_no_ac: int = 0
    headline_no_estimate: int = 0
    hygiene_groups: list[HygieneGroupData] = []
    # Epics summary
    open_epics: int = 0
    in_progress_epics: int = 0
    total_children: int = 0
    children_done: int = 0
    pct_done: int = 0
    epics: list[EpicRowData] = []


EMPTY = TeamData()


# ====================================================================
# Action-group definitions for hygiene (matching Streamlit app)
# ====================================================================
HYGIENE_GROUPS_CFG = [
    {"title": "Needs an owner",             "emoji": "🚨",  "color": "red",
     "blurb": "Assign these before the next standup.",
     "match": {"Unassigned"}},
    {"title": "Missing acceptance criteria","emoji": "📝",  "color": "orange",
     "blurb": "Stories and Tasks without AC — devs can't start.",
     "match": {"No acceptance criteria"}},
    {"title": "Missing estimates",          "emoji": "📏",  "color": "orange",
     "blurb": "No story points (Stories) or hours (Tasks / Spikes / RFCs).",
     "match": {"No story points", "No hours estimate"}},
    {"title": "Weak descriptions",          "emoji": "📄",  "color": "blue",
     "blurb": "Descriptions missing or templated.",
     "match": {"Missing/weak description"}},
    {"title": "No parent / epic",           "emoji": "🔗",  "color": "blue",
     "blurb": "Stories / Tasks not linked to a parent or epic.",
     "match": {"No parent/epic"}},
]


def build_hygiene_groups(rows, jira_domain):
    groups = []
    for cfg in HYGIENE_GROUPS_CFG:
        matched = [r for r in rows if r["problems"] and cfg["match"] & set(r["problems"])]
        if not matched:
            continue
        by_assignee = defaultdict(list)
        for r in matched:
            by_assignee[r["assignee"]].append(r)
        assignee_rows = []
        for assignee, items in sorted(by_assignee.items(), key=lambda kv: -len(kv[1])):
            assignee_rows.append(HygieneGroupAssigneeData(
                assignee=assignee,
                count=len(items),
                tickets=[HygieneTicketData(
                    key=t["key"],
                    type=t["type"],
                    assignee=t["assignee"],
                    summary=t["summary"][:90],
                    problems_str=" · ".join(t["problems"]),
                    jira_url=f"https://{jira_domain}/browse/{t['key']}",
                ) for t in items],
            ))
        groups.append(HygieneGroupData(
            title=cfg["title"], emoji=cfg["emoji"], color=cfg["color"],
            blurb=cfg["blurb"], total=len(matched), by_assignee=assignee_rows,
        ))
    return groups


def build_epic_rows(epics, children_by_epic, jira_domain):
    rows = []
    for e in epics:
        f = e["fields"]
        labels = f.get("labels") or []
        cat = extract_category(labels)
        qtr = extract_quarter(labels)
        status_name = (f.get("status") or {}).get("name", "")
        in_progress_flag = ((f.get("status") or {}).get("statusCategory") or {}).get("key") == "indeterminate"
        assignee_obj = f.get("assignee") or {}
        owner = assignee_obj.get("displayName", "Unassigned") if assignee_obj else "Unassigned"

        kids = children_by_epic.get(e["key"], [])
        done = ip = todo = 0
        for c in kids:
            cat_key = ((c["fields"].get("status") or {}).get("statusCategory") or {}).get("key", "")
            if cat_key == "done":      done += 1
            elif cat_key == "indeterminate": ip += 1
            else:                            todo += 1
        total = len(kids)
        pct = round(100 * done / total) if total else 0

        desc_preview = jh.adf_text(f.get("description"))[:180].strip()
        if len(desc_preview) > 0:
            desc_preview = desc_preview + ("…" if len(jh.adf_text(f.get("description")) or "") > 180 else "")

        rows.append({
            "key": e["key"],
            "title": f.get("summary", "")[:120],
            "summary_preview": desc_preview,
            "category": cat,
            "quarter": qtr,
            "status": status_name,
            "is_in_progress": in_progress_flag,
            "owner": owner,
            "priority": (f.get("priority") or {}).get("name", "—"),
            "updated": (f.get("updated") or "")[:10],
            "done": done, "in_progress": ip, "todo": todo, "total": total, "pct": pct,
            "jira_url": f"https://{jira_domain}/browse/{e['key']}",
        })

    rows.sort(key=lambda r: r["updated"], reverse=True)
    rows.sort(key=epic_sort_key)
    return [EpicRowData(**r) for r in rows]


def build_team_data(team_cfg, hygiene_report, epic_data, jira_domain) -> TeamData:
    rows = hygiene_report.get("rows", [])
    flagged = [r for r in rows if r["problems"]]
    clean = len(rows) - len(flagged)
    pct_clean = round(100 * clean / len(rows)) if rows else 0

    unassigned_n = sum(1 for r in flagged if "Unassigned" in r["problems"])
    no_ac        = sum(1 for r in flagged if "No acceptance criteria" in r["problems"])
    no_est       = sum(1 for r in flagged if {"No story points", "No hours estimate"} & set(r["problems"]))

    groups = build_hygiene_groups(rows, jira_domain)

    epics_raw = epic_data.get("epics", [])
    children = epic_data.get("children", {})
    epic_rows = build_epic_rows(epics_raw, children, jira_domain)

    total_children = sum(e.total for e in epic_rows)
    children_done = sum(e.done for e in epic_rows)
    in_progress_epics = sum(1 for e in epic_rows if e.is_in_progress)
    pct_done = round(100 * children_done / total_children) if total_children else 0

    return TeamData(
        project_key=team_cfg["project"],
        sprint_name=hygiene_report.get("sprint", ""),
        total_tickets=len(rows),
        clean_tickets=clean,
        flagged_tickets=len(flagged),
        skipped=hygiene_report.get("skipped", 0),
        pct_clean=pct_clean,
        headline_unassigned=unassigned_n,
        headline_no_ac=no_ac,
        headline_no_estimate=no_est,
        hygiene_groups=groups,
        open_epics=len(epic_rows),
        in_progress_epics=in_progress_epics,
        total_children=total_children,
        children_done=children_done,
        pct_done=pct_done,
        epics=epic_rows,
    )


# ====================================================================
# State
# ====================================================================
class State(rx.State):
    current_team: str = "redmagic"

    redmagic_data: TeamData = EMPTY
    scheduling_data: TeamData = EMPTY

    # Mirrored "current" data driven by event handlers (Reflex computed
    # Vars don't support Python iteration, so we keep these as plain state.)
    team_data: TeamData = EMPTY
    filtered_epics: list[EpicRowData] = []

    fetched_at: str = ""
    is_loading: bool = False
    error_msg: str = ""

    epic_category_filter: str = "All categories"
    epic_quarter_filter: str = "All quarters"
    epic_status_filter: str = "All statuses"
    epic_search: str = ""

    def _refresh_view(self):
        if self.current_team == "redmagic":
            self.team_data = self.redmagic_data
        else:
            self.team_data = self.scheduling_data

        epics = list(self.team_data.epics)
        cat = self.epic_category_filter
        qtr = self.epic_quarter_filter
        status = self.epic_status_filter
        search = self.epic_search.lower()

        def keep(e: EpicRowData) -> bool:
            if cat == "Engineering only" and e.category != "engineering": return False
            if cat == "Product only"     and e.category != "product":     return False
            if qtr == "Quarterly goals only" and e.quarter == "":         return False
            if qtr.endswith(" only") and qtr != "Quarterly goals only":
                target = qtr.split(" ")[0]
                if e.quarter != target: return False
            if status != "All statuses" and e.status != status: return False
            if search and search not in e.title.lower():                  return False
            return True

        self.filtered_epics = [e for e in epics if keep(e)]

    @rx.event
    def set_team(self, team: str):
        self.current_team = team
        self._refresh_view()

    @rx.event
    def set_category(self, v: str):
        self.epic_category_filter = v
        self._refresh_view()

    @rx.event
    def set_quarter(self, v: str):
        self.epic_quarter_filter = v
        self._refresh_view()

    @rx.event
    def set_status(self, v: str):
        self.epic_status_filter = v
        self._refresh_view()

    @rx.event
    def set_search(self, v: str):
        self.epic_search = v
        self._refresh_view()

    @rx.event(background=True)
    async def fetch_data(self):
        async with self:
            self.is_loading = True
            self.error_msg = ""
        try:
            sprint_f, points_f, ac_f = jh.discover_custom_fields()
            domain = jh.DOMAIN

            results = {}
            for team in TEAMS:
                hyg = jh.scan_project(team["project"], sprint_f, points_f, ac_f)
                epd = jh.scan_epics(team["project"])
                results[team["id"]] = build_team_data(team, hyg, epd, domain)

            async with self:
                self.redmagic_data = results["redmagic"]
                self.scheduling_data = results["scheduling"]
                self.fetched_at = datetime.now().strftime("%H:%M:%S")
                self.is_loading = False
                self._refresh_view()
        except Exception as e:
            async with self:
                self.error_msg = f"{type(e).__name__}: {e}"
                self.is_loading = False



# ====================================================================
# Sidebar
# ====================================================================
def workspace_header() -> rx.Component:
    return rx.hstack(
        rx.box(
            rx.text("V", color="white", weight="bold", size="3"),
            width="28px", height="28px",
            display="flex", align_items="center", justify_content="center",
            background=f"linear-gradient(135deg,{ACCENT},{ACCENT_HOVER})",
            border_radius="7px",
            box_shadow=f"0 2px 8px {ACCENT_GLOW}",
        ),
        rx.vstack(
            rx.text("Vendasta", color=TEXT_INV, weight="bold", size="2"),
            rx.text("EM workspace", color=TEXT_INV_DIM, size="1"),
            spacing="0", align_items="start",
        ),
        rx.spacer(),
        rx.icon("chevrons-up-down", size=14, color=TEXT_INV_DIM),
        padding="3", spacing="3", align="center", width="100%",
        class_name="linear-sidebar-item", border_radius="8px",
    )


def cmdk_bar() -> rx.Component:
    return rx.hstack(
        rx.icon("search", size=14, color=TEXT_INV_DIM),
        rx.text("Quick find…", color=TEXT_INV_DIM, size="2"),
        rx.spacer(),
        rx.text("⌘ K", class_name="kbd"),
        padding_x="3", padding_y="2",
        background=BG_SIDEBAR_2,
        border=f"1px solid {BORDER_DARK}",
        border_radius="7px",
        width="100%", align="center", spacing="2",
        cursor="pointer", class_name="linear-sidebar-item",
    )


def sidebar_section_header(label: str) -> rx.Component:
    return rx.text(label.upper(), color=TEXT_INV_DIM, size="1", weight="bold",
                   letter_spacing="0.08em", padding_x="2", padding_y="2", margin_top="1")


def sidebar_team_item(team: dict) -> rx.Component:
    active = State.current_team == team["id"]
    return rx.hstack(
        rx.icon(team["icon"], size=15, color=rx.cond(active, ACCENT, TEXT_INV_MUT)),
        rx.text(team["label"],
                color=rx.cond(active, TEXT_INV, TEXT_INV_MUT),
                weight="medium", size="2"),
        rx.spacer(),
        rx.cond(active,
                rx.box(width="6px", height="6px", border_radius="3px",
                       background=ACCENT, box_shadow=f"0 0 10px {ACCENT_GLOW}"),
                rx.fragment()),
        padding_x="3", padding_y="2",
        spacing="3", align="center", width="100%",
        background=rx.cond(active, BG_HOVER, "transparent"),
        border_radius="6px",
        class_name="linear-sidebar-item",
        on_click=State.set_team(team["id"]),
    )


def sidebar_misc_item(label: str, icon: str) -> rx.Component:
    return rx.hstack(
        rx.icon(icon, size=15, color=TEXT_INV_MUT),
        rx.text(label, color=TEXT_INV_MUT, weight="medium", size="2"),
        padding_x="3", padding_y="2",
        spacing="3", align="center", width="100%",
        border_radius="6px", class_name="linear-sidebar-item",
    )


def user_profile() -> rx.Component:
    return rx.hstack(
        rx.box(
            rx.text("SR", color="white", weight="bold", size="2"),
            width="30px", height="30px",
            display="flex", align_items="center", justify_content="center",
            background="linear-gradient(135deg,#8B5CF6,#5E6AD2)",
            border_radius="999px",
        ),
        rx.vstack(
            rx.text("Senthil Ramalingam", color=TEXT_INV, weight="medium", size="2"),
            rx.text("Engineering Manager", color=TEXT_INV_DIM, size="1"),
            spacing="0", align_items="start",
        ),
        rx.spacer(),
        rx.icon("more-horizontal", size=14, color=TEXT_INV_DIM),
        padding="3", spacing="3", align="center", width="100%",
        class_name="linear-sidebar-item", border_radius="8px",
    )


def sidebar() -> rx.Component:
    return rx.vstack(
        workspace_header(),
        rx.box(cmdk_bar(), padding_x="2", padding_top="1", padding_bottom="3"),
        sidebar_section_header("Teams"),
        rx.box(*[sidebar_team_item(t) for t in TEAMS], padding_x="2", width="100%"),
        sidebar_section_header("Workspace"),
        rx.box(
            sidebar_misc_item("Settings",  "settings"),
            sidebar_misc_item("Members",   "users"),
            sidebar_misc_item("Integrations", "plug"),
            padding_x="2", width="100%",
        ),
        rx.spacer(),
        rx.divider(margin_y="2"),
        user_profile(),
        width="260px",
        min_width="260px",
        flex_shrink="0",
        height="100vh",
        background=BG_SIDEBAR,
        border_right=f"1px solid {BORDER_DARK}",
        padding="3",
        align_items="stretch", spacing="0",
        position="sticky", top="0",
    )


# ====================================================================
# Page header
# ====================================================================
def page_header() -> rx.Component:
    is_red = State.current_team == "redmagic"
    return rx.hstack(
        rx.vstack(
            rx.hstack(
                rx.icon(rx.cond(is_red, "flame", "calendar-days"), size=18, color=ACCENT),
                rx.heading(rx.cond(is_red, "Redmagic", "Scheduling"),
                           size="6", weight="bold", color=TEXT_FG,
                           letter_spacing="-0.02em"),
                spacing="2", align="center",
            ),
            rx.text(rx.cond(is_red, "Reputation product team",
                            "Vendasta Calendar team"),
                    color=TEXT_MUTED, size="2"),
            spacing="1", align_items="start",
        ),
        rx.spacer(),
        rx.hstack(
            rx.cond(State.fetched_at != "",
                    rx.text(f"Updated at " + State.fetched_at,
                           color=TEXT_DIM, size="1"),
                    rx.text("")),
            rx.button(
                rx.cond(State.is_loading, rx.spinner(size="1"), rx.icon("refresh-cw", size=13)),
                "Refresh", variant="soft", color_scheme="gray", size="2",
                on_click=State.fetch_data, loading=State.is_loading,
            ),
            spacing="3", align="center",
        ),
        width="100%", align="center",
        padding_bottom="5", border_bottom=f"1px solid {BORDER}", margin_bottom="6",
    )


# ====================================================================
# Metric cards
# ====================================================================
def stat_card(label: str, value, hint="", accent_color: str = TEXT_FG) -> rx.Component:
    return rx.box(
        rx.vstack(
            rx.text(label, color=TEXT_MUTED, size="1", weight="medium",
                    letter_spacing="0.05em", text_transform="uppercase"),
            rx.heading(value, size="6", weight="bold",
                       color=accent_color, letter_spacing="-0.025em"),
            rx.text(hint, color=TEXT_DIM, size="1"),
            spacing="1", align_items="start",
        ),
        padding="4", background=BG_CARD,
        border=f"1px solid {BORDER}", border_radius="10px",
        class_name="linear-card", flex="1",
    )


def stat_card_split(label: str, primary, secondary, hint: str,
                    accent_color: str = TEXT_FG) -> rx.Component:
    """Stat card with a two-part value (e.g. "362 · 83%")."""
    return rx.box(
        rx.vstack(
            rx.text(label, color=TEXT_MUTED, size="1", weight="medium",
                    letter_spacing="0.05em", text_transform="uppercase"),
            rx.hstack(
                rx.heading(primary, size="6", weight="bold",
                           color=accent_color, letter_spacing="-0.025em"),
                rx.text(secondary, color=TEXT_MUTED, size="3", weight="medium"),
                spacing="2", align="baseline",
            ),
            rx.text(hint, color=TEXT_DIM, size="1"),
            spacing="1", align_items="start",
        ),
        padding="4", background=BG_CARD,
        border=f"1px solid {BORDER}", border_radius="10px",
        class_name="linear-card", flex="1", min_height="92px",
    )


def epic_metric_row() -> rx.Component:
    return rx.hstack(
        stat_card("Open Epics",     State.team_data.open_epics.to_string(),       "all categories"),
        stat_card("In Progress",    State.team_data.in_progress_epics.to_string(),
                  "epics actively worked", accent_color=WARN),
        stat_card("Total Children", State.team_data.total_children.to_string(),   "across all epics"),
        stat_card_split(
            "Done",
            State.team_data.children_done.to_string(),
            State.team_data.pct_done.to_string() + "% done",
            "child tickets complete",
            accent_color=SUCCESS,
        ),
        spacing="3", width="100%",
    )


# ====================================================================
# Epic row card
# ====================================================================
def category_pill(label, color: str, bg: str) -> rx.Component:
    return rx.box(
        rx.text(label, size="1", weight="bold", color=color, letter_spacing="0.04em"),
        padding_x="2", padding_y="1", background=bg, border_radius="4px",
    )


def epic_card(epic: EpicRowData) -> rx.Component:
    is_eng = epic.category == "engineering"
    return rx.hstack(
        # ----- Left column: identity, title, meta -----
        rx.vstack(
            rx.hstack(
                rx.link(
                    rx.text(epic.key, size="1", weight="bold", color=TEXT_MUTED,
                            font_family="ui-monospace,monospace"),
                    href=epic.jira_url, is_external=True,
                    style={"text_decoration": "none"},
                ),
                rx.cond(is_eng,
                    category_pill("ENGINEERING", ENG_FG, ENG_BG),
                    category_pill("PRODUCT", ACCENT, "#EEF2FF")),
                rx.cond(epic.quarter != "",
                    category_pill("🎯 " + epic.quarter, QTR_FG, QTR_BG),
                    rx.fragment()),
                spacing="2", align="center", wrap="wrap",
            ),
            rx.link(
                rx.text(epic.title, size="3", weight="bold", color=TEXT_FG,
                        letter_spacing="-0.01em"),
                href=epic.jira_url, is_external=True,
                style={"text_decoration": "none"},
            ),
            rx.hstack(
                rx.hstack(
                    rx.box(width="8px", height="8px", border_radius="4px",
                           background=rx.cond(epic.is_in_progress, WARN, "#A3A3A3")),
                    rx.text(epic.status, size="1", color=TEXT_MUTED, weight="medium"),
                    spacing="1", align="center",
                ),
                rx.text("·", color=TEXT_DIM),
                rx.text(epic.owner, size="1", color=TEXT_MUTED),
                rx.text("·", color=TEXT_DIM),
                rx.text(epic.updated, size="1", color=TEXT_MUTED),
                spacing="2", align="center", wrap="wrap",
            ),
            spacing="2", align_items="start",
            flex="1", min_width="0",
        ),
        # ----- Right column: progress -----
        rx.vstack(
            rx.hstack(
                rx.text(epic.done.to_string(), size="2", weight="bold", color=TEXT_FG),
                rx.text("/", size="2", color=TEXT_MUTED),
                rx.text(epic.total.to_string(), size="2", weight="bold", color=TEXT_FG),
                rx.text("·", color=TEXT_DIM, size="1"),
                rx.text(epic.pct.to_string() + "%", size="1", color=TEXT_MUTED),
                spacing="1", align="baseline",
            ),
            rx.box(
                rx.box(
                    width=epic.pct.to_string() + "%", height="6px",
                    background=f"linear-gradient(90deg,{SUCCESS},{ACCENT})",
                    border_radius="3px",
                ),
                width="180px", height="6px",
                background="#F4F4F5", border_radius="3px",
            ),
            rx.hstack(
                rx.text(epic.done.to_string(), size="1", color=SUCCESS, weight="medium"),
                rx.text("done", size="1", color=TEXT_DIM),
                rx.text("·", color=TEXT_DIM, size="1"),
                rx.text(epic.in_progress.to_string(), size="1", color=WARN, weight="medium"),
                rx.text("WIP", size="1", color=TEXT_DIM),
                rx.text("·", color=TEXT_DIM, size="1"),
                rx.text(epic.todo.to_string(), size="1", color=TEXT_MUTED, weight="medium"),
                rx.text("todo", size="1", color=TEXT_DIM),
                spacing="1",
            ),
            spacing="1", align_items="end",
            min_width="200px",
        ),
        padding="4", background=BG_CARD,
        border=f"1px solid {BORDER}",
        border_left=rx.cond(is_eng, f"3px solid {ENG_BORDER}", f"3px solid {ACCENT}"),
        border_radius="10px", class_name="linear-card",
        spacing="4", align="start", width="100%",
    )


# ====================================================================
# Filter bar
# ====================================================================
def filter_bar() -> rx.Component:
    return rx.hstack(
        rx.select(["All categories", "Engineering only", "Product only"],
                  value=State.epic_category_filter, on_change=State.set_category, size="2"),
        rx.select(["All quarters", "Quarterly goals only", "Q1 only", "Q2 only", "Q3 only", "Q4 only"],
                  value=State.epic_quarter_filter, on_change=State.set_quarter, size="2"),
        rx.select(["All statuses", "To Do", "In Progress", "Done"],
                  value=State.epic_status_filter, on_change=State.set_status, size="2"),
        rx.input(placeholder="Search epic titles…",
                 value=State.epic_search, on_change=State.set_search,
                 size="2", width="280px"),
        spacing="2", width="100%", padding_y="2",
    )


# ====================================================================
# Epic Tracking view
# ====================================================================
def epics_view() -> rx.Component:
    return rx.vstack(
        epic_metric_row(),
        filter_bar(),
        rx.cond(
            State.is_loading,
            rx.center(rx.spinner(size="3"), padding_y="10"),
            rx.fragment(),
        ),
        rx.cond(
            State.error_msg != "",
            rx.callout(State.error_msg, icon="triangle-alert",
                       color_scheme="red", variant="soft"),
            rx.fragment(),
        ),
        rx.foreach(State.filtered_epics, epic_card),
        spacing="3", width="100%", padding_top="5",
    )


# ====================================================================
# Sprint Hygiene view
# ====================================================================
def hygiene_ticket(t: HygieneTicketData) -> rx.Component:
    return rx.hstack(
        rx.link(
            rx.text(t.key, size="1", weight="bold", color=ACCENT,
                    font_family="ui-monospace,monospace"),
            href=t.jira_url, is_external=True,
        ),
        rx.text(t.summary, size="2", color=TEXT_FG),
        rx.spacer(),
        rx.text(t.problems_str, size="1", color=TEXT_MUTED),
        spacing="3", width="100%", align="center",
        padding_y="1",
    )


def hygiene_assignee_block(a: HygieneGroupAssigneeData) -> rx.Component:
    return rx.box(
        rx.hstack(
            rx.text(a.assignee, weight="bold", size="2", color=TEXT_FG),
            rx.text("·", color=TEXT_DIM),
            rx.text(a.count.to_string(), " tickets", size="1", color=TEXT_MUTED),
            spacing="2", align="center",
        ),
        rx.vstack(rx.foreach(a.tickets, hygiene_ticket), spacing="1", padding_left="2",
                  padding_top="2", align_items="stretch"),
        padding="3", border=f"1px solid {BORDER}", border_radius="8px",
        background=BG_CARD, width="100%",
    )


def hygiene_group(g: HygieneGroupData) -> rx.Component:
    return rx.vstack(
        rx.hstack(
            rx.text(g.emoji, " ", g.title, size="3", weight="bold", color=TEXT_FG),
            rx.box(
                rx.text(g.total.to_string(), size="1", weight="bold", color=ACCENT),
                padding_x="2", padding_y="1", background="#EEF2FF",
                border_radius="999px",
            ),
            spacing="2", align="center",
        ),
        rx.text(g.blurb, size="1", color=TEXT_MUTED),
        rx.vstack(rx.foreach(g.by_assignee, hygiene_assignee_block),
                  spacing="2", width="100%"),
        spacing="2", width="100%", align_items="start",
        padding_y="2",
    )


def hygiene_view() -> rx.Component:
    return rx.vstack(
        rx.hstack(
            stat_card("Sprint", State.team_data.sprint_name),
            stat_card_split(
                "Clean tickets",
                State.team_data.clean_tickets.to_string(),
                "of " + State.team_data.total_tickets.to_string(),
                State.team_data.pct_clean.to_string() + "% pass",
                accent_color=SUCCESS,
            ),
            stat_card("Flagged", State.team_data.flagged_tickets.to_string(),
                      "need attention", accent_color=WARN),
            stat_card("Won't-do ignored", State.team_data.skipped.to_string()),
            spacing="3", width="100%",
        ),
        rx.foreach(State.team_data.hygiene_groups, hygiene_group),
        rx.cond(State.team_data.flagged_tickets == 0,
            rx.callout("🎉 All tickets in this sprint are clean. Nothing to action.",
                       color_scheme="green", variant="soft"),
            rx.fragment()),
        spacing="4", width="100%", padding_top="5",
    )


# ====================================================================
# Page
# ====================================================================
def inner_tabs() -> rx.Component:
    return rx.tabs.root(
        rx.tabs.list(
            rx.tabs.trigger(
                rx.hstack(rx.icon("sparkles", size=14), rx.text("Sprint Hygiene"),
                         spacing="2", align="center"),
                value="hygiene",
            ),
            rx.tabs.trigger(
                rx.hstack(rx.icon("layout-grid", size=14), rx.text("Epic Tracking"),
                         spacing="2", align="center"),
                value="epics",
            ),
        ),
        rx.tabs.content(hygiene_view(), value="hygiene"),
        rx.tabs.content(epics_view(),   value="epics"),
        default_value="epics", width="100%",
    )


def index() -> rx.Component:
    return rx.hstack(
        sidebar(),
        rx.box(
            page_header(),
            inner_tabs(),
            padding_x="8",
            padding_y="6",
            width="100%",
            max_width="1400px",
            min_height="100vh",
            overflow_x="hidden",
        ),
        spacing="0",
        align="stretch",
        width="100%",
        min_height="100vh",
        background=BG_MAIN,
    )


app = rx.App(
    theme=rx.theme(
        appearance="light", accent_color="indigo", gray_color="slate",
        radius="medium", scaling="100%",
    ),
    stylesheets=["/styles.css"],
)
app.add_page(index, title="Vendasta · Team Dashboard", on_load=State.fetch_data)
