"""Jira adapter. Payloads follow the Atlassian createJiraIssue / editJiraIssue shape."""

from __future__ import annotations

import html as _html
import re

from lookup import lookup_ci

NAME = "jira"
FIELDS = {
    "operation": "str", "key": "str", "summary": "str", "description": "str", "issue_type": "str",
    "priority": "str", "parent": "str", "assignee": "str", "labels": "list", "components": "list",
    "project_key": "str", "cloud_id": "str", "sprint": "str", "parent_waiver": "str", "fields": "object",
}
DRAFT_KEYS = set(FIELDS)
MERGE_LIST_KEYS = {"labels", "components"}
DISPLAY_ORDER = ("key", "project_key", "issue_type", "summary", "sprint", "priority", "parent", "assignee",
                 "labels", "components")
METADATA_KINDS = ("issue-types", "fields", "parent", "sprint", "epic", "roadmap")
IDENT_KEYS = ("project_key", "cloud_id")
SUPPORTS_EXTRA = True
NORMALIZE_LABELS = True

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]+-[0-9]+$")
PROJECT_RE = re.compile(r"^[A-Z][A-Z0-9_]+$")
SUBTASK_TYPES = {"sub-task", "subtask"}
SKIP_META = {"project", "issuetype", "reporter", "attachment", "issuelinks"}

# Profile keys map to fixed Jira field ids. Each shape says how the config value is sent.
TEAM_FIELD = "customfield_10001"
PROFILE_FIELDS = {
    "team": (TEAM_FIELD, "raw"),
    "qa_assignee": ("customfield_10741", "accounts"),
    "project_manager": ("customfield_10940", "account"),
    "product_domain": ("customfield_12409", "option"),
    "tech_domain": ("customfield_10691", "option"),
}
SPRINT_INTENTS = ("current", "backlog")
FIELD_TO_DRAFT = {
    "summary": "summary", "description": "description", "priority": "priority",
    "labels": "labels", "components": "components", "assignee": "assignee", "parent": "parent",
}

CONFIG_TEMPLATE = '''# ticketer team config (Jira). Replace every REPLACE_ME, then review with your team.
tracker = "jira"

# Fields a create must carry. Name a customfield_NNNNN to require it in the draft's "fields".
required = ["summary", "description", "issue_type", "labels"]

# Fields that may never be empty, on create or when an update touches them.
forbid_empty = ["labels"]

# Lowercase kebab-case labels (Jira labels are case-sensitive and cannot contain spaces).
normalize_labels = true

# Reject a create when a description lacks a section its issue-type template requires.
enforce_templates = true

# Set to a fixed line to prepend to created descriptions, or leave empty.
ai_disclosure = ""

# Refuse to validate until tracker metadata has been fetched and stored.
require_metadata = false

[defaults]
cloud_id = "REPLACE_ME"       # Atlassian cloud id or site hostname
project_key = "REPLACE_ME"    # e.g. "PROJ"
# components = ["Backend"]
# labels = ["team-label"]
# priority = "Medium"

# Who the team is. Filled into every create. Team is set by an edit right after create.
[profile]
team = "REPLACE_ME"              # raw Team option id
# qa_assignee = "REPLACE_ME"     # accountId
# project_manager = "REPLACE_ME" # accountId
# product_domain = "REPLACE_ME"  # option name
# tech_domain = "REPLACE_ME"     # option name

# Sprint assignment. Create only: each eligible draft must say sprint = "current" or "backlog".
# [sprint]
# board_id = 448
# name_prefix = "ECP - "
# field = "customfield_10021"
# issue_types = ["Story", "Task", "Bug"]

# Title rules. Pattern is a regex the whole summary must match.
# [summary]
# pattern = '\\s*[^|\\s][^|]*\\|\\s*[^|\\s][^|]*(\\|\\s*[^|\\s][^|]*)?'
# max_length = 120
# guide = "Area | Subarea | Description, or service | Description."
# exempt_types = []

# Parent candidate lists. Each list is cached for these hours (defaults shown).
# [epics]
# cache_hours = 4            # the team's open Epics
# roadmap_cache_hours = 24  # open Projects and Initiatives

[extra]
# Team-specific fields, sent as additional_fields on create. Take ids from the tracker's field metadata.
# customfield_10001 = "REPLACE_ME"
'''


def scope(draft):
    return draft.get("project_key") or ""


def metadata_needs(draft, scope_value, metadata=None, config=None):
    project = scope_value or "<project_key>"
    cloud = draft.get("cloud_id") or "<cloud_id>"
    needs = []
    have = metadata or {}
    if "issue_types" not in have:
        needs.append({
            "kind": "issue-types", "operation": "jira.get_project_issue_types",
            "payload": {"cloudId": cloud, "projectIdOrKey": project},
            "then": "ticketer.py metadata store --tracker jira --scope %s --kind issue-types --input -" % project,
        })
    if (draft.get("operation") == "create" and draft.get("issue_type")
            and draft["issue_type"] not in (have.get("fields") or {})):
        needs.append({
            "kind": "fields", "operation": "jira.get_create_fields",
            "payload": {"cloudId": cloud, "projectIdOrKey": project, "issueTypeId": "<id of '%s' from issue-types>" % draft["issue_type"]},
            "then": "ticketer.py metadata store --tracker jira --scope %s --kind fields --issue-type '%s' --input -" % (project, draft["issue_type"]),
        })
    sprint = sprint_config(config or {})
    if sprint and draft.get("sprint") == "current" and "sprints" not in have:
        needs.append({
            "kind": "sprint", "operation": "jira.list_board_sprints",
            "payload": {"cloudId": cloud, "boardId": sprint["board_id"], "state": "active"},
            "then": "ticketer.py metadata store --tracker jira --scope %s --kind sprint --input -" % project,
        })
    return needs


def profile_fields(config):
    """Profile values as Jira field payloads. Only the keys the config sets."""
    out = {}
    for name, value in (config.get("profile") or {}).items():
        if name in PROFILE_FIELDS and value:
            field, shape = PROFILE_FIELDS[name]
            out[field] = _profile_value(shape, value)
    return out


def _profile_value(shape, value):
    if shape == "raw":
        return value
    if shape == "account":
        return {"accountId": value}
    if shape == "accounts":
        return [{"accountId": value}]
    return {"value": value}


def sprint_config(config):
    return config.get("sprint") or {}


def sprint_eligible(issue_type, config):
    names = sprint_config(config).get("issue_types") or []
    return bool(issue_type) and any(str(n).casefold() == issue_type.casefold() for n in names)


def matching_sprints(sprints, config):
    prefix = sprint_config(config).get("name_prefix") or ""
    return [s for s in sprints or [] if str(s.get("name", "")).startswith(prefix)]


def context_extra(config, issue_type, metadata):
    sprint = sprint_config(config)
    if not sprint:
        return {"sprint": {"configured": False}}
    cached = metadata is not None and "sprints" in metadata
    matched = matching_sprints(metadata.get("sprints"), config) if cached else []
    return {"sprint": {
        "configured": True,
        "eligible": sprint_eligible(issue_type, config),
        "board_id": sprint.get("board_id"),
        "name_prefix": sprint.get("name_prefix"),
        "cached": cached,
        "current": matched[0] if len(matched) == 1 else None,
        "matches": len(matched) if cached else None,
    }}


def _items(raw, *keys):
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        for key in keys:
            value = raw.get(key)
            if isinstance(value, list):
                return value
            if isinstance(value, dict):
                return [{**v, "fieldId": k} for k, v in value.items() if isinstance(v, dict)]
    return []


def _scalar(value):
    if isinstance(value, dict):
        for key in ("value", "name", "id"):
            if value.get(key) is not None:
                return str(value[key])
        return None
    if isinstance(value, list):
        return [_scalar(v) for v in value]
    return None if value is None else str(value)


def _failure_message(raw):
    if isinstance(raw.get("message"), str) and raw["message"].strip():
        return raw["message"].strip()
    messages = raw.get("errorMessages")
    if isinstance(messages, list) and messages:
        return "; ".join(str(item) for item in messages if str(item).strip())
    errors = raw.get("errors")
    if isinstance(errors, dict) and errors:
        return "; ".join("%s: %s" % (key, value) for key, value in errors.items())
    if raw.get("error") is True:
        return "parent could not be read"
    return None


def parse_parent(raw):
    """Keep the key, issue type, summary, status name, status category, and parent key."""
    if not isinstance(raw, dict):
        return None, "parent read was not an issue"
    issue = raw.get("issue") if isinstance(raw.get("issue"), dict) and "fields" not in raw else raw
    fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    issuetype = fields.get("issuetype") or fields.get("issueType") or issue.get("issuetype") or {}
    if isinstance(issuetype, str):
        type_name = issuetype
    elif isinstance(issuetype, dict):
        type_name = issuetype.get("name")
    else:
        type_name = None
    key = issue.get("key") or fields.get("key")
    if not key or not type_name:
        return None, _failure_message(issue) or _failure_message(raw) or "parent could not be read"
    status = fields.get("status") or {}
    if isinstance(status, str):
        status_name, category = status, ""
    elif isinstance(status, dict):
        status_name = status.get("name") or ""
        category_value = status.get("statusCategory") or {}
        if isinstance(category_value, str):
            category = category_value
        elif isinstance(category_value, dict):
            category = category_value.get("name") or category_value.get("key") or ""
        else:
            category = ""
    else:
        status_name, category = "", ""
    parent = fields.get("parent") or {}
    if isinstance(parent, dict):
        parent_key = parent.get("key")
    elif isinstance(parent, str):
        parent_key = parent
    else:
        parent_key = None
    return {
        "key": str(key),
        "issue_type": str(type_name),
        "summary": str(fields.get("summary") or "").strip(),
        "status": str(status_name),
        "status_category": str(category),
        "parent": parent_key,
    }, None


def store_metadata(data, kind, raw, issue_type, page=None):
    """Store one tracker read. Paged lists return the next page token, or None when the list is complete."""
    if kind in ("epic", "roadmap"):
        if page == "next" and "partial" not in data:
            raise ValueError("no first page of %s is stored; run the first page first" % kind)
        if page != "next" or "partial" not in data:
            data["partial"] = []
        data["partial"] += [i for i in _items(raw, "issues") if isinstance(i, dict) and i.get("key")]
        token = raw.get("nextPageToken") if isinstance(raw, dict) and raw.get("isLast") is not True else None
        if token:
            return token
        data["issues"] = data.pop("partial")
        return None
    if kind == "parent":
        read, error = parse_parent(raw)
        data.pop("parent_read", None)
        data.pop("parent_error", None)
        if error:
            data["parent_error"] = error
        else:
            data["parent_read"] = read
        return
    if kind == "sprint":
        data["sprints"] = [
            {"id": int(s["id"]), "name": str(s.get("name", ""))}
            for s in _items(raw, "values", "sprints")
            if isinstance(s, dict) and s.get("id") is not None and str(s.get("state", "")).casefold() == "active"
        ]
    elif kind == "issue-types":
        data["issue_types"] = sorted({i["name"] for i in _items(raw, "issueTypes", "values") if isinstance(i, dict) and i.get("name")})
    elif kind == "fields":
        if not issue_type:
            raise ValueError("--issue-type is required with --kind fields")
        fields = {}
        for item in _items(raw, "fields", "values"):
            if not isinstance(item, dict):
                continue
            fid = item.get("fieldId") or item.get("key")
            if not fid:
                continue
            allowed = [s for s in (_scalar(a) for a in item.get("allowedValues", [])) if s]
            ids = [str(a["id"]) for a in item.get("allowedValues", []) if isinstance(a, dict) and a.get("id") is not None]
            fields[fid] = {"required": bool(item.get("required")), "name": item.get("name", fid), "allowed": allowed, "allowed_ids": ids}
        data.setdefault("fields", {})[issue_type] = fields
    else:
        raise ValueError("jira has no metadata kind %r" % kind)


def _err(code, message, field=None):
    return {"code": code, "field": field, "message": message}


def validate(draft, config, metadata):
    problems = []
    operation = draft["operation"]
    if operation == "create":
        for name in ("cloud_id", "project_key", "issue_type"):
            if not draft.get(name):
                problems.append(_err("required_missing", "jira create needs %r" % name, name))
    else:
        if not draft.get("cloud_id"):
            problems.append(_err("required_missing", "jira update needs 'cloud_id'", "cloud_id"))
        if draft.get("key") and not KEY_RE.match(draft["key"]):
            problems.append(_err("bad_format", "key %r is not an issue key like PROJ-123" % draft["key"], "key"))
    if draft.get("project_key") and not PROJECT_RE.match(draft["project_key"]):
        problems.append(_err("bad_format", "project_key %r must be uppercase letters, digits, _" % draft["project_key"], "project_key"))
    if draft.get("parent") and not KEY_RE.match(draft["parent"]):
        problems.append(_err("bad_format", "parent %r is not an issue key like PROJ-123" % draft["parent"], "parent"))
    if (draft.get("issue_type") or "").casefold() in SUBTASK_TYPES and not draft.get("parent"):
        problems.append(_err("required_missing", "a sub-task needs 'parent'", "parent"))
    for label in draft.get("labels", []):
        if re.search(r"\s", label):
            problems.append(_err("bad_format", "label %r contains whitespace; Jira rejects it" % label, "labels"))
    for fid in draft.get("fields", {}):
        if fid in FIELD_TO_DRAFT:
            problems.append(_err("misplaced_field", "%r is a standard field; use the top-level draft key" % fid, fid))
    problems += _sprint_problems(draft, config, metadata)
    if not metadata:
        return problems

    types = metadata.get("issue_types")
    if types and draft.get("issue_type") and draft["issue_type"] not in types:
        problems.append(_err("unknown_issue_type", "issue type %r not in this project; available: %s" % (draft["issue_type"], ", ".join(types)), "issue_type"))
    meta_fields = (metadata.get("fields") or {}).get(draft.get("issue_type") or "")
    if meta_fields:
        for fid, info in meta_fields.items():
            if fid in SKIP_META:
                continue
            draft_key = FIELD_TO_DRAFT.get(fid)
            value = draft.get(draft_key) if draft_key else draft.get("fields", {}).get(fid)
            if operation == "create" and info["required"] and value in (None, "", [], {}):
                problems.append(_err("tracker_required", "tracker requires %r (%s) for %s" % (fid, info["name"], draft["issue_type"]), fid))
            if value not in (None, "", [], {}) and info["allowed"]:
                ids = info.get("allowed_ids", [])
                for entry in value if isinstance(value, list) else [value]:
                    by_id = isinstance(entry, dict) and entry.get("value") is None and entry.get("name") is None and entry.get("id") is not None
                    item = str(entry["id"]) if by_id else _scalar(entry)
                    if item not in (ids if by_id else info["allowed"]):
                        problems.append(_err("bad_value", "%r is not allowed for %s; allowed: %s" % (item, info["name"], ", ".join(info["allowed"])), fid))
    return problems


def _sprint_problems(draft, config, metadata):
    """Create-only sprint intent. 'current' resolves to one stored active sprint and is written into the draft."""
    intent = draft.get("sprint")
    eligible = draft.get("operation") == "create" and sprint_eligible(draft.get("issue_type"), config)
    if intent is None:
        if eligible:
            return [_err("required_missing", "%s needs a sprint: ask the user for 'current' or 'backlog'" % draft.get("issue_type"), "sprint")]
        return []
    if draft.get("operation") == "update":
        return [_err("bad_value", "sprint is set only on create", "sprint")]
    if intent not in SPRINT_INTENTS:
        return [_err("bad_value", "sprint must be 'current' or 'backlog', not %r" % intent, "sprint")]
    if intent == "backlog":
        return []
    field = sprint_config(config).get("field")
    if not field:
        return [_err("sprint_not_configured", "sprint 'current' needs a [sprint] table in the config", "sprint")]
    if metadata is None or "sprints" not in metadata:
        return [_err("sprint_unknown", "active sprints are not stored; fetch them (see needs)", "sprint")]
    matched = matching_sprints(metadata["sprints"], config)
    if not matched:
        return [_err("sprint_not_found", "no active sprint starts with %r" % sprint_config(config)["name_prefix"], "sprint")]
    if len(matched) > 1:
        return [_err("sprint_ambiguous", "more than one active sprint matches: %s" % ", ".join(s["name"] for s in matched), "sprint")]
    draft.setdefault("fields", {})[field] = {"id": matched[0]["id"], "name": matched[0]["name"]}
    return []


_TASK = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.*)$")
_BULLET = re.compile(r"^\s*[-*]\s+(.*)$")
_ORDERED = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")


def _inline(text):
    out = []
    for part in re.split(r"(`[^`]+`)", text):
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append("<code>%s</code>" % _html.escape(part[1:-1], quote=False))
            continue
        part = _html.escape(part, quote=False)
        part = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", part)
        part = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', part)
        out.append(part)
    return "".join(out)


def _list_kind(line):
    if _TASK.match(line):
        return "task"
    if _BULLET.match(line):
        return "bullet"
    if _ORDERED.match(line):
        return "ordered"
    return None


def _render_list(kind, lines):
    if kind == "task":
        items = []
        for line in lines:
            m = _TASK.match(line)
            items.append('<li data-type="task-item"><input type="checkbox"%s> %s</li>'
                         % (" checked" if m.group(1) in "xX" else "", _inline(m.group(2))))
        return '<ul data-type="task-list">%s</ul>' % "".join(items)
    pattern, tag = (_BULLET, "ul") if kind == "bullet" else (_ORDERED, "ol")
    items = "".join("<li>%s</li>" % _inline(pattern.match(line).group(1)) for line in lines)
    return '<ol start="1">%s</ol>' % items if tag == "ol" else "<ul>%s</ul>" % items


_TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _cells(line):
    """The cells of one table row. A pipe written as `\\|` stays inside its cell."""
    row = line.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", row)]


def _is_table_start(lines, i):
    return "|" in lines[i] and i + 1 < len(lines) and "|" in lines[i + 1] and bool(_TABLE_SEPARATOR.match(lines[i + 1]))


def _render_table(rows):
    head, body = _cells(rows[0]), rows[2:]
    th = "".join("<th>%s</th>" % _inline(c) for c in head)
    tr = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % _inline(c) for c in _cells(r)) for r in body)
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (th, tr)


def md_to_html(text):
    """Convert the markdown subset tickets use (headings, lists, task items, tables, fences, inline code) to Jira HTML."""
    blocks, para, lines, i = [], [], text.splitlines(), 0

    def flush():
        if para:
            blocks.append("<p>%s</p>" % "<br>".join(_inline(l.strip()) for l in para))
            para.clear()

    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            blocks.append("<pre><code>%s</code></pre>" % _html.escape("\n".join(code), quote=False))
            continue
        m = _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            blocks.append("<h%d>%s</h%d>" % (level, _inline(m.group(2)), level))
            i += 1
            continue
        if _is_table_start(lines, i):
            flush()
            rows = [line, lines[i + 1]]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(lines[i])
                i += 1
            blocks.append(_render_table(rows))
            continue
        kind = _list_kind(line)
        if kind:
            flush()
            run = []
            while i < len(lines) and _list_kind(lines[i]) == kind:
                run.append(lines[i])
                i += 1
            blocks.append(_render_list(kind, run))
            continue
        if line.strip():
            para.append(line)
        else:
            flush()
        i += 1
    flush()
    return "".join(blocks)


def _body(text):
    """Markdown would store a `- [ ]` item as literal text. Send task items as HTML so Jira makes real checkboxes."""
    if any(_TASK.match(line) for line in text.splitlines()):
        return md_to_html(text), "html"
    return text, "markdown"


def build(draft, body_path, config=None):
    cloud = draft["cloud_id"]
    if draft["operation"] == "create":
        fields = dict(draft.get("fields", {}))
        team = fields.pop(TEAM_FIELD, None)
        sprint_field = sprint_config(config or {}).get("field")
        sprint = fields.pop(sprint_field, None) if sprint_field else None
        subtask = (draft.get("issue_type") or "").casefold() in SUBTASK_TYPES
        extra = {}
        if draft.get("labels"):
            extra["labels"] = draft["labels"]
        if draft.get("priority"):
            extra["priority"] = {"name": draft["priority"]}
        if draft.get("components"):
            extra["components"] = [{"name": c} for c in draft["components"]]
        if sprint:
            extra[sprint_field] = sprint["id"]
        extra.update(fields)
        payload = {
            "cloudId": cloud, "projectKey": draft["project_key"], "issueTypeName": draft["issue_type"],
            "summary": draft["summary"], "contentFormat": "markdown",
        }
        if draft.get("description"):
            payload["description"], payload["contentFormat"] = _body(draft["description"])
        if draft.get("parent"):
            payload["parent"] = draft["parent"]
        if draft.get("assignee"):
            payload["assignee_account_id"] = draft["assignee"]
        if extra:
            payload["additional_fields"] = extra
        # Jira rejects Team on create. Sub-tasks inherit Team from their parent, so they never get it.
        follow_up = []
        if team and not subtask:
            follow_up.append({
                "operation": "jira.edit_issue",
                "payload": {"cloudId": cloud, "issueIdOrKey": "<KEY returned by create>",
                            "fields": {TEAM_FIELD: team}, "contentFormat": "markdown"},
                "note": "run right after the create, before the readback",
            })
        return {"operation": "jira.create_issue", "payload": payload, "follow_up": follow_up}
    fields, content_format = {}, "markdown"
    if "summary" in draft:
        fields["summary"] = draft["summary"]
    if "description" in draft:
        fields["description"], content_format = _body(draft["description"])
    if "labels" in draft:
        fields["labels"] = draft["labels"]
    if "priority" in draft:
        fields["priority"] = {"name": draft["priority"]}
    if "components" in draft:
        fields["components"] = [{"name": c} for c in draft["components"]]
    if "assignee" in draft:
        fields["assignee"] = {"accountId": draft["assignee"]}
    if "parent" in draft:
        fields["parent"] = {"key": draft["parent"]}
    fields.update(draft.get("fields", {}))
    return {"operation": "jira.edit_issue",
            "payload": {"cloudId": cloud, "issueIdOrKey": draft["key"], "fields": fields, "contentFormat": content_format},
            "note": "labels and components replace the whole list; description and summary replace the old value"}


def parent_read(draft, key):
    cloud = draft.get("cloud_id") or "<cloud_id>"
    return {
        "kind": "parent",
        "operation": "jira.get_issue",
        "payload": {
            "cloudId": cloud,
            "issueIdOrKey": key,
            "fields": ["summary", "issuetype", "status", "parent"],
        },
        "then": "ticketer.py metadata store --tracker jira --scope %s --kind parent --input -" % key,
    }


def readback(draft, config=None):
    key = draft.get("key") or "<KEY returned by create>"
    fields = ["summary", "description", "issuetype", "priority", "labels", "components", "parent", "assignee", TEAM_FIELD]
    sprint_field = sprint_config(config or {}).get("field")
    if sprint_field and sprint_field in draft.get("fields", {}):
        fields.append(sprint_field)
    return {"operation": "jira.get_issue",
            "payload": {"cloudId": draft["cloud_id"], "issueIdOrKey": key, "fields": fields}}


def _jql_escape(text):
    return (text or "").replace("\\", " ").replace('"', " ").strip()


def _projects_for(type_name, config):
    listed = lookup_ci(config.get("parent_project") or {}, type_name)
    if listed:
        return tuple(listed)
    return (config.get("defaults", {}).get("project_key") or "<project_key>",)


def _project_clause(projects):
    if len(projects) == 1:
        return "project = %s" % projects[0]
    return "project in (%s)" % ", ".join(projects)


def _type_clause(types):
    if len(types) == 1:
        return 'issuetype = "%s"' % types[0]
    return "issuetype in (%s)" % ", ".join('"%s"' % item for item in types)


def _match_clause(config, match):
    field = config.get("parent_match_field") or ""
    match_id = re.fullmatch(r"customfield_(\d+)", field)
    if match_id:
        return 'cf[%s] = "%s"' % (match_id.group(1), _jql_escape(match))
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_ ]*", field):
        return '"%s" = "%s"' % (field, _jql_escape(match))
    raise ValueError("parent_match_field %r cannot be used in a search" % field)


def find_parent_types(config, types, parent_keys=None):
    """Search parent issue types for every non-Done key. No text and no display cap.

    Jira Cloud rejects a parentType clause, so this query names the issue types
    themselves. parent_keys further limit that lookup. Callers page it, then
    search the child with parent in (the keys this lookup returned).
    """
    defaults = config.get("defaults") or {}
    types = list(types or [])
    parent_keys = list(parent_keys or [])
    if not types:
        raise ValueError("a parent type is required")
    for name in types:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]*", name):
            raise ValueError("issue type %r cannot be searched" % name)
    for key in parent_keys:
        if not KEY_RE.match(key):
            raise ValueError("parent %r is not an issue key like PROJ-123" % key)
    groups = []
    index = {}
    for name in types:
        projects = _projects_for(name, config)
        for project in projects:
            if not PROJECT_RE.match(project):
                raise ValueError("project %r cannot be searched" % project)
        if projects not in index:
            index[projects] = len(groups)
            groups.append((projects, []))
        groups[index[projects]][1].append(name)
    parts = ["%s AND %s" % (_project_clause(projects), _type_clause(names)) for projects, names in groups]
    head = parts[0] if len(parts) == 1 else "(" + " OR ".join("(%s)" % part for part in parts) + ")"
    jql = "%s AND statusCategory != Done" % head
    if parent_keys:
        jql += " AND parent in (%s)" % ", ".join(parent_keys)
    jql += " ORDER BY updated DESC"
    return {"operation": "jira.search_issues",
            "payload": {"cloudId": defaults.get("cloud_id", "<cloud_id>"),
                        "jql": jql, "fields": ["summary", "status", "issuetype", "parent"]}}


CANDIDATE_FIELDS = ["summary", "status", "issuetype", "parent", "project", "updated"]


def epic_search(config, kind, page_token=None):
    """One page of a parent candidate list.

    'epic': open Epics that belong to the profile team, in the Epic's configured projects.
    'roadmap': open Project and Initiative issues in their configured projects.
    """
    defaults = config.get("defaults") or {}
    if kind == "epic":
        team = (config.get("profile") or {}).get("team")
        if not team:
            raise ValueError("[profile] team is needed to list the team's epics")
        jql = ('%s AND issuetype = Epic AND statusCategory != Done AND cf[%s] = "%s" ORDER BY updated DESC'
               % (_project_clause(_projects_for("Epic", config)), TEAM_FIELD.replace("customfield_", ""), _jql_escape(team)))
    elif kind == "roadmap":
        projects = tuple(dict.fromkeys(_projects_for("Project", config) + _projects_for("Initiative", config)))
        jql = ("%s AND issuetype in (Project, Initiative) AND statusCategory != Done ORDER BY updated DESC"
               % _project_clause(projects))
    else:
        raise ValueError("no candidate list named %r; use epic or roadmap" % kind)
    payload = {"cloudId": defaults.get("cloud_id", "<cloud_id>"), "jql": jql,
               "maxResults": 100, "fields": CANDIDATE_FIELDS}
    if page_token:
        payload["nextPageToken"] = page_token
    return {"operation": "jira.search_issues", "payload": payload}


def parse_search_issue(issue):
    """A cached search row, read the same way as a parent read. Returns (read, error)."""
    return parse_parent(issue)


def find_parent(query, config, types=None, match=None, parent_keys=None):
    """Emit one Jira search. Parent keys are a `parent in (...)` clause.

    Jira Cloud's parent field accepts issue keys, not issue types, so a parent
    type is a search of that type followed by this clause.
    """
    defaults = config.get("defaults") or {}
    types = list(types or [])
    parent_keys = list(parent_keys or [])
    if not types:
        project = defaults.get("project_key", "<project_key>")
        safe = _jql_escape(query)
        jql = 'project = %s AND issuetype = Epic AND statusCategory != Done AND text ~ "%s" ORDER BY updated DESC' % (project, safe)
        return {"operation": "jira.search_issues",
                "payload": {"cloudId": defaults.get("cloud_id", "<cloud_id>"),
                            "jql": jql, "maxResults": 10, "fields": ["summary", "status"]}}
    for name in types:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]*", name):
            raise ValueError("issue type %r cannot be searched" % name)
    for key in parent_keys:
        if not KEY_RE.match(key):
            raise ValueError("parent %r is not an issue key like PROJ-123" % key)
    match_type = (config.get("parent_match_type") or "").casefold()
    narrowed = _match_clause(config, match) if match and match_type else None
    groups = []
    index = {}
    for name in types:
        projects = _projects_for(name, config)
        for project in projects:
            if not PROJECT_RE.match(project):
                raise ValueError("project %r cannot be searched" % project)
        if projects not in index:
            index[projects] = len(groups)
            groups.append((projects, []))
        groups[index[projects]][1].append(name)
    parts = []
    for projects, names in groups:
        matched = [name for name in names if narrowed and name.casefold() == match_type]
        others = [name for name in names if name not in matched]
        if matched:
            parts.append("%s AND %s AND %s" % (_project_clause(projects), _type_clause(matched), narrowed))
        if others:
            parts.append("%s AND %s" % (_project_clause(projects), _type_clause(others)))
    head = parts[0] if len(parts) == 1 else "(" + " OR ".join("(%s)" % part for part in parts) + ")"
    jql = '%s AND statusCategory != Done AND text ~ "%s"' % (head, _jql_escape(query))
    if parent_keys:
        jql += " AND parent in (%s)" % ", ".join(parent_keys)
    jql += " ORDER BY updated DESC"
    return {"operation": "jira.search_issues",
            "payload": {"cloudId": defaults.get("cloud_id", "<cloud_id>"),
                        "jql": jql, "maxResults": 10, "searchResultMode": "all",
                        "fields": ["summary", "status", "issuetype", "parent"]}}


def _names(items):
    return sorted(i.get("name") if isinstance(i, dict) else str(i) for i in items or [])


def diff(draft, result, config=None):
    fields = result.get("fields", result) if isinstance(result, dict) else {}
    key = result.get("key") if isinstance(result, dict) else None
    mismatches, unverifiable = [], []
    sprint_field = sprint_config(config or {}).get("field")
    checked = {TEAM_FIELD, sprint_field}

    def check(name, expected, got):
        if expected != got:
            mismatches.append({"field": name, "expected": expected, "actual": got})

    if draft["operation"] == "create" and draft.get("fields", {}).get(TEAM_FIELD) and \
            (draft.get("issue_type") or "").casefold() not in SUBTASK_TYPES:
        expected = draft["fields"][TEAM_FIELD]
        got = fields.get(TEAM_FIELD)
        check("team", expected.get("id") if isinstance(expected, dict) else expected,
              got.get("id") if isinstance(got, dict) else got)
    if sprint_field and isinstance(draft.get("fields", {}).get(sprint_field), dict):
        got = [s.get("id") for s in (fields.get(sprint_field) or []) if isinstance(s, dict)]
        check("sprint", [draft["fields"][sprint_field]["id"]], got)
    if "summary" in draft:
        check("summary", draft["summary"], (fields.get("summary") or "").strip())
    if "issue_type" in draft and draft["operation"] == "create":
        issuetype = fields.get("issuetype") or {}
        check("issue_type", draft["issue_type"], issuetype.get("name") if isinstance(issuetype, dict) else issuetype)
    if "labels" in draft:
        check("labels", sorted(draft["labels"]), sorted(fields.get("labels") or []))
    if "components" in draft:
        check("components", sorted(draft["components"]), _names(fields.get("components")))
    if "priority" in draft:
        priority = fields.get("priority") or {}
        check("priority", draft["priority"], priority.get("name") if isinstance(priority, dict) else priority)
    if "parent" in draft:
        parent = fields.get("parent") or {}
        check("parent", draft["parent"], parent.get("key") if isinstance(parent, dict) else parent)
    if "assignee" in draft:
        assignee = fields.get("assignee") or {}
        check("assignee", draft["assignee"], assignee.get("accountId") if isinstance(assignee, dict) else assignee)
    if draft.get("description"):
        if not fields.get("description"):
            mismatches.append({"field": "description", "expected": "non-empty", "actual": fields.get("description")})
        else:
            unverifiable.append("description content (Jira re-renders markdown; only non-empty was checked)")
    for fid in draft.get("fields", {}):
        if fid not in checked:
            unverifiable.append("%s (custom field shapes vary; compare by eye)" % fid)
    if key and draft["operation"] == "update" and draft.get("key") and key != draft["key"]:
        mismatches.append({"field": "key", "expected": draft["key"], "actual": key})
    return mismatches, unverifiable, key or draft.get("key")
