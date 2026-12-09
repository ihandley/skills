## What it does

Forecaster gives you a Likely date and a Due date for each epic in a chain, simulated from your own saved weekly Pace. The agent gathers the inputs and talks to you. A script does all the arithmetic, never touches the network, and never holds a credential.

The constraint is that every date is a Forecast, not an estimate. Pace is a count of items, the leaf tickets finished per week, read from history. The Likely date is the date by which half of the simulated runs finish. The Due date is the date by which 85% of them finish. Both the saved start date and the Due date are written to Jira, and only after you confirm. A Forecast carries an expiry and a refresh trigger, and a single date is never reported alone. Empty history is refused, so the agent never guesses a date. An hours estimate in a ticket description is shown as a size and never turned into a date. An epic with no child tickets gets no date. Any factor you assume, such as a Capacity share, a December factor or a freeze, is labelled assumed, not measured wherever it appears.

## When to reach for it

Type `/forecaster`, and the agent will not reach for it. You can pass an initiative or epic key as the argument.

Reach for it when you need dates for an epic or a chain of epics, backed by your own throughput rather than a gut estimate, or when you need a plan to hand to a manager. It asks only the questions your saved inputs file still leaves open, and a rerun with a complete file asks nothing. It is the wrong tool for sizing a single ticket or for reporting what already shipped.

## Common questions

**Where do my answers live?**
In an inputs file, `forecaster-inputs.json` in the workspace by default. You can edit it by hand at any time, and the agent tells you its path.

**Where does Pace come from?**
From the leaf tickets you finished each week over the 12 whole weeks before the as-of date, read from the Jira status changelog. A ticket counts once, in the week it first reached Testing, Ready for Test, Ready to Release, Released or Done. Holiday weeks stay in as zero. A ticket counts whether or not it has story points.

Saved weekly history from an older run is refused unless the inputs file sets `unit` to `items`. Those values were story points before the change, so the file has to be checked and marked first.

**What happened to story points?**
They are retired. A saved inputs file that still carries them is refused, and the agent tells you to drop those keys and rerun with items. An hours estimate written in a description is shown as a size. It does not move a date.

**What is Capacity share?**
The fraction of your Pace one body of work gets, given as a range or one number. It is assumed, not measured.

**How is a chain of epics handled?**
Every epic runs in order inside each simulated run, so a later epic is never earlier than the one before. Each date is a percentile across whole runs, never a sum of per-epic percentiles. Epic order is proposed from Blocks links, and you confirm or change it.

**Can the plan show sprints?**
Yes. Save a sprint length in weeks and a date a sprint starts on. Each epic's Likely and Due dates are then also reported as the sprint they fall in, and the plan gains a Sprints section. The calendar dates do not move, and with no sprint inputs the output is the same as before. The agent asks for the cadence when you say you want sprints, and asks for the missing value when only one of the two is saved.

**Does it write to Jira?**
The Start date and the Due date, and only after you confirm. The Start date is the day you said the work starts. The agent shows the list of edits first. A confirmation code ties the write to the exact dates you saw, so a stale code is refused.

**What if an epic has no tickets under it?**
It gets no date. The agent shows the hours estimate when the description has one, and asks you to split the epic into tickets first.

**Does it need credentials?**
No. It prints the Jira searches and edits, and the agent runs them with its own Atlassian tool.

**What Python does it need?**
3.11 or newer. On an older interpreter it exits and names the problem.

**Can I get a plan document?**
Yes. It renders Confluence-ready markdown with a dates table, deferred scope, waits outside the plan, risks, asks of your manager, assumptions, warnings and the expiry. It refuses a missing section, and the agent asks you for it instead of inventing one.

## It's working if

- The agent asks only for inputs your file lacks, and nothing on a complete rerun.
- Each epic gets a Likely date and a Due date, plus the expiry and refresh trigger.
- With a sprint cadence saved, each epic also shows the sprint of each date.
- Every assumed factor is labelled assumed, not measured.
- Warnings about short history are reported, not dropped.
- With no history, the agent tells you so and gives no date.
- An epic with no child tickets gets a size, when one was written, and no date.
- Nothing is written to Jira until you say yes to the listed Start dates and Due dates.
