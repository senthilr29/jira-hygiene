# Jira Hygiene Scanner

Scans active-sprint tickets across configured Jira projects and flags hygiene gaps:
summary, description, assignee, story points, priority, and epic/parent link.

## Setup

```bash
cd jira_hygiene
cp .env.example .env                     # fill in credentials
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
```

## Usage

### Streamlit UI (recommended)
```bash
./venv/bin/streamlit run app.py
```
Opens at http://localhost:8501 — tabs per team, filters by type / assignee / check, clickable Jira links, CSV download.

### Terminal mode
```bash
./venv/bin/python jira_hygiene.py            # print findings to terminal
./venv/bin/python jira_hygiene.py --csv      # also write hygiene_<project>_<timestamp>.csv
```

## Configuration

Set `JIRA_PROJECT_KEYS` in `.env` (comma-separated). Defaults to `REP,VS`.

## Checks

| Check          | Fails when                              |
|----------------|-----------------------------------------|
| Summary        | Missing or shorter than 10 characters   |
| Description    | Missing or shorter than 20 characters   |
| Assignee       | Not set                                 |
| Story Points   | Missing or 0                            |
| Priority       | Not set                                 |
| Parent / Epic  | No parent link                          |
