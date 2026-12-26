//! All a run knows, as its log's records tell it: a live run and one that goes on from its file take in the same records by the same function.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use anyhow::{Context, Result};
use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::counts::{new_items, Pickups, Tally};
use crate::dreams::{bosses, Boss, Dream, Known};
use crate::keep::Visit;
use crate::log::{Arrival, Id, Record, SaveRecord};
use crate::place::{within_a_screen, Anchors, Place, Point};
use crate::supplies::Evidence;

const LEARN_EVERY: u64 = 1_000_000; // frames between looks at what is worth holding, at least
const LEARN_FRAMES_A_PLACE: u64 = 250; // each costs a read of every save, so the wait grows with them

/// The memory of a save and of the one it came from.
pub struct Memories {
    pub before: Vec<u8>,
    pub now: Vec<u8>,
}

#[derive(Clone, Debug, PartialEq)]
pub struct World {
    pub archive: Archive,
    pub tally: Tally,
    pub pickups: Pickups,
    pub evidence: Evidence,
    pub known: Known,
    pub dreams: Vec<Dream>,
    pub bosses: Vec<Boss>,
    /// Looks that say where she is, in the order adopted
    pub anchors: Vec<(u32, Option<Point>)>,
    anchored: Anchors,
    /// Every room a try came to, by its number in the file
    pub rooms: FxHashMap<Point, u32>,
    pub frames: u64,
    pub dreamt: u64,
    pub tries: u64,
    pub made: u64,
    /// Each milestone's first time
    pub reached: BTreeMap<String, u64>,
    pub beaten: Option<Id>,
    learned_at: u64,
    learn_now: bool,
}

impl World {
    pub fn new(origin: Vec<u8>, clocks: &[u32], budget: usize) -> Self {
        World {
            archive: Archive::new(budget),
            tally: Tally::new(origin),
            pickups: Pickups::new(clocks),
            evidence: Evidence::default(),
            known: Known::default(),
            dreams: Vec::new(),
            bosses: Vec::new(),
            anchors: Vec::new(),
            anchored: FxHashMap::default(),
            rooms: FxHashMap::default(),
            frames: 0,
            dreamt: 0,
            tries: 0,
            made: 0,
            reached: BTreeMap::new(),
            beaten: None,
            learned_at: 0,
            learn_now: false,
        }
    }

    /// memories: a save's.
    pub fn take(&mut self, id: Id, record: Record, memories: Option<Memories>) -> Result<()> {
        match record {
            Record::Began { .. } => {}
            Record::Save(save) => self.take_save(id, save, memories.context("a save without its memory")?),
            Record::Tried(tried) => {
                self.frames += tried.frames;
                self.tries += 1;
                self.rooms.extend((self.rooms.len() as u32..).zip(tried.new_rooms).map(|(number, room)| (room, number)));
                self.archive.tried(tried.start, tried.frames);
                tried.anchors.into_iter().for_each(|(look, origin)| self.anchor(look, origin));
                tried.reached.into_iter().for_each(|name| { self.reached.entry(name).or_insert(self.frames); });
                if !tried.acquired.is_empty() || !tried.in_play.is_empty() {
                    self.pickups.see(&tried.acquired, &tried.in_play);
                    self.learn_now |= new_items(&self.tally, &self.pickups, &self.bosses, &self.archive.hoard);
                }
                self.archive.trim(&self.bosses);
            }
            Record::Hoard { hoard, held, evidence } => {
                self.evidence = evidence;
                (self.learned_at, self.learn_now) = (self.frames, false);
                if let Some(held) = held {
                    self.archive.rehoard(hoard, held);
                }
            }
            Record::Dreamt(dreams) => {
                let frames: u64 = dreams.iter().map(|dream| dream.frames).sum();
                self.frames += frames;
                self.dreamt += frames;
                self.dreams.extend(dreams);
                self.bosses = bosses(&self.dreams);
                self.archive.forget_bosses(&self.bosses);
            }
        }
        Ok(())
    }

    fn take_save(&mut self, id: Id, record: SaveRecord, Memories { before, now }: Memories) {
        let SaveRecord { parent, length, place, position, look, held, style, .. } = record;
        let save = Save { place, visit: Visit { held, length }, parent, position, look, style, at: self.frames, tries: 0, found: 0, ground: id };
        if !self.archive.offer(id, save) {
            return;
        }
        self.made += 1;
        if place == Place::Beaten {
            self.beaten.get_or_insert(id);
        }
        self.known.see(&now);
        if let Some(room) = place.room().filter(|_| parent != Id(0)) {
            self.tally.count(&before, &now, room);
        }
    }

    /// What a try's record says of the rooms it came to, each told once: those new to the run, and its arrivals.
    pub fn numbered(&self, came: Vec<(Point, Vec<u8>)>) -> (Vec<Point>, Vec<Arrival>) {
        let new: Vec<Point> = came.iter().map(|(room, _)| *room).filter(|room| !self.rooms.contains_key(room)).collect();
        let numbers: FxHashMap<Point, u32> = new.iter().copied().zip(self.rooms.len() as u32..).collect();
        let number = |room| *self.rooms.get(&room).unwrap_or_else(|| &numbers[&room]);
        let came = came.into_iter().map(|(room, levels)| Arrival { room: number(room), levels }).collect();
        (new, came)
    }

    /// The first sighting of a look counts; another far from it says that rooms share the look, and then it tells nothing.
    fn anchor(&mut self, look: u32, origin: Option<Point>) {
        let adopted = match (self.anchored.get(&look), origin) {
            (None, _) => origin,
            (Some(Some(known)), Some(origin)) if within_a_screen(*known, origin) => return,
            (Some(None), _) => return,
            (Some(Some(_)), _) => None,
        };
        self.anchored.insert(look, adopted);
        self.anchors.push((look, adopted));
    }

    /// Whether it is time to learn anew what is worth holding.
    pub fn learns_next(&self) -> bool {
        self.learn_now || self.frames - self.learned_at > LEARN_EVERY.max(LEARN_FRAMES_A_PLACE * self.archive.places() as u64)
    }

    pub fn save(&self, id: Id) -> Result<&Save> {
        self.archive.get(id).with_context(|| format!("no live save {}", id.0))
    }
}
