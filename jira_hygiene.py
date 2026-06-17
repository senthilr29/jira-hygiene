"""Scan active-sprint Jira tickets across configured projects and flag hygiene gaps.

Reads credentials and project keys from .env. Prints findings to the terminal.
Pass --csv to also dump per-project CSV files alongside the script.
"""

import argparse
import csv
import os
import re
import sys
from datetime import datetime

import requests
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()

EMAIL = os.getenv("JIRA_EMAIL")
TOKEN = os.getenv("JIRA_API_TOKEN")
DOMAIN = os.getenv("JIRA_DOMAIN", "vendasta.jira.com")
PROJECT_KEYS = [p.strip() for p in os.getenv("JIRA_PROJECT_KEYS", "REP,VS").split(",") if p.strip()]

SUMMARY_MIN = 10
DESCRIPTION_MIN = 20

# Estimate policy by issue type. "points" = story points required;
# "hours" = original time estimate required; None = no estimate check.
ESTIMATE_POLICY = {
    "story": "points",
    "task": "hours",
    "spike": "hours",
    "bug": None,
    "epic": None,
    "sub-task": None,
    "subtask": None,
    "rfc": "hours",
}

# Acceptance-criteria check applies to these issue types.
AC_REQUIRED_TYPES = {"story", "task"}

AC_PATTERNS = [
    re.compile(r"acceptance\s+criteri", re.IGNORECASE),  # criteria / criterion
    re.compile(r"\bAC\b"),                               # standalone "AC" (uppercase, word-boundary)
]


def auth():
    return HTTPBasicAuth(EMAIL, TOKEN)


def headers():
    return {"Accept": "application/json", "Content-Type": "application/json"}


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def discover_custom_fields():
    """Look up Sprint, Story Points, and Acceptance Criteria custom field IDs.

    Story Points discovery is order-sensitive: a Jira instance can have several
    point-related fields (e.g. "Story Point Actual", "Story point estimate").
    We prefer the exact "Story Points" estimate field used for planning.
    """
    resp = requests.get(f"https://{DOMAIN}/rest/api/3/field", auth=auth(), headers=headers())
    if resp.status_code != 200:
        die(f"Field discovery failed: HTTP {resp.status_code} — check JIRA_EMAIL / JIRA_API_TOKEN")

    fields = [f for f in resp.json() if f.get("key", "").startswith("customfield_")]
    by_lower_name = {f["name"].lower(): f["key"] for f in fields}

    sprint_id = by_lower_name.get("sprint")

    # Preferred order for the planning estimate field.
    points_id = (
        by_lower_name.get("story points")
        or by_lower_name.get("story point estimate")
    )
    if not points_id:
        # last-resort fuzzy match, but skip "actual" / "completed" tracking fields
        for f in fields:
            n = f["name"].lower()
            if "story point" in n and "actual" not in n and "completed" not in n:
                points_id = f["key"]
                break

    ac_id = None
    for f in fields:
        if "acceptance criteri" in f["name"].lower():
            ac_id = f["key"]
            break

    # PR reviewer field — the team uses "PR reviewer - Primary"; fall back to a
    # fuzzy match on other reviewer fields if that exact name ever changes.
    reviewer_id = by_lower_name.get("pr reviewer - primary")
    if not reviewer_id:
        for f in fields:
            if "pr reviewer" in f["name"].lower():
                reviewer_id = f["key"]
                break

    if not sprint_id:
        die("Could not find Sprint custom field.")
    if not points_id:
        die("Could not find Story Points custom field.")
    if not ac_id:
        print("Note: no 'Acceptance Criteria' custom field found — using description only.")
    if not reviewer_id:
        print("Note: no 'PR reviewer' custom field found — skipping PR reviewer check.")
    return sprint_id, points_id, ac_id, reviewer_id


def adf_text(adf):
    """Return all visible text from an ADF document as a single string."""
    if not adf or not isinstance(adf, dict):
        return ""
    parts = []
    stack = [adf]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("type") == "text":
                parts.append(node.get("text", ""))
            for child in node.get("content", []) or []:
                stack.append(child)
        elif isinstance(node, list):
            stack.extend(node)
    return " ".join(parts)


def field_text(value):
    """Extract plain text from a Jira field that may be ADF, plain string, or None."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return adf_text(value)
    return ""


AC_FIELD_MIN = 10        # min chars of actual content in the AC custom field
AC_DESC_TAIL_MIN = 20    # min chars of content following an AC marker in the description

# Tickets in these terminal "we won't do this" states are excluded from the scan.
# Matched case-insensitively against status name and resolution name.
SKIP_STATUS_PATTERNS = ("won't do", "wont do", "will not do", "won't fix", "wont fix")


def has_acceptance_criteria(description_adf, ac_field_value):
    """True only when AC actually has content — not just the heading present."""
    # 1. Custom field path — must have real content, not just a stub
    if len(field_text(ac_field_value).strip()) >= AC_FIELD_MIN:
        return True

    # 2. Description path — marker must be followed by enough text to be real criteria
    text = adf_text(description_adf)
    for pattern in AC_PATTERNS:
        match = pattern.search(text)
        if match and len(text[match.end():].strip()) >= AC_DESC_TAIL_MIN:
            return True
    return False


def fetch_sprint_tickets(project_key, sprint_field, points_field, ac_field, reviewer_field):
    """Yield issues from the active sprint(s) of a project."""
    jql = f'project = "{project_key}" AND sprint in openSprints() ORDER BY key'
    url = f"https://{DOMAIN}/rest/api/3/search/jql"
    fields = [
        "summary", "description", "assignee", "priority",
        "issuetype", "parent", "status", "resolution", "timeoriginalestimate",
        sprint_field, points_field,
    ]
    if ac_field:
        fields.append(ac_field)
    if reviewer_field:
        fields.append(reviewer_field)
    body = {"jql": jql, "fields": fields, "maxResults": 100}

    while True:
        resp = requests.post(url, json=body, headers=headers(), auth=auth())
        if resp.status_code != 200:
            die(f"Search failed for {project_key}: HTTP {resp.status_code} — {resp.text[:200]}")
        data = resp.json()
        for issue in data.get("issues", []):
            yield issue
        next_token = data.get("nextPageToken")
        if not next_token:
            break
        body["nextPageToken"] = next_token


def check_issue(issue, sprint_field, points_field, ac_field, reviewer_field):
    """Return list of hygiene issue labels for a single ticket."""
    f = issue["fields"]
    problems = []

    summary = (f.get("summary") or "").strip()
    if len(summary) < SUMMARY_MIN:
        problems.append("Weak summary" if summary else "Missing summary")

    description_adf = f.get("description")
    if len(adf_text(description_adf).strip()) < DESCRIPTION_MIN:
        problems.append("Missing/weak description")

    if not f.get("assignee"):
        problems.append("Unassigned")

    issue_type = (f.get("issuetype") or {}).get("name", "")
    policy = ESTIMATE_POLICY.get(issue_type.lower(), "points")
    if policy == "points":
        points = f.get(points_field)
        if points is None or float(points) == 0:
            problems.append("No story points")
    elif policy == "hours":
        seconds = f.get("timeoriginalestimate")
        if not seconds:
            problems.append("No hours estimate")

    if not f.get("priority"):
        problems.append("No priority")

    if issue_type.lower() not in ("epic", "bug") and not f.get("parent"):
        problems.append("No parent/epic")

    if issue_type.lower() in AC_REQUIRED_TYPES:
        ac_value = f.get(ac_field) if ac_field else None
        if not has_acceptance_criteria(description_adf, ac_value):
            problems.append("No acceptance criteria")

    # Every ticket needs 2 PR reviewers in the "PR reviewer - Primary" field
    # (a multi-user field). Applies to all tickets, including To Do.
    # Skipped only if the field couldn't be discovered.
    if reviewer_field:
        reviewers = f.get(reviewer_field) or []
        if len(reviewers) == 0:
            problems.append("No PR reviewer")
        elif len(reviewers) < 2:
            problems.append("Needs 2nd PR reviewer")

    return problems


def active_sprint_label(issues, sprint_field):
    """Return a comma-separated list of active sprint names seen in the result set."""
    seen = []
    for issue in issues:
        for s in issue["fields"].get(sprint_field) or []:
            if isinstance(s, dict) and s.get("state") == "active":
                name = s.get("name")
                if name and name not in seen:
                    seen.append(name)
    return ", ".join(seen) if seen else "No active sprint"


def is_skipped(issue):
    """True if the ticket is a 'won't do / won't fix' style closure we should ignore."""
    f = issue["fields"]
    status_name = ((f.get("status") or {}).get("name") or "").lower()
    resolution_name = ((f.get("resolution") or {}).get("name") or "").lower()
    return any(p in status_name or p in resolution_name for p in SKIP_STATUS_PATTERNS)


def scan_project(project_key, sprint_field, points_field, ac_field, reviewer_field):
    all_issues = list(fetch_sprint_tickets(project_key, sprint_field, points_field, ac_field, reviewer_field))
    issues = [i for i in all_issues if not is_skipped(i)]
    skipped = len(all_issues) - len(issues)
    rows = []
    counts = {}
    for issue in issues:
        problems = check_issue(issue, sprint_field, points_field, ac_field, reviewer_field)
        for p in problems:
            counts[p] = counts.get(p, 0) + 1
        f = issue["fields"]
        rows.append({
            "key": issue["key"],
            "type": (f.get("issuetype") or {}).get("name", ""),
            "status": (f.get("status") or {}).get("name", ""),
            "assignee": (f.get("assignee") or {}).get("displayName", "Unassigned") if f.get("assignee") else "Unassigned",
            "summary": (f.get("summary") or "").strip(),
            "problems": problems,
        })
    return {
        "project": project_key,
        "sprint": active_sprint_label(issues, sprint_field),
        "total": len(issues),
        "skipped": skipped,
        "counts": counts,
        "rows": rows,
    }


def print_report(report):
    sep = "=" * 72
    print(f"\n{sep}")
    print(f"PROJECT: {report['project']} — Active Sprint: {report['sprint']}")
    print(sep)
    print(f"Tickets scanned: {report['total']}" + (f"  (ignored {report['skipped']} won't-do tickets)" if report.get("skipped") else ""))

    if report["total"] == 0:
        print("(no tickets in active sprint)")
        return

    clean = sum(1 for r in report["rows"] if not r["problems"])
    print(f"Clean tickets:   {clean}")
    print(f"Tickets with issues: {report['total'] - clean}")

    if report["counts"]:
        print("\nIssue counts:")
        width = max(len(k) for k in report["counts"])
        for label, n in sorted(report["counts"].items(), key=lambda kv: -kv[1]):
            print(f"  {label:<{width}}  {n}")

    flagged = [r for r in report["rows"] if r["problems"]]
    if flagged:
        print("\nFlagged tickets:")
        key_w = max(len(r["key"]) for r in flagged)
        type_w = max(len(r["type"]) for r in flagged)
        assignee_w = max(len(r["assignee"]) for r in flagged)
        for r in flagged:
            problems = ", ".join(r["problems"])
            print(f"  {r['key']:<{key_w}}  {r['type']:<{type_w}}  {r['assignee']:<{assignee_w}}  {problems}")


def write_csv(report, timestamp):
    filename = f"hygiene_{report['project']}_{timestamp}.csv"
    with open(filename, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["key", "type", "status", "assignee", "summary", "problems"])
        for r in report["rows"]:
            writer.writerow([
                r["key"], r["type"], r["status"], r["assignee"],
                r["summary"], "; ".join(r["problems"]),
            ])
    print(f"  wrote {filename}")


def _search(jql, fields, page_size=100):
    """Paginated POST against /rest/api/3/search/jql. Yields issues."""
    url = f"https://{DOMAIN}/rest/api/3/search/jql"
    body = {"jql": jql, "fields": fields, "maxResults": page_size}
    while True:
        resp = requests.post(url, json=body, headers=headers(), auth=auth())
        if resp.status_code != 200:
            die(f"Search failed: HTTP {resp.status_code} — {resp.text[:200]}")
        data = resp.json()
        for issue in data.get("issues", []):
            yield issue
        token = data.get("nextPageToken")
        if not token:
            return
        body["nextPageToken"] = token


def fetch_open_epics(project_key):
    """List open epics (statusCategory != Done) for a project."""
    jql = f'project = "{project_key}" AND issuetype = Epic AND statusCategory != Done ORDER BY updated DESC'
    fields = ["summary", "description", "status", "assignee", "priority",
              "created", "updated", "duedate", "labels"]
    return list(_search(jql, fields))


def fetch_epic_children(epic_keys):
    """Batch fetch all child tickets of the given epics. Returns dict[epic_key] -> [issues]."""
    if not epic_keys:
        return {}
    keys_clause = ", ".join(epic_keys)
    jql = f"parent in ({keys_clause}) ORDER BY status"
    fields = ["summary", "status", "assignee", "issuetype", "parent", "resolution"]
    children = {k: [] for k in epic_keys}
    for issue in _search(jql, fields):
        parent_key = ((issue["fields"].get("parent") or {}).get("key"))
        if parent_key in children:
            children[parent_key].append(issue)
    return children


def scan_epics(project_key):
    """Return open epics with their children grouped."""
    epics = fetch_open_epics(project_key)
    children_by_epic = fetch_epic_children([e["key"] for e in epics])
    return {
        "project": project_key,
        "epics": epics,
        "children": children_by_epic,
    }


def main():
    parser = argparse.ArgumentParser(description="Scan Jira active-sprint tickets for hygiene gaps.")
    parser.add_argument("--csv", action="store_true", help="Also dump per-project CSV files.")
    args = parser.parse_args()

    if not EMAIL or not TOKEN:
        die("JIRA_EMAIL and JIRA_API_TOKEN must be set in .env")
    if not PROJECT_KEYS:
        die("JIRA_PROJECT_KEYS must list at least one project (e.g. REP,VS)")

    print(f"Scanning {', '.join(PROJECT_KEYS)} on {DOMAIN}...")
    sprint_field, points_field, ac_field, reviewer_field = discover_custom_fields()

    reports = [scan_project(p, sprint_field, points_field, ac_field, reviewer_field) for p in PROJECT_KEYS]
    for r in reports:
        print_report(r)

    if args.csv:
        print("\nWriting CSV files:")
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        for r in reports:
            if r["total"]:
                write_csv(r, timestamp)


if __name__ == "__main__":
    main()
