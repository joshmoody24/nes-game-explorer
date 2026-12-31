# Code Review Constitution

Use these rules to plan, self-review or review a change. Check the change
against each section, and cite each finding by its section number, for example
"3.7 Coupling". For the whole program, every few days and before a big change of
the rules, use [COMPLEXITY.md](COMPLEXITY.md).

## 0 Terms

### 0.1 Simple

One concept. Not twisted together with other concepts. The opposite of complex.
An archaic synonym of simple is "simplex."

### 0.2 Complex

Multiple concepts braided together. The opposite of simple.

### 0.3 Easy

Familiar or convenient. It is not the opposite of complex.

### 0.4 Interface

Everything a caller must know to use a module. Type signature, errors, side
effects, and docs.

### 0.5 Author

Who wrote a code change. Human or agent. The same rules apply to both unless
explicitly stated otherwise.

### 0.6 Quality

A high quality code change behaves correctly, does not behave incorrectly, and
is easy to understand, observe, and change.

### 0.7 Risk

How likely a change is to go wrong, multiplied by how bad it would be.

## 1 Purpose

### 1.1 Purpose of code review

The purpose of code review is to ensure quality and to spread knowledge of the
codebase.

### 1.2 Author responsibility

The author carries the burden of proof. Before asking for a review, the author
is confident the code change is high quality and has already handled the
concerns a reviewer would raise. The criteria in this document should be
referenced at both the beginning and end of the development lifecycle.

Before it lands on main, the author has the change reviewed with fresh eyes, by
a reviewer with no part in writing it, against this document, and fixes or
answers each finding. After all of a round's fixes are done, a new fresh
reviewer reviews the whole diff again. Once a review of the final diff finds
nothing blocking (8.2), the author lands it.

## 2 Scope

### 2.1 Change justification

Functionality is an asset, but code is a liability. Before developing, question
the original ask. Is the need clear? Perhaps an elegant solution or workaround
is hiding in plain sight. Sometimes no change is best. Problems that can be
solved by deleting code are the easiest to justify.

### 2.2 Root causes

Fixes should address the root cause and eliminate the entire class of bugs. If
fixing the root cause is out of scope, this should be called out explicitly.
Assuming the root cause is insufficient; root causes should be identified via
the scientific method by testing mutually exclusive, collectively exhaustive
hypotheses.

### 2.3 Refactoring

Code can't be flexible in every direction, and it's hard to guess which
directions will be needed. When a change doesn't fit the existing design,
refactor first so that it does, then make the change. A change forced into the
wrong design is a hack. This is wrong, even if it works. A refactor shouldn't
change behavior; instead, change behavior in a follow up. Refactors need a
bigger payoff and more scrutiny than other change types.

### 2.4 Completeness

A change should fulfill all the requirements, or document the plan to finish the
requirements in a future change. This documentation should live in the code as a
TODO to ensure it is discoverable, and it should explicitly state how promptly
the TODO should be addressed.

A TODO is only for work this change can't do, such as removing a compatibility
path once no old run is read any more. If the work can be done in this change,
do it now. A TODO states what remains, why it has to wait, and the date it is
due, with enough context for someone other than the author to finish it.

In self-review, check that each deferred requirement has a TODO beside the
affected code that meets this bar, and that no TODO defers work this change
could do.

## 3 Design

### 3.1 Simplicity

Systems should be as simple as possible, meaning that unrelated concepts should
not be tied together. Immutable values are simpler than state, since state
braids values and time. For the same reason, functions are simpler than methods.
Declarative data manipulation is simpler than imperative loops, because
imperative code braids what to do and how to do it.

### 3.2 Names

One concept should have exactly one name. Use plain, precise terms. Different
concepts should be named such that they cannot be accidentally conflated. Taking
the time to find the best word is one of the most valuable things a software
engineer can spend time on.

### 3.3 Modules

Good modules encapsulate decisions and shield the outside world from significant
burden. A module's interface should be simple compared to its implementation,
and the implementation should not have to be read to use it correctly. The
interface includes errors and documentation. If possible, errors should be
defined out of existence.

Encapsulating necessary complexity (e.g., performance optimizations) is almost
as good as eliminating it.

### 3.4 Layers of abstraction

Layers of abstraction should be clearly separated, and skipping them is not
allowed. The business logic layer should read almost like plain English, and be
understandable even to a non-technical person.

Entry points should be thin and call shared domain logic.

Inability to split a big change into a stack of small ones is evidence that
something is messy in the system's layers.

### 3.5 Generality

Design interfaces around the general concept, not just the immediate need. A
slightly general interface is often simpler than one fitted exactly to its first
caller. But don't speculate without evidence. Avoid options, flags, registries
or extension points without high confidence in their necessity. When new cases
really are expected, adding one should be a single local change that the type
checker forces to be complete (3.7). Both extremes are bad: for example, a
registry with one entry, or a hard-coded switch that everyone needs to edit.

### 3.6 Types

Use the most specific type possible. For example, use enums instead of strings.

Make invalid states unrepresentable. A field set only by some code paths, or a
fallback for a case that can't occur, means the type is wrong: fix the type
rather than adding the default.

### 3.7 Coupling

Coupling should always be explicit. If two systems need to stay in sync, the
link should be automatically enforced and bidirectionally discoverable. Pick the
first viable technique in the following list to maximize maintainability:

1. Derive the coupling automatically
2. Make an invalid change fail type check
3. Make an invalid change fail a unit test
4. Document the coupling in code comments on both sides of the coupling.

In self-review, name what keeps the changed definitions in sync. If the link
cannot be derived or enforced, verify that both sides document it.

### 3.8 Data models

Since data models are one of the hardest things to change, they deserve a lot of
scrutiny. Avoid storing derived data without a strong, documented reason.

### 3.9 Consistency

Follow existing patterns by default, but only those that meet this document.
When the nearest example breaks a rule, follow a better example or say why not.
If some pattern is insufficiently expressive, change the pattern everywhere
rather than introducing a split. If running two systems side by side is
temporarily unavoidable (for example, to preserve backwards compatibility), the
old system should be removed as soon as possible. Its removal is unfinished work
(2.4).

In self-review, search for an existing function, type, cache or list that does
what each new one does, and reuse it or move it somewhere both callers can share
instead of adding a second copy.

## 4 Correctness

### 4.1 Automated tests

Important behavior should have tests. Unimportant details should not be tested
for. A good test doesn't break when an implementation detail changes. For
example, asserting the value of a constant is net harmful because it provides no
value and makes future changes harder. Tests should never just test that "the
code does what it does."

Use as many unit tests as you like during development and validation, but any
unit test committed to the project will run for every code change until the heat
death of the universe, so it must be important.

### 4.2 Runtime proof

A change should come with proof that it works. For example, performance
optimizations should have benchmarks, and a rule should be seen at work in one
real run.

In self-review, confirm there is runtime proof that matches the change rather
than relying on reasoning or unit tests alone.

### 4.3 Green

Tests and clippy should be green before a review is requested.

## 5 Production

### 5.1 Scale

A run keeps millions of saves and plays for days, so assume a change must handle
high load until proven otherwise. Building for less scale is fine when the facts
back it up. Benchmark performance before merging when possible.

### 5.2 Observability

Ensure that a run's log and diary are sufficient to fully diagnose problems that
can realistically happen. High-risk changes should be watched after they land to
ensure nothing unexpected happens.

### 5.3 Recovery

When something goes wrong, fixing it shouldn't require a human. Systems should
recover on their own where possible. Ensure operations are safe to retry and can
resume where they left off.

In self-review, for each changed step that does more than one thing, name what
the caller, the stored record and a retry see when a later part fails after an
earlier part succeeded. None of them should read it as done.

### 5.4 Rollout

Call out one-way doors: changes that can't be cheaply undone, such as a change
of the file format, saves thrown away, or data deletion.

### 5.5 Concurrency

Assume any step can run twice at the same time: a retry beside the original, or
two workers on one queue. A write that depends on something it read must still
be right when it lands, so enforce that in the write itself, with a conditional
update, a version check, a unique constraint or a lock held for the whole step.
Reading, deciding and then overwriting loses the other writer's change without
an error.

In self-review, name what stops two concurrent runs of each changed write from
losing the other's change or acting twice.

## 6 Documentation

### 6.1 Code comments

Code comments should explain why, not what. Except for public interface
documentation, AI-generated code comments should not exceed two lines, to
minimize the amount of noisy, irrelevant, poorly-written text in the codebase.
Extremely important comments should use the `/***` syntax, which is reserved
exclusively for important, human-written comments.

### 6.2 Code review artifacts

For tricky changes, diagrams or other artifacts to assist understanding are
encouraged.

### 6.3 Docs

Docs should say what the code can't: why it is built this way, how the pieces
fit together, and how to run or debug it. Don't restate simple code in prose. A
sentence that retells a short, clear function adds nothing for the reader,
drifts out of date, and has to change with every change to that code. Point to
the code instead. If the code needs prose to be understood, make the code
simpler first (3.1).

In self-review, check that each doc edit says something a reader of the code
couldn't see, and drop the ones that only retell it.

## 7 Feedback

### 7.1 Timing

Feedback is cheapest before code is written. Discuss the design early, so code
review is just a confirmation step. Record any decisions made (6.1).

### 7.2 Findings

Clearly describe the severity of findings. Avoid manufactured findings and be
direct. Propose a concrete alternative rather than just asserting "this is
complex." If the change is fine, say so. Findings say whether they are blocking
(8.2), and blocking ones must be resolved by a fix or agreement that no change
is needed. Don't leave findings for anything that we already have an automated
check for (e.g. merge conflicts, failing tests).

## 8 This project

### 8.1 Told nothing

The program is told nothing about the game. A fact about one game in generic
code, or a typed number that could come from the run, is a blocking finding.

### 8.2 Blocking

Blocking is a real bug, a one-way door (5.4), a design fault that will keep
making bugs, or a break of 8.1. Everything else never holds a landing up. A
structural fault still there in the third round means the design is wrong.

The review judges the code, not how well the program plays: "not proven to play
better" is no finding. A change may play worse for a while on the way to a
better design, if the commit says so.

### 8.3 Same knowledge

A run stopped at any moment and read back from its file knows the same things as
one that went on. A refactor plays bit for bit the same.

### 8.4 The answer

First line `NOTHING BLOCKING <tree>` or `BLOCKING <tree>`, the tree being `git
rev-parse <branch>^{tree}`. Then the findings, worst first, each with file and
line, what goes wrong and a concrete alternative. Say what wasn't read.
