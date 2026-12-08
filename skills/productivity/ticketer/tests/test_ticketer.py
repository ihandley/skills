#!/usr/bin/env python3
"""CLI tests for ticketer. No tracker, agent, or network is involved."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

TICKETER = Path(__file__).resolve().parents[1] / "ticketer.py"

JIRA_TOML = """
tracker = "jira"
required = ["summary", "description", "issue_type", "labels", "customfield_10001"]
forbid_empty = ["labels"]
[defaults]
cloud_id = "acme.atlassian.net"
project_key = "PROJ"
components = ["Backend"]
[extra]
customfield_10001 = {id = "team-1"}
"""
GITHUB_TOML = """
tracker = "github"
required = ["summary", "description", "labels"]
forbid_empty = ["labels"]
[defaults]
repo = "acme/widgets"
"""
TASK_BODY = "## Context\nWhy this exists.\n\n## Acceptance criteria\n- [ ] AC1: Reset email is sent within one minute\n"


def parent_issue(key="AB-1", issue_type="Epic", summary="Reset email", status="In Progress",
                 category="In Progress", parent=None):
    fields = {
        "summary": summary,
        "issuetype": {"name": issue_type},
        "status": {"name": status, "statusCategory": {"name": category}},
    }
    if parent:
        fields["parent"] = {"key": parent}
    return {"key": key, "fields": fields}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        (self.repo / ".ticketer").mkdir(parents=True)
        self.env = {
            **os.environ,
            "TICKETER_HOME": str(self.tmp / "home"),
            "TICKETER_CACHE": str(self.tmp / "cache"),
        }

    def write_config(self, toml, team="core"):
        (self.repo / ".ticketer" / "team").write_text(team + "\n")
        (self.repo / ".ticketer" / (team + ".toml")).write_text(toml)

    def run_cli(self, *args, stdin=None, cwd=None):
        proc = subprocess.run(
            [sys.executable, str(TICKETER), *args],
            input=json.dumps(stdin) if stdin is not None else None,
            text=True, capture_output=True, env=self.env, cwd=cwd or self.repo, check=False,
        )
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        return proc.returncode, data, proc.stderr

    def draft(self, payload, *extra):
        return self.run_cli("draft", *extra, stdin=payload)


def jira_payload(**over):
    base = {"summary": "Send reset email", "description": TASK_BODY, "issue_type": "Task", "labels": ["Auth Flow"]}
    base.update(over)
    return base


class LocateTests(Base):
    def test_finds_repo_config_walking_up(self):
        self.write_config(JIRA_TOML)
        nested = self.repo / "a" / "b"
        nested.mkdir(parents=True)
        code, data, _ = self.run_cli("locate", cwd=nested)
        self.assertEqual(code, 0)
        self.assertEqual(data["team"], "core")
        self.assertTrue(data["config_exists"])

    def test_user_level_team_pointer_is_ignored(self):
        home = self.tmp / "home"
        home.mkdir()
        (home / "team").write_text("solo\n")
        (home / "solo.toml").write_text(GITHUB_TOML)
        code, data, _ = self.run_cli("locate", cwd=self.tmp)
        self.assertIsNone(data["team"])
        self.assertFalse(data["config_exists"])

    def test_no_team_means_no_config_and_draft_fails_closed(self):
        code, data, _ = self.run_cli("locate", cwd=self.tmp)
        self.assertFalse(data["config_exists"])
        code, data, _ = self.draft(jira_payload(), "--cwd", str(self.tmp))
        self.assertEqual(code, 4)
        self.assertIn("fail closed", data["error"])

    def test_bad_slug_rejected(self):
        code, data, _ = self.run_cli("locate", "--team", "../etc")
        self.assertEqual(code, 4)

    def test_old_python_guard(self):
        src = TICKETER.read_text()
        self.assertLess(src.index("sys.version_info < (3, 11)"), src.index("import tomllib"))


class MappingTests(Base):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "home"
        self.home.mkdir()
        (self.home / "jira.toml").write_text(JIRA_TOML)
        (self.home / "github.toml").write_text(GITHUB_TOML)
        self.work = self.tmp / "work"
        self.proj = self.work / "proj"
        self.proj.mkdir(parents=True)

    def mappings(self, text):
        (self.home / "mappings.toml").write_text(text)

    def test_longest_path_prefix_wins_and_match_is_reported(self):
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "jira"\n\n'
                      '[[mapping]]\npath = "%s"\nprovider = "github"\n' % (self.work, self.proj))
        _, data, _ = self.run_cli("locate", cwd=self.proj)
        self.assertEqual(data["team"], "github")
        self.assertTrue(data["mapping"].endswith("work/proj"), data["mapping"])
        _, data, _ = self.run_cli("locate", cwd=self.work)
        self.assertEqual(data["team"], "jira")
        self.assertTrue(data["config_exists"])

    def test_sibling_prefix_does_not_match(self):
        sibling = self.tmp / "work-other"
        sibling.mkdir()
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "jira"\n' % self.work)
        _, data, _ = self.run_cli("locate", cwd=sibling)
        self.assertIsNone(data["team"])

    def test_remote_matches_when_no_path_does(self):
        other = self.tmp / "elsewhere"
        other.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=other, check=True)
        subprocess.run(["git", "remote", "add", "origin", "git@github.com:Acme/Widgets.git"], cwd=other, check=True)
        self.mappings('[[mapping]]\nremote = "acme/widgets"\nprovider = "github"\n')
        _, data, _ = self.run_cli("locate", cwd=other)
        self.assertEqual(data["team"], "github")
        _, data, _ = self.run_cli("locate", cwd=self.tmp)
        self.assertIsNone(data["team"])

    def test_unmapped_path_has_no_config_no_default_and_asks(self):
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "jira"\n' % self.work)
        outside = self.tmp / "outside"
        outside.mkdir()
        _, data, _ = self.run_cli("locate", cwd=outside)
        self.assertFalse(data["config_exists"])
        self.assertIsNone(data["mapping"])
        self.assertEqual(data["providers"], ["github", "jira"])
        code, data, _ = self.draft(jira_payload(), "--cwd", str(outside))
        self.assertEqual(code, 4)
        self.assertIn("no default", data["error"])
        self.assertIn("map add", data["error"])

    def test_repo_level_team_file_beats_mapping(self):
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "jira"\n' % self.tmp)
        self.write_config(GITHUB_TOML, team="oss")
        _, data, _ = self.run_cli("locate")
        self.assertEqual(data["team"], "oss")

    def test_override_replaces_a_parent_ladder_wholesale(self):
        (self.home / "jira.toml").write_text(JIRA_TOML + '\n[parent_ladder]\nTask = ["Epic"]\n')
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "jira"\n'
                      '[mapping.overrides.parent_ladder]\nTask = ["Feature"]\n' % self.proj)
        self.run_cli("metadata", "store", "--tracker", "jira", "--scope", "AB-1", "--kind", "parent",
                     stdin=parent_issue(issue_type="Epic"))
        code, data, _ = self.draft(jira_payload(parent="AB-1"), "--cwd", str(self.proj))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_parent" for e in data["errors"]))
        self.run_cli("metadata", "store", "--tracker", "jira", "--scope", "AB-1", "--kind", "parent",
                     stdin=parent_issue(issue_type="Feature"))
        code, data, _ = self.draft(jira_payload(parent="AB-1"), "--cwd", str(self.proj))
        self.assertEqual(code, 0, data)

    def test_overrides_reach_the_draft(self):
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "github"\n'
                      '[mapping.overrides.defaults]\nrepo = "acme/special"\nlabels = ["triage"]\n' % self.proj)
        code, data, _ = self.draft({"summary": "x", "description": "y", "labels": ["bug"]}, "--cwd", str(self.proj))
        self.assertEqual(code, 0, data)
        self.assertIn("repo: acme/special", data["render"])
        self.assertIn("triage, bug", data["render"])

    def test_changed_overrides_invalidate_a_draft(self):
        text = ('[[mapping]]\npath = "%s"\nprovider = "github"\n'
                '[mapping.overrides.defaults]\nrepo = "acme/special"\n' % self.proj)
        self.mappings(text)
        _, data, _ = self.draft({"summary": "x", "description": "y", "labels": ["bug"]}, "--cwd", str(self.proj))
        self.mappings(text.replace("special", "other"))
        code, out, _ = self.run_cli("submit", "--draft", data["id"], "--confirm", data["id"])
        self.assertEqual(code, 2)
        self.assertIn("changed", out["error"])

    def test_invalid_mappings_file_is_rejected(self):
        self.mappings('[[mapping]]\nprovider = "jira"\nbogus = 1\n[mapping.overrides]\ntracker = "github"\n')
        code, data, _ = self.run_cli("locate", cwd=self.proj)
        self.assertEqual(code, 4)
        codes = {e["code"] for e in data["errors"]}
        self.assertEqual(codes, {"unknown_mapping_key", "empty_mapping", "bad_override"})

    def test_map_add_appends_keeps_comments_and_refuses_duplicates(self):
        self.mappings("# keep me\n[[mapping]]\npath = \"%s\"\nprovider = \"jira\"\n" % self.work)
        code, data, _ = self.run_cli("map", "add", "--path", str(self.proj), "--provider", "github")
        self.assertEqual(code, 0, data)
        text = (self.home / "mappings.toml").read_text()
        self.assertIn("# keep me", text)
        _, data, _ = self.run_cli("locate", cwd=self.proj)
        self.assertEqual(data["team"], "github")
        code, data, _ = self.run_cli("map", "add", "--path", str(self.proj), "--provider", "jira")
        self.assertEqual(code, 5)
        self.assertIn("--force", data["error"])
        _, data, _ = self.run_cli("locate", cwd=self.proj)
        self.assertEqual(data["team"], "github")

    def test_map_add_force_replaces_but_keeps_overrides(self):
        self.mappings('[[mapping]]\npath = "%s"\nprovider = "github"\n'
                      '[mapping.overrides.defaults]\nrepo = "acme/special"\n' % self.proj)
        code, data, _ = self.run_cli("map", "add", "--path", str(self.proj), "--provider", "jira", "--force")
        self.assertEqual(code, 0, data)
        self.assertTrue(data["replaced"])
        _, data, _ = self.run_cli("locate", cwd=self.proj)
        self.assertEqual(data["team"], "jira")
        self.assertEqual(data["overrides"], {"defaults": {"repo": "acme/special"}})

    def test_map_add_creates_file_and_needs_an_existing_provider(self):
        code, data, _ = self.run_cli("map", "add", "--path", str(self.proj), "--provider", "nope")
        self.assertEqual(code, 5)
        self.assertIn("init", data["error"])
        code, _, _ = self.run_cli("map", "add", "--path", str(self.proj), "--provider", "jira")
        self.assertEqual(code, 0)
        self.assertTrue((self.home / "mappings.toml").is_file())

    def test_init_user_scope_names_config_by_provider_and_writes_no_pointer(self):
        (self.home / "github.toml").unlink()
        code, data, _ = self.run_cli("init", "--tracker", "github")
        self.assertEqual(code, 0, data)
        self.assertTrue((self.home / "github.toml").is_file())
        self.assertIsNone(data["team_pointer"])
        self.assertFalse((self.home / "team").exists())
        self.assertIn("map add", data["next"])


class ConfigTests(Base):
    def test_unknown_key_and_placeholder_rejected(self):
        self.write_config('tracker = "jira"\nbogus = 1\n[defaults]\ncloud_id = "REPLACE_ME"\n')
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 4)
        codes = {e["code"] for e in data["errors"]}
        self.assertEqual(codes, {"unknown_config_key", "placeholder"})

    def test_bad_default_for_tracker(self):
        self.write_config('tracker = "github"\n[defaults]\nproject_key = "X"\n')
        code, data, _ = self.draft({"summary": "x"})
        self.assertEqual(code, 4)
        self.assertEqual(data["errors"][0]["code"], "bad_default")

    def test_init_writes_config_that_refuses_until_filled(self):
        code, data, _ = self.run_cli("init", "--team", "core", "--tracker", "jira", "--scope", "repo")
        self.assertEqual(code, 0)
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 4)
        self.assertTrue(all(e["code"] == "placeholder" for e in data["errors"]))
        code, _, _ = self.run_cli("init", "--team", "core", "--tracker", "jira", "--scope", "repo")
        self.assertEqual(code, 5)


class JiraDraftTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(JIRA_TOML)

    def test_valid_draft_normalizes_labels_and_merges_defaults(self):
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 0, data)
        self.assertIn("labels: auth-flow", data["render"])
        self.assertIn("components: Backend", data["render"])
        self.assertIn("customfield_10001", data["render"])
        self.assertTrue(any("normalized" in n for n in data["notes"]))

    def test_missing_required_and_empty_labels(self):
        code, data, _ = self.draft(jira_payload(labels=[]))
        self.assertEqual(code, 2)
        fields = {(e["code"], e["field"]) for e in data["errors"]}
        self.assertIn(("required_missing", "labels"), fields)
        self.assertIn(("forbidden_empty", "labels"), fields)

    def test_template_section_must_be_nonempty(self):
        code, data, _ = self.draft(jira_payload(description="## Context\n\n## Acceptance criteria\n- [ ] AC1: one thing happens here\n"))
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "empty_section")

    def test_jira_ac_must_be_checkboxes(self):
        body = "## Context\nWhy this exists.\n\n## Acceptance criteria\n- Reset email is sent within one minute\n"
        code, data, _ = self.draft(jira_payload(description=body))
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "ac_not_checkbox")

    def test_description_and_ac_must_not_repeat(self):
        line = "Reset email is sent within one minute"
        body = "## Context\n- %s\n\n## Acceptance criteria\n- [ ] AC1: %s\n" % (line, line)
        code, data, _ = self.draft(jira_payload(description=body))
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "duplicate_content")

    def test_numbered_ac_repeating_context_line_still_refused(self):
        line = "Reset email is sent within one minute"
        body = "## Context\n- AC1: %s\n\n## Acceptance criteria\n- [ ] AC1: %s\n" % (line, line)
        code, data, _ = self.draft(jira_payload(description=body))
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "duplicate_content")

    def test_ac_must_be_numbered(self):
        body = "## Context\nWhy this exists.\n\n## Acceptance criteria\n- [ ] Reset email is sent within one minute\n"
        code, data, _ = self.draft(jira_payload(description=body))
        self.assertEqual(code, 2)
        self.assertEqual([e["code"] for e in data["errors"]], ["ac_not_numbered"])

    def test_ac_number_must_not_be_zero_padded(self):
        body = "## Context\nWhy this exists.\n\n## Acceptance criteria\n- [ ] AC01: Reset email is sent\n"
        code, data, _ = self.draft(jira_payload(description=body))
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "ac_not_numbered")

    def test_ac_numbers_must_run_in_sequence(self):
        for numbers in (["AC1", "AC3"], ["AC1", "AC1"], ["AC2", "AC1"]):
            lines = "".join("- [ ] %s: criterion %d\n" % (n, i) for i, n in enumerate(numbers))
            body = "## Context\nWhy this exists.\n\n## Acceptance criteria\n" + lines
            code, data, _ = self.draft(jira_payload(description=body))
            self.assertEqual(code, 2, numbers)
            self.assertEqual(data["errors"][0]["code"], "ac_out_of_sequence", numbers)

    def test_numbered_ac_in_sequence_passes(self):
        body = ("## Context\nWhy this exists.\n\n## Acceptance criteria\n"
                "- [ ] AC1: first\n- [ ] AC2: second\n- [ ] AC3: third\n")
        code, data, _ = self.draft(jira_payload(description=body))
        self.assertEqual(code, 0, data)

    def test_unknown_key_and_wrong_type_refused(self):
        code, data, _ = self.draft(jira_payload(bogus=1))
        self.assertEqual(code, 2)
        code, data, _ = self.draft(jira_payload(labels="auth"))
        self.assertEqual(code, 2)

    def test_standard_field_in_fields_is_misplaced(self):
        code, data, _ = self.draft(jira_payload(fields={"labels": ["x"]}))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "misplaced_field" for e in data["errors"]))

    def test_subtask_needs_parent(self):
        code, data, _ = self.draft(jira_payload(issue_type="Sub-task"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["field"] == "parent" for e in data["errors"]))

    def test_ai_disclosure_prepended_once(self):
        self.write_config(JIRA_TOML + "\n", team="core")
        text = JIRA_TOML.replace('tracker = "jira"', 'tracker = "jira"\nai_disclosure = "_AI generated._"')
        self.write_config(text)
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 0)
        self.assertIn("description:\n_AI generated._\n\n## Context", data["render"])


class RequiredByTypeTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(JIRA_TOML + '[required_by_type]\nbug = ["customfield_10568", "customfield_10676"]\n')

    def missing(self, data):
        return {e["field"] for e in (data or {}).get("errors", []) if e["code"] == "required_missing"}

    def test_matching_type_requires_extra_fields_case_insensitively(self):
        code, data, _ = self.draft(jira_payload(issue_type="Bug"))
        self.assertEqual(code, 2)
        self.assertEqual(self.missing(data), {"customfield_10568", "customfield_10676"})

    def test_extra_fields_satisfied_by_fields(self):
        fields = {"customfield_10568": {"id": "1"}, "customfield_10676": {"id": "2"}}
        code, data, _ = self.draft(jira_payload(issue_type="Bug", fields=fields))
        self.assertEqual(self.missing(data), set())

    def test_other_types_do_not_require_them(self):
        code, data, _ = self.draft(jira_payload(issue_type="Task"))
        self.assertEqual(self.missing(data), set())

    def test_bad_shape_is_a_config_error(self):
        self.write_config(JIRA_TOML + '[required_by_type]\nbug = "customfield_10568"\n')
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 4)
        self.assertEqual(data["errors"][0]["code"], "bad_type")


class JiraMetadataTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(JIRA_TOML)

    def store(self, kind, raw, issue_type=None):
        args = ["metadata", "store", "--tracker", "jira", "--scope", "PROJ", "--kind", kind]
        if issue_type:
            args += ["--issue-type", issue_type]
        return self.run_cli(*args, stdin=raw)

    def test_needs_listed_when_metadata_absent(self):
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 0)
        self.assertTrue(any(n["operation"] == "jira.get_project_issue_types" for n in data["needs"]))
        self.assertTrue(any("not checked" in w for w in data["warnings"]))

    def test_unknown_issue_type_and_tracker_required_field(self):
        self.store("issue-types", {"issueTypes": [{"name": "Task"}, {"name": "Bug"}]})
        self.store("fields", {"fields": [
            {"fieldId": "summary", "required": True, "name": "Summary"},
            {"fieldId": "priority", "required": True, "name": "Priority", "allowedValues": [{"name": "High"}, {"name": "Low"}]},
        ]}, "Task")
        code, data, _ = self.draft(jira_payload(issue_type="Epic"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "unknown_issue_type" for e in data["errors"]))
        code, data, _ = self.draft(jira_payload())
        self.assertTrue(any(e["code"] == "tracker_required" and e["field"] == "priority" for e in data["errors"]))
        code, data, _ = self.draft(jira_payload(priority="Urgent"))
        self.assertTrue(any(e["code"] == "bad_value" for e in data["errors"]))
        code, data, _ = self.draft(jira_payload(priority="High"))
        self.assertEqual(code, 0, data)

    def store_select(self):
        self.store("fields", {"fields": [
            {"fieldId": "customfield_1", "required": False, "name": "Team",
             "allowedValues": [{"id": "123", "value": "Core"}, {"id": "456", "value": "Edge"}]},
        ]}, "Task")

    def test_id_form_select_value_validates_against_option_id(self):
        self.store_select()
        code, data, _ = self.draft(jira_payload(fields={"customfield_1": {"id": "123"}}))
        self.assertEqual(code, 0, data)

    def test_name_form_select_value_still_validates(self):
        self.store_select()
        code, data, _ = self.draft(jira_payload(fields={"customfield_1": {"value": "Edge"}}))
        self.assertEqual(code, 0, data)

    def test_extra_default_by_id_validates_once_metadata_is_cached(self):
        self.store("fields", {"fields": [
            {"fieldId": "customfield_10001", "required": True, "name": "Team",
             "allowedValues": [{"id": "team-1", "value": "Core"}, {"id": "team-2", "value": "Edge"}]},
        ]}, "Task")
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 0, data)

    def test_unknown_name_fails_and_lists_allowed_names(self):
        self.store_select()
        code, data, _ = self.draft(jira_payload(fields={"customfield_1": {"value": "Nope"}}))
        self.assertEqual(code, 2)
        error = next(e for e in data["errors"] if e["code"] == "bad_value")
        self.assertIn("Core, Edge", error["message"])

    def test_unknown_id_fails_and_lists_allowed_names(self):
        self.store_select()
        code, data, _ = self.draft(jira_payload(fields={"customfield_1": {"id": "999"}}))
        self.assertEqual(code, 2)
        error = next(e for e in data["errors"] if e["code"] == "bad_value")
        self.assertIn("Core", error["message"])
        self.assertIn("Edge", error["message"])

    def test_require_metadata_blocks_without_cache(self):
        self.write_config(JIRA_TOML.replace('tracker = "jira"', 'tracker = "jira"\nrequire_metadata = true'))
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "metadata_missing" for e in data["errors"]))


class SubmitGateTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(JIRA_TOML)
        _, self.drafted, _ = self.draft(jira_payload(priority="High", parent="PROJ-9"))
        self.id = self.drafted["id"]

    def test_wrong_token_refused(self):
        code, data, _ = self.run_cli("submit", "--draft", self.id, "--confirm", "nope")
        self.assertEqual(code, 2)
        self.assertNotIn("descriptor", data)

    def test_submit_emits_neutral_descriptor_with_jira_field_placement(self):
        code, data, _ = self.run_cli("submit", "--draft", self.id, "--confirm", self.id)
        self.assertEqual(code, 0, data)
        desc = data["descriptor"]
        self.assertEqual(desc["operation"], "jira.create_issue")
        payload = desc["payload"]
        self.assertEqual(payload["parent"], "PROJ-9")
        self.assertEqual(payload["projectKey"], "PROJ")
        self.assertNotIn("labels", payload)
        self.assertEqual(payload["additional_fields"]["labels"], ["auth-flow"])
        self.assertEqual(payload["additional_fields"]["priority"], {"name": "High"})
        self.assertEqual(payload["additional_fields"]["components"], [{"name": "Backend"}])
        self.assertEqual(payload["contentFormat"], "html")
        self.assertIn('<ul data-type="task-list"><li data-type="task-item"><input type="checkbox">', payload["description"])
        self.assertNotIn("mcp__", json.dumps(data))

    def test_second_submit_refused_without_resend(self):
        self.run_cli("submit", "--draft", self.id, "--confirm", self.id)
        code, _, _ = self.run_cli("submit", "--draft", self.id, "--confirm", self.id)
        self.assertEqual(code, 2)
        code, _, _ = self.run_cli("submit", "--draft", self.id, "--confirm", self.id, "--resend")
        self.assertEqual(code, 0)

    def test_identical_redraft_after_emit_refused(self):
        self.run_cli("submit", "--draft", self.id, "--confirm", self.id)
        code, data, _ = self.draft(jira_payload(priority="High", parent="PROJ-9"))
        self.assertEqual(code, 2)
        self.assertIn("already emitted", data["error"])
        code, data, _ = self.draft(jira_payload(priority="High", parent="PROJ-9"), "--allow-duplicate")
        self.assertEqual(code, 0)

    def test_config_change_invalidates_draft(self):
        path = self.repo / ".ticketer" / "core.toml"
        path.write_text(path.read_text() + "\n# edited\n")
        code, data, _ = self.run_cli("submit", "--draft", self.id, "--confirm", self.id)
        self.assertEqual(code, 2)
        self.assertIn("config changed", data["error"])

    def test_expired_draft_refused(self):
        record = Path(self.env["TICKETER_CACHE"]) / "drafts" / ("%s.json" % self.id)
        data = json.loads(record.read_text())
        data["created_at"] -= 10 * 3600
        record.write_text(json.dumps(data))
        code, out, _ = self.run_cli("submit", "--draft", self.id, "--confirm", self.id)
        self.assertEqual(code, 2)
        self.assertIn("older than", out["error"])

    def test_malformed_id_cannot_escape_cache(self):
        code, data, _ = self.run_cli("submit", "--draft", "../../etc/passwd", "--confirm", "x")
        self.assertEqual(code, 5)


class VerifyTests(Base):
    def test_jira_diff_catches_dropped_component(self):
        self.write_config(JIRA_TOML)
        _, drafted, _ = self.draft(jira_payload())
        i = drafted["id"]
        self.run_cli("submit", "--draft", i, "--confirm", i)
        bad = {"key": "PROJ-10", "fields": {"summary": "Send reset email", "issuetype": {"name": "Task"},
               "labels": ["auth-flow"], "components": [], "description": "x",
               "customfield_10001": {"id": "team-1"}}}
        code, data, _ = self.run_cli("verify", "--draft", i, "--result", "-", stdin=bad)
        self.assertEqual(code, 2)
        self.assertEqual([m["field"] for m in data["mismatches"]], ["components"])
        good = {**bad, "fields": {**bad["fields"], "components": [{"name": "Backend"}]}}
        code, data, _ = self.run_cli("verify", "--draft", i, "--result", "-", stdin=good)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["ref"], "PROJ-10")

    def test_verify_requires_submit_first(self):
        self.write_config(JIRA_TOML)
        _, drafted, _ = self.draft(jira_payload())
        code, _, _ = self.run_cli("verify", "--draft", drafted["id"], "--result", "-", stdin={})
        self.assertEqual(code, 5)


class JiraUpdateTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(JIRA_TOML)

    def test_update_needs_key_and_a_change(self):
        code, data, _ = self.draft({"operation": "update"})
        self.assertEqual(code, 2)
        codes = {e["code"] for e in data["errors"]}
        self.assertEqual(codes, {"required_missing", "no_changes"})

    def test_update_does_not_apply_create_defaults_or_required(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "labels": ["Needs Triage"]})
        self.assertEqual(code, 0, data)
        self.assertNotIn("components", data["render"])
        i = data["id"]
        _, out, _ = self.run_cli("submit", "--draft", i, "--confirm", i)
        self.assertEqual(out["descriptor"]["operation"], "jira.edit_issue")
        self.assertEqual(out["descriptor"]["payload"]["fields"]["labels"], ["needs-triage"])

    def test_update_cannot_blank_forbidden_field(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "labels": []})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "forbidden_empty" for e in data["errors"]))

    def test_bad_key_format(self):
        code, data, _ = self.draft({"operation": "update", "key": "proj5", "summary": "x"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_format" for e in data["errors"]))

    def test_find_parent_escapes_quotes(self):
        code, data, _ = self.run_cli("find-parent", "--query", 'a" OR project = X')
        self.assertEqual(code, 0)
        jql = data["descriptor"]["payload"]["jql"]
        self.assertEqual(jql.count('"'), 2)
        self.assertIn("issuetype = Epic", jql)


class GithubTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(GITHUB_TOML, team="oss")

    def test_create_and_label_check_against_metadata(self):
        payload = {"summary": "Fix crash", "description": "## Context\nBroken.\n", "labels": ["bug"]}
        code, data, _ = self.draft(payload)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["needs"][0]["operation"], "github.list_labels")
        self.run_cli("metadata", "store", "--tracker", "github", "--scope", "acme/widgets", "--kind", "labels",
                     stdin=[{"name": "enhancement"}])
        code, data, _ = self.draft(payload)
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "unknown_label")

    def test_descriptor_and_verify(self):
        payload = {"summary": "Fix crash", "description": "## Context\nBroken.\n", "labels": ["bug"], "assignees": ["octocat"]}
        _, drafted, _ = self.draft(payload)
        i = drafted["id"]
        _, out, _ = self.run_cli("submit", "--draft", i, "--confirm", i)
        desc = out["descriptor"]
        self.assertEqual(desc["operation"], "github.create_issue")
        self.assertEqual(desc["payload"]["title"], "Fix crash")
        self.assertTrue(Path(desc["payload"]["body_file"]).is_file())
        result = {"number": 7, "html_url": "https://github.com/acme/widgets/issues/7", "title": "Fix crash",
                  "body": "## Context\nBroken.", "labels": [{"name": "Bug"}], "assignees": [{"login": "octocat"}]}
        code, data, _ = self.run_cli("verify", "--draft", i, "--result", "-", stdin=result)
        self.assertEqual(code, 0, data)
        self.assertTrue(data["ref"].endswith("/7"))

    def test_find_parent_unsupported(self):
        code, data, _ = self.run_cli("find-parent", "--query", "x")
        self.assertEqual(code, 2)

    def test_bad_repo_and_key(self):
        code, data, _ = self.draft({"summary": "x", "description": "d", "labels": ["a"], "repo": "nope"})
        self.assertEqual(code, 2)
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-1", "summary": "x"})
        self.assertEqual(code, 2)

    def test_github_ac_must_be_numbered(self):
        body = "## Context\nBroken.\n\n## Acceptance criteria\n- [ ] Crash no longer happens\n"
        code, data, _ = self.draft({"summary": "Fix crash", "description": body, "labels": ["bug"]})
        self.assertEqual(code, 2)
        self.assertEqual(data["errors"][0]["code"], "ac_not_numbered")


class UnsupportedMetadataKindTests(Base):
    def test_each_tracker_returns_a_json_error_not_a_traceback(self):
        self.write_config(JIRA_TOML)
        cases = [("jira", "PROJ", "labels"), ("github", "acme/repo", "fields")]
        for tracker, scope, kind in cases:
            with self.subTest(tracker=tracker, kind=kind):
                code, data, stderr = self.run_cli(
                    "metadata", "store", "--tracker", tracker, "--scope", scope,
                    "--kind", kind, "--issue-type", "Task", stdin={})
                self.assertNotEqual(code, 0)
                self.assertFalse(data["ok"])
                self.assertIn(kind, data["error"])
                self.assertNotIn("Traceback", stderr)


LADDER_TOML = JIRA_TOML + """
[parent_ladder]
Task = ["Epic"]
"""


class ParentLadderConfigTests(Base):
    def test_empty_parent_ladder_is_rejected(self):
        self.write_config(JIRA_TOML + "\n[parent_ladder]\n")
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 4)
        self.assertTrue(any(e["field"] == "parent_ladder" for e in data["errors"]))

    def test_parent_ladder_with_an_empty_list_is_rejected(self):
        self.write_config(JIRA_TOML + '\n[parent_ladder]\nTask = []\n')
        code, data, _ = self.draft(jira_payload())
        self.assertEqual(code, 4)
        self.assertTrue(any(e["field"] == "parent_ladder" for e in data["errors"]))

    def test_nonempty_parent_ladder_is_accepted(self):
        self.write_config(LADDER_TOML)
        code, data, _ = self.draft(jira_payload(issue_type="Feature"))
        self.assertNotEqual(code, 4, data)

    def test_github_rejects_parent_ladder_keys_and_accepts_required_for(self):
        forbidden = {
            "parent_ladder": '[parent_ladder]\nTask = ["Epic"]\n',
            "parent_allow": '[parent_allow]\nWidget = ["AB-1"]\n',
            "parent_project": '[parent_project]\nTask = ["JET"]\n',
            "parent_match_field": 'parent_match_field = "customfield_1"\n',
            "parent_match_type": 'parent_match_type = "Epic"\n',
        }
        for key, body in forbidden.items():
            with self.subTest(key=key):
                self.write_config(GITHUB_TOML + "\n" + body, team="oss")
                code, data, _ = self.draft({"summary": "Fix crash", "description": "Broken.", "labels": ["bug"]})
                self.assertEqual(code, 4)
                self.assertTrue(any(key in e["message"] for e in data["errors"]), data)
        self.write_config(GITHUB_TOML + '\n[required_for]\nBug = ["summary", "description"]\n', team="oss")
        code, data, _ = self.draft({"summary": "Fix crash", "description": "Broken.", "labels": ["bug"], "issue_type": "Task"})
        self.assertNotEqual(code, 4, data)


class ParentLadderDraftTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(LADDER_TOML)

    def store_parent(self, raw, key="AB-1"):
        return self.run_cli(
            "metadata", "store", "--tracker", "jira", "--scope", key, "--kind", "parent", stdin=raw,
        )

    def test_read_parent_of_a_legal_type_is_shown_on_the_confirm_line(self):
        code, stored, _ = self.store_parent(parent_issue())
        self.assertEqual(code, 0, stored)
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 0, data)
        self.assertIn("parent: AB-1 | Epic | Reset email | In Progress", data["render"])

    def test_parent_of_an_illegal_type_is_refused(self):
        self.store_parent(parent_issue(issue_type="Widget"))
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_parent" and e["field"] == "parent" for e in data["errors"]))

    def test_parent_allow_list_accepts_only_a_listed_key(self):
        self.write_config(JIRA_TOML + """
[parent_ladder]
Task = ["Widget"]
[parent_allow]
Widget = ["AB-1"]
""")
        self.store_parent(parent_issue(issue_type="Widget"))
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 0, data)
        self.store_parent(parent_issue(key="AB-2", issue_type="Widget"), key="AB-2")
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-2"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "parent_not_allowed" and e["field"] == "parent" for e in data["errors"]))

    def test_a_done_parent_of_a_legal_type_is_accepted(self):
        self.store_parent(parent_issue(status="Launched", category="Done"))
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 0, data)
        self.assertIn("parent: AB-1 | Epic | Reset email | Launched", data["render"])

    def test_grandparent_is_not_rechecked(self):
        self.write_config(JIRA_TOML + """
[parent_ladder]
Task = ["Epic"]
[parent_allow]
Widget = ["EN-1"]
""")
        self.store_parent(parent_issue(parent="ZZ-9"))
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 0, data)

    def test_type_match_ignores_case(self):
        self.write_config(JIRA_TOML + '\n[parent_ladder]\ntask = ["epic"]\n[parent_allow]\nepic = ["AB-1"]\n')
        self.store_parent(parent_issue(issue_type="Epic"))
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 0, data)

    def test_named_parent_is_not_filtered_by_the_match_field(self):
        self.write_config(
            JIRA_TOML
            + 'parent_match_field = "customfield_10691"\nparent_match_type = "Epic"\n'
            + '[parent_ladder]\nTask = ["Epic"]\n'
        )
        issue = parent_issue()
        issue["fields"]["customfield_10691"] = {"value": "Somewhere Else"}
        self.store_parent(issue)
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 0, data)

    def test_unreadable_parent_is_refused_with_the_failure(self):
        code, stored, _ = self.store_parent({
            "errorMessages": ["Issue does not exist or you do not have permission to see it."],
        })
        self.assertEqual(code, 0, stored)
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 2)
        error = next(e for e in data["errors"] if e["code"] == "parent_unreadable")
        self.assertIn("do not have permission", error["message"])
        self.assertFalse(any(n.get("kind") == "parent" for n in data.get("needs") or []))

    def test_ladder_type_without_a_parent_is_refused(self):
        code, data, _ = self.draft(jira_payload(issue_type="Task"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["field"] == "parent" and e["code"] == "required_missing" for e in data["errors"]))

    def test_type_off_the_ladder_keeps_today_behavior(self):
        code, data, _ = self.draft(jira_payload(issue_type="Feature"))
        self.assertEqual(code, 0, data)
        self.assertFalse(any(e.get("field") == "parent" for e in data.get("errors") or []))

    def test_unread_parent_is_refused_and_names_the_read(self):
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="AB-1"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "parent_unread" and e["field"] == "parent" for e in data["errors"]))
        need = next(n for n in data["needs"] if n.get("kind") == "parent")
        self.assertEqual(need["operation"], "jira.get_issue")
        self.assertEqual(need["payload"]["issueIdOrKey"], "AB-1")
        self.assertEqual(need["payload"]["cloudId"], "acme.atlassian.net")
        self.assertIn("--kind parent", need["then"])
        self.assertIn("--scope AB-1", need["then"])
        self.assertNotIn("mcp__", json.dumps(need))

    def test_malformed_parent_is_refused_before_a_lookup(self):
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="not-a-key"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_format" and e["field"] == "parent" for e in data["errors"]))
        self.assertFalse(any(n.get("kind") == "parent" for n in data.get("needs") or []))


class ParentLadderUpdateTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(LADDER_TOML)

    def test_update_that_leaves_the_parent_alone_skips_the_ladder(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "labels": ["Needs Triage"]})
        self.assertEqual(code, 0, data)
        self.assertNotIn("parent:", data["render"])
        self.assertFalse(any(n.get("kind") == "parent" for n in data.get("needs") or []))

    def test_update_that_sets_a_parent_needs_the_issue_type(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "parent": "AB-1"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["field"] == "issue_type" for e in data["errors"]))

    def test_update_that_sets_a_parent_uses_the_same_checks(self):
        payload = {"operation": "update", "key": "PROJ-5", "issue_type": "Task", "parent": "AB-1"}
        code, data, _ = self.draft(payload)
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "parent_unread" for e in data["errors"]))
        self.run_cli("metadata", "store", "--tracker", "jira", "--scope", "AB-1", "--kind", "parent",
                     stdin=parent_issue(issue_type="Widget"))
        code, data, _ = self.draft(payload)
        self.assertTrue(any(e["code"] == "bad_parent" for e in data["errors"]))
        self.run_cli("metadata", "store", "--tracker", "jira", "--scope", "AB-1", "--kind", "parent",
                     stdin=parent_issue())
        code, data, _ = self.draft(payload)
        self.assertEqual(code, 0, data)
        self.assertIn("parent: AB-1 | Epic | Reset email | In Progress", data["render"])


class ParentSearchTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config("""
tracker = "jira"
required = ["summary"]
parent_match_field = "customfield_10691"
parent_match_type = "Epic"
[defaults]
cloud_id = "acme.atlassian.net"
project_key = "PROJ"
[parent_ladder]
Task = ["Epic"]
[parent_project]
Epic = ["JET"]
Task = ["JET"]
Bucket = ["LPP"]
Widget = ["LPP"]
""")

    def test_configured_project_matches_the_type_ignoring_case(self):
        code, data, _ = self.run_cli("find-parent", "--query", "reset", "--type", "epic")
        self.assertEqual(code, 0, data)
        jql = data["descriptor"]["payload"]["jql"]
        self.assertIn("project = JET", jql)
        self.assertIn('issuetype = "epic"', jql)

    def test_search_limits_project_type_and_done_and_escapes_quotes(self):
        code, data, _ = self.run_cli("find-parent", "--query", 'say "hi"', "--type", "Epic")
        self.assertEqual(code, 0, data)
        payload = data["descriptor"]["payload"]
        self.assertEqual(
            payload["jql"],
            'project = JET AND issuetype = "Epic" AND statusCategory != Done AND text ~ "say  hi" ORDER BY updated DESC',
        )
        self.assertEqual(payload["maxResults"], 10)
        self.assertEqual(payload["fields"], ["summary", "status", "issuetype", "parent"])
        self.assertEqual(payload["cloudId"], "acme.atlassian.net")
        self.assertEqual(data["cap"], 10)
        self.assertEqual(data["descriptor"]["operation"], "jira.search_issues")

    def test_match_field_applies_only_to_the_match_type(self):
        _, epic, _ = self.run_cli("find-parent", "--query", "reset", "--type", "Epic", "--match", 'Edge "Cloud"')
        self.assertEqual(
            epic["descriptor"]["payload"]["jql"],
            'project = JET AND issuetype = "Epic" AND cf[10691] = "Edge  Cloud" AND statusCategory != Done AND text ~ "reset" ORDER BY updated DESC',
        )
        _, other, _ = self.run_cli("find-parent", "--query", "reset", "--type", "Bucket", "--match", "Edge")
        self.assertNotIn("cf[10691]", other["descriptor"]["payload"]["jql"])
        _, both, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--type", "Bucket", "--match", "Edge",
        )
        self.assertEqual(
            both["descriptor"]["payload"]["jql"],
            '((project = JET AND issuetype = "Epic" AND cf[10691] = "Edge") OR (project = LPP AND issuetype = "Bucket")) AND statusCategory != Done AND text ~ "reset" ORDER BY updated DESC',
        )

    def test_search_can_require_parent_keys(self):
        _, keys, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--parent-key", "EN-1", "--parent-key", "EN-2",
        )
        self.assertEqual(
            keys["descriptor"]["payload"]["jql"],
            'project = JET AND issuetype = "Epic" AND statusCategory != Done AND text ~ "reset" AND parent in (EN-1, EN-2) ORDER BY updated DESC',
        )

    def test_types_that_share_a_project_share_a_clause(self):
        _, data, _ = self.run_cli("find-parent", "--query", "reset", "--type", "Bucket", "--type", "Widget")
        self.assertEqual(
            data["descriptor"]["payload"]["jql"],
            'project = LPP AND issuetype in ("Bucket", "Widget") AND statusCategory != Done AND text ~ "reset" ORDER BY updated DESC',
        )

    def test_search_reports_when_the_cap_hides_further_hits(self):
        def issue(key):
            return {"key": key, "fields": {"summary": "Reset", "status": {"name": "Open"}}}

        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--result", "-",
            stdin={"issues": [issue("AB-1"), issue("AB-2")], "isLast": False, "total": 12},
        )
        self.assertEqual(code, 0, data)
        self.assertTrue(data["more"])
        self.assertEqual(data["shown"], [
            {"key": "AB-1", "summary": "Reset", "status": "Open"},
            {"key": "AB-2", "summary": "Reset", "status": "Open"},
        ])
        _, done, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--result", "-",
            stdin={"issues": [issue("AB-1")], "isLast": True, "total": 1},
        )
        self.assertFalse(done["more"])
        many = [issue("AB-%d" % n) for n in range(1, 13)]
        _, capped, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--result", "-",
            stdin={"issues": many, "isLast": True, "total": 12},
        )
        self.assertEqual(len(capped["shown"]), 10)
        self.assertTrue(capped["more"])

    def test_parent_type_lookup_has_no_text_and_is_not_capped_at_10(self):
        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic",
            "--parent-type", "Bucket", "--parent-type", "Widget",
        )
        self.assertEqual(code, 0, data)
        payload = data["descriptor"]["payload"]
        self.assertEqual(
            payload["jql"],
            'project = LPP AND issuetype in ("Bucket", "Widget") AND statusCategory != Done ORDER BY updated DESC',
        )
        self.assertNotIn("text ~", payload["jql"])
        self.assertNotIn("reset", payload["jql"])
        self.assertNotIn("parentType", payload["jql"])
        self.assertNotEqual(payload.get("maxResults"), 10)
        self.assertNotIn("maxResults", payload)
        self.assertNotEqual(data.get("cap"), 10)

    def test_parent_type_lookup_can_require_allow_listed_parents(self):
        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic",
            "--parent-type", "Bucket", "--parent-key", "EN-1", "--parent-key", "EN-2",
        )
        self.assertEqual(code, 0, data)
        payload = data["descriptor"]["payload"]
        self.assertEqual(
            payload["jql"],
            'project = LPP AND issuetype = "Bucket" AND statusCategory != Done AND parent in (EN-1, EN-2) ORDER BY updated DESC',
        )
        self.assertNotIn("text ~", payload["jql"])
        self.assertNotIn("maxResults", payload)

    def test_piped_parent_type_keys_constrain_the_child_query(self):
        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--match", "Edge",
            "--parent-type", "Bucket", "--result", "-",
            stdin={"issues": [{"key": "PR-%d" % n} for n in range(1, 13)], "isLast": True},
        )
        self.assertEqual(code, 0, data)
        payload = data["descriptor"]["payload"]
        self.assertEqual(
            payload["jql"],
            'project = JET AND issuetype = "Epic" AND cf[10691] = "Edge" AND statusCategory != Done '
            'AND text ~ "reset" AND parent in (PR-1, PR-2, PR-3, PR-4, PR-5, PR-6, PR-7, PR-8, PR-9, PR-10, PR-11, PR-12) '
            'ORDER BY updated DESC',
        )
        self.assertEqual(payload["maxResults"], 10)
        self.assertEqual(data["cap"], 10)
        self.assertNotIn("shown", data)
        self.assertNotIn("more", data)

    def test_a_partial_parent_type_page_is_not_turned_into_a_child_search(self):
        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--parent-type", "Bucket",
            "--result", "-",
            stdin={"issues": [{"key": "PR-1"}], "isLast": False, "nextPageToken": "more"},
        )
        self.assertEqual(code, 2, data)
        self.assertNotIn("descriptor", data)
        self.assertNotIn("text ~", json.dumps(data))
        self.assertNotIn("parent in", json.dumps(data))

    def test_empty_parent_type_lookup_does_not_search_children_unconstrained(self):
        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--parent-type", "Bucket",
            "--result", "-",
            stdin={"issues": [], "isLast": True},
        )
        self.assertEqual(code, 0, data)
        self.assertEqual(data.get("shown"), [])
        self.assertFalse(data.get("more"))
        blob = json.dumps(data)
        self.assertNotIn("text ~", blob)
        self.assertNotIn("reset", blob)
        self.assertNotIn("parentType", blob)
        descriptor = data.get("descriptor")
        if descriptor:
            self.assertIn("parent in", descriptor["payload"]["jql"])

    def test_malformed_parent_key_is_refused_before_a_query(self):
        code, data, _ = self.run_cli(
            "find-parent", "--query", "reset", "--type", "Epic", "--parent-key", "nope",
        )
        self.assertEqual(code, 2)
        self.assertNotIn("descriptor", data)


class ParentProjectTests(Base):
    def setUp(self):
        super().setUp()
        self.write_config(JIRA_TOML + """
[parent_ladder]
Task = ["Epic"]
[parent_project]
Task = ["JET"]
Epic = ["OTHER"]
""")
        self.run_cli("metadata", "store", "--tracker", "jira", "--scope", "OTHER-1", "--kind", "parent",
                     stdin=parent_issue(key="OTHER-1"))

    def test_create_project_must_be_one_configured_for_the_type(self):
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="OTHER-1"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["field"] == "project_key" and e["code"] == "bad_value" for e in data["errors"]))
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="OTHER-1", project_key="JET"))
        self.assertEqual(code, 0, data)

    def test_cross_project_parent_is_accepted_when_its_type_is_legal(self):
        code, data, _ = self.draft(jira_payload(issue_type="Task", parent="OTHER-1", project_key="JET"))
        self.assertEqual(code, 0, data)
        self.assertIn("parent: OTHER-1 | Epic | Reset email | In Progress", data["render"])


class RequiredForTests(Base):
    def missing(self, data):
        return {e["field"] for e in (data or {}).get("errors", []) if e["code"] == "required_missing"}

    def test_required_for_replaces_required_and_keeps_type_extras(self):
        base = JIRA_TOML.replace('forbid_empty = ["labels"]', "forbid_empty = []")
        self.write_config(base + """
[required_for]
widget = ["summary", "description", "issue_type"]
[required_by_type]
widget = ["customfield_9"]
""")
        payload = jira_payload(issue_type="Widget")
        payload.pop("labels")
        code, data, _ = self.draft(payload)
        self.assertEqual(code, 2)
        self.assertEqual(self.missing(data), {"customfield_9"})
        task = jira_payload(issue_type="Task")
        task.pop("labels")
        code, data, _ = self.draft(task)
        self.assertIn("labels", self.missing(data))

    def test_bug_extras_survive_a_replacement(self):
        base = JIRA_TOML.replace('forbid_empty = ["labels"]', "forbid_empty = []")
        self.write_config(base + """
[required_for]
bug = ["summary", "description", "issue_type"]
[required_by_type]
bug = ["customfield_10568", "customfield_10676"]
""")
        payload = jira_payload(issue_type="Bug")
        payload.pop("labels")
        code, data, _ = self.draft(payload)
        self.assertEqual(self.missing(data), {"customfield_10568", "customfield_10676"})

    def test_github_required_for_replaces_required(self):
        self.write_config("""
tracker = "github"
required = ["summary", "description", "labels"]
forbid_empty = []
enforce_templates = false
[required_for]
Bug = ["summary", "description"]
[defaults]
repo = "acme/widgets"
""", team="oss")
        code, data, _ = self.draft({"summary": "Fix crash", "description": "Broken.", "issue_type": "Bug"})
        self.assertEqual(code, 0, data)
        code, data, _ = self.draft({"summary": "Fix crash", "description": "Broken.", "issue_type": "Task"})
        self.assertEqual(code, 2)
        self.assertIn("labels", self.missing(data))


class AdapterContractTests(unittest.TestCase):
    """The same checks run against every registered adapter."""

    def adapters(self):
        sys.path.insert(0, str(TICKETER.parent))
        from adapters import ADAPTERS
        return ADAPTERS.values()

    def test_each_adapter_declares_the_interface(self):
        for adapter in self.adapters():
            with self.subTest(adapter=adapter.NAME):
                self.assertTrue(set(adapter.FIELDS.values()) <= {"str", "list", "object"})
                self.assertEqual(adapter.DRAFT_KEYS, set(adapter.FIELDS))
                self.assertTrue(set(adapter.DISPLAY_ORDER) <= adapter.DRAFT_KEYS)
                self.assertTrue(adapter.MERGE_LIST_KEYS <= adapter.DRAFT_KEYS)
                self.assertTrue(adapter.METADATA_KINDS)
                self.assertTrue(callable(adapter.find_parent))

    def test_scope_and_validation_handle_an_empty_draft(self):
        for adapter in self.adapters():
            with self.subTest(adapter=adapter.NAME):
                draft = {"operation": "create"}
                self.assertIsInstance(adapter.scope(draft), str)
                self.assertIsInstance(adapter.validate(draft, {}, None), list)

    def test_unsupported_metadata_kind_is_a_value_error_or_not_listed(self):
        for adapter in self.adapters():
            with self.subTest(adapter=adapter.NAME):
                self.assertNotIn("no-such-kind", adapter.METADATA_KINDS)
                with self.assertRaises(ValueError):
                    adapter.store_metadata({}, "no-such-kind", {}, "Task")

    def test_cli_metadata_kinds_come_from_the_adapters(self):
        proc = subprocess.run([sys.executable, str(TICKETER), "metadata", "store", "--help"],
                              text=True, capture_output=True, check=False)
        for adapter in self.adapters():
            for kind in adapter.METADATA_KINDS:
                self.assertIn(kind, proc.stdout)


class JiraBodyTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(TICKETER.parent))
        from adapters import jira
        self.jira = jira

    def test_task_items_become_real_task_list_with_ticks(self):
        body = "## Acceptance criteria\n- [ ] AC1: one `x`\n- [x] AC2: two\n"
        text, fmt = self.jira._body(body)
        self.assertEqual(fmt, "html")
        self.assertEqual(
            text,
            '<h2>Acceptance criteria</h2><ul data-type="task-list">'
            '<li data-type="task-item"><input type="checkbox"> AC1: one <code>x</code></li>'
            '<li data-type="task-item"><input type="checkbox" checked> AC2: two</li></ul>',
        )

    def test_html_is_escaped_and_fences_and_lists_convert(self):
        body = "a <b> & c\n\n* one\n* two\n\n```\n<x>\n```\n- [ ] AC1: go\n"
        text, _ = self.jira._body(body)
        self.assertIn("<p>a &lt;b&gt; &amp; c</p>", text)
        self.assertIn("<ul><li>one</li><li>two</li></ul>", text)
        self.assertIn("<pre><code>&lt;x&gt;</code></pre>", text)

    TABLE = (
        "| Finding ID | Match ID | Location |\n"
        "| --- | --- | --- |\n"
        "| 1 | abc | [a.js:7](https://github.com/o/r/blob/x/a.js#L7) |\n"
        "| 2 | - | b.js:9 |\n"
    )

    def test_a_table_becomes_an_html_table_with_a_header_row(self):
        text, fmt = self.jira._body("## Findings\n" + self.TABLE + "\n- [ ] AC1: go\n")
        self.assertEqual(fmt, "html")
        self.assertIn(
            "<table><thead><tr><th>Finding ID</th><th>Match ID</th><th>Location</th></tr></thead><tbody>"
            '<tr><td>1</td><td>abc</td><td><a href="https://github.com/o/r/blob/x/a.js#L7">a.js:7</a></td></tr>'
            "<tr><td>2</td><td>-</td><td>b.js:9</td></tr></tbody></table>",
            text,
        )
        self.assertNotIn("| ---", text)

    def test_text_around_a_table_is_kept_and_the_table_is_not_part_of_a_paragraph(self):
        text, _ = self.jira._body("before\n\n" + self.TABLE + "\nafter\n\n- [ ] AC1: go\n")
        self.assertIn("<p>before</p><table>", text)
        self.assertIn("</table><p>after</p>", text)

    def test_a_table_cell_escapes_html_and_keeps_an_escaped_pipe(self):
        body = "| A | B |\n| --- | --- |\n| <b> & c | web/a\\|b.js:7 |\n\n- [ ] AC1: go\n"
        text, _ = self.jira._body(body)
        self.assertIn("<td>&lt;b&gt; &amp; c</td><td>web/a|b.js:7</td>", text)

    def test_a_table_inside_a_fence_stays_code(self):
        text, _ = self.jira._body("```\n" + self.TABLE + "```\n- [ ] AC1: go\n")
        self.assertIn("<pre><code>| Finding ID", text)
        self.assertNotIn("<table>", text)

    def test_pipes_without_a_separator_row_stay_a_paragraph(self):
        text, _ = self.jira._body("a | b\nc | d\n\n- [ ] AC1: go\n")
        self.assertNotIn("<table>", text)
        self.assertIn("<p>a | b<br>c | d</p>", text)

    def test_description_without_task_items_stays_markdown(self):
        self.assertEqual(self.jira._body("## Context\nplain\n"), ("## Context\nplain\n", "markdown"))


PROFILE_TOML = """
tracker = "jira"
required = ["summary", "description", "issue_type", "labels", "customfield_10001", "customfield_10741"]
required_for = { "Sub-task" = ["summary", "description", "issue_type"] }
forbid_empty = []
[defaults]
cloud_id = "acme.atlassian.net"
project_key = "PROJ"
[profile]
team = "team-uuid"
qa_assignee = "qa-account"
project_manager = "pm-account"
product_domain = "Edge Experiences"
tech_domain = "Edge Cloud Platform (ECP)"
[sprint]
board_id = 448
name_prefix = "ECP - "
field = "customfield_10021"
issue_types = ["Story", "Task", "Bug"]
[summary]
pattern = '\\s*[^|\\s][^|]*\\|\\s*[^|\\s][^|]*(\\|\\s*[^|\\s][^|]*)?'
max_length = 120
guide = "Area | Subarea | Description, or service | Description."
exempt_types = ["Sub-task"]
"""
SPRINTS_RAW = {"values": [
    {"id": 12598, "name": "ECP - 2026S25", "state": "active"},
    {"id": 12601, "name": "Backend - AdminX 26Q4S26", "state": "active"},
    {"id": 12500, "name": "ECP - 2026S24", "state": "closed"},
]}


class ProfileSprintSummaryBase(Base):
    def setUp(self):
        super().setUp()
        self.write_config(PROFILE_TOML)

    def payload(self, **over):
        base = {"summary": "BE | auth | Send reset email", "description": TASK_BODY, "issue_type": "Task",
                "labels": ["auth-flow"], "sprint": "backlog"}
        base.update(over)
        return base

    def store_sprints(self, raw=SPRINTS_RAW):
        return self.run_cli("metadata", "store", "--tracker", "jira", "--scope", "PROJ",
                            "--kind", "sprint", "--input", "-", stdin=raw)


class ProfileTests(ProfileSprintSummaryBase):
    def test_profile_fills_create_and_team_is_set_by_a_follow_up_edit(self):
        _, drafted, _ = self.draft(self.payload())
        i = drafted["id"]
        code, data, _ = self.run_cli("submit", "--draft", i, "--confirm", i)
        self.assertEqual(code, 0, data)
        extra = data["descriptor"]["payload"]["additional_fields"]
        self.assertNotIn("customfield_10001", extra)
        self.assertEqual(extra["customfield_10741"], [{"accountId": "qa-account"}])
        self.assertEqual(extra["customfield_10940"], {"accountId": "pm-account"})
        self.assertEqual(extra["customfield_12409"], {"value": "Edge Experiences"})
        follow = data["follow_up"][0]
        self.assertEqual(follow["operation"], "jira.edit_issue")
        self.assertEqual(follow["payload"]["fields"], {"customfield_10001": "team-uuid"})
        self.assertIn("customfield_10001", data["readback"]["payload"]["fields"])

    def test_subtask_never_gets_team(self):
        _, drafted, _ = self.draft({"summary": "BE | auth | Do the thing", "description": "One sentence.",
                                    "issue_type": "Sub-task", "parent": "PROJ-1"})
        i = drafted["id"]
        code, data, _ = self.run_cli("submit", "--draft", i, "--confirm", i)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["follow_up"], [])
        self.assertNotIn("customfield_10001", data["descriptor"]["payload"].get("additional_fields", {}))

    def test_placeholder_and_unknown_profile_keys_are_config_errors(self):
        self.write_config(PROFILE_TOML.replace('team = "team-uuid"', 'team = "REPLACE_ME"'))
        code, data, _ = self.draft(self.payload())
        self.assertEqual(code, 4)
        self.assertTrue(any(e["code"] == "placeholder" for e in data["errors"]))
        self.write_config(PROFILE_TOML.replace('tech_domain = ', 'tech_stack = '))
        code, data, _ = self.draft(self.payload())
        self.assertEqual(code, 4)
        self.assertTrue(any(e["code"] == "bad_profile_key" for e in data["errors"]))

    def test_profile_is_not_applied_to_an_update(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "labels": ["auth-flow"]})
        self.assertEqual(code, 0, data)
        self.assertNotIn("fields", record_draft(self, data["id"]))

    def test_context_reports_missing_profile_keys(self):
        self.write_config(PROFILE_TOML.replace('qa_assignee = "qa-account"\n', ""))
        code, data, _ = self.run_cli("context", "--issue-type", "Task")
        self.assertEqual(code, 0)
        self.assertEqual(data["profile_missing"], ["qa_assignee"])
        self.assertEqual(data["profile"]["team"], "team-uuid")


def record_draft(test, draft_id):
    return json.loads((Path(test.env["TICKETER_CACHE"]) / "drafts" / (draft_id + ".json")).read_text())["draft"]


class SprintTests(ProfileSprintSummaryBase):
    def test_eligible_type_must_say_current_or_backlog(self):
        code, data, _ = self.draft(self.payload(sprint=None))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "required_missing" and e["field"] == "sprint" for e in data["errors"]))

    def test_type_outside_the_sprint_list_needs_no_answer(self):
        code, data, _ = self.draft({"summary": "BE | auth | Plan the rollout", "description": "One sentence.",
                                    "issue_type": "Epic", "project_key": "PROJ", "sprint": None})
        self.assertFalse(any(e.get("field") == "sprint" for e in data.get("errors", [])))

    def test_backlog_sends_no_sprint(self):
        _, drafted, _ = self.draft(self.payload())
        i = drafted["id"]
        code, data, _ = self.run_cli("submit", "--draft", i, "--confirm", i)
        self.assertEqual(code, 0, data)
        self.assertNotIn("customfield_10021", data["descriptor"]["payload"]["additional_fields"])

    def test_current_needs_the_sprint_list_then_resolves_by_prefix(self):
        code, data, _ = self.draft(self.payload(sprint="current"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "sprint_unknown" for e in data["errors"]))
        need = [n for n in data["needs"] if n["kind"] == "sprint"][0]
        self.assertEqual(need["operation"], "jira.list_board_sprints")
        self.assertEqual(need["payload"]["boardId"], 448)
        self.assertEqual(need["payload"]["state"], "active")
        code, data, _ = self.store_sprints()
        self.assertEqual(code, 0, data)
        code, drafted, _ = self.draft(self.payload(sprint="current"))
        self.assertEqual(code, 0, drafted)
        self.assertIn("ECP - 2026S25", drafted["render"])
        i = drafted["id"]
        code, data, _ = self.run_cli("submit", "--draft", i, "--confirm", i)
        self.assertEqual(data["descriptor"]["payload"]["additional_fields"]["customfield_10021"], 12598)

    def test_two_matching_active_sprints_are_ambiguous(self):
        self.store_sprints({"values": [{"id": 1, "name": "ECP - A", "state": "active"},
                                       {"id": 2, "name": "ECP - B", "state": "active"}]})
        code, data, _ = self.draft(self.payload(sprint="current"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "sprint_ambiguous" for e in data["errors"]))

    def test_no_matching_active_sprint_is_refused(self):
        self.store_sprints({"values": [{"id": 3, "name": "Other team", "state": "active"}]})
        code, data, _ = self.draft(self.payload(sprint="current"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "sprint_not_found" for e in data["errors"]))

    def test_sprint_is_refused_on_update_and_unknown_values_are_refused(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "sprint": "current"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_value" for e in data["errors"]))
        code, data, _ = self.draft(self.payload(sprint="someday"))
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_value" for e in data["errors"]))

    def test_bad_sprint_config_is_a_config_error(self):
        self.write_config(PROFILE_TOML.replace('field = "customfield_10021"', 'field = "sprint"'))
        code, data, _ = self.draft(self.payload())
        self.assertEqual(code, 4)
        self.assertTrue(any(e["field"] == "field" for e in data["errors"]))

    def test_context_asks_for_the_sprint_list_only_for_eligible_types(self):
        code, data, _ = self.run_cli("context", "--issue-type", "Epic")
        self.assertFalse(data["sprint"]["eligible"])
        self.assertFalse(any(n["kind"] == "sprint" for n in data["needs"]))

    def test_storing_sprints_does_not_hide_the_project_metadata_needs(self):
        self.store_sprints()
        code, data, _ = self.draft(self.payload())
        self.assertEqual(code, 0, data)
        self.assertTrue(any(n["kind"] == "issue-types" for n in data["needs"]))

    def test_context_shows_the_resolved_sprint_once_cached(self):
        code, data, _ = self.run_cli("context", "--issue-type", "Story")
        self.assertFalse(data["sprint"]["cached"])
        self.assertEqual(data["sprint"]["current"], None)
        self.assertTrue(any(n["kind"] == "sprint" for n in data["needs"]))
        self.store_sprints()
        code, data, _ = self.run_cli("context", "--issue-type", "Story")
        self.assertTrue(data["sprint"]["eligible"])
        self.assertEqual(data["sprint"]["current"], {"id": 12598, "name": "ECP - 2026S25"})


class TitleTests(ProfileSprintSummaryBase):
    def test_title_must_have_two_or_three_pipe_segments(self):
        for bad in ["Send reset email", "BE | ", "BE | | Send"]:
            with self.subTest(summary=bad):
                code, data, _ = self.draft(self.payload(summary=bad))
                self.assertEqual(code, 2)
                self.assertTrue(any(e["code"] == "summary_format" for e in data["errors"]))

    def test_two_and_three_segment_titles_pass(self):
        for good in ["liveunit-service | Spike: evaluate oxlint", "BE | Mediator | MQTT reconnect loop"]:
            with self.subTest(summary=good):
                code, data, _ = self.draft(self.payload(summary=good))
                self.assertEqual(code, 0, data)

    def test_length_limit_and_exempt_types(self):
        code, data, _ = self.draft(self.payload(summary="BE | x | " + "y" * 120))
        self.assertTrue(any(e["code"] == "summary_too_long" for e in data["errors"]))
        code, data, _ = self.draft({"summary": "no pipes here", "description": "One sentence.",
                                    "issue_type": "Sub-task", "parent": "PROJ-1"})
        self.assertFalse(any(e.get("code") == "summary_format" for e in data.get("errors", [])))

    def test_bad_regex_is_a_config_error(self):
        self.write_config(re.sub(r"pattern = .*", "pattern = '['", PROFILE_TOML))
        code, data, _ = self.draft(self.payload())
        self.assertEqual(code, 4)
        self.assertTrue(any(e["field"] == "pattern" for e in data["errors"]))


if __name__ == "__main__":
    unittest.main()


CANDIDATE_TOML = PROFILE_TOML + """
[parent_ladder]
Story = ["Epic"]
Task = ["Epic"]
Bug = ["Epic"]
Epic = ["Project", "Initiative"]
[parent_project]
Epic = ["PROJ"]
Project = ["LPP"]
Initiative = ["LPP"]
"""


def search_page(issues, last=True, token=None):
    page = {"issues": issues, "isLast": last}
    if token:
        page["nextPageToken"] = token
    return page


class CandidateTests(ProfileSprintSummaryBase):
    def setUp(self):
        super().setUp()
        self.write_config(CANDIDATE_TOML)

    def store(self, kind, raw, scope="PROJ", *extra):
        return self.run_cli("metadata", "store", "--tracker", "jira", "--scope", scope, "--kind", kind,
                            *extra, "--input", "-", stdin=raw)

    def candidates(self, kind="epic", *extra):
        return self.run_cli("candidates", "--kind", kind, *extra)

    def cache_file(self, scope, kind):
        suffix = {"epic": "--epics", "roadmap": "--roadmap"}[kind]
        return Path(self.env["TICKETER_CACHE"]) / "metadata" / ("jira-%s%s.json" % (scope, suffix))

    def test_without_a_cache_candidates_asks_for_the_team_epic_read(self):
        code, data, _ = self.candidates("epic", "--query", "reset")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["source"], "tracker")
        need = data["needs"][0]
        self.assertEqual(need["operation"], "jira.search_issues")
        self.assertIn('cf[10001] = "team-uuid"', need["payload"]["jql"])
        self.assertIn("issuetype = Epic", need["payload"]["jql"])
        self.assertIn("statusCategory != Done", need["payload"]["jql"])
        self.assertIn("--kind epic", need["then"])
        self.assertIn("--config", need["then"])

    def test_cached_epics_are_ranked_by_summary_overlap(self):
        self.store("epic", search_page([
            parent_issue("PROJ-1", "Epic", "Auth reset email flow"),
            parent_issue("PROJ-2", "Epic", "Billing invoices"),
            parent_issue("PROJ-3", "Epic", "Reset password screen"),
        ]))
        code, data, _ = self.candidates("epic", "--query", "reset email")
        self.assertEqual(code, 0, data)
        self.assertEqual(data["source"], "cache")
        self.assertEqual([row["key"] for row in data["shown"]], ["PROJ-1", "PROJ-3", "PROJ-2"])
        self.assertEqual(data["matches"], 2)
        self.assertEqual(data["total"], 3)
        self.assertEqual(data["needs"], [])

    def test_candidates_respect_the_limit_and_say_more_exists(self):
        self.store("epic", search_page([parent_issue("PROJ-%d" % n, "Epic", "Thing %d" % n) for n in range(1, 4)]))
        code, data, _ = self.candidates("epic", "--limit", "2")
        self.assertEqual(len(data["shown"]), 2)
        self.assertTrue(data["more"])

    def test_pages_are_stored_together_and_the_list_is_complete_on_the_last(self):
        code, first, _ = self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "One")], last=False,
                                                       token="tok-2"))
        self.assertEqual(code, 0, first)
        self.assertTrue(first["more"])
        self.assertEqual(first["next"]["payload"]["nextPageToken"], "tok-2")
        self.assertIn("--page next", first["next"]["then"])
        partial = json.loads(self.cache_file("PROJ", "epic").read_text())
        self.assertNotIn("issues", partial)
        self.assertNotIn("fetched_at", partial)
        code, data, _ = self.candidates("epic")
        self.assertEqual(data["source"], "tracker")

        code, second, _ = self.store("epic", search_page([parent_issue("PROJ-2", "Epic", "Two")]), "PROJ",
                                     "--page", "next")
        self.assertEqual(code, 0, second)
        self.assertNotIn("more", second)
        code, data, _ = self.candidates("epic", "--query", "two")
        self.assertEqual(data["source"], "cache")
        self.assertEqual([row["key"] for row in data["shown"]], ["PROJ-2", "PROJ-1"])

    def test_a_next_page_without_a_first_page_is_refused(self):
        code, data, _ = self.store("epic", search_page([parent_issue("PROJ-2", "Epic", "Two")]), "PROJ",
                                   "--page", "next")
        self.assertEqual(code, 2)
        self.assertIn("first page", json.dumps(data))

    def test_an_expired_cache_asks_for_a_fresh_read(self):
        self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "One")]))
        path = self.cache_file("PROJ", "epic")
        data = json.loads(path.read_text())
        data["fetched_at"] = time.time() - 5 * 3600
        path.write_text(json.dumps(data))
        code, out, _ = self.candidates("epic")
        self.assertEqual(out["source"], "tracker")

    def test_refresh_reads_the_tracker_even_with_a_fresh_cache(self):
        self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "One")]))
        code, out, _ = self.candidates("epic", "--refresh")
        self.assertEqual(out["source"], "tracker")
        self.assertEqual(len(out["needs"]), 1)

    def test_a_cache_built_for_another_team_is_not_used(self):
        self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "One")]))
        self.write_config(CANDIDATE_TOML.replace('team = "team-uuid"', 'team = "other-team"'))
        code, out, _ = self.candidates("epic")
        self.assertEqual(out["source"], "tracker")

    def test_roadmap_items_come_from_their_own_cache(self):
        code, out, _ = self.candidates("roadmap")
        self.assertIn("LPP", out["needs"][0]["payload"]["jql"])
        self.assertIn("issuetype in (Project, Initiative)", out["needs"][0]["payload"]["jql"])
        self.store("roadmap", search_page([parent_issue("LPP-5", "Project", "Edge rollout")]))
        code, out, _ = self.candidates("roadmap", "--query", "rollout")
        self.assertEqual(out["source"], "cache")
        self.assertEqual(out["shown"][0]["key"], "LPP-5")

    def test_story_accepts_a_cached_team_epic_without_a_parent_read(self):
        self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "Reset email")]))
        code, data, _ = self.draft({"summary": "BE | auth | Send reset email", "description": TASK_BODY,
                                    "issue_type": "Story", "labels": ["auth-flow"], "sprint": "backlog",
                                    "parent": "PROJ-1"})
        self.assertEqual(code, 0, data)
        self.assertIn("parent: PROJ-1 | Epic | Reset email | In Progress", data["render"])

    def test_story_parent_outside_the_cache_still_needs_a_read(self):
        self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "Reset email")]))
        code, data, _ = self.draft({"summary": "BE | auth | Send reset email", "description": TASK_BODY,
                                    "issue_type": "Story", "labels": ["auth-flow"], "sprint": "backlog",
                                    "parent": "PROJ-99"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "parent_unread" for e in data["errors"]))

    def test_waiver_lets_a_ladder_type_go_without_a_parent(self):
        code, data, _ = self.draft({"summary": "BE | auth | Send reset email", "description": TASK_BODY,
                                    "issue_type": "Task", "labels": ["auth-flow"], "sprint": "backlog",
                                    "parent_waiver": "No epic exists for the reset flow yet"})
        self.assertEqual(code, 0, data)
        self.assertIn("parent: none (waiver: No epic exists for the reset flow yet)", data["render"])

    def test_waiver_with_a_parent_is_refused(self):
        self.store("epic", search_page([parent_issue("PROJ-1", "Epic", "Reset email")]))
        code, data, _ = self.draft({"summary": "BE | auth | Send reset email", "description": TASK_BODY,
                                    "issue_type": "Task", "labels": ["auth-flow"], "sprint": "backlog",
                                    "parent": "PROJ-1", "parent_waiver": "none"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_value" and e["field"] == "parent_waiver" for e in data["errors"]))

    def test_waiver_on_a_type_off_the_ladder_is_refused(self):
        code, data, _ = self.draft({"summary": "BE | auth | Odd thing", "description": TASK_BODY,
                                    "issue_type": "Feature", "labels": ["auth-flow"],
                                    "parent_waiver": "no epic"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["code"] == "bad_value" and e["field"] == "parent_waiver" for e in data["errors"]))

    def test_waiver_is_refused_on_update(self):
        code, data, _ = self.draft({"operation": "update", "key": "PROJ-5", "issue_type": "Task",
                                    "parent_waiver": "no epic"})
        self.assertEqual(code, 2)
        self.assertTrue(any(e["field"] == "parent_waiver" for e in data["errors"]))

    def test_epic_under_a_cached_roadmap_project_is_accepted(self):
        self.store("roadmap", search_page([parent_issue("LPP-5", "Project", "Edge rollout")]))
        code, data, _ = self.draft({"summary": "BE | auth | Reset flow", "description": TASK_BODY,
                                    "issue_type": "Epic", "labels": ["auth-flow"], "parent": "LPP-5"})
        self.assertEqual(code, 0, data)
        code, data, _ = self.run_cli("submit", "--draft", data["id"], "--confirm", data["id"])
        self.assertEqual(code, 0, data)
        self.assertEqual(data["descriptor"]["payload"]["parent"], "LPP-5")
        self.assertEqual(data["descriptor"]["payload"]["issueTypeName"], "Epic")

