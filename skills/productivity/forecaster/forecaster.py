#!/usr/bin/env python3
"""forecaster: seeded Monte Carlo forecast of a Likely date and a Due date per epic.

Simulates a single epic or a whole epic chain from saved weekly Pace, builds Pace and scope
from saved Jira results, renders the plan as markdown, and emits write-back descriptors.
Stdlib only. Never touches the network or a credential.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

MIN_PYTHON = (3, 11)
LIKELY_PERCENTILE = 50
DUE_PERCENTILE = 85
DEFAULT_TRIALS = 10000
DEFAULT_EXPIRY_DAYS = 28
MAX_WEEKS = 520
UNITS = ("items",)
DEFAULT_UNIT = "items"


def refresh_trigger(unit: str) -> str:
    return (
        f"Rerun when the expiry date passes, when remaining {unit} change by more than 10 percent, "
        "or when a new week of Pace is saved."
    )


ASSUMED = "assumed, not measured"
NO_SOAK_NOTE = "No soak length is set, so production has no date. Set soak_weeks to get one."
START_DATE_FIELD = "customfield_10015"
POINTS_RETIRED = (
    "story points are retired. This inputs file still carries them "
    '(unit "points", remaining_points, or points_field). Drop those keys and rerun with items.'
)
SAVED_HISTORY_UNMARKED = (
    "saved weekly Pace has no unit marker, so it could hold story points. Check each week is an item count, "
    'then set unit to "items" in the inputs file and rerun.'
)
WINDOW_WEEKS = 12
COUNT_STATUSES = ("Testing", "Ready for Test", "Ready to Release", "Released", "Done")
CANCELED = "Canceled"
MIN_ACTIVE_WEEKS = 6
VOLATILE_CV = 1.0
SEARCH_FIELDS = ["summary", "issuetype", "status", "parent", "subtasks", "assignee"]
SCOPE_KEYS = ("epic", "initiative")
SCOPE_DEPENDENT = ("remaining_points", "remaining_items", "scope_file", "epic_order")


class Refusal(Exception):
    pass


def reject_points(data: dict, unit: str | None = None) -> None:
    """Story points no longer drive a forecast. A file that still carries them is refused."""
    chosen = unit if unit is not None else data.get("unit")
    carried = any(not blank(data.get(name)) for name in ("remaining_points", "points_field"))
    if chosen == "points" or carried:
        raise Refusal(POINTS_RETIRED)


def load_json(path: Path, what: str):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        raise Refusal(f"{what} not found: {path}")
    except json.JSONDecodeError as exc:
        raise Refusal(f"{what} is not valid JSON ({path}): {exc}")


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def unit_keys(unit: str) -> tuple[str, str]:
    """The (remaining, parked) key names. Parked is the work waiting in Testing."""
    return f"remaining_{unit}", f"not_in_the_dates_{unit}"


def as_of_date(data: dict) -> date:
    return date.fromisoformat(data["as_of"]) if data.get("as_of") else date.today()


def window_start(data: dict) -> date:
    return monday(as_of_date(data)) - timedelta(weeks=WINDOW_WEEKS)


def queries(inputs_path: Path) -> dict:
    data = load_json(inputs_path, "inputs file")
    reject_points(data)
    if not data.get("assignee"):
        raise Refusal("inputs file is missing required field: assignee")
    start = window_start(data).isoformat()
    statuses = ", ".join(f'"{s}"' for s in COUNT_STATUSES)
    jql = (
        f'assignee = "{data["assignee"]}" AND status changed TO ({statuses}) '
        f'AFTER "{start}" ORDER BY updated ASC'
    )
    return {
        "operations": [{
            "operation": "jira.search_issues",
            "purpose": "pace",
            "payload": {"jql": jql, "fields": SEARCH_FIELDS, "expand": "changelog"},
            "note": (
                "Page through every result; keep each page. Jira truncates the changelog it expands on a search: "
                "when an issue has changelog.total above the histories returned, fetch that issue's remaining "
                "changelog pages and merge them into its changelog.histories before saving. forecast refuses "
                "an incomplete changelog."
            ),
        }],
        "save_results_note": (
            "Save the raw results (one object, or a list of pages, each with an issues list) to a file "
            "and set jira_results_file in the inputs file to its path, relative to the inputs file. "
            f"Also set as_of to {as_of_date(data).isoformat()}, the date this window was built from, "
            "so a rerun reads the same weeks."
        ),
        "as_of": as_of_date(data).isoformat(),
    }


def first_count_date(issue: dict) -> date | None:
    days = []
    for h in issue.get("changelog", {}).get("histories", []):
        if any(i.get("field") == "status" and i.get("toString") in COUNT_STATUSES for i in h.get("items", [])):
            days.append(date.fromisoformat(h["created"][:10]))
    return min(days) if days else None


def ended_canceled(issue: dict) -> bool:
    if (issue.get("fields", {}).get("status") or {}).get("name") == CANCELED:
        return True
    moves = sorted(
        (h["created"], i["toString"])
        for h in issue.get("changelog", {}).get("histories", [])
        for i in h.get("items", []) if i.get("field") == "status"
    )
    return bool(moves) and moves[-1][1] == CANCELED


def pace_from_results(data: dict, base: Path) -> tuple[list[dict], list[str], list[str]]:
    raw = load_json(base / data["jira_results_file"], "Jira results file")
    pages = raw if isinstance(raw, list) else [raw]
    issues = [i for page in pages for i in page.get("issues", [])]
    parents = {(i.get("fields", {}).get("parent") or {}).get("key") for i in issues}
    start = window_start(data)
    end = start + timedelta(weeks=WINDOW_WEEKS)
    totals = {start + timedelta(weeks=n): 0.0 for n in range(WINDOW_WEEKS)}
    for issue in issues:
        f = issue.get("fields", {})
        total = (issue.get("changelog") or {}).get("total")
        have = len((issue.get("changelog") or {}).get("histories", []))
        if isinstance(total, int) and total > have:
            raise Refusal(
                f"changelog for {issue.get('key')} is incomplete ({have} of {total} histories): fetch the remaining "
                "changelog pages for it, merge them into changelog.histories, save the results again and rerun."
            )
        if (f.get("issuetype") or {}).get("name") == "Epic":
            continue
        if ended_canceled(issue) or f.get("subtasks") or issue.get("key") in parents:
            continue
        counted = first_count_date(issue)
        if counted is None or not (start <= counted < end):
            continue
        totals[monday(counted)] += 1
    history = [{"week": w.isoformat(), "points": int(p) if p == int(p) else p} for w, p in sorted(totals.items())]
    return history, [], []


def history_warnings(history: list[dict]) -> list[str]:
    pts = [float(w.get("points", 0)) for w in history]
    warnings = []
    active = sum(1 for p in pts if p > 0)
    if len(pts) < WINDOW_WEEKS or active < MIN_ACTIVE_WEEKS:
        warnings.append(
            f"Short history: {active} of {len(pts)} weeks have items (want {WINDOW_WEEKS} weeks, at least {MIN_ACTIVE_WEEKS} active). Percentiles are weak."
        )
    mean = sum(pts) / len(pts) if pts else 0
    if mean > 0:
        sd = (sum((p - mean) ** 2 for p in pts) / len(pts)) ** 0.5
        if sd / mean > VOLATILE_CV:
            warnings.append(f"Volatile history: weekly Pace varies widely (stdev {sd:.1f} on mean {mean:.1f}). Percentiles are weak.")
    return warnings


def load_history(data: dict, base: Path) -> tuple[list[dict], list[str], list[str]]:
    warnings, unpointed = [], []
    history = data.get("history")
    supplied = history is not None or bool(data.get("history_file"))
    if supplied and data.get("unit") != "items":
        # Saved history keeps the old "points" key, so nothing in the file says what it counts.
        raise Refusal(SAVED_HISTORY_UNMARKED)
    if history is None and data.get("history_file"):
        history = load_json(base / data["history_file"], "history file")
    if history is None and data.get("jira_results_file"):
        if not data.get("as_of"):
            raise Refusal("as_of is required with jira_results_file: the 12 week window must end on a fixed date, or a rerun shifts the dates.")
        history, warnings, unpointed = pace_from_results(data, base)
    history = history or []
    if not any(float(w.get("points", 0)) > 0 for w in history):
        raise Refusal("no history: saved weekly Pace is empty or has no items, so no date can be forecast.")
    return history, warnings + history_warnings(history), unpointed


KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*-\d+$")
NOT_IN_DATES_STATUSES = ("testing", "ready for test")


HOURS_BLOCK = re.compile(
    r"(?im)^[ \t]*hours estimate[ \t]*\n+"
    r"[ \t]*min:[ \t]*(\d+(?:\.\d+)?)[ \t]*\n+"
    r"[ \t]*likely:[ \t]*(\d+(?:\.\d+)?)[ \t]*\n+"
    r"[ \t]*max:[ \t]*(\d+(?:\.\d+)?)[ \t]*$"
)


def _number(raw: str) -> int | float:
    value = float(raw)
    return int(value) if value == int(value) else value


def description_text(value) -> str:
    """Plain text of a Jira description, whether it was saved as a string or as Atlassian document JSON."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    chunks: list[str] = []

    def walk(node) -> None:
        if isinstance(node, list):
            for child in node:
                walk(child)
            return
        if not isinstance(node, dict):
            return
        if isinstance(node.get("text"), str):
            chunks.append(node["text"])
        if node.get("type") == "hardBreak":
            chunks.append("\n")
        for child in node.get("content") or []:
            walk(child)
        if node.get("type") in ("paragraph", "heading"):
            chunks.append("\n")

    walk(value)
    return "".join(chunks)


def hours_estimate(value) -> dict | None:
    """The three-point block in a description, or None when the block is absent or incomplete."""
    match = HOURS_BLOCK.search(description_text(value))
    if not match:
        return None
    low, likely, high = (_number(g) for g in match.groups())
    return {"min": low, "likely": likely, "max": high}


def scope_queries(key: str) -> dict:
    if not KEY_RE.match(key):
        raise Refusal(f"not a Jira key: {key!r}")
    fields = ["summary", "issuetype", "status", "parent", "subtasks", "issuelinks", "description"]
    epics = _epic_subquery(key)
    return {
        "note": (
            "Run the operations in order with the Atlassian tool, paging through every result. Fill {epic_keys} and "
            "{ticket_keys} (comma-separated) from the earlier results. Save all issues merged as "
            '{"issues": [...]} JSON and point scope_file at it. Descriptions are read for an Hours estimate block.'
        ),
        "operations": [
            {"operation": "jira.search_issues", "purpose": "epics with Blocks links",
             "payload": {"jql": epics, "fields": fields}},
            {"operation": "jira.search_issues", "purpose": "tickets under those epics", "needs": ["epic_keys"],
             "payload": {"jql": "issuetype != Epic AND parent in ({epic_keys})", "fields": fields}},
            {"operation": "jira.search_issues", "purpose": "sub-tasks of those tickets", "needs": ["ticket_keys"],
             "payload": {"jql": "parent in ({ticket_keys})", "fields": fields}},
        ],
    }


def _epic_subquery(key: str) -> str:
    return f"issuetype = Epic AND (parent = {key} OR key = {key})"


def _blocks(issue: dict) -> list[tuple[str, str]]:
    """(blocker, blocked) pairs this issue's Blocks links state."""
    me = issue["key"]
    pairs = []
    for link in issue["fields"].get("issuelinks") or []:
        if (link.get("type") or {}).get("name") != "Blocks":
            continue
        if "outwardIssue" in link:
            pairs.append((me, link["outwardIssue"]["key"]))
        if "inwardIssue" in link:
            pairs.append((link["inwardIssue"]["key"], me))
    return pairs


def propose_order(epic_keys: list[str], pairs: list[tuple[str, str]], warnings: list[str]) -> list[str]:
    keys = sorted(epic_keys)
    edges = {(a, b) for a, b in pairs if a in keys and b in keys and a != b}
    order: list[str] = []
    left = list(keys)
    while left:
        ready = [k for k in left if not any(b == k and a in left for a, b in edges)]
        if not ready:
            warnings.append("Blocks links form a cycle among " + ", ".join(left) + "; order for these falls back to key order. Confirm the order.")
            ready = [left[0]]
        order.append(ready[0])
        left.remove(ready[0])
    return order


def scope(data: dict, base: Path, unit: str = DEFAULT_UNIT) -> dict:
    saved = load_json(base / data["scope_file"], "scope file")
    issues = {i["key"]: i for i in saved.get("issues", [])}
    epics = [k for k, i in issues.items() if i["fields"]["issuetype"]["name"] == "Epic"]
    warnings: list[str] = []

    def epic_of(issue: dict):
        seen = set()
        while issue and issue["key"] not in seen:
            seen.add(issue["key"])
            parent = (issue["fields"].get("parent") or {}).get("key")
            if parent in epics:
                return parent
            issue = issues.get(parent)
        return None

    pairs = [p for k in epics for p in _blocks(issues[k])]
    override = data.get("epic_order")
    if override:
        if not isinstance(override, list) or not all(isinstance(k, str) for k in override):
            raise Refusal("epic_order must be a list of epic keys")
        counts = Counter(override)
        repeated = sorted(k for k, n in counts.items() if n > 1)
        if repeated:
            raise Refusal("epic_order repeats epics: " + ", ".join(repeated))
        unknown = [k for k in override if k not in epics]
        if unknown:
            raise Refusal("epic_order names epics not in the saved scope: " + ", ".join(unknown))
        order = list(override) + [k for k in propose_order(epics, pairs, warnings) if k not in override]
        source = "inputs"
    else:
        order = propose_order(epics, pairs, warnings)
        source = "blocks"
    remaining_key, parked_key = unit_keys(unit)
    rows = {k: {"epic": k, remaining_key: 0, parked_key: 0, "_children": 0} for k in order}
    ticket_hours: dict[str, list[dict]] = {k: [] for k in order}
    for issue in issues.values():
        f = issue["fields"]
        if f["issuetype"]["name"] == "Epic":
            continue
        epic = epic_of(issue)
        if epic is None:
            continue
        rows[epic]["_children"] += 1
        estimate = hours_estimate(f.get("description"))
        if estimate:
            ticket_hours[epic].append({"ticket": issue["key"], **estimate})
        if f.get("subtasks"):
            continue
        status = f["status"]
        if status["statusCategory"]["key"] == "done" or status["name"].lower() == "canceled":
            continue
        if status["name"].lower() in NOT_IN_DATES_STATUSES:
            rows[epic][parked_key] += 1
        else:
            rows[epic][remaining_key] += 1
    for key in order:
        estimate = hours_estimate(issues[key]["fields"].get("description"))
        if estimate:
            rows[key]["hours_estimate"] = estimate
        if ticket_hours[key]:
            rows[key]["ticket_hours"] = sorted(ticket_hours[key], key=lambda row: row["ticket"])
    return {
        "initiative": data.get("initiative"),
        "order_source": source,
        "epics": [rows[k] for k in order],
        parked_key: sum(r[parked_key] for r in rows.values()),
        "warnings": warnings,
    }


def percentile(sorted_values: list[int], pct: int) -> int:
    rank = max(1, math.ceil(pct / 100 * len(sorted_values)))
    return sorted_values[rank - 1]


def parse_share(raw) -> tuple[float, float]:
    vals = [raw] if isinstance(raw, (int, float)) and not isinstance(raw, bool) else raw
    ok = (
        isinstance(vals, list) and len(vals) in (1, 2)
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals)
    )
    if ok:
        low, high = float(vals[0]), float(vals[-1])
        ok = 0 < low <= high <= 1
    if not ok:
        raise Refusal(f"capacity_share must be a number or [low, high] with 0 < low <= high <= 1, got {raw!r}")
    return low, high


def parse_december_factor(raw) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw <= 0:
        raise Refusal(f"december_factor must be a number above 0, got {raw!r}")
    return float(raw)


def parse_soak_weeks(raw) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise Refusal(f"soak_weeks must be a whole number of weeks, 0 or more, got {raw!r}")
    return raw


def parse_freezes(raw) -> list[tuple[date, date, str | None]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise Refusal(f"freezes must be a list of {{start, end}} dates, got {raw!r}")
    out = []
    for f in raw:
        try:
            start, end = date.fromisoformat(f["start"]), date.fromisoformat(f["end"])
        except (TypeError, KeyError, ValueError):
            raise Refusal(f"freezes entries need ISO start and end dates, got {f!r}")
        if end < start:
            raise Refusal(f"freezes entry ends before it starts: {f!r}")
        out.append((start, end, f.get("name")))
    return out


def parse_sprints(data: dict, start: date) -> tuple[int, date] | None:
    """The sprint cadence (length in weeks, first sprint's start), or None when no sprint input is set."""
    length, first = data.get("sprint_weeks"), data.get("sprint_start")
    if blank(length) and blank(first):
        return None
    if blank(length) or blank(first):
        raise Refusal("sprint_weeks and sprint_start must be set together")
    if isinstance(length, bool) or not isinstance(length, int) or length < 1:
        raise Refusal(f"sprint_weeks must be a whole number of weeks, 1 or more, got {length!r}")
    if not valid_date(first):
        raise Refusal(f"sprint_start must be an ISO date (YYYY-MM-DD), got {first!r}")
    first = date.fromisoformat(first)
    if first > start:
        raise Refusal(f"sprint_start {first.isoformat()} is after start_date {start.isoformat()}: start the cadence on or before the work.")
    return length, first


def sprint_of(day: date, sprints: tuple[int, date]) -> dict:
    length, first = sprints
    n = (day - first).days // (7 * length)
    begin = first + timedelta(weeks=n * length)
    return {"number": n + 1, "start": begin.isoformat(), "end": (begin + timedelta(weeks=length, days=-1)).isoformat()}


def clear_of_freezes(day: date, freezes: list[tuple[date, date, str | None]]) -> date:
    moved = True
    while moved:
        moved = False
        for start, end, _ in freezes:
            if start <= day <= end:
                day, moved = end + timedelta(days=1), True
    return day


def simulate_chain(cumulative: list[float], paces: list[float], share: tuple[float, float], trials: int, seed: int,
                   week_factor=lambda week: 1.0) -> tuple[list[list[int]], int]:
    """Run the epics in order in each trial. cumulative[i] is points needed through epic i.

    Returns, per epic, the sorted weeks at which each whole run finished that epic, and how many
    runs hit MAX_WEEKS before finishing (their weeks are the cap, not a real finish).
    """
    rng = random.Random(seed)
    per_epic: list[list[int]] = [[] for _ in cumulative]
    capped = 0
    for _ in range(trials):
        s = rng.uniform(*share)
        done, weeks, i = 0.0, 0, 0
        while i < len(cumulative):
            while i < len(cumulative) and done >= cumulative[i]:
                per_epic[i].append(weeks)
                i += 1
            if i == len(cumulative):
                break
            if weeks >= MAX_WEEKS:
                capped += 1
                for j in range(i, len(cumulative)):
                    per_epic[j].append(weeks)
                break
            done += rng.choice(paces) * s * week_factor(weeks)
            weeks += 1
    return [sorted(w) for w in per_epic], capped


def parse_percentiles(text: str | None) -> list[int]:
    if text is None:
        return [LIKELY_PERCENTILE, DUE_PERCENTILE]
    try:
        levels = [int(p) for p in text.split(",")]
    except ValueError:
        levels = []
    if not levels or any(not 1 <= p <= 100 for p in levels):
        raise Refusal(f"percentiles must be a comma-separated list of whole numbers from 1 to 100, got {text!r}")
    return sorted(set(levels))


def refuse_childless(rows: dict[str, dict], epics: list[str]) -> None:
    """An epic with no child tickets has no date. Its hours estimate, when present, is only a size."""
    bare = []
    for key in epics:
        row = rows.get(key)
        if row is None or row.get("_children"):
            continue
        estimate = row.get("hours_estimate")
        size = ""
        if estimate:
            size = f" Hours estimate: min {estimate['min']}, likely {estimate['likely']}, max {estimate['max']}."
        bare.append(f"{key} has no child tickets, so it has no date.{size} Split it into tickets first.")
    if bare:
        raise Refusal(" ".join(bare))


def forecast(inputs_path: Path, percentiles: str | None = None, unit: str | None = None) -> dict:
    levels = parse_percentiles(percentiles)
    data = load_json(inputs_path, "inputs file")
    unit = unit or data.get("unit") or DEFAULT_UNIT
    reject_points(data, unit)
    if unit not in UNITS:
        raise Refusal(f"unit must be one of {', '.join(UNITS)}, got {unit!r}")
    remaining_key, _ = unit_keys(unit)
    scoped = scope(data, inputs_path.parent, unit) if data.get("scope_file") else None
    rows = {r["epic"]: r for r in scoped["epics"]} if scoped else {}
    chain_epics = None
    if scoped and remaining_key not in data:
        if data.get("epic"):
            if data["epic"] not in rows:
                raise Refusal(
                    f"epic {data['epic']} is not in the saved scope ({', '.join(rows)}): rerun queries scope for it "
                    "and update scope_file, or clear epic to forecast the whole chain."
                )
            data[remaining_key] = rows[data["epic"]][remaining_key]
        else:
            chain_epics = scoped["epics"]
            data[remaining_key] = sum(r[remaining_key] for r in chain_epics)
    if scoped:
        dated = [data["epic"]] if data.get("epic") else [r["epic"] for r in (chain_epics or [])]
        refuse_childless(rows, dated)
        for row in scoped["epics"]:
            row.pop("_children", None)
    for key in (remaining_key, "start_date"):
        if key not in data:
            raise Refusal(f"inputs file is missing required field: {key}")
    history, warnings, unpointed = load_history(data, inputs_path.parent)
    start = date.fromisoformat(data["start_date"])
    share = parse_share(data.get("capacity_share", [1, 1]))
    december = parse_december_factor(data.get("december_factor"))
    soak = parse_soak_weeks(data.get("soak_weeks"))
    freezes = parse_freezes(data.get("freezes"))
    seed = int(data.get("seed", 0))
    trials = int(data.get("trials", DEFAULT_TRIALS))
    expiry_days = int(data.get("expiry_days", DEFAULT_EXPIRY_DAYS))
    sprints = parse_sprints(data, start)
    paces = [float(w["points"]) for w in history]
    if chain_epics:
        cumulative, total = [], 0.0
        for r in chain_epics:
            total += r[remaining_key]
            cumulative.append(total)
    else:
        cumulative = [float(data[remaining_key])]
    def week_factor(week: int) -> float:
        return december if december and (start + timedelta(weeks=week)).month == 12 else 1.0

    all_weeks, capped = simulate_chain(cumulative, paces, share, trials, seed, week_factor)

    def at(weeks: list[int], pct: int) -> str:
        return (start + timedelta(weeks=percentile(weeks, pct))).isoformat()

    def dates(weeks: list[int]) -> dict:
        return {str(p): at(weeks, p) for p in levels}

    def sprint_fields(weeks: list[int]) -> dict:
        if sprints is None:
            return {}
        return {
            "likely_sprint": sprint_of(date.fromisoformat(at(weeks, LIKELY_PERCENTILE)), sprints),
            "due_sprint": sprint_of(date.fromisoformat(at(weeks, DUE_PERCENTILE)), sprints),
            "sprints": {str(p): sprint_of(date.fromisoformat(at(weeks, p)), sprints) for p in levels},
        }

    def production(weeks: list[int]) -> dict:
        if soak is None:
            return {"likely_date": None, "due_date": None, "dates": {}, "note": NO_SOAK_NOTE}

        def cutover(pct: int) -> str:
            finish = start + timedelta(weeks=percentile(weeks, pct) + soak)
            return clear_of_freezes(finish, freezes).isoformat()

        return {
            "likely_date": cutover(LIKELY_PERCENTILE),
            "due_date": cutover(DUE_PERCENTILE),
            "dates": {str(p): cutover(p) for p in levels},
            "soak_weeks": soak,
            "note": None,
        }

    if capped:
        warnings.append(
            f"{capped} of {trials} trials hit the {MAX_WEEKS} week cap without finishing, so their dates are the cap, "
            "not a forecast. Pace is too low for the remaining work; do not trust these dates."
        )
    last = all_weeks[-1]
    assumptions = [{"factor": "capacity_share", "value": list(share), "label": ASSUMED}]
    if december is not None:
        assumptions.append({"factor": "december_factor", "value": december, "label": ASSUMED})
    if freezes:
        assumptions.append({
            "factor": "freezes",
            "value": [{"start": a.isoformat(), "end": b.isoformat(), "name": n} for a, b, n in freezes],
            "label": ASSUMED,
        })
    if soak is not None:
        assumptions.append({"factor": "soak_weeks", "value": soak, "label": ASSUMED})
    result = {
        "epic": data.get("epic"),
        "unit": unit,
        "likely_date": at(last, LIKELY_PERCENTILE),
        "likely_percentile": LIKELY_PERCENTILE,
        "due_date": at(last, DUE_PERCENTILE),
        "due_percentile": DUE_PERCENTILE,
        "percentiles": levels,
        "dates": dates(last),
        "production": production(last),
        **sprint_fields(last),
        "expiry": (as_of_date(data) + timedelta(days=expiry_days)).isoformat(),
        "refresh_trigger": refresh_trigger(unit),
        "assumptions": assumptions,
        "history": history,
        "warnings": warnings,
        "unpointed": unpointed,
        "inputs": {
            remaining_key: data[remaining_key],
            "start_date": data["start_date"],
            "capacity_share": list(share),
            "seed": seed,
            "trials": trials,
        },
    }
    if sprints:
        result["sprint_cadence"] = {"length_weeks": sprints[0], "start": sprints[1].isoformat()}
    if chain_epics:
        result["chain"] = [
            {
                "epic": r["epic"],
                remaining_key: r[remaining_key],
                "likely_date": at(w, LIKELY_PERCENTILE),
                "likely_percentile": LIKELY_PERCENTILE,
                "due_date": at(w, DUE_PERCENTILE),
                "due_percentile": DUE_PERCENTILE,
                "dates": dates(w),
                "production": production(w),
                **sprint_fields(w),
            }
            for r, w in zip(chain_epics, all_weeks)
        ]
    if scoped:
        result["scope"] = scoped
    return result


PROSE_SECTIONS = (
    ("deferred_scope", "Deferred scope"),
    ("waits_outside_the_plan", "Waits outside the plan"),
    ("risks", "Risks"),
    ("asks_of_manager", "Asks of the manager"),
)


def plain(text: str) -> str:
    return str(text).replace("\u2014", ", ").replace("\u2013", "-")


def prose_block(prose: dict, key: str) -> str:
    value = prose.get(key)
    items = value if isinstance(value, list) else [value]
    items = [plain(i).strip() for i in items if isinstance(i, str) and i.strip()]
    if not items:
        raise Refusal(f"prose file is missing required section: {key}")
    if isinstance(value, list):
        return "\n".join(f"- {i}" for i in items)
    return items[0]


def production_section(fc: dict, chain: list[dict]) -> list[str]:
    """Production cutover dates, kept apart from epic finish dates. Empty for output that has no production block."""
    top = fc.get("production")
    if top is None:
        return []
    lines = ["## Production cutover", ""]
    if top.get("likely_date") is None:
        return lines + [plain(top.get("note") or NO_SOAK_NOTE), ""]
    rows = [(r["epic"], r.get("production") or top) for r in chain] if fc.get("chain") else [(chain[0]["epic"], top)]
    lines += ["| Epic | Production likely date | Production due date |", "| --- | --- | --- |"]
    lines += [f"| {epic} | {p['likely_date']} | {p['due_date']} |" for epic, p in rows]
    return lines + ["", f"Epic finish plus {top.get('soak_weeks')} soak weeks, moved past any freeze.", ""]


def sprint_section(fc: dict, chain: list[dict]) -> list[str]:
    """Each epic's sprint for its Likely and Due dates. Empty for a forecast that has no sprint cadence."""
    if "likely_sprint" not in fc:
        return []
    label = lambda s: f"Sprint {s['number']} ({s['start']} to {s['end']})"
    rows = chain if fc.get("chain") else [{"epic": chain[0]["epic"], **{k: fc[k] for k in ("likely_sprint", "due_sprint")}}]
    cadence = fc.get("sprint_cadence") or {}
    out = ["## Sprints", "", "| Epic | Likely sprint | Due sprint |", "| --- | --- | --- |"]
    out += [f"| {r['epic']} | {label(r['likely_sprint'])} | {label(r['due_sprint'])} |" for r in rows]
    return out + ["", f"Sprints are {cadence.get('length_weeks')} weeks long, counted from {cadence.get('start')}.", ""]


def size_section(fc: dict) -> list[str]:
    """Hours estimates from descriptions. They describe size and do not set the dates."""
    scope = fc.get("scope") or {}
    if fc.get("chain"):
        wanted = {r["epic"] for r in fc["chain"]}
    elif fc.get("epic"):
        wanted = {fc["epic"]}
    else:
        wanted = set()
    rows = [r for r in scope.get("epics", []) if r.get("epic") in wanted and (r.get("hours_estimate") or r.get("ticket_hours"))]
    if not rows:
        return []
    lines = ["## Size", "", "Hours estimates describe size. They do not set the dates.", "",
             "| Ticket | Min | Likely | Max |", "| --- | --- | --- | --- |"]
    for row in rows:
        estimate = row.get("hours_estimate")
        if estimate:
            lines.append(f"| {row['epic']} | {estimate['min']} | {estimate['likely']} | {estimate['max']} |")
        for ticket in row.get("ticket_hours") or []:
            lines.append(f"| {ticket['ticket']} | {ticket['min']} | {ticket['likely']} | {ticket['max']} |")
    return lines + [""]


def render(forecast_path: Path, prose_path: Path) -> str:
    fc = load_json(forecast_path, "forecast file")
    prose = load_json(prose_path, "prose file")
    if not isinstance(fc, dict) or "likely_date" not in fc or "due_date" not in fc or "expiry" not in fc:
        raise Refusal("forecast file is not forecast output (needs likely_date, due_date, expiry)")
    if not isinstance(prose, dict):
        raise Refusal("prose file must be a JSON object")
    blocks = {key: prose_block(prose, key) for key, _ in PROSE_SECTIONS}
    unit = fc.get("unit", DEFAULT_UNIT)
    rem, parked_key = unit_keys(unit)
    chain = fc.get("chain") or [
        {"epic": fc.get("epic") or "Epic", "likely_date": fc["likely_date"], "due_date": fc["due_date"]}
    ]
    total = (fc.get("inputs") or {}).get(rem)
    if total is None:
        total = sum(r.get(rem, 0) for r in chain)
    paces = [w["points"] for w in fc.get("history", [])]
    pace = f"{sum(paces) / len(paces):.1f}".rstrip("0").rstrip(".") if paces else "unknown"
    scope_block = fc.get("scope") or {}
    if fc.get("chain"):
        parked = scope_block.get(parked_key) or 0
    else:
        row = next((r for r in scope_block.get("epics", []) if r.get("epic") == fc.get("epic")), {})
        parked = row.get(parked_key) or 0
    warnings = list(fc.get("warnings", [])) + list(scope_block.get("warnings", []))
    if fc.get("unpointed"):
        warnings.append("Unpointed tickets left out of the sums: " + ", ".join(fc["unpointed"]))
    out = [f"# {plain(prose.get('title') or 'Plan')}", "", "## Dates", "",
           "| Epic | Likely date | Due date |", "| --- | --- | --- |"]
    out += [f"| {r['epic']} | {r['likely_date']} | {r['due_date']} |" for r in chain]
    out += ["", f"Likely date: the date by which {fc.get('likely_percentile', LIKELY_PERCENTILE)}% of runs finish.",
            f"Due date: the date by which {fc.get('due_percentile', DUE_PERCENTILE)}% of runs finish.", ""]
    out += size_section(fc)
    out += sprint_section(fc, chain)
    out += production_section(fc, chain)
    for key, heading in PROSE_SECTIONS:
        out += [f"## {heading}", "", blocks[key], ""]
    out += ["## How the dates were built", "",
            f"- Remaining work: {total} {unit}.",
            f"- Pace: {pace} {unit} per week, the mean of {len(paces)} weeks of history.",
            f"- Epic order: {', '.join(r['epic'] for r in chain)}.",
            f"- Review date: {fc['expiry']}."]
    if parked:
        out.append(f"- Not in the dates: {parked} {unit} waiting in Testing.")
    out += ["", "## Assumptions", ""]
    out += [f"- {a['factor']}: {json.dumps(a['value'])} ({a['label']})" for a in fc.get("assumptions", [])] or ["- None."]
    out += ["", "## Data-quality warnings", ""]
    out += [f"- {plain(w)}" for w in warnings] or ["No data-quality warnings."]
    out += ["", "## Expiry", "", f"Expires {fc['expiry']}. {plain(fc.get('refresh_trigger', ''))}".rstrip(), ""]
    return "\n".join(out)


KNOWN_INPUTS = (
    "epic", "initiative", "remaining_points", "remaining_items", "start_date", "capacity_share", "assignee",
    "as_of", "points_field", "jira_results_file", "history", "history_file", "scope_file", "epic_order",
    "december_factor", "freezes", "soak_weeks", "seed", "trials", "expiry_days", "unit",
    "sprints", "sprint_weeks", "sprint_start",
)


def blank(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def valid_date(value) -> bool:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def inputs_missing(data: dict) -> list[dict]:
    """The required inputs the file lacks, each with the question to ask. Empty means ask nothing."""
    missing = []

    def ask(key: str, question: str) -> None:
        missing.append({"key": key, "question": question})

    has = lambda *keys: any(not blank(data.get(k)) for k in keys)
    if not has("epic", "initiative", "scope_file"):
        ask("scope", "Which initiative or epics do you want to plan (Jira key)?")
    if not has("remaining_items", "scope_file"):
        ask("remaining", "How many open tickets remain on the epic?")
    if not valid_date(data.get("start_date")):
        ask("start_date", "On what date does the work start (YYYY-MM-DD)?")
    if not has("history", "history_file", "jira_results_file"):
        if blank(data.get("assignee")):
            ask("assignee", "Whose Pace should the forecast read (Jira assignee)?")
        ask("pace", "Pace is not saved yet. Run `queries pace`, run the search through the Atlassian tool and "
                    "save the raw results: what is the file path?")
    if blank(data.get("history")) and blank(data.get("history_file")) and not blank(data.get("jira_results_file")) \
            and blank(data.get("as_of")):
        ask("as_of", "What date should the 12 week window end on (YYYY-MM-DD)? Use the date the Jira results were saved.")
    if data.get("sprints") is True or has("sprint_weeks", "sprint_start"):
        if blank(data.get("sprint_weeks")):
            ask("sprint_weeks", "How many weeks long is a sprint?")
        if not valid_date(data.get("sprint_start")):
            ask("sprint_start", "On what date does a sprint start (YYYY-MM-DD)? Any past sprint's first day works.")
    return missing


def inputs_report(data: dict) -> dict:
    missing = inputs_missing(data)
    return {"complete": not missing, "missing": missing}


def inputs_value(key: str, raw: str):
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        value = raw
    optional = key == "sprint_start" and blank(value)  # blank clears the optional cadence
    if key in ("start_date", "as_of", "sprint_start") and not optional and not valid_date(value):
        raise Refusal(f"{key} must be an ISO date (YYYY-MM-DD), got {raw!r}")
    if key == "history":
        ok = isinstance(value, list) and all(
            isinstance(w, dict) and valid_date(w.get("week")) and isinstance(w.get("points"), (int, float))
            for w in value
        )
        if not ok:
            raise Refusal('history must be a list of {"week": "YYYY-MM-DD", "points": N}')
    return value


def inputs_set(path: Path, pairs: list[str]) -> dict:
    data = load_json(path, "inputs file") if path.exists() else {}
    if not isinstance(data, dict):
        raise Refusal(f"inputs file must hold a JSON object: {path}")
    updates = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not key:
            raise Refusal(f"expected key=value, got {pair!r}")
        if key not in KNOWN_INPUTS:
            raise Refusal(f"unknown input {key!r}; known: {', '.join(KNOWN_INPUTS)}")
        updates[key] = inputs_value(key, raw)
    changed = any(k in updates and updates[k] != data.get(k) for k in SCOPE_KEYS)
    reject_points({**data, **updates})
    if changed and any(not blank(data.get(k)) for k in SCOPE_KEYS):
        # The scope key changed: work tied to the old key is stale. Pace history and the other keys stay.
        for k in SCOPE_DEPENDENT + SCOPE_KEYS:
            if k not in updates:
                data.pop(k, None)
    data.update(updates)
    data["saved_on"] = date.today().isoformat()
    path.write_text(json.dumps(data, indent=2) + "\n")
    return inputs_report(data)


def inputs_check(path: Path) -> dict:
    data = load_json(path, "inputs file") if path.exists() else {}
    if not isinstance(data, dict):
        raise Refusal(f"inputs file must hold a JSON object: {path}")
    reject_points(data)
    return inputs_report(data)


def writeback_edits(data: dict) -> list[dict]:
    """One edit per epic: Start date is the saved input, and the Jira due date is the Due date."""
    rows = data.get("chain") or ([{"epic": data.get("epic"), "due_date": data.get("due_date")}] if data.get("epic") else [])
    if not rows:
        raise Refusal("forecast has no epic to write back")
    start = (data.get("inputs") or {}).get("start_date")
    if not valid_date(start):
        raise Refusal("forecast has no start date to write back")
    edits = []
    for row in rows:
        if not row.get("epic") or not valid_date(row.get("due_date")):
            raise Refusal(f"forecast has no epic or Due date to write back: {row}")
        edits.append({"epic": row["epic"], "start_date": start, "duedate": row["due_date"]})
    return edits


def writeback_code(edits: list[dict]) -> str:
    return hashlib.sha256(json.dumps(edits, sort_keys=True).encode()).hexdigest()[:12]


def writeback(forecast_path: Path, mode: str, confirm: str | None) -> dict:
    edits = writeback_edits(load_json(forecast_path, "forecast file"))
    code = writeback_code(edits)
    if mode == "dry-run":
        return {"dry_run": True, "edits": edits, "note": "Nothing was changed or emitted."}
    if mode == "prepare":
        return {
            "edits": edits, "code": code,
            "ask": f"Show the edits to the user, then ask: Write these start dates and due dates to Jira? (yes / no). "
                   f"Only on 'yes': forecaster.py writeback emit --forecast <file> --confirm {code}",
        }
    if confirm != code:
        raise Refusal("write-back not confirmed: the code is missing or does not match this forecast; "
                      "run 'writeback prepare' and ask the user first")
    return {"descriptors": [
        {"operation": "jira.edit_issue",
         "payload": {"cloudId": "<cloud_id>", "issueIdOrKey": e["epic"],
                     "fields": {START_DATE_FIELD: e["start_date"], "duedate": e["duedate"]},
                     "contentFormat": "markdown"},
         "note": "Run with editJiraIssue. Sets the Start date to the saved start date and the Due date to the Due date (85%)."}
        for e in edits]}


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < MIN_PYTHON:
        print("forecaster needs Python 3.11 or newer.", file=sys.stderr)
        return 3
    parser = argparse.ArgumentParser(prog="forecaster")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("forecast", help="forecast one epic from an inputs file and saved Pace")
    p.add_argument("--inputs", required=True, type=Path)
    p.add_argument("--unit", choices=UNITS, help="count finished and open leaf tickets (the only unit)")
    p.add_argument("--percentiles", help="comma-separated levels, default 50,85 (for example 50,70,95)")
    q = sub.add_parser("queries", help="emit the Jira operations to run; never calls Jira")
    qsub = q.add_subparsers(dest="mode", required=True)
    qp = qsub.add_parser("pace", help="resolved-ticket search with changelog for Pace")
    qp.add_argument("--inputs", required=True, type=Path)
    qs = qsub.add_parser("scope", help="initiative and epic search with Blocks links")
    qs.add_argument("--key", required=True, help="initiative or epic key")
    qs.add_argument("--inputs", type=Path, help="inputs file; a file that still carries story points is refused")
    r = sub.add_parser("render", help="print the plan as Confluence-ready markdown")
    r.add_argument("--forecast", required=True, type=Path, help="output of the forecast command")
    r.add_argument("--prose", required=True, type=Path, help="JSON with the four prose sections")
    i = sub.add_parser("inputs", help="check or write the saved inputs file; never calls Jira")
    isub = i.add_subparsers(dest="mode", required=True)
    ic = isub.add_parser("check", help="list missing required inputs, each with a question")
    ic.add_argument("--inputs", required=True, type=Path)
    iset = isub.add_parser("set", help="write key=value answers, keeping every other key")
    iset.add_argument("--inputs", required=True, type=Path)
    iset.add_argument("pairs", nargs="+", metavar="key=value", help="value is JSON when it parses, else text")
    w = sub.add_parser("writeback", help="emit Jira edits that set each epic's due date; never calls Jira")
    w.add_argument("--forecast", required=True, type=Path, help="output of the forecast command")
    w.add_argument("--dry-run", action="store_true", help="list the edits; emit nothing executable")
    wsub = w.add_subparsers(dest="mode")
    wsub.add_parser("prepare", help="list the edits and print the confirm code")
    we = wsub.add_parser("emit", help="print the edit descriptors; needs the code from prepare")
    we.add_argument("--confirm", help="code from prepare, only after the user said yes")
    args = parser.parse_args(argv)
    try:
        if args.command == "inputs":
            result = inputs_check(args.inputs) if args.mode == "check" else inputs_set(args.inputs, args.pairs)
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "writeback":
            mode = "dry-run" if args.dry_run else args.mode
            if mode is None:
                raise Refusal("writeback needs --dry-run, prepare or emit")
            print(json.dumps(writeback(args.forecast, mode, getattr(args, "confirm", None)), indent=2))
            return 0
        if args.command == "render":
            print(render(args.forecast, args.prose))
            return 0
        if args.command == "queries":
            if args.mode == "pace":
                result = queries(args.inputs)
            else:
                if args.inputs:
                    reject_points(load_json(args.inputs, "inputs file"))
                result = scope_queries(args.key)
        else:
            result = forecast(args.inputs, args.percentiles, args.unit)
    except Refusal as exc:
        print(f"forecaster: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
