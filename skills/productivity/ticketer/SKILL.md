---
name: ticketer
description: >-
  Create or update a ticket (Jira, GitHub Issues) with team rules enforced by a CLI. Use when the user
  asks to file, open, or edit a ticket, bug, or issue. Not for reading, searching, commenting on, or
  transitioning tickets; use the tracker's own tools for those.
compatibility: Requires Python 3.11+
metadata:
  author: ian.handley
---

# Ticketer

`ticketer.py` owns validation, the confirm gate, the search descriptor, and the payload. You converse with the user and run the tracker tool call it emits. It never touches the network or credentials. Do not build a tracker payload yourself and do not skip a step.

Run `python3 <this-skill>/ticketer.py <command>`. Every command prints one JSON object. If it exits 3, the interpreter is too old: rerun with the command it prints. Do not work around it.

Issue type names live in the provider config. This procedure uses parent ladder and parent allow-list for whatever those tables contain.

## Steps

1. **Locate.** `ticketer.py locate`. If `config_exists` is false, the directory is unmapped and there is no default. Ask the user which provider config to use (`providers` lists them) or whether to create one. To create one, run `ticketer.py init --provider <name> --tracker <jira|github>`, fill every `REPLACE_ME` with values the user gives you, and have them review it. Then save the choice with `ticketer.py map add --path <dir> --provider <name>`. Add `--remote owner/repo` to match by git remote instead. Never invent ids, keys, or field values. Done when `config_exists` is true, or the user has stopped.

2. **Resolve the issue type and read the context.** Ask for the issue type when the user has not named one. Then run `ticketer.py context --issue-type <type>`. It returns the profile and any `profile_missing` keys, the `required` fields, the template headings, the title rules, the sprint state, and the parent types allowed. Run each entry in `needs` per [references/tool-map.md](references/tool-map.md) and pipe the raw result into its `then` command. If `profile_missing` is not empty, stop and tell the user which profile keys to set in the config. A GitHub provider has no parent ladder. A config error that names `parent_ladder`, `parent_allow`, `parent_project`, `parent_match_field`, or `parent_match_type` on GitHub is reported and stops the filing. A Jira config with no parent ladder keeps today's parent behavior. Done when the issue type is known and the context has been read.

3. **Resolve the parent** when the issue type is a key on the parent ladder and this is a create, or an update that sets `parent`. An update that leaves the parent alone skips this step. A type that is not a key on the parent ladder skips it too.
   - A parent key the person already gave is the parent. Skip the search. The draft in step 5 reads it and checks it. When that draft returns a parent read in `needs`, run it per [references/tool-map.md](references/tool-map.md), pipe the raw result into the `then` command, and draft again. A refusal is the answer: report it.
   - **Parent type Epic (Story, Task, and Bug in the default ladder).** Run `ticketer.py candidates --kind epic --query "<summary, or the person's words when there is no summary yet>"`. It lists the open Epics of the profile team, cached. When it returns `needs`, run each per [references/tool-map.md](references/tool-map.md), pipe the raw result into its `then` command, and run `candidates` again. Show `shown` (key, summary, status). When `more` is true, say more Epics exist. Propose the best match and still ask. The person confirms the key, or picks another from `shown`, or says none fits.
   - **Parent type Project or Initiative (Epic in the default ladder).** Same flow with `ticketer.py candidates --kind roadmap --query "..."`. The roadmap is the open Projects and Initiatives in their configured projects.
   - **No epic fits.** Do not choose for the person. Offer the two options and let them pick:
     - Create an Epic. Ask for its summary and fields. Settle its parent with the roadmap flow above, then draft and confirm the Epic on its own (steps 4 to 8). Once it is verified, draft the child with the new Epic's key.
     - File with no epic. Ask why no epic fits. The reason goes in the draft as `parent_waiver`, with no `parent`. The confirm line shows `parent: none (waiver: ...)`. A waiver is an exception to the every-ticket-has-an-epic rule, so the person must have chosen it in this conversation.
   - **Other ladder types** (any type not covered above). Use the search below.
   - When every legal parent type has a parent allow-list, ask which key. Read each allow-listed issue and use its summary. When the person's words contain that summary, propose the key and still ask. Done when they name one key.
   - When the legal parent types split into a type that is not a key on the parent ladder and a type that is a key whose own parents are allow-listed, ask whether the work is a committed roadmap deliverable or internal. The person answers; the wording of the request does not. Roadmap searches the type that is not a ladder key. Internal searches the ladder-key type and passes the allow-listed parent keys as `--parent-key`.
   - When the only legal parent type is itself a ladder key, and that key's own legal parents split the same way, ask the same question. Roadmap passes `--parent-type` for the type that is not a ladder key. Internal passes `--parent-type` for the ladder-key type and the allow-listed keys as `--parent-key`.
   - Otherwise search the legal parent types in their configured projects, with no classification question.
   - When `parent_match_field` applies to the type being searched, pass `--match` with the draft's value for that field, or the provider default when the draft has none yet. When that search returns nothing, search again without `--match`, show those hits, and ask. Keep the value already chosen.
   - The search text is the summary when one exists, otherwise the phrasing the person used to ask for the ticket.
   - `ticketer.py find-parent --query TEXT --type TYPE [--match VALUE] [--parent-key KEY ...] [--parent-type TYPE ...]` emits a tracker query. Without `--parent-type`, run `descriptor` and pipe the raw result to the same command with `--result -`. Show `shown` (key, summary, status), at most `cap`. When `more` is true, say that more matches exist. A hit whose own status is not Done stays in the result when its parent is Done. The query already hides Done hits. Leave the parent's status out of the query. With `--parent-type`, the first query searches those types in their configured projects, with `statusCategory != Done`, no text, and no cap of 10. Pass `--match` on that command when the child type is `parent_match_type`; the lookup does not apply it. Run `descriptor`, and pass `nextPageToken` back until the tracker reports no further hits. Do not ask the person to narrow. Pipe one JSON object of every issue and no `nextPageToken` to the same command with `--result -`. That emits one child query: the requested types, the text, the match field, `statusCategory != Done`, cap 10, and `parent in` every returned key. No keys means there are no child hits. Do not search the children without that parent constraint. Pipe the child result without `--parent-type` to read `shown` and `more`. The cap and `more` apply to those child hits, not to the legal parent keys.
   - One hit is placed on the draft. The person still confirms before anything is filed. Several hits: the person picks. None: search the next parent level, then ask before creating. Create only issue types that are keys on the parent ladder. A type that appears only as a legal parent is not created.
   - A created parent is its own draft and its own confirm. Its parent is settled first. File on each yes. One parent is stored. When the work belongs to two deliverables, the person picks the one parent.
   - Done when a parent key is chosen, or the person has stopped. The draft in step 5 is what checks the read.


4. **Collect.** Gather fields for the ticket being drafted, after its parent is known. The profile supplies Team, QA Assignee, Project Manager, Product Domain, and Tech Domain. Do not ask for them. When that issue type has a `required_for` list, that list replaces `required`. `required_by_type` still adds its fields. Ask for anything else missing. When the context says the type is sprint-eligible and the person has not said, ask: **current sprint or backlog?** The answer goes in the draft as `"sprint": "current"` or `"sprint": "backlog"`. For a description, use the section headings from the context's `template_headings`. Write the summary to the title rules in the context (`summary.pattern` and `summary.guide`). Set `project_key` to a project listed for that type in `parent_project` when the table has one. If adjacent work or follow-ons are plausible, ask which to include before drafting. Done when every field the draft will require is known.

5. **Draft.** Pipe the fields as JSON on stdin: `ticketer.py draft`. Keys are listed in the adapter (`adapters/jira.py`, `adapters/github.py`) as `DRAFT_KEYS`. Use `"operation": "update"` with `"key"` to edit. Include `issue_type` when an update sets `parent`.
   - Exit 2 with `errors`: fix them and draft again. Report a parent that cannot be read. The validator's answer stands.
   - `needs` lists tracker calls to make first. Run each per [references/tool-map.md](references/tool-map.md), pipe the raw result into the `then` command, then draft again.
   - Done when the draft exits 0.

6. **Confirm.** Show `render` to the user verbatim and ask: **Proceed? (yes / no / edit)**. The parent line shows the parent's key, issue type, summary, and status name. `edit` returns to step 5. `no` stops. When this ticket is later in a chain, `no` leaves tickets already filed and you report their keys. Only a `yes` from the user in this conversation permits step 7. A single search hit is not filed by itself.

7. **Submit.** `ticketer.py submit --draft <id> --confirm <id>`. Execute `descriptor` with the tool the tool map names. Then run each `follow_up` entry in order, with the key the create returned. If no tool is available, say so and stop. Done when the tracker calls have returned.

8. **Verify.** Run the `readback` operation (substitute the key or number the create returned) and pipe its result to `ticketer.py verify --draft <id> --result -`. Report the `ref` to the user. On `mismatches`, tell the user exactly what differs and stop the chain. A created parent is verified before the child is drafted. Then repeat from step 2 for the child.

## Hard rules

- Never run `submit` before the user said yes to the rendered draft.
- Never edit a draft file, cache file, or config to get past a refusal. Report the refusal.
- A new `yes` is needed after any change to the draft.
- Write every acceptance criterion as `AC<n>: ...`, one per line, numbered from AC1 with no gaps, repeats, or zero-padding. On Jira each line is also a checkbox item (`- [ ] AC1: ...`), and a ticked one is `- [x] AC1: ...`. `submit` sends a description with checkbox items as HTML task-list items with `contentFormat: html`, so Jira renders real checkboxes. Markdown would store `[x]` as literal text. The same conversion turns a markdown table (a header row, a `| --- |` separator row, then rows) into a real HTML table. Never write checkboxes or tables to Jira as markdown yourself. To tick an AC on an existing ticket, draft an update with the full description. The draft refuses `ac_not_numbered`, `ac_out_of_sequence`, or `ac_not_checkbox` otherwise.
- With no parent ladder, `ticketer.py find-parent --query <text>` still emits today's parent search.
- Team, QA Assignee, Project Manager, Product Domain, and Tech Domain come from the `[profile]` table. Never ask for them and never type them into a draft. Team is set by a `follow_up` edit after the create, never on the create itself. Sub-tasks never get Team.
- A sprint is `current` or `backlog` on every sprint-eligible create. `current` resolves to the one active sprint whose name starts with the config's `name_prefix`. Two matches or none is refused, not guessed.
- Title rules come from the config `[summary]` table. The draft refuses a title that does not match `summary.pattern`. Do not hard-code a title format in this procedure.

The gate stops a skipped confirmation. It cannot stop an agent that fabricates the token. A host approval prompt on the tracker tool is the only hard guarantee.
