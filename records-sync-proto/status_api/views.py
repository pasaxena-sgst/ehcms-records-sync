"""Dashboard pages for HSPL support: all hospitals, and one hospital's run history.

Follows HSPL web-app conventions: full width, sticky table headers and first column,
wrapping cell text, and title tooltips wherever text may be cut short.
"""

from datetime import datetime, timedelta
from html import escape
from urllib.parse import quote

from health import Health
from settings import IST, NIGHTS_SHOWN
from store import parse_time

STYLE = """
:root{--ink:#17323b;--paper:#f5f8f7;--surface:#fff;--rule:#d5dfdc;--muted:#5d6f69;
--ok:#2e7d4f;--warn:#a86500;--critical:#b3261e;--none:#cfd9d6;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--ink:#e3ece9;--paper:#0f1c20;--surface:#15262b;
--rule:#2a4140;--muted:#93a7a1;--ok:#5cbf86;--warn:#e3a640;--critical:#ff7b6e;--none:#34494a;
color-scheme:dark}}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);
font:15px/1.45 "IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif}
header{padding:20px 16px 14px;border-bottom:1px solid var(--rule);background:var(--surface)}
h1{margin:0;font-size:22px;font-weight:600}
.summary{margin:6px 0 0;font-size:17px}
.summary .critical{color:var(--critical);font-weight:600}
.summary .warn{color:var(--warn);font-weight:600}
.meta{margin:4px 0 0;color:var(--muted);font-size:13px}
main{padding:12px 16px 32px}
a{color:inherit}
a:focus-visible,summary:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
.scroll{overflow:auto;max-height:calc(100vh - 150px);border:1px solid var(--rule);background:var(--surface)}
table{border-collapse:separate;border-spacing:0;width:100%;font-variant-numeric:tabular-nums}
th,td{padding:9px 12px;text-align:left;vertical-align:top;border-bottom:1px solid var(--rule);
overflow-wrap:break-word}
td.nw,.nw{white-space:nowrap}
td.issues-cell{min-width:240px;max-width:460px}
th{position:sticky;top:0;z-index:2;background:var(--surface);font-weight:600;font-size:13px;
color:var(--muted);border-bottom:2px solid var(--rule)}
th:first-child,td:first-child{position:sticky;left:0;background:var(--surface);z-index:1;min-width:110px}
th:first-child{z-index:3}
td:first-child{box-shadow:inset 4px 0 0 var(--lvl,transparent);font-weight:600}
tr.ok{--lvl:var(--ok)} tr.warn{--lvl:var(--warn)} tr.critical{--lvl:var(--critical)}
.issues{margin:0;padding:0;list-style:none}
.issues li+li{margin-top:2px}
.issues li.critical{color:var(--critical)} .issues li.warn{color:var(--warn)}
.healthy{color:var(--ok)}
.sub{display:block;color:var(--muted);font-size:13px}
.nights{display:inline-flex;gap:3px;align-items:flex-end}
.nights i{display:block;width:11px;height:20px;border-radius:2px;background:var(--none)}
.nights i.success{background:var(--ok)}
.nights i.partial{background:var(--warn);height:14px}
.nights i.failed{background:var(--critical);height:8px}
.key{color:var(--muted);font-size:13px;margin:10px 0 0}
.key i{display:inline-block;width:9px;height:12px;border-radius:2px;margin:0 4px 0 10px;vertical-align:-1px}
.status-success{color:var(--ok)} .status-partial{color:var(--warn)} .status-failed{color:var(--critical);font-weight:600}
h2{font-size:16px;margin:22px 0 8px}
details summary{cursor:pointer;color:var(--muted)}
.back{display:inline-block;margin-bottom:8px;color:var(--muted);font-size:14px}
@media (max-width:640px){header,main{padding-left:10px;padding-right:10px}th,td{padding:8px}}
"""

FONT = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?'
        'family=IBM+Plex+Sans:wght@400;600&display=swap">')


def page(title: str, header: str, body: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)}</title>{FONT}<style>{STYLE}</style></head>'
            f'<body><header>{header}</header><main>{body}</main></body></html>')


# ---------------------------------------------------------------- small formatters

def ist(iso) -> str:
    moment = parse_time(iso)
    return moment.astimezone(IST).strftime("%d-%b-%Y %H:%M") if moment else "Never"


def ago(iso, now: datetime) -> str:
    moment = parse_time(iso)
    if not moment:
        return ""
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 0)} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"


def when(iso, now: datetime) -> str:
    text = ist(iso)
    rel = ago(iso, now)
    return f'{escape(text)}<span class="sub">{escape(rel)}</span>' if rel else escape(text)


def records_on_pc(report: dict) -> str:
    remote, missing = report.get("remote_records"), report.get("missing_locally")
    if remote is None or missing is None:
        return "Not reported"
    return f"{remote - missing} of {remote}"


def disk(report: dict) -> str:
    value = report.get("free_disk_gb")
    return f"{value:g} GB" if value is not None else ""


def issues_html(health: Health) -> str:
    if not health.issues:
        return '<span class="healthy">Healthy</span>'
    items = "".join(f'<li class="{lvl}" title="{escape(i)}">{escape(i)}</li>'
                    for i, lvl in zip(health.issues, health.issue_levels))
    return f'<ul class="issues">{items}</ul>'


def night_strip(nights: dict, now: datetime) -> str:
    today = now.astimezone(IST).date()
    cells = []
    for back in range(NIGHTS_SHOWN - 1, -1, -1):
        day = today - timedelta(days=back)
        status = (nights or {}).get(day.isoformat(), "")
        label = f"{day:%d-%b}: {status or 'no report'}"
        cells.append(f'<i class="{status}" title="{escape(label)}"></i>')
    return f'<span class="nights" role="img" aria-label="Last {NIGHTS_SHOWN} nights">{"".join(cells)}</span>'


# ---------------------------------------------------------------- overview page

def overview(rows: list, now: datetime) -> str:
    """rows: list of (hospital_id, latest_or_None, Health), already sorted."""
    critical = sum(1 for _, _, h in rows if h.level == "critical")
    warn = sum(1 for _, _, h in rows if h.level == "warn")
    healthy = len(rows) - critical - warn
    parts = []
    if critical:
        parts.append(f'<span class="critical">{critical} need action now</span>')
    if warn:
        parts.append(f'<span class="warn">{warn} to watch</span>')
    parts.append(f"{healthy} healthy")
    summary = ", ".join(parts) + f" ({len(rows)} hospitals)."
    header = (f"<h1>Records Sync status</h1><p class=\"summary\">{summary}</p>"
              f'<p class="meta">Updated {escape(ist(now.isoformat()))} IST. '
              f"Reload the page to refresh.</p>")

    body_rows = []
    for hospital, latest, health in rows:
        report = (latest or {}).get("last_report") or {}
        status = report.get("status", "")
        last_run = (f'<span class="status-{escape(status)}">{escape(status.capitalize())}</span>'
                    f'<span class="sub">{report.get("downloaded", 0)} downloaded</span>'
                    if status else "")
        link = f'<a href="?hospital={quote(hospital)}">{escape(hospital)}</a>'
        body_rows.append(
            f'<tr class="{health.level}"><td>{link}</td>'
            f'<td class="issues-cell">{issues_html(health)}</td>'
            f'<td class="nw">{night_strip((latest or {}).get("nights"), now)}</td>'
            f'<td class="nw">{when((latest or {}).get("last_success_at"), now)}</td>'
            f'<td class="nw">{last_run}</td>'
            f'<td class="nw">{escape(records_on_pc(report)) if report else ""}</td>'
            f'<td class="nw">{escape(disk(report))}</td>'
            f'<td class="nw">{escape(report.get("agent_version", ""))}</td>'
            f'<td class="nw">{when((latest or {}).get("last_heard_at"), now)}</td></tr>')

    table = ("<div class=\"scroll\"><table><thead><tr>"
             "<th>Hospital</th><th>Needs attention</th><th>Last 14 nights, newest on right</th>"
             "<th>Last successful sync</th><th>Last run</th><th>Records on PC</th>"
             "<th>Free disk</th><th>Agent</th><th>Last heard from</th>"
             f"</tr></thead><tbody>{''.join(body_rows)}</tbody></table></div>")
    key = ('<p class="key">Nights:<i style="background:var(--ok)"></i>synced'
           '<i style="background:var(--warn)"></i>some files failed'
           '<i style="background:var(--critical)"></i>failed'
           '<i style="background:var(--none)"></i>no report</p>')
    if not rows:
        table = "<p>No hospitals yet. Onboard one with 02_add_hospital.sh, then run its agent.</p>"
        key = ""
    return page("Records Sync status", header, table + key)


# ---------------------------------------------------------------- one hospital

def hospital_page(hospital: str, latest, health: Health, runs: list, now: datetime) -> str:
    header = (f'<a class="back" href="?">All hospitals</a><h1>{escape(hospital)}</h1>'
              f'<p class="meta">Last heard from {escape(ist((latest or {}).get("last_heard_at")))} IST, '
              f'last successful sync {escape(ist((latest or {}).get("last_success_at")))} IST.</p>')
    level_class = health.level
    status_block = (f'<div class="scroll"><table><tbody><tr class="{level_class}"><td>Health</td>'
                    f"<td>{issues_html(health)}</td></tr></tbody></table></div>")

    rows = []
    for run in runs:
        rep = run.get("report") or {}
        errors = rep.get("errors") or []
        if errors:
            listed = "".join(f"<li>{escape(e)}</li>" for e in errors)
            error_cell = (f"<details><summary>{len(errors)}</summary>"
                          f'<ul class="issues">{listed}</ul></details>')
        else:
            error_cell = "0"
        status = rep.get("status", "")
        rows.append(
            f'<tr><td class="nw">{escape(ist(rep.get("started_at")))}</td>'
            f'<td class="nw status-{escape(status)}">{escape(status.capitalize())}</td>'
            f'<td>{rep.get("downloaded", "")}</td><td>{rep.get("skipped", "")}</td>'
            f'<td>{rep.get("verified", "")}</td><td>{error_cell}</td>'
            f'<td class="nw">{escape(records_on_pc(rep))}</td>'
            f'<td class="nw">{escape(disk(rep))}</td>'
            f'<td class="nw">{escape(rep.get("agent_version", ""))}</td></tr>')

    history = ("<h2>Run history, newest first</h2><div class=\"scroll\"><table><thead><tr>"
               "<th>Started (IST)</th><th>Result</th><th>Downloaded</th><th>Unchanged</th>"
               "<th>Verified</th><th>Errors</th><th>Records on PC</th><th>Free disk</th>"
               f"<th>Agent</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
               if rows else "<h2>Run history</h2><p>No runs reported yet.</p>")
    strip = (f"<h2>Last {NIGHTS_SHOWN} nights</h2>"
             f"{night_strip((latest or {}).get('nights'), now)}")
    return page(f"{hospital} - Records Sync", header, status_block + strip + history)
