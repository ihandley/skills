# Glossary

Shared language for these skills. Add a term when a skill would otherwise spend a paragraph on a name that should be one word.

## Language

**Workflow**:
One repeating way a person gets a result, as they actually do it, including the tools and the hand steps.
_Avoid_: Process, routine

**Friction**:
Motion or attention that neither changes the result nor stops a bad outcome.
_Avoid_: Waste, inefficiency, control

**Control**:
A step that exists to stop a bad outcome.
_Avoid_: Check, gate, friction

**Redirect**:
The boundary at which another skill is the right reviewer.
_Avoid_: Handoff

**Release**:
Your decision that a control you perform is no longer worth its cost.
_Avoid_: Delete, remove, accept

**Quick**:
A friction change that uses tools already present. Removing or reordering steps counts.
_Avoid_: Day-1, quick win

**Overhaul**:
A friction change that replaces a tool, or adds a tool that is not present.
_Avoid_: Structural, rewrite

**Context**:
One ordered list of work with a single active item, and its own name while it is open. It may name the repo it is about.
_Avoid_: Instance, stepper instance, session

**Lease**:
A session's hold on one context. One context has one lease, and a session may hold several.
_Avoid_: Lock, owner

**Session**:
One chat with the agent.
_Avoid_: Sitting, conversation, context

**Paused**:
An open context with its reminders off.
_Avoid_: Blocked, held

**Reminder**:
The one sentence a hook shows for the active item.
_Avoid_: Brief, status

**Brief**:
What is done, what is left, what is blocked, and where the active item sits.
_Avoid_: Reminder, status

**Complete**:
A context in which every item is verified or cancelled, and at least one item is verified.
_Avoid_: Done, closed

**Closed**:
A context that has been archived and has no lease.
_Avoid_: Complete, deleted

**Sitting**:
One review of a queue, from capture until its ledger is done.
_Avoid_: Session, week

**Queue**:
Which pull requests are in this sitting, and in what order.
_Avoid_: Inbox, backlog

**Backlog**:
Open pull requests older than this sitting, kept outside the ledger.
_Avoid_: Queue

**Ledger**:
The context for one sitting.
_Avoid_: Queue, tracker

**Walk**:
One pass over a pull request.
_Avoid_: Review

**Outcome**:
How a walk ended. A review was posted, the walk finished with nothing to post, or the walk is unfinished. qpre writes it as one line, and the loop reads only that line.
_Avoid_: Done, status

**Strike**:
The user's decision that the active item is finished.
_Avoid_: Done, outcome

**Clean**:
A walk that finished with nothing to post.
_Avoid_: Empty, approved

**Unfinished**:
A walk left before it was posted or clean.
_Avoid_: Pending, paused

**Parent ladder**:
The issue types allowed as the parent of a given issue type.
_Avoid_: Hierarchy, parent rules

**Parent allow-list**:
The only issue keys that satisfy a parent type.
_Avoid_: Catalog, enabler list

**Document**:
An existing Markdown or plain-text file supplied by path. A shorter version does not have to be easier for a person to skim.
_Avoid_: Outward draft, AI-generated doc

**Outward draft**:
Slack, email, Jira, Confluence, or pull-request text being drafted or rewritten in the conversation.
_Avoid_: Document

**Signal**:
A fact, decision, condition, obligation, or instruction the next reader would get wrong without. A trigger phrase in a skill description is signal too.
_Avoid_: Meaning, content, behavior

**Padding**:
History, motive, restatement, or transition whose removal leaves the signal in place.
_Avoid_: Noise, fluff, prose

**Rule walk**:
Compressor's accept: an ordered list of rules run against a candidate. It stops at the first rule with a defect and returns every defect of that rule. Not a qpre Walk.
_Avoid_: Check, grade

**Defect**:
One instance of a failed rule, with its rule, file, and span.

**Leftover**:
A prose sentence the script could not classify as an obligation. The agent decides whether it is padding.

**Obligation**:
A listed unit whose text must survive or be quoted: a fenced block, list item, table row, heading, or a sentence that gives an order, holds inline code or an absolute URL, or that the script cannot classify.
_Avoid_: Meaning, content

**Quote**:
The surviving sentence a dropped obligation points at. It proves the sentence exists, not that the obligation moved.
_Avoid_: Meaning, content

**Candidate**:
A proposed replacement for a document, held until it is accepted.
_Avoid_: Draft, rewrite

**Chunk**:
One step of a confirmed plan that the driver writes.
_Avoid_: Sub-step, task

**Portion**:
One explanation of the immediate gap in understanding, ending in a stop.
_Avoid_: Lesson, chunk

**Building**:
The chunk loop: a numbered plan, the confirm, then one chunk at a time.
_Avoid_: Implementing, coding mode

**Level**:
How much scaffolding a concept gets: Familiar, Learning, or Explore. Nudge, Pointer, and Full answer are escalation steps, not levels.
_Avoid_: Mastery, grade, escalation level

**Gap**:
A turn on a concept that took more than a nudge. Not a level.
_Avoid_: Miss, failure

**Solid**:
A turn on a concept the driver got right unassisted. Not a level.
_Avoid_: Pass, mastered

**Tooling**:
A language or a tool. Its level is read from the driver's event history.
_Avoid_: Stack, tech

**Repo concept**:
Something the system in front of you does. Its level lives in that repo's journal.
_Avoid_: Domain concept, feature

**Fade**:
How a repo concept's level moves after a chunk.
_Avoid_: Promote, decay

**Thread**:
The subject the journal is in the middle of.
_Avoid_: Topic, context

**Pace**:
Items one person finished per week, read from history. The count is of items, not story points.
_Avoid_: Velocity, throughput, speed, points per week

**Item**:
A leaf ticket. It is the unit of Pace and of remaining work. Epics and parents of sub-tasks are not items.
_Avoid_: Story, card, issue

**Capacity share**:
The fraction of pace one body of work gets, given as a range.
_Avoid_: Allocation, focus factor

**Likely date**:
The date by which half of the simulated runs finish.
_Avoid_: Estimate, target, 50% date

**Start date**:
The date the work starts. It is written to the tracker with the Due date.
_Avoid_: Likely date, kickoff

**Due date**:
The date by which 85% of the simulated runs finish. It is written to the tracker with the Start date.
_Avoid_: Deadline, commitment, 85% date

**Forecast**:
A dated range with a probability and an expiry. A single date is not a forecast.
_Avoid_: Estimate, plan, prediction

**Hours estimate**:
A three-point estimate in hours (minimum, most likely, maximum) written into a ticket description. It describes size. It never produces a date.
_Avoid_: PERT hours, story points, forecast
