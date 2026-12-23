"""
The chain between an idea and a verdict that can be believed, judged from what the arms of a trial told of their rehearsal
(trial_fork.py): judged(trial, told) gives its links, and the ones that don't hold refuse the trial (trial.py). Nothing here plays or
reads a file. Each link once broke unseen and cost hours (the 88 void tests of December).
"""
import dataclasses
import math
import re
import shlex
from typing import NamedTuple

import numpy as np

import write_budget

NONE_SEEN = 3.0  # passes a rate can hide at 95% when none was seen
TODAY = "today's rules"  # beside the arms: no option at all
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

def of_the_file(trial, settings, record, played, compared):
    """settings: {arm or TODAY: every setting its options come to}; record: {file name: its text}, of what was tried before; played: how
    they did in the pretend games (trial.pretended); compared: {setting: what set it against its absence} (trial.compared)."""
    return [*fair(trial, settings), in_the_record(trial, record), *pretend_games(trial, settings, played), *in_both_arms(trial, settings, played, compared)]


def shared(trial, settings):
    """The names of the settings every arm has and today's rules don't."""
    today, control = settings[TODAY], settings[trial.control]
    return [name for name, value in control.items() if value != today[name] and all(settings[arm][name] == value for arm in trial.arms)]


def to_play(trial, settings):
    """{whose: the settings} the pretend games are played by: every arm's, today's, and for each shared one today's with only it and the
    control's without it, as one that helps can hide one that harms (--item-age hid --keep-unmatched)."""
    today, control = settings[TODAY], settings[trial.control]
    return settings | {f"alone: {name}": today | {name: control[name]} for name in shared(trial, settings)} | {f"without: {name}": control | {name: today[name]} for name in shared(trial, settings)}


def in_both_arms(trial, settings, played, compared):
    """No verdict of this trial can show the harm of what every arm has, so something else must have compared it with today's rule, and none have shown harm."""
    links = []
    for name in shared(trial, settings):
        alone = in_the_games(played[f"alone: {name}"], played[TODAY], [name])
        by = [said for said in (compared.get(name), alone.changed and alone.said) if said]
        lost = slower(played[trial.control], played[f"without: {name}"])
        beside = f"; beside the others, slower with it than without in {', '.join(lost)}" if lost else ""
        links.append(Link(f"shared: {name}", None if by and not lost and not alone.slower else False, "in every arm, so this trial can't show its harm; " + (
            f"compared with today's rule: {'; '.join(by)}" if by else f"{alone.said}, and nothing else has compared it with today's rule: a trial of its own first") + beside))
    return links


def pretend_games(trial, settings, played):
    """Gate zero, each arm against today's rules. A win counts for nothing: one rule won there and was dead on the real archive the same day."""
    links = []
    for arm in trial.arms:
        differs = [name for name, value in settings[arm].items() if value != settings[TODAY][name]]
        games = in_the_games(played[arm], played[TODAY], differs)
        links.append(Link(f"pretend: {arm}", games.changed and not games.slower and not games.unknown or not differs or None, games.said if differs else "it plays by today's rules"))
    return links


class Games(NamedTuple):
    """What the pretend games showed of some settings against today's."""
    changed: bool  # another game than today's: without that nothing was compared
    slower: list  # the worlds that take surely more tries
    unknown: list  # settings the games don't know
    said: str


def in_the_games(its, today, differs):
    """differs: the names of the settings that aren't today's."""
    unknown = [name for name in differs if name not in its["known"]]
    changed, worlds = its["tries"] != today["tries"], today["tries"]
    lost = slower(its, today)
    least = {world: least_shown(tries, len(worlds), today["most"]) for world, tries in worlds.items()}
    blind = [world for world, times in least.items() if times == math.inf]
    said = [f"the pretend games don't know {', '.join(unknown)}"] * bool(unknown)
    said += [f"slower there in {', '.join(lost)}: why?" if lost else f"nowhere shown slower there; the least slowdown they'd show is {np.median(list(least.values())):.1f}x in the middle world"
             + (f", and in {', '.join(blind)} none would show" if blind else "") if changed else "it does nothing in the pretend games"] * (changed or not unknown)
    return Games(changed, lost, unknown, "; ".join(said))


def slower(its, other):
    return [f"{world} ({np.median(tries):.0f} tries v {np.median(other['tries'][world]):.0f})" for world, tries in its["tries"].items() if is_slower(tries, other["tries"][world], len(other["tries"]))]


def is_slower(tries, today, worlds):
    from scipy.stats import mannwhitneyu
    return bool(mannwhitneyu(tries, today, alternative="greater").pvalue < 0.05 / worlds)


def least_shown(today, worlds, most):
    """The least slowdown these seeds would call slower: every one of today's try counts that many times as large, none beyond the games' most. inf: none would show."""
    return next((float(times) for times in np.arange(1.1, 10, 0.1) if is_slower(np.minimum(np.array(today) * times, most), today, worlds)), math.inf)


def fair(trial, settings):
    """The arms differ in one thing, and the control is the one without it."""
    links = []
    for arm in trial.arms:
        if arm == trial.control:
            continue
        control = settings[trial.control]
        differ = [f"{name} {value} (control {control[name]})" for name, value in settings[arm].items() if value != control[name]]
        excused = trial.together if differ else trial.same
        links.append(Link(f"fair: {arm}", True if len(differ) == 1 else None if excused else False, f"differs in {', '.join(differ) or 'nothing'}" + (
            "" if len(differ) == 1 else f": {excused}" if excused else ": say why in " + ("together" if differ else "same"))))
    return links


def in_the_record(trial, texts):
    """Whether an arm's own option was tried before: the lines of the record that name it, to be read before going on."""
    own = {word for options in trial.arms.values() for word in shlex.split(options) if word.startswith("--")}
    found = [f"{name}:{k}: {line.strip()[:150]}" for name, text in texts.items() for k, line in enumerate(text.splitlines(), 1)
             if any(re.search(rf"{re.escape(word)}(?![\w-])", line) for word in own)]
    return Link("new", None if found else True, f"{len(found)} lines of the record name it, the last:\n" + "\n".join(f"{'':22}{line}" for line in found[-5:]) if found else "the record names none of the options")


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
    """Whether an arm made wins in its short piece and they are kept: that disproves whatever a look at a part of its chain says."""
    return its["kept"][-1] > 0 and not thrown_away(its)


def thrown_away(its):
    """Whether surely fewer of an arm's own wins are kept than 1 in 5, as wall.py asks."""
    from scipy.stats import binomtest
    return its["made"][-1] > 0 and binomtest(its["kept"][-1], its["made"][-1], 0.2, alternative="less").pvalue < 0.025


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
    starts = {its["opened"]["fingerprint"] for its in told.values()}
    return Link("same start", len(starts) == 1, f"{'the arms opened the same' if len(starts) == 1 else 'the arms opened different'} {told[next(iter(told))]['opened']['live saves']:,} live saves")


def same_supplies(told):
    """What each arm's judge proved a supply decides what "strong" means there: a chance slip in one arm makes it another game."""
    proven = {arm: its["proven"] for arm, its in told.items()}
    alike = len(set(map(tuple, proven.values()))) == 1
    return Link("same supplies", alike or None, "; ".join(f"{arm} proved {', '.join(map(str, its)) or 'none'}" for arm, its in proven.items()))


def start_holds(trial, its):
    start = its["opened"]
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
    return Link(f"a win is kept: {arm}", won(its) or (False if thrown_away(its) else None if kept and lost else bool(kept)), f"{its['kept'][-1]} of the {its['made'][-1]} it made were; {len(kept)} of {len(its['yes'])} stored wins are kept, {len(crowded)} of them offered where somebody lives" + (f"; thrown away: {', '.join(lost)}" if lost else ""))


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


SEEN, BY_THE_FILE, AT_MOST = "seen", "by the file", "at most"  # what a forecast rests on


def passes_forecast(trial, arm, its):
    """(passes a fork may expect, what that rests on), from the tries of the short piece and the budget."""
    tries = sum(piece["tries"] for piece in its["pieces"])
    budget = trial.frames / its["frames"] * tries
    from_group = its["group tries"] / tries * budget
    if its["kept"][-1]:
        return its["kept"][-1] / tries * budget, SEEN
    if did := its["wall"]["passed"]["own"].get("the goal", 0) if its.get("wall") else 0:  # its tries all start from the group: far more of them than of the piece's
        return from_group * did / its["wall"]["tries"]["own"], SEEN
    return (from_group / trial.odds[arm], BY_THE_FILE) if arm in trial.odds else (NONE_SEEN / tries * budget, AT_MOST)


def chance(passes):
    return 1 - math.exp(-passes)


def reach(trial, told):
    """Whether enough forks of the best arm would pass for a win to show. Odds from the file, and going on anyway, leave it a doubt."""
    forecasts = {arm: passes_forecast(trial, arm, its) for arm, its in told.items()}
    enough = {rests_on for passes, rests_on in forecasts.values() if chance(passes) >= HALF}
    ok = True if SEEN in enough else None if BY_THE_FILE in enough or trial.anyway else False
    said = [f"{arm}: {told[arm]['group tries']:,} of {sum(piece['tries'] for piece in told[arm]['pieces']):,} tries from the group; steps made {told[arm]['made']}, kept {told[arm]['kept']}; "
            f"{chance(passes):.0%} of forks would pass in {trial.frames / 1e6:,.0f}M frames ({passes:.1f} passes, {rests_on})" for arm, (passes, rests_on) in forecasts.items()]
    said += [f"by the file, a pass takes {trial.odds} tries from the group ({trial.odds_from})"] * bool(trial.odds) + [f"going on anyway: {trial.anyway}"] * bool(trial.anyway)
    said += ["nobody passed, so only the most is known: say in odds how many tries from the group a pass takes, and in odds_from who says so" if AT_MOST in enough else
             "under half: a longer budget, a nearer start, or say why in anyway"] * (ok is False)
    return Link("reach", ok, f"\n{'':22}".join(said))
