//! What many dreams of one room tell together. Each is lent other things, by dice, and only counts are kept: how many dreams were lent what, and how many of those got on to where. What a
//! way takes is a view over the counts: what every dream held that got on there, once that can't be luck. So the next dreams only add to them, in any order.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::counts::{least, level, most_of};
use crate::dice::Dice;
use crate::dreams::{Win, COIN, WRONG};
use crate::lend::Thing;
use crate::place::Point;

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
    /// Who isn't counted here held none of it
    held: BTreeMap<Win, Held>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Held {
    /// How many held so much of it, by its level
    by_level: BTreeMap<u8, u32>,
    least: u8,
}

impl Counts {
    fn add(&mut self, lent: &[Thing]) {
        self.dreams += 1;
        for thing in lent {
            let held = self.held.entry((thing.byte, thing.bits)).or_insert_with(|| Held { by_level: BTreeMap::new(), least: thing.least });
            *held.by_level.entry(level(thing.least)).or_default() += 1;
            held.least = held.least.min(thing.least);
        }
    }

    /// How many held this, and as much of it by its level
    fn with(&self, thing: &Thing) -> u32 {
        self.held.get(&(thing.byte, thing.bits)).map_or(0, |held| held.by_level.range(level(thing.least)..).map(|(_, dreams)| dreams).sum())
    }

    fn of_level(&self, thing: Win, level: u8) -> u32 {
        let by_level = self.held.get(&thing).map(|held| &held.by_level);
        if level == 0 { self.dreams - by_level.map_or(0, |by_level| by_level.values().sum()) } else { by_level.and_then(|by_level| by_level.get(&level).copied()).unwrap_or(0) }
    }
}

impl Loans {
    pub fn add(&mut self, lent: &[Thing], ends: impl IntoIterator<Item = Point>) {
        self.all.add(lent);
        ends.into_iter().for_each(|end| self.got_on.entry(end).or_default().add(lent));
    }

    /// What it takes to get on to each room: whatever all held who did, and the least that any of them held of it. Not said of a room while the dice alone may well have given some bit to
    /// all of them: they were lent so many things that luck has as many chances. Nothing is said of what no dream went without.
    pub fn needs(&self) -> impl Iterator<Item = (Point, Vec<Thing>)> + '_ {
        self.got_on.iter().filter_map(|(&end, got_on)| Some((end, self.needs_of(got_on)?)))
    }

    fn needs_of(&self, got_on: &Counts) -> Option<Vec<Thing>> {
        let may_be_luck = |thing: &Thing| self.share_with(thing).powi(got_on.dreams as i32) * self.all.held.len() as f64 > WRONG;
        let held = got_on.held.iter().map(|(&(byte, bits), held)| Thing { byte, bits, least: held.least });
        let by_all_who_got_on = held.filter(|thing| got_on.with(thing) == got_on.dreams && self.all.with(thing) < self.all.dreams);
        let (unsure, needs): (Vec<Thing>, Vec<Thing>) = by_all_who_got_on.partition(may_be_luck);
        // Of a level that most dreams were lent it takes very long to be sure, and nearly everybody has as much.
        unsure.iter().all(Thing::is_amount).then_some(needs)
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
            let most = self.all.held[&thing].by_level.keys().max().copied().unwrap_or(0);
            (thing.0, (0..=most).map(|level| (level, of(&self.all, level), self.got_on.get(&end).map_or(0, |got_on| of(got_on, level)))).collect())
        }).collect()
    }
}

#[cfg(test)]
impl Loans {
    /// As if dreams had told that getting on to there takes this.
    pub fn takes(&mut self, end: Point, things: &[Thing]) {
        self.got_on.remove(&end);
        (0..20).for_each(|_| self.add(things, [end]));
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
        let lent: Vec<Vec<Thing>> = (0..60).map(|_| draw(&[SUIT, KEY, shots(20)], all_hold, &mut dice)).collect();
        assert!(lent.iter().all(|lent| lent.contains(&KEY) && lent.iter().any(|thing| thing.is_amount() && thing.least >= 5)));
        let mut loans = Loans::default();
        lent.iter().for_each(|lent| loans.add(lent, lent.contains(&SUIT).then_some(END)));
        assert_eq!(loans.needs_there(), Some(vec![SUIT]));
        (0..30).for_each(|_| loans.add(&[SUIT, shots(5)], []));
        assert_eq!(loans.needs_there(), Some(vec![SUIT, KEY]));
    }

    #[test]
    fn what_all_held_who_got_on_is_needed_and_the_least_of_it() {
        assert_eq!(told(&[SUIT], 200).needs_there(), Some(vec![SUIT]));
        assert_eq!(told(&[SUIT, KEY, shots(9)], 1000).needs_there(), Some(vec![SUIT, KEY, shots(9)]));
        assert_eq!(told(&[], 200).needs_there(), Some(Vec::new()));
    }

    #[test]
    fn nothing_is_said_while_luck_may_have_given_a_bit_to_all_who_got_on() {
        let mut loans = Loans::default();
        (0..9).for_each(|_| { loans.add(&[SUIT, KEY], [END]); loans.add(&[], []); });
        assert_eq!(loans.needs_there(), Some(vec![SUIT, KEY]), "one in 2^9");
        let mut of_many = loans.clone();
        of_many.add(&[0, 1, 2, 3, 4, 5, 6, 7].map(|bit| Thing { byte: 7, bits: 1 << bit, least: 1 << bit }), []);
        assert_eq!(of_many.needs_there(), None, "of ten things some would be in all nine by luck in more than 1 of 100 cases");
        (0..9).for_each(|_| loans.add(&[SUIT, KEY], []));
        assert_eq!(loans.needs_there(), None, "two of three dreams were lent them");
        loans.add(&[], [END]);
        assert_eq!(loans.needs_there(), Some(Vec::new()), "one got on with nothing");
    }

    #[test]
    fn an_amount_that_nearly_all_dreams_held_bars_no_answer() {
        let mut loans = Loans::default();
        (0..9).for_each(|_| { loans.add(&[SUIT, shots(1)], [END]); loans.add(&[shots(1)], []); });
        assert_eq!(loans.needs_there(), Some(vec![SUIT]));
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
