//! What many dreams of one room tell together. Each is lent other things, by dice, and only counts are kept: how many dreams were lent what, and how many of those got on to where. What a
//! way takes is a view over the counts: what those that got on there held oftener than luck would have it. So the next dreams only add to them, in any order.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::counts::{least, level, most_of};
use crate::dice::Dice;
use crate::dreams::{luck, Win, COIN, WRONG};
use crate::lend::Thing;
use crate::place::Point;

/// Dreams that got on: after so many it is said what that takes, whatever is still in doubt. At two hard walls, where 9 of 10 that got on held what helps, fewer often named nothing.
const ENOUGH: u32 = 30;

/// A loan by dice: each bit by a coin's toss, and so is the top level of each amount; otherwise any level below is as likely as any other, from none on. Within its level it is as likely as
/// much as any: most ways that take a supply take much of it, and the rest tells how much is enough.
/// all_hold: how much of a thing every save in the room holds. That she always has: it may be no thing of hers, but what the place is made of, and without it the place is another.
pub fn draw(things: &[Thing], all_hold: impl Fn(&Thing) -> u8, dice: &mut Dice) -> Vec<Thing> {
    things.iter().map(|&thing| {
        let is_lent = dice.chance(COIN);
        let drawn = if thing.is_amount() { amount(thing.least, is_lent, dice) } else if is_lent { thing.least } else { 0 };
        Thing { least: drawn.max(all_hold(&thing)), ..thing }
    }).filter(|thing| thing.least > 0).collect()
}

fn amount(most: u8, is_of_the_top: bool, dice: &mut Dice) -> u8 {
    let top = level(most);
    let level = if is_of_the_top { top } else { dice.below(u64::from(top)) as u8 };
    let (from, to) = (least(level), most_of(level).min(most));
    from + dice.below(u64::from(to - from) + 1) as u8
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
    /// By the level of how much they held of it. Who isn't counted here held none of it
    held: BTreeMap<Win, BTreeMap<u8, Held>>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Held {
    dreams: u32,
    /// That any of them held
    least: u8,
}

impl Counts {
    fn add(&mut self, lent: &[Thing]) {
        self.dreams += 1;
        for thing in lent {
            let held = self.held.entry((thing.byte, thing.bits)).or_default().entry(level(thing.least)).or_insert(Held { dreams: 0, least: thing.least });
            *held = Held { dreams: held.dreams + 1, least: held.least.min(thing.least) };
        }
    }

    /// Who held this, and as much of it by its level
    fn who_held(&self, thing: &Thing) -> impl Iterator<Item = &Held> + use<'_> {
        let as_much = level(thing.least)..;
        self.held.get(&(thing.byte, thing.bits)).into_iter().flat_map(move |by_level| by_level.range(as_much.clone())).map(|(_, held)| held)
    }

    fn with(&self, thing: &Thing) -> u32 {
        self.who_held(thing).map(|held| held.dreams).sum()
    }

    fn of_level(&self, thing: Win, level: u8) -> u32 {
        let by_level = self.held.get(&thing);
        if level == 0 { self.dreams - by_level.map_or(0, |by_level| by_level.values().map(|held| held.dreams).sum()) } else { by_level.and_then(|by_level| by_level.get(&level)).map_or(0, |held| held.dreams) }
    }
}

impl Loans {
    pub fn add(&mut self, lent: &[Thing], ends: impl IntoIterator<Item = Point>) {
        self.all.add(lent);
        ends.into_iter().for_each(|end| self.got_on.entry(end).or_default().add(lent));
    }

    /// What it takes to get on to each room: what those who did held so much oftener than all dreams that luck hardly gives that to any of the things they were lent. Of a way that takes this
    /// or that it is whatever most went with. Nothing is said of what no dream went without.
    pub fn needs(&self) -> impl Iterator<Item = (Point, Vec<Thing>)> + '_ {
        self.got_on.iter().filter_map(|(&end, got_on)| Some((end, self.needs_of(got_on)?)))
    }

    /// None: nothing can be said yet. That nothing helps is only said after the most: where that is so they soon get on so often.
    fn needs_of(&self, got_on: &Counts) -> Option<Vec<Thing>> {
        let varied = self.varied();
        let may_be_luck = COIN.powi(got_on.dreams as i32) * varied.len() as f64 > WRONG;
        // A level says too little: of a door that takes 5 shots, 4.
        let that_was_enough = |thing: Thing| Thing { least: got_on.who_held(&thing).map(|held| held.least).min().unwrap_or(thing.least), ..thing };
        let needs: Vec<Thing> = self.by_luck(got_on, &varied).into_iter().filter(|(by_luck, _)| *by_luck <= WRONG).map(|(_, thing)| that_was_enough(thing)).collect();
        (got_on.dreams >= ENOUGH || !needs.is_empty() && !may_be_luck).then_some(needs)
    }

    /// Whether more dreams may tell more of what it takes to get on to there: nothing can be said yet, or another thing may well help too.
    pub fn may_tell_more(&self, end: Point) -> bool {
        self.got_on.get(&end).is_none_or(|got_on| {
            let helps_perhaps = |(by_luck, _): (f64, Thing)| by_luck > WRONG && by_luck <= 1.0;
            got_on.dreams < ENOUGH && (self.needs_of(got_on).is_none() || self.by_luck(got_on, &self.varied()).into_iter().any(helps_perhaps))
        })
    }

    /// Of how many of these things luck would make as much as of this one, for those who got on: of each amount only the level of which that is the least, and the higher if no dream tells
    /// two apart: that one was enough.
    fn by_luck(&self, got_on: &Counts, things: &[Thing]) -> Vec<(f64, Thing)> {
        let of = |thing: &Thing| luck(got_on.with(thing), got_on.dreams - got_on.with(thing), self.share_with(thing)) * things.len() as f64;
        things.iter().map(|&thing| (of(&thing), thing)).fold(BTreeMap::<Win, (f64, Thing)>::new(), |mut all, one| {
            all.entry((one.1.byte, one.1.bits)).and_modify(|best| if one.0 <= best.0 { *best = one }).or_insert(one);
            all
        }).into_values().collect()
    }

    /// Each bit, and each amount once for each of its levels, that some dreams were lent and some were not
    fn varied(&self) -> Vec<Thing> {
        let levels = |(&(byte, bits), by_level): (&Win, &BTreeMap<u8, Held>)| {
            let all_levels = if bits == 255 { 1 } else { level(bits) }..=by_level.keys().max().copied().unwrap_or(0);
            all_levels.map(move |level| Thing { byte, bits, least: least(level) })
        };
        self.all.held.iter().flat_map(levels).filter(|thing| self.all.with(thing) < self.all.dreams).collect()
    }

    /// Of all its dreams, the part that held all of these, as the dice have it: each by itself.
    pub fn share_with_all(&self, things: &[Thing]) -> f64 {
        things.iter().map(|thing| self.share_with(thing)).product()
    }

    fn share_with(&self, thing: &Thing) -> f64 {
        f64::from(self.all.with(thing)) / f64::from(self.all.dreams)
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
        let amounts = self.all.held.keys().filter(|(_, bits)| *bits == 255);
        amounts.map(|&thing| {
            let of = |counts: &Counts, level| counts.of_level(thing, level);
            let most = self.all.held[&thing].keys().max().copied().unwrap_or(0);
            (thing.0, (0..=most).map(|level| (level, of(&self.all, level), self.got_on.get(&end).map_or(0, |got_on| of(got_on, level)))).collect())
        }).collect()
    }
}

#[cfg(test)]
impl Loans {
    /// As if dreams had told that getting on to there takes this.
    pub fn takes(&mut self, end: Point, things: &[Thing]) {
        self.got_on.remove(&end);
        (0..ENOUGH).for_each(|_| self.add(things, [end]));
        (0..200).for_each(|_| self.add(&[], []));
    }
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
    }

    /// Of so many dreams, each lent by dice, those got on that held all of this.
    fn told(takes: &[Thing], dreams: usize) -> Loans {
        let (there_is, mut dice, mut loans) = ([SUIT, KEY, shots(20)], Dice::new(&[1]), Loans::default());
        for _ in 0..dreams {
            let lent = draw(&there_is, |_| 0, &mut dice);
            let holds = |one: &Thing| lent.iter().any(|thing| (thing.byte, thing.bits) == (one.byte, one.bits) && thing.least >= one.least);
            loans.add(&lent, takes.iter().all(holds).then_some(END));
        }
        loans
    }

    #[test]
    fn a_bit_is_lent_by_a_coins_toss_and_so_is_the_top_level_of_an_amount_or_else_any_level_below_or_none() {
        let mut dice = Dice::new(&[1]);
        let lent: Vec<Vec<Thing>> = (0..6000).map(|_| draw(&[SUIT, KEY, shots(20)], |_| 0, &mut dice)).collect();
        let times = |is: &dyn Fn(&Thing) -> bool| lent.iter().filter(|lent| lent.iter().any(is)).count();
        let both = lent.iter().filter(|lent| lent.contains(&SUIT) && lent.contains(&KEY)).count();
        assert!([times(&|one| *one == SUIT), 2 * both].iter().all(|times| (2800..3200).contains(times)), "each by itself");
        let of_level = |k: u8| times(&|one| one.is_amount() && level(one.least) == k);
        assert!((2800..3200).contains(&of_level(5)) && (1..5).all(|k| (500..700).contains(&of_level(k))) && (500..700).contains(&(6000 - times(&Thing::is_amount))), "{:?}", (1..=5).map(of_level).collect::<Vec<_>>());
        assert!((16..=20).all(|much| (500..700).contains(&times(&|one| *one == shots(much)))) && times(&|one| one.is_amount() && one.least > 20) == 0);
        assert!((1..16).all(|much| times(&|one| *one == shots(much)) > 0));
    }

    #[test]
    fn what_all_hold_is_always_lent_and_nothing_is_said_of_it_until_dreams_went_without() {
        let all_hold = |thing: &Thing| match *thing { KEY => KEY.least, Thing { bits: 255, .. } => 5, _ => 0 };
        let mut dice = Dice::new(&[1]);
        let lent: Vec<Vec<Thing>> = (0..100).map(|_| draw(&[SUIT, KEY, shots(20)], all_hold, &mut dice)).collect();
        assert!(lent.iter().all(|lent| lent.contains(&KEY) && lent.iter().any(|thing| thing.is_amount() && thing.least >= 5)));
        let mut loans = Loans::default();
        lent.iter().for_each(|lent| loans.add(lent, lent.contains(&SUIT).then_some(END)));
        assert_eq!(loans.needs_there(), Some(vec![SUIT]));
        (0..100).for_each(|_| loans.add(&[SUIT, shots(5)], []));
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
        (0..3).for_each(|_| loans.add(&[SUIT, shots(1)], [END]));
        assert_eq!(loans.needs_there(), needs);
    }

    #[test]
    fn what_is_sure_is_said_at_once_and_goes_on_being_asked_while_another_thing_may_help_too() {
        let of = |with: u32, without: u32| {
            let mut loans = Loans::default();
            (0..100).for_each(|_| { loans.add(&[SUIT, KEY], []); loans.add(&[], []); });
            (0..with).for_each(|_| loans.add(&[SUIT, KEY], [END]));
            (0..without).for_each(|_| loans.add(&[SUIT], [END]));
            (loans.needs_there(), loans.may_tell_more(END))
        };
        assert_eq!([of(5, 0), of(3, 3)], [(None, true), (None, true)], "luck gives it to all five in 1 of 32 cases");
        assert_eq!([of(13, 0), of(9, 3)], [(Some(vec![SUIT, KEY]), false), (Some(vec![SUIT]), true)], "the key may help");
        assert_eq!([of(5, 15), of(22, 8)], [(Some(vec![SUIT]), false), (Some(vec![SUIT]), false)], "it hardly does, and that much is enough");
        assert!(!told(&[shots(16)], 30).may_tell_more(END), "the lower levels of what is needed are no other thing");
    }

    #[test]
    fn that_nothing_helps_is_said_last() {
        assert_eq!([30, 200].map(|dreams| told(&[], dreams / 2).needs_there()), [None, Some(Vec::new())]);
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
