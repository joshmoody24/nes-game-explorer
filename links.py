"""
The chain between an idea and a verdict that can be believed, judged from what the arms of a trial told of their rehearsal
(trial_fork.py): judged(trial, told) gives its links, and the ones that don't hold refuse the trial (trial.py). Nothing here plays or
reads a file. Each link once broke unseen and cost hours (the 88 void tests of December).
"""
import dataclasses
import math
import re
import shlex

import write_budget

NONE_SEEN = 3.0  # passes a rate can hide at 95% when none was seen
HALF = 0.5  # of the best arm's forks must be forecast to pass
MUST_HOLD = ("alive", "listed", "buttons", "kept")  # wall.py's links that no arm can win without


@dataclasses.dataclass(frozen=True)
class Link:
    """A link of the chain between an idea and its verdict."""
    name: str
    ok: bool  # None: can't tell
    said: str

    def __str__(self):
        return f"{'?' if self.ok is None else 'ok' if self.ok else 'NO':3} {self.name:16} {self.said}"


def hold(links):
    return not any(link.ok is False for link in links)


def said(links):
    """Those that hold in one line; the others with their reasons, and how far the tries go."""
    good = [link.name for link in links if link.ok]
    return "\n".join([f"{'ok':3} {', '.join(good)}"] * bool(good) + [str(link) for link in links if not link.ok or link.name == "reach"])


def verdict(links):
    refused, doubts = ([link.name for link in links if link.ok is ok] for ok in (False, None))
    return f"REFUSED: {', '.join(refused)}" if refused else f"READY{', with doubts about ' + ', '.join(doubts) if doubts else ''}"


# --- from the file alone ---

def of_the_file(trial, settings, record, pretended):
    """settings: {arm: every setting its options come to}; record: {file name: its text}, of what was tried before; pretended: how the arms
    did in the pretend games."""
    return [*fair(trial, settings), in_the_record(trial, record), *pretend_games(trial, settings, pretended)]


def pretend_games(trial, settings, pretended):
    """Gate zero. A win there counts for nothing (one rule won there and was dead on the real archive the same day); a loss is a question."""
    if not pretended:
        return [Link("pretend games", True if trial.worlds else None, f"not played: {trial.worlds or 'name worlds, or say why the idea cannot be said there'}")]
    from scipy.stats import mannwhitneyu
    links, control = [], pretended[trial.control]
    for arm, its in pretended.items():
        if arm == trial.control:
            continue
        differs = [name for name, value in settings[arm].items() if value != settings[trial.control][name]]
        if not set(differs) <= set(its["known"]):
            links.append(Link(f"pretend: {arm}", None, f"a pretend game doesn't know {', '.join(differs)}: say in worlds why it can't be said there"))
            continue
        lost = [world for world, tries in its["tries"].items() if mannwhitneyu(tries, control["tries"][world], alternative="greater").pvalue < 0.05]
        links.append(Link(f"pretend: {arm}", None if lost else True, f"slower to the goal in {', '.join(lost)}: why?" if lost else "nowhere slower to the goal"))
    return links


def fair(trial, settings):
    """The arms differ in one thing, and the control is the one without it."""
    links = []
    for arm in trial.arms:
        if arm == trial.control:
            continue
        control = settings[trial.control]
        differ = [f"{name} {value} (control {control[name]})" for name, value in settings[arm].items() if value != control[name]]
        ok = bool(trial.same) if not differ else len(differ) == 1 or bool(trial.together)
        links.append(Link(f"fair: {arm}", ok, f"differs in {', '.join(differ) or 'nothing'}" + ("" if ok else ": say why in " + ("together" if differ else "same"))))
    return links


def in_the_record(trial, texts):
    """Whether an arm's own option was tried before: the lines of the record that name it."""
    own = {word for options in trial.arms.values() for word in shlex.split(options) if word.startswith("--")}
    found = [f"{name}:{k}: {line.strip()[:150]}" for name, text in texts.items() for k, line in enumerate(text.splitlines(), 1)
             if any(re.search(rf"{re.escape(word)}(?![\w-])", line) for word in own)]
    if not found:
        return Link("new", True, "the record names none of the options")
    return Link("new", bool(trial.before), f"{len(found)} lines of the record name it; " + (f"again because {trial.before}" if trial.before else
                "say in before why again. The last:\n" + "\n".join(f"{'':22}{line}" for line in found[-5:])))


# --- from what the arms told ---

def judged(trial, told):
    """The links of the chain, from what the arms' rehearsals told."""
    if crashed := {arm: its for arm, its in told.items() if "crashed" in its}:
        return [Link(f"plays: {arm}", False, f"ended with {its['crashed']} before its two minutes were over (a fork's limit is {trial.memory}):\n{its['log']}") for arm, its in crashed.items()]
    control = told[trial.control]
    links = [same_start(told), *start_holds(trial, control), *(acts(trial, arm, told[arm], control) for arm in told if arm != trial.control)]
    for arm, its in told.items():
        links += [*grader_sees(arm, its), win_is_kept(arm, its), memory_lasts(trial, arm, its)]
    return links + [same_supplies(told), *walls(told), true_of_something(control), reach(trial, told)]


def won(its):
    """Whether an arm made and kept a win in its short piece: then its whole chain holds, whatever a look at a part of it says."""
    return its["kept"][-1] > 0


def walls(told):
    """wall.py's links in the arms: one broken in every arm refuses the trial; in some, it may be the very thing asked."""
    if blind := [arm for arm, its in told.items() if not its.get("wall")]:
        return [Link("wall", None, f"wall.py didn't look at {', '.join(blind)}")]
    found = {arm: {link["link"]: link for link in its["wall"]["links"]} for arm, its in told.items()}
    links = []
    for name in MUST_HOLD:
        holds = [won(told[arm]) or found[arm][name]["ok"] for arm in found]
        links.append(Link(name, False if all(ok is False for ok in holds) else True if all(holds) else None, f"\n{'':22}".join(f"{arm}: {found[arm][name]['why']}" for arm in found)))
    return links


def same_start(told):
    starts = {its["start"]["fingerprint"] for its in told.values()}
    return Link("same start", len(starts) == 1, f"{'the arms opened the same' if len(starts) == 1 else 'the arms opened different'} {told[next(iter(told))]['start']['live saves']:,} live saves")


def same_supplies(told):
    """What each arm's judge proved a supply decides what "strong" means there: a chance slip in one arm makes it another game."""
    proven = {arm: its["proven"] for arm, its in told.items()}
    alike = len(set(map(tuple, proven.values()))) == 1
    return Link("same supplies", alike or None, "; ".join(f"{arm} proved {', '.join(map(str, its)) or 'none'}" for arm, its in proven.items()))


def start_holds(trial, its):
    start = its["start"]
    return [Link("start", not start["past already"], f"{start['past already']:,} of its live saves are past the mark already" if start["past already"] else "nobody in it is past the mark"),
            Link("group", start["group"] > 0 or not trial.starts[0], f"{start['group']:,} of its {start['live saves']:,} live saves are in the group")]


def first_difference(mine, theirs):
    """(the number of the first try that differs, from 1, and how), or None."""
    for number, (a, b) in enumerate(zip(mine, theirs), 1):
        if a != b:
            return number, "another save was picked" if a[0] != b[0] else "other buttons were pressed" if a[1] != b[1] else "its finds were kept otherwise"
    return None


def acts(trial, arm, its, control):
    differs = first_difference(its["acts"], control["acts"])
    if trial.same:
        return Link(f"acts: {arm}", not differs, f"alike on purpose, and try {differs[0]} differs ({differs[1]})" if differs else f"alike on purpose, and {len(its['acts']):,} tries are the same")
    return Link(f"acts: {arm}", bool(differs), f"try {differs[0]:,} is the first that differs from the control's: {differs[1]}" if differs
                else f"the option did nothing in {len(its['acts']):,} tries: the same saves, buttons and finds as the control's")


def grader_sees(arm, its):
    missed, fooled = [state["state"] for state in its["yes"] if not state.get("counted")], [state["state"] for state in its["no"] if state.get("counted") or state.get("crashed")]
    return [Link(f"a win counts: {arm}", not missed, f"{len(its['yes']) - len(missed)} of {len(its['yes'])} stored wins are counted" + (f", not {', '.join(missed)}" if missed else "")),
            Link(f"no false win: {arm}", not fooled, f"{len(its['no']) - len(fooled)} of {len(its['no'])} look-alikes are left out" + (f", not {', '.join(fooled)}" if fooled else ""))]


def win_is_kept(arm, its):
    """Weak wins may fairly lose to stronger ones; none kept means every win is thrown away."""
    kept, crowded = [state for state in its["yes"] if state.get("kept")], [state for state in its["yes"] if state.get("lived there")]
    lost = [f"{state['state']} (a save there has more: {'; '.join(f'{entry} {theirs:g} v {mine:g}' for entry, (theirs, mine) in list((state['a rival held'] or [{}])[0].items())[:3]) or 'the same, by a shorter path'})"
            for state in its["yes"] if state.get("kept") is False]
    return Link(f"a win is kept: {arm}", won(its) or (None if kept and lost else bool(kept)), f"{its['kept'][-1]} of the {its['made'][-1]} it made were; {len(kept)} of {len(its['yes'])} stored wins are kept, {len(crowded)} of them offered where somebody lives" + (f"; thrown away: {', '.join(lost)}" if lost else ""))


def true_of_something(its):
    """A step that is never true reads like one nobody reaches."""
    furthest = max((state.get("reached", 0) for state in its["yes"]), default=0)
    blind = [name for k, name in enumerate(its["steps"], 1) if not its["true of"][k - 1] and not any(its["made"][k - 1:k]) and furthest < k]
    return Link("rungs", not blind, f"never true of anything: {', '.join(blind)}" if blind else f"each of {', '.join(its['steps'])} is true of some state")


def memory_forecast(samples, frames):
    """(bytes a fork holds at its end, bytes more it takes for each frame), from [(frames, bytes)]: a line through the later half, the
    first being the start and its judging. It falls and rises as retired saves are forgotten: a rise lost in that is none."""
    known = [(at, held) for at, held in samples if held is not None]
    later = [(at, held) for at, held in known if at >= known[-1][0] / 2] if known else []
    if len({at for at, _ in later}) < 3:
        return None
    mean_at, mean_held = (sum(values) / len(later) for values in zip(*later))
    slope = max(sum((at - mean_at) * (held - mean_held) for at, held in later) / sum((at - mean_at) ** 2 for at, _ in later), 0)
    scatter = math.sqrt(sum((held - mean_held - slope * (at - mean_at)) ** 2 for at, held in later) / len(later))
    slope = slope if slope * (later[-1][0] - later[0][0]) > 2 * scatter else 0
    return max(max(held for _, held in known), mean_held + slope * (frames - mean_at)), slope


def memory_lasts(trial, arm, its):
    forecast = memory_forecast(its["memory"], trial.frames)
    if forecast is None:
        return Link(f"memory: {arm}", None, "too few looks at it to say")
    end, slope = forecast
    limit = write_budget.bytes_of(trial.memory)
    return Link(f"memory: {arm}", end <= limit, f"{max(held for _, held in its['memory'] if held) / 2**30:.2f} GB so far, {end / 2**30:.2f} at {trial.frames / 1e6:,.0f}M frames, of {trial.memory}"
                + ("" if end <= limit else f": it would be killed; ask for {math.ceil(end * 1.2 / 2**30)}G"))


def passes_forecast(trial, arm, its):
    """(passes a fork may expect, whether that is only the most it can be), from the tries of the short piece and the budget."""
    tries = sum(piece["tries"] for piece in its["pieces"])
    budget = trial.frames / its["frames"] * tries
    if its["kept"][-1]:
        return its["kept"][-1] / tries * budget, False
    if wall := its.get("wall"):  # its tries all start from the group: far more of them than of the piece's
        did, of = wall["passed"][wall["played as"]].get("the goal", 0), wall["tries"][wall["played as"]]
        if did:
            return its["group tries"] / tries * budget * did / of, False
    if arm in trial.odds:
        return its["group tries"] / tries * budget / trial.odds[arm], False
    return NONE_SEEN / tries * budget, True


def chance(passes):
    return 1 - math.exp(-passes)


def reach(trial, told):
    """Whether enough forks of the best arm would pass for a win to show."""
    said, best, known = [], 0, False
    for arm, its in told.items():
        tries = sum(piece["tries"] for piece in its["pieces"])
        passes, most = passes_forecast(trial, arm, its)
        best, known = max(best, chance(passes)), known or not most
        said.append(f"{arm}: {its['group tries'] / tries:.1%} of {tries:,} tries from the group; steps made {its['made']}, kept {its['kept']}; "
                    f"{'at most ' if most else ''}{chance(passes):.0%} of forks would pass in {trial.frames / 1e6:,.0f}M frames ({passes:.1f} passes)")
    ok = best >= HALF and (known or None)
    more = "" if ok else f"; going on anyway: {trial.anyway}" if trial.anyway else "; under half: a longer budget, a nearer start, or say why in anyway" if ok is False \
        else "; nobody passed, so only the most is known: say in odds how many tries from the group a pass takes, and in odds_from who says so"
    return Link("reach", bool(trial.anyway) or bool(ok), "\n".join(said + ([f"by the file, a pass takes {trial.odds} tries from the group ({trial.odds_from})"] if trial.odds else [])).replace("\n", f"\n{'':22}") + more)
