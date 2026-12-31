# The bar a change must meet before it lands on main

Every change is reviewed by this page before the merge. Who builds reads it before starting and again before asking for the review.

## How it goes
1. One small change on a branch, tests and clippy green, checked against this page by its builder.
2. A fresh reviewer who had no part in it reads the whole diff and the code it touches.
3. The builder mends or answers every blocking finding, and a new fresh reviewer reads the whole diff again, until one says NOTHING BLOCKING. A structural fault still there in the third round means the design is wrong: stop and rethink.
4. It lands. What isn't blocking never holds a landing up: mended at once if it takes minutes, else noted.

The review judges the code, not how well the program plays. "Not proven to play better" is no finding. A change may play worse for a while on the way to a better design, if the commit says so.

## Blocking is only
- A real bug: the state that sets it off, and the wrong result.
- Something that can't be undone: saves or knowledge thrown away, a file that can't be read back.
- A design fault that will keep making bugs: one fact in two places, a half-filled value that looks whole, two ideas woven into one.
- A break with what the program stands for: a fact about one game in generic code, a typed number that could come from the run, a second way of doing what one idea does already.

## What to look for
**Is it needed?**
- Go back to the problem first. Is it the right question, or is there a simpler one behind it? Could deleting something do it? Does the code do it already?
- Does it mend the cause or the symptom? Is the cause tested or guessed?
- Lines in, lines out: which idea went away? More code needs a clear gain.

**Is it simple?**
- One idea in one place. The rules read almost like plain English; speed tricks, threads, packing and files are hidden underneath.
- One idea has one name, and no word means two things. Much complexity starts with a wrong word.
- Values rather than state. What can be derived isn't stored.
- A module hides a decision behind an interface much smaller than itself.
- As general as the idea, no more. No switch without a sure need; an option that proved itself becomes the only way.
- What does a reader not know that they don't know?
- Refactoring and change of behaviour are separate commits. A refactoring plays bit for bit the same.

**Can it go wrong unseen?**
- Types that can't hold a wrong state: no value that secretly means "none", no field only some paths fill.
- Two things that must agree are derived from one another, or held together by the compiler, or by a test. A comment on both sides is the last resort.
- No error swallowed. A missing answer never reads as "no".
- Killed at any moment, disk full, two threads at once: what is lost, and can a half-done step be taken for done?
- A live run and the same run read from its file know the same things.

**Does it hold up?**
- Tests for what matters, named as sentences, that fail without the change. None that only repeats the code.
- One real run looked at: the rule does there what we think it does.
- A claim of speed or memory comes with its measurement. What does it cost at 3 million saves and 10 billion frames?

**Can one read it?**
- Few and short comments that say why, never what. Comments that begin with `/***` belong to the owner: untouched.
- Docs say what the code can't. Are README and ARCHITECTURE still true?

## The answer
First line: `NOTHING BLOCKING <tree>` or `BLOCKING <tree>`, the tree being `git rev-parse <branch>^{tree}`. Then the findings, worst first, each with file and line, what goes wrong, a concrete mend. Nothing invented: if it's good, say so and stop. Say what wasn't read.

## The whole program, now and then
A diff can't show what grows slowly between changes. So every few days, and before a big change of the rules, a fresh reader takes the whole program:
- Form a view of your own from the code before reading any plan of ours.
- Which whole ideas could go, not just move? Is one idea there under several names?
- Where are the rules hard to follow, and which two ideas are woven together there?
- Could you explain each part to a five-year-old? If not, it isn't simple yet.
- What's good and must stay?

Rounds here too, until a whole reading finds nothing blocking.
