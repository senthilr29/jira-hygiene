"""FastAPI + Jinja + Tailwind + HTMX team dashboard.

Wraps the existing jira_hygiene.py scanner as a polished web app.

Run:  ./venv/bin/uvicorn webapp.main:app --reload --port 8080
"""

import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

# Allow importing jira_hygiene.py from the parent directory.
sys.path.insert(0, str(Path(__file__).parent.parent))
import jira_hygiene as jh  # noqa: E402


# ====================================================================
# App setup
# ====================================================================
BASE_DIR = Path(__file__).parent
app = FastAPI(title="Vendasta Team Dashboard")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


TEAMS = {
    "redmagic":   {"project": "REP", "label": "Redmagic",   "subtitle": "Reputation product team",       "icon": "flame"},
    "scheduling": {"project": "VS",  "label": "Scheduling", "subtitle": "Vendasta Calendar team",        "icon": "calendar-days"},
}


# ====================================================================
# Label helpers (matching the original logic)
# ====================================================================
QUARTER_RE = re.compile(r"^([A-Z]+)-(Q[1-4])$", re.IGNORECASE)
ENG_LABELS = {"engn-epic", "engn_epic", "engn epic"}


def extract_quarter(labels):
    for lbl in labels or []:
        m = QUARTER_RE.match(lbl)
        if m:
            return m.group(2).upper()
    return ""


def extract_category(labels):
    lower = {l.lower() for l in (labels or [])}
    return "engineering" if lower & ENG_LABELS else "product"


def epic_group_order(category, quarter):
    if category == "engineering":
        return 5
    if quarter:
        return int(quarter[1]) - 1
    return 4


# ====================================================================
# Data assembly (pure functions, return dicts the templates consume)
# ====================================================================
HYGIENE_GROUPS_CFG = [
    {"key": "owner",   "title": "Needs an owner",               "emoji": "🚨", "color": "red",
     "blurb": "Assign these before the next standup.",
     "match": {"Unassigned"}},
    {"key": "ac",      "title": "Missing acceptance criteria",  "emoji": "📝", "color": "orange",
     "blurb": "Stories and Tasks without AC — devs can't start.",
     "match": {"No acceptance criteria"}},
    {"key": "est",     "title": "Missing estimates",            "emoji": "📏", "color": "orange",
     "blurb": "No story points (Stories) or hours (Tasks / Spikes / RFCs).",
     "match": {"No story points", "No hours estimate"}},
    {"key": "desc",    "title": "Weak descriptions",            "emoji": "📄", "color": "blue",
     "blurb": "Descriptions missing or templated.",
     "match": {"Missing/weak description"}},
    {"key": "parent",  "title": "No parent / epic",             "emoji": "🔗", "color": "blue",
     "blurb": "Stories / Tasks not linked to a parent or epic.",
     "match": {"No parent/epic"}},
    {"key": "reviewer", "title": "Needs 2 PR reviewers",         "emoji": "👀", "color": "orange",
     "blurb": "Every ticket needs 2 reviewers in 'PR reviewer - Primary' — includes To Do.",
     "match": {"No PR reviewer", "Needs 2nd PR reviewer"}},
]


def build_hygiene(report, jira_domain):
    rows = report.get("rows", [])
    flagged = [r for r in rows if r["problems"]]
    clean = len(rows) - len(flagged)
    pct_clean = round(100 * clean / len(rows)) if rows else 0

    groups = []
    for cfg in HYGIENE_GROUPS_CFG:
        matched = [r for r in flagged if cfg["match"] & set(r["problems"])]
        if not matched:
            continue
        by_assignee = defaultdict(list)
        for r in matched:
            by_assignee[r["assignee"]].append(r)
        assignee_blocks = []
        for assignee, items in sorted(by_assignee.items(), key=lambda kv: -len(kv[1])):
            assignee_blocks.append({
                "assignee": assignee,
                "count": len(items),
                "tickets": [{
                    "key": t["key"],
                    "summary": t["summary"][:120],
                    "type": t["type"],
                    "assignee": t["assignee"],
                    "problems": " · ".join(t["problems"]),
                    "url": f"https://{jira_domain}/browse/{t['key']}",
                } for t in items],
            })
        groups.append({
            "key": cfg["key"], "title": cfg["title"], "emoji": cfg["emoji"],
            "color": cfg["color"], "blurb": cfg["blurb"], "total": len(matched),
            "by_assignee": assignee_blocks,
        })

    from collections import Counter as _Counter
    miss_counts = _Counter(r["assignee"] for r in flagged)
    # Every developer with a ticket in the sprint (clean or flagged), sorted by miss desc, then name.
    developers = sorted(
        {r["assignee"] for r in rows},
        key=lambda name: (-miss_counts.get(name, 0), name.lower()),
    )
    developers_with_counts = [(d, miss_counts.get(d, 0)) for d in developers]

    return {
        "sprint": report.get("sprint", "—"),
        "total": len(rows),
        "clean": clean,
        "flagged": len(flagged),
        "skipped": report.get("skipped", 0),
        "pct_clean": pct_clean,
        "groups": groups,
        "developers": developers,
        "developers_with_counts": developers_with_counts,
    }


def filter_hygiene_by_developer(groups, developer):
    """Return groups filtered to only tickets for the given developer. Empty groups removed."""
    if not developer or developer == "all":
        return groups, None
    out = []
    total_for_dev = 0
    for g in groups:
        matching = [a for a in g["by_assignee"] if a["assignee"] == developer]
        if matching:
            out.append({**g, "by_assignee": matching, "total": sum(a["count"] for a in matching)})
            total_for_dev += sum(a["count"] for a in matching)
    return out, total_for_dev


def build_epics(epic_data, jira_domain):
    epics_raw = epic_data.get("epics", [])
    children_by_epic = epic_data.get("children", {})

    rows = []
    for e in epics_raw:
        f = e["fields"]
        labels = f.get("labels") or []
        cat = extract_category(labels)
        qtr = extract_quarter(labels)
        status_obj = f.get("status") or {}
        status_name = status_obj.get("name", "")
        status_cat = (status_obj.get("statusCategory") or {}).get("key", "")
        is_in_progress = status_cat == "indeterminate"
        is_done = status_cat == "done"
        assignee_obj = f.get("assignee") or {}
        owner = assignee_obj.get("displayName") if assignee_obj else "Unassigned"

        kids = children_by_epic.get(e["key"], [])
        done = ip = todo = 0
        for c in kids:
            ck = ((c["fields"].get("status") or {}).get("statusCategory") or {}).get("key", "")
            if ck == "done": done += 1
            elif ck == "indeterminate": ip += 1
            else: todo += 1
        total = len(kids)
        pct = round(100 * done / total) if total else 0

        rows.append({
            "key": e["key"],
            "title": f.get("summary", ""),
            "category": cat,
            "quarter": qtr,
            "status": status_name,
            "is_in_progress": is_in_progress,
            "is_done": is_done,
            "owner": owner or "Unassigned",
            "priority": (f.get("priority") or {}).get("name", "—"),
            "updated": (f.get("updated") or "")[:10],
            "done": done, "in_progress": ip, "todo": todo, "total": total, "pct": pct,
            "url": f"https://{jira_domain}/browse/{e['key']}",
            "_sort_group": epic_group_order(cat, qtr),
            "_sort_updated": (f.get("updated") or ""),
        })

    rows.sort(key=lambda r: r["_sort_updated"], reverse=True)
    rows.sort(key=lambda r: r["_sort_group"])

    total_children = sum(r["total"] for r in rows)
    children_done = sum(r["done"] for r in rows)
    in_progress_epics = sum(1 for r in rows if r["is_in_progress"])

    return {
        "epics": rows,
        "open_epics": len(rows),
        "in_progress_epics": in_progress_epics,
        "total_children": total_children,
        "children_done": children_done,
        "pct_done": round(100 * children_done / total_children) if total_children else 0,
        "owners": sorted({r["owner"] for r in rows}),
        "statuses": sorted({r["status"] for r in rows if r["status"]}),
        "quarters": sorted({r["quarter"] for r in rows if r["quarter"]}),
    }


# ====================================================================
# Cache (5-min TTL, refreshed on demand)
# ====================================================================
_cache = {"data": None, "ts": 0.0}
CACHE_TTL = 300


def get_data(force_refresh: bool = False):
    now = time.time()
    if not force_refresh and _cache["data"] is not None and (now - _cache["ts"] < CACHE_TTL):
        return _cache["data"]

    sprint_f, points_f, ac_f, reviewer_f = jh.discover_custom_fields()
    domain = jh.DOMAIN

    teams = {}
    for tid, cfg in TEAMS.items():
        hygiene_raw = jh.scan_project(cfg["project"], sprint_f, points_f, ac_f, reviewer_f)
        epics_raw   = jh.scan_epics(cfg["project"])
        teams[tid] = {
            "id": tid,
            "project": cfg["project"],
            "label": cfg["label"],
            "subtitle": cfg["subtitle"],
            "icon": cfg["icon"],
            "hygiene": build_hygiene(hygiene_raw, domain),
            "epics":   build_epics(epics_raw, domain),
        }

    data = {"teams": teams, "fetched_at": time.strftime("%H:%M:%S"), "fetched_ts": now}
    _cache["data"] = data
    _cache["ts"] = now
    return data


# ====================================================================
# Filter helpers
# ====================================================================
def filter_epics(epics, category, quarter, status, search):
    out = []
    s = (search or "").lower()
    for e in epics:
        if category == "engineering" and e["category"] != "engineering": continue
        if category == "product"     and e["category"] != "product":     continue
        if quarter == "with_goal"    and not e["quarter"]:               continue
        if quarter.startswith("Q") and e["quarter"] != quarter:          continue
        if status and status != "all" and e["status"] != status:         continue
        if s and s not in e["title"].lower():                            continue
        out.append(e)
    return out


# ====================================================================
# Routes
# ====================================================================
@app.get("/", response_class=HTMLResponse)
def index(request: Request, team: str = "redmagic", view: str = "epics"):
    data = get_data()
    team_data = data["teams"].get(team, data["teams"]["redmagic"])
    return templates.TemplateResponse(request, "base.html", {
        "teams": list(data["teams"].values()),
        "current_team": team_data,
        "current_view": view,
        "fetched_at": data["fetched_at"],
    })


@app.get("/refresh", response_class=HTMLResponse)
def refresh(request: Request, team: str = "redmagic", view: str = "epics"):
    """Force-refresh the cache, then render the same page."""
    get_data(force_refresh=True)
    return index(request, team=team, view=view)


@app.get("/api/epics", response_class=HTMLResponse)
def api_epics(request: Request, team: str = "redmagic",
              category: str = "all", quarter: str = "all",
              status: str = "all", search: str = ""):
    """HTMX partial — returns just the epic list."""
    data = get_data()
    team_data = data["teams"].get(team, data["teams"]["redmagic"])
    epics = filter_epics(team_data["epics"]["epics"], category, quarter, status, search)
    return templates.TemplateResponse(request, "partials/epic_list.html", {
        "epics": epics,
        "total": team_data["epics"]["open_epics"],
    })


@app.get("/api/hygiene", response_class=HTMLResponse)
def api_hygiene(request: Request, team: str = "redmagic", developer: str = "all"):
    """HTMX partial — returns hygiene action groups filtered by developer."""
    data = get_data()
    team_data = data["teams"].get(team, data["teams"]["redmagic"])
    groups, total_for_dev = filter_hygiene_by_developer(
        team_data["hygiene"]["groups"], developer,
    )
    return templates.TemplateResponse(request, "partials/hygiene_groups.html", {
        "groups": groups,
        "filter_developer": developer if developer != "all" else None,
        "total_for_dev": total_for_dev,
    })
