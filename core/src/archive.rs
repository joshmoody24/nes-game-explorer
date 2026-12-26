//! The saves worth keeping, by place.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use rustc_hash::{FxHashMap, FxHashSet};

use crate::counts::{Entry, Hoard};
use crate::dreams::{furthest, Boss, Level};
use crate::keep::{contest, Visit};
use crate::log::Id;
use crate::place::{Place, Point};

const SLACK: usize = 16; // the archive may pass its budget by a 16th, so that many new saves pay for a sort of all
const SPARED: usize = 16; // a 16th of the budget is for the saves furthest along with a boss

#[derive(Clone, Debug, PartialEq)]
pub struct Save {
    pub place: Place,
    pub visit: Visit,
    /// Id(0): none, the run began here
    pub parent: Id,
    pub position: Point,
    pub look: i64,
    pub style: Vec<i16>,
    /// Frames the run had played when it was found
    pub at: u64,
    pub tries: u64,
    /// Saves its tries found
    pub found: u64,
    /// The save that made its ground new: the first at its place, or a later one that first brought an item it holds to its room
    pub ground: Id,
}

#[derive(Clone, Debug, PartialEq)]
struct Spot {
    first: Id,
    /// Those who would stay had nobody named a boss
    best: Vec<Id>,
    /// And the healthiest for each amount left of one
    against: FxHashMap<Level, Id>,
    /// Given up for room, not beaten: finding the same again is no news
    pruned: Vec<(Id, Visit)>,
}

impl Spot {
    fn new(first: Id) -> Self {
        Spot { first, best: Vec::new(), against: FxHashMap::default(), pruned: Vec::new() }
    }

    fn turns_away(&self, visit: &Visit) -> bool {
        self.pruned.iter().any(|(_, old)| old.beats(visit))
    }

    /// Some twice.
    fn live(&self) -> impl Iterator<Item = Id> + '_ {
        self.best.iter().chain(self.against.values()).copied()
    }

    fn keeps(&self, id: Id, visit: &Visit) -> bool {
        self.best.contains(&id) || visit.left.iter().any(|level| self.against.get(level) == Some(&id))
    }
}

/// What a visit wins at a spot.
struct Win {
    /// Whom it drives from the best; None: it is none of them
    from_best: Option<Vec<Id>>,
    against: Vec<Level>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Archive {
    pub hoard: Hoard,
    budget: usize,
    saves: BTreeMap<Id, Save>,
    spots: FxHashMap<Place, Spot>,
    /// The first save to hold an item in a room
    brought: FxHashMap<(u32, u8, u8, Point), Id>,
    /// Frames of the tries begun in each room
    pub played: FxHashMap<Point, u64>,
}

impl Archive {
    pub fn new(budget: usize) -> Self {
        Archive { hoard: Hoard::default(), budget, saves: BTreeMap::new(), spots: FxHashMap::default(), brought: FxHashMap::default(), played: FxHashMap::default() }
    }

    pub fn len(&self) -> usize {
        self.saves.len()
    }

    pub fn is_empty(&self) -> bool {
        self.saves.is_empty()
    }

    pub fn get(&self, id: Id) -> Option<&Save> {
        self.saves.get(&id)
    }

    /// The live saves, oldest first.
    pub fn saves(&self) -> impl Iterator<Item = (Id, &Save)> {
        self.saves.iter().map(|(&id, save)| (id, save))
    }

    pub fn places(&self) -> usize {
        self.spots.len()
    }

    /// Saves that only a boss's name keeps.
    pub fn kept_for_bosses(&self) -> usize {
        self.saves().filter(|&(id, save)| !self.is_best(id, save)).count()
    }

    fn is_best(&self, id: Id, save: &Save) -> bool {
        self.spots[&save.place].best.contains(&id)
    }

    /// Every visit that one with as much left of its room's bosses must better.
    pub fn visits(&self, place: &Place, left: &[Level]) -> Vec<Visit> {
        let Some(spot) = self.spots.get(place) else { return Vec::new() };
        let live = spot.best.iter().chain(left.iter().filter_map(|level| spot.against.get(level))).map(|id| &self.saves[id].visit);
        live.chain(spot.pruned.iter().map(|(_, visit)| visit)).filter(|visit| visit.left == left).cloned().collect()
    }

    /// Whether offer would keep such a save.
    pub fn wants(&self, place: &Place, visit: &Visit) -> bool {
        self.spots.get(place).is_none_or(|spot| !spot.turns_away(visit) && self.win(spot, visit).is_some())
    }

    fn win(&self, spot: &Spot, visit: &Visit) -> Option<Win> {
        let best: Vec<&Visit> = spot.best.iter().map(|old| &self.saves[old].visit).collect();
        let from_best = contest(&self.hoard, visit, &best).map(|beaten| beaten.into_iter().map(|k| spot.best[k]).collect());
        let poorer = best.iter().any(|old| self.hoard.has_more_items(&old.held, &visit.held));
        let healthiest = |level: &Level| spot.against.get(level).is_none_or(|old| visit.healthier(&self.saves[old].visit, &self.hoard));
        let against: Vec<Level> = visit.left.iter().copied().filter(|level| !poorer && healthiest(level)).collect();
        (from_best.is_some() || !against.is_empty()).then_some(Win { from_best, against })
    }

    /// Keeps a save unless those at its place make it unnecessary. save's tries, found and ground are the archive's to say.
    pub fn offer(&mut self, id: Id, mut save: Save) -> bool {
        let spot = self.spots.entry(save.place).or_insert_with(|| Spot::new(id));
        if spot.turns_away(&save.visit) {
            return false;
        }
        let first = spot.first;
        (save.tries, save.found) = (0, 0);
        if !self.join(id, &mut save) {
            return false;
        }
        save.ground = first.max(self.first_with(&save, id));
        if let Some(parent) = self.saves.get_mut(&save.parent) {
            parent.found += 1;
        }
        self.saves.insert(id, save);
        true
    }

    /// Whether save stays at its place. The tries of those with the same items whom it drives out go on being counted as its own.
    fn join(&mut self, id: Id, save: &mut Save) -> bool {
        let Some(Win { from_best, against }) = self.win(&self.spots[&save.place], &save.visit) else { return false };
        let spot = self.spots.get_mut(&save.place).expect("its place was entered");
        let before: Vec<Id> = spot.live().collect();
        spot.against.extend(against.into_iter().map(|level| (level, id)));
        if let Some(beaten) = from_best {
            spot.best.retain(|old| !beaten.contains(old));
            spot.best.push(id);
            spot.against.retain(|_, old| *old == id || !self.hoard.has_more_items(&save.visit.held, &self.saves[old].visit.held));
        }
        spot.pruned.retain(|(_, old)| !save.visit.beats(old));
        let gone: Vec<Id> = before.into_iter().filter(|old| !spot.keeps(*old, &self.saves[old].visit)).collect();
        for old in gone.iter().filter_map(|old| self.saves.remove(old)).filter(|old| self.hoard.same_items(&old.visit.held, &save.visit.held)) {
            save.tries += old.tries;
            save.found += old.found;
        }
        true
    }

    /// The latest of the saves that first brought one of save's items to its room; an item not known there came with since.
    fn first_with(&mut self, save: &Save, since: Id) -> Id {
        let Some(room) = save.place.room() else { return since };
        let held = |entry: &Entry| self.hoard.position(entry.byte, entry.mask).map_or(0, |k| save.visit.held[k]);
        let items: Vec<(u32, u8, u8)> = self.hoard.items().map(|entry| (entry.byte, entry.mask, held(&entry))).filter(|&(.., held)| held > 0).collect();
        items.into_iter().map(|(byte, mask, held)| *self.brought.entry((byte, mask, held, room)).or_insert(since)).max().unwrap_or(Id(0))
    }

    /// A try from start ended.
    pub fn tried(&mut self, start: Id, frames: u64) {
        if let Some(save) = self.saves.get_mut(&start) {
            save.tries += 1;
            if let Some(room) = save.place.room() {
                *self.played.entry(room).or_default() += frames;
            }
        }
    }

    /// Gives up saves past the budget: first those only a boss's name keeps, so a false one costs other places next to nothing; then the least productive,
    /// the oldest first among equals.
    pub fn trim(&mut self) {
        if self.saves.len() <= self.budget + self.budget / SLACK {
            return;
        }
        let worth = |(id, save): (Id, &Save)| (self.is_best(id, save), (1 + save.found) as f64 / (1 + save.tries) as f64, id);
        let mut ranked: Vec<(bool, f64, Id)> = self.saves().map(worth).collect();
        ranked.sort_by(|a, b| b.partial_cmp(a).expect("counts are numbers"));
        let ranked: Vec<Id> = ranked.into_iter().map(|(.., id)| id).collect();
        let spared = self.furthest(&ranked);
        let room = self.budget.saturating_sub(spared.len());
        let given_up: Vec<Id> = ranked.into_iter().filter(|id| !spared.contains(id)).skip(room).collect();
        given_up.into_iter().for_each(|id| self.prune(id));
    }

    fn furthest(&self, ranked: &[Id]) -> FxHashSet<Id> {
        let with_room = |id: &Id| self.saves[id].place.room().map(|room| (*id, room, self.saves[id].visit.left.as_slice()));
        let saves: Vec<_> = ranked.iter().filter_map(with_room).collect();
        let has_won = |id: Id, boss: &Boss| {
            let left = |entry: &Entry| boss.death.iter().any(|&(byte, _, now)| byte == entry.byte as usize && entry.mask & now != 0);
            self.hoard.items().filter(left).any(|entry| self.hoard.position(entry.byte, entry.mask).is_some_and(|k| self.saves[&id].visit.held[k] > 0))
        };
        furthest(&self.hoard.bosses, &saves, has_won, self.budget / SPARED).into_iter().collect()
    }

    fn prune(&mut self, id: Id) {
        let Some(save) = self.saves.remove(&id) else { return };
        let spot = self.spots.get_mut(&save.place).expect("a save's place is known");
        spot.best.retain(|&live| live != id);
        spot.against.retain(|_, live| *live != id);
        spot.pruned.push((id, save.visit));
    }

    /// Every save the archive compares others with, by id: live and pruned.
    pub fn compared(&self) -> BTreeMap<Id, (Place, &Visit)> {
        let pruned = self.spots.iter().flat_map(|(&place, spot)| spot.pruned.iter().map(move |(id, visit)| (*id, (place, visit))));
        self.saves.iter().map(|(&id, save)| (id, (save.place, &save.visit))).chain(pruned).collect()
    }

    /// From now on hoard is what counts. visits: what the compared are by it, in their order. They compete anew at each place, oldest first.
    pub fn rehoard(&mut self, hoard: Hoard, visits: Vec<Visit>) {
        let mut visits: FxHashMap<Id, Visit> = self.compared().into_keys().zip(visits).collect();
        self.hoard = hoard;
        for spot in self.spots.values_mut() {
            spot.best.clear();
            spot.against.clear();
            spot.pruned.iter_mut().for_each(|(id, visit)| *visit = visits.remove(id).expect("told of every save"));
        }
        for (id, mut save) in std::mem::take(&mut self.saves) {
            save.visit = visits.remove(&id).expect("told of every save");
            if self.join(id, &mut save) {
                // An item listed only now makes no ground young where its holder already stood.
                save.ground = save.ground.max(self.first_with(&save, save.ground));
                self.saves.insert(id, save);
            } else if let Some(heir) = self.spots[&save.place].live().find(|live| self.hoard.same_items(&self.saves[live].visit.held, &save.visit.held)) {
                let heir = self.saves.get_mut(&heir).expect("it is live");
                heir.tries += save.tries;
                heir.found += save.found;
            }
        }
    }
}
