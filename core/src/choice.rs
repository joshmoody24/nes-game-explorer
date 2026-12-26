//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::goals::parties;
use crate::log::Id;
use crate::world::World;

const REUSE: usize = 200; // choices by the same weights: at least this many, or a thousandth of the archive

const TOWARD_GOALS: f64 = 0.5; // of the tries while there are goals: with run::DREAMS a third of the frames each for free play, goals and dreaming (Josh, Dec 25)

#[derive(Default)]
pub struct Choice {
    crowd: Drawn,
    left: usize,
    /// Who goes toward a goal, by its room
    toward: Vec<Drawn>,
}

#[derive(Default)]
struct Drawn {
    ids: Vec<Id>,
    /// Running sums of the saves' weights
    cumulative: Vec<u64>,
}

impl Drawn {
    fn of(saves: impl Iterator<Item = (Id, u64)>) -> Self {
        let (ids, weights) = saves.unzip();
        Drawn { ids, cumulative: cumulative(weights).collect() }
    }

    fn pick(&self, dice: &mut Dice) -> Id {
        self.ids[dice.drawn(&self.cumulative)]
    }
}

impl Choice {
    /// And whether it goes toward a goal.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> (Id, bool) {
        let archive = &world.archive;
        loop {
            if self.left == 0 || archive.len() * 100 > self.crowd.ids.len() * 101 {
                self.weigh(world);
            }
            self.left -= 1;
            let party = (!self.toward.is_empty() && dice.chance(TOWARD_GOALS)).then(|| &self.toward[dice.below(self.toward.len() as u64) as usize]);
            let id = party.unwrap_or(&self.crowd).pick(dice);
            if if party.is_some() { archive.find(id) } else { archive.get(id) }.is_some() {
                return (id, party.is_some());
            }
            self.left = 0;
        }
    }

    fn weigh(&mut self, world: &World) {
        let weight = weights(&world.archive);
        self.toward = parties(world, &weight).into_iter().map(|room| Drawn::of(room.into_iter())).collect();
        self.crowd = Drawn::of(world.archive.saves().map(|(id, save)| (id, weight(save))));
        self.left = REUSE.max(self.crowd.ids.len() / 1000);
    }
}

fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
    weights.into_iter().scan(0, |sum, weight| { *sum += weight; Some(*sum) })
}

/// What a save's turns are by, awake or asleep: how the awake look and how old their ground is.
pub fn weights(archive: &Archive) -> impl Fn(&Save) -> u64 + '_ {
    let mut looks: FxHashMap<i64, u64> = FxHashMap::default();
    archive.saves().for_each(|(_, save)| *looks.entry(save.look).or_default() += 1);
    let mut ages: Vec<Id> = archive.saves().map(|(_, save)| save.ground).collect();
    ages.sort_unstable();
    let at_least_as_old = move |save: &Save| ages.partition_point(|&ground| ground <= save.ground) as u64;
    move |save| {
        let alike = archive.crowd(&save.place).max(1) as u64 * looks.get(&save.look).unwrap_or(&1);
        (rarely_tried(save.tries) * at_least_as_old(save) / alike).max(1)
    }
}

/// 2^20 / sqrt(1 + tries), rounded down.
fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}
