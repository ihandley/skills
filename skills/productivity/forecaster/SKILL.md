---
name: forecaster
description: Forecast a likely date (50%) and a due date (85%) per epic, simulating the whole epic chain from your saved weekly Pace.
disable-model-invocation: true
compatibility: Requires Python 3.11+
metadata:
  author: ian.handley
---

# Forecaster

`forecaster.py` does all the arithmetic. It never touches the network or a credential. You gather inputs and report what it prints.

Run `python3 <this-skill>/forecaster.py <cmd>`. `queries pace --inputs <file>` and `queries scope --key <key> [--inputs <file>]` print the Jira searches to run; `forecast --inputs <file> [--percentiles 50,70,95]` does the arithmetic (default levels 50,85). It prints one JSON object. Exit 2 means a refusal; report the message and stop. Exit 3 means Python is too old. Dates are counted in items. A file that still carries story points (`unit` of `points`, `remaining_points`, or `points_field`) is refused: report the message, which says to drop those keys and rerun with items.

## Inputs file (JSON)

- `epic`: the epic key.
- `remaining_items`: open leaf tickets left on the epic.
- `start_date`: ISO date the work starts. It is the Start date written back to Jira.
- `capacity_share`: `[low, high]`, the fraction of Pace this work gets. Default `[1, 1]`. Assumed, not measured.
- `assignee`: whose Pace to read (needed by `queries`).
- `as_of`: ISO date, the Forecast date. The 12 whole weeks before its Monday are the window; holiday weeks stay in as zero. Required with `jira_results_file` (`forecast` refuses without it, and `inputs check` asks for it), so a rerun reads the same weeks. Expiry counts from it; without `as_of` (saved `history`) it is today.
- `jira_results_file`: saved raw results of the `queries` search, relative to the inputs file. Builds Pace when `history` is absent.
- `history`: weekly Pace, a list of `{"week": "YYYY-MM-DD", "points": N}`. The key stays `points`; the value is an item count. Or `history_file`: path to that list, relative to the inputs file. Saved history needs `unit` set to `items`. Without it the forecast refuses: report the message, which says to check each week is an item count and set `unit`. Pace built from `jira_results_file` does not need the marker.
- `scope_file`: saved Jira search results (`{"issues": [...]}`) from `queries scope`. Optional `initiative`. When set, `forecast` adds a `scope` block: epic order proposed from Blocks links (blocker first), `remaining_items` per epic (open leaf tickets), `not_in_the_dates_items` (a total, and per epic row; tickets in Testing or Ready for Test), `hours_estimate` and `ticket_hours` when a description has an Hours estimate block, and `warnings` (Blocks cycles). `remaining_items` may then be omitted. An epic in the dated set with no child tickets is refused: report the message, which names the epic, quotes its hours estimate when it has one, and says to split it into tickets first. No date is given.
- `epic_order`: optional list of epic keys. Overrides the proposed order; show the proposal and ask the user to confirm or change it.
- `december_factor`: number above 0. Multiplies Pace for weeks that start in December only. Assumed, not measured.
- `freezes`: list of `{"start", "end", "name"?}` ISO dates, inclusive. They constrain the production cutover only, never epic dates. Assumed, not measured.
- `soak_weeks`: whole weeks between an epic finishing and production cutover. When unset, `production` has no date and its `note` says so; report that.
- `sprints`: `true` when the plan should show sprints. Makes `inputs check` ask for the two below. Leave unset for no sprint view.
- `sprint_weeks`, `sprint_start`: sprint length in whole weeks and an ISO date a sprint starts on (any past sprint's first day; not after `start_date`). Set both or neither. With them, `forecast` adds `likely_sprint`, `due_sprint` and `sprints` (per level) to the top level and each chain row, each `{number, start, end}`, and `sprint_cadence`. The calendar dates are unchanged. Without them the output has no sprint keys.
- `seed`: integer. The same seed and inputs give identical output.
- `trials`, `expiry_days`: optional. Defaults 10000 and 28. Expiry is the Forecast date plus `expiry_days`.

Dates are stored: `start_date`, `as_of`, every `history` week, and `saved_on` (stamped by `inputs set`), all ISO. Keep them so a backtest can be added later.

## Flow

The skill is user-invoked. The argument is an optional initiative or epic key. Never ask a question `inputs check` did not report.

1. Pick the inputs file (default `forecaster-inputs.json` in the workspace; reuse the one the user names).
2. With a key argument, run `python3 <this-skill>/forecaster.py inputs set --inputs <file> epic=<key>` (use `initiative=<key>` when it is an initiative; run `queries scope --key <key>` and set `scope_file`). The scope is now known; do not ask for it. When `inputs set` changes `epic` or `initiative` from a different saved key, it drops the scope-dependent inputs tied to the old key (`remaining_points`, `remaining_items`, `scope_file`, `epic_order`, and the other scope key) and keeps Pace history, `jira_results_file`, `as_of`, `assignee` and the rest. Rerun `queries scope --key <key>` and set `scope_file` again. Setting the same key again changes nothing. With no argument and no saved scope, ask which initiative or epics to plan, then `inputs set` the answer.
3. Run `inputs check --inputs <file>`. It prints `{"complete", "missing": [{"key", "question"}]}`. Ask the user exactly the `question` of each missing item, nothing else, then save each answer with `inputs set --inputs <file> key=value ...` (value is JSON when it parses, else text; dates are `YYYY-MM-DD`). `set` keeps every other key, including hand edits, and prints the remaining gaps. Repeat until `complete` is true. `inputs check` reports `scope`, `remaining` and `pace`; `inputs set` takes the stored names, so save the answers as follows: `scope` as `epic=<key>` or `initiative=<key>`; `remaining` as `remaining_items=<n>`; `pace` as `jira_results_file=<path>` (then `as_of`, `assignee` as asked). `start_date` and `assignee` are stored under their own names. Answers to optional factors (capacity share, December speed, freezes, soak, seed) are saved the same way when the user volunteers them; do not interview for them.
4. The user may edit the file by hand at any time. Tell them its path. A rerun with a complete file asks nothing: go straight to the Steps below.

## Unit

The unit is items: finished leaf tickets per week, and open leaf tickets remaining. Output states `unit` as `items`. History values stay under the `points` key. Say that the dates are in items when you report them. Story points are retired (ADR 0006). Do not convert an hours estimate into items.

## Hours estimate

A description may carry a size, and only a size:

```
Hours estimate
Min: 4
Likely: 8
Max: 16
```

`forecast` copies it onto the epic as `hours_estimate`, and onto `ticket_hours` for a child ticket that has the block. `render` prints them in a Size section and says they do not set the dates. Leave them out of the dates. An epic with no child tickets is refused even when the block is present.

## Scope from Jira

`python3 <this-skill>/forecaster.py queries scope --key <initiative-or-epic>` prints Jira search operations (including `description`; `queries pace` and `queries scope` emit the same `{operation: jira.search_issues, payload}` shape). Run them with the Atlassian tool, merge the issues into one JSON file and set `scope_file`. The script never calls Jira.

## Steps

1. Build or read the inputs file. If Pace is not saved yet, run `queries pace`, run each emitted operation through the Atlassian tool (all pages, with changelog), save the raw results, and set `jira_results_file`. The script never calls Jira. Jira truncates the changelog it expands on a search: for any issue whose `changelog.total` exceeds the histories returned, fetch its remaining changelog pages and merge them into `changelog.histories` before saving. `forecast` refuses an incomplete changelog and names the ticket.
2. Run `forecast`. Never invent history. Empty history is refused: tell the user, do not guess a date.
3. Report `likely_date` (date by which 50% of runs finish), `due_date` (date by which 85% of runs finish), `expiry` and `refresh_trigger`. A single date is not a forecast.

## Epic chain

With `scope_file` and no `epic` or `remaining_items`, `forecast` runs every epic in order inside each trial (ADR 0004). `chain` has one row per epic, in order: `likely_date` (50%), `due_date` (85%) and `dates` (every level asked for). Each is a percentile of that epic's cumulative finish date across whole runs, never a sum of per-epic percentiles, and a later epic is never earlier than the one before. The top-level dates are the last epic's. Report each epic's pair. With `epic` set or no `scope_file`, you get the single-epic forecast. An `epic` that is not in the saved scope is refused (exit 2); rerun `queries scope` for it or clear `epic` to forecast the chain. `epic_order` may not repeat a key.

## Calendar and assumptions

`capacity_share` accepts a range `[low, high]` or one number (0 < low <= high <= 1). `forecast` prints `assumptions`: one entry per factor in use, each labelled "assumed, not measured". Repeat that label wherever you report the factor. `production` (top level and per chain row) holds `likely_date`, `due_date`, `dates` and `note`: epic finish plus `soak_weeks`, moved to the first day after any freeze it falls in.

## Pace rules

A ticket counts as one item in the week (Monday start) it first entered Testing, Ready for Test, Ready to Release, Released or Done, from the status changelog. Canceled never counts. Epics never count (the Pace query asks for `issuetype`). Parents of sub-tasks are skipped. A ticket with no story points still counts. Short or volatile history also adds a warning. Report every warning. A warning that trials hit the 520 week cap means Pace is too low for the remaining work: say the dates are not a forecast.

## Render the plan

`python3 <this-skill>/forecaster.py render --forecast <forecast.json> --prose <prose.json>` prints Confluence-ready markdown: a dates table (Likely date, Due date per epic), a Size section when an hours estimate was read (it says the estimates do not set the dates), a Sprints section (each epic's sprint for both dates, only when the forecast has a sprint cadence), a Production cutover section (per epic production dates when `soak_weeks` is set, else the no-soak note; kept apart from epic finish dates), the four prose sections, how the dates were built, assumptions (each "assumed, not measured"), data-quality warnings and the expiry with its refresh trigger. Due date is stated as the date by which 85% of runs finish.

`prose.json` holds `deferred_scope`, `waits_outside_the_plan`, `risks` and `asks_of_manager` (each a string or list of strings) and an optional `title`. Write them from the interview, never invent them. A missing or empty section is refused (exit 2) and named; ask the user for it and rerun. Save the output to a local file for review.

## Write the Start date and the Due date back to Jira

Only after the planner confirms. The script never calls Jira (ADR 0005); it prints edit descriptors and you run them. The edit sets each epic's Start date (`customfield_10015`) to the saved `start_date`, and its Jira `duedate` to its Due date (85%), never the Likely date. The confirmation code covers both fields.

1. Save the `forecast` output to a file. Run `python3 <this-skill>/forecaster.py writeback --forecast <file> prepare` before asking anything. It prints the `edits` (epic, start_date, duedate) and the `code` that covers exactly those edits. Keep that `code`.
2. Show the user the edits and ask: write these start dates and due dates to Jira? Run nothing else yet.
3. Only on an explicit yes, run `writeback --forecast <file> emit --confirm <code>` with the same `code` from step 1. Never run `prepare` again after the approval. `emit` refuses (exit 2) when the code does not match the current file. If it refuses, or the forecast file changed, redo `prepare`, show the new edits and ask again.
4. Run each descriptor with `editJiraIssue` (`jira.edit_issue` in the ticketer `references/tool-map.md`; fill `<cloud_id>`). On no or silence, stop. Never invent a code.
