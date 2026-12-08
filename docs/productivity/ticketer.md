## What it does

Ticketer creates or updates a ticket in Jira or GitHub Issues while a CLI enforces your team's rules. The agent gathers the details and talks to you. The CLI checks the draft against your team config, shows you exactly what will be filed, and hands back the call to make.

The constraint is that the agent cannot file without your confirmation of the exact rendered draft. The CLI refuses a required field left empty, a malformed label, a missing template section, a description that repeats its acceptance criteria, acceptance criteria that are not numbered `AC1`, `AC2`, and so on in order, and a value the tracker does not allow. It never contacts the tracker or holds credentials. The agent runs the tracker call with its own tools.

## When to reach for it

Type `/ticketer`, or the agent reaches for it when you ask to file, open, or edit a ticket, bug, or issue.

Reach for it when the ticket must follow team rules: required fields, labels, a parent ladder, an issue-type template. It is the wrong tool for reading, searching, commenting on, or transitioning a ticket. Use the tracker's own tools for those.

## Common questions

**Where do team rules live?**
In provider configs in `~/.config/ticketer/`, named by provider: `jira.toml`, `github.toml`. `~/.config/ticketer/mappings.toml` maps a directory, a git remote, or both to one of them. The longest matching path wins, and a remote entry applies only when no path matches. An entry can carry an `overrides` table for a repo, labels, or extra fields. A `.ticketer/team` file in a repository still works and wins over the mappings.

**What happens in a directory that is not mapped?**
Nothing is filed and there is no default. The agent asks which provider config to use, or whether to create one with `ticketer.py init`. It saves the answer with `ticketer.py map add`, so it does not ask again.

**Can a field be required for only one issue type?**
Yes. List the fields under `[required_by_type]` in the team config, keyed by issue type, for example `Bug = ["customfield_10568"]`. They apply on top of `required`, and the match ignores case. A `[required_for]` entry replaces `required` for that issue type. `required_by_type` still adds its fields.

**Where does the parent ladder live?**
In the Jira provider config, next to the parent allow-list. A Jira config with no parent ladder keeps the previous parent behavior.

**Where do Team, QA Assignee, Project Manager, and the domains come from?**
From the `[profile]` table in the Jira provider config. The agent fills them into every create, so you are not asked for them. `ticketer.py context --issue-type <type>` lists any profile key that is not set.

**How does it pick the sprint?**
The `[sprint]` table names a board, a name prefix (for example `ECP - `), the sprint field, and the issue types that need a sprint answer. On an eligible create the agent asks "current sprint or backlog?". For `current`, it reads the board's active sprints once, keeps the one whose name starts with the prefix, and caches it for the same time as the other tracker metadata. Two matches or none stops the filing.

**Why is Team set after the ticket is created?**
Jira rejects Team on create. The skill creates the ticket, then runs one edit to set Team. Sub-tasks inherit Team from their parent, so they never get one.

**How are titles checked?**
The `[summary]` table holds a regex that the whole title must match, an optional maximum length, and a guide line. The draft refuses a title that does not match. The guide is printed for the agent to write to. Exempt issue types skip both checks.

**How does it pick the parent epic?**
For a Story, Task, or Bug, the agent runs `candidates --kind epic`. That lists the open Epics of your profile team. Tech Domain does not narrow it. The list is cached for `[epics] cache_hours` (4 by default). The agent ranks it by the words in the summary and shows you a short list. For an Epic's parent, the same thing runs with `--kind roadmap` over the open Projects and Initiatives.

**What if no epic fits?**
The agent offers two choices and does not pick one for you. You can create an Epic, which gets its own confirm. Or you can file with a `parent_waiver`, which is a written reason and no parent. The confirm line then shows `parent: none (waiver: ...)`. A waiver is an exception to the rule that every ticket has an epic, so use it only when you choose it.

**What does the confirm line show for a parent?**
The parent's key, issue type, summary, and status name. Nothing is filed until you say yes.

**What happens in a GitHub-mapped directory?**
Filing is unchanged. A GitHub config cannot carry a parent ladder, and a GitHub-mapped directory does not inherit one.

**Which trackers work?**
Jira and GitHub Issues. Each is a small adapter, so another tracker is an added module.

**Does it need credentials?**
No. It emits an operation and a payload. The agent needs a tracker tool, such as the Atlassian MCP or the `gh` CLI.

**What Python does it need?**
3.11 or newer. On an older interpreter it exits with the exact command to rerun under a newer one.

**Is the confirmation gate a security control?**
No. It stops an agent that forgets to ask. An agent set on bypassing it could fabricate the token. A host approval prompt on the tracker tool is the hard guarantee.

**What does verify check?**
After the ticket is filed, the agent reads it back and the CLI compares the fields to the draft. A dropped component or label shows up as a mismatch. Free-text description content is checked only for being non-empty, since trackers re-render it.

## It's working if

- The agent shows you a rendered draft and waits for a yes before anything is filed.
- When a parent ladder applies, that draft shows the parent's key, issue type, summary, and status name.
- A Story, Task, or Bug is linked to an Epic from the team's cached list. No parent search runs for it unless the cache is empty or stale.
- A parent that is not in the cached list is read on its own. That read is one tracker call.
- Asking for `candidates` with a fresh cache makes no tracker call.
- A search that has to sit under a parent type still shows at most 10 matches, with a note when more matches exist.
- A GitHub-mapped directory files as it does today.
- A draft missing a required field comes back with a specific error, and the agent fixes it instead of filing anyway.
- An eligible create asks "current sprint or backlog?" before it drafts, and the confirm line shows the sprint name.
- A new Jira ticket is created first and Team is set by a follow-up edit, so Team is on the ticket after filing.
- A title that does not match the configured title format is refused before the confirm screen.
- Labels reach the tracker in lowercase kebab-case.
- A description with acceptance criteria that skip a number, repeat one, or lack the `AC<n>:` prefix comes back with `ac_out_of_sequence` or `ac_not_numbered`, and the agent fixes it instead of filing anyway.
- After filing, the agent reports the ticket reference and either confirms the fields match or names the one that does not.
