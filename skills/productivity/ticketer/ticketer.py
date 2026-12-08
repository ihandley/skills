#!/usr/bin/env python3
"""ticketer: deterministic ticket drafting, validation, and confirm gate.

Python never talks to a tracker. It validates a draft against team config and
tracker metadata, then emits a platform-neutral operation descriptor that the
agent executes with whatever tool it has. Every command prints one JSON object.
"""

from __future__ import annotations

import sys

# This guard must stay valid on old interpreters, so it runs before any 3.11+ import.
if sys.version_info < (3, 11):
    sys.stderr.write(
        "ticketer needs Python 3.11 or newer; found %s at %s.\n"
        "Run it under a newer interpreter, for example:\n"
        "  mise exec python@latest -- python3 %s ...\n"
        "  uv run --python 3.11 %s ...\n"
        % (sys.version.split()[0], sys.executable, sys.argv[0], sys.argv[0])
    )
    raise SystemExit(3)

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from adapters import ADAPTERS, get_adapter  # noqa: E402
from lookup import lookup_ci  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent
PLACEHOLDER = "REPLACE_ME"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
ID_RE = re.compile(r"^[0-9a-f]{12}$")
REMOTE_RE = re.compile(r"[:/]([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
OWNER_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
MAPPINGS_FILE = "mappings.toml"
MAPPING_KEYS = {"path", "remote", "provider", "overrides"}

EXIT_REFUSED = 2
EXIT_CONFIG = 4
EXIT_STATE = 5

CONFIG_KEYS = {
    "tracker",
    "required",
    "required_by_type",
    "required_for",
    "forbid_empty",
    "normalize_labels",
    "ai_disclosure",
    "enforce_templates",
    "template_dir",
    "require_metadata",
    "metadata_max_age_hours",
    "draft_max_age_hours",
    "defaults",
    "extra",
    "parent_ladder",
    "parent_allow",
    "parent_project",
    "parent_match_field",
    "parent_match_type",
    "profile",
    "sprint",
    "summary",
    "epics",
}
SPRINT_KEYS = {"board_id", "name_prefix", "field", "issue_types"}
SUMMARY_KEYS = {"pattern", "max_length", "guide", "exempt_types"}
EPICS_DEFAULTS = {"cache_hours": 4, "roadmap_cache_hours": 24}
EPICS_KEYS = set(EPICS_DEFAULTS)
CREATE, UPDATE = "create", "update"


class Fail(Exception):
    def __init__(self, code, message, errors=None, **extra):
        super().__init__(message)
        self.code, self.message, self.errors, self.extra = code, message, errors or [], extra


def err(code, message, field=None):
    return {"code": code, "field": field, "message": message}


def emit(obj):
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def is_empty(value):
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict, tuple, set)):
        return len(value) == 0
    return False


def cache_dir():
    if os.environ.get("TICKETER_CACHE"):
        return Path(os.environ["TICKETER_CACHE"])
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "ticketer"


def config_home():
    return Path(os.environ.get("TICKETER_HOME") or Path.home() / ".config" / "ticketer")


def read_json_input(source):
    text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Fail(EXIT_STATE, "input is not valid JSON: %s" % exc)


# ---------------------------------------------------------------- config

def resolve(args):
    """Locate team slug and config file. Pure filesystem lookup, no guessing."""
    cwd = Path(getattr(args, "cwd", None) or os.getcwd()).resolve()
    home = config_home()
    searched = []

    def walk_up(rel):
        for directory in [cwd, *cwd.parents]:
            candidate = directory / ".ticketer" / rel
            searched.append(str(candidate))
            if candidate.is_file():
                return candidate
        return None

    team = team_source = mapping = None
    overrides = {}
    if getattr(args, "team", None):
        team, team_source = args.team, "--team"
    else:
        pointer = walk_up("team")
        if pointer:
            team, team_source = pointer.read_text(encoding="utf-8").strip(), str(pointer)
        else:
            searched.append(str(home / MAPPINGS_FILE))
            mapping = match_mapping(load_mappings(home), cwd)
            if mapping:
                team, team_source = mapping["provider"], str(home / MAPPINGS_FILE)
                overrides = mapping.get("overrides", {})
    if team is not None and not SLUG_RE.match(team):
        raise Fail(EXIT_CONFIG, "team slug %r is invalid (lowercase letters, digits, - and _ only)" % team)

    config_path = None
    if getattr(args, "config", None):
        config_path = Path(args.config).expanduser().resolve()
        searched.append(str(config_path))
    elif team:
        config_path = walk_up("%s.toml" % team)
        if config_path is None:
            fallback = home / ("%s.toml" % team)
            searched.append(str(fallback))
            config_path = fallback if fallback.is_file() else None
    return {
        "python": sys.version.split()[0],
        "team": team,
        "team_source": team_source,
        "config_path": str(config_path) if config_path else None,
        "config_exists": bool(config_path and config_path.is_file()),
        "cwd": str(cwd),
        "mapping": mapping["_label"] if mapping else None,
        "overrides": overrides,
        "providers": list_providers(home),
        "searched": searched,
        "cache_dir": str(cache_dir()),
    }


def require_config(args):
    info = resolve(args)
    if not info["config_exists"]:
        raise Fail(
            EXIT_CONFIG,
            "no config found for this directory. Writes fail closed without one, and there is no default. "
            "Ask the user which provider config to use (existing: %s), or whether to create one with: "
            "ticketer.py init --provider <name> --tracker <jira|github>. Then save the choice with: "
            "ticketer.py map add --path <dir> --provider <name>" % (", ".join(info["providers"]) or "none"),
            searched=info["searched"],
            providers=info["providers"],
        )
    return info


def list_providers(home):
    if not home.is_dir():
        return []
    return sorted(p.stem for p in home.glob("*.toml") if p.name != MAPPINGS_FILE and SLUG_RE.match(p.stem))


def norm_path(value):
    return Path(value).expanduser().resolve()


def git_remote(cwd):
    try:
        proc = subprocess.run(["git", "-C", str(cwd), "remote", "get-url", "origin"],
                              capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = REMOTE_RE.search(proc.stdout.strip()) if proc.returncode == 0 else None
    return "%s/%s" % match.groups() if match else None


def load_mappings(home):
    path = home / MAPPINGS_FILE
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise Fail(EXIT_CONFIG, "cannot read %s: %s" % (path, exc))
    problems = []
    unknown = sorted(set(data) - {"mapping"})
    if unknown:
        problems.append(err("unknown_mapping_key", "unknown top-level keys: %s" % ", ".join(unknown)))
    entries = data.get("mapping", [])
    for index, entry in enumerate(entries):
        where = "mapping #%d" % (index + 1)
        extra = sorted(set(entry) - MAPPING_KEYS)
        if extra:
            problems.append(err("unknown_mapping_key", "%s: unknown keys: %s" % (where, ", ".join(extra))))
        if not (isinstance(entry.get("provider"), str) and SLUG_RE.match(entry["provider"])):
            problems.append(err("bad_provider", "%s: provider must be a config name like jira or github" % where))
        for key in ("path", "remote"):
            if key in entry and not (isinstance(entry[key], str) and entry[key].strip()):
                problems.append(err("bad_type", "%s: %s must be a non-empty string" % (where, key)))
        if "path" not in entry and "remote" not in entry:
            problems.append(err("empty_mapping", "%s: needs a path, a remote, or both" % where))
        if "remote" in entry and isinstance(entry["remote"], str) and not OWNER_REPO_RE.match(entry["remote"]):
            problems.append(err("bad_remote", "%s: remote must look like owner/repo" % where))
        overrides = entry.get("overrides", {})
        if not isinstance(overrides, dict):
            problems.append(err("bad_type", "%s: overrides must be a table" % where))
        elif set(overrides) - (CONFIG_KEYS - {"tracker"}):
            bad = sorted(set(overrides) - (CONFIG_KEYS - {"tracker"}))
            problems.append(err("bad_override", "%s: cannot override %s" % (where, ", ".join(bad))))
    if problems:
        raise Fail(EXIT_CONFIG, "%s is invalid" % path, problems)
    return entries


def match_mapping(entries, cwd):
    """Longest path prefix wins. A remote-only entry matches only when no path entry does."""
    remote = git_remote(cwd) if any("remote" in e for e in entries) else None
    best, best_len = None, -1
    for entry in entries:
        length = 0
        if "path" in entry:
            root = norm_path(entry["path"])
            if not cwd.is_relative_to(root):
                continue
            length = len(root.parts)
        if "remote" in entry and (remote is None or entry["remote"].lower() != remote.lower()):
            continue
        if length > best_len:
            label = ", ".join("%s %s" % (k, entry[k]) for k in ("path", "remote") if k in entry)
            best, best_len = {**entry, "_label": label}, length
    return best


def _string_list_table(value):
    """A table of names to non-empty lists of non-empty strings. An empty table is valid."""
    if not isinstance(value, dict):
        return False
    for item in value.values():
        if not (isinstance(item, list) and item and all(isinstance(n, str) and n.strip() for n in item)):
            return False
    return True


def check_parent_config(data, problems):
    """Accept a parent ladder, or reject an empty one. Other parent tables are optional."""
    if "parent_ladder" in data:
        ladder = data["parent_ladder"]
        if not isinstance(ladder, dict) or not ladder or not _string_list_table(ladder):
            problems.append(err(
                "bad_type",
                "parent_ladder must be a non-empty table of issue type to a non-empty list of issue types",
                "parent_ladder",
            ))
    for key in ("parent_allow", "parent_project", "required_for"):
        if key not in data:
            continue
        if not _string_list_table(data[key]):
            problems.append(err(
                "bad_type",
                "%s must be a table of issue type to a non-empty list of strings" % key,
                key,
            ))
    for key in ("parent_match_field", "parent_match_type"):
        if key in data and not (isinstance(data[key], str) and data[key].strip()):
            problems.append(err("bad_type", "%s must be a non-empty string" % key, key))
    if ("parent_match_field" in data) != ("parent_match_type" in data):
        missing = "parent_match_type" if "parent_match_field" in data else "parent_match_field"
        problems.append(err("bad_type", "%s is required when the other parent match key is set" % missing, missing))


def check_profile_sprint_summary(data, adapter, problems):
    """Shape checks for the Jira-only tables. A table that is absent is fine."""
    if "profile" in data:
        profile = data["profile"]
        if not isinstance(profile, dict):
            problems.append(err("bad_type", "[profile] must be a table", "profile"))
        else:
            for name, value in profile.items():
                if name not in getattr(adapter, "PROFILE_FIELDS", {}):
                    problems.append(err("bad_profile_key", "[profile] key %r is not known for this tracker" % name, name))
                elif not (isinstance(value, str) and value.strip()):
                    problems.append(err("bad_type", "[profile] %s must be a non-empty string" % name, name))
    if "sprint" in data:
        sprint = data["sprint"]
        if not isinstance(sprint, dict):
            problems.append(err("bad_type", "[sprint] must be a table", "sprint"))
        else:
            for name in sorted(set(sprint) - SPRINT_KEYS):
                problems.append(err("unknown_config_key", "[sprint] has unknown key %r" % name, name))
            board = sprint.get("board_id")
            if not (isinstance(board, int) and not isinstance(board, bool) and board > 0):
                problems.append(err("bad_type", "[sprint] board_id must be a positive integer", "board_id"))
            if not (isinstance(sprint.get("name_prefix"), str) and sprint.get("name_prefix")):
                problems.append(err("bad_type", "[sprint] name_prefix must be a non-empty string", "name_prefix"))
            if not (isinstance(sprint.get("field"), str) and re.fullmatch(r"customfield_[0-9]+", sprint.get("field", ""))):
                problems.append(err("bad_type", "[sprint] field must look like customfield_NNNNN", "field"))
            if not _string_list(sprint.get("issue_types", [])):
                problems.append(err("bad_type", "[sprint] issue_types must be a list of strings", "issue_types"))
    if "summary" in data:
        summary = data["summary"]
        if not isinstance(summary, dict):
            problems.append(err("bad_type", "[summary] must be a table", "summary"))
        else:
            for name in sorted(set(summary) - SUMMARY_KEYS):
                problems.append(err("unknown_config_key", "[summary] has unknown key %r" % name, name))
            if "pattern" in summary:
                try:
                    re.compile(summary["pattern"])
                except (TypeError, re.error) as exc:
                    problems.append(err("bad_type", "[summary] pattern is not a valid regex: %s" % exc, "pattern"))
            if "max_length" in summary and not (isinstance(summary["max_length"], int)
                                                and not isinstance(summary["max_length"], bool) and summary["max_length"] > 0):
                problems.append(err("bad_type", "[summary] max_length must be a positive integer", "max_length"))
            if "guide" in summary and not isinstance(summary["guide"], str):
                problems.append(err("bad_type", "[summary] guide must be a string", "guide"))
            if "exempt_types" in summary and not _string_list(summary["exempt_types"]):
                problems.append(err("bad_type", "[summary] exempt_types must be a list of strings", "exempt_types"))


    if "epics" in data:
        epics = data["epics"]
        if not isinstance(epics, dict):
            problems.append(err("bad_type", "[epics] must be a table", "epics"))
        else:
            for name in sorted(set(epics) - EPICS_KEYS):
                problems.append(err("unknown_config_key", "[epics] has unknown key %r" % name, name))
            for name in sorted(set(epics) & EPICS_KEYS):
                value = epics[name]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                    problems.append(err("bad_type", "[epics] %s must be a positive number of hours" % name, name))


def _string_list(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def deep_merge_config(data, overrides):
    for key, value in overrides.items():
        if key in ("defaults", "extra") and isinstance(value, dict):
            data[key] = {**data.get(key, {}), **value}
        else:
            data[key] = value


def load_config(path, overrides=None):
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise Fail(EXIT_CONFIG, "cannot read config %s: %s" % (path, exc))
    deep_merge_config(data, overrides or {})
    problems = []
    unknown = sorted(set(data) - CONFIG_KEYS)
    if unknown:
        problems.append(err("unknown_config_key", "unknown top-level keys: %s" % ", ".join(unknown)))
    tracker = data.get("tracker")
    if tracker not in ADAPTERS:
        problems.append(err("bad_tracker", "tracker must be one of: %s" % ", ".join(sorted(ADAPTERS)), "tracker"))
    for key in ("required", "forbid_empty"):
        value = data.get(key, [])
        if not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            problems.append(err("bad_type", "%s must be a list of strings" % key, key))
    by_type = data.get("required_by_type", {})
    if not (isinstance(by_type, dict) and all(
            isinstance(v, list) and all(isinstance(n, str) for n in v) for v in by_type.values())):
        problems.append(err("bad_type", "required_by_type must be a table of issue type to a list of strings", "required_by_type"))
    check_parent_config(data, problems)
    if tracker in ADAPTERS:
        check_profile_sprint_summary(data, get_adapter(tracker), problems)
    for key in ("normalize_labels", "enforce_templates", "require_metadata"):
        if key in data and not isinstance(data[key], bool):
            problems.append(err("bad_type", "%s must be true or false" % key, key))
    for key in ("metadata_max_age_hours", "draft_max_age_hours"):
        if key in data and (isinstance(data[key], bool) or not isinstance(data[key], (int, float)) or data[key] <= 0):
            problems.append(err("bad_type", "%s must be a positive number" % key, key))
    for key in ("ai_disclosure", "template_dir"):
        if key in data and not isinstance(data[key], str):
            problems.append(err("bad_type", "%s must be a string" % key, key))
    for table in ("defaults", "extra"):
        if table in data and not isinstance(data[table], dict):
            problems.append(err("bad_type", "[%s] must be a table" % table, table))
    if tracker in ADAPTERS and all(isinstance(data.get(t, {}), dict) for t in ("defaults", "extra", "profile")):
        adapter = get_adapter(tracker)
        for key in data.get("defaults", {}):
            if key not in adapter.DRAFT_KEYS or key in ("operation", "key"):
                problems.append(err("bad_default", "[defaults] key %r is not valid for %s" % (key, tracker), key))
        if data.get("extra") and not adapter.SUPPORTS_EXTRA:
            problems.append(err("bad_extra", "[extra] is not supported for %s" % tracker, "extra"))
        rejected = sorted(k for k in getattr(adapter, "REJECTED_CONFIG_KEYS", ()) if k in data)
        if rejected:
            problems.append(err(
                "unsupported_config",
                "%s config cannot contain %s" % (tracker, ", ".join(rejected)),
            ))
        for table in ("defaults", "extra", "profile"):
            for key, value in data.get(table, {}).items():
                if value == PLACEHOLDER:
                    problems.append(err("placeholder", "%s.%s is still %s; set a real value" % (table, key, PLACEHOLDER), key))
    if problems:
        raise Fail(EXIT_CONFIG, "config %s is invalid" % path, problems)
    data.setdefault("required", ["summary"])
    data.setdefault("required_by_type", {})
    data.setdefault("required_for", {})
    data.setdefault("parent_ladder", {})
    data.setdefault("parent_allow", {})
    data.setdefault("parent_project", {})
    data.setdefault("forbid_empty", [])
    data.setdefault("enforce_templates", True)
    data.setdefault("require_metadata", False)
    data.setdefault("metadata_max_age_hours", 24)
    data.setdefault("draft_max_age_hours", 4)
    data.setdefault("defaults", {})
    data.setdefault("extra", {})
    data.setdefault("profile", {})
    data.setdefault("sprint", {})
    data.setdefault("summary", {})
    data.setdefault("epics", {})
    data["_path"] = str(path)
    data["_overrides"] = overrides or {}
    data["_sha"] = hashlib.sha256(path.read_bytes() + canonical(overrides or {}).encode()).hexdigest()
    return data


# ---------------------------------------------------------------- templates

def sections(text):
    out, current = {}, None
    for line in text.splitlines():
        match = re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            current = match.group(1).strip().casefold()
            out[current] = []
        elif current is not None:
            out[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in out.items()}


def find_template(issue_type, config):
    if not issue_type:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", issue_type.casefold()).strip("-")
    dirs = []
    if config.get("template_dir"):
        dirs.append(Path(config["_path"]).parent / config["template_dir"])
    dirs.append(SKILL_DIR / "templates")
    for directory in dirs:
        candidate = directory / ("%s.md" % slug)
        if candidate.is_file():
            return candidate
    return None


AC_NUMBER_RE = re.compile(r"^\s*(?:[-*]\s+(?:\[[ xX]\]\s+)?)?AC([1-9][0-9]*):\s+\S")


def _norm_line(line):
    text = re.sub(r"^[-*]\s*(\[[ xX]\]\s*)?", "", line.strip()).strip()
    return re.sub(r"^AC[1-9][0-9]*:\s*", "", text).strip().casefold()


def check_description(draft, config):
    problems = []
    description = draft.get("description") or ""
    template = find_template(draft.get("issue_type"), config)
    parsed = sections(description)
    if template and config["enforce_templates"]:
        for heading in sections(template.read_text(encoding="utf-8")):
            if not parsed.get(heading):
                problems.append(err("empty_section", "description needs a non-empty '## %s' section (template %s)" % (heading, template.name), "description"))
    ac_key = next((k for k in parsed if k.startswith("acceptance criteria")), None)
    if ac_key and config["tracker"] == "jira":
        for line in parsed[ac_key].splitlines():
            if line.strip() and not re.match(r"^\s*[-*]\s+\[[ xX]\]\s+\S", line):
                problems.append(err("ac_not_checkbox", "acceptance criteria must be checkbox items ('- [ ] ...'): %r" % line.strip()[:60], "description"))
    if ac_key:
        numbers, unnumbered = [], False
        for line in parsed[ac_key].splitlines():
            if not line.strip():
                continue
            match = AC_NUMBER_RE.match(line)
            if match:
                numbers.append(int(match.group(1)))
            else:
                unnumbered = True
                problems.append(err("ac_not_numbered", "acceptance criteria must start with AC<n>: (e.g. '- [ ] AC1: ...'): %r" % line.strip()[:60], "description"))
        if not unnumbered and numbers != list(range(1, len(numbers) + 1)):
            problems.append(err("ac_out_of_sequence", "acceptance criteria must run AC1, AC2, ... with no gaps or repeats; found %s" % ", ".join("AC%d" % n for n in numbers), "description"))
    if ac_key:
        ac_lines = {_norm_line(l) for l in parsed[ac_key].splitlines() if len(_norm_line(l)) >= 20}
        for name, body in parsed.items():
            if name == ac_key:
                continue
            for line in body.splitlines():
                if _norm_line(line) in ac_lines:
                    problems.append(err("duplicate_content", "line repeated in '%s' and acceptance criteria: %r" % (name, line.strip()[:60]), "description"))
    return problems


# ---------------------------------------------------------------- drafts

def normalize_label(label):
    return re.sub(r"-{2,}", "-", re.sub(r"[\s_]+", "-", label.strip().casefold()))


def build_draft(raw, adapter, config):
    if not isinstance(raw, dict):
        raise Fail(EXIT_REFUSED, "draft input must be a JSON object")
    unknown = sorted(set(raw) - adapter.DRAFT_KEYS)
    if unknown:
        raise Fail(EXIT_REFUSED, "unknown draft keys for %s: %s" % (adapter.NAME, ", ".join(unknown)))
    problems = []
    for key, value in raw.items():
        kind = adapter.FIELDS.get(key)
        if value is None:
            continue  # null means "not given"
        if kind == "str" and not isinstance(value, str):
            problems.append(err("bad_type", "%s must be a string" % key, key))
        if kind == "list" and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            problems.append(err("bad_type", "%s must be a list of strings" % key, key))
        if kind == "object" and not isinstance(value, dict):
            problems.append(err("bad_type", "fields must be an object", key))
    if problems:
        raise Fail(EXIT_REFUSED, "draft has wrong types", problems)

    operation = raw.get("operation", CREATE)
    if operation not in (CREATE, UPDATE):
        raise Fail(EXIT_REFUSED, "operation must be 'create' or 'update'")
    defaults = config["defaults"]
    draft = {}
    if operation == CREATE:
        for key, value in defaults.items():
            draft[key] = list(value) if isinstance(value, list) else value
        for key, value in raw.items():
            if key in adapter.MERGE_LIST_KEYS and key in draft:
                draft[key] = list(dict.fromkeys(list(draft[key]) + list(value)))
            else:
                draft[key] = value
        fields = {**adapter.profile_fields(config), **config["extra"], **raw.get("fields", {})}
        if fields:
            draft["fields"] = fields
    else:
        for key in adapter.IDENT_KEYS:
            if key in defaults:
                draft[key] = defaults[key]
        draft.update(raw)
    draft["operation"] = operation

    notes = []
    for key in list(draft):
        if isinstance(draft[key], str):
            draft[key] = draft[key].replace("\r\n", "\n").strip()
    if config.get("normalize_labels", adapter.NORMALIZE_LABELS) and draft.get("labels"):
        fixed = list(dict.fromkeys(normalize_label(l) for l in draft["labels"] if l.strip()))
        if fixed != draft["labels"]:
            notes.append("labels normalized: %s -> %s" % (draft["labels"], fixed))
        draft["labels"] = fixed
    disclosure = config.get("ai_disclosure", "").strip()
    if operation == CREATE and disclosure and draft.get("description") and not draft["description"].startswith(disclosure):
        draft["description"] = disclosure + "\n\n" + draft["description"]
    return {k: v for k, v in draft.items() if v is not None}, notes


def parent_ladder_problems(draft, config, adapter):
    """A type on the parent ladder needs a parent that has been read. Types off the ladder are unchanged."""
    ladder = config.get("parent_ladder") or {}
    if not ladder or (draft["operation"] == UPDATE and "parent" not in draft):
        return [], [], None
    if draft["operation"] == UPDATE and "parent" in draft and not (draft.get("issue_type") or "").strip():
        return [err("required_missing", "setting a parent needs the issue type", "issue_type")], [], None
    allowed = lookup_ci(ladder, draft.get("issue_type") or "")
    waiver = draft.get("parent_waiver")
    if allowed is None:
        if waiver:
            return [err("bad_value", "parent_waiver applies only to a type on the parent ladder", "parent_waiver")], [], None
        return [], [], None
    parent = draft.get("parent")
    if waiver and parent:
        return [err("bad_value", "give a parent or a parent_waiver, not both", "parent_waiver")], [], None
    if not parent:
        if waiver:
            return [], [], None
        label = draft.get("issue_type") or "ticket"
        return [err("required_missing", "%s needs a parent. If there is no epic yet, give a parent_waiver saying why" % label, "parent")], [], None
    key_re = getattr(adapter, "KEY_RE", None)
    if key_re and not key_re.match(parent):
        return [], [], None
    record = load_parent_record(adapter.NAME, parent, config)
    if record is None:
        need = adapter.parent_read(draft, parent) if hasattr(adapter, "parent_read") else None
        return [err("parent_unread", "parent %s has not been read" % parent, "parent")], ([need] if need else []), None
    if record.get("error"):
        return [err("parent_unreadable", "parent %s could not be read: %s" % (parent, record["error"]), "parent")], [], None
    allowed_types = {str(item).casefold() for item in allowed}
    if str(record.get("issue_type", "")).casefold() not in allowed_types:
        return [err(
            "bad_parent",
            "parent %s is a %s; %s allows %s" % (parent, record.get("issue_type"), draft.get("issue_type"), ", ".join(allowed)),
            "parent",
        )], [], record
    allow = lookup_ci(config.get("parent_allow") or {}, record.get("issue_type"))
    if allow is not None and parent not in allow and str(record.get("key")) not in allow:
        return [err(
            "parent_not_allowed",
            "parent %s is not on the parent allow-list for %s" % (parent, record.get("issue_type")),
            "parent",
        )], [], record
    return [], [], record


def required_names(issue_type_name, config):
    """Fields a create must carry: the base list or the type's required_for list, plus required_by_type."""
    replacement = lookup_ci(config.get("required_for") or {}, issue_type_name)
    if replacement is None:
        required = list(config["required"])
    else:
        required = list(replacement)
    if not any(str(name).casefold() == "summary" for name in required):
        required = ["summary"] + required
    issue_type = (issue_type_name or "").casefold()
    extra_required = [n for t, names in config["required_by_type"].items() if t.casefold() == issue_type for n in names]
    return list(dict.fromkeys(required + extra_required))


def check_summary(draft, config):
    """Title rules from [summary]. Exempt types skip the pattern and length checks."""
    rules = config.get("summary") or {}
    if "summary" not in draft or not rules:
        return []
    summary = draft["summary"]
    exempt = {str(t).casefold() for t in rules.get("exempt_types", [])}
    if (draft.get("issue_type") or "").casefold() in exempt:
        return []
    problems = []
    pattern = rules.get("pattern")
    if pattern and not re.fullmatch(pattern, summary):
        message = "summary %r does not match the title format. %s" % (summary, rules.get("guide", ""))
        problems.append(err("summary_format", message.rstrip(), "summary"))
    limit = rules.get("max_length")
    if limit and len(summary) > limit:
        problems.append(err("summary_too_long", "summary is %d characters; the limit is %d" % (len(summary), limit), "summary"))
    return problems


def validate_draft(draft, config, adapter, metadata):
    problems, warnings, needs = [], [], []
    operation = draft["operation"]
    if operation == CREATE:
        issue_type_name = draft.get("issue_type") or ""
        for name in required_names(issue_type_name, config):
            value = draft.get("fields", {}).get(name) if name.startswith("customfield_") else draft.get(name)
            if is_empty(value):
                problems.append(err("required_missing", "required field %r is missing or empty" % name, name))
        problems += check_description(draft, config)
    else:
        if is_empty(draft.get("key")):
            problems.append(err("required_missing", "update needs 'key'", "key"))
        changes = set(draft) - {"operation", "key"} - set(adapter.IDENT_KEYS)
        if not changes:
            problems.append(err("no_changes", "update changes nothing", None))
        if "parent_waiver" in draft:
            problems.append(err("bad_value", "parent_waiver is set only on create", "parent_waiver"))
    for name in config["forbid_empty"]:
        value = draft.get("fields", {}).get(name) if name.startswith("customfield_") else draft.get(name)
        if (operation == CREATE or name in draft) and is_empty(value):
            problems.append(err("forbidden_empty", "%r may not be empty" % name, name))
    problems += check_summary(draft, config)
    stale_or_missing = metadata is None or "issue_types" not in metadata
    needs = adapter.metadata_needs(draft, adapter.scope(draft), metadata, config)
    if stale_or_missing:
        if config["require_metadata"]:
            problems.append(err("metadata_missing", "tracker metadata is missing or stale; fetch it and run 'metadata store' (see needs)", None))
        else:
            warnings.append("tracker metadata not checked (none cached)")
    if operation == CREATE:
        projects = lookup_ci(config.get("parent_project") or {}, draft.get("issue_type") or "")
        if projects and draft.get("project_key") not in projects:
            problems.append(err(
                "bad_value",
                "project_key %r is not configured for %s; configured: %s" % (
                    draft.get("project_key"), draft.get("issue_type"), ", ".join(projects)),
                "project_key",
            ))
    problems += adapter.validate(draft, config, metadata)
    ladder_problems, ladder_needs, parent_read = parent_ladder_problems(draft, config, adapter)
    problems += ladder_problems
    needs = list(needs) + ladder_needs
    return problems, warnings, needs, parent_read


def render(draft, draft_id, adapter, parent_read=None):
    lines = ["TICKET DRAFT %s  (%s on %s)" % (draft_id, draft["operation"], adapter.NAME)]
    for key in adapter.DISPLAY_ORDER:
        if key in draft:
            value = draft[key]
            if key == "parent" and parent_read and not parent_read.get("error"):
                lines.append("parent: %s | %s | %s | %s" % (
                    parent_read["key"], parent_read["issue_type"], parent_read["summary"], parent_read["status"]))
            else:
                lines.append("%s: %s" % (key, ", ".join(value) if isinstance(value, list) else value))
    if "parent" not in draft and "parent_waiver" in draft:
        lines.append("parent: none (waiver: %s)" % draft["parent_waiver"])
    for key, value in sorted(draft.get("fields", {}).items()):
        lines.append("%s: %s" % (key, json.dumps(value, ensure_ascii=False)))
    if draft.get("description"):
        lines += ["", "description:", draft["description"]]
    return "\n".join(lines)


def draft_path(draft_id):
    if not ID_RE.match(draft_id or ""):
        raise Fail(EXIT_STATE, "draft id %r is malformed" % draft_id)
    return cache_dir() / "drafts" / ("%s.json" % draft_id)


def load_record(draft_id):
    path = draft_path(draft_id)
    if not path.is_file():
        raise Fail(EXIT_STATE, "no draft %s. Run 'draft' first." % draft_id)
    return json.loads(path.read_text(encoding="utf-8"))


def save_record(record):
    path = draft_path(record["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- metadata

def metadata_path(tracker, scope):
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "__", scope or "none")
    return cache_dir() / "metadata" / ("%s-%s.json" % (tracker, safe))


KIND_SUFFIX = {"sprint": "--sprints", "epic": "--epics", "roadmap": "--roadmap"}


def scope_for_kind(scope, kind):
    """Sprints and parent candidate lists each get their own cache file, so storing one never refreshes another."""
    return scope + KIND_SUFFIX[kind] if kind in KIND_SUFFIX else scope


def epics_config(config):
    return {**EPICS_DEFAULTS, **(config.get("epics") or {})}


def load_kind(tracker, scope, kind, max_age_hours):
    """A fresh per-kind cache file that has a complete list, or None."""
    path = metadata_path(tracker, scope_for_kind(scope, kind))
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if "issues" not in data:
        return None
    age_hours = (time.time() - data.get("fetched_at", 0)) / 3600
    return data if age_hours <= max_age_hours else None


def candidate_cache(tracker, config, kind):
    """The cached candidate list for a kind, using that kind's age limit."""
    scope = (config.get("defaults") or {}).get("project_key") or ""
    ttl = epics_config(config)["cache_hours" if kind == "epic" else "roadmap_cache_hours"]
    data = load_kind(tracker, scope, kind, ttl)
    if data is not None and kind == "epic" and data.get("team") != (config.get("profile") or {}).get("team"):
        return None
    return data


def load_metadata(tracker, scope, config):
    path = metadata_path(tracker, scope)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    age_hours = (time.time() - data.get("fetched_at", 0)) / 3600
    return data if age_hours <= config["metadata_max_age_hours"] else None


def load_all_metadata(tracker, scope, config):
    """Project metadata merged with the fresh sprint list, or None when neither is fresh.

    Callers check for the keys they need (issue_types, fields, sprints), not for None alone.
    """
    base = load_metadata(tracker, scope, config)
    sprints = load_metadata(tracker, scope_for_kind(scope, "sprint"), config)
    if base is None and sprints is None:
        return None
    merged = dict(base or {})
    if sprints is not None and "sprints" in sprints:
        merged["sprints"] = sprints["sprints"]
    return merged


def load_parent_record(tracker, key, config):
    """A parent read from its own cache, or from a cached candidate list. None means it still has to be read."""
    data = load_metadata(tracker, key, config)
    if data and data.get("parent_error"):
        return {"error": data["parent_error"]}
    if data and data.get("parent_read"):
        return data["parent_read"]
    adapter = get_adapter(tracker)
    if not hasattr(adapter, "parse_search_issue"):
        return None
    for kind in ("epic", "roadmap"):
        cache = candidate_cache(tracker, config, kind)
        for issue in (cache or {}).get("issues", []):
            if isinstance(issue, dict) and issue.get("key") == key:
                read, error = adapter.parse_search_issue(issue)
                return {"error": error} if error else read
    return None


# ---------------------------------------------------------------- commands

def cmd_locate(args):
    info = resolve(args)
    info["ok"] = True
    return info, 0


def cmd_init(args):
    adapter = get_adapter(args.tracker)
    provider = args.provider or args.tracker
    if not SLUG_RE.match(provider):
        raise Fail(EXIT_CONFIG, "provider name must match %s" % SLUG_RE.pattern)
    repo_scope = args.scope == "repo"
    base = (Path(os.getcwd()) / ".ticketer") if repo_scope else config_home()
    target = base / ("%s.toml" % provider)
    if target.exists() and not args.force:
        raise Fail(EXIT_STATE, "%s already exists; pass --force to overwrite" % target)
    base.mkdir(parents=True, exist_ok=True)
    target.write_text(adapter.CONFIG_TEMPLATE, encoding="utf-8")
    pointer = base / "team"
    wrote_pointer = repo_scope and (not pointer.exists() or args.force)
    if wrote_pointer:
        pointer.write_text(provider + "\n", encoding="utf-8")
    if repo_scope:
        follow = "Commit .ticketer/%s.toml so teammates share it." % provider
    else:
        follow = "Then map a directory to it: ticketer.py map add --path <dir> --provider %s." % provider
    return {
        "ok": True,
        "config_path": str(target),
        "team_pointer": str(pointer) if wrote_pointer else None,
        "next": "Replace every %s value in the config, then ask the user to review it. %s" % (PLACEHOLDER, follow),
    }, 0


def split_mapping_blocks(text):
    head, blocks = [], []
    for line in text.splitlines(keepends=True):
        if line.strip() == "[[mapping]]":
            blocks.append([line])
        elif blocks:
            blocks[-1].append(line)
        else:
            head.append(line)
    return "".join(head), ["".join(block) for block in blocks]


def mapping_block(path, remote, provider, old_block=""):
    lines = ["[[mapping]]\n"]
    if path:
        lines.append("path = %s\n" % json.dumps(path))
    if remote:
        lines.append("remote = %s\n" % json.dumps(remote))
    lines.append("provider = %s\n" % json.dumps(provider))
    kept = re.search(r"^\s*\[mapping\.", old_block, re.MULTILINE)
    return "".join(lines) + (old_block[kept.start():] if kept else "")


def write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".mappings-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def cmd_map_add(args):
    home = config_home()
    if not SLUG_RE.match(args.provider):
        raise Fail(EXIT_CONFIG, "provider name must match %s" % SLUG_RE.pattern)
    if not (args.path or args.remote):
        raise Fail(EXIT_CONFIG, "give --path, --remote, or both")
    if args.remote and not OWNER_REPO_RE.match(args.remote):
        raise Fail(EXIT_CONFIG, "--remote must look like owner/repo")
    if not (home / ("%s.toml" % args.provider)).is_file():
        raise Fail(EXIT_STATE, "no config named %s in %s. Create it first: ticketer.py init --provider %s --tracker <jira|github>"
                   % (args.provider, home, args.provider))
    path = str(norm_path(args.path)) if args.path else None
    target = home / MAPPINGS_FILE
    entries = load_mappings(home)
    key = (path, args.remote.lower() if args.remote else None)
    same = [i for i, e in enumerate(entries)
            if (str(norm_path(e["path"])) if "path" in e else None, e["remote"].lower() if "remote" in e else None) == key]
    text = target.read_text(encoding="utf-8") if target.is_file() else ""
    head, blocks = split_mapping_blocks(text)
    if len(blocks) != len(entries):
        raise Fail(EXIT_STATE, "cannot edit %s safely. Edit it by hand." % target)
    if same and not args.force:
        raise Fail(EXIT_STATE, "%s already maps %s; pass --force to replace it"
                   % (target, " + ".join(v for v in (path, args.remote) if v)))
    if same:
        blocks[same[0]] = mapping_block(path, args.remote, args.provider, blocks[same[0]])
    else:
        if blocks and not blocks[-1].endswith("\n\n"):
            blocks[-1] = blocks[-1].rstrip("\n") + "\n\n"
        blocks.append(mapping_block(path, args.remote, args.provider))
    home.mkdir(parents=True, exist_ok=True)
    write_atomic(target, head + "".join(blocks))
    load_mappings(home)
    return {"ok": True, "mappings_path": str(target), "replaced": bool(same),
            "entry": {"path": path, "remote": args.remote, "provider": args.provider}}, 0


def cmd_metadata_store(args):
    adapter = get_adapter(args.tracker)
    raw = read_json_input(args.input)
    path = metadata_path(args.tracker, scope_for_kind(args.scope, args.kind))
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    token = None
    info = config = None
    if args.kind in ("epic", "roadmap"):
        info = require_config(args)
        config = load_config(info["config_path"], info["overrides"])
    try:
        if args.kind not in adapter.METADATA_KINDS:
            raise ValueError("%s has no metadata kind %r; supported: %s" % (adapter.NAME, args.kind, ", ".join(adapter.METADATA_KINDS)))
        token = adapter.store_metadata(data, args.kind, raw, args.issue_type, page=args.page)
        if args.kind == "epic":
            # The epic list belongs to one team. Record which, so a later change of team misses the cache.
            data["team"] = (config.get("profile") or {}).get("team")
        if args.kind == "parent" and data.get("parent_read"):
            got = str(data["parent_read"].get("key", ""))
            if got.casefold() != args.scope.casefold():
                data["parent_error"] = "parent read returned %s, not %s" % (got, args.scope)
                data.pop("parent_read", None)
    except ValueError as exc:
        raise Fail(EXIT_REFUSED, str(exc))
    result = {"ok": True, "path": None, "kind": args.kind, "scope": args.scope}
    if token:
        # A paged list is not usable until its last page lands. The next page is built from the same config.
        nxt = adapter.epic_search(config, args.kind, token)
        nxt["then"] = "ticketer.py metadata store --tracker %s --scope %s --kind %s --page next --config %s --input -" % (
            args.tracker, args.scope, args.kind, shlex.quote(info["config_path"]))
        result.update({"more": True, "next": nxt, "path": str(path)})
    else:
        data["fetched_at"] = time.time()
        result["path"] = str(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return result, 0


STOP_WORDS = {"the", "and", "for", "with", "from", "into", "that", "this", "its", "add"}


def _words(text):
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").casefold()) if len(w) > 2 and w not in STOP_WORDS}


def rank_candidates(issues, query, limit):
    """Score each cached issue by how many query words its summary contains. Ties keep the tracker's order."""
    wanted = _words(query)
    rows = []
    for issue in issues:
        if not isinstance(issue, dict) or not issue.get("key"):
            continue
        fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
        summary = str(fields.get("summary") or "")
        status = fields.get("status") or {}
        rows.append({
            "key": issue["key"],
            "summary": summary,
            "status": status.get("name") if isinstance(status, dict) else status,
            "score": len(wanted & _words(summary)),
        })
    ranked = sorted(rows, key=lambda r: -r["score"])
    return ranked[:limit], sum(1 for r in rows if r["score"] > 0), len(rows)


def cmd_candidates(args):
    """Shortlist of open epics for the team, or of roadmap items, from the cache. Emits the tracker read when stale."""
    info = require_config(args)
    config = load_config(info["config_path"], info["overrides"])
    adapter = get_adapter(config["tracker"])
    if not hasattr(adapter, "epic_search"):
        raise Fail(EXIT_REFUSED, "%s has no parent candidate lists" % adapter.NAME)
    try:
        descriptor = adapter.epic_search(config, args.kind)
    except ValueError as exc:
        raise Fail(EXIT_CONFIG, str(exc))
    scope = (config.get("defaults") or {}).get("project_key") or ""
    cache = candidate_cache(adapter.NAME, config, args.kind)
    if cache is None or args.refresh:
        need = {
            "kind": args.kind, "operation": descriptor["operation"], "payload": descriptor["payload"],
            "then": "ticketer.py metadata store --tracker %s --scope %s --kind %s --config %s --input -" % (
                adapter.NAME, scope, args.kind, shlex.quote(info["config_path"])),
        }
        return {"ok": True, "source": "tracker", "shown": [], "needs": [need],
                "ask": "Run the tracker call. Pipe its raw result to the 'then' command. If that command reports "
                       "'more', run its 'next' call and pipe the result the same way. Then run candidates again."}, 0
    shown, matches, total = rank_candidates(cache.get("issues", []), args.query, args.limit)
    return {"ok": True, "source": "cache", "cached_at": cache.get("fetched_at"), "total": total,
            "matches": matches, "shown": shown, "more": total > args.limit, "needs": []}, 0


def cmd_draft(args):
    info = require_config(args)
    config = load_config(info["config_path"], info["overrides"])
    adapter = get_adapter(config["tracker"])
    raw = read_json_input("-")
    draft, notes = build_draft(raw, adapter, config)
    metadata = load_all_metadata(adapter.NAME, adapter.scope(draft), config)
    problems, warnings, needs, parent_read = validate_draft(draft, config, adapter, metadata)
    if problems:
        return {"ok": False, "error": "draft is invalid; fix the errors and run draft again",
                "errors": problems, "needs": needs, "notes": notes}, EXIT_REFUSED
    nonce = str(time.time()) if args.allow_duplicate else ""
    draft_id = hashlib.sha256(canonical({"t": adapter.NAME, "d": draft, "n": nonce}).encode()).hexdigest()[:12]
    existing = draft_path(draft_id)
    if existing.is_file():
        status = json.loads(existing.read_text(encoding="utf-8")).get("status")
        if status != "drafted":
            raise Fail(EXIT_REFUSED,
                       "an identical draft was already %s. Use --allow-duplicate only if the user wants a second ticket." % status)
    save_record({"id": draft_id, "status": "drafted", "created_at": time.time(), "tracker": adapter.NAME,
                 "config_path": config["_path"], "resolve": {"cwd": info["cwd"], "team": getattr(args, "team", None), "config": getattr(args, "config", None)},
                 "config_sha": config["_sha"], "draft": draft})
    return {
        "ok": True, "id": draft_id, "render": render(draft, draft_id, adapter, parent_read),
        "warnings": warnings, "notes": notes, "needs": needs,
        "ask": "Show 'render' to the user verbatim, then ask: Proceed? (yes / no / edit). "
               "Only on 'yes': ticketer.py submit --draft %s --confirm %s" % (draft_id, draft_id),
    }, 0


def cmd_submit(args):
    record = load_record(args.draft)
    if args.confirm != record["id"]:
        raise Fail(EXIT_REFUSED, "confirmation token does not match the draft id; the user has not confirmed this draft")
    if record["status"] != "drafted" and not args.resend:
        raise Fail(EXIT_REFUSED, "draft is already %s; refusing to emit it twice (--resend overrides)" % record["status"])
    if "resolve" not in record:
        raise Fail(EXIT_REFUSED, "draft predates the current resolver; run draft again")
    current = resolve(argparse.Namespace(**record["resolve"]))
    config = load_config(record["config_path"], current["overrides"])
    if config["_sha"] != record["config_sha"]:
        raise Fail(EXIT_REFUSED, "team config changed since the draft; run draft again")
    if time.time() - record["created_at"] > config["draft_max_age_hours"] * 3600:
        raise Fail(EXIT_REFUSED, "draft is older than %s hours; run draft again" % config["draft_max_age_hours"])
    adapter = get_adapter(record["tracker"])
    draft = record["draft"]
    metadata = load_all_metadata(adapter.NAME, adapter.scope(draft), config)
    problems, warnings, needs, _parent_read = validate_draft(draft, config, adapter, metadata)
    if problems:
        return {"ok": False, "error": "draft no longer validates", "errors": problems, "needs": needs}, EXIT_REFUSED
    body_path = None
    if draft.get("description"):
        body_path = cache_dir() / "bodies" / ("%s.md" % record["id"])
        body_path.parent.mkdir(parents=True, exist_ok=True)
        body_path.write_text(draft["description"] + "\n", encoding="utf-8")
    built = adapter.build(draft, str(body_path) if body_path else None, config)
    follow_up = built.pop("follow_up", [])
    record["status"] = "emitted"
    record["emitted_at"] = time.time()
    save_record(record)
    return {
        "ok": True, "id": record["id"], "descriptor": built,
        "follow_up": follow_up,
        "readback": adapter.readback(draft, config),
        "next": "Execute 'descriptor' with the matching tool (references/tool-map.md). Then run each 'follow_up' "
                "in order, substituting the placeholder with the key it returned. Then run the 'readback' "
                "operation, substituting the placeholder, and pipe its JSON to: ticketer.py verify --draft %s --result -" % record["id"],
        "warnings": warnings,
    }, 0


def cmd_verify(args):
    record = load_record(args.draft)
    if record["status"] not in ("emitted", "verified"):
        raise Fail(EXIT_STATE, "draft is %s; submit it first" % record["status"])
    adapter = get_adapter(record["tracker"])
    config = load_config(record["config_path"])
    result = read_json_input(args.result)
    mismatches, unverifiable, ref = adapter.diff(record["draft"], result, config)
    ok = not mismatches
    if ok:
        record["status"], record["ref"] = "verified", ref
        save_record(record)
    return {"ok": ok, "ref": ref, "mismatches": mismatches, "unverifiable": unverifiable}, 0 if ok else EXIT_REFUSED


def issue_keys(raw):
    """Issue keys from a tracker search page, in the order given."""
    if not isinstance(raw, dict):
        return []
    issues = raw.get("issues") if isinstance(raw.get("issues"), list) else raw.get("values")
    if not isinstance(issues, list):
        return []
    keys, seen = [], set()
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        key = issue.get("key")
        if not isinstance(key, str) or not key or key in seen:
            continue
        seen.add(key)
        keys.append(key)
    return keys


def parent_lookup_has_further_hits(raw):
    """True when the tracker says this parent-type page is not the last."""
    if not isinstance(raw, dict):
        return False
    if raw.get("nextPageToken"):
        return True
    return raw.get("isLast") is False


def search_report(raw, cap):
    """Shown hits, and whether the cap hid further ones."""
    if not isinstance(raw, dict):
        return [], False
    issues = raw.get("issues") if isinstance(raw.get("issues"), list) else raw.get("values")
    if not isinstance(issues, list):
        issues = []
    total = raw.get("total")
    more = bool(raw.get("nextPageToken")) or raw.get("isLast") is False or (
        isinstance(total, int) and not isinstance(total, bool) and total > cap) or len(issues) > cap
    shown = []
    for issue in issues[:cap]:
        if not isinstance(issue, dict):
            continue
        fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
        status = fields.get("status")
        if isinstance(status, dict):
            status = status.get("name")
        shown.append({"key": issue.get("key"), "summary": fields.get("summary"), "status": status})
    return shown, more


def cmd_find_parent(args):
    info = require_config(args)
    config = load_config(info["config_path"], info["overrides"])
    adapter = get_adapter(config["tracker"])
    try:
        if args.parent_type and args.result:
            raw = read_json_input(args.result)
            if parent_lookup_has_further_hits(raw):
                raise Fail(
                    EXIT_REFUSED,
                    "parent-type lookup has further hits; page until the tracker reports none, then pipe every issue",
                )
            keys = issue_keys(raw)
            if not keys:
                return {"ok": True, "shown": [], "more": False}, 0
            descriptor = adapter.find_parent(
                args.query, config, types=args.type or [], match=args.match,
                parent_keys=keys,
            )
        elif args.parent_type:
            descriptor = adapter.find_parent_types(
                config, args.parent_type, parent_keys=args.parent_key or [],
            )
        else:
            descriptor = adapter.find_parent(
                args.query, config, types=args.type or [], match=args.match,
                parent_keys=args.parent_key or [],
            )
    except ValueError as exc:
        raise Fail(EXIT_REFUSED, str(exc))
    if descriptor is None:
        raise Fail(EXIT_REFUSED, "%s does not support parent search" % adapter.NAME)
    payload = descriptor.get("payload") or {}
    result = {"ok": True, "descriptor": descriptor}
    if "maxResults" in payload:
        result["cap"] = payload["maxResults"]
    if args.result and not args.parent_type:
        shown, more = search_report(read_json_input(args.result), result["cap"])
        result["shown"] = shown
        result["more"] = more
    return result, 0


def cmd_context(args):
    """Everything the agent needs before drafting, in one read: profile, required fields, template, title rules, sprint."""
    info = require_config(args)
    config = load_config(info["config_path"], info["overrides"])
    adapter = get_adapter(config["tracker"])
    issue_type = (args.issue_type or "").strip()
    defaults = config.get("defaults") or {}
    scope = adapter.scope(dict(defaults))
    metadata = load_all_metadata(adapter.NAME, scope, config)
    profile = config.get("profile") or {}
    profile_names = list(getattr(adapter, "PROFILE_FIELDS", {}))
    template = find_template(issue_type, config)
    rules = config.get("summary") or {}
    exempt = {str(t).casefold() for t in rules.get("exempt_types", [])}
    extra = adapter.context_extra(config, issue_type, metadata)
    eligible = bool((extra.get("sprint") or {}).get("eligible"))
    stub = {"operation": CREATE, "issue_type": issue_type, "cloud_id": defaults.get("cloud_id"),
            "project_key": defaults.get("project_key"), "sprint": "current" if eligible else None}
    return {
        "ok": True,
        "tracker": adapter.NAME,
        "issue_type": issue_type or None,
        "profile": {name: profile.get(name) for name in profile_names},
        "profile_missing": [name for name in profile_names if not profile.get(name)],
        "required": required_names(issue_type, config),
        "template_headings": re.findall(r"^##\s+(.+?)\s*$", template.read_text(encoding="utf-8"), re.M) if template else [],
        "summary": {
            "pattern": rules.get("pattern"),
            "max_length": rules.get("max_length"),
            "guide": rules.get("guide"),
            "applies": bool(rules) and (issue_type or "").casefold() not in exempt,
        },
        "parent_allowed": lookup_ci(config.get("parent_ladder") or {}, issue_type),
        "metadata_fresh": metadata is not None,
        "needs": adapter.metadata_needs(stub, scope, metadata, config),
        **extra,
    }, 0


def parser():
    top = argparse.ArgumentParser(prog="ticketer.py", description=__doc__)
    sub = top.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--team")
        p.add_argument("--config")
        p.add_argument("--cwd", help=argparse.SUPPRESS)

    p = sub.add_parser("locate", help="resolve team slug and config path")
    common(p)
    p.set_defaults(fn=cmd_locate)

    p = sub.add_parser("init", help="write a starter provider config")
    p.add_argument("--provider", "--team", dest="provider", help="config name; defaults to the tracker name")
    p.add_argument("--tracker", required=True, choices=sorted(ADAPTERS))
    p.add_argument("--scope", choices=["user", "repo"], default="user")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("map", help="map a directory or git remote to a provider config")
    msub = p.add_subparsers(dest="map_command", required=True)
    s_add = msub.add_parser("add")
    s_add.add_argument("--path")
    s_add.add_argument("--remote", help="owner/repo")
    s_add.add_argument("--provider", required=True)
    s_add.add_argument("--force", action="store_true")
    s_add.set_defaults(fn=cmd_map_add)

    p = sub.add_parser("metadata", help="cache tracker metadata the agent fetched")
    msub = p.add_subparsers(dest="metadata_command", required=True)
    s = msub.add_parser("store")
    common(s)
    s.add_argument("--tracker", required=True, choices=sorted(ADAPTERS))
    s.add_argument("--scope", required=True, help="Jira project key or GitHub owner/repo")
    s.add_argument("--kind", required=True, choices=sorted({k for a in ADAPTERS.values() for k in a.METADATA_KINDS}))
    s.add_argument("--issue-type")
    s.add_argument("--page", choices=["first", "next"], default="first", help="for paged lists: first, then next until none is returned")
    s.add_argument("--input", default="-")
    s.set_defaults(fn=cmd_metadata_store)

    p = sub.add_parser("context", help="one read: profile, required fields, template, title rules, sprint state")
    common(p)
    p.add_argument("--issue-type", help="issue type to describe; omit for the team-wide view")
    p.set_defaults(fn=cmd_context)

    p = sub.add_parser("candidates", help="shortlist cached open epics or roadmap items; emits a tracker read when stale")
    common(p)
    p.add_argument("--kind", required=True, choices=["epic", "roadmap"])
    p.add_argument("--query", default="", help="words from the ticket summary or the person's phrasing")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--refresh", action="store_true", help="re-read the tracker even when the cache is fresh")
    p.set_defaults(fn=cmd_candidates)

    p = sub.add_parser("draft", help="read a draft as JSON on stdin; validate, render, hash")
    common(p)
    p.add_argument("--allow-duplicate", action="store_true")
    p.set_defaults(fn=cmd_draft)

    p = sub.add_parser("submit", help="emit the operation descriptor once the user confirmed")
    p.add_argument("--draft", required=True)
    p.add_argument("--confirm", required=True)
    p.add_argument("--resend", action="store_true")
    p.set_defaults(fn=cmd_submit)

    p = sub.add_parser("verify", help="diff the tracker's read-back against the draft")
    p.add_argument("--draft", required=True)
    p.add_argument("--result", default="-")
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("find-parent", help="emit a search for an existing parent")
    common(p)
    p.add_argument("--query", required=True)
    p.add_argument("--type", action="append", help="issue type to search; repeat for several")
    p.add_argument("--match", help="value for parent_match_field when the searched type is parent_match_type")
    p.add_argument("--parent-key", action="append", help="hit parent must be one of these keys")
    p.add_argument("--parent-type", action="append", help="hit parent must be one of these issue types; repeat for several")
    p.add_argument("--result", help="search JSON; report whether the cap hid further hits")
    p.set_defaults(fn=cmd_find_parent)
    return top


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        result, code = args.fn(args)
    except Fail as exc:
        result = {"ok": False, "error": exc.message, "errors": exc.errors, **exc.extra}
        code = exc.code
    emit(result)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
