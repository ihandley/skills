"""Tracker adapters. Each adapter is a module exposing the same interface.

NAME, FIELDS ({draft key: "str" | "list" | "object"}), DRAFT_KEYS, MERGE_LIST_KEYS,
DISPLAY_ORDER, METADATA_KINDS, IDENT_KEYS, SUPPORTS_EXTRA, NORMALIZE_LABELS, CONFIG_TEMPLATE,
PROFILE_FIELDS ({profile key: ...}, empty when the tracker has no profile)
find_parent(query, config, types=None, match=None, parent_keys=None) -> descriptor, or None when the tracker has no parent search
find_parent_types(config, types, parent_keys=None) -> descriptor for every non-Done issue of those types, or None
scope(draft), metadata_needs(draft, scope, metadata, config) -> list of needs, store_metadata(data, kind, raw, issue_type, page=None) -> next page token or None,
epic_search(config, kind, page_token=None) -> descriptor for one page of an epic or roadmap list (Jira only),
parse_search_issue(issue) -> (read, error) for a cached search row (Jira only),
validate(draft, config, metadata), profile_fields(config) -> field payloads, context_extra(config, issue_type, metadata) -> dict,
build(draft, body_path, config) -> descriptor with optional follow_up list, readback(draft, config),
diff(draft, result, config) -> (mismatches, unverifiable, ref)

Adapters are pure: no network, no credentials. Add a tracker by adding a module
here and registering it below.
"""

from __future__ import annotations

from . import github, jira

ADAPTERS = {jira.NAME: jira, github.NAME: github}


def get_adapter(name):
    try:
        return ADAPTERS[name]
    except KeyError:
        raise KeyError("unknown tracker %r; known: %s" % (name, ", ".join(sorted(ADAPTERS))))
