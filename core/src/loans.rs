//! What many dreams of one room tell together. Each is lent other things, by dice, and only counts are kept: how many dreams were lent what, and how many of those got on to where. What a
//! way takes is a view over the counts: what those that got on there held oftener than luck would have it. So the next dreams only add to them, in any order.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};

use crate::counts::{least, level, most_of};
use crate::dice::Dice;
use crate::dreams::{luck, Win, COIN, NO_LUCK, WRONG};
use crate::lend::Thing;
use crate::place::Point;

/// Dreams that got on: after so many it is said what that takes, whatever is still in doubt. At two hard walls, where 9 of 10 that got on held what helps, fewer often named nothing.
pub const ENOUGH: u32 = 30;

/// The dice chose among the levels above the first of these, which all in the room hold, up to the second, the most there was to lend. For a bit that is its own level, and none below.
type Stakes = (u8, u8);

/// What one dream is lent of one thing.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Loan {
    thing: Thing,
    stakes: Stakes,
}

impl Loan {
    /// None: of this thing she is lent nothing.
    pub fn lent(&self) -> Option<Thing> {
        Some(self.thing).filter(|thing| thing.least > 0)
    }
}

/// A loan by dice: each bit by a coin's toss, and so is the top level of each amount; otherwise any level below is as likely as any other, from none on. Within its level it is as likely as
/// much as any: most ways that take a supply take much of it, and the rest tells how much is enough.
/// all_hold: how much of a thing every save in the room holds. That she always has: it may be no thing of hers, but what the place is made of, and without it the place is another.
pub fn draw(things: &[Thing], all_hold: impl Fn(&Thing) -> u8, dice: &mut Dice) -> Vec<Loan> {
    things.iter().map(|&thing| {
        let (is_lent, all_hold) = (dice.chance(COIN), all_hold(&thing));
        let drawn = if thing.is_amount() { amount(thing.least, is_lent, dice) } else if is_lent { thing.least } else { 0 };
        Loan { thing: Thing { least: drawn.max(all_hold), ..thing }, stakes: (level(all_hold), level(thing.least)) }
    }).collect()
}

fn amount(most: u8, is_of_the_top: bool, dice: &mut Dice) -> u8 {
    let top = level(most);
    let level = if is_of_the_top { top } else { dice.below(u64::from(top)) as u8 };
    let (from, to) = (least(level), most_of(level).min(most));
    from + dice.below(u64::from(to - from) + 1) as u8
}

/// How often the dice lend at least this level, if that is at stake.
fn chance(level: u8, (_, top): Stakes) -> f64 {
    COIN + (1.0 - COIN) * f64::from(top - level) / f64::from(top)
}

/// Of one room: what its dreams were lent, and what those held that got on.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Loans {
    all: Counts,
    /// By where to
    got_on: BTreeMap<Point, Counts>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Counts {
    dreams: u32,
    /// Of each thing that there was to lend: by what was at stake, and by the level of how much they held, which may be none. There is ever more to lend, and dreams of before that don't say
    /// whether it helps.
    held: BTreeMap<Win, BTreeMap<Stakes, BTreeMap<u8, Held>>>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Held {
    dreams: u32,
    /// That any of them held
    least: u8,
}

impl Counts {
    fn add(&mut self, loans: &[Loan]) {
        self.dreams += 1;
        for &Loan { thing, stakes } in loans {
            let by_level = self.held.entry((thing.byte, thing.bits)).or_default().entry(stakes).or_default();
            let held = by_level.entry(level(thing.least)).or_insert(Held { dreams: 0, least: thing.least });
            *held = Held { dreams: held.dreams + 1, least: held.least.min(thing.least) };
        }
    }

    fn by_stakes(&self, thing: &Thing) -> impl Iterator<Item = (Stakes, &BTreeMap<u8, Held>)> + use<'_> {
        self.held.get(&(thing.byte, thing.bits)).into_iter().flatten().map(|(&stakes, by_level)| (stakes, by_level))
    }

    /// Who held this, and as much of it by its level
    fn who_held(&self, thing: &Thing) -> impl Iterator<Item = &Held> + use<'_> {
        let as_much = level(thing.least)..;
        self.by_stakes(thing).flat_map(move |(_, by_level)| by_level.range(as_much.clone())).map(|(_, held)| held)
    }

    fn with(&self, thing: &Thing) -> u32 {
        dreams(self.who_held(thing))
    }

    /// The dreams of before there was as much of it to lend
    fn before_it(&self, thing: &Thing) -> u32 {
        let as_much = level(thing.least);
        self.dreams - self.by_stakes(thing).filter(|((_, top), _)| *top >= as_much).map(|(_, by_level)| dreams(by_level.values())).sum::<u32>()
    }

    /// Each bit, and each amount once for each of its levels, that was at stake for any of them
    fn varied(&self) -> BTreeSet<Thing> {
        let levels = |(&(byte, bits), by_stakes): (&Win, &BTreeMap<Stakes, _>)| {
            let of = move |&(all_hold, top): &Stakes| (all_hold + 1).max(if bits == 255 { 1 } else { top })..=top;
            by_stakes.keys().flat_map(of).map(|level| Thing { byte, bits, least: least(level) }).collect::<Vec<_>>()
        };
        self.held.iter().flat_map(levels).collect()
    }

    /// How often luck lends this to as many of them or more, by those for whom it was at stake. Where the dice stood otherwise for some of them than for others their mean chance stands for
    /// all. That makes luck look no rarer than it is where it matters: once at least one more held it than that chance gives.
    fn luck_with(&self, thing: &Thing) -> f64 {
        let this = level(thing.least);
        let at_stake: Vec<(Stakes, &BTreeMap<u8, Held>)> = self.by_stakes(thing).filter(|((all_hold, top), _)| (all_hold + 1..=*top).contains(&this)).collect();
        let all = dreams(at_stake.iter().flat_map(|(_, by_level)| by_level.values()));
        let held = dreams(at_stake.iter().flat_map(|(_, by_level)| by_level.range(this..)).map(|(_, held)| held));
        let by_dice: f64 = at_stake.iter().map(|(stakes, by_level)| f64::from(dreams(by_level.values())) * chance(this, *stakes)).sum();
        luck(held, all - held, by_dice / f64::from(all))
    }

    /// Of how many of the varied things luck would make as much as of this one: of each amount only the level of which that is the least, and the higher if no dream tells two apart: that one
    /// was enough.
    fn by_luck(&self) -> Vec<(f64, Thing)> {
        let varied = self.varied();
        varied.iter().map(|thing| (self.luck_with(thing) * varied.len() as f64, *thing)).fold(BTreeMap::<Win, (f64, Thing)>::new(), |mut all, one| {
            all.entry((one.1.byte, one.1.bits)).and_modify(|best| if one.0 <= best.0 { *best = one }).or_insert(one);
            all
        }).into_values().collect()
    }

    /// What those who got on held so much oftener than the dice lend it that luck hardly gives that to any of the things at stake. Of a way that takes this or that it is whatever most went
    /// with. None: nothing can be said yet. That nothing helps is only said after the most, for where that is so they soon get on so often; or if some got on before there was anything else.
    fn needs(&self) -> Option<Vec<Thing>> {
        // A level says too little: of a door that takes 5 shots, 4.
        let that_was_enough = |thing: Thing| Thing { least: self.who_held(&thing).map(|held| held.least).min().unwrap_or(thing.least), ..thing };
        let needs: Vec<Thing> = self.by_luck().into_iter().filter(|(by_luck, _)| *by_luck <= WRONG).map(|(_, thing)| that_was_enough(thing)).collect();
        let got_on_before = |thing: &Thing| self.before_it(thing) >= NO_LUCK as u32;
        let takes_nothing = || self.dreams >= NO_LUCK as u32 && self.varied().iter().all(got_on_before);
        (self.dreams >= ENOUGH || !needs.is_empty() || takes_nothing()).then_some(needs)
    }

    /// Whether more of them may tell more: nothing can be said yet, or another thing may well help too.
    fn may_tell_more(&self) -> bool {
        let helps_perhaps = |(by_luck, _): (f64, Thing)| by_luck > WRONG && by_luck <= 1.0;
        self.dreams < ENOUGH && (self.needs().is_none() || self.by_luck().into_iter().any(helps_perhaps))
    }

    fn of_level(&self, thing: &Thing, its: u8) -> u32 {
        let of = |level: u8| dreams(self.by_stakes(thing).filter_map(|(_, by_level)| by_level.get(&level)));
        if its == 0 { self.dreams - (1..=level(u8::MAX)).map(of).sum::<u32>() } else { of(its) }
    }
}

fn dreams<'a>(held: impl Iterator<Item = &'a Held>) -> u32 {
    held.map(|held| held.dreams).sum()
}

impl Loans {
    pub fn add(&mut self, loans: &[Loan], ends: impl IntoIterator<Item = Point>) {
        self.all.add(loans);
        ends.into_iter().for_each(|end| self.got_on.entry(end).or_default().add(loans));
    }

    /// What it takes to get on to each room, where that can be said (Counts::needs).
    pub fn needs(&self) -> impl Iterator<Item = (Point, Vec<Thing>)> + '_ {
        self.got_on.iter().filter_map(|(&end, got_on)| Some((end, got_on.needs()?)))
    }

    /// Whether more dreams may tell more of what it takes to get on to there.
    pub fn may_tell_more(&self, end: Point) -> bool {
        self.got_on.get(&end).is_none_or(Counts::may_tell_more)
    }

    /// Of all its dreams, the part that held all of these, as the dice have it: each by itself.
    pub fn share_with_all(&self, things: &[Thing]) -> f64 {
        things.iter().map(|thing| f64::from(self.all.with(thing)) / f64::from(self.all.dreams)).product()
    }

    pub fn dreams(&self) -> u32 {
        self.all.dreams
    }

    /// How many got on, by where to
    pub fn got_on(&self) -> impl Iterator<Item = (Point, u32)> + '_ {
        self.got_on.iter().map(|(&end, got_on)| (end, got_on.dreams))
    }

    /// Of each amount, by its byte, and each level of it: how many dreams were lent that, and how many of those got on to there.
    pub fn curves(&self, end: Point) -> BTreeMap<usize, Vec<(u8, u32, u32)>> {
        let most: BTreeMap<usize, Thing> = self.all.varied().into_iter().filter(Thing::is_amount).map(|thing| (thing.byte, thing)).collect(); // of each the last, which has the highest level
        most.into_iter().map(|(byte, thing)| {
            let got_on = |level| self.got_on.get(&end).map_or(0, |got_on| got_on.of_level(&thing, level));
            (byte, (0..=level(thing.least)).map(|level| (level, self.all.of_level(&thing, level), got_on(level))).collect())
        }).collect()
    }
}

#[cfg(test)]
impl Loans {
    /// As if dreams had told that getting on to there takes this.
    pub fn takes(&mut self, end: Point, things: &[Thing]) {
        self.got_on.remove(&end);
        (0..ENOUGH).for_each(|_| self.add(&lent(things, things), [end]));
        (0..200).for_each(|_| self.add(&lent(things, &[]), []));
    }
}

/// As if the dice had lent these of all there is, and nothing of the others.
#[cfg(test)]
pub fn lent(there_is: &[Thing], lent: &[Thing]) -> Vec<Loan> {
    let of = |one: &Thing| lent.iter().find(|thing| (thing.byte, thing.bits) == (one.byte, one.bits)).map_or(0, |thing| thing.least);
    there_is.iter().map(|one| Loan { thing: Thing { least: of(one), ..*one }, stakes: (0, level(one.least)) }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const END: Point = [3, 0];
    const SUIT: Thing = Thing { byte: 5, bits: 1, least: 1 };
    const KEY: Thing = Thing { byte: 5, bits: 2, least: 2 };

    fn shots(least: u8) -> Thing {
        Thing { byte: 6, bits: 255, least }
    }

    impl Loans {
        fn needs_there(&self) -> Option<Vec<Thing>> {
            self.needs().find(|(end, _)| *end == END).map(|(_, needs)| needs)
        }

        /// So many more dreams, each lent by dice of all there is. Those that hold all of this get on, each with this chance.
        fn dream(&mut self, dreams: usize, there_is: &[Thing], takes: &[Thing], chance: f64, dice: &mut Dice) {
            for _ in 0..dreams {
                let loans = draw(there_is, |_| 0, dice);
                self.add(&loans, (takes.iter().all(|one| holds(&loans, one)) && dice.chance(chance)).then_some(END));
            }
        }
    }

    fn holds(loans: &[Loan], one: &Thing) -> bool {
        loans.iter().filter_map(Loan::lent).any(|thing| (thing.byte, thing.bits) == (one.byte, one.bits) && thing.least >= one.least)
    }

    fn told(takes: &[Thing], dreams: usize) -> Loans {
        let mut loans = Loans::default();
        loans.dream(dreams, &[SUIT, KEY, shots(20)], takes, 1.0, &mut Dice::new(&[1]));
        loans
    }

    #[test]
    fn a_bit_is_lent_by_a_coins_toss_and_so_is_the_top_level_of_an_amount_or_else_any_level_below_or_none() {
        let mut dice = Dice::new(&[1]);
        let drawn: Vec<Vec<Thing>> = (0..6000).map(|_| draw(&[SUIT, KEY, shots(20)], |_| 0, &mut dice).iter().filter_map(Loan::lent).collect()).collect();
        let times = |is: &dyn Fn(&Thing) -> bool| drawn.iter().filter(|lent| lent.iter().any(is)).count();
        let both = drawn.iter().filter(|lent| lent.contains(&SUIT) && lent.contains(&KEY)).count();
        assert!([times(&|one| *one == SUIT), 2 * both].iter().all(|times| (2800..3200).contains(times)), "each by itself");
        let of_level = |k: u8| times(&|one| one.is_amount() && level(one.least) == k);
        assert!((2800..3200).contains(&of_level(5)) && (1..5).all(|k| (500..700).contains(&of_level(k))) && (500..700).contains(&(6000 - times(&Thing::is_amount))), "{:?}", (1..=5).map(of_level).collect::<Vec<_>>());
        assert!((16..=20).all(|much| (500..700).contains(&times(&|one| *one == shots(much)))) && times(&|one| one.is_amount() && one.least > 20) == 0);
        assert!((1..16).all(|much| times(&|one| *one == shots(much)) > 0));
    }

    #[test]
    fn what_all_hold_is_always_lent_and_nothing_is_said_of_it_until_dreams_went_without() {
        let there_is = [SUIT, KEY, shots(20)];
        let mut dice = Dice::new(&[1]);
        let mut drawn = |all_hold: &dyn Fn(&Thing) -> u8| (0..100).map(|_| draw(&there_is, all_hold, &mut dice)).collect::<Vec<_>>();
        let floor = drawn(&|thing| match *thing { KEY => KEY.least, Thing { bits: 255, .. } => 5, _ => 0 });
        assert!(floor.iter().all(|loans| holds(loans, &KEY) && holds(loans, &shots(5))));
        let mut loans = Loans::default();
        floor.iter().for_each(|lent| loans.add(lent, holds(lent, &SUIT).then_some(END)));
        assert_eq!(loans.needs_there(), Some(vec![SUIT]));
        drawn(&|_| 0).iter().for_each(|lent| loans.add(lent, (holds(lent, &SUIT) && holds(lent, &KEY)).then_some(END)));
        assert_eq!(loans.needs_there(), Some(vec![SUIT, KEY]));
    }

    #[test]
    fn what_those_who_got_on_held_is_needed_and_the_least_that_was_enough() {
        assert_eq!(told(&[SUIT], 200).needs_there(), Some(vec![SUIT]));
        assert_eq!(told(&[SUIT, KEY, shots(9)], 1000).needs_there(), Some(vec![SUIT, KEY, shots(9)]));
        assert_eq!(told(&[], 200).needs_there(), Some(Vec::new()));
    }

    #[test]
    fn a_need_stands_though_some_got_on_without() {
        let mut loans = told(&[KEY, shots(16)], 200);
        let needs = Some(vec![KEY, shots(16)]);
        assert_eq!(loans.needs_there(), needs);
        (0..3).for_each(|_| loans.add(&lent(&[SUIT, KEY, shots(20)], &[SUIT, shots(1)]), [END]));
        assert_eq!(loans.needs_there(), needs);
    }

    #[test]
    fn what_is_sure_is_said_at_once_and_goes_on_being_asked_while_another_thing_may_help_too() {
        let of = |with: u32, without: u32| {
            let (mut loans, there_is) = (Loans::default(), [SUIT, KEY]);
            (0..with).for_each(|_| loans.add(&lent(&there_is, &there_is), [END]));
            (0..without).for_each(|_| loans.add(&lent(&there_is, &[SUIT]), [END]));
            (loans.needs_there(), loans.may_tell_more(END))
        };
        assert_eq!([of(5, 0), of(3, 3)], [(None, true), (None, true)], "luck gives it to all five in 1 of 32 cases");
        assert_eq!([of(13, 0), of(9, 3)], [(Some(vec![SUIT, KEY]), false), (Some(vec![SUIT]), true)], "the key may help");
        assert_eq!([of(5, 15), of(22, 8)], [(Some(vec![SUIT]), false), (Some(vec![SUIT]), false)], "it hardly does, and that much is enough");
        assert!(!told(&[shots(16)], 30).may_tell_more(END), "the lower levels of what is needed are no other thing");
    }

    #[test]
    fn that_nothing_helps_is_said_last_unless_some_got_on_before_there_was_anything_to_lend() {
        assert_eq!([30, 200].map(|dreams| told(&[], dreams / 2).needs_there()), [None, Some(Vec::new())]);
        let mut loans = Loans::default();
        (0..2).for_each(|_| loans.add(&[], [END]));
        assert_eq!((loans.needs_there(), loans.may_tell_more(END)), (None, true));
        loans.add(&[], [END]);
        assert_eq!((loans.needs_there(), loans.may_tell_more(END)), (Some(Vec::new()), false));
        (0..9).for_each(|_| loans.add(&lent(&[KEY], &[]), [END]));
        assert_eq!(loans.needs_there(), Some(Vec::new()), "what is found later doesn't put it in doubt");
    }

    /// In how many of 300 runs it was ever said to take something, if nothing does, but she gets on far oftener once there is more to lend.
    fn wrongly_named(before: &[Thing], later: &[Thing]) -> usize {
        (0..300).filter(|&seed| {
            let (mut dice, mut loans) = (Dice::new(&[seed]), Loans::default());
            loans.dream(100, before, &[], 0.02, &mut dice);
            (0..120).any(|_| {
                loans.dream(1, later, &[], 0.25, &mut dice);
                loans.needs_there().is_some_and(|needs| !needs.is_empty())
            })
        }).count()
    }

    #[test]
    fn what_is_found_as_she_gets_on_oftener_for_another_reason_is_not_needed() {
        let wrong = [wrongly_named(&[SUIT], &[SUIT, KEY]), wrongly_named(&[SUIT, shots(1)], &[SUIT, shots(20)])];
        assert!(wrong.iter().all(|&wrong| wrong <= 9), "a thing that is new, or of which there is more now: {wrong:?} of 300");
    }

    #[test]
    fn of_an_amount_the_counts_say_how_often_each_level_got_on() {
        let loans = told(&[shots(9)], 600);
        let curve = &loans.curves(END)[&6];
        assert_eq!(curve.iter().map(|(level, ..)| *level).collect::<Vec<_>>(), [0, 1, 2, 3, 4, 5]);
        assert_eq!(curve.iter().map(|(_, lent, _)| lent).sum::<u32>(), loans.dreams());
        assert!(curve[..4].iter().all(|(.., got_on)| *got_on == 0) && curve[4].1 > curve[4].2 && curve[4].2 > 0 && curve[5].1 == curve[5].2, "{curve:?}");
    }

    #[test]
    fn a_loan_holds_all_that_is_needed_as_often_as_the_dice_give_it() {
        let share = told(&[], 4000).share_with_all(&[SUIT, KEY, shots(16)]);
        assert!((share - 0.5 * 0.5 * 0.5).abs() < 0.01, "{share}");
    }
}
