#!/usr/bin/env python3
"""CLI tests for `forecaster.py render`. Forecast JSON in, markdown out; no Jira."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

FORECASTER = Path(__file__).resolve().parents[1] / "forecaster.py"
SECTIONS = ("deferred_scope", "waits_outside_the_plan", "risks", "asks_of_manager")

FIXTURES = Path(__file__).resolve().parent / "fixtures"
INPUTS = {
    "initiative": "LV-1", "scope_file": str(FIXTURES / "scope_search.json"), "start_date": "2026-11-23",
    "as_of": "2026-11-18", "capacity_share": [0.5, 0.7], "december_factor": 0.6, "seed": 7, "trials": 500,
    "history": [{"week": "2026-09-07", "points": 4}, {"week": "2026-09-14", "points": 8}],
    "unit": "items",
}


def real_forecast(*extra, **over) -> dict:
    """Real `forecast` output for the scope fixture, never a hand-built dict."""
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "i.json"
        path.write_text(json.dumps({**INPUTS, **over}))
        r = subprocess.run([sys.executable, str(FORECASTER), "forecast", "--inputs", str(path), *extra],
                           capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


FORECAST = real_forecast()
PROSE = {
    "title": "LVCore K8s plan",
    "deferred_scope": "Multi-region failover is deferred.",
    "waits_outside_the_plan": ["Platform team must provision the cluster.", "Security review."],
    "risks": "Pace is based on two weeks.",
    "asks_of_manager": "Protect half my time for January.",
}


class RenderCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def render(self, forecast=None, prose=PROSE):
        (self.dir / "f.json").write_text(json.dumps(forecast or FORECAST))
        (self.dir / "p.json").write_text(json.dumps(prose))
        return subprocess.run(
            [sys.executable, str(FORECASTER), "render", "--forecast", str(self.dir / "f.json"),
             "--prose", str(self.dir / "p.json")],
            capture_output=True, text=True,
        )

    def ok(self, **kw):
        r = self.render(**kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout


class TestSprintSection(RenderCase):
    CADENCE = {"sprint_weeks": 2, "sprint_start": "2026-11-09"}

    def test_no_sprint_section_without_cadence(self):
        self.assertNotIn("Sprint", self.ok())

    def test_sprint_row_per_epic(self):
        f = real_forecast(**self.CADENCE)
        out = self.ok(forecast=f)
        self.assertIn("| Epic | Likely sprint | Due sprint |", out)
        for row in f["chain"]:
            likely, due = row["likely_sprint"], row["due_sprint"]
            self.assertIn(f"| {row['epic']} | Sprint {likely['number']} ({likely['start']} to {likely['end']}) "
                          f"| Sprint {due['number']} ({due['start']} to {due['end']}) |", out)
        self.assertIn("Sprints are 2 weeks long, counted from 2026-11-09.", out)

    def test_single_epic_gets_one_sprint_row(self):
        f = real_forecast(epic="LV-1", remaining_items=30, scope_file=None, **self.CADENCE)
        self.assertIn(f"| LV-1 | Sprint {f['likely_sprint']['number']} (", self.ok(forecast=f))

    def test_dates_table_unchanged_by_sprints(self):
        self.assertIn("| Epic | Likely date | Due date |", self.ok(forecast=real_forecast(**self.CADENCE)))


class TestDatesTable(RenderCase):
    def test_one_row_per_epic_with_likely_and_due(self):
        out = self.ok()
        self.assertIn("| Epic | Likely date | Due date |", out)
        for row in FORECAST["chain"]:
            self.assertIn(f"| {row['epic']} | {row['likely_date']} | {row['due_date']} |", out)
        self.assertEqual([r["epic"] for r in FORECAST["chain"]], ["LV-12", "LV-10", "LV-11"])

    def test_single_epic_forecast_gets_one_row(self):
        f = real_forecast(epic="LV-1", remaining_items=30, scope_file=None)
        out = self.ok(forecast=f)
        self.assertIn(f"| LV-1 | {f['likely_date']} | {f['due_date']} |", out)

    def test_title_used(self):
        self.assertTrue(self.ok().startswith("# LVCore K8s plan\n"))


class TestProse(RenderCase):
    def test_four_sections_with_text(self):
        out = self.ok()
        for heading in ("## Deferred scope", "## Waits outside the plan", "## Risks", "## Asks of the manager"):
            self.assertIn(heading, out)
        self.assertIn("Multi-region failover is deferred.", out)
        self.assertIn("- Platform team must provision the cluster.", out)
        self.assertIn("- Security review.", out)

    def test_missing_section_refused_by_name(self):
        for name in SECTIONS:
            prose = {k: v for k, v in PROSE.items() if k != name}
            r = self.render(prose=prose)
            self.assertEqual(r.returncode, 2, name)
            self.assertIn(name, r.stderr)
            self.assertEqual(r.stdout, "")

    def test_empty_section_refused(self):
        for empty in ("", "   ", [], [" "]):
            r = self.render(prose={**PROSE, "risks": empty})
            self.assertEqual(r.returncode, 2, repr(empty))
            self.assertIn("risks", r.stderr)


class TestHowBuilt(RenderCase):
    def test_states_remaining_pace_order_and_review_date(self):
        out = self.ok()
        section = out.split("## How the dates were built")[1].split("\n## ")[0]
        self.assertIn("Remaining work: 5 items", section)  # 1 + 2 + 2 open tickets in the fixture
        self.assertIn("6 items per week", section)  # mean of 4 and 8
        self.assertIn("LV-12, LV-10, LV-11", section)
        self.assertIn("2026-12-16", section)  # as_of + 28 days
        self.assertIn("Not in the dates: 1 items", section)  # LV-10 story in Testing


class TestSingleEpicTesting(RenderCase):
    def test_single_epic_uses_its_own_testing_total(self):
        # LV-10 has 1 ticket in Testing; LV-11 has none.
        f11 = real_forecast(epic="LV-11")
        self.assertNotIn("Not in the dates", self.ok(forecast=f11))
        f10 = real_forecast(epic="LV-10")
        self.assertIn("Not in the dates: 1 items", self.ok(forecast=f10))

    def test_chain_uses_the_aggregate(self):
        self.assertIn("Not in the dates: 1 items", self.ok())


class TestProduction(RenderCase):
    def test_soak_set_renders_production_dates_apart_from_epic_dates(self):
        f = real_forecast(soak_weeks=2)
        out = self.ok(forecast=f)
        self.assertIn("## Production cutover", out)
        section = out.split("## Production cutover")[1].split("\n## ")[0]
        for row in f["chain"]:
            p = row["production"]
            self.assertIn(f"| {row['epic']} | {p['likely_date']} | {p['due_date']} |", section)
        self.assertNotIn("| Epic | Likely date | Due date |", section)

    def test_soak_unset_renders_the_no_soak_note(self):
        f = real_forecast()
        out = self.ok(forecast=f)
        section = out.split("## Production cutover")[1].split("\n## ")[0]
        self.assertIn(f["production"]["note"], section)
        self.assertNotIn("| ---", section)

    def test_single_epic_production(self):
        f = real_forecast(epic="LV-10", soak_weeks=1)
        out = self.ok(forecast=f)
        self.assertIn(f"| LV-10 | {f['production']['likely_date']} | {f['production']['due_date']} |", out)


class TestLabels(RenderCase):
    def test_due_date_is_the_85_percent_date(self):
        out = self.ok()
        self.assertIn("Due date: the date by which 85% of runs finish.", out)
        self.assertIn("Likely date: the date by which 50% of runs finish.", out)

    def test_assumptions_labelled(self):
        out = self.ok()
        self.assertIn("capacity_share", out)
        self.assertEqual(out.count("assumed, not measured"), 2)
        self.assertIn("december_factor", out)

    def test_warnings_expiry_and_trigger_present(self):
        out = self.ok()
        self.assertIn("Short history", out)
        self.assertNotIn("LV-105", out)
        self.assertIn("Expires 2026-12-16", out)
        self.assertIn("Rerun when the expiry date passes", out)

    def test_no_warnings_says_none(self):
        f = {**FORECAST, "warnings": [], "unpointed": [], "scope": {**FORECAST["scope"], "warnings": []}}
        self.assertIn("No data-quality warnings.", self.ok(forecast=f))

    def test_no_em_or_en_dashes_even_from_prose(self):
        out = self.ok(prose={**PROSE, "risks": "One \u2014 two \u2013 three."})
        self.assertNotIn("\u2014", out)
        self.assertNotIn("\u2013", out)


class TestUnitAndRealForecast(RenderCase):
    def test_hours_estimate_is_shown_beside_the_dates(self):
        f = json.loads(json.dumps(FORECAST))
        f["scope"]["epics"][0]["hours_estimate"] = {"min": 4, "likely": 8, "max": 16}
        f["scope"]["epics"][0]["ticket_hours"] = [{"ticket": "LV-121", "min": 1, "likely": 2, "max": 3}]
        out = self.ok(forecast=f)
        self.assertIn("## Size", out)
        self.assertIn("They do not set the dates", out)
        self.assertIn("| Ticket | Min | Likely | Max |", out)
        self.assertIn("| --- | --- | --- | --- |", out)
        self.assertIn("| LV-12 | 4 | 8 | 16 |", out)
        self.assertIn("| LV-121 | 1 | 2 | 3 |", out)
        self.assertIn(f"| LV-12 | {f['chain'][0]['likely_date']} | {f['chain'][0]['due_date']} |", out)

    def test_items_unit_named_and_parked_items_counted(self):
        f = real_forecast("--unit", "items")
        out = self.ok(forecast=f)
        section = out.split("## How the dates were built")[1].split("\n## ")[0]
        self.assertIn("Remaining work: 5 items", section)
        self.assertIn("items per week", section)
        self.assertIn("Not in the dates: 1 items", section)

    def test_renders_real_forecast_output_for_a_single_epic(self):
        f = real_forecast(epic="LV-10", scope_file=None, remaining_items=60, soak_weeks=2)
        out = self.ok(forecast=f)
        self.assertIn(f"| LV-10 | {f['likely_date']} | {f['due_date']} |", out)
        self.assertIn(f["expiry"], out)

    def test_bad_forecast_file_refused(self):
        r = self.render(forecast={"nope": 1})
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
