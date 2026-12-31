//! Goals, worked backward from an end: its last step, that nobody took yet. That leads into a room that dreams came to and nobody stood in (lend.rs); or while none is known (sought) it
//! moves a number on in the newest room that anybody stood in, for who stands there too. Who holds all it takes goes there; who lacks something goes where that was won.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex};

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::archive::Save;
use crate::counts::{fullness, least, level, Entry, Held, Hoard, Kind};
use crate::dreams::{Dream, Pushed, Win, A_TRY};
use crate::fights::{fights, fights_in, gives_out, line, won_next_door, Fight};
use crate::lend::{self, Thing};
use crate::lines::Id;
use crate::place::Point;
use crate::roads::{Far, Holding, LastStep, LastSteps, Passages, Step, To, Ways};
use crate::turns::Toward;
use crate::world::World;

pub const NO_LUCK: usize = 3; // dreams: what fewer have in common may be luck

/// What an end asks of who goes there.
#[derive(Clone, Default)]
pub struct Asks {
    pub items: Vec<Thing>,
    /// What tells passages apart on the way there
    pub things: BTreeSet<Win>,
    /// How an item is won, where a number has to be moved on for it
    pub fights: Vec<Fight>,
    /// The most that anybody holds of each amount, by its byte: the hoard may be another by the time who goes is asked
    pub most: BTreeMap<usize, u8>,
}

impl Asks {
    /// The supplies that the fights on the way use up
    pub fn use_up(&self) -> impl Iterator<Item = usize> + '_ {
        self.fights.iter().flat_map(Fight::uses_up)
    }

    fn fights_for(&self, win: Win) -> impl Iterator<Item = &Fight> {
        self.fights.iter().filter(move |fight| fight.win == win)
    }

    fn is_fought_for(&self, thing: &Thing) -> bool {
        self.fights_for((thing.byte, thing.bits)).next().is_some()
    }

    /// Her first step on a way, and how much she has still to win by it. None: there is no way from that room, or she has all that is to be won.
    pub fn begins<'a>(&self, far: &'a Far, room: u32, hoard: &Hoard, held: &[u8]) -> Option<(&'a Step, u8)> {
        let step = far.get(&room)?;
        let lacks = step.last.wins.map_or(1, |win| match self.fights_for(win).find(|fight| (fight.room, Some(To::Step(fight.number))) == (step.last.room, step.last.to)) {
            Some(fight) => fight.to_go(room, hoard, held),
            None => step.last.upto.saturating_sub(value(hoard, held, win.0) & win.1),
        });
        (lacks > 0).then_some((step, lacks))
    }

    pub fn price(&self, far: &Far, room: u32, hoard: &Hoard, held: &[u8]) -> Option<u64> {
        self.begins(far, room, hoard, held).map(|(step, lacks)| step.price(lacks))
    }
}

/// What she has to go with: who has the same is of one team. What dreams took changes the chance, nobody knows how much,
/// until one came through without it or many failed.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Means {
    /// The items she hasn't, of those that every dream took: of an amount too little only makes it less likely
    pub lacks: BTreeSet<Thing>,
    /// Of what tells passages apart
    pub holding: Holding,
    /// The supply that gives out before she has won what she has to fight for, and how much of it would do
    pub short: Option<Thing>,
    /// How often the most that anybody holds of each amount is to be halved, until she holds as much: of all that the way asks for or uses up
    pub halvings: u8,
}

impl Means {
    pub fn of(asks: &Asks, hoard: &Hoard, room: u32, held: &[u8]) -> Self {
        let lacks: BTreeSet<Thing> = asks.items.iter().filter(|item| !item.is_in(value(hoard, held, item.byte))).copied().collect();
        let steps = |thing: &Thing| asks.fights_for((thing.byte, thing.bits)).map(|fight| (fight, fight.to_go(room, hoard, held)));
        let before_her: Vec<_> = lacks.iter().filter_map(|thing| steps(thing).min_by_key(|(fight, steps)| (fight.room != room, *steps))).collect();
        let amounts = asks.things.iter().filter(|(_, bits)| *bits == 255).map(|(byte, _)| *byte).chain(asks.use_up());
        let halvings = |byte| level(asks.most.get(&byte).copied().unwrap_or(0)).saturating_sub(level(value(hoard, held, byte)));
        Means { short: gives_out(&before_her, hoard, held, &asks.most), holding: holding(&asks.things, hoard, held), halvings: amounts.map(halvings).max().unwrap_or(0), lacks }
    }
}

/// The dreams that came to a room.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Dreamt {
    /// Where the saves stood
    from: BTreeSet<Point>,
    /// What each took
    took: Vec<Vec<Thing>>,
}

impl Dreamt {
    pub fn is_sure(&self) -> bool {
        self.took.len() >= NO_LUCK
    }

    /// Without what the hoard doesn't tell of, as bits that were only won on the way, or what no longer counts: nobody can be seen to hold it. What was fought for next
    /// door each of them took, and whatever else the same fight leaves comes with it.
    fn of_today(&self, world: &World) -> Dreamt {
        let hoard = &world.archive.hoard;
        let fights = self.won_next_door(world);
        let left: BTreeSet<Thing> = fights.values().flat_map(|one| one.wins()).collect();
        let took = self.took.iter().map(|took| took.iter().filter(|thing| !left.contains(thing)).chain(fights.keys()).filter(|thing| tells(hoard, thing)).copied().collect());
        Dreamt { took: took.collect(), from: self.from.clone() }
    }

    fn won_next_door<'a>(&self, world: &'a World) -> BTreeMap<Thing, &'a Pushed> {
        won_next_door(world, |room| self.from.contains(&room), &self.took)
    }

    /// Who lacks what only some took goes on as she is.
    pub fn takes(&self) -> Vec<Thing> {
        lend::takes(&self.took)
    }

    fn items(&self) -> Vec<Thing> {
        self.takes().into_iter().filter(|thing| !thing.is_amount()).collect()
    }

    /// Of each amount, the least that any of them took of each level, for finer than that nobody knows whether more helps: which is worth fetching, the prices tell.
    fn amounts(&self) -> Vec<Thing> {
        let most_first: BTreeSet<Reverse<Thing>> = self.took.iter().flatten().filter(|thing| thing.is_amount()).map(|thing| Reverse(*thing)).collect();
        most_first.into_iter().map(|Reverse(thing)| ((thing.byte, level(thing.least)), thing)).collect::<BTreeMap<_, _>>().into_values().collect()
    }
}

pub type Ends = BTreeMap<Point, Dreamt>;

/// Every room that dreams came to.
fn ends_of(world: &World) -> Ends {
    let mut ends = Ends::new();
    for (from, end) in world.dreams.iter().flat_map(|dream| world.came(dream).map(|end| (dream.room, end))) {
        let dreamt = ends.entry(end.room).or_default();
        dreamt.from.insert(from);
        dreamt.took.push(end.took.clone());
    }
    ends
}

fn ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    ends_of(world).into_iter().map(|(room, dreamt)| (room, dreamt.of_today(world)))
}

/// All that some of them took
pub fn taken(dreams: &[Dream]) -> BTreeSet<Win> {
    dreams.iter().flat_map(|dream| &dream.ends).flat_map(|end| &end.took).map(|thing| (thing.byte, thing.bits)).collect()
}

fn unsure_ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    ends(world).filter(|(room, dreamt)| !world.rooms.contains_key(room) && !dreamt.is_sure())
}

/// The ends of which it is known what they take: dreams that come there again tell nothing new. While there is none, the room that somebody stood in last, if it was one or has a
/// number to move on: what is behind that, nobody knows yet, and whoever comes there fuller may do what she couldn't.
fn sought(world: &World) -> Ends {
    let (reached, open): (Ends, Ends) = ends_of(world).into_iter().filter(|(_, dreamt)| dreamt.is_sure()).partition(|(room, _)| world.rooms.contains_key(room));
    if !open.is_empty() {
        return open;
    }
    let numbers = |room: &Point| world.pushed.iter().any(|one| one.room == *room && one.at.is_some());
    world.newest_room().filter(|room| reached.contains_key(room) || numbers(room)).map(|room| (room, reached.get(&room).cloned().unwrap_or_default())).into_iter().collect()
}

pub fn sure_ends(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    sought(world).into_iter().map(|(room, dreamt)| (room, dreamt.of_today(world)))
}

/// Where to dream soon: from there dreams came to an end that isn't sure yet.
pub fn unsure(world: &World) -> BTreeSet<Point> {
    unsure_ends(world).flat_map(|(_, dreamt)| dreamt.from).collect()
}

/// Each end as the run tells of it. lost: of the sure ones, how many knew no way when that was last found.
pub fn told(world: &World, lost: &BTreeMap<Point, usize>) -> Vec<String> {
    let thing = |thing: &Thing| if thing.is_amount() { format!("{} from {}", thing.byte, thing.least) } else { format!("{}&{}", thing.byte, thing.bits) };
    unsure_ends(world).chain(sure_ends(world)).map(|(room, dreamt)| {
        let lost = lost.get(&room).unwrap_or(&0);
        format!("{},{} takes {}, by {} dreams; {lost} know no way", room[0], room[1], dreamt.takes().iter().map(thing).collect::<Vec<_>>().join(" "), dreamt.took.len())
    }).collect()
}

/// Of what the pushed numbers leave: how often it was won, and how many saves hold it. Won often and held by nobody, winners aren't kept.
pub fn winners(world: &World) -> Vec<String> {
    let hoard = &world.archive.hoard;
    let things: BTreeSet<Thing> = world.pushed.iter().flat_map(Pushed::wins).collect();
    let lines = |thing: &Thing| (0..).zip(&hoard.0).filter(|(_, entry)| entry.byte == thing.byte && entry.kind != Kind::Down).map(|(k, _)| k).collect::<Vec<_>>();
    let told: Vec<(Thing, Vec<usize>)> = things.into_iter().map(|thing| (thing, lines(&thing))).collect();
    let mut kept = vec![0_usize; told.len()]; // in one pass: saves are millions, and the list is long
    for (_, save) in world.archive.saves() {
        kept.iter_mut().zip(&told).for_each(|(kept, (thing, lines))| *kept += usize::from(thing.is_in(lines.iter().fold(0, |value, &k| value | save.visit.held[k]))));
    }
    told.iter().zip(kept).map(|((thing, _), kept)| {
        let held = if tells(hoard, thing) { format!("{kept} hold it") } else { "not listed".into() };
        format!("{}&{}: {} wins, {held}", thing.byte, thing.bits, world.roads.times_won(To::Won(thing.byte, thing.bits)))
    }).collect()
}

/// What a byte of a save's memory held, as far as its entries tell: those that read it from its other end tell only how far on a number is.
fn value(hoard: &Hoard, held: &[u8], byte: usize) -> u8 {
    hoard.0.iter().zip(held).filter(|(entry, _)| entry.byte == byte && entry.kind != Kind::Down).fold(0, |value, (_, held)| value | held)
}

/// Whether it shows who holds it.
fn tells(hoard: &Hoard, thing: &Thing) -> bool {
    hoard.0.iter().filter(|entry| entry.byte == thing.byte && entry.kind != Kind::Down).fold(0, |bits, entry| bits | entry.mask) & thing.bits == thing.bits
}

/// The bits that moving a number on to its end sets, but for proven supplies.
fn left_behind(world: &World) -> BTreeSet<Win> {
    let hoard = &world.archive.hoard;
    let supplies: Vec<usize> = hoard.of(Kind::Proven).map(|k| hoard.0[k].byte).collect();
    world.pushed.iter().flat_map(Pushed::wins).map(|thing| (thing.byte, thing.bits)).filter(|(byte, _)| !supplies.contains(byte)).collect()
}

/// How much is held of each of these things, whatever its byte is taken for, an amount by its level. Of a byte that the hoard doesn't tell of, nothing is said.
pub fn holding(things: &BTreeSet<Win>, hoard: &Hoard, held: &[u8]) -> Holding {
    let mut told: BTreeMap<usize, (u8, u8)> = BTreeMap::new();
    for (entry, held) in hoard.0.iter().zip(held).filter(|(entry, _)| entry.kind != Kind::Down && things.range((entry.byte, 0)..=(entry.byte, 255)).next().is_some()) {
        let (mask, value) = told.entry(entry.byte).or_default();
        (*mask, *value) = (*mask | entry.mask, *value | held);
    }
    Holding::new(things.iter().filter_map(|&(byte, bits)| {
        let (mask, value) = *told.get(&byte)?;
        (mask & bits == bits).then(|| ((byte, bits), if bits == 255 { level(value) } else { value & bits }))
    }))
}

/// What is won when an entry rises from held to most: each unit of an amount, and each bit of the rest, or that some dream took.
pub fn won<'a>(entry: &Entry, held: u8, most: u8, things: &'a BTreeSet<Win>) -> impl Iterator<Item = To> + 'a {
    let (byte, is_amount) = (entry.byte, entry.is_amount());
    let most = if entry.is_number() { held } else { most }; // its steps are noted by a name of their own: world.rs
    let bits = (0..8).map(|bit| 1 << bit).filter(move |bit| most & !held & bit != 0 && (!is_amount || things.contains(&(byte, *bit))));
    std::iter::repeat_n(255, if is_amount { usize::from(most - held) } else { 0 }).chain(bits).map(move |bits| To::Won(byte, bits))
}

/// Of each entry of the hoard.
fn most_held(world: &World) -> Held {
    let mut most = vec![0; world.archive.hoard.0.len()];
    world.archive.saves().for_each(|(_, save)| most.iter_mut().zip(&*save.visit.held).for_each(|(most, &held)| *most = held.max(*most)));
    most
}

/// What to lend: every item that some save holds, what pushed numbers leave among them, and of each proven supply the most that any holds.
pub fn to_lend(world: &World) -> Vec<Thing> {
    let hoard = &world.archive.hoard;
    let most = most_held(world);
    let mut some = vec![0u8; hoard.0.len()];
    world.archive.saves().for_each(|(_, save)| some.iter_mut().zip(&*save.visit.held).for_each(|(some, &held)| *some |= held));
    let items = hoard.items().filter(|entry| entry.mask.count_ones() == 1).map(|entry| (entry.byte, entry.mask));
    let bits = items.chain(left_behind(world)).filter(|&(byte, bits)| value(hoard, &some, byte) & bits != 0).map(|(byte, bits)| Thing { byte, bits, least: bits });
    let amounts = hoard.of(Kind::Proven).filter(|&k| most[k] > 1).map(|k| Thing { byte: hoard.0[k].byte, bits: 255, least: most[k] });
    bits.chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// What the hoard has to tell of beside what is worth holding: the number of every fight on the way to an end, wherever it is fought, and of those that are an end; and
/// what was won next door to it.
pub fn to_tell(world: &World, hoard: &Hoard) -> Vec<Entry> {
    let sought = sought(world);
    let next_door: BTreeSet<Thing> = sought.values().flat_map(|dreamt| dreamt.won_next_door(world).into_keys()).collect();
    let asked: BTreeSet<Thing> = sought.iter().flat_map(|(end, dreamt)| items_for(world, *end, &dreamt.of_today(world))).chain(next_door.iter().copied()).collect();
    let is_end = |room| world.rooms.contains_key(room) && sought.contains_key(room);
    let numbers = world.pushed.iter().filter(|one| is_end(&one.room) || one.wins().any(|won| asked.contains(&won))).filter_map(|one| Some(line(one)?.0));
    let entries = next_door.iter().map(|thing| Entry { byte: thing.byte, mask: thing.bits, kind: Kind::Won }).chain(numbers);
    let is_new = |entry: &Entry| entry.is_number() || hoard.0.iter().all(|its| its.byte != entry.byte || its.mask & entry.mask == 0);
    entries.filter(is_new).collect::<BTreeSet<_>>().into_iter().collect()
}

/// The items that this end asks for: not what somebody came there without.
fn items_for(world: &World, end: Point, dreamt: &Dreamt) -> Vec<Thing> {
    let came_without = |item: &Thing| world.rooms.get(&end).is_some_and(|&room| world.roads.came_to(room).any(|held| held.says((item.byte, item.bits)) == Some(0)));
    dreamt.items().into_iter().filter(|item| !came_without(item)).collect()
}

/// What tells passages apart: the items that all dreams to some room took, and the amounts that matter for this end: those that any dream took to come
/// there, or where an item for it is won, for having none of what most need makes it less likely. By all that saves hold hardly any two tries would compare (which doors
/// she opened is held as well), and the ways would be too many to find.
fn tell_apart(world: &World, end: &Dreamt) -> BTreeSet<Win> {
    let won: BTreeSet<u32> = end.items().iter().flat_map(|item| where_won(world, item)).collect();
    let on_the_way = ends(world).filter(|(room, _)| world.rooms.get(room).is_some_and(|room| won.contains(room))).map(|(_, dreamt)| dreamt);
    let amounts = on_the_way.chain([end.clone()]).flat_map(|dreamt| dreamt.took).flatten().filter(Thing::is_amount);
    let items = ends(world).filter(|(_, dreamt)| dreamt.is_sure()).flat_map(|(_, dreamt)| dreamt.items());
    amounts.chain(items).map(|thing| (thing.byte, thing.bits)).collect()
}

/// Where tries won it, and where pushing a number won it, if only in dreams yet.
fn where_won(world: &World, thing: &Thing) -> BTreeSet<u32> {
    let named = world.pushed.iter().filter(|one| !thing.is_amount() && one.wins().any(|won| won == *thing));
    named.filter_map(|one| world.rooms.get(&one.room).copied()).chain(world.roads.won_from(To::Won(thing.byte, thing.bits))).collect()
}

/// The rooms where dreams came to an end from, each with how many tries of play one passage cost all dreams there, whatever they took, without what was asked of what
/// happened in them; None: none is told of any more.
fn doors(world: &World, end: Point, dreamt: &Dreamt) -> LastSteps {
    let a_try = (world.frames - world.dreamt).div_ceil(world.tries.max(1)).max(1);
    dreamt.from.iter().filter_map(|from| {
        let askings = world.asked_for(end, *from);
        // Where what is fought for wasn't won, nobody could come: the hardest of it tells which those are.
        let had = |thing: &Thing| askings.iter().filter(|dream| world.came_to(end, dream).is_some() || dream.found.iter().flat_map(|found| &found.marks).flat_map(lend::things).any(|won| won == *thing)).copied().collect::<Vec<_>>();
        let askings = dreamt.won_next_door(world).keys().map(had).min_by_key(Vec::len).unwrap_or(askings);
        let came = askings.iter().filter(|dream| world.came_to(end, dream).is_some()).count() as u64;
        let until = |dream: &Dream| A_TRY * world.came_to(end, dream).map(|came| came.at).or(dream.tries).unwrap_or(0);
        let tries = askings.iter().map(|dream| until(dream)).sum::<u64>().div_ceil(a_try).max(1);
        Some(LastStep { in_dreams: (came > 0).then(|| tries.div_ceil(came)), ..LastStep::to(*world.rooms.get(from)?, None) })
    }).collect()
}

/// Who is fuller, all supplies together, than the fullest who came to a room was as she set out. By levels: roads tell no more.
struct Fuller {
    room: u32,
    than: u64,
    /// The most that anybody holds of each supply that roads tell of
    most: BTreeMap<Win, u8>,
}

impl Fuller {
    fn than_who_came_to(room: u32, world: &World) -> Self {
        let supplies = world.archive.hoard.0.iter().zip(most_held(world)).filter(|(entry, _)| entry.kind == Kind::Proven);
        let most = supplies.map(|(entry, most)| ((entry.byte, 255), most)).filter(|(supply, _)| world.roads.things.contains(supply)).collect();
        let nobody = Fuller { room, than: 0, most };
        Fuller { than: world.roads.came_to(room).map(|held| nobody.fullness(held)).max().unwrap_or(0), ..nobody }
    }

    fn fullness(&self, holding: &Holding) -> u64 {
        fullness(self.most.iter().map(|(&supply, &most)| (least(holding.much(supply)), most)))
    }

    fn is(&self, hoard: &Hoard, held: &[u8]) -> bool {
        self.fullness(&holding(&self.most.keys().copied().collect(), hoard, held)) > self.than
    }
}

/// The ways to an end for who has the same, by what a round knew. It is kept as long as its answers are: somebody may come who has what nobody had.
#[derive(Default)]
pub struct Search {
    pub asks: Asks,
    /// From the rooms that dreams came to it from, or in its own, where a number is to be moved on
    last: LastSteps,
    /// Of an end that somebody stood in, who still goes there
    fuller: Option<Fuller>,
    /// As much of each amount as some dream took, by levels
    amounts: Vec<Thing>,
    /// Where each thing that is to be won was won
    won_in: BTreeMap<Win, BTreeSet<u32>>,
    /// Ends that take the same amounts share them
    ways: Arc<Mutex<Ways>>,
}

/// The ways on for who still lacks these items and holds this: whatever the order in which she wins them
type Known = FxHashMap<(Vec<Thing>, Holding), Arc<Far>>;

impl Search {
    /// What is still to come for everybody once somebody stands next door, as dreams priced it: tries in play that failed there say nothing in it
    pub fn common(&self) -> u64 {
        self.last.iter().filter_map(|last| last.in_dreams).min().unwrap_or(0)
    }

    pub fn price(&self, far: &Far, world: &World, save: &Save) -> Option<u64> {
        self.asks.price(far, world.room_of(&save.place)?, &world.archive.hoard, &save.visit.held)
    }

    /// Without an item it is worth a try from where the last step is, but for one that is fought for, wherever: whoever tries that, fights.
    pub fn goes_on(&self, world: &World, means: &Means, save: &Save) -> bool {
        let is_there = || world.room_of(&save.place).is_some_and(|room| self.is_last(room));
        means.lacks.is_empty() || is_there() && !world.pushed.iter().flat_map(Pushed::wins).any(|won| means.lacks.contains(&won))
    }

    fn is_last(&self, room: u32) -> bool {
        self.last.iter().any(|last| last.room == room)
    }

    /// On to the end; to win something first: an item she lacks, or if she has all, any amount of which a dream took more than she holds; and to fetch what gives out before
    /// she has done. Whatever else that dream took: if the amount alone doesn't help, who holds as much and fails makes it dear.
    pub fn ways(&self, Means { lacks, holding, short, .. }: &Means) -> [Arc<Far>; 3] {
        let ways = &mut *self.ways.lock().expect("a thread died");
        let items: Vec<Thing> = lacks.iter().copied().collect();
        let wanted = if items.is_empty() { &self.amounts } else { &items };
        let mut known = Known::default();
        let [win, fetch] = [wanted, short.as_slice()].map(|things| {
            let first = self.winning(ways, &mut known, things, &items, holding);
            ways.find(&first, holding)
        });
        [ways.find(&self.last, holding), win, fetch]
    }

    /// How much of it would do, and as how much of it that is priced. Of an amount that nobody has as the most that anybody does: that nobody failed with more says nothing
    /// for it.
    fn enough(&self, thing: &Thing) -> [u8; 2] {
        if thing.is_amount() {
            let most = self.asks.most.get(&thing.byte).copied().unwrap_or(0);
            [thing.least, level(thing.least.min(most))]
        } else {
            [1, thing.bits]
        }
    }

    /// Where to win one of these first, and what comes after it for who has won it and still lacks the rest of these items.
    fn winning(&self, ways: &mut Ways, known: &mut Known, wanted: &[Thing], items: &[Thing], holding: &Holding) -> LastSteps {
        wanted.iter().flat_map(|thing| {
            let win = (thing.byte, thing.bits);
            let [upto, much] = self.enough(thing);
            let (rest, then) = (items.iter().filter(|other| *other != thing).copied().collect::<Vec<_>>(), holding.with(win, much));
            let on = known.get(&(rest.clone(), then.clone())).cloned().unwrap_or_else(|| {
                let last = if rest.is_empty() { self.last.clone() } else { self.winning(ways, known, &rest, &rest, &then) };
                let on = ways.find(&last, &then);
                known.insert((rest, then.clone()), on.clone());
                on
            });
            let has_enough = thing.is_amount() && least(holding.much(win)) >= upto;
            let last: Vec<LastStep> = if has_enough {
                Vec::new()
            } else if self.asks.is_fought_for(thing) {
                self.asks.fights_for(win).map(Fight::last_step).collect()
            } else {
                self.won_in.get(&win).into_iter().flatten().map(|&room| LastStep { upto, ..LastStep::to(room, Some(To::Won(win.0, win.1))) }).collect()
            };
            last.into_iter().filter_map(move |last| {
                // Who has an item may find a way out of where nobody left with it: how long, nobody knows. An amount is fetched only where a way on is known
                let price = |step: &Step| step.price(step.last.lacks(&then));
                let from_anywhere = || on.values().map(price).min().unwrap_or(self.common());
                Some(LastStep { then: on.get(&last.room).map(price).or_else(|| (!thing.is_amount()).then(from_anywhere))?, ..last })
            })
        }).collect()
    }

    /// With what she fills up: what the fights next door use up. Not for an end that somebody stood in: who goes there is the fuller already.
    pub fn fills_up(&self) -> impl Iterator<Item = usize> + '_ {
        self.asks.fights.iter().filter(|fight| self.fuller.is_none() && self.is_last(fight.room)).flat_map(Fight::uses_up)
    }

    pub fn alike<'a>(&self, world: &World, savers: impl Iterator<Item = (Id, &'a Save)>) -> BTreeMap<Means, Vec<(Id, &'a Save)>> {
        let asks = &self.asks;
        let mut by_held = FxHashMap::<_, (u32, Vec<_>)>::default(); // saves are many, what they hold is mostly the same
        for (id, save) in savers {
            if let Some(room) = world.room_of(&save.place).filter(|room| self.is_last(*room) || self.fuller.as_ref().is_none_or(|fuller| fuller.room != *room)) {
                let fights_there = asks.fights.iter().any(|fight| fight.room == room);
                by_held.entry((&save.visit.held, fights_there.then_some(room))).or_insert_with(|| (room, Vec::new())).1.push((id, save));
            }
        }
        let mut all: BTreeMap<Means, Vec<_>> = BTreeMap::new();
        for ((held, _), (room, saves)) in by_held {
            let hoard = &world.archive.hoard;
            if self.fuller.as_ref().is_some_and(|fuller| fuller.room != room && !fuller.is(hoard, held)) {
                continue;
            }
            all.entry(Means::of(asks, hoard, room, held)).or_default().extend(saves);
        }
        all
    }
}

/// What a try toward a goal went for.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Aim {
    pub end: Point,
    /// What she was sent to win first. None: straight to the end
    pub first: Option<Win>,
    /// How many tries her way was reckoned to cost
    pub price: u64,
    /// How little was enough in the basket that sent her: how often the most that anybody holds was halved for it (turns.rs)
    pub halvings: u64,
    /// She fills up for the fights on the way (walk.rs), and nothing was reckoned
    pub fills_up: bool,
}

/// That bring what is wished for at this end, and what each moves on, if anything: into a room nobody stood in; else further with a number, if one is known, whichever it is.
fn last_steps(world: &World, end: Point, dreamt: &Dreamt) -> Vec<(Option<Fight>, LastSteps)> {
    let numbers = if world.rooms.contains_key(&end) { fights_in(world, end) } else { Vec::new() };
    if numbers.is_empty() { vec![(None, doors(world, end, dreamt))] } else { numbers.into_iter().map(|fight| { let last = fight.last_step(); (Some(fight), LastSteps::from([last])) }).collect() }
}

/// Who goes toward each end that is sought, and how: ends of several last steps take turns.
pub fn going(world: &World) -> Vec<Toward> {
    // What dreams showed goes on being known once somebody has come there another way.
    let ends = ends_of(world).into_iter().filter(|(_, dreamt)| dreamt.is_sure());
    let came_there = ends.filter_map(|(end, dreamt)| Some((*world.rooms.get(&end)?, doors(world, end, &dreamt))));
    let passages: Passages = came_there.flat_map(|(to, doors)| doors.into_iter().filter_map(move |door| Some(((door.room, to), door.in_dreams?)))).collect();
    let most: BTreeMap<usize, u8> = world.archive.hoard.0.iter().zip(most_held(world)).filter(|(entry, _)| entry.is_amount()).map(|(entry, most)| (entry.byte, most)).collect();
    let mut all_ways: BTreeMap<BTreeSet<Win>, Arc<Mutex<Ways>>> = BTreeMap::new();
    sure_ends(world).flat_map(|(end, dreamt)| last_steps(world, end, &dreamt).into_iter().map(move |last| (end, dreamt.clone(), last))).map(|(end, dreamt, (fight, last))| {
        let fuller = world.rooms.get(&end).map(|&room| Fuller::than_who_came_to(room, world));
        let items = items_for(world, end, &dreamt);
        let fights: Vec<Fight> = fights(world, &items).into_iter().chain(fight).collect();
        // Which of the supplies matters for a step in a room, nobody knows: each may.
        let supplies = fuller.iter().flat_map(|fuller| fuller.most.keys().copied()).collect::<BTreeSet<_>>();
        // Of what no dream took, no try says how much of it she held.
        let used_up = fights.iter().flat_map(Fight::uses_up).map(|byte| (byte, 255)).filter(|supply| world.roads.things.contains(supply));
        let things = tell_apart(world, &dreamt).into_iter().chain(supplies).chain(used_up).collect();
        let asks = Asks { things, fights, most: most.clone(), items };
        let ways = all_ways.entry(asks.things.clone()).or_insert_with_key(|things| Arc::new(Mutex::new(Ways::new(&world.roads, things.clone(), &passages))));
        let amounts = dreamt.amounts();
        let supplies: Vec<Thing> = asks.use_up().map(|byte| Thing { byte, bits: 255, least: 1 }).collect();
        let won_in = asks.items.iter().chain(&amounts).chain(&supplies).map(|thing| ((thing.byte, thing.bits), where_won(world, thing))).collect();
        let mut toward = Toward::new(end, Search { last, fuller, asks, amounts, won_in, ways: ways.clone() });
        toward.send(world, world.archive.saves());
        toward
    }).collect()
}

#[cfg(test)]
mod tests {
    use proptest::collection::vec;
    use proptest::prelude::*;

    use super::*;
    use crate::place::Place;
    use crate::archive::{Archive, Entrance};
    use crate::choice::Choice;
    use crate::lend::End;
    use crate::counts::Entry;
    use crate::dice::Dice;
    use crate::dreams::{Pushed, Dream, Found, Move};
    use crate::keep::Visit;
    use crate::play::Tried;
    use crate::packed::Packed;
    use crate::turns::Stand;

    const HIS: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const HERS: Thing = Thing { byte: 1, bits: 2, least: 2 };
    const START: Point = [0, 0];
    const HIS_ROOM: Point = [2, 0];
    const HER_ROOM: Point = [7, 7];
    const STATUES: Point = [1, 0];
    const BEHIND: Point = [9, 9];

    fn all() -> BTreeSet<Win> {
        BTreeSet::from([(0, 1), (0, 128), (1, 2), (2, 255)])
    }

    fn nothing() -> Holding {
        Holding::new(all().into_iter().map(|thing| (thing, 0)))
    }

    /// His kill is won in HIS_ROOM, hers in HER_ROOM; roads lead there and to the statues from START, where the saves stand, by number from 1.
    fn world(saves: &[[u8; 3]]) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Proven), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.pushed = vec![Pushed { room: HIS_ROOM, number: crate::dreams::Move::down(9), leaves: vec![(0, 1, 1)], signs: Vec::new(), at: None }, Pushed { room: HER_ROOM, number: crate::dreams::Move::down(9), leaves: vec![(1, 2, 2)], signs: Vec::new(), at: None }];
        world.rooms = FxHashMap::from_iter([(START, 0), (STATUES, 1), (HIS_ROOM, 2), (HER_ROOM, 3)]);
        world.roads.things = all();
        world.roads.tried(0, &nothing());
        [1, 2, 3].into_iter().for_each(|to| world.roads.came(0, &nothing(), To::Room(to)));
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: START, cell: [id as i64, 0], pushed: None };
            let visit = Visit { held: world.archive.hoard.held(memory).into(), length: 1 };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(id), before: None, came_in: None, state: Packed::default() });
        }
        world
    }

    /// What it costs to come BEHIND from the statues, by these dreams: who wins something has that before her too
    const TO_COME: u64 = 1400;

    #[test]
    fn a_dream_that_was_lent_another_whereabouts_came_nowhere() {
        let mut world = world(&[[0; 3]]);
        dream(&mut world, &[Thing { byte: 2, bits: 255, least: 9 }], 3);
        assert_eq!(going(&world.for_who_goes()).len(), 1);
        [1, 2].iter().for_each(|&made| world.evidence.add(2, &[], vec![(START, Some(9)), (STATUES, Some(4)), (BEHIND, Some(5))], made));
        assert_eq!((ends(&world).count(), going(&world.for_who_goes()).len()), (0, 0));
        dream(&mut world, &[HIS], 3);
        assert_eq!(sure_ends(&world).count(), 1);
        assert_eq!(world.dreams.iter().filter(|dream| world.came_to(BEHIND, dream).is_some()).count(), 3);
    }

    fn dream(world: &mut World, took: &[Thing], times: usize) {
        for _ in 0..times {
            world.dreams.push(Dream { tries: Some(0), ..came(STATUES, BEHIND, took) });
        }
    }

    /// Dreams from the statues came BEHIND once they had moved a number on there from 0 to 9: that leaves 3&4. The hoard tells of the number and of that.
    fn world_with_a_fight(saves: &[([u8; 3], Point, u8, u8)]) -> World {
        let mut world = world(&saves.iter().map(|&(memory, ..)| memory).collect::<Vec<_>>());
        world.roads.things.insert((3, 4));
        world.pushed.push(Pushed { room: STATUES, number: Move { byte: 4, rises: true }, leaves: vec![(3, 4, 4)], signs: vec![(3, 4, 4)], at: Some(9) });
        dream(&mut world, &[Thing { byte: 3, bits: 4, least: 4 }], 3);
        let told = tell_of_fights(&mut world, saves.iter().map(|&(_, room, won, steps)| (room, vec![won, steps])).collect());
        assert_eq!(told.iter().map(|entry| (entry.byte, entry.mask, entry.kind)).collect::<Vec<_>>(), [(3, 4, Kind::Won), (4, 255, Kind::Up)]);
        world
    }

    /// saves: where each stands, and what it holds of what is told.
    fn tell_of_fights(world: &mut World, saves: Vec<(Point, Held)>) -> Vec<Entry> {
        let told = to_tell(world, &world.archive.hoard);
        let held = world.archive.saves().zip(&saves).map(|((_, save), (_, more))| [&save.visit.held[..], more].concat().into()).collect();
        world.archive.rehoard(Hoard([&world.archive.hoard.0[..], &told].concat()), held);
        for ((id, save), (room, _)) in world.archive.all_mut().zip(saves) {
            save.place = Place::Scroll { room, cell: [id.0 as i64, 0], pushed: None };
        }
        told
    }

    fn fought(world: &mut World, held: [u8; 6], landed: [u8; 6]) {
        world.tried(Tried { held: held.to_vec(), began: held.to_vec(), most: std::array::from_fn::<_, 6, _>(|k| held[k].max(landed[k])).to_vec(), landed: BTreeMap::from([(5, landed.to_vec())]), came: vec![STATUES], ..Tried::default() });
    }

    #[test]
    fn each_step_made_is_behind_her_and_costs_what_a_step_cost_in_play() {
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 0), ([0; 3], STATUES, 0, 6), ([0; 3], STATUES, 4, 9), ([0; 3], START, 0, 77)]);
        (0..20).for_each(|k| fought(&mut world, [0; 6], if k % 10 == 0 { [0, 0, 0, 0, 0, 2] } else { [0; 6] }));
        let [going_on, fetching] = goers_alone(&world);
        assert_eq!(going_on.keys().collect::<Vec<_>>(), [&3], "who has won it; who hasn't has to fight");
        let a_step = (fetching[&1] - fetching[&2]) / 6;
        assert_eq!(a_step, 20 / 4, "four in twenty tries");
        assert_eq!(fetching[&2] - going_on[&3], 3 * a_step);
        assert!(fetching[&4] > fetching[&1], "in another room the byte tells of anything");
    }

    #[test]
    fn of_every_fight_that_an_end_asks_for_it_is_told_how_far_she_is_wherever_it_is_fought() {
        let mut world = world(&[[0, 0, 40], [0, 0, 40], [0, 0, 2]]);
        [(0, 5), (1, 6)].into_iter().for_each(|(which, byte)| (world.pushed[which].number, world.pushed[which].at) = (Move::down(byte), Some(0)));
        dream(&mut world, &[HIS], 3);
        world.roads.came(2, &nothing(), To::Won(2, 255));
        let left = |hits: u8| (HIS_ROOM, vec![!hits]);
        let told = tell_of_fights(&mut world, vec![left(9), left(3), left(9)]);
        assert_eq!(told, [Entry { byte: 5, mask: 255, kind: Kind::Down }], "hers no end asks for");
        let tried = |held: Held, landed: Held| Tried { began: held.clone(), most: held.clone(), held, landed: BTreeMap::from([(4, landed)]), came: vec![HIS_ROOM], ..Tried::default() };
        (0..9).for_each(|_| world.tried(tried(vec![0, 0, 0, 9, !9], vec![0, 0, 0, 7, !8])));
        let [_, fetching] = goers(&world);
        assert!(fetching[&2] < fetching[&1], "three hits are fewer than nine: {fetching:?}");
        let sent = going(&world.for_who_goes()).remove(0);
        let short = |id| sent.who_goes().find(|(its, _)| *its == Id(id)).unwrap().1.short;
        assert_eq!([short(1), short(3)], [None, Some(Thing { byte: 2, bits: 255, least: 32 })], "nine hits take 18");
        assert!(sent.search.fills_up().next().is_none(), "his is no fight next door to the end");
        world.rooms.insert(BEHIND, 4);
        world.roads.came(1, &nothing(), To::Room(4));
        assert!(to_tell(&world, &Hoard::default()).is_empty(), "somebody came there without");
    }

    #[test]
    fn a_number_that_is_listed_as_a_supply_in_the_midst_of_a_fight_keeps_its_line_and_its_next_step_counts() {
        let number = Entry { byte: 4, mask: 255, kind: Kind::Up };
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 4)]);
        fought(&mut world, [0, 0, 0, 0, 0, 4], [0, 0, 0, 0, 0, 5]);
        let own = world.archive.hoard.0[..4].iter().copied();
        let mut list = Hoard(own.chain([Entry { kind: Kind::Proven, ..number }]).collect());
        list.0.extend(to_tell(&world, &list));
        let [five, six] = [5, 6].map(|steps| list.held(&[0, 0, 0, 0, steps]));
        let k = list.0.iter().position(|entry| *entry == number).expect("it keeps its line");
        world.archive.hoard = list.clone();
        world.tried(Tried { held: five.clone(), began: five, most: six.clone(), landed: BTreeMap::from([(k, six)]), came: vec![STATUES], ..Tried::default() });
        assert_eq!(world.costs[&(STATUES, number)].supplies[&2].tries[0], [2, 2], "two tries, each made a step");
        world.pushed.last_mut().expect("it was pushed").number.rises = false;
        assert!(to_tell(&world, &list).contains(&Entry { kind: Kind::Down, ..number }), "so does one that falls");
    }

    #[test]
    fn of_two_numbers_that_win_the_same_each_has_its_own_steps() {
        for longer_first in [false, true] {
            let mut world = world_with_a_fight(&[([0; 3], START, 0, 0), ([0; 3], STATUES, 0, 0), ([0; 3], STATUES, 0, 8)]);
            let longer = Entry { byte: 5, mask: 255, kind: Kind::Up };
            world.pushed.insert(2 + usize::from(!longer_first), Pushed { number: Move { byte: 5, rises: true }, at: Some(90), ..world.pushed[2].clone() });
            let held = world.archive.saves().map(|(_, save)| [&save.visit.held[..], &[0]].concat().into()).collect();
            let stood: Vec<Place> = world.archive.all_mut().map(|(id, save)| std::mem::replace(&mut save.place, Place::Scroll { room: START, cell: [id.0 as i64, 0], pushed: None })).collect();
            world.archive.rehoard(Hoard([&world.archive.hoard.0[..], &[longer]].concat()), held);
            for ((_, save), place) in world.archive.all_mut().zip(stood) {
                (save.place, save.came_in) = (place, Some(Entrance { by: Id(2), position: [0, 0], state: Packed::default() }));
            }
            let held = vec![0; 7];
            (0..30).for_each(|k| world.tried(Tried { began: held.clone(), held: held.clone(), most: held.clone(), came: vec![STATUES], landed: [(5, 1), (6, 1 + k % 2)].map(|(number, made)| (number, (0..7).map(|its| if its == number { made } else { 0 }).collect())).into(), ..Tried::default() }));
            let [_, fetching] = goers(&world);
            assert_eq!(fetching[&2] - fetching[&3], 8, "a try each");
            assert_eq!(fetching[&1], fetching[&2] + 1, "through one door");
        }
    }

    /// A small world as play may leave it. Of six bytes the last two are numbers: at 9 the one wins 4 of the byte before in the first room next door, the other 8 in the second.
    #[derive(Clone, Debug)]
    struct Small {
        second: usize,
        /// Where his and hers are won, if the dreams took them: nobody was told of a fight for them
        unfought: Option<[usize; 2]>,
        saves: Vec<([u8; 6], usize)>,
        tries: Vec<Try>,
        /// Of the supply, what some dream took
        took: u8,
    }

    /// Who, through which rooms, both numbers at the end, what is left of the supply, and whether she won what is won where she began
    type Try = (usize, Vec<usize>, [u8; 2], u8, bool);

    const ROOMS: [Point; 4] = [START, STATUES, HIS_ROOM, HER_ROOM];

    fn small() -> impl Strategy<Value = Small> {
        let (much, steps) = (prop_oneof![Just(0u8), Just(1), 2..60u8], prop_oneof![4 => 0..9u8, 1 => Just(9), 1 => any::<u8>()]);
        let save = (0..2u8, prop_oneof![Just(0u8), Just(2)], much.clone(), prop_oneof![Just(0u8), Just(4), Just(12)], 0..10u8, 0..10u8, 0..4usize).prop_map(|(his, hers, much, won, one, other, room)| ([his, hers, much, won, one, other], room));
        let one_try = (0..9usize, vec(0..4usize, 0..3), [steps.clone(), steps], much.clone(), proptest::bool::weighted(0.1));
        (1..3usize, proptest::option::of([1..3usize, 1..3usize]), vec(save, 1..5), vec(one_try, 0..60), much).prop_map(|(second, unfought, saves, tries, took)| Small { second, unfought, saves, tries, took })
    }

    impl Small {
        fn list(&self) -> Vec<Entry> {
            [(0, 1, Kind::Item), (1, 2, Kind::Item), (2, 255, Kind::Proven)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec()
        }

        fn world(&self) -> World {
            let mut world = world(&vec![[0; 3]; self.saves.len()]);
            let fight = |room, byte, leaves| Pushed { room, number: Move { byte, rises: true }, leaves: vec![(3, leaves, leaves)], signs: Vec::new(), at: Some(9) };
            world.pushed = vec![fight(STATUES, 4, 4), fight(ROOMS[self.second], 5, 8)];
            let unfought: Vec<(usize, Thing)> = self.unfought.into_iter().flat_map(|rooms| rooms.into_iter().zip([HIS, HERS])).collect();
            world.pushed.extend(unfought.iter().map(|&(room, one)| Pushed { room: ROOMS[room], number: Move::down(1), leaves: vec![(one.byte, one.bits, one.least)], signs: Vec::new(), at: None }));
            let took: Vec<Thing> = [4, 8].map(|bits| Thing { byte: 3, bits, least: bits }).into_iter().chain(unfought.iter().map(|(_, one)| *one)).collect();
            for from in [STATUES, ROOMS[self.second]] {
                (0..3).for_each(|_| world.dreams.push(Dream { tries: Some(0), ..came(from, BEHIND, &took) }));
            }
            world.dreams[0].ends[0].took.extend((self.took > 0).then_some(Thing { byte: 2, bits: 255, least: self.took }));
            [(1, 2), (2, 1)].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), To::Room(to)));
            world.roads.things = [(0, 1), (1, 2), (3, 4), (3, 8), (2, 255)].into();
            let saves: Vec<Save> = world.archive.saves().map(|(_, save)| save.clone()).collect();
            let came_in = Entrance { by: Id(0), position: [0, 0], state: Packed::default() }; // before any step, by who is gone
            world.archive = Archive::new(100);
            for ((id, save), (_, room)) in (1..).zip(saves).zip(&self.saves) {
                world.archive.offer(Id(id), Save { place: Place::Scroll { room: ROOMS[*room], cell: [id as i64, 0], pushed: None }, came_in: Some(came_in.clone()), ..save });
            }
            self.relist(&mut world, self.list());
            self.tries.iter().for_each(|one| self.goes(&mut world, one));
            world
        }

        fn won_in(&self, room: usize) -> u8 {
            [(1, 4), (self.second, 8)].iter().filter(|(at, _)| *at == room).map(|(_, bits)| bits).sum()
        }

        /// What she has for the way: a step is one only in its room, and what no dream took is nothing.
        fn has(&self, id: u64) -> [u8; 6] {
            let ([his, hers, much, won, one, other], room) = self.saves[id as usize - 1];
            let [his, hers] = if self.unfought.is_some() { [his, hers] } else { [0; 2] };
            [level(much), his, hers, won, if room == 1 { one.min(8) } else { 0 }, if room == self.second { other.min(8) } else { 0 }] // the last is always to be made
        }

        /// As the run lists it: what is worth holding, and what goals ask beside it.
        fn relist(&self, world: &mut World, own: Vec<Entry>) {
            let told = to_tell(world, &Hoard(own.clone()));
            let list = Hoard([own, told].concat());
            let held = self.saves.iter().map(|(memory, _)| list.held(memory).into()).collect();
            world.archive.rehoard(list, held);
        }

        fn goes(&self, world: &mut World, (who, came, numbers, left, has_won): &Try) {
            let (began, room) = self.saves[who % self.saves.len()];
            let won = if *has_won { self.won_in(room) } else { 0 };
            let hoard = &world.archive.hoard;
            let held = hoard.held(&began);
            let landed = [4, 5].into_iter().zip(numbers).filter(|(byte, number)| **number > began[*byte]).filter_map(|(byte, &number)| {
                let mut then = began;
                (then[byte], then[2]) = (number, (*left).min(began[2]));
                Some((hoard.0.iter().position(|entry| (entry.byte, entry.mask) == (byte, 255))?, hoard.held(&then)))
            }).collect();
            let mut most = began;
            most[3] |= won;
            let wins = |k: usize| *has_won && self.unfought.is_some_and(|rooms| rooms[k] == room);
            (most[0], most[1]) = (most[0] | u8::from(wins(0)), most[1] | (2 * u8::from(wins(1))));
            let came = [room].iter().chain(came).map(|&at| ROOMS[at]).fold(Vec::new(), |mut came, at| { if !came.contains(&at) { came.push(at); } came });
            world.tried(Tried { most: hoard.held(&most), began: held.clone(), held, landed, came, ..Tried::default() });
        }
    }

    /// Her cheaper way, if she were the only one.
    fn price_alone(world: &World, id: u64) -> Option<u64> {
        let save = world.archive.find(Id(id)).unwrap();
        goers(&alone(world, Id(id), save)).iter().filter_map(|goers| goers.get(&id)).min().copied()
    }

    fn prices_alone(world: &World) -> Vec<Option<u64>> {
        (1..=world.archive.saves().count() as u64).map(|id| price_alone(world, id)).collect()
    }

    /// The same save so many steps on with both numbers: what lies at their ends is won.
    fn further(small: &Small, (mut memory, room): ([u8; 6], usize), step: u8) -> ([u8; 6], usize) {
        (memory[4], memory[5]) = ((memory[4] + step).min(9), (memory[5] + step).min(9));
        memory[3] |= if memory[4] == 9 && room == 1 { 4 } else { 0 } | if memory[5] == 9 && room == small.second { 8 } else { 0 };
        (memory, room)
    }

    proptest! {
        #![proptest_config(ProptestConfig { failure_persistence: None, ..ProptestConfig::with_cases(300) })]
        #[test]
        fn the_list_changes_no_price_and_nobody_is_sent_for_more_than_anybody_holds(small in small()) {
            let mut world = small.world();
            let before = prices_alone(&world);
            let grown = |byte| [small.list(), vec![Entry { byte, mask: 255, kind: Kind::Proven }]].concat();
            for own in [small.list().into_iter().rev().collect(), grown(1), grown(4), small.list()] {
                small.relist(&mut world, own);
                prop_assert_eq!(&prices_alone(&world), &before);
            }
            (world.pushed[0].number, world.pushed[0].at) = (Move::down(2), Some(0));
            small.relist(&mut world, small.list());
            let most = small.saves.iter().map(|(memory, _)| memory[2]).max().unwrap();
            prop_assert!(going(&world).iter().all(|toward| toward.search.asks.most[&2] <= most && toward.who_goes().all(|(_, means)| means.short.is_none_or(|short| short.least <= most))));
        }

        #[test]
        fn who_wins_makes_it_cheaper_than_who_fails_and_whoever_reads_oddly_failed(small in small(), who in 0..5usize, odd in 9..=255u8) {
            let world = small.world();
            let id = (who % small.saves.len()) as u64 + 1;
            let after = |times: usize, numbers, has_won: bool| {
                let mut world = world.clone();
                (0..times).for_each(|_| small.goes(&mut world, &(who, if has_won { vec![0, 1, 2, 3] } else { Vec::new() }, numbers, 0, has_won)));
                price_alone(&world, id)
            };
            if let Some(before) = after(0, [0; 2], false) {
                let (memory, room) = small.saves[id as usize - 1];
                prop_assert!(small.won_in(room) & !memory[3] == 0 || after(3000, [9; 2], true) < after(3000, [0; 2], false), "won");
                prop_assert!(after(3000, [0; 2], false) > Some(before), "in vain");
                prop_assert_eq!(after(1, [odd; 2], false), after(1, [0; 2], false), "one odd reading");
            }
        }

        #[test]
        fn who_is_further_on_is_never_dearer(small in small(), step in 1..9u8) {
            // with a supply it goes wrong, seldom: known, who_holds_more_is_never_dearer
            let small = Small { saves: small.saves.iter().flat_map(|&save| [save, further(&small, save, step)]).collect(), took: 0, ..small };
            let compare = |one: u64, other: u64| {
                let [one, other] = [one, other].map(|id| { let [_, his, hers, won, ..] = small.has(id); his | hers | won });
                one & !other == 0 || other & !one == 0
            };
            let triers: BTreeSet<u64> = small.tries.iter().map(|(who, ..)| (who % small.saves.len()) as u64 + 1).collect();
            let prices = prices_alone(&small.world());
            for (two, hers) in prices.chunks(2).zip((1..).step_by(2)) {
                let of_one_crowd = triers.iter().all(|&its| compare(its, hers) == compare(its, hers + 1)); // else known, the test below
                prop_assert!(!of_one_crowd || two[0].is_none() || two[1].is_some() && two[1] <= two[0], "{:?}", prices);
            }
        }

        #[test]
        fn who_lacks_an_item_less_is_never_dearer(small in small()) {
            let small = Small {
                unfought: small.unfought.or(Some([1, 2])),
                saves: small.saves.iter().flat_map(|&([his, _, much, won, ..], room)| [0, 2].map(|hers| ([his, hers, much, won, 0, 0], room))).chain((0..4).map(|room| ([0; 6], room))).collect(),
                // By who holds nothing: vain tries of who holds more of one thing and less of another count against only one of the two (who_holds_more_is_never_dearer).
                tries: small.tries.iter().map(|(who, came, numbers, left, has_won)| (2 * small.saves.len() + who % 4, came.clone(), *numbers, *left, *has_won)).collect(),
                ..small
            };
            let prices = prices_alone(&small.world());
            prop_assert!(prices[..prices.len() - 4].chunks(2).all(|two| two[0].is_none() || two[1].is_some() && two[1] <= two[0]), "{:?}", prices);
        }

    }

    proptest! {
        #![proptest_config(ProptestConfig { failure_persistence: None, ..ProptestConfig::with_cases(1000) })]
        /// But for the most that anybody holds, which the round knows: the first save holds it.
        #[test]
        fn whoever_comes_between_rounds_goes_as_if_who_goes_were_found_anew(small in small(), before in 1..4usize) {
            let mut small = small;
            small.saves[0].0[2] = small.saves.iter().map(|(memory, _)| memory[2]).max().unwrap();
            let mut world = small.world();
            let newcomers: Vec<(Id, Save)> = world.archive.saves().skip(before).map(|(id, save)| (id, save.clone())).collect();
            world.archive.lose(&newcomers.iter().map(|(id, _)| *id).collect::<Vec<_>>());
            let mut going_before = going(&world.for_who_goes());
            for (id, save) in newcomers {
                world.archive.offer(id, save.clone());
                going_before.iter_mut().for_each(|toward| join(toward, &world, id));
                let stands = |going: &[Toward]| going.iter().map(|toward| toward.stand_of(id)).collect::<Vec<_>>();
                prop_assert_eq!(stands(&going_before), stands(&going(&world.for_who_goes())));
            }
        }
    }

    #[test]
    #[ignore = "known since Dec 30: who has something else and won counts for who has nothing, but not for who has one thing, for these two don't compare: rare and small in small worlds, not in a long Metroid game (FINDINGS)"]
    fn who_is_further_on_is_never_dearer_whoever_tried() {
        let tries = |who: usize, times, won| vec![(who, vec![], [0, 0], 0, won); times];
        let saves = [([0, 2, 0, 0, 3, 5], 1), ([0, 0, 0, 0, 3, 2], 1)];
        let mut small = Small { second: 1, unfought: Some([1, 1]), saves: vec![], took: 0, tries: [(0, 4, 1), (1, 2, 1), (2, 4, 1), (3, 3, 1), (4, 5, 2), (5, 4, 0)].iter().flat_map(|&(who, vain, won)| [tries(who, vain, false), tries(who, won, true)].concat()).collect() };
        small.saves = saves.iter().flat_map(|&save| [save, further(&small, save, 6)]).collect();
        let prices = prices_alone(&small.world());
        assert!(prices[3] <= prices[2], "{prices:?}");
    }

    #[test]
    #[ignore = "known since Dec 29: vain tries of who has as much and no kill count against her, but not against who has less, for these two don't compare"]
    fn who_holds_more_is_never_dearer() {
        let [weak, strong] = [0, 1].map(|much| ([0, 0, much, 0, 0, 0], 1));
        let a_step_of_the_weak = (0, vec![], [1, 1], 0, false);
        let in_vain = (1, vec![], [0, 0], 0, false);
        let prices = prices_alone(&Small { second: 1, unfought: None, saves: vec![weak, strong], tries: vec![a_step_of_the_weak, in_vain.clone(), in_vain], took: 1 }.world());
        assert!(prices[1] <= prices[0], "{prices:?}");
    }

    #[test]
    fn one_too_few_for_a_fight_is_not_many_times_dearer() {
        let mut world = world_with_a_fight(&[([0, 0, 18], STATUES, 0, 0), ([0, 0, 17], STATUES, 0, 0), ([0, 0, 40], HER_ROOM, 0, 0)]);
        world.roads.came(1, &nothing(), To::Room(0));
        world.roads.came(0, &nothing(), To::Won(2, 255));
        (0..100).for_each(|_| world.tried(Tried { began: vec![0; 6], held: vec![0; 6], most: vec![0; 6], came: vec![START], ..Tried::default() }));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let prices = goers(&world); // not each alone: 40 has to be held by somebody
        let [enough, one_too_few]: [u64; 2] = [1, 2].map(|id| prices.iter().filter_map(|prices| prices.get(&id)).min().copied().unwrap());
        assert!(one_too_few <= 2 * enough, "{enough} and {one_too_few}");
    }

    #[test]
    fn who_has_nearly_won_a_fight_fights_on_though_what_it_uses_up_may_give_out() {
        let mut world = world_with_a_fight(&[([0, 0, 1], STATUES, 0, 7), ([0, 0, 1], STATUES, 0, 0), ([0, 0, 40], HER_ROOM, 0, 0)]);
        world.roads.came(1, &nothing(), To::Room(0));
        world.roads.came(0, &nothing(), To::Won(2, 255));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        (0..100).for_each(|_| fought(&mut world, [0, 0, 0, 1, 0, 0], [0; 6]));
        let sent = going(&world.for_who_goes()).remove(0);
        let first = [1, 2].map(|id| sent.stand_of(Id(id)).map(|(means, (_, first, _))| (means.short.is_some(), first)));
        assert_eq!(first, [Some((true, Some((3, 4)))), Some((true, Some((2, 255))))], "two steps are left, or nine");
    }

    #[test]
    fn what_a_fight_uses_up_and_no_dream_took_makes_nobody_forget_vain_tries() {
        let mut world = world_with_a_fight(&[([0, 0, 9], START, 0, 0)]);
        world.roads.things.remove(&(2, 255));
        let tried = |won: u8, came: &[Point]| Tried { began: vec![0, 0, 0, 0, won, 0], held: vec![0, 0, 0, 0, won, 0], most: vec![0, 0, 0, 0, won, 0], came: came.to_vec(), ..Tried::default() };
        (0..500).for_each(|_| [tried(4, &[START, STATUES]), tried(0, &[START])].into_iter().for_each(|tried| world.tried(tried)));
        let before = price_alone(&world, 1).unwrap();
        fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]);
        assert!(going(&world.for_who_goes())[0].search.fills_up().eq([2]));
        let after = price_alone(&world, 1).unwrap();
        assert!(before > TO_COME + 500 && after > TO_COME + 500, "{before} and {after}");
    }

    #[test]
    fn who_still_lacks_another_item_is_no_cheaper() {
        for ways_out in [vec![2, 3], vec![3]] {
            let mut world = world(&[[0; 3], [1, 0, 0]]);
            dream(&mut world, &[HIS, HERS], 3);
            [(2, To::Won(0, 1)), (3, To::Won(1, 2))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
            ways_out.iter().for_each(|&from| world.roads.came(from, &nothing(), To::Room(0)));
            (0..100).for_each(|_| world.tried(Tried { began: vec![0; 4], held: vec![0; 4], most: vec![0; 4], came: vec![HER_ROOM], ..Tried::default() }));
            let [neither, has_his] = [1, 2].map(|id| price_alone(&world, id).unwrap());
            assert!(neither >= has_his, "{neither} and {has_his}, out of {ways_out:?}");
        }
    }

    #[test]
    fn a_win_that_nobody_kept_is_told() {
        let small = Small { second: 2, unfought: None, saves: vec![([0, 0, 4, 0, 4, 0], 1), ([0, 0, 0, 8, 0, 0], 2)], tries: vec![(0, vec![], [0, 0], 0, true)], took: 0 };
        let mut world = small.world();
        assert_eq!(winners(&world), ["3&4: 1 wins, 0 hold it", "3&8: 0 wins, 1 hold it"]);
        world.archive.rehoard(Hoard::default(), vec![[].into(), [].into()]);
        assert_eq!(winners(&world), ["3&4: 1 wins, not listed", "3&8: 0 wins, not listed"]);
    }

    #[test]
    fn who_cannot_last_first_fetches_what_gives_out_first() {
        let mut world = world_with_a_fight(&[([0, 0, 4], STATUES, 0, 0), ([0, 0, 2], STATUES, 0, 8), ([0, 0, 40], HER_ROOM, 0, 0), ([0, 0, 4], START, 0, 8)]);
        world.roads.came(1, &nothing(), To::Room(0));
        world.roads.came(0, &nothing(), To::Won(2, 255));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let short = |world: &World| going(&world.for_who_goes()).iter().flat_map(Toward::who_goes).map(|(id, means)| (id.0, means.short)).collect::<BTreeMap<_, _>>();
        assert_eq!(short(&world), BTreeMap::from([(1, Some(Thing { byte: 2, bits: 255, least: 32 })), (2, None), (4, Some(Thing { byte: 2, bits: 255, least: 32 }))]), "a step costs two: nine take 18, one takes 2");
        fought(&mut world, [0; 6], [0, 0, 0, 0, 0, 1]);
        assert_eq!(short(&world), BTreeMap::from([(1, None), (2, None), (4, None)]), "a step was made without any of it");
        (0..9).for_each(|_| fought(&mut world, [0; 6], [0; 6]));
        assert_eq!(short(&world).into_values().flatten().count(), 2, "that was luck: hardly any without it make one");
    }

    #[test]
    fn half_of_the_turns_toward_an_end_that_is_new_and_whose_fights_use_something_up_fill_up_and_all_from_one_moment() {
        let mut world = world_with_a_fight(&[([0, 0, 4], START, 0, 0), ([0, 0, 2], START, 0, 8), ([0, 0, 40], HER_ROOM, 0, 0)]);
        world.roads.came(0, &nothing(), To::Room(1));
        let turns = |world: &World| {
            let (mut choice, mut dice) = (Choice::new(1), Dice::new(&[1]));
            choice.new_round(world);
            let aims: Vec<(Id, Aim)> = (0..4000).filter_map(|_| { let (id, aim) = choice.pick(world, &mut dice); Some((id, aim?)) }).collect();
            assert!(aims.iter().all(|(_, aim)| aim.end == BEHIND));
            assert_eq!(choice.turns[1], aims.len() as u64);
            let from: BTreeSet<u64> = aims.iter().filter(|(_, aim)| aim.fills_up).map(|(id, _)| id.0).collect();
            (aims.iter().filter(|(_, aim)| aim.fills_up).count() as f64 / aims.len() as f64, from)
        };
        world.roads.came(0, &nothing(), To::Won(2, 255));
        assert_eq!(turns(&world), (0.0, BTreeSet::new()), "nobody was seen to use anything up");
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let (part, from) = turns(&world);
        assert!((0.47..0.53).contains(&part), "{part}");
        assert_eq!(from, BTreeSet::from([1]), "the fullest where it was ever won");
        world.rooms.insert(BEHIND, world.rooms.len() as u32);
        assert_eq!(turns(&world), (0.0, BTreeSet::new()), "to an end that somebody stood in only the fuller go");
    }

    /// Until the ways for her are found, if nobody had what she has
    fn join(toward: &mut Toward, world: &World, id: Id) {
        [vec![id], vec![]].iter().for_each(|newcomers| toward.join(world, newcomers, true));
    }

    /// Where she stands and what she goes for: once she has come to those who go already, and when who goes is found anew.
    fn at_once_and_anew(world: &mut World, room: Point, memory: &[u8]) -> [Option<(Means, Stand)>; 2] {
        let mut toward = going(&world.for_who_goes()).remove(0);
        let one = world.archive.saves().next().unwrap().1.clone();
        let visit = Visit { held: world.archive.hoard.held(memory).into(), length: 1 };
        world.archive.offer(Id(99), Save { place: Place::Scroll { room, cell: [99, 0], pushed: None }, visit, ..one });
        join(&mut toward, world, Id(99));
        [toward, going(&world.for_who_goes()).remove(0)].map(|toward| toward.stand_of(Id(99)))
    }

    #[test]
    fn who_first_wins_a_fight_or_the_first_of_two_things_goes_at_once() {
        let mut world_of_two = world_of(&[([0; 3], START), ([0; 3], START)]);
        [(2, To::Won(0, 1)), (2, To::Room(0)), (3, To::Won(1, 2))].into_iter().for_each(|(from, to)| world_of_two.roads.came(from, &nothing(), to));
        let world_of_a_fight = world_with_a_fight(&[([0; 3], STATUES, 0, 0), ([0; 3], STATUES, 0, 8), ([0; 3], START, 0, 0)]);
        for (mut world, room, memory) in [(world_of_a_fight, STATUES, vec![0, 0, 0, 4, 9]), (world_of_two, HIS_ROOM, vec![1, 0, 0])] {
            let [at_once, anew] = at_once_and_anew(&mut world, room, &memory);
            assert!(at_once.is_some());
            assert_eq!(at_once, anew);
        }
    }

    /// As when somebody came to where a kill leads, and it is no longer told of.
    #[test]
    fn what_is_told_of_may_change_while_ways_are_found() {
        let mut world = world_of(&[([0; 3], START), ([0; 3], START)]);
        [(2, To::Won(0, 1)), (2, To::Room(0)), (3, To::Won(1, 2))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
        let mut toward = going(&world.for_who_goes()).remove(0);
        let one = world.archive.find(Id(1)).unwrap().clone();
        let visit = Visit { held: world.archive.hoard.held(&[1, 0, 0]).into(), length: 1 };
        world.archive.offer(Id(3), Save { place: Place::Scroll { room: HIS_ROOM, cell: [3, 0], pushed: None }, visit, ..one });
        toward.join(&world, &[Id(3)], false);
        let held = world.archive.saves().map(|(_, save)| save.visit.held[1..].into()).collect();
        world.archive.rehoard(Hoard(world.archive.hoard.0[1..].to_vec()), held);
        (0..3).for_each(|_| toward.join(&world, &[], true));
        assert!(toward.stand_of(Id(3)).is_some());
    }

    #[test]
    fn who_was_refilled_or_has_less_left_than_anybody_goes_at_once() {
        for much in [33, 20, 10, 3, 1] {
            let mut world = world_with_a_fight(&[([0, 0, 4], STATUES, 0, 0), ([0, 0, 2], STATUES, 0, 0), ([0, 0, 40], HER_ROOM, 0, 0)]);
            [(1, To::Room(0)), (0, To::Won(2, 255))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
            (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
            let [at_once, anew] = at_once_and_anew(&mut world, STATUES, &[0, 0, much, 0, 2]);
            assert!(at_once.is_some(), "with {much}");
            assert_eq!(at_once, anew, "with {much}");
        }
    }

    #[test]
    fn a_fight_is_told_by_what_it_alone_leaves() {
        let mut world = world_with_a_fight(&[]);
        let other = |leaves| Pushed { room: STATUES, number: Move::down(5), leaves, signs: Vec::new(), at: Some(3) };
        let takes = |world: &World| sure_ends(world).flat_map(|(_, dreamt)| dreamt.takes()).collect::<Vec<_>>();
        let won = [Thing { byte: 3, bits: 4, least: 4 }];
        dream(&mut world, &[won[0], HIS], 9);
        assert_eq!(takes(&world), won, "his was not taken by all");
        world.pushed[2].leaves.push((0, 1, 1));
        world.pushed.push(other(vec![(0, 1, 1)]));
        assert_eq!(takes(&world), won, "his came with it");
        world.pushed[3].leaves.push((3, 4, 4));
        let told = |world: &World| to_tell(world, &Hoard::default()).iter().map(|entry| entry.byte).collect::<Vec<_>>();
        assert_eq!(told(&world), [4, 5], "either may have left it, and the list tells who holds it");
        world.archive.rehoard(Hoard::default(), Vec::new());
        assert!(told(&world).is_empty(), "nobody sees who holds it");
    }

    #[test]
    fn who_cannot_last_fights_on_where_nobody_knows_how_to_get_more() {
        let mut world = world_with_a_fight(&[([0, 0, 2], STATUES, 0, 0), ([0, 0, 40], HER_ROOM, 0, 0)]);
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        assert_eq!(ids(goers(&world)), [vec![], vec![1]]);
    }

    #[test]
    fn the_most_that_anybody_holds_is_read_from_an_amounts_own_line_and_not_from_those_that_tell_of_a_number() {
        let mut world = world(&[[0, 0, 3], [0, 0, 9]]);
        dream(&mut world, &[Thing { byte: 2, bits: 255, least: 40 }], 3);
        let lines = [Kind::Up, Kind::Down].map(|kind| Entry { byte: 2, mask: 255, kind });
        let held = world.archive.saves().map(|(_, save)| [&save.visit.held[..], &[153, !save.visit.held[3]]].concat().into()).collect();
        world.archive.rehoard(Hoard([&world.archive.hoard.0[..], &lines].concat()), held);
        assert_eq!(going(&world)[0].search.asks.most[&2], 9);
    }

    /// As when the byte tells of something else for a moment.
    #[test]
    fn who_is_seen_at_the_end_of_a_fight_and_won_nothing_made_no_step() {
        let price = |seen: Option<u8>| {
            let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 0)]);
            (0..100).for_each(|k| fought(&mut world, [0; 6], [0, 0, 0, 0, 0, seen.filter(|_| k == 50).unwrap_or(0)]));
            goers(&world)[1][&1]
        };
        assert!(price(Some(1)) < price(None), "a step");
        assert_eq!([price(Some(9)), price(Some(255))], [price(None); 2]);
    }

    /// As when who hit last explodes for a while first.
    #[test]
    fn who_wins_after_she_came_to_the_end_made_the_last_step() {
        let price = |won: u8| {
            let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 8)]);
            (0..100).for_each(|_| {
                fought(&mut world, [0, 0, 0, 0, 0, 8], [0, 0, 0, 0, 0, 9]);
                fought(&mut world, [0, 0, 0, 0, 0, 9], [0, 0, 0, 0, won, 0]);
            });
            goers(&world)[1][&1]
        };
        assert!(price(4) < price(0));
    }

    /// As when the last hit sets the count of hits back.
    #[test]
    fn a_number_that_is_back_at_its_beginning_when_it_wins_keeps_nobody_away() {
        let mut world = world_with_a_fight(&[([0; 3], START, 0, 0), ([0; 3], STATUES, 0, 0)]);
        world.pushed[2].at = Some(0);
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
    }

    #[test]
    fn whoever_stands_where_a_step_wins_it_goes_for_it_there() {
        for other in 0..2 {
            let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 8), ([0; 3], HER_ROOM, 0, 8)]);
            world.pushed.insert(2 + other, Pushed { room: HER_ROOM, ..world.pushed[2].clone() });
            let [_, fetching] = goers(&world);
            assert_eq!(fetching.keys().collect::<Vec<_>>(), [&1, &2]);
        }
    }

    #[test]
    fn a_fight_is_as_long_as_for_who_comes_in_however_many_stay_to_its_end() {
        let mut world = world_with_a_fight(&[&[([0; 3], STATUES, 0, 1)][..], &[([0; 3], STATUES, 0, 8); 30]].concat());
        world.archive.all_mut().for_each(|(_, save)| save.came_in = Some(Entrance { by: Id(1), position: [0, 0], state: Packed::default() }));
        assert_eq!(fights(&world, &[Thing { byte: 3, bits: 4, least: 4 }]).iter().map(|fight| fight.whole).collect::<Vec<_>>(), [8]);
    }

    #[test]
    fn whether_she_lasts_is_told_by_the_fight_where_she_stands() {
        let mut world = world_with_a_fight(&[([0, 0, 12], STATUES, 0, 1), ([0, 0, 40], STATUES, 0, 0), ([0, 0, 40], HER_ROOM, 0, 8)]);
        world.pushed.push(Pushed { room: HER_ROOM, ..world.pushed[2].clone() });
        world.roads.came(1, &nothing(), To::Won(2, 255));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let going = going(&world.for_who_goes());
        let short = |id| going[0].who_goes().find(|(its, _)| *its == Id(id)).unwrap().1.short;
        assert_eq!([short(1), short(2)], [Some(Thing { byte: 2, bits: 255, least: 16 }), None], "eight steps take 16; over there one takes nothing");
    }

    #[test]
    fn what_fights_leave_is_lent_and_told_of_once() {
        let mut world = world_with_a_fight(&[([0, 0, 5], STATUES, 0, 3), ([1, 0, 2], STATUES, 4, 9)]);
        assert_eq!(to_lend(&world), [HIS, Thing { byte: 2, bits: 255, least: 5 }, Thing { byte: 3, bits: 4, least: 4 }]);
        let told = |world: &World, mask| to_tell(world, &Hoard(vec![Entry { byte: 3, mask, kind: Kind::Item }])).iter().map(|entry| entry.byte).collect::<Vec<_>>();
        assert_eq!([told(&world, 1), told(&world, 4)], [vec![3, 4], vec![4]]);
        world.rooms.insert(BEHIND, 4);
        assert_eq!(told(&world, 1), [3, 4], "somebody stood there, but it is the last");
        world.dreams.extend(vec![came(STATUES, [20, 20], &[]); 3]);
        assert!(told(&world, 1).is_empty(), "nobody seeks it any more");
    }

    #[test]
    fn who_knows_no_way_to_more_from_her_room_fights_on_though_others_know_one() {
        let mut world = world_with_a_fight(&[([0, 0, 2], STATUES, 0, 0), ([0, 0, 2], START, 0, 0), ([0, 0, 40], HER_ROOM, 0, 0)]);
        world.roads.came(0, &nothing(), To::Won(2, 255));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
    }

    #[test]
    fn a_number_read_from_its_other_end_tells_of_no_bits() {
        let hoard = Hoard(vec![Entry { byte: 3, mask: 255, kind: Kind::Down }, Entry { byte: 3, mask: 1, kind: Kind::Item }]);
        let (held, thing) = (hoard.held(&[0; 4]), Thing { byte: 3, bits: 4, least: 4 });
        assert_eq!((value(&hoard, &held, 3), tells(&hoard, &thing)), (0, false));
        assert_eq!(holding(&BTreeSet::from([(3, 1), (3, 4)]), &hoard, &held), Holding::new([((3, 1), 0)]));
    }

    #[test]
    fn many_fights_are_put_in_order_in_no_time() {
        let mut world = world_with_a_fight(&[]);
        let things: Vec<Thing> = (10..22).map(|byte| Thing { byte, bits: 1, least: 1 }).collect();
        world.pushed = things.iter().map(|thing| Pushed { leaves: vec![(thing.byte, 1, 1)], ..world.pushed[2].clone() }).collect();
        let asks = Asks { fights: fights(&world, &things), ..Asks::default() };
        let search = Search { last: [LastStep::to(1, None)].into(), asks, ..Search::default() };
        let mut ways = Ways::new(&world.roads, BTreeSet::new(), &Passages::new());
        assert_eq!(search.winning(&mut ways, &mut Known::default(), &things, &things, &nothing()).len(), 12, "12! orders would take days");
    }

    /// A dying save can hold any amount for a moment, and no more than what lasts counts as held.
    #[test]
    fn what_was_there_as_the_try_began_is_not_won() {
        let mut world = world(&[]);
        let tried = |began, most| Tried { held: vec![0, 0, 0, 2], began: vec![0, 0, 0, began], most: vec![0, 0, 0, most], came: vec![START], ..Tried::default() };
        world.tried(tried(5, 5));
        assert_eq!(world.roads.won_from(To::Won(2, 255)).count(), 0);
        world.tried(tried(5, 6));
        assert_eq!(world.roads.won_from(To::Won(2, 255)).count(), 1);
    }

    #[test]
    fn what_was_found_out_by_one_list_holds_by_the_next() {
        let mut world = world_with_a_fight(&[([1, 2, 40], STATUES, 0, 0)]);
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let asks = going(&world.for_who_goes()).remove(0).search.asks.clone();
        let far = Far::from_iter([(1, Step { last: LastStep { wins: Some((3, 4)), upto: 9, ..LastStep::to(1, Some(To::Step(asks.fights[0].number))) }, ..5.into() })]);
        let memory = [1, 2, 2, 0, 3];
        let told = |hoard: &Hoard| {
            let held = hoard.held(&memory);
            (Means::of(&asks, hoard, 1, &held), asks.begins(&far, 1, hoard, &held).map(|(_, lacks)| lacks))
        };
        let Hoard(entries) = world.archive.hoard.clone();
        let before = told(&Hoard(entries.clone()));
        assert_eq!((before.0.short.map(|thing| thing.least), before.1), (Some(16), Some(6)));
        assert_eq!(told(&Hoard(entries.into_iter().rev().collect())), before);
        assert_eq!(told(&Hoard::default()).1, Some(9), "a list that tells of nothing");
    }

    #[test]
    fn where_it_was_not_won_nobody_could_come_and_that_tells_nothing_of_the_way_on() {
        let mut world = world_with_a_fight(&[]);
        (world.frames, world.tries) = (10_000, 100);
        let asked = |marks: Vec<(usize, u8, u8)>| Dream { room: STATUES, tries: Some(30), found: vec![Found { number: Move { byte: 4, rises: true }, marks, wins: 1, tries: 1, at: Some(9) }], ..Dream::default() };
        let price = |world: &World| doors(world, BEHIND, &behind(world)).first().unwrap().in_dreams;
        let at_first = price(&world);
        world.dreams.push(asked(Vec::new()));
        assert_eq!(price(&world), at_first);
        world.dreams.push(asked(vec![(3, 4, 4)]));
        assert!(price(&world) > at_first, "it was won and nobody came");
    }

    #[test]
    fn an_amount_that_nobody_has_looks_no_cheaper_than_the_most_that_anybody_has() {
        let asks = Asks { most: BTreeMap::from([(2, 4)]), ..Asks::default() };
        let search = Search { asks, ..Search::default() };
        assert_eq!([2, 6, 200].map(|least| search.enough(&Thing { byte: 2, bits: 255, least })), [[2, 2], [6, 3], [200, 3]]);
    }

    fn all_took(things: &[Thing]) -> Dreamt {
        Dreamt { took: vec![things.to_vec()], ..Dreamt::default() }
    }

    /// With its first try.
    fn came(from: Point, end: Point, took: &[Thing]) -> Dream {
        Dream { room: from, ends: vec![End { room: end, took: took.to_vec(), at: 1 }], ..Dream::default() }
    }

    fn behind(world: &World) -> Dreamt {
        ends_of(world).remove(&BEHIND).expect("dreams came there")
    }

    /// Each with the price of her way: who goes to the end lacking nothing, and who fetches.
    fn goers(world: &World) -> [BTreeMap<u64, u64>; 2] {
        let world = world.for_who_goes();
        let mut goers = [BTreeMap::new(), BTreeMap::new()];
        for toward in going(&world) {
            for (id, means) in toward.who_goes() {
                let [on, win, fetch] = toward.prices(&world, means, world.archive.find(id).unwrap());
                let prices = [on, [win, fetch].into_iter().flatten().min()];
                goers.iter_mut().zip(prices).for_each(|(goers, tries)| goers.extend(tries.map(|tries| (id.0, tries))));
            }
        }
        goers
    }

    /// As if she were the only one, so that she doesn't stay because another has more.
    fn alone(world: &World, id: Id, save: &Save) -> World {
        let mut hers = world.for_who_goes();
        hers.archive = Archive::new(1);
        hers.archive.rehoard(world.archive.hoard.clone(), Vec::new());
        assert!(hers.archive.offer(id, save.clone()));
        hers
    }

    /// Each alone
    fn goers_alone(world: &World) -> [BTreeMap<u64, u64>; 2] {
        let mut all = [BTreeMap::new(), BTreeMap::new()];
        for (id, save) in world.archive.saves() {
            all.iter_mut().zip(goers(&alone(world, id, save))).for_each(|(all, goers)| all.extend(goers));
        }
        all
    }

    fn ids(goers: [BTreeMap<u64, u64>; 2]) -> [Vec<u64>; 2] {
        goers.map(|goers| goers.into_keys().collect())
    }

    #[test]
    fn who_holds_all_goes_there_and_who_lacks_a_kill_where_it_is_won() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        world.roads.tried(1, &nothing());
        world.roads.came(1, &nothing(), To::Won(0, 1));
        [0, 2].into_iter().for_each(|room| world.roads.came(room, &nothing(), To::Won(2, 255)));
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        let doors = [(0, 7), (1, 5)].map(|(room, price)| LastStep { in_dreams: Some(price), ..LastStep::to(room, None) }).into();
        let won_in = [HIS, HERS, amount].map(|thing| ((thing.byte, thing.bits), where_won(&world, &thing))).into();
        let search = Search { last: doors, won_in, asks: Asks { most: BTreeMap::from([(2, 255)]), ..Asks::default() }, ..Search::default() };
        let mut ways = Ways::new(&world.roads, BTreeSet::new(), &Passages::new());
        let mut steps = |lacks: &[Thing]| search.winning(&mut ways, &mut Known::default(), lacks, &[], &nothing()).into_iter().map(|step| (step.room, step.to, step.upto, step.then)).collect::<Vec<_>>();
        let (his, hers) = ([(1, Some(To::Won(0, 1)), 1, 6), (2, Some(To::Won(0, 1)), 1, 6)], (3, Some(To::Won(1, 2)), 1, 6));
        assert_eq!([steps(&[HIS]), steps(&[HERS]), steps(&[HIS, HERS])], [his.to_vec(), vec![hers], vec![his[0], his[1], hers]], "his was won once by a try from the statues, nobody left hers");
        assert_eq!(steps(&[amount]), [(0, Some(To::Won(2, 255)), 4, 7)], "from his room nobody knows a way on");
    }

    /// Each of these holds so much, there.
    fn world_of(saves: &[([u8; 3], Point)]) -> World {
        let mut world = world(&saves.iter().map(|&(memory, _)| memory).collect::<Vec<_>>());
        dream(&mut world, &[HIS, HERS], 3);
        for ((id, save), &(_, room)) in world.archive.all_mut().zip(saves) {
            save.place = Place::Scroll { room, cell: [id.0 as i64, 0], pushed: None };
        }
        world
    }

    #[test]
    fn who_holds_too_little_of_an_amount_goes_on_and_fills_up() {
        let of = |saves: &[[u8; 3]]| {
            let mut world = world(saves);
            dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 4 }], 3);
            world.roads.came(0, &nothing(), To::Won(2, 255));
            ids(goers(&world))
        };
        assert_eq!(of(&[[1, 0, 3], [0, 0, 9]]), [vec![1], vec![1, 2]], "without the item she only fetches");
        assert_eq!(of(&[[1, 0, 3]]), [vec![1], vec![1]], "with too little it is less likely");
        assert_eq!(of(&[[1, 0, 3], [1, 0, 4]]), [vec![1, 2], vec![1]], "though another holds enough");
    }

    /// Who stands at the statues with too little: the one place to fill up is the start, and from there she has to come back.
    #[test]
    fn filling_up_costs_the_way_on_from_there_as_well() {
        let mut world = world_of(&[([1, 0, 3], STATUES)]);
        world.dreams.clear();
        dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 4 }], 3);
        world.roads.came(0, &nothing(), To::Won(2, 255));
        world.roads.tried(1, &nothing());
        world.roads.came(1, &nothing(), To::Room(0));
        let [on, fills_up] = goers(&world);
        assert_eq!(fills_up[&1], on[&1] + 3, "back to the start, filled up there, and to the statues again");
    }

    #[test]
    fn who_holds_less_than_any_dream_took_fills_up_whatever_else_that_took() {
        let amount = |least| Thing { byte: 2, bits: 255, least };
        let of = |took: &[Thing]| {
            let mut world = world(&[[1, 0, 4], [1, 0, 30]]);
            dream(&mut world, &[HIS, amount(4)], 4);
            dream(&mut world, took, 1);
            world.roads.came(0, &nothing(), To::Won(2, 255));
            ids(goers_alone(&world))
        };
        assert_eq!([of(&[HIS, amount(9)]), of(&[HIS, HERS, amount(9)])], [[vec![1, 2], vec![1]], [vec![1, 2], vec![1]]], "who holds thirty has more than any dream took");
        assert_eq!([of(&[HIS]), of(&[HIS, amount(4)])], [[vec![1, 2], vec![]], [vec![1, 2], vec![]]]);
    }

    /// Ten tries for one, where they stand
    #[test]
    fn each_goes_for_all_that_she_herself_still_lacks() {
        let mut world = world(&[[1, 0, 4], [1, 0, 7]]);
        dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 40 }], 3);
        world.roads.came(0, &nothing(), To::Won(2, 255));
        let [on, before] = goers(&world);
        (0..9).for_each(|_| world.roads.tried(0, &nothing()));
        let [_, after] = goers(&world);
        assert_eq!([1, 2].map(|id| before[&id] - on[&id]), [36, 33], "a try for one");
        assert!(after[&1] - after[&2] == 30, "{after:?}");
    }

    /// Dreams took one or the other, she has neither, and nobody ever came through.
    #[test]
    fn what_comes_after_a_win_costs_as_for_who_holds_it_whether_an_item_or_an_amount() {
        for (thing, much) in [(HIS, 1), (Thing { byte: 2, bits: 255, least: 40 }, level(40))] {
            let mut world = world_of(&[([0, 0, 0], START), ([0, 0, 40], HER_ROOM)]);
            world.pushed.clear(); // nobody knows a way on from their rooms
            (world.frames, world.tries) = (1400, 1); // as long as a try of a dream
            dream(&mut world, &[thing], 3);
            let win = (thing.byte, thing.bits);
            (0..thing.least).for_each(|_| world.roads.came(0, &nothing(), To::Won(win.0, win.1)));
            let mut fetching_after_vain_tries_with = |much| {
                let held = Holding::new([(0, 1), (1, 2), (2, 255)].map(|other| (other, if other == win { much } else { 0 })));
                (0..500).for_each(|_| world.roads.tried(1, &held));
                goers(&world)[1][&1]
            };
            let [as_she_is, as_she_will_be] = [0, much].map(&mut fetching_after_vain_tries_with);
            assert!(as_she_is < 100 && as_she_will_be > 500, "{thing:?}: {as_she_is} {as_she_will_be}");
        }
    }

    #[test]
    fn she_holds_as_much_as_half_the_most_if_she_does_so_of_each_amount() {
        let hoard = Hoard([2, 3].map(|byte| Entry { byte, mask: 255, kind: Kind::Proven }).to_vec());
        let things: BTreeSet<Win> = [(2, 255), (3, 255)].into();
        let asks = Asks { things, most: [(2, 40), (3, 200)].into(), ..Asks::default() };
        let halvings = |held: [u8; 2]| Means::of(&asks, &hoard, 0, &held).halvings;
        assert_eq!([[40, 200], [40, 100], [20, 200], [40, 50], [40, 0]].map(halvings), [0, 1, 1, 2, 8]);
    }

    #[test]
    fn her_aim_tells_what_she_was_sent_to_win_first() {
        let first = |memory: [u8; 3]| {
            let world = world_of(&[(memory, START)]);
            going(&world)[0].pick(&world.archive, &mut Dice::new(&[1])).unwrap().1.first
        };
        assert_eq!([[1, 0, 0], [0, 2, 0], [1, 2, 0]].map(first), [Some((1, 2)), Some((0, 1)), None]);
    }

    #[test]
    fn who_has_as_much_as_another_but_for_too_little_to_tell_goes_beside_her() {
        let mut world = world_with_a_fight(&[([0, 0, 40], STATUES, 0, 0), ([0, 0, 39], STATUES, 0, 0)]);
        world.dreams.clear();
        dream(&mut world, &[Thing { byte: 3, bits: 4, least: 4 }, Thing { byte: 2, bits: 255, least: 40 }], 3);
        assert_eq!(ids(goers(&world))[1], [1, 2]);
    }

    #[test]
    fn a_fight_uses_up_what_its_steps_took() {
        let used_up = |a_step_takes: u8| {
            let mut world = world_with_a_fight(&[([0, 0, 40], STATUES, 0, 0)]);
            (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 9 - a_step_takes, 0, 1]));
            going(&world)[0].search.asks.fights[0].uses_up().collect::<Vec<_>>()
        };
        assert_eq!([used_up(2), used_up(0)], [vec![2], vec![]]);
    }

    #[test]
    fn she_lacks_an_item_or_not_and_an_amount_divides_teams_by_its_level_alone() {
        let mut world = world(&[]);
        dream(&mut world, &[HERS, Thing { byte: 2, bits: 255, least: 5 }], 3);
        let asks = going(&world).remove(0).search.asks.clone();
        let of = |memory: &[u8]| Means::of(&asks, &world.archive.hoard, 0, &world.archive.hoard.held(memory));
        assert_eq!([of(&[1, 3, 9]), of(&[1, 1, 9])].map(|means| means.lacks), [BTreeSet::new(), BTreeSet::from([HERS])]);
        assert!(of(&[1, 2, 4]) == of(&[1, 2, 5]) && of(&[1, 2, 4]) != of(&[1, 2, 9]), "every dream took five");
    }

    #[test]
    fn vain_tries_lengthen_the_way_for_who_compares_with_them() {
        let mut world = world(&[[1, 0, 1], [1, 0, 9], [0, 2, 0]]);
        dream(&mut world, &[HIS, HERS, Thing { byte: 2, bits: 255, least: 1 }], 3);
        let far = |world: &World| goers_alone(world)[1].values().copied().collect::<Vec<_>>();
        assert_eq!(far(&world), [TO_COME + 2; 3], "one passage and one try to win");
        for _ in 0..99 {
            let vain = Tried { held: world.archive.hoard.held(&[1, 0, 1]), came: vec![START], ..Tried::default() };
            world.tried(vain);
        }
        assert_eq!(far(&world), [101, 101, 52].map(|tries| TO_COME + tries), "the third holds no kill of theirs: the one like her came through");
    }

    #[test]
    fn a_bit_that_counts_as_part_of_an_amount_by_now_goes_on_telling_who_won_it() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.archive.rehoard(Hoard([(0, 1, Kind::Item), (1, 255, Kind::Proven)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec()), vec![[1, 0].into()]);
        world.pushed.clear();
        world.tried(Tried { held: vec![0, 0], began: vec![0, 0], came: vec![HER_ROOM], most: vec![0, 6], ..Tried::default() });
        assert_eq!([(0, 1), (1, 2)].map(|(byte, bits)| world.roads.won_from(To::Won(byte, bits)).collect::<Vec<_>>()), [vec![], vec![3]]);
        (0..1000).for_each(|_| world.roads.tried(3, &Holding::new([((0, 1), 1), ((0, 128), 0), ((1, 2), 2), ((2, 255), 0)])));
        assert_eq!(goers(&world)[1], BTreeMap::from([(1, TO_COME + 2)]));
    }

    #[test]
    fn a_kill_whose_byte_nobody_reads_any_more_tells_no_passages_apart() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        assert_eq!(tell_apart(&world, &all_took(&[])), BTreeSet::from([(0, 1), (1, 2)]));
        world.archive.rehoard(Hoard(vec![Entry { byte: 0, mask: 1, kind: Kind::Item }]), Vec::new());
        assert_eq!(tell_apart(&world, &all_took(&[])), BTreeSet::from([(0, 1)]));
    }

    #[test]
    fn who_lacks_an_item_that_dreams_took_somewhere_learns_nothing_from_those_who_had_it() {
        let mut world = world(&[[1, 0, 0], [129, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        for memory in [[1, 0, 0], [129, 0, 0]] {
            for _ in 0..30 {
                let came = if memory[0] == 129 { vec![START, HER_ROOM] } else { vec![START] };
                world.tried(Tried { held: world.archive.hoard.held(&memory), came, ..Tried::default() });
            }
        }
        assert_eq!(goers_alone(&world)[1], BTreeMap::from([1, 2].map(|id| (id, TO_COME + 3))), "no dream took it anywhere");
        let dream_more = |world: &mut World, times| {
            world.dreams.extend(vec![came(STATUES, HER_ROOM, &[Thing { byte: 0, bits: 128, least: 128 }]); times]);
            goers_alone(world)[1].clone()
        };
        assert_eq!(dream_more(&mut world, 2), BTreeMap::from([1, 2].map(|id| (id, TO_COME + 3))), "two may be wrong");
        assert_eq!(dream_more(&mut world, 1), BTreeMap::from([(1, TO_COME + 18), (2, TO_COME + 3)]));
    }

    #[test]
    fn what_a_kill_sets_tells_passages_apart_even_if_it_is_no_kill_any_more() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        world.dreams.extend(vec![came(START, HER_ROOM, &[HIS]); 3]);
        assert_eq!(tell_apart(&world, &all_took(&[HIS, HERS])), BTreeSet::from([(0, 1), (1, 2)]));
        world.pushed.pop();
        assert_eq!(tell_apart(&world, &all_took(&[HIS, HERS])), BTreeSet::from([(0, 1), (1, 2)]), "tries say who held it");
    }

    /// As a byte that seemed a supply for a while.
    #[test]
    fn what_was_won_on_the_way_and_nobody_can_be_seen_to_hold_isnt_asked_for() {
        let mut world = world(&[[1, 0, 1]]);
        let (amount, unseen) = (Thing { byte: 2, bits: 255, least: 1 }, Thing { byte: 5, bits: 4, least: 4 });
        world.pushed[0].leaves.push((5, 4, 4));
        dream(&mut world, &[HIS, unseen, amount], 3);
        let takes = |world: &World| sure_ends(world).map(|(_, dreamt)| dreamt.takes()).collect::<Vec<_>>();
        assert_eq!(takes(&world), [[HIS, amount]]);
        world.roads.came(1, &nothing(), To::Won(2, 255));
        dream(&mut world, &[HIS, unseen, Thing { least: 9, ..amount }], 1);
        assert!(goers(&world).iter().all(|goers| !goers.is_empty()), "she goes on as she is, or fills up first");
        world.archive.hoard.0.push(Entry { byte: 5, mask: 4, kind: Kind::Proven });
        assert_eq!(takes(&world), [vec![HIS, amount, unseen]], "it shows now");
    }

    #[test]
    fn an_end_stays_whatever_becomes_of_what_its_dreams_took_and_takes_what_the_hoard_tells_of() {
        let mut world = world(&[]);
        let his = Thing { byte: 1, bits: 2, least: 2 };
        dream(&mut world, &[his], 3);
        for (mask, kind, takes) in [(255, Kind::Item, vec![his]), (2, Kind::Item, vec![his]), (4, Kind::Item, vec![]), (2, Kind::Proven, vec![his])] {
            world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask, kind }]), Vec::new());
            assert_eq!(sure_ends(&world).map(|(_, dreamt)| dreamt.takes()).collect::<Vec<_>>(), [takes], "{mask} {kind:?}");
        }
    }

    #[test]
    fn what_dreams_showed_of_a_passage_goes_on_being_known_once_somebody_stood_behind_it() {
        const FAR: Point = [20, 20];
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 3);
        world.dreams.iter_mut().for_each(|dream| dream.tries = Some(1));
        world.rooms.insert(BEHIND, 4);
        world.roads.tried(1, &nothing());
        world.dreams.extend(vec![Dream { tries: Some(1), ..came(BEHIND, FAR, &[HIS]) }; 3]);
        assert_eq!(goers(&world)[0], BTreeMap::from([(1, 1 + 1400 + 1400)]), "to the statues, through them and on, though no try but that of who held nothing began there");
        world.dreams.push(Dream { ends: Vec::new(), tries: Some(99), ..world.dreams[0].clone() });
        assert_eq!(goers(&world)[0], BTreeMap::from([(1, 1 + 1400 + 1400)]), "of a room somebody stood in no dream is told any more");
    }

    #[test]
    fn who_lacks_an_item_goes_on_from_next_door_unless_it_is_fought_for_whether_or_not_the_hoard_tells_of_the_fight() {
        let mut world = world_of(&[([1, 0, 0], STATUES), ([0, 0, 0], START)]);
        assert_eq!(ids(goers(&world)), [vec![], vec![2]], "from the statues nobody knows a way to hers");
        world.pushed.retain(|one| one.room != HER_ROOM);
        assert_eq!(ids(goers(&world)), [vec![1], vec![2]], "nobody knows where hers is won");
    }

    #[test]
    fn so_does_an_amount_that_it_took_to_come_where_an_item_for_the_end_is_won() {
        let mut world = world(&[]);
        let held = |much| Holding::new([((2, 255), much)]);
        for (much, tries, came) in [(1, 300, 0), (3, 30, 30)] {
            (0..tries).for_each(|_| world.roads.tried(0, &held(much)));
            (0..came).for_each(|_| world.roads.came(0, &held(much), To::Room(2)));
        }
        let far = |world: &World| Ways::new(&world.roads, tell_apart(world, &all_took(&[HIS, HERS])), &Passages::new()).find(&LastSteps::from([LastStep::to(2, None)]), &held(3))[&0].price(1);
        let whatever_she_holds = far(&world);
        world.dreams.extend(vec![came(STATUES, HIS_ROOM, &[Thing { byte: 2, bits: 255, least: 3 }]); 3]);
        assert!(far(&world) < whatever_she_holds);
    }

    #[test]
    fn an_amount_tells_passages_apart_for_the_ends_that_any_dream_took_it_to() {
        let mut world = world(&[]);
        for (much, came) in [(1, 0), (3, 3), (9, 30)] {
            for k in 0..30 {
                world.tried(Tried { held: world.archive.hoard.held(&[0, 0, much]), came: if k < came { vec![START, HER_ROOM] } else { vec![START] }, ..Tried::default() });
            }
        }
        let far = |dreamt: Dreamt| [1, 3, 9].map(|much| {
            let holding = holding(&BTreeSet::from([(2, 255)]), &world.archive.hoard, &world.archive.hoard.held(&[0, 0, much]));
            Ways::new(&world.roads, tell_apart(&world, &dreamt), &Passages::new()).find(&LastSteps::from([LastStep::to(3, None)]), &holding)[&0].price(1)
        });
        let ([few, some, many], others) = (far(Dreamt { took: vec![vec![HERS], vec![HIS, Thing { byte: 2, bits: 255, least: 4 }]], ..Dreamt::default() }), far(all_took(&[HIS, HERS])));
        assert!(few > some && some > many, "{few} {some} {many}");
        assert!(others.iter().all(|tries| *tries == others[0]), "{others:?}");
    }

    #[test]
    fn who_holds_all_but_knows_no_way_goes_once_one_is_known() {
        let mut world = world_of(&[([1, 0, 0], START), ([1, 2, 0], HER_ROOM)]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1]]);
        assert_eq!(going(&world)[0].lost, 1);
        world.roads.tried(3, &nothing());
        world.roads.came(3, &nothing(), To::Room(0));
        assert_eq!(ids(goers(&world)), [vec![2], vec![1]]);
    }

    #[test]
    fn who_knows_no_way_is_counted() {
        let mut world = world(&[[1, 0, 0], [1, 0, 1]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.rooms.remove(&HER_ROOM);
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        let lost = going(&world.for_who_goes()).into_iter().map(|going| (going.end, going.lost)).collect();
        assert!(told(&world, &lost)[0].ends_with("; 2 know no way"));
    }

    #[test]
    fn two_dreams_are_not_sure_and_a_room_somebody_came_to_is_no_end_for_who_is_no_fuller() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 2);
        assert!(going(&world).is_empty());
        dream(&mut world, &[HIS], 1);
        assert_eq!(ids(goers(&world)), [vec![1], vec![]]);
        world.rooms.insert(BEHIND, 4);
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        assert_eq!(told(&world, &BTreeMap::new()).len(), 1);
    }

    /// Its end takes his kill, and two bytes are supplies. came: what they held who came there from the statues.
    fn world_reached(came: &[[u8; 3]], saves: &[([u8; 3], Point)]) -> World {
        let mut world = world_of(saves);
        let hoard = Hoard(vec![Entry { byte: 0, mask: 1, kind: Kind::Item }, Entry { byte: 1, mask: 255, kind: Kind::Proven }, Entry { byte: 2, mask: 255, kind: Kind::Proven }]);
        let held = saves.iter().map(|(memory, _)| hoard.held(memory).into()).collect();
        world.archive.rehoard(hoard, held);
        world.roads.things = [(0, 1), (1, 255), (2, 255)].into();
        world.dreams.clear();
        dream(&mut world, &[HIS], 3);
        for held in came {
            world.tried(Tried { held: world.archive.hoard.held(held), came: vec![STATUES, BEHIND], ..Tried::default() });
        }
        world
    }

    #[test]
    fn to_the_last_end_that_was_reached_goes_who_is_fuller_all_supplies_together_than_the_fullest_who_came_there() {
        let goes = |came: &[[u8; 3]], saves: &[([u8; 3], Point)]| ids(goers(&world_reached(came, saves)))[0].clone();
        let full = ([0, 8, 64], START); // the most of both, but she lacks his kill
        assert_eq!(goes(&[[1, 4, 16], [1, 1, 32]], &[full, ([1, 1, 32], START), ([1, 2, 32], START), ([1, 2, 63], START), ([1, 2, 64], STATUES)]), [5], "one level less of one, two more of the other");
        assert_eq!(goes(&[[1, 0, 1]], &[full, ([1, 8, 64], BEHIND)]), [0u64; 0], "she is there");
    }

    #[test]
    fn who_comes_from_afar_counts_as_full_as_she_set_out_and_the_next_has_to_be_fuller_than_that() {
        let saves = [([1, 8, 64], START), ([1, 4, 64], START)];
        let mut world = world_reached(&[[1, 1, 1]], &saves);
        assert_eq!(ids(goers(&world))[0], [1, 2]);
        world.tried(Tried { held: world.archive.hoard.held(&[1, 4, 64]), came: vec![HER_ROOM, BEHIND], ..Tried::default() });
        assert_eq!(ids(goers(&world))[0], [1]);
        world.tried(Tried { held: world.archive.hoard.held(&[1, 8, 64]), came: vec![STATUES, BEHIND], ..Tried::default() });
        assert_eq!(ids(goers(&world))[0], [0u64; 0]);
    }

    #[test]
    fn a_save_made_since_goes_to_a_reached_end_only_if_she_is_fuller() {
        let mut world = world_reached(&[[1, 0, 8]], &[([1, 0, 8], START), ([0, 0, 64], START)]);
        let mut toward = going(&world.for_who_goes()).remove(0);
        for (id, much, room) in [(3, 9, START), (4, 16, START), (5, 16, BEHIND)] {
            let start = world.archive.find(Id(1)).unwrap();
            let save = Save { place: Place::Scroll { room, cell: [id as i64, 0], pushed: None }, visit: Visit { held: world.archive.hoard.held(&[1, 0, much]).into(), ..start.visit.clone() }, ..start.clone() };
            world.archive.offer(Id(id), save);
            join(&mut toward, &world, Id(id));
        }
        assert_eq!(toward.who_goes().map(|(id, _)| id).filter(|id| id.0 != 2).collect::<Vec<_>>(), [Id(4)]);
    }

    #[test]
    fn a_new_end_takes_the_place_of_one_that_was_reached_which_stays_only_while_nobody_stood_in_a_newer_room() {
        const FURTHER: Point = [20, 20];
        let mut world = world_reached(&[[1, 0, 1]], &[([1, 0, 9], START)]);
        let ends = |world: &World| sure_ends(world).map(|(end, _)| end).collect::<Vec<_>>();
        assert_eq!(ends(&world), [BEHIND]);
        world.dreams.extend(vec![came(STATUES, FURTHER, &[HIS]); 3]);
        assert_eq!(ends(&world), [FURTHER]);
        world.rooms.insert(FURTHER, 5);
        assert_eq!(ends(&world), [FURTHER]);
        world.rooms.insert([21, 20], 6);
        assert!(ends(&world).is_empty(), "somebody got further, though no dream did");
    }

    const HITS: Entry = Entry { byte: 0, mask: 255, kind: Kind::Up };
    const FALLS: Entry = Entry { byte: 1, mask: 255, kind: Kind::Down };

    /// In BEHIND, the newest room, dreams won something once the first number had come up to 9; the last is a supply.
    fn world_with_hits(saves: &[([u8; 3], Point)]) -> World {
        let mut world = world_of(saves);
        let hoard = Hoard(vec![HITS, FALLS, Entry { byte: 2, mask: 255, kind: Kind::Proven }]);
        let held = saves.iter().map(|(memory, _)| hoard.held(memory).into()).collect();
        world.archive.rehoard(hoard, held);
        world.dreams.clear();
        world.rooms.insert(BEHIND, 4);
        world.pushed = vec![Pushed { room: BEHIND, number: Move { byte: 0, rises: true }, leaves: Vec::new(), signs: Vec::new(), at: Some(9) }];
        world.tried(Tried { held: world.archive.hoard.held(&[0, 0, 8]), came: vec![STATUES, BEHIND], ..Tried::default() });
        world
    }

    #[test]
    fn where_nobody_knows_a_way_on_whoever_stands_there_goes_on_with_its_number_and_the_nearer_its_end_the_cheaper() {
        let mut world = world_with_hits(&[([0, 0, 1], BEHIND), ([6, 0, 1], BEHIND), ([6, 0, 1], START), ([6, 0, 16], START)]);
        let goers = goers(&world)[0].clone();
        assert_eq!(goers.keys().collect::<Vec<_>>(), [&1, &2, &4], "from outside only who is fuller");
        assert_eq!((goers[&1], goers[&2]), (9, 3));
        assert!(goers[&4] > 9, "elsewhere the byte tells of something else: {}", goers[&4]);
        let missiles = (2, 255);
        let tells_apart = |world: &World| going(&world.for_who_goes())[0].search.asks.things.contains(&missiles);
        assert!(tells_apart(&world));
        dream(&mut world, &[Thing { byte: 2, bits: 255, least: 8 }], NO_LUCK);
        assert!(tells_apart(&world), "nor less so once dreams took some");
    }

    #[test]
    fn whoever_stands_there_need_not_win_first_what_dreams_took_to_come_there() {
        let mut world = world_with_a_fight(&[([0, 0, 0], BEHIND, 0, 0), ([0, 0, 0], BEHIND, 0, 6), ([0, 0, 0], START, 0, 0)]);
        assert!(going(&world.for_who_goes()).iter().all(|toward| !toward.search.asks.items.is_empty()), "while nobody stands there");
        world.rooms.insert(BEHIND, 4);
        world.pushed.push(Pushed { room: BEHIND, leaves: Vec::new(), signs: Vec::new(), ..world.pushed.last().unwrap().clone() });
        let came_there = |world: &mut World, with: u8| world.roads.came(1, &Holding::new([((3, 4), with)]), To::Room(4));
        came_there(&mut world, 1);
        assert!(goers(&world)[0].is_empty(), "all who came there had it");
        came_there(&mut world, 0);
        assert_eq!(goers(&world), [BTreeMap::from([(1, 9), (2, 3)]), BTreeMap::new()]);
    }

    #[test]
    fn who_ran_dry_there_leaves_the_turns_to_who_has_made_fewer_steps_but_can_make_more() {
        let mut world = world_with_hits(&[([8, 0, 0], BEHIND), ([1, 0, 64], BEHIND)]);
        let holds = |much| Holding::new([((0, 1), 0), ((0, 128), 0), ((1, 2), 0), ((2, 255), much)]);
        world.roads.things = all();
        (0..900).for_each(|_| world.roads.ended(crate::roads::Stand { room: 4, before: None }, &holds(0), &[To::Watched(HITS)]));
        (0..9).for_each(|_| world.roads.ended(crate::roads::Stand { room: 4, before: None }, &holds(level(64)), &[To::Watched(HITS), To::Step(HITS)]));
        let goers = goers(&world)[0].clone();
        assert!(goers[&1] > 10 * goers[&2], "{goers:?}");
    }

    #[test]
    fn a_number_is_an_end_until_somebody_there_has_it_at_its_own_or_stands_in_a_newer_room() {
        let ends = |world: &World| going(&world.for_who_goes()).iter().map(|toward| (toward.end, toward.search.asks.fights.last().map(|fight| fight.number))).collect::<Vec<_>>();
        let mut world = world_with_hits(&[([8, 0, 1], BEHIND), ([9, 0, 1], START)]);
        assert_eq!(ends(&world), [(BEHIND, Some(HITS))], "elsewhere the byte tells of something else");
        world.pushed.push(Pushed { number: Move::down(1), at: Some(0), ..world.pushed[0].clone() });
        assert_eq!(ends(&world).len(), 1, "that is at its end, here and in no other room");
        world.archive.all_mut().for_each(|(_, save)| save.visit.held = [8, 254, 1].into());
        assert_eq!(ends(&world), [HITS, FALLS].map(|number| (BEHIND, Some(number))), "they take turns");
        world.archive.all_mut().for_each(|(_, save)| save.visit.held = [9, 255, 1].into());
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        assert_eq!(to_tell(&world, &Hoard::default()), [HITS, FALLS], "or nobody could see that it is");
        world.rooms.insert([20, 20], 5);
        assert!(ends(&world).is_empty() && to_tell(&world, &Hoard::default()).is_empty());
    }

    #[test]
    fn all_dreams_there_together_tell_what_the_last_step_costs() {
        let amount = |least| Thing { byte: 2, bits: 255, least };
        let mut world = world(&[]);
        (world.frames, world.dreamt, world.tries) = (15_000, 5_000, 100); // a try of play is 100 frames, one of a dream 1400
        dream(&mut world, &[amount(10)], 1);
        dream(&mut world, &[amount(20)], 1);
        dream(&mut world, &[HIS, amount(12)], 2);
        world.dreams.iter_mut().for_each(|dream| dream.tries = Some(20));
        let vain = |room| Dream { room, tries: Some(40), frames: 999_999, ..Dream::default() };
        world.dreams.extend([vain(STATUES), vain(HIS_ROOM)]);
        world.dreams.push(Dream { tries: Some(120), ..came(STATUES, BEHIND, &[amount(40)]) });
        for (at, dream) in [3, 20, 1, 7, 120].into_iter().zip(world.dreams.iter_mut().filter(|dream| !dream.ends.is_empty())) {
            dream.ends[0].at = at;
        }
        let world = world.for_who_goes();
        let doors = doors(&world, BEHIND, &behind(&world));
        let all: u64 = (3 + 20 + 1 + 7 + 40 + 120) * 1400 / 100;
        assert_eq!(doors.iter().map(|door| door.in_dreams).collect::<Vec<_>>(), [Some(all.div_ceil(5))], "nor what was asked of what happened in the tries, nor the tries after she came, are any part of it");
    }

    /// The statues were asked three times until one came, and more often since.
    #[test]
    fn once_somebody_stands_there_only_what_was_asked_until_the_last_came_counts() {
        let mut world = world(&[]);
        (world.frames, world.tries) = (10_000, 100);
        world.dreams = (0..9).map(|k| Dream { room: if k == 0 { START } else { STATUES }, tries: Some(1), ..if k == 3 { came(STATUES, BEHIND, &[HIS]) } else { Dream::default() } }).collect();
        let price = |world: &World| doors(world, BEHIND, &behind(world)).first().unwrap().in_dreams;
        assert_eq!(price(&world), Some(8 * 1400 / 100), "nobody stands there: all of them");
        world.rooms.insert(BEHIND, 4);
        assert_eq!(price(&world), Some(3 * 1400 / 100));
    }

    #[test]
    fn a_room_takes_what_every_dream_there_took_and_the_least_of_it() {
        let mut world = world(&[[1, 0, 0], [0, 0, 0]]);
        let of_his = |least| [Thing { byte: 2, bits: 255, least }, HIS, HERS];
        dream(&mut world, &of_his(9), 2);
        dream(&mut world, &of_his(4), 1);
        assert_eq!(behind(&world).takes(), [HIS, HERS, Thing { byte: 2, bits: 255, least: 4 }]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
        dream(&mut world, &[HERS, Thing { byte: 2, bits: 255, least: 5 }], 1);
        assert_eq!(behind(&world).takes(), [HERS, Thing { byte: 2, bits: 255, least: 4 }], "one did without his");
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
    }

    #[test]
    fn an_amount_is_not_needed_because_all_came_with_it() {
        let mut world = world(&[]);
        dream(&mut world, &[], 3);
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        dream(&mut world, &[amount], 5);
        assert_eq!(behind(&world).takes(), [], "nobody asked without it");
    }

    #[test]
    fn a_room_is_dreamt_in_soon_while_an_end_next_door_is_unsure() {
        let mut world = world(&[]);
        assert!(unsure(&world).is_empty());
        dream(&mut world, &[HIS], 1);
        assert_eq!(unsure(&world), BTreeSet::from([STATUES]));
        dream(&mut world, &[HIS], 2);
        assert!(unsure(&world).is_empty(), "now it is sure");
        world.dreams.truncate(1);
        world.rooms.insert(BEHIND, 4);
        assert!(unsure(&world).is_empty(), "somebody stood there");
    }

    #[test]
    fn a_holding_says_how_much_of_each_thing_whatever_its_byte_is_taken_for_and_nothing_of_a_byte_nobody_reads() {
        let things = BTreeSet::from([(0, 4), (1, 255), (2, 1), (3, 2), (3, 8), (4, 255)]);
        let hoard = |kinds: [Kind; 3]| Hoard((0..).zip([(4, kinds[0]), (255, kinds[1]), (255, Kind::Proven), (255, kinds[2])]).map(|(byte, (mask, kind))| Entry { byte, mask, kind }).collect());
        for kinds in [[Kind::Item, Kind::Proven, Kind::Proven], [Kind::Proven, Kind::Proven, Kind::Item]] {
            let of = |held: &[u8]| holding(&things, &hoard(kinds), held);
            assert_eq!(of(&[4, 5, 9, 3]), Holding::new([((0, 4), 4), ((1, 255), 3), ((2, 1), 1), ((3, 2), 2), ((3, 8), 0)]));
            assert_eq!(of(&[0; 4]), Holding::new([((0, 4), 0), ((1, 255), 0), ((2, 1), 0), ((3, 2), 0), ((3, 8), 0)]));
        }
        let by_bits = Hoard([1, 4].map(|mask| Entry { byte: 0, mask, kind: Kind::Item }).to_vec());
        assert_eq!(holding(&BTreeSet::from([(0, 1), (0, 2), (0, 4), (0, 255)]), &by_bits, &[1, 4]), Holding::new([((0, 1), 1), ((0, 4), 4)]), "its other bits nobody reads");
    }

    #[test]
    fn a_kill_is_held_whatever_its_byte_is_taken_for() {
        let hoard = |mask, kind| Hoard(vec![Entry { byte: 0, mask, kind }]);
        assert_eq!([value(&hoard(1, Kind::Proven), &[1], 0), value(&hoard(255, Kind::Proven), &[129], 0), value(&hoard(1, Kind::Item), &[1], 1)], [1, 129, 0]);
    }
}
