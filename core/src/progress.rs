//! How far she is with each goal, as people are told: by the diary whenever who goes was found anew, by the run's log and by `explorer show`. Nothing here steers play.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::counts::{Entry, Hoard};
use crate::dreams::Win;
use crate::goals::{with_given, Asks, Goal, Way};
use crate::lines::Id;
use crate::place::Point;
use crate::turns::{Goer, Toward};
use crate::world::World;

/// A goal, what it takes, and who is on the way
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Progress {
    pub goal: Goal,
    pub ways: Vec<KnownWay>,
    /// What any way takes, an amount by its levels
    pub needs: Vec<Need>,
    /// Who has a price
    pub going: usize,
    /// Who stands in a last room, with a price or without
    pub next_door: usize,
    /// How many more know no way
    pub lost: usize,
    /// Where the goal is to stand in a room that somebody came to: how many are left out, for they stand there already or hold no more than the fullest who came. None: nobody is
    pub left_out: Option<usize>,
    pub foremost: Option<Saver>,
    /// Of those who hold the most of the supplies that any way takes, all together and by levels, the foremost
    pub fullest: Option<Saver>,
}

/// What is known of a way (goals.rs)
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct KnownWay {
    /// The room where its last step is made
    pub room: Point,
    /// The number that is moved on there
    pub moves: Option<Goal>,
    pub took: Vec<Took>,
}

/// The same items that some dreams took this way
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Took {
    pub items: BTreeSet<Goal>,
    pub dreams: u64,
    /// How many saves hold them all, or gave them for the way on
    pub held_by: u64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Need {
    pub goal: Goal,
    pub held_by: u64,
    /// To win it: none has a dream's items. An amount has none here, for it is won nearly everywhere
    pub ways: Vec<KnownWay>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Saver {
    pub id: Id,
    pub room: Point,
    /// How many tries her way is reckoned to cost
    pub price: u64,
    /// The items that some dream took and she hasn't
    pub lacks: BTreeSet<Goal>,
}

impl From<Goer<'_>> for Saver {
    fn from(Goer { id, stand: (price, _, room), means }: Goer) -> Self {
        Saver { id, room, price, lacks: means.lacks.clone() }
    }
}

/// How many saves hold the same of what is asked for
struct Holders(BTreeMap<BTreeSet<Goal>, u64>);

impl Holders {
    fn new(world: &World, asks: &Asks, needs: &BTreeSet<Goal>) -> Self {
        let bytes: BTreeSet<usize> = needs.iter().filter_map(Goal::wins).map(|(byte, _)| byte).collect();
        let (places, asked): (Vec<usize>, Vec<Entry>) = world.archive.hoard.0.iter().copied().enumerate().filter(|(_, entry)| bytes.contains(&entry.byte)).unzip();
        let hoard = Hoard(asked);
        let mut alike: FxHashMap<(Vec<u8>, BTreeSet<Win>), u64> = FxHashMap::default(); // saves are many, what they hold of what is asked for is mostly the same
        for (_, save) in world.archive.saves() {
            *alike.entry((places.iter().map(|&k| save.visit.held[k]).collect(), asks.given(save))).or_default() += 1;
        }
        let mut holders = BTreeMap::new();
        for ((held, given), many) in alike {
            let held = with_given(&hoard, &held, &given);
            *holders.entry(needs.iter().filter(|need| need.is_held(&hoard, &held)).copied().collect()).or_default() += many;
        }
        Holders(holders)
    }

    fn of(&self, all: &BTreeSet<Goal>) -> u64 {
        self.0.iter().filter(|(held, _)| all.is_subset(held)).map(|(_, many)| many).sum()
    }
}

/// With each goal of those who go.
pub fn progress(world: &World, going: &[Toward]) -> Vec<Progress> {
    let rooms = rooms(world);
    let known = |way: &Way, holders: &Holders| {
        let mut times: BTreeMap<&BTreeSet<Goal>, u64> = BTreeMap::new();
        way.took.iter().for_each(|took| *times.entry(took).or_default() += 1);
        let took = times.into_iter().map(|(items, dreams)| Took { items: items.clone(), dreams, held_by: holders.of(items) }).collect();
        KnownWay { room: rooms[way.last.room as usize], moves: way.moves, took }
    };
    going.iter().map(|toward| {
        let (asks, needs) = (&toward.search.asks, toward.search.takes());
        let holders = Holders::new(world, asks, &needs);
        let need = |goal: &Goal| {
            let ways = if goal.is_amount() { &[] } else { asks.ways_to(goal) };
            Need { goal: *goal, held_by: holders.of(&[*goal].into()), ways: ways.iter().map(|way| known(way, &holders)).collect() }
        };
        let [foremost, fullest] = toward.foremost_and_fullest().map(|goer| goer.map(Saver::from));
        let (going, lost) = (toward.going(), toward.lost);
        let goal = toward.goal();
        let left_out = matches!(goal, Goal::Stand(room) if world.rooms.contains_key(&room)).then(|| world.archive.len() - going - lost);
        Progress { goal, ways: asks.last.iter().map(|way| known(way, &holders)).collect(), needs: needs.iter().map(need).collect(), going, next_door: toward.how_many_next_door(), lost, left_out, foremost, fullest }
    }).collect()
}

/// Every room a try came to, the newest last.
pub fn rooms(world: &World) -> Vec<Point> {
    world.rooms.iter().map(|(room, number)| (number, *room)).collect::<BTreeMap<_, _>>().into_values().collect()
}
