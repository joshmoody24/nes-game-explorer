//! What to wish for, worked backward from a goal over steps that were really taken: to stand in this room with at least so much, so many tries away from the goal. Before a step she needs
//! what she needs after it and what it takes. Her price is that of the cheapest wish of her room that she meets, so who holds more is never dearer. What a room or a thing is, nobody here knows.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::BinaryHeap;

use rustc_hash::FxHashMap;

/// How much of each thing, always in the same order, in any unit fine enough for what a step takes. The number of the room she stands in is one of them.
pub type Much = Box<[u32]>;

/// What a step does to how much she holds of a thing.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum After {
    /// She has so much less; below 0: she won some
    Less(i32),
    /// She has this much then, whatever she had: the number of the room she comes into
    Is(u32),
}

impl After {
    /// How much she needs before, to have so much after it. None: nobody has that then.
    fn needs(self, after: u32) -> Option<u32> {
        match self {
            After::Less(less) => Some(after.saturating_add_signed(less)),
            After::Is(much) => (after <= much).then_some(0),
        }
    }

    /// Whether who takes this one instead has as much then, with however much she began.
    fn leaves_no_less(self, other: After) -> bool {
        match (self, other) {
            (After::Less(one), After::Less(other)) => one <= other,
            (After::Is(one), After::Is(other)) => one >= other,
            _ => false,
        }
    }
}

/// A step that somebody took: into another room, or in one a win or a hit.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Step {
    pub from: u32,
    /// With no less than this somebody did it
    pub least: Much,
    pub after: Box<[After]>,
    pub tries: u64,
}

impl Step {
    fn needs(&self, after: &[u32]) -> Option<Much> {
        self.least.iter().zip(&self.after).zip(after).map(|((least, does), after)| Some(does.needs(*after)?.max(*least))).collect()
    }

    /// Whether nobody would ever take the other.
    fn is_no_worse(&self, other: &Step) -> bool {
        self.from == other.from && self.tries <= other.tries && is_enough(&other.least, &self.least) && self.after.iter().zip(&other.after).all(|(one, other)| one.leaves_no_less(*other))
    }
}

/// Without those that somebody poorer does as cheaply
pub fn worth_taking(mut steps: Vec<Step>) -> Vec<Step> {
    steps.sort_by_key(|step| (step.from, step.tries, step.least.iter().map(|least| u64::from(*least)).sum::<u64>()));
    steps.into_iter().fold(Vec::new(), |mut kept, step| {
        if !kept.iter().rev().take_while(|one| one.from == step.from).any(|one| one.is_no_worse(&step)) { kept.push(step) }
        kept
    })
}

pub fn is_enough(held: &[u32], need: &[u32]) -> bool {
    held.iter().zip(need).all(|(held, need)| held >= need)
}

/// So many tries before the goal, in this room, with at least so much
pub type Wish = (u64, u32, Much);

/// All wishes worth having, the cheapest first: whoever asks for them stops when she has seen enough.
pub struct Wishes<'a> {
    /// The steps that lead into each room, or are taken in it
    into: &'a FxHashMap<u32, Vec<Step>>,
    /// The most that anybody ever held of each thing: for more nobody can wish
    most: &'a [u32],
    queue: BinaryHeap<Reverse<Wish>>,
    told: FxHashMap<u32, Vec<Much>>,
}

impl<'a> Wishes<'a> {
    pub fn new(goal: impl IntoIterator<Item = Wish>, into: &'a FxHashMap<u32, Vec<Step>>, most: &'a [u32]) -> Self {
        Wishes { into, most, queue: goal.into_iter().map(Reverse).collect(), told: FxHashMap::default() }
    }

    pub fn waiting(&self) -> usize {
        self.queue.len()
    }
}

impl Iterator for Wishes<'_> {
    type Item = Wish;

    fn next(&mut self) -> Option<Wish> {
        loop {
            let Reverse((tries, room, need)) = self.queue.pop()?;
            let cheaper = self.told.entry(room).or_default();
            if !is_enough(self.most, &need) || cheaper.iter().any(|asked| is_enough(&need, asked)) { continue }
            cheaper.push(need.clone());
            let before = self.into.get(&room).into_iter().flatten().filter_map(|step| Some(Reverse((tries + step.tries, step.from, step.needs(&need)?))));
            self.queue.extend(before);
            return Some((tries, room, need));
        }
    }
}
