//! Which save is played next. Those of one spot with the same items count as one: rarely tried, few at their spot, with a rare look, on young ground.
//! Among them the least tried take turns. What is left of a boss is news to its room like an item: each amount never seen there starts the count of tries anew.
//! So a real boss draws tries for as long as he gets weaker, while a timer taken for one has soon shown all its values.
#![forbid(unsafe_code)]
use rustc_hash::FxHashMap;

use crate::archive::Archive;
use crate::dice::Dice;
use crate::goals::parties;
use crate::log::Id;
use crate::place::Place;
use crate::world::World;

const REUSE: usize = 200; // choices by the same weights: at least this many, or a thousandth of the archive

const TOWARD_GOALS: f64 = 0.5; // of the tries while there are goals: with run::DREAMS a third of the frames each for free play, goals and dreaming (Josh, Dec 25)

#[derive(Default)]
pub struct Choice {
    crowd: Drawn,
    left: usize,
    /// Who goes toward a goal: by room, by party
    toward: Vec<Vec<Drawn>>,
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
            let party = (!self.toward.is_empty() && dice.chance(TOWARD_GOALS)).then(|| any(any(&self.toward, dice), dice));
            let id = party.unwrap_or(&self.crowd).pick(dice);
            if archive.get(id).is_some() {
                return (id, party.is_some());
            }
            self.left = 0;
        }
    }

    fn weigh(&mut self, world: &World) {
        let weights = weights(&world.archive);
        self.toward = parties(world, &weights).into_iter().map(|room| room.into_iter().map(|party| Drawn::of(party.into_iter())).collect()).collect();
        self.crowd = Drawn::of(world.archive.saves().map(|(id, _)| id).zip(weights));
        self.left = REUSE.max(self.crowd.ids.len() / 1000);
    }
}

fn any<'a, T>(of: &'a [T], dice: &mut Dice) -> &'a T {
    &of[dice.below(of.len() as u64) as usize]
}

fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
    weights.into_iter().scan(0, |sum, weight| { *sum += weight; Some(*sum) })
}

/// The saves at one spot that hold the same items.
struct Group<'a> {
    held: &'a [u8],
    look: i64,
    /// Its youngest
    ground: Id,
    /// Of its saves made since then
    tries: u64,
    /// The tries of its least tried saves, and how many those are
    least: u64,
    sharing: u64,
    /// Groups at its spot
    crowd: u64,
}

/// Each save's, in the archive's order.
pub fn weights(archive: &Archive) -> Vec<u64> {
    let (mut groups, mut at) = (Vec::<Group>::with_capacity(archive.len()), FxHashMap::<Place, Vec<usize>>::default());
    let of: Vec<usize> = archive.saves().map(|(_, save)| {
        let there = at.entry(save.place).or_default();
        let known = there.iter().copied().find(|&k| archive.hoard.same_items(groups[k].held, &save.visit.held));
        let k = known.unwrap_or_else(|| {
            groups.push(Group { held: &save.visit.held, look: save.look, ground: save.ground, tries: 0, least: save.tries, sharing: 0, crowd: 0 });
            there.push(groups.len() - 1);
            groups.len() - 1
        });
        groups[k].ground = groups[k].ground.max(save.ground);
        groups[k].least = groups[k].least.min(save.tries);
        k
    }).collect();
    for ((id, save), &k) in archive.saves().zip(&of) {
        let group = &mut groups[k];
        group.tries += if id >= group.ground { save.tries } else { 0 };
        group.sharing += u64::from(save.tries == group.least);
    }
    at.values().for_each(|there| there.iter().for_each(|&k| groups[k].crowd = there.len() as u64));
    let mut looks = FxHashMap::<i64, u64>::default();
    groups.iter().for_each(|group| *looks.entry(group.look).or_default() += 1);
    let mut ages: Vec<Id> = groups.iter().map(|group| group.ground).collect();
    ages.sort_unstable();
    let weights: Vec<u64> = groups.iter().map(|group| {
        let at_least_as_old = ages.partition_point(|&ground| ground <= group.ground) as u64;
        rarely_tried(group.tries) * at_least_as_old / (group.crowd * looks[&group.look])
    }).collect();
    archive.saves().zip(of).map(|((_, save), k)| if save.tries == groups[k].least { (weights[k] / groups[k].sharing).max(1) } else { 1 }).collect()
}

/// 2^20 / sqrt(1 + tries), rounded down.
fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}
