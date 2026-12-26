# Builder

Read this before you write code. It is what your branch will be reviewed by, so meet it on the way, not at the end.

**Before code**
1. Say in one sentence what is wrong today and how you know. If you haven't seen the cause, look for it first.
2. Does this need to exist? Look for what already does it (ARCHITECTURE.md, then grep), and for who leans on what you change, other branches too. Best is code you delete, next is code you reuse.
3. Send the structure keeper five lines: where it lives, its interface (what goes in, what comes out, how it can fail), what it hides, what it replaces, how many lines. Start when they agree. If it doesn't fit the design, change the design first, in its own commit that changes no behaviour.

**While you write**
4. One idea in one place, one name for it. Values rather than state, functions rather than objects that remember. A caller shouldn't have to know what is inside.
5. No new option, no typed number, no fact about one game outside its file in `games/`, unless you say why it must be.
6. A line of code a tired person gets at once. Comments only for why.

**Before you say it works**
7. For every answer your code gives, write the test where the easy version of it is wrong: nothing arrived, nothing was kept, everybody is strong, the goal is already reached, the option that mends the fault is on, the thing died a step later. Watch it fail on a broken version. "Not enough seen" is an answer of its own, never a yes.
8. Try it on a case you did not build it on. A rule tuned on five cases has been tested on none.
9. Live and replayed are the same; one thread and one seed play the same file before and after where nothing should change; its cost is measured. These checks can't see a rule that is wrong the same way both times: a branch lost half its saves live and replayed alike (Dec 23). So whatever moves, merges or drops saves also counts them before and after, and each one gone has a reason that is counted. Test it: none is lost without one.
10. Run `git diff --relative=core github/main > /tmp/d; cd core; ../tools/dev cargo mutants --in-diff /tmp/d`. It makes small breaks in the lines you changed and lists the ones no test notices. For each: add the test, delete the line, or say in one line why it can't matter. Read your diff once as if a stranger wrote it. Then ask for the review, with the list and what you know to be weak.

**When a mistake is found**
11. Mending it is half the job. Make it impossible to repeat: a refusal in the code, or a test that fails on the old behaviour. Then look for its brothers elsewhere. A note asking people to be careful doesn't count. If it can't be made impossible, say so and say what would catch it.

**What you report:** only what you checked, each with how. "Not checked" is a fine answer; a guess that reads like a result isn't. Give counts as a table printed by code, with each column named in full, so nobody can read them backwards.
