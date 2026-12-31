//! Goals, worked backward from an end: its last step, that nobody took yet. That leads into a room that dreams came to and nobody stood in (lend.rs); or while none is known it
//! moves a number on in the last end that anybody reached, for who stands there too. The ways lead there, or for who lacks something it takes, to where that was won first.
#![forbid(unsafe_code)]
use std::borrow::Cow;
use std::cell::RefCell;
use std::cmp::Reverse;
use std::collections::btree_map::Entry::Vacant;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex};

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::archive::Save;
use crate::counts::{least, level, most_of, Entry, Held, Hoard, Kind};
use crate::dreams::{Dream, Pushed, Win, A_TRY, NO_LUCK};
use crate::fights::{fight, fights, line, to_its_end, won_next_door};
use crate::lend::{self, Thing};
use crate::place::Point;
use crate::roads::{Far, Fight, Hers, Holding, InDreams, LastStep, LastSteps, Passages, Step, Then, To, Use, Ways};
use crate::world::World;

/// A wished-for state of a saver.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum Goal {
    /// She stands in this room.
    Stand(Point),
    /// She holds so much of this. only_in: a number of one room, as a boss's health is; elsewhere its byte may tell of anything
    Hold { what: Entry, least: u8, only_in: Option<Point> },
}

impl From<Thing> for Goal {
    fn from(thing: Thing) -> Self {
        let (kind, least) = if thing.is_amount() { (Kind::Proven, thing.least) } else { (Kind::Won, 1) };
        Goal::Hold { what: Entry { byte: thing.byte, mask: thing.bits, kind }, least, only_in: None }
    }
}

impl Goal {
    /// The room it is wished for in; None: anywhere
    pub fn room(&self) -> Option<Point> {
        match *self {
            Goal::Stand(room) => Some(room),
            Goal::Hold { only_in, .. } => only_in,
        }
    }

    /// None: nothing is won by standing somewhere
    pub fn wins(&self) -> Option<Win> {
        if let Goal::Hold { what, .. } = self { Some((what.byte, what.mask)) } else { None }
    }

    pub fn is_amount(&self) -> bool {
        matches!(self, Goal::Hold { what, .. } if what.is_amount())
    }

    /// Whether who holds this has it, whatever its byte is taken for.
    pub fn is_held(&self, hoard: &Hoard, held: &[u8]) -> bool {
        let Goal::Hold { what, least, .. } = *self else { return false };
        let much = hoard.of_byte(held, what.byte) & what.mask;
        if what.is_amount() { much >= least } else { much == what.mask }
    }

    pub fn least(&self) -> u8 {
        if let Goal::Hold { least, .. } = self { *least } else { 1 }
    }

    /// How much of it she still lacks.
    pub fn lacks(&self, hoard: &Hoard, save: &Save) -> u8 {
        match *self {
            Goal::Stand(room) => u8::from(save.place.room() != Some(room)),
            Goal::Hold { least, only_in: Some(room), .. } if save.place.room() != Some(room) => least,
            Goal::Hold { what, least, .. } => least.saturating_sub(hoard.much(&save.visit.held, &what)),
        }
    }
}

/// One way to come to a goal: a step that is made once, or as many times as a number is away from its end.
#[derive(Clone, Debug)]
pub struct Way {
    pub last: LastStep,
    /// The number that its steps move on to its end
    pub moves: Option<Goal>,
    /// How much of each supply a step uses up, by its byte; none that it takes nothing of
    pub uses: BTreeMap<usize, f64>,
    /// The items that each dream took that came this way
    pub took: Vec<BTreeSet<Goal>>,
}

impl From<LastStep> for Way {
    fn from(last: LastStep) -> Self {
        Way { last, moves: None, uses: BTreeMap::new(), took: Vec::new() }
    }
}

impl Way {
    pub fn is_fought_where(&self, save: &Save) -> bool {
        matches!(self.moves, Some(Goal::Hold { only_in, .. }) if only_in == save.place.room())
    }

    /// How many steps of it she has before her.
    pub fn to_go(&self, hoard: &Hoard, save: &Save) -> u8 {
        self.moves.filter(|_| self.is_fought_where(save)).map_or(self.last.upto, |number| number.lacks(hoard, save).max(1))
    }

    /// Who lacks these comes as often as the dreams that took none of them. None did: as if one had, for nobody knows that it can't be done. The cost of a fight is told by the
    /// tries there alone.
    fn last_without(&self, lacks: &BTreeSet<Goal>) -> LastStep {
        let without = self.took.iter().filter(|took| took.is_disjoint(lacks)).count();
        let [all, without] = [self.took.len(), without].map(|dreams| dreams.max(1) as u64);
        LastStep { uses: self.by_a_step(), in_dreams: self.last.in_dreams.map(|dreams| InDreams { tries: (dreams.tries * all).div_ceil(without), ..dreams }), ..self.last.clone() }
    }

    /// By their bytes
    pub fn uses_up(&self) -> impl Iterator<Item = usize> + '_ {
        self.uses.keys().copied()
    }

    /// What its steps use up from the first to the last
    fn takes_in_all(&self) -> impl Iterator<Item = Thing> + '_ {
        self.uses.iter().map(|(&byte, much)| Thing { byte, bits: 255, least: (f64::from(self.last.upto) * much).ceil() as u8 })
    }

    /// The same, for whoever leaves to fetch it has them all before her again. No more than the most that anybody holds: who has that can but try.
    pub fn needs<'a>(&'a self, most: &'a BTreeMap<usize, u8>) -> impl Iterator<Item = Goal> + 'a {
        self.takes_in_all().map(|all| Thing { least: all.least.min(most.get(&all.byte).copied().unwrap_or(0)), ..all }.into())
    }

    /// The same for the roads, which find out what a step without any of it costs
    fn by_a_step(&self) -> Arc<[Use]> {
        self.uses.iter().map(|(&byte, much)| Use { byte, by_a_step: (1000.0 * much).ceil() as u32, without: 0 }).collect()
    }
}

/// What an end asks of who goes there.
#[derive(Clone, Default)]
pub struct Asks {
    /// The ways to the end itself
    pub last: Vec<Way>,
    /// The ways to win whatever dreams took to come there, and what those use up
    pub first: BTreeMap<Win, Vec<Way>>,
    /// Those of all these ways that move a number on: few, where a supply may be won in hundreds of rooms
    pub fights: Vec<Way>,
    /// The other fights that may bar her way, though somebody won them already
    pub before: Vec<Way>,
    /// Those that some way there takes
    pub items: BTreeSet<Goal>,
    /// Of those, what moving a number on leaves, each with whatever every number that leaves it leaves too: it's all won at once
    pub fought_for: BTreeMap<Goal, BTreeSet<Goal>>,
    /// What any dream took there, by each room on its way
    pub used: BTreeSet<(Win, Point)>,
    /// What tells passages apart on the way there
    pub things: BTreeSet<Win>,
    /// The amounts, by their bytes, that several of the dreams there took: what one took may be junk, of which somebody holds a lot
    pub amounts: BTreeSet<usize>,
    /// The most that anybody holds of each amount, by its byte: the hoard may be another by the time who goes is asked
    pub most: BTreeMap<usize, u8>,
}

impl Asks {
    /// Of a fight that none is known to use up, any may be.
    pub fn is_use_unknown(&self) -> bool {
        self.fights.iter().any(|fight| fight.uses.is_empty())
    }

    /// Those before the end too
    pub fn all_fights(&self) -> impl Iterator<Item = &Way> {
        self.fights.iter().chain(&self.before)
    }

    /// The most of this supply that all together could take of anybody
    fn could_take(&self, byte: usize) -> u8 {
        let all: f64 = self.all_fights().filter_map(|fight| Some(f64::from(fight.last.upto) * fight.uses.get(&byte)?)).sum();
        all.ceil() as u8
    }

    /// The supplies that the fights use up
    pub fn use_up(&self) -> impl Iterator<Item = usize> + '_ {
        self.fights.iter().flat_map(Way::uses_up)
    }

    pub fn ways_to(&self, goal: &Goal) -> &[Way] {
        goal.wins().and_then(|win| self.first.get(&win)).map_or(&[], Vec::as_slice)
    }

    /// What she goes there with. What she gave where dreams used it counts as held: the step that takes it is behind her, and the way on is hers.
    pub fn goes_with<'a>(&self, hoard: &Hoard, save: &'a Save) -> Cow<'a, [u8]> {
        with_given(hoard, &save.visit.held, &self.given(save))
    }

    /// What she gave where dreams used it
    pub fn given(&self, save: &Save) -> BTreeSet<Win> {
        save.gave.intersection(&self.used).map(|(thing, _)| *thing).collect()
    }

    /// Her first step on a way, and how much she has still to win by it. None: there is no way from that room, or she has all that is to be won.
    fn begins<'a>(&self, far: &'a Far, room: u32, hoard: &Hoard, save: &Save, hers: &Hers) -> Option<(&'a Step, u8)> {
        let step = far.get(&room)?;
        let lacks = self.fight_by(&step.last).map_or_else(|| step.lacks(hers), |fight| fight.to_go(hoard, save));
        (lacks > 0).then_some((step, lacks))
    }

    fn fight_by(&self, last: &LastStep) -> Option<&Way> {
        self.fights.iter().find(|way| way.last.passage() == last.passage())
    }

    /// What else each fight that needs so much of this supply needs, if any does. Not all of theirs together: whoever tries all orders of those is never done.
    fn needed_beside(&self, amount: &Goal) -> BTreeSet<BTreeSet<Goal>> {
        let needs = self.all_fights().map(|fight| fight.needs(&self.most).collect::<BTreeSet<_>>()).filter(|needs| needs.contains(amount));
        needs.map(|needs| &needs - &[*amount].into()).chain([BTreeSet::new()]).collect()
    }

    /// By just as much as she holds: a level says nothing of whether it lasts
    pub fn cheapest(&self, ways: &[Far], world: &World, save: &Save) -> Cheapest {
        let (hoard, room, held) = (&world.archive.hoard, world.room_of(&save.place)?, &save.visit.held);
        let much = once_each(|byte| hoard.of_byte(held, byte));
        let stands_at = once_each(|number| hoard.much(held, &number));
        let left = |fight: &Fight| match fight.step.to {
            Some(To::Step(number)) if fight.step.room == room => fight.end.saturating_sub(stands_at(number)).min(fight.step.upto),
            _ => fight.step.upto,
        };
        let hers = Hers { much: &much, left: &left };
        let price = |far| self.begins(far, room, hoard, save, &hers).map(|(step, lacks)| step.price(lacks, &hers));
        ways.iter().zip(0..).filter_map(|(far, way)| Some((price(far)?, way))).min()
    }
}

/// Its tries, and which of the ways it is. None: she has no way
pub type Cheapest = Option<(u64, usize)>;

/// Asks once for each: the hoard is long, and many ways ask for the same few.
fn once_each<K: Copy + PartialEq>(ask: impl Fn(K) -> u8) -> impl Fn(K) -> u8 {
    let known = RefCell::new(Vec::new());
    move |key| {
        let told = known.borrow().iter().find(|(its, _)| *its == key).map(|(_, much)| *much);
        told.unwrap_or_else(|| { let much = ask(key); known.borrow_mut().push((key, much)); much })
    }
}

/// The dreams that came to a room.
#[derive(Clone, Debug, Default)]
pub struct Dreamt {
    /// By the room they began in
    from: BTreeMap<Point, Vec<Came>>,
}

/// How a dream came to a room.
#[derive(Clone, Debug)]
pub struct Came {
    pub took: Vec<Thing>,
    /// The rooms on its way
    through: Vec<Point>,
    /// World::door
    door: Point,
}

impl Dreamt {
    pub fn is_sure(&self) -> bool {
        self.all().count() >= NO_LUCK
    }

    fn all(&self) -> impl Iterator<Item = &Vec<Thing>> {
        self.from.values().flatten().map(|came| &came.took)
    }

    /// Without what the hoard doesn't tell of, as bits that were only won on the way, or what no longer counts: nobody can be seen to hold it. What was fought for next
    /// door each of them took, and whatever else the same fight leaves comes with it.
    fn of_today(&self, world: &World) -> Dreamt {
        let hoard = &world.archive.hoard;
        let from = self.from.iter().map(|(&from, dreams)| {
            let fights = won_next_door(world, from, dreams);
            let left: BTreeSet<Thing> = fights.values().flat_map(|one| one.wins()).collect();
            let took = |came: &Came| came.took.iter().filter(|thing| !left.contains(thing)).chain(fights.keys()).filter(|thing| tells(hoard, thing)).copied().collect();
            (from, dreams.iter().map(|came| Came { took: took(came), ..came.clone() }).collect())
        });
        Dreamt { from: from.collect() }
    }

    fn used(&self) -> BTreeSet<(Win, Point)> {
        let of = |came: &Came| came.took.iter().flat_map(|thing| came.through.iter().map(|&room| ((thing.byte, thing.bits), room))).collect::<Vec<_>>();
        self.from.values().flatten().flat_map(of).collect()
    }

    fn won_next_door<'a>(&'a self, world: &'a World) -> impl Iterator<Item = (Thing, &'a Pushed)> {
        self.from.iter().flat_map(|(&from, dreams)| won_next_door(world, from, dreams))
    }

    /// What several of them took, and how many: what one took may be junk.
    fn often(&self) -> BTreeMap<Win, usize> {
        let mut times: BTreeMap<Win, usize> = BTreeMap::new();
        self.all().flatten().for_each(|thing| *times.entry((thing.byte, thing.bits)).or_default() += 1);
        times.retain(|_, times| *times >= NO_LUCK);
        times
    }

    fn items(&self) -> BTreeSet<Goal> {
        let often = self.often();
        self.all().flatten().filter(|thing| !thing.is_amount() && often.contains_key(&(thing.byte, thing.bits))).copied().map(Goal::from).collect()
    }

    /// Of each amount, the least that any of them took of each level, for finer than that nobody knows whether more helps: which is worth fetching, the prices tell.
    fn amounts(&self) -> Vec<Goal> {
        let most_first: BTreeSet<Reverse<Thing>> = self.all().flatten().filter(|thing| thing.is_amount()).map(|thing| Reverse(*thing)).collect();
        most_first.into_iter().map(|Reverse(thing)| ((thing.byte, level(thing.least)), thing)).collect::<BTreeMap<_, _>>().into_values().map(Goal::from).collect()
    }
}

pub type Ends = BTreeMap<Point, Dreamt>;

/// Every room that dreams came to.
fn ends_of(world: &World) -> Ends {
    let mut ends = Ends::new();
    for (dream, end) in world.dreams.iter().flat_map(|dream| world.came(dream).map(move |end| (dream, end))) {
        let through = if end.through.is_empty() { vec![dream.room] } else { end.through.clone() };
        let came = Came { took: end.took.clone(), through, door: world.door(dream, end) };
        ends.entry(end.room).or_default().from.entry(dream.room).or_default().push(came);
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

/// Of the rooms that somebody stood in, the last that dreams had surely come to or that is one of these. A new room that is neither ends nothing: she may have walked into it
/// anywhere, while others are in the midst of a fight.
pub fn last_reached(world: &World, where_numbers_win: impl IntoIterator<Item = Point>) -> Option<Point> {
    let dreamt = ends_of(world).into_iter().filter(|(_, dreamt)| dreamt.is_sure()).map(|(room, _)| room);
    dreamt.chain(where_numbers_win).filter_map(|room| Some((*world.rooms.get(&room)?, room))).max().map(|(_, room)| room)
}

/// Whether somebody could go as any of the dreams that came there did. What nobody ever held, a dream won on its way by moving a number on: if no number there is known to win
/// any of what it took, that was luck. Any, though somebody holds that already, for a true win leaves this and that beside what is known of it.
fn can_be_reached(world: &World, end: Point) -> bool {
    let was_held = |thing: &Thing| world.tally.was_held((thing.byte, thing.bits));
    let wins_there = |room, took: &[Thing]| world.pushed.iter().any(|one| one.room == room && one.wins().any(|won| took.contains(&won)));
    world.dreams.iter().filter_map(|dream| Some((dream.room, &world.came_to(end, dream)?.took))).any(|(from, took)| took.iter().all(was_held) || wins_there(from, took))
}

/// The rooms that something is wished for in: those of which dreams surely showed what coming there takes, and nobody stood there, though somebody could. While there is none, the last that somebody
/// reached: what is behind that, nobody knows yet, and whoever comes there fuller may do what she couldn't.
pub fn rooms_wanted(world: &World) -> Ends {
    let (reached, open): (Ends, Ends) = ends_of(world).into_iter().filter(|(_, dreamt)| dreamt.is_sure()).partition(|(room, _)| world.rooms.contains_key(room));
    let open: Ends = open.into_iter().filter(|(room, _)| can_be_reached(world, *room)).collect();
    if !open.is_empty() {
        return open;
    }
    let numbers = world.pushed.iter().filter(|one| one.at.is_some() && !one.leaves.is_empty()).map(|one| one.room);
    last_reached(world, numbers).map(|room| (room, reached.get(&room).cloned().unwrap_or_default())).into_iter().collect()
}

/// Where dreams look for a goal while there is none, of these rooms: the last end reached, where turns go meanwhile, and the last that somebody first came to. Not one of the two: into
/// the last she may have walked before any dream told of it, and it may lie elsewhere than what she is stuck at.
pub fn fronts(world: &World, rooms: &[Point]) -> Vec<Point> {
    let wanted = rooms_wanted(world);
    let has_goal = wanted.keys().any(|room| !world.rooms.contains_key(room));
    let newest = rooms.iter().max_by_key(|&room| world.rooms.get(room));
    rooms.iter().filter(|&room| !has_goal && (wanted.contains_key(room) || Some(room) == newest)).copied().collect()
}

/// As told by the hoard of today
fn ends_wanted(world: &World) -> impl Iterator<Item = (Point, Dreamt)> + '_ {
    rooms_wanted(world).into_iter().map(|(room, dreamt)| (room, dreamt.of_today(world)))
}

/// What is wished for in such a room: to stand there. Once somebody did: each number of it that nobody there has at its end, if there is one.
fn wanted(world: &World, room: Point) -> Vec<Goal> {
    let there = || world.archive.saves().map(|(_, save)| save).filter(|save| save.place.room() == Some(room));
    let numbers = world.pushed.iter().filter(|one| one.room == room && world.rooms.contains_key(&room)).filter_map(|one| to_its_end(world, one));
    let open: Vec<Goal> = numbers.filter(|number| there().all(|save| number.lacks(&world.archive.hoard, save) > 0)).collect();
    if open.is_empty() { vec![Goal::Stand(room)] } else { open }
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

pub fn with_given<'a>(hoard: &Hoard, held: &'a [u8], given: &BTreeSet<Win>) -> Cow<'a, [u8]> {
    if given.is_empty() {
        return held.into();
    }
    hoard.0.iter().zip(held).map(|(entry, held)| if given.contains(&(entry.byte, entry.mask)) { entry.mask } else { *held }).collect::<Vec<_>>().into()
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

/// The proven supplies that roads tell of
pub fn supplies(world: &World) -> BTreeSet<Win> {
    let hoard = &world.archive.hoard;
    hoard.of(Kind::Proven).map(|k| (hoard.0[k].byte, 255)).filter(|supply| world.roads.things.contains(supply)).collect()
}

/// What to lend: every item that some save holds, what pushed numbers leave among them, and of each proven supply the most that any holds.
pub fn to_lend(world: &World) -> Vec<Thing> {
    let hoard = &world.archive.hoard;
    let most = most_held(world);
    let mut some = vec![0u8; hoard.0.len()];
    world.archive.saves().for_each(|(_, save)| some.iter_mut().zip(&*save.visit.held).for_each(|(some, &held)| *some |= held));
    let items = hoard.items().filter(|entry| entry.mask.count_ones() == 1).map(|entry| (entry.byte, entry.mask));
    let bits = items.chain(left_behind(world)).filter(|&(byte, bits)| hoard.of_byte(&some, byte) & bits != 0).map(|(byte, bits)| Thing { byte, bits, least: bits });
    let amounts = hoard.of(Kind::Proven).filter(|&k| most[k] > 1).map(|k| Thing { byte: hoard.0[k].byte, bits: 255, least: most[k] });
    bits.chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// What the hoard has to tell of beside what is worth holding: the number of every fight on the way to an end, wherever it is fought, and of those that are an end; of every
/// fight that uses something up, for whoever comes there after the first has it before her; and what was won next door to an end.
pub fn to_tell(world: &World, hoard: &Hoard) -> Vec<Entry> {
    let wanted = rooms_wanted(world);
    let next_door: BTreeSet<Thing> = wanted.values().flat_map(|dreamt| dreamt.won_next_door(world)).map(|(thing, _)| thing).collect();
    let items = wanted.iter().flat_map(|(end, dreamt)| items_for(world, *end, &dreamt.of_today(world)));
    let asked: BTreeSet<Goal> = items.chain(next_door.iter().copied().map(Goal::from)).collect();
    let is_end = |room| world.rooms.contains_key(room) && wanted.contains_key(room);
    let numbers = world.pushed.iter().filter(|one| is_end(&one.room) || one.wins().any(|won| asked.contains(&won.into()))).filter_map(|one| Some(line(one)?.0));
    let on_the_way = world.pushed.iter().filter(|one| uses_up(world, one)).filter_map(|one| Some(line(one)?.0));
    let entries = next_door.iter().map(|thing| Entry { byte: thing.byte, mask: thing.bits, kind: Kind::Won }).chain(numbers).chain(on_the_way);
    let is_new = |entry: &Entry| entry.is_number() || hoard.0.iter().all(|its| its.byte != entry.byte || its.mask & entry.mask == 0);
    entries.filter(is_new).collect::<BTreeSet<_>>().into_iter().collect()
}

/// The items that this end asks for: not what somebody came there without.
fn items_for(world: &World, end: Point, dreamt: &Dreamt) -> BTreeSet<Goal> {
    let came_without = |item: &Goal| world.rooms.get(&end).zip(item.wins()).is_some_and(|(&room, item)| world.roads.came_without(room, item));
    dreamt.items().into_iter().filter(|item| !came_without(item)).collect()
}

/// What tells passages apart: the items that dreams to some room took, and the amounts that matter for this end: those that any dream took to come
/// there, or where an item for it is won, for having none of what most need makes it less likely. By all that saves hold hardly any two tries would compare (which doors
/// she opened is held as well), and the ways would be too many to find.
fn tell_apart(world: &World, end: &Dreamt) -> BTreeSet<Win> {
    let won: BTreeSet<u32> = end.items().iter().filter_map(Goal::wins).flat_map(|item| where_won(world, item)).collect();
    let on_the_way = ends(world).filter(|(room, _)| world.rooms.get(room).is_some_and(|room| won.contains(room))).map(|(_, dreamt)| dreamt);
    let amounts = on_the_way.chain([end.clone()]).flat_map(|dreamt| dreamt.amounts());
    let items = ends(world).filter(|(_, dreamt)| dreamt.is_sure()).flat_map(|(_, dreamt)| dreamt.items());
    amounts.chain(items).filter_map(|goal| goal.wins()).collect()
}

/// Where tries won it, and where pushing a number won it, if only in dreams yet.
fn where_won(world: &World, win: Win) -> BTreeSet<u32> {
    let named = world.pushed.iter().filter(|one| one.wins().any(|won| (won.byte, won.bits) == win));
    named.filter_map(|one| world.rooms.get(&one.room).copied()).chain(world.roads.won_from(To::Won(win.0, win.1))).collect()
}

/// Those of these items that moving a number on leaves, each with those that every such number leaves too
fn won_at_once(world: &World, items: &BTreeSet<Goal>) -> BTreeMap<Goal, BTreeSet<Goal>> {
    let mut at_once: BTreeMap<Goal, BTreeSet<Goal>> = BTreeMap::new();
    for one in &world.pushed {
        let left: BTreeSet<Goal> = one.wins().map(Goal::from).filter(|won| items.contains(won)).collect();
        for won in &left {
            at_once.entry(*won).and_modify(|those| *those = &*those & &left).or_insert_with(|| left.clone());
        }
    }
    at_once
}

/// The ways to win something: to move a number on that leaves it at its end; where none does, as tries won it.
fn ways_to_win(world: &World, win: Win) -> Vec<Way> {
    let fights = fights(world, win);
    if fights.is_empty() { where_won(world, win).into_iter().map(|room| LastStep::to(room, Some(To::Won(win.0, win.1))).into()).collect() } else { fights }
}

/// From what an end takes back: the ways to win that, and whatever supply those use up.
fn worked_backward(world: &World, takes: impl IntoIterator<Item = Win>) -> BTreeMap<Win, Vec<Way>> {
    let mut ways = BTreeMap::new();
    let mut open: Vec<Win> = takes.into_iter().collect();
    while let Some(win) = open.pop() {
        if let Vacant(unknown) = ways.entry(win) {
            open.extend(unknown.insert(ways_to_win(world, win)).iter().flat_map(Way::uses_up).map(|byte| (byte, 255)));
        }
    }
    ways
}

/// The rooms where dreams made their last step to an end, each with how many tries of play one passage cost all dreams that began there or where those who came this way did,
/// whatever they took, without what was asked of what happened in them; None: none is told of any more. And which of these items each took.
fn doors(world: &World, end: Point, dreamt: &Dreamt, items: &BTreeSet<Goal>) -> Vec<Way> {
    let a_try = world.played().div_ceil(world.tries.max(1)).max(1);
    let doors: BTreeSet<Point> = dreamt.from.values().flatten().map(|came| came.door).collect();
    doors.into_iter().filter_map(|door| {
        let is_through = |came: &&Came| came.door == door;
        let rooms: BTreeSet<Point> = dreamt.from.iter().filter(|(_, dreams)| dreams.iter().any(|came| is_through(&came))).map(|(from, _)| *from).chain([door]).collect();
        let asked = world.asked_for(end, &rooms);
        // Where what is fought for wasn't won, nobody could come: the hardest of it tells which those are.
        let could_come = |room: &Point| {
            let askings: Vec<&Dream> = asked.iter().filter(|dream| dream.room == *room).copied().collect();
            let had = |thing: &Thing| askings.iter().filter(|dream| world.came_to(end, dream).is_some() || dream.found.iter().flat_map(|found| &found.marks).flat_map(lend::things).any(|won| won == *thing)).copied().collect::<Vec<_>>();
            let fights = won_next_door(world, *room, dreamt.from.get(room).map_or(&[], Vec::as_slice));
            fights.keys().map(had).min_by_key(Vec::len).unwrap_or(askings)
        };
        let askings: Vec<&Dream> = rooms.iter().flat_map(could_come).collect();
        let came = askings.iter().filter(|dream| world.came_to(end, dream).is_some_and(|end| world.door(dream, end) == door)).count() as u64;
        let until = |dream: &Dream| A_TRY * world.came_to(end, dream).map(|came| came.at).or(dream.tries).unwrap_or(0);
        let tries = askings.iter().map(|dream| until(dream)).sum::<u64>().div_ceil(a_try).max(1);
        let room = *world.rooms.get(&door)?;
        let took = || dreamt.from.values().flatten().filter(is_through).map(|came| &came.took);
        let much = |thing: &Thing| ((thing.byte, thing.bits), if thing.is_amount() { level(thing.least) } else { thing.least });
        // What only one or two dreams took may be junk that nobody holds.
        let counts = |thing: &&Thing| thing.is_amount() || items.contains(&Goal::from(**thing));
        let was_tried = took().any(|took| world.roads.was_tried_with(room, &Holding::new(took.iter().filter(counts).map(much))));
        let last = LastStep { in_dreams: (came > 0).then(|| InDreams { tries: tries.div_ceil(came), was_tried }), ..LastStep::to(room, None) };
        Some(Way { took: these_of(took(), items), ..last.into() })
    }).collect()
}

/// Which of these items each dream took
fn these_of<'a>(dreams: impl IntoIterator<Item = &'a Vec<Thing>>, items: &BTreeSet<Goal>) -> Vec<BTreeSet<Goal>> {
    dreams.into_iter().map(|took| took.iter().copied().map(Goal::from).filter(|thing| items.contains(thing)).collect()).collect()
}

/// The ways to an end for who has the same, by what a round knew. It is kept as long as its answers are: somebody may come who has what nobody had.
#[derive(Default)]
pub struct Search {
    pub asks: Asks,
    /// As much of each amount as some dream took, by levels, or as a fight on the way needs
    amounts: BTreeSet<Goal>,
    /// Ends that take the same amounts share them
    ways: Arc<Mutex<Ways>>,
}

struct Known<'a> {
    ways: &'a mut Ways,
    /// The ways on for who still lacks these items and holds this: whatever the order in which she wins them
    onward: FxHashMap<(BTreeSet<Goal>, Holding), Arc<Far>>,
    /// The ways on for who may still fetch these and holds this: whatever the order in which she fetches them
    fetching: FxHashMap<(BTreeSet<Goal>, Holding), Arc<Far>>,
}

impl<'a> Known<'a> {
    fn by(ways: &'a mut Ways) -> Self {
        Known { ways, onward: FxHashMap::default(), fetching: FxHashMap::default() }
    }
}

impl Search {
    /// All that any way takes, also what a fight uses up that nobody holds as much of
    pub fn takes(&self) -> BTreeSet<Goal> {
        let fights = self.asks.fights.iter().flat_map(Way::takes_in_all).map(Goal::from);
        self.asks.items.iter().chain(&self.amounts).copied().chain(fights).filter(|goal| goal.least() > 0).collect()
    }

    /// What is still to come for everybody once somebody stands next door, as dreams priced it: tries in play that failed there say nothing in it
    pub fn common(&self) -> u64 {
        self.last_steps().filter_map(|last| last.in_dreams).map(|dreams| dreams.tries).min().unwrap_or(0)
    }

    pub fn is_last(&self, room: u32) -> bool {
        self.last_steps().any(|last| last.room == room)
    }

    fn last_steps(&self) -> impl Iterator<Item = &LastStep> {
        self.asks.last.iter().map(|way| &way.last)
    }

    /// The last steps for who lacks these, but for those that no dream made without something of these that is fought for: whoever tries anything there tries that.
    fn last_steps_without(&self, ways: &mut Ways, lacks: &BTreeSet<Goal>, holding: &Holding) -> LastSteps {
        let fights = self.fought_for(lacks);
        let open = self.asks.last.iter().filter(|way| way.took.is_empty() || way.took.iter().any(|took| took.is_disjoint(&fights)));
        open.map(|way| ways.using(way.last_without(lacks), holding)).collect()
    }

    /// Whatever she does first: she goes on to the end or wins an item; or she fetches more of an amount, each apart, for which is cheaper hangs on just how much she holds of it.
    pub fn ways(&self, holding: &Holding, lacks: &BTreeSet<Goal>) -> Vec<Far> {
        let ways = &mut *self.ways.lock().expect("a thread died");
        let [on, items, amounts] = self.on_or_first(ways, holding, lacks);
        let mut last: BTreeMap<Option<Win>, LastSteps> = [(None, &on | &items)].into();
        amounts.into_iter().for_each(|step| { last.entry(step.wins).or_default().insert(step); });
        self.ways_to_make(ways, &last.into_values().collect::<Vec<_>>(), holding)
    }

    fn on_or_first(&self, ways: &mut Ways, holding: &Holding, lacks: &BTreeSet<Goal>) -> [LastSteps; 3] {
        let known = &mut Known::by(ways);
        let items = self.winning(known, lacks, lacks, holding, holding);
        let to_fetch = self.amounts.iter().flat_map(|amount| self.asks.needed_beside(amount).into_iter().map(move |beside| (amount, beside)));
        let amounts = to_fetch.flat_map(|(amount, beside)| self.fetching(known, amount, &beside, lacks, holding, holding)).collect();
        [self.last_steps_without(ways, lacks, holding), items, amounts]
    }

    /// From each room the cheapest way to make one of each of these. And whatever takes several steps by itself where it is made: dear for who has all of them before her, it may
    /// be cheap for her. To fetch something, only if it is for who holds the most of her level: hundreds of teams keep their ways.
    fn ways_to_make(&self, ways: &mut Ways, last: &[LastSteps], holding: &Holding) -> Vec<Far> {
        let found: Vec<Far> = last.iter().map(|last| ways.find(last, holding)).collect();
        let much = |byte| most_of(holding.much((byte, 255)));
        let hers = Hers { much: &much, ..Hers::default() };
        let price = |step: &Step| step.price_of_all(&hers);
        let mut here: BTreeMap<u32, Vec<Step>> = BTreeMap::new();
        for (last, far) in last.iter().zip(&found) {
            for last in last.iter().filter(|last| last.upto > 1) {
                let step = ways.there(last, holding);
                let is_cheaper = || far.get(&last.room).is_none_or(|other| price(&step) < price(other));
                if self.asks.fight_by(last).is_some() || is_cheaper() { here.entry(last.room).or_default().push(step) }
            }
        }
        let nth = |k: usize| here.iter().filter_map(|(&room, steps)| Some((room, steps.get(k)?.clone()))).collect();
        found.into_iter().chain((0..here.values().map(Vec::len).max().unwrap_or(0)).map(nth)).collect()
    }

    /// What she holds once she has won this too. Of an amount that nobody has as the most that anybody does: that nobody failed with more says nothing for it.
    fn once_won(&self, holding: &Holding, goal: &Goal) -> Holding {
        let Goal::Hold { what, least, .. } = *goal else { return holding.clone() };
        let much = if what.is_amount() { holding.much((what.byte, 255)).max(level(least.min(self.most(what.byte)))) } else { what.mask };
        holding.with((what.byte, what.mask), much)
    }

    fn most(&self, byte: usize) -> u8 {
        self.asks.most.get(&byte).copied().unwrap_or(0)
    }

    fn fought_for(&self, items: &BTreeSet<Goal>) -> BTreeSet<Goal> {
        items.iter().filter(|item| self.asks.fought_for.contains_key(item)).copied().collect()
    }

    /// The ways to win this, each with what comes after it, as the way on is from there for who has won it and has this left beside.
    fn to_win(&self, known: &mut Known, goal: &Goal, holding: &Holding, left: &Holding, on: impl FnOnce(&mut Known, &BTreeSet<Goal>, Holding) -> Arc<Far>) -> Vec<LastStep> {
        let Goal::Hold { what, least: asked, .. } = *goal else { unreachable!("nothing takes that she stands somewhere") };
        let has = least(holding.much((what.byte, what.mask)));
        if what.is_amount() && has >= asked.max(self.asks.could_take(what.byte).min(self.most(what.byte))) { return Vec::new() }
        let won = self.asks.fought_for.get(goal).cloned().unwrap_or([*goal].into());
        let then = won.iter().fold(left.clone(), |holding, won| self.once_won(&holding, won));
        let on = on(known, &won, then.clone());
        let much = |byte| least(then.much((byte, 255)));
        let hers = Hers { much: &much, ..Hers::default() };
        let price = |step: &&Step| step.price_of_all(&hers);
        // Who has an item may find a way out of where nobody left with it: how long, nobody knows. An amount is fetched only where a way on is known
        let from_anywhere = || on.values().min_by_key(price).cloned().unwrap_or(self.common().into());
        self.asks.ways_to(goal).iter().filter_map(|way| {
            let step = on.get(&way.last.room).cloned().or_else(|| (!what.is_amount()).then(from_anywhere))?;
            // As much as the whole way on from there takes. Whether she still has it there, the price tells.
            let enough = what.is_amount().then(|| asked.max(step.takes(what.byte).min(self.most(what.byte))));
            let last = LastStep { upto: enough.unwrap_or(way.last.upto), uses: way.by_a_step(), then: Some(Then { step, fetched: enough.map(|enough| (what.byte, enough)) }.into()), ..way.last.clone() };
            Some(known.ways.using(last, holding))
        }).collect()
    }

    /// Where to win one of these first. Who has won it and still lacks the rest of these items goes on, or first wins one more that is fought for: only that can bar her way.
    /// Whatever else would help her, she fetches by the prices of then, for all orders of many things would be too many. What she fetched before is used up by it: she has left
    /// what she had.
    fn winning<'a>(&self, known: &mut Known, wanted: impl IntoIterator<Item = &'a Goal>, items: &BTreeSet<Goal>, holding: &Holding, had: &Holding) -> LastSteps {
        wanted.into_iter().flat_map(|goal| self.to_win(known, goal, holding, had, |known, won, then| self.onward(known, &(items - won), then))).collect()
    }

    /// Where to fetch this amount first, and then perhaps those beside it: a fight may use up several.
    fn fetching(&self, known: &mut Known, amount: &Goal, beside: &BTreeSet<Goal>, lacks: &BTreeSet<Goal>, holding: &Holding, had: &Holding) -> Vec<LastStep> {
        self.to_win(known, amount, holding, holding, |known, _, then| {
            let key = (beside.clone(), then);
            if let Some(on) = known.fetching.get(&key) { return on.clone() }
            let then = &key.1;
            let more: LastSteps = beside.iter().flat_map(|next| self.fetching(known, next, &(beside - &[*next].into()), lacks, then, had)).collect();
            let on = self.straight_or_fighting(known, lacks, then, had);
            let on = Arc::new(known.ways.find(&(&on | &more), then));
            known.fetching.insert(key, on.clone());
            on
        })
    }

    /// How who holds this and still lacks these goes on.
    fn onward(&self, known: &mut Known, lacks: &BTreeSet<Goal>, holding: Holding) -> Arc<Far> {
        let key = (lacks.clone(), holding);
        if let Some(on) = known.onward.get(&key) { return on.clone() }
        let on = self.straight_or_fighting(known, lacks, &key.1, &key.1);
        let on = Arc::new(known.ways.find(&on, &key.1));
        known.onward.insert(key, on.clone());
        on
    }

    /// Straight on, or first to win one of these that is fought for.
    fn straight_or_fighting(&self, known: &mut Known, lacks: &BTreeSet<Goal>, holding: &Holding, had: &Holding) -> LastSteps {
        let fights = self.winning(known, &self.fought_for(lacks), lacks, holding, had);
        &fights | &self.last_steps_without(known.ways, lacks, holding)
    }
}

/// What a try toward a goal went for.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Aim {
    pub end: Point,
    /// The room that comes next on her way; None: she has something to do where she stands
    pub next: Option<Point>,
    /// What she was sent to win first. None: straight to the end
    pub first: Option<Win>,
    /// How many tries her way was reckoned to cost
    pub price: u64,
    /// How little was enough in the basket that sent her: how often the most that anybody holds was halved for it (turns.rs)
    pub halvings: u64,
    /// She fills up for the fights on the way (walk.rs), and nothing was reckoned
    pub fills_up: bool,
}

/// What dreams showed goes on being known once somebody has come there another way. Between two rooms on a dream's way where nobody passed in play, it cost what the last step did.
fn passages(world: &World) -> Passages {
    let mut all = Passages::new();
    for (end, dreamt) in ends(world).filter(|(_, dreamt)| dreamt.is_sure()) {
        for (door, price) in doors(world, end, &dreamt, &dreamt.items()).iter().filter_map(|door| Some((door.last.room, door.last.in_dreams?))) {
            let mut passed = |two, price: InDreams| { all.entry(two).and_modify(|cheapest: &mut InDreams| *cheapest = price.min(*cheapest)).or_insert(price); };
            if let Some(&end) = world.rooms.get(&end) { passed((door, end), price) }
            for came in dreamt.from.values().flatten().filter(|came| world.rooms.get(&came.door) == Some(&door)) {
                let through: Vec<u32> = came.through.iter().filter_map(|room| world.rooms.get(room).copied()).collect();
                let unwalked = through.windows(2).map(|two| (two[0], two[1])).filter(|&(from, to)| !world.roads.is_walked(from, to));
                unwalked.for_each(|two| passed(two, InDreams { was_tried: false, ..price }));
            }
        }
    }
    all
}

/// Whether the steps of this number, as often as they were seen, take any supply.
fn uses_up(world: &World, one: &Pushed) -> bool {
    line(one).and_then(|(number, _)| world.costs.get(&(one.room, number))).is_some_and(|costs| costs.is_known() && costs.by_a_step().next().is_some())
}

/// The fights that leave something and may bar the way out of their rooms: whoever comes there after the first who won has them still before her.
fn on_the_way(world: &World) -> Vec<Way> {
    let fights = world.pushed.iter().filter(|one| !one.leaves.is_empty() && uses_up(world, one)).filter_map(|one| fight(world, to_its_end(world, one)?, None));
    fights.filter(|fight| !fight.uses.is_empty()).collect()
}

fn barrier(world: &World, fight: &Way) -> Option<Fight> {
    let Some(Goal::Hold { what, least: end, only_in: Some(room) }) = fight.moves else { return None };
    let costs = world.costs.get(&(room, what))?;
    let open = world.rooms.iter().filter(|(room, _)| !costs.bars(**room)).map(|(_, its)| *its).collect();
    Some(Fight { step: LastStep { uses: fight.by_a_step(), ..fight.last.clone() }, end, open })
}

/// The ways to each goal, by the room it is in. Goals of one room take turns.
pub fn searches(world: &World) -> Vec<(Point, Search)> {
    let passages = passages(world);
    let most: BTreeMap<usize, u8> = world.archive.hoard.0.iter().zip(most_held(world)).filter(|(entry, _)| entry.is_amount()).map(|(entry, most)| (entry.byte, most)).collect();
    let on_the_way = on_the_way(world);
    let mut all_ways = BTreeMap::<(BTreeSet<Win>, Vec<Fight>), Arc<Mutex<Ways>>>::new();
    ends_wanted(world).flat_map(|(end, dreamt)| wanted(world, end).into_iter().map(move |goal| (end, dreamt.clone(), goal))).map(|(end, dreamt, goal)| {
        let (items, amounts) = (items_for(world, end, &dreamt), dreamt.amounts());
        let last = match goal {
            Goal::Stand(_) => doors(world, end, &dreamt, &items),
            Goal::Hold { .. } => fight(world, goal, None).into_iter().map(|fight| Way { took: these_of(dreamt.all(), &items), ..fight }).collect(),
        };
        let takes = items.iter().chain(&amounts).filter_map(Goal::wins).chain(last.iter().chain(&on_the_way).flat_map(Way::uses_up).map(|byte| (byte, 255)));
        let first = worked_backward(world, takes);
        let fights: Vec<Way> = first.values().flatten().chain(&last).filter(|way| way.moves.is_some()).cloned().collect();
        // Those that leave what this end asks for are won for that: who has it has them behind her
        let before: Vec<Way> = on_the_way.iter().filter(|one| fights.iter().all(|fight| fight.last.passage() != one.last.passage())).cloned().collect();
        let amounts: BTreeSet<Goal> = amounts.into_iter().chain(fights.iter().flat_map(|fight| fight.needs(&most))).collect();
        // How much she fetches is reckoned by all of her way: what those on it ask for by themselves matters only if nothing else does.
        let is_asked = |need: &Goal| amounts.iter().any(|amount| amount.wins() == need.wins());
        let amounts = before.iter().flat_map(|fight| fight.needs(&most)).filter(|need| !is_asked(need)).chain(amounts.iter().copied()).collect();
        let used_up = fights.iter().chain(&before).flat_map(Way::uses_up).map(|byte| (byte, 255)).collect::<BTreeSet<Win>>();
        let fought_for = won_at_once(world, &items);
        // Which of the supplies matters for a step in a room, nobody knows: each may.
        let any_supply = if world.rooms.contains_key(&end) { supplies(world) } else { BTreeSet::new() };
        let asks = Asks { things: &(&tell_apart(world, &dreamt) | &any_supply) | &used_up, amounts: dreamt.often().into_keys().filter(|(_, bits)| *bits == 255).map(|(byte, _)| byte).collect(), most: most.clone(), last, first, fights, before, items, fought_for, used: dreamt.used() };
        let ways = all_ways.entry((asks.things.clone(), asks.before.iter().filter_map(|fight| barrier(world, fight)).collect()));
        let ways = ways.or_insert_with_key(|(things, barriers)| Arc::new(Mutex::new(Ways::new(&world.roads, things.clone(), &passages).past(barriers.clone()))));
        (end, Search { asks, amounts, ways: ways.clone() })
    }).collect()
}

#[cfg(test)]
mod tests {
    use proptest::collection::vec;
    use proptest::prelude::*;

    use super::*;
    use crate::lines::Id;
    use crate::turns::{who_goes, Means, Toward};
    use crate::progress::{progress, KnownWay, Progress, Took};
    use crate::place::Place;
    use crate::roads::Roads;
    use crate::archive::{Archive, Entrance};
    use crate::choice::Choice;
    use crate::lend::End;
    use crate::counts::{least, Entry, Tally};
    use crate::fights::{Costs, Taken};
    use crate::dice::Dice;
    use crate::dreams::{Pushed, Dream, Found, Move};
    use crate::keep::Visit;
    use crate::play::Tried;
    use crate::packed::Packed;

    const HIS: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const HERS: Thing = Thing { byte: 1, bits: 2, least: 2 };
    /// Nothing is fought for it, and nobody has won it.
    const FOUND: Thing = Thing { byte: 0, bits: 128, least: 128 };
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

    fn some(least: u8) -> Goal {
        Thing { byte: 2, bits: 255, least }.into()
    }

    fn saver(room: Point, held: Held) -> Save {
        Save::there(Place::Scroll { room, cell: [0, 0], pushed: None }, held)
    }

    /// His kill is won in HIS_ROOM, hers in HER_ROOM; roads lead there and to the statues from START, where the saves stand, by number from 1.
    fn world(saves: &[[u8; 3]]) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Proven), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.tally = Tally::new(vec![0; 10], &[]);
        world.tally.see(&[255, 255, 255, 0, 0, 0, 0, 0, 0, 0]);
        world.pushed = vec![Pushed { room: HIS_ROOM, number: crate::dreams::Move::down(9), leaves: vec![(0, 1, 1)], signs: Vec::new(), at: None }, Pushed { room: HER_ROOM, number: crate::dreams::Move::down(9), leaves: vec![(1, 2, 2)], signs: Vec::new(), at: None }];
        world.rooms = FxHashMap::from_iter([(START, 0), (STATUES, 1), (HIS_ROOM, 2), (HER_ROOM, 3)]);
        world.roads.things = all();
        world.roads.tried(0, &nothing());
        [1, 2, 3].into_iter().for_each(|to| world.roads.came(0, &nothing(), To::Room(to)));
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: START, cell: [id as i64, 0], pushed: None };
            world.archive.offer(Id(id), Save { ground: Id(id), ..Save::there(place, world.archive.hoard.held(memory)) });
        }
        world
    }

    /// What it costs to come BEHIND from the statues, by these dreams: who wins something has that before her too
    const TO_COME: u64 = 1400;

    #[test]
    fn a_dream_that_was_lent_another_whereabouts_came_nowhere() {
        let mut world = world(&[[0; 3]]);
        dream(&mut world, &[Thing { byte: 2, bits: 255, least: 9 }], 3);
        assert_eq!(who_goes(&world.for_who_goes()).len(), 1);
        [1, 2].iter().for_each(|&made| world.evidence.add(2, &[], vec![(START, Some(9)), (STATUES, Some(4)), (BEHIND, Some(5))], made));
        assert_eq!((ends(&world).count(), who_goes(&world.for_who_goes()).len()), (0, 0));
        dream(&mut world, &[HIS], 3);
        assert_eq!(ends_wanted(&world).count(), 1);
        assert_eq!(world.dreams.iter().filter(|dream| world.came_to(BEHIND, dream).is_some()).count(), 3);
    }

    #[test]
    fn a_room_dreamt_of_is_no_goal_while_nobody_can_win_what_the_dreams_won_on_the_way() {
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 0)]);
        let goals = |world: &World| ends_wanted(world).map(|(end, _)| end).collect::<Vec<_>>();
        assert_eq!(goals(&world), [BEHIND], "nobody has won it, but the number is known to win it");
        let won = world.pushed.pop().unwrap();
        assert!(goals(&world).is_empty(), "that was luck");
        world.dreams[0].ends[0].took = vec![HIS];
        assert_eq!(goals(&world), [BEHIND], "one shows a way, whatever the others took");
        world.dreams.iter_mut().for_each(|dream| dream.ends[0].took = vec![HIS, Thing { byte: 3, bits: 4, least: 4 }]);
        assert!(goals(&world).is_empty(), "what a number in another room wins doesn't help here");
        world.pushed.push(Pushed { leaves: vec![(0, 1, 1)], ..won });
        assert_eq!(goals(&world), [BEHIND], "the number came to be known again, and a win may leave more than is known of it");
        world.pushed.pop();
        world.tally.see(&[0, 0, 0, 4, 0, 0, 0, 0, 0, 0]);
        assert_eq!(goals(&world), [BEHIND], "somebody held it");
    }

    #[test]
    fn who_gave_a_thing_where_dreams_took_it_goes_on_and_who_gave_it_elsewhere_goes_for_it_again() {
        let mut world = world(&[[1, 2, 0], [0, 2, 0], [128, 2, 0], [128, 2, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.roads.things = BTreeSet::from([(HIS.byte, HIS.bits), (HERS.byte, HERS.bits)]);
        let without = Holding::new([((HIS.byte, HIS.bits), 0), ((HERS.byte, HERS.bits), HERS.bits)]);
        (0..1000).for_each(|_| world.roads.tried(0, &without));
        assert_eq!(ids(goers_alone(&world)), [vec![1], vec![2, 3, 4]]);
        for ((_, save), room) in world.archive.all_mut().skip(2).zip([STATUES, HER_ROOM]) {
            save.gave = [((HIS.byte, HIS.bits), room)].into();
        }
        let [on, first] = goers_alone(&world);
        assert_eq!(on[&3], on[&1], "the way is no dearer to who has made its first step");
        assert_eq!(ids([on, first]), [vec![1, 3], vec![2, 4]]);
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
            (0..30).for_each(|k| { world.tried(Tried { began: held.clone(), held: held.clone(), most: held.clone(), came: vec![STATUES], landed: [(5, 1), (6, 1 + k % 2)].map(|(number, made)| (number, (0..7).map(|its| if its == number { made } else { 0 }).collect())).into(), ..Tried::default() }); });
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
            prop_assert!(who_goes(&world).iter().all(|toward| toward.search.asks.fights.iter().flat_map(|fight| fight.needs(&toward.search.asks.most)).all(|need| need.least() <= most)));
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
            let small = Small { saves: small.saves.iter().flat_map(|&save| [save, further(&small, save, step)]).collect(), ..small };
            let prices = prices_alone(&small.world());
            prop_assert!(prices.chunks(2).all(|two| two[0].is_none() || two[1].is_some() && two[1] <= two[0]), "{:?}", prices);
        }

        #[test]
        fn who_lacks_an_item_less_is_never_dearer(small in small()) {
            let small = Small {
                unfought: small.unfought.or(Some([1, 2])),
                saves: small.saves.iter().flat_map(|&([his, _, much, won, ..], room)| [0, 2].map(|hers| ([his, hers, much, won, 0, 0], room))).collect(),
                ..small
            };
            let prices = prices_alone(&small.world());
            prop_assert!(prices.chunks(2).all(|two| two[0].is_none() || two[1].is_some() && two[1] <= two[0]), "{:?}", prices);
        }

        #[test]
        fn who_holds_more_of_a_supply_is_never_dearer(small in small(), more in 1..60u8) {
            let small = Small { saves: small.saves.iter().flat_map(|&(memory, room)| { let mut fuller = memory; fuller[2] += more; [(memory, room), (fuller, room)] }).collect(), ..small };
            let prices = prices_alone(&small.world());
            prop_assert!(prices.chunks(2).all(|two| two[0].is_none() || two[1].is_some() && two[1] <= two[0]), "{:?}", prices);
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
            let mut going_before = who_goes(&world.for_who_goes());
            for (id, save) in newcomers {
                world.archive.offer(id, save.clone());
                going_before.iter_mut().for_each(|toward| join(toward, &world, id));
                let stands = |going: &[Toward]| going.iter().map(|toward| toward.stand_of(&world, id)).collect::<Vec<_>>();
                prop_assert_eq!(stands(&going_before), stands(&who_goes(&world.for_who_goes())));
            }
        }
    }

    /// Vain tries of who holds as much count against her, though they don't against who holds less.
    #[test]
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
        (0..100).for_each(|_| { world.tried(Tried { began: vec![0; 6], held: vec![0; 6], most: vec![0; 6], came: vec![START], ..Tried::default() }); });
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let prices = goers(&world); // not each alone: 40 has to be held by somebody
        let [enough, one_too_few]: [u64; 2] = [1, 2].map(|id| prices.iter().filter_map(|prices| prices.get(&id)).min().copied().unwrap());
        assert!(one_too_few <= 2 * enough, "{enough} and {one_too_few}");
    }

    #[test]
    fn who_still_lacks_another_item_is_no_cheaper() {
        for ways_out in [vec![2, 3], vec![3]] {
            let mut world = world(&[[0; 3], [1, 0, 0]]);
            dream(&mut world, &[HIS, HERS], 3);
            [(2, To::Won(0, 1)), (3, To::Won(1, 2))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
            ways_out.iter().for_each(|&from| world.roads.came(from, &nothing(), To::Room(0)));
            (0..100).for_each(|_| { world.tried(Tried { began: vec![0; 4], held: vec![0; 4], most: vec![0; 4], came: vec![HER_ROOM], ..Tried::default() }); });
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

    /// Nine steps were made of what was tried with much, each took 20; nobody who had none of it made any. No dream took it: only play saw that it is used up.
    fn world_with_a_boss(saves: &[([u8; 3], Point, u8, u8)]) -> World {
        let mut world = world_with_a_fight(saves);
        world.pushed[2].at = Some(10);
        world.roads.things.remove(&(2, 255));
        let pushed = std::mem::take(&mut world.pushed);
        world.judged(world.evidence.clone(), None);
        world.pushed = pushed;
        world.roads.came(1, &nothing(), To::Room(0));
        world.roads.came(0, &nothing(), To::Won(2, 255));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 220, 0, 0], [0, 0, 0, 200, 0, 1]));
        (0..500).for_each(|_| fought(&mut world, [0; 6], [0; 6]));
        world
    }

    #[test]
    fn who_does_not_last_for_the_steps_left_fetches_more_first_if_that_is_cheaper_and_else_goes_on() {
        let sent_for = |vain_tries_to_fetch: usize| {
            let mut world = world_with_a_boss(&[([0, 0, 60], STATUES, 0, 0), ([0, 0, 250], STATUES, 0, 0), ([0, 0, 60], STATUES, 0, 8)]);
            (0..vain_tries_to_fetch).for_each(|_| world.roads.tried(0, &nothing()));
            let going = who_goes(&world.for_who_goes());
            [1, 2, 3].map(|id| going[0].stand_of(&world, Id(id)).unwrap().1.1)
        };
        let [more, fight] = [Some((2, 255)), Some((3, 4))];
        assert_eq!(sent_for(0), [more, fight, fight], "of ten steps 60 lasts for three, 250 for all; and 60 for the two that are left");
        assert_eq!(sent_for(9000), [fight; 3]);
    }

    /// The way from the start to the statues was barred by a number of eight steps that take two each; at the statues nine take three each. Shots are cheap at the start.
    fn world_with_a_barrier(saves: &[([u8; 3], Point, u8)]) -> World {
        world_with_a_barrier_and_shots(0, saves)
    }

    fn world_with_a_barrier_and_shots(shots: u32, saves: &[([u8; 3], Point, u8)]) -> World {
        let mut world = world_with_a_fight(&saves.iter().map(|&(memory, room, _)| (memory, room, 0, 0)).collect::<Vec<_>>());
        world.roads.came(1, &nothing(), To::Room(0));
        (0..9).for_each(|_| world.roads.came(shots, &nothing(), To::Won(2, 255)));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 30, 0, 0], [0, 0, 0, 27, 0, 1]));
        (0..500).for_each(|_| fought(&mut world, [0; 6], [0; 6]));
        let barrier = Entry { byte: 5, mask: 255, kind: Kind::Up };
        let taken = Taken { gone: 16, steps: 8, ..Taken::default() };
        world.costs.insert((START, barrier), Costs { supplies: [(2, taken)].into(), made_by: vec![0; 40].into(), ..Costs::default() });
        world.pushed.push(Pushed { room: START, number: Move { byte: 5, rises: true }, leaves: vec![(6, 1, 1)], signs: Vec::new(), at: Some(8) });
        assert_eq!(to_tell(&world, &world.archive.hoard).iter().filter(|entry| **entry == barrier).count(), 1, "though its room is long passed");
        let held = world.archive.saves().zip(saves).map(|((_, save), (.., made))| [&save.visit.held[..], &[*made]].concat().into()).collect();
        world.archive.rehoard(Hoard([&world.archive.hoard.0[..], &[barrier]].concat()), held);
        world
    }

    /// As in the last hall of Metroid: with 33 of the 100 that five barriers and the boss take together she counted as ready.
    #[test]
    fn who_has_not_enough_for_all_that_is_on_her_way_fetches_as_much_as_it_takes_and_who_has_the_first_of_it_behind_her_goes_on() {
        let world = world_with_a_barrier(&[([0, 0, 42], START, 0), ([0, 0, 43], START, 0), ([0, 0, 42], START, 8), ([0, 0, 34], START, 4), ([0, 0, 35], START, 4), ([0, 0, 200], HER_ROOM, 0)]);
        let going = who_goes(&world.for_who_goes());
        let [fetch, fight] = [Some((2, 255)), Some((3, 4))];
        assert_eq!([1, 2, 3, 4, 5].map(|id| going[0].stand_of(&world, Id(id)).unwrap().1.1), [fetch, fight, fight, fetch, fight], "8 x 2 and 9 x 3 are 43");
        let price = |id| going[0].stand_of(&world, Id(id)).unwrap().1.0;
        assert_eq!(price(1), price(2) + 1, "one more is but a try");
    }

    #[test]
    fn who_holds_more_or_is_further_through_a_barrier_is_never_dearer() {
        let of = |much, made| ([0, 0, much], START, made);
        let saves: Vec<_> = (0..=60).step_by(2).flat_map(|much| [0, 4, 8].map(|made| of(much, made))).collect();
        let world = world_with_a_barrier(&saves);
        let going = who_goes(&world.for_who_goes());
        let prices: Vec<u64> = (1..=saves.len() as u64).map(|id| going[0].stand_of(&world, Id(id)).unwrap().1.0).collect();
        assert!(prices.chunks(3).all(|made| made.is_sorted_by(|less, more| less >= more)), "{prices:?}");
        assert!(prices.chunks(3).collect::<Vec<_>>().windows(2).all(|two| two[0].iter().zip(two[1]).all(|(less, more)| less >= more)), "{prices:?}");
    }

    #[test]
    fn a_number_that_tries_walk_past_bars_nobody() {
        let mut world = world_with_a_barrier(&[([0, 0, 42], START, 0), ([0, 0, 42], START, 8)]);
        let number = Entry { byte: 5, mask: 255, kind: Kind::Up };
        let k = world.archive.hoard.0.iter().position(|its| *its == number).unwrap();
        let prices = |world: &World| { let going = who_goes(&world.for_who_goes()); [1, 2].map(|id| going[0].stand_of(world, Id(id)).unwrap().1.0) };
        let walks = |began: u8, landed: u8, world: &mut World| for _ in 0..30 {
            let [held, landed] = [began, landed].map(|number| {
                let mut held = world.archive.find(Id(1)).unwrap().visit.held.to_vec();
                held[k] = number;
                held
            });
            world.tried(Tried { began: held.clone(), most: held.clone(), held, came: vec![START, STATUES], landed: [(k, landed)].into(), ..Tried::default() });
        };
        walks(8, 8, &mut world);
        walks(7, 8, &mut world); // nothing shows that she won it
        let [before, behind] = prices(&world);
        assert!(before > behind, "all had won it by the time they came there");
        (0..3).for_each(|_| walks(0, 0, &mut world));
        let [before, behind] = prices(&world);
        assert_eq!(before, behind);
    }

    /// The barrier takes 16 and the fight 27, and shots lie only between them.
    #[test]
    fn who_has_enough_only_until_the_barrier_took_its_part_fetches_behind_it() {
        let saves: Vec<_> = (0..=70).map(|much| ([0, 0, much], START, 0)).chain([([0, 0, 200], HER_ROOM, 0)]).collect();
        let mut world = world_with_a_barrier_and_shots(1, &saves);
        (0..500).for_each(|_| world.roads.ended(crate::roads::Stand { room: 1, before: None }, &nothing(), &[To::Won(2, 255)]));
        let going = who_goes(&world.for_who_goes());
        let [prices, first]: [Vec<_>; 2] = [0, 1].map(|which| (1..=71).map(|id| going[0].stand_of(&world, Id(id)).unwrap().1).map(|one| if which == 0 { (one.0, None) } else { (0, one.1) }).collect());
        assert!(prices.is_sorted_by(|less, more| less >= more), "{prices:?}");
        assert!([27, 32, 40].iter().all(|&much| first[much].1 == Some((2, 255))) && first[43].1 == Some((3, 4)), "{first:?}");
    }

    #[test]
    fn what_only_a_barrier_uses_up_is_fetched_for_it() {
        let mut world = world_with_a_barrier(&[([0, 0, 0], START, 0), ([0, 0, 200], HER_ROOM, 0)]);
        world.costs.retain(|(room, _), _| *room == START);
        (0..500).for_each(|_| world.roads.ended(crate::roads::Stand { room: 0, before: None }, &nothing(), &[To::Watched(Entry { byte: 5, mask: 255, kind: Kind::Up })]));
        assert_eq!(who_goes(&world.for_who_goes())[0].stand_of(&world, Id(1)).unwrap().1.1, Some((2, 255)));
    }

    #[test]
    fn people_are_told_what_a_fight_uses_up_though_nobody_holds_as_much() {
        let world = world_with_a_boss(&[([0, 0, 60], STATUES, 0, 0)]);
        let told = told(&world).remove(0);
        let uses = told.needs.iter().filter(|need| need.goal.is_amount()).max_by_key(|need| need.goal.least()).unwrap();
        assert_eq!((uses.goal, uses.held_by), (some(200), 0));
    }

    #[test]
    fn her_way_leads_to_what_she_was_sent_to_fetch_not_to_the_fight() {
        let mut world = world_with_a_boss(&[([0, 0, 1], START, 0, 0), ([0, 0, 250], HIS_ROOM, 0, 0)]);
        let things = std::mem::take(&mut world.roads).things;
        world.roads.things = things;
        [(0, To::Room(1)), (0, To::Room(3)), (3, To::Room(0)), (3, To::Won(2, 255))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 220, 0, 0], [0, 0, 0, 200, 0, 1]));
        (0..500).for_each(|_| fought(&mut world, [0; 6], [0; 6]));
        let (id, aim) = who_goes(&world.for_who_goes())[0].pick(&world, &mut Dice::new(&[1])).unwrap();
        assert_eq!((id, aim.first, aim.next), (Id(1), Some((2, 255)), Some(HER_ROOM)));
    }

    #[test]
    fn a_fight_fifty_rooms_from_where_dreams_came_from_is_told_of_all_the_same() {
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 0), ([0; 3], STATUES, 0, 6)]);
        let door = [51, 0];
        world.rooms.insert(door, 9);
        world.roads.came(1, &nothing(), To::Room(9));
        world.tally.see(&[0, 0, 0, 4, 0, 0, 0, 0, 0, 0]); // or no dream could be lent it
        world.dreams = vec![came(door, BEHIND, &[Thing { byte: 3, bits: 4, least: 4 }]); 3];
        let number = Entry { byte: 4, mask: 255, kind: Kind::Up };
        assert!(to_tell(&world, &world.archive.hoard).contains(&number));
        let [_, fighting] = goers(&world);
        assert!(fighting[&2] < fighting[&1], "six of nine steps are behind her: {fighting:?}");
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

    /// As when somebody came to where a kill leads, and it is no longer told of.
    #[test]
    fn what_is_told_of_may_change_while_ways_are_found() {
        let mut world = world_of(&[([0; 3], START), ([0; 3], START)]);
        [(2, To::Won(0, 1)), (2, To::Room(0)), (3, To::Won(1, 2))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
        let mut toward = who_goes(&world.for_who_goes()).remove(0);
        let one = world.archive.find(Id(1)).unwrap().clone();
        let visit = Visit { held: world.archive.hoard.held(&[1, 0, 0]).into(), length: 1 };
        world.archive.offer(Id(3), Save { place: Place::Scroll { room: HIS_ROOM, cell: [3, 0], pushed: None }, visit, ..one });
        toward.join(&world, &[Id(3)], false);
        let held = world.archive.saves().map(|(_, save)| save.visit.held[1..].into()).collect();
        world.archive.rehoard(Hoard(world.archive.hoard.0[1..].to_vec()), held);
        (0..3).for_each(|_| toward.join(&world, &[], true));
        assert!(toward.stand_of(&world, Id(3)).is_some());
    }

    #[test]
    fn a_fight_is_told_by_what_it_alone_leaves() {
        let mut world = world_with_a_fight(&[]);
        let other = |leaves| Pushed { room: STATUES, number: Move::down(5), leaves, signs: Vec::new(), at: Some(3) };
        let won = Thing { byte: 3, bits: 4, least: 4 };
        dream(&mut world, &[won, HIS], 9);
        assert_eq!(takes(&world), [HIS, won].map(win));
        world.pushed[2].leaves.push((0, 1, 1));
        world.pushed.push(other(vec![(0, 1, 1)]));
        assert_eq!(takes(&world), [win(won)], "his came with it");
        world.pushed[3].leaves.push((3, 4, 4));
        assert_eq!(takes(&world), [HIS, won].map(win), "either may have left it");
        assert_eq!(to_tell(&world, &Hoard::default()).iter().filter(|entry| entry.is_number()).map(|entry| entry.byte).collect::<Vec<_>>(), [4, 5], "so both are told");
    }

    #[test]
    fn who_cannot_last_fights_on_where_nobody_knows_how_to_get_more() {
        let mut world = world_with_a_fight(&[([0, 0, 2], STATUES, 0, 0), ([0, 0, 40], HER_ROOM, 0, 0)]);
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        assert_eq!(ids(goers(&world)), [vec![], vec![1]]);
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
        assert_eq!(fights(&world, (3, 4)).iter().map(|fight| fight.last.upto).collect::<Vec<_>>(), [8]);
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
    fn a_number_of_one_room_is_lacked_whole_elsewhere() {
        let hoard = Hoard([(2, 255, Kind::Proven), (3, 255, Kind::Down), (0, 128, Kind::Item)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec());
        let hold = |k: usize, least, only_in| Goal::Hold { what: hoard.0[k], least, only_in };
        let goals = [Goal::Stand(START), Goal::Stand(STATUES), hold(0, 5, None), hold(1, 255, Some(START)), hold(1, 255, Some(STATUES)), hold(2, 1, None)];
        let lacks = |memory: [u8; 4]| goals.map(|goal| goal.lacks(&hoard, &saver(START, hoard.held(&memory))));
        assert_eq!([lacks([0, 0, 3, 7]), lacks([128, 0, 9, 0])], [[0, 1, 2, 7, 255, 1], [0, 1, 0, 0, 255, 0]]);
    }

    #[test]
    fn a_number_read_from_its_other_end_tells_of_no_bits() {
        let hoard = Hoard(vec![Entry { byte: 3, mask: 255, kind: Kind::Down }, Entry { byte: 3, mask: 1, kind: Kind::Item }]);
        let (held, thing) = (hoard.held(&[0; 4]), Thing { byte: 3, bits: 4, least: 4 });
        assert_eq!((hoard.of_byte(&held, 3), tells(&hoard, &thing)), (0, false));
        assert_eq!(holding(&BTreeSet::from([(3, 1), (3, 4)]), &hoard, &held), Holding::new([((3, 1), 0)]));
    }

    #[test]
    fn many_fights_are_put_in_order_in_no_time() {
        let mut world = world_with_a_fight(&[]);
        world.pushed = (10..22).map(|byte| Pushed { leaves: vec![(byte, 1, 1)], ..world.pushed[2].clone() }).collect();
        let things: BTreeSet<Goal> = (10..22).map(|byte| Thing { byte, bits: 1, least: 1 }.into()).collect();
        let supplies: [Win; 2] = [(2, 255), (3, 255)];
        let mut first = worked_backward(&world, things.iter().filter_map(Goal::wins));
        first.values_mut().flatten().zip(1..).for_each(|(fight, k)| fight.uses = [(2, 40.0), (3, 5.0 + f64::from(k))].into()); // all need the most of the one, and each another amount of the other
        let fights: Vec<Way> = first.values().flatten().cloned().collect();
        supplies.into_iter().for_each(|(byte, bits)| { first.insert((byte, bits), vec![LastStep::to(1, Some(To::Won(byte, bits))).into()]); });
        let most = BTreeMap::from([(2, 200), (3, 200)]);
        let amounts = fights.iter().flat_map(|fight| fight.needs(&most)).collect();
        let asks = Asks { last: vec![LastStep::to(1, None).into()], first, fights, fought_for: won_at_once(&world, &things), most, ..Asks::default() };
        let ways = Arc::new(Mutex::new(Ways::new(&world.roads, supplies.into(), &Passages::new())));
        let search = Search { asks, amounts, ways };
        let [_, items, amounts] = search.on_or_first(&mut search.ways.lock().unwrap(), &nothing(), &things);
        assert_eq!(items.len() + amounts.len(), 25, "twelve fights, what all need of the one supply and what each needs of the other: 12! orders would take days");
    }

    #[test]
    fn many_supplies_of_one_fight_are_put_in_order_in_no_time() {
        let world = world_with_a_fight(&[]);
        let supplies: BTreeSet<Win> = (20..32).map(|byte| (byte, 255)).collect();
        let fight = Way { moves: Some(some(1)), uses: supplies.iter().map(|&(byte, _)| (byte, 40.0)).collect(), ..LastStep { upto: 9, ..LastStep::to(1, Some(To::Room(2))) }.into() };
        let first = supplies.iter().map(|&(byte, bits)| ((byte, bits), vec![LastStep::to(1, Some(To::Won(byte, bits))).into()])).collect();
        let most = supplies.iter().map(|&(byte, _)| (byte, 200)).collect();
        let amounts = fight.needs(&most).collect();
        let asks = Asks { last: vec![fight.clone()], first, fights: vec![fight], most, ..Asks::default() };
        let search = Search { asks, amounts, ways: Arc::new(Mutex::new(Ways::new(&world.roads, supplies, &Passages::new()))) };
        let [.., amounts] = search.on_or_first(&mut search.ways.lock().unwrap(), &nothing(), &BTreeSet::new());
        assert_eq!(amounts.len(), 12);
    }

    #[test]
    fn her_basket_is_the_same_whether_a_fights_use_is_known_or_not() {
        let hoard = Hoard(vec![Entry { byte: 2, mask: 255, kind: Kind::Proven }]);
        let of = |uses: &[(usize, f64)], has: u8| {
            let fight = Way { uses: uses.iter().copied().collect(), ..LastStep::to(1, None).into() };
            Means::of(&Asks { fights: vec![fight], most: [(2, 40)].into(), ..Asks::default() }, &hoard, &saver(START, vec![has])).halvings
        };
        let who_was_made_since_has = 200;
        let all = [who_was_made_since_has, 40, 39, 32, 31, 20, 1, 0];
        assert_eq!(all.map(|has| of(&[(2, 40.0)], has)), [0, 0, 0, 0, 1, 1, 5, 6]);
        assert_eq!(all.map(|has| of(&[], has)), [0, 0, 0, 0, 1, 1, 5, 6]);
    }

    /// Where she stands one in five tries wins a unit. Next door each does, but the way there takes twelve.
    #[test]
    fn who_lacks_few_fetches_them_where_she_stands() {
        let refill = To::Won(2, 255);
        let holds = |has: u8| Holding::new([((2, 255), level(has))]);
        let mut roads = crate::roads::Roads::default();
        (0..500).for_each(|k| { roads.tried(0, &holds(31)); if k % 5 == 0 { roads.came(0, &holds(31), refill) } });
        (0..600).for_each(|k| { roads.tried(0, &holds(31)); if k % 12 == 0 { roads.came(0, &holds(31), To::Room(2)) } });
        (0..500).for_each(|k| { roads.tried(2, &holds(31)); roads.came(2, &holds(31), refill); if k % 5 == 0 { roads.came(2, &holds(31), To::Room(0)) } });
        let mut ways = Ways::new(&roads, [(2, 255)].into(), &Passages::new());
        let fetched: LastSteps = [0, 2].map(|room| LastStep { upto: 40, ..LastStep::to(room, Some(refill)) }).into();
        let all = Search::default().ways_to_make(&mut ways, &[fetched], &holds(32));
        let where_to = |has: u8| {
            let price = |step: &Step| step.price(step.last.lacks(&|_| has), &Hers { much: &|_| has, ..Hers::default() });
            all.iter().filter_map(|far| far.get(&0)).min_by_key(|step| price(step)).unwrap().last.room
        };
        assert_eq!([39, 38, 36, 32].map(where_to), [0, 0, 2, 2]);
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
        let asks = who_goes(&world.for_who_goes()).remove(0).search.asks.clone();
        let far = Far::from_iter([(1, Step { last: LastStep { upto: 9, ..asks.first[&(3, 4)][0].last.clone() }.into(), ..5.into() })]);
        let memory = [1, 2, 2, 0, 3];
        let told = |hoard: &Hoard| {
            let saver = saver(STATUES, hoard.held(&memory));
            (Means::of(&asks, hoard, &saver), asks.begins(&far, 1, hoard, &saver, &Hers { much: &|byte| hoard.of_byte(&saver.visit.held, byte), ..Hers::default() }).map(|(_, lacks)| lacks))
        };
        let Hoard(entries) = world.archive.hoard.clone();
        let before = told(&Hoard(entries.clone()));
        assert_eq!((least(before.0.holding.much((2, 255))), before.1), (2, Some(6)));
        assert_eq!(told(&Hoard(entries.into_iter().rev().collect())), before);
        assert_eq!(told(&Hoard::default()).1, Some(9), "a list that tells of nothing");
    }

    #[test]
    fn where_it_was_not_won_nobody_could_come_and_that_tells_nothing_of_the_way_on() {
        let mut world = world_with_a_fight(&[]);
        (world.frames, world.tries) = (10_000, 100);
        let asked = |marks: Vec<(usize, u8, u8)>| Dream { room: STATUES, tries: Some(30), found: vec![Found { number: Move { byte: 4, rises: true }, marks, wins: 1, tries: 1, at: Some(9) }], ..Dream::default() };
        let price = |world: &World| doors_behind(world)[0].1;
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
        assert_eq!([2, 6, 200].map(|least| search.once_won(&nothing(), &some(least)).much((2, 255))), [2, 3, 3]);
    }

    fn all_took(things: &[Thing]) -> Dreamt {
        each_took(vec![things.to_vec(); NO_LUCK])
    }

    fn each_took(all: Vec<Vec<Thing>>) -> Dreamt {
        let came = |took| Came { took, through: vec![STATUES], door: STATUES };
        Dreamt { from: [(STATUES, all.into_iter().map(came).collect())].into() }
    }

    /// With its first try.
    fn came(from: Point, end: Point, took: &[Thing]) -> Dream {
        Dream { room: from, ends: vec![End { room: end, took: took.to_vec(), at: 1, through: vec![from] }], ..Dream::default() }
    }

    fn told(world: &World) -> Vec<Progress> {
        progress(world, &who_goes(&world.for_who_goes()))
    }

    #[test]
    fn people_are_told_what_each_way_takes_how_many_hold_it_and_who_is_foremost_and_fullest() {
        let mut world = world(&[[1, 0, 1], [1, 0, 1], [0, 2, 4], [0, 0, 0]]);
        dream(&mut world, &[HIS, HERS, Thing { byte: 2, bits: 255, least: 4 }], 3);
        dream(&mut world, &[HIS], 1);
        (0..9).for_each(|_| { world.roads.tried(0, &nothing()); world.roads.came(0, &nothing(), To::Room(3)); });
        let told = told(&world).remove(0);
        let [his, hers] = [HIS, HERS].map(Goal::from);
        assert_eq!((told.goal, told.going + told.lost), (Goal::Stand(BEHIND), 4));
        let took = [(vec![his], 1, 2), (vec![his, hers], 3, 0)].map(|(items, dreams, held_by)| Took { items: items.into_iter().collect(), dreams, held_by });
        assert_eq!(told.ways, [KnownWay { room: STATUES, moves: None, took: took.to_vec() }]);
        assert_eq!(told.needs.iter().map(|need| (need.goal, need.held_by)).collect::<BTreeSet<_>>(), [(his, 2), (hers, 1), (some(4), 1)].into());
        let won_in = |goal| told.needs.iter().find(|need| need.goal == goal).unwrap().ways.iter().map(|way| way.room).collect::<Vec<_>>();
        assert_eq!([his, hers, some(4)].map(won_in), [vec![HIS_ROOM], vec![HER_ROOM], vec![]]);
        let [foremost, fullest] = [told.foremost, told.fullest].map(Option::unwrap);
        assert_eq!([(foremost.id, foremost.room, foremost.lacks), (fullest.id, fullest.room, fullest.lacks)], [(Id(1), START, [hers].into()), (Id(3), START, [his].into())]);
        assert!(foremost.price < fullest.price);
    }

    #[test]
    fn who_gave_a_thing_where_dreams_took_it_is_told_to_have_it() {
        let mut world = world(&[[0, 2, 0], [0, 2, 0], [1, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        let held_by = |world: &World| told(world).remove(0).ways[0].took[0].held_by;
        assert_eq!(held_by(&world), 0);
        world.archive.all_mut().zip([STATUES, HER_ROOM]).for_each(|((_, save), room)| save.gave = [((HIS.byte, HIS.bits), room)].into());
        assert_eq!(held_by(&world), 1);
        assert_eq!(told(&world).remove(0).needs.iter().map(|need| need.held_by).collect::<Vec<_>>(), [2, 2]);
    }

    #[test]
    fn people_are_told_which_number_is_moved_on_for_a_need_and_as_a_goal_of_its_own() {
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 2), ([0; 3], STATUES, 0, 0)]);
        let number = Goal::Hold { what: Entry { byte: 4, mask: 255, kind: Kind::Up }, least: 9, only_in: Some(STATUES) };
        let told_now = told(&world).remove(0);
        assert_eq!(told_now.goal, Goal::Stand(BEHIND));
        assert_eq!(told_now.needs.iter().map(|need| need.ways[0].moves).collect::<Vec<_>>(), [Some(number)]);
        world.dreams.clear();
        assert_eq!(told(&world).iter().map(|told| (told.goal, told.foremost.as_ref().unwrap().id)).collect::<Vec<_>>(), [(number, Id(1))]);
    }

    #[test]
    fn a_try_tells_which_new_room_thing_or_step_of_a_number_it_won() {
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 2)]);
        world.roads.things.remove(&(0, 128));
        let (his, step) = (Goal::from(HIS), Goal::Hold { what: Entry { byte: 4, mask: 255, kind: Kind::Up }, least: 5, only_in: Some(STATUES) });
        let mut won = |began: [u8; 6], most: [u8; 6], landed: [u8; 6], came: Vec<Point>| {
            world.tried(Tried { began: began.to_vec(), held: began.to_vec(), most: most.to_vec(), landed: [(5, landed.to_vec())].into(), came, ..Tried::default() })
        };
        let two = [0, 0, 0, 0, 0, 2];
        assert_eq!(won(two, two, two, vec![STATUES, START]), []);
        assert_eq!(won(two, [0, 128, 0, 0, 0, 2], two, vec![STATUES]), [], "no dream took it");
        let five = [1, 0, 0, 0, 0, 5];
        assert_eq!(won(two, five, five, vec![STATUES, BEHIND]), [Goal::Stand(BEHIND), his, step]);
        assert_eq!(won(five, five, two, vec![STATUES, BEHIND]), [], "she had it, and the room is new no more");
        assert_eq!(won(two, [0, 0, 0, 0, 4, 5], [0; 6], vec![STATUES]), [Goal::from(Thing { byte: 3, bits: 4, least: 4 }), Goal::Hold { what: Entry { byte: 4, mask: 255, kind: Kind::Up }, least: 9, only_in: Some(STATUES) }], "who has won came to the end, seen or not");
        assert_eq!(won([0, 0, 0, 0, 0, 9], [0, 0, 0, 0, 4, 9], [0; 6], vec![STATUES]), [Goal::from(Thing { byte: 3, bits: 4, least: 4 })], "it was at its end before");
    }

    fn win(thing: Thing) -> Win {
        (thing.byte, thing.bits)
    }

    /// What dreams took to the one end
    fn takes(world: &World) -> Vec<Win> {
        ends_wanted(world).flat_map(|(_, dreamt)| dreamt.often().into_keys()).collect()
    }

    fn behind(world: &World) -> Dreamt {
        ends_of(world).remove(&BEHIND).expect("dreams came there")
    }

    /// The rooms of its doors, and what the last step cost in dreams
    fn doors_behind(world: &World) -> Vec<(u32, Option<u64>)> {
        doors(world, BEHIND, &behind(world), &BTreeSet::new()).iter().map(|door| (door.last.room, door.last.in_dreams.map(|dreams| dreams.tries))).collect()
    }

    /// Each with the price of her way: who goes on to the end as she is, and who first wins something.
    fn goers(world: &World) -> [BTreeMap<u64, u64>; 2] {
        let world = world.for_who_goes();
        let mut goers = [BTreeMap::new(), BTreeMap::new()];
        for toward in who_goes(&world) {
            for (id, means) in toward.each() {
                let (search, save) = (&toward.search, world.archive.find(id).unwrap());
                let ways = &mut *search.ways.lock().unwrap();
                let [on, items, amounts] = search.on_or_first(ways, &means.holding, &means.lacks);
                let prices = [vec![on], vec![items, amounts]].map(|last| {
                    search.asks.cheapest(&search.ways_to_make(ways, &last, &means.holding), &world, save).map(|(price, _)| price)
                });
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
        let doors = [(0, 7), (1, 5)].map(|(room, price)| LastStep { in_dreams: Some(InDreams { tries: price, was_tried: false }), ..LastStep::to(room, None) }.into()).into();
        let first = worked_backward(&world, [(0, 1), (1, 2), (2, 255)]);
        let search = Search { asks: Asks { last: doors, first, most: BTreeMap::from([(2, 255)]), ..Asks::default() }, ..Search::default() };
        let mut ways = Ways::new(&world.roads, BTreeSet::new(), &Passages::new());
        let mut steps = |lacks: &[Goal]| search.winning(&mut Known::by(&mut ways), lacks, &BTreeSet::new(), &nothing(), &nothing()).into_iter().map(|step| (step.room, step.to, step.upto, step.then.map(|then| then.step.price(1, &Hers::default())).unwrap())).collect::<Vec<_>>();
        let (his, hers) = ([(1, Some(To::Won(0, 1)), 1, 6), (2, Some(To::Won(0, 1)), 1, 6)], (3, Some(To::Won(1, 2)), 1, 6));
        assert_eq!([steps(&[HIS.into()]), steps(&[HERS.into()]), steps(&[HIS.into(), HERS.into()])], [his.to_vec(), vec![hers], vec![his[0], his[1], hers]], "his was won once by a try from the statues, nobody left hers");
        assert_eq!(steps(&[some(4)]), [(0, Some(To::Won(2, 255)), 4, 7)], "from his room nobody knows a way on");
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
    fn an_amount_that_one_dream_took_puts_nobody_into_another_basket() {
        let amount = |byte| Thing { byte, bits: 255, least: 1 };
        let dreamt = each_took(vec![vec![amount(2), amount(3)], vec![amount(2), HIS], vec![amount(2)]]);
        assert_eq!(dreamt.often(), [((2, 255), 3)].into());
    }

    #[test]
    fn her_aim_tells_what_she_was_sent_to_win_first_and_the_room_that_comes_next_unless_she_wins_it_here() {
        let aim = |(memory, room)| {
            let world = world_of(&[(memory, room)]);
            let aim = who_goes(&world)[0].pick(&world, &mut Dice::new(&[1])).unwrap().1;
            (aim.first, aim.next)
        };
        assert_eq!([([1, 0, 0], START), ([0, 2, 0], START), ([1, 2, 0], START)].map(aim), [(Some((1, 2)), Some(HER_ROOM)), (Some((0, 1)), Some(HIS_ROOM)), (None, Some(STATUES))]);
        assert_eq!(aim(([0, 2, 0], HIS_ROOM)), (Some((0, 1)), None));
    }

    #[test]
    fn a_fight_uses_up_what_its_steps_took() {
        let used_up = |a_step_takes: u8| {
            let mut world = world_with_a_fight(&[([0, 0, 40], STATUES, 0, 0)]);
            (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 9 - a_step_takes, 0, 1]));
            who_goes(&world)[0].search.asks.first[&(3, 4)][0].uses_up().collect::<Vec<_>>()
        };
        assert_eq!([used_up(2), used_up(0)], [vec![2], vec![]]);
    }

    #[test]
    fn a_step_takes_nothing_of_the_number_that_it_moves_nor_what_steps_elsewhere_take() {
        let mut world = world_with_a_fight(&[([0; 3], STATUES, 0, 0)]);
        let number = Entry { byte: 4, mask: 255, kind: Kind::Up };
        let own = Entry { kind: Kind::Proven, ..number };
        world.archive.rehoard(Hoard([&world.archive.hoard.0[..], &[own]].concat()), vec![[0; 7].into()]);
        world.roads.things.insert((4, 255));
        let taking = |bytes: &[usize]| Costs { supplies: bytes.iter().map(|&byte| (byte, Taken { gone: 9, steps: 9, ..Taken::default() })).collect(), ..Costs::default() };
        world.costs = [((STATUES, number), taking(&[4])), ((HER_ROOM, number), taking(&[2, 4]))].into();
        let used_up = |only_in| fight(&world, Goal::Hold { what: number, least: 9, only_in: Some(only_in) }, None).unwrap().uses_up().collect::<Vec<_>>();
        assert_eq!([STATUES, HER_ROOM].map(used_up), [vec![], vec![2]]);
    }

    /// The first gives out sooner, but without the other a step is dearer.
    #[test]
    fn who_holds_more_of_two_supplies_that_a_fight_uses_up_is_never_dearer_however_many_steps_are_left() {
        let supplies: [Win; 2] = [(2, 255), (5, 255)];
        let holds = |much: [u8; 2]| Holding::new(supplies.into_iter().zip(much));
        let mut roads = crate::roads::Roads::default();
        for (much, vain_tries) in [([0, 0], 900), ([0, 8], 90), ([8, 8], 0)] {
            roads.came(0, &holds(much), To::Room(1));
            (0..=vain_tries).for_each(|_| roads.tried(0, &holds(much)));
        }
        let mut ways = Ways::new(&roads, supplies.into(), &Passages::new());
        let way = Way { uses: [(2, 40.0), (5, 25.0)].into(), ..LastStep::to(0, Some(To::Room(1))).into() };
        let mut tries = |much, steps| {
            let last = ways.using(LastStep { uses: way.by_a_step(), ..way.last.clone() }, &holds(much));
            ways.there(&last, &holds(much)).price(steps, &Hers { much: &|byte| least(holds(much).much((byte, 255))), ..Hers::default() })
        };
        let all: Vec<[u8; 2]> = (0..=8).flat_map(|one| (0..=8).map(move |other| [one, other])).collect();
        for steps in 1..12 {
            let prices: Vec<u64> = all.iter().map(|&much| tries(much, steps)).collect();
            for (less, dearer) in all.iter().zip(&prices) {
                let more = all.iter().zip(&prices).filter(|(more, _)| more.iter().zip(less).all(|(more, less)| more >= less));
                more.for_each(|(more, price)| assert!(price <= dearer, "{steps} steps: {price} with {more:?}, {dearer} with {less:?}"));
            }
            assert!(tries([8, 8], steps) < tries([0, 0], steps));
        }
        assert!(tries([8, 8], 3) * 2 <= tries([0, 0], 3), "so many she lasts for");
    }

    /// She can fetch both next door. Many tries with one of them alone were in vain, and few with next to nothing of either.
    #[test]
    fn who_needs_two_supplies_for_a_fight_fetches_both() {
        let supplies: [Win; 2] = [(2, 255), (5, 255)];
        let holds = |much: [u8; 2]| Holding::new(supplies.into_iter().zip(much));
        let mut roads = crate::roads::Roads::default();
        for (much, times) in [([8, 0], 2000), ([0, 8], 2000), ([1, 1], 200), ([7, 7], 100)] {
            (0..times).for_each(|_| roads.tried(1, &holds(much)));
        }
        (0..100).for_each(|_| roads.came(1, &holds([7, 7]), To::Room(2)));
        let doors = [To::Room(1), To::Won(2, 255), To::Won(5, 255)];
        doors.into_iter().for_each(|to| roads.came(0, &holds([1, 1]), to));
        let fight = Way { moves: Some(some(1)), uses: [(2, 20.0), (5, 20.0)].into(), ..LastStep { upto: 9, ..LastStep::to(1, Some(To::Room(2))) }.into() };
        let most = BTreeMap::from([(2, 200), (5, 200)]);
        let first = supplies.map(|(byte, bits)| ((byte, bits), vec![LastStep::to(0, Some(To::Won(byte, bits))).into()])).into();
        let ways = Arc::new(Mutex::new(Ways::new(&roads, supplies.into(), &Passages::new())));
        let search = Search { amounts: fight.needs(&most).collect(), asks: Asks { last: vec![fight.clone()], fights: vec![fight], first, most, ..Asks::default() }, ways };
        let sent = |much| {
            let hers = |byte| least(holds(much).much((byte, 255)));
            let price = |step: &Step| step.price(step.last.lacks(&hers), &Hers { much: &hers, ..Hers::default() });
            search.ways(&holds(much), &BTreeSet::new()).iter().filter_map(|far| far.get(&0)).map(|step| (step.last.wins, price(step))).min_by_key(|(_, price)| *price).unwrap()
        };
        let (first, price) = sent([1, 1]);
        assert!(first.is_some_and(|supply| supplies.contains(&supply)) && price < 1000, "{first:?} at {price}");
        assert_eq!(sent([8, 8]).0, None);
    }

    /// Both are fetched where she stands. Of the one the fight takes 44, of the other 160; without either it is next to hopeless.
    #[test]
    fn who_has_enough_of_one_supply_is_still_sent_for_the_other() {
        let supplies: [Win; 2] = [(2, 255), (5, 255)];
        let holds = |much: [u8; 2]| Holding::new(supplies.into_iter().zip(much.map(level)));
        let mut roads = Roads::default();
        for much in [[0, 200], [200, 0]] { (0..2000).for_each(|_| roads.tried(1, &holds(much))) }
        (0..100).for_each(|_| { roads.tried(1, &holds([200; 2])); roads.came(1, &holds([200; 2]), To::Room(2)) });
        [To::Room(1), To::Won(2, 255), To::Won(5, 255)].into_iter().for_each(|to| (0..100).for_each(|_| { roads.tried(0, &holds([1; 2])); roads.came(0, &holds([1; 2]), to) }));
        let fight = Way { moves: Some(some(1)), uses: [(2, 4.0), (5, 14.5)].into(), ..LastStep { upto: 11, ..LastStep::to(1, Some(To::Room(2))) }.into() };
        let most = BTreeMap::from([(2, 200), (5, 200)]);
        let first = supplies.map(|(byte, bits)| ((byte, bits), vec![LastStep::to(0, Some(To::Won(byte, bits))).into()])).into();
        let ways = Arc::new(Mutex::new(Ways::new(&roads, supplies.into(), &Passages::new())));
        let mut world = World::new(vec![0; 6], &[], 100);
        world.archive.rehoard(Hoard([2, 5].map(|byte| Entry { byte, mask: 255, kind: Kind::Proven }).to_vec()), Vec::new());
        world.rooms.insert(START, 0);
        let search = Search { amounts: fight.needs(&most).collect(), asks: Asks { last: vec![fight.clone()], fights: vec![fight], first, most, ..Asks::default() }, ways };
        let sent = |much: u8| {
            let ways = search.ways(&holds([much, 1]), &BTreeSet::new());
            let (price, way) = search.asks.cheapest(&ways, &world, &saver(START, vec![much, 1])).unwrap();
            (price, ways[way][&0].last.wins)
        };
        let all = [43, 44, 50, 63, 64].map(sent);
        assert!(all.iter().all(|(_, first)| first.is_some()) && all.is_sorted_by(|less, more| less.0 >= more.0), "{all:?}");
    }

    #[test]
    fn she_lacks_an_item_or_not_and_an_amount_divides_teams_by_its_level_alone() {
        let mut world = world(&[]);
        dream(&mut world, &[HERS, Thing { byte: 2, bits: 255, least: 5 }], 3);
        let asks = who_goes(&world).remove(0).search.asks.clone();
        let of = |memory: &[u8]| Means::of(&asks, &world.archive.hoard, &saver(START, world.archive.hoard.held(memory)));
        assert_eq!([of(&[1, 3, 9]), of(&[1, 1, 9])].map(|means| means.lacks), [BTreeSet::new(), BTreeSet::from([HERS.into()])]);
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
        assert_eq!(far(&world), [TO_COME + 101; 3], "the third holds no kill of theirs: it costs her what it cost everybody, for the one with less who came through was lucky, as they tell");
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

    /// As a byte that seemed a supply for a while.
    #[test]
    fn what_was_won_on_the_way_and_nobody_can_be_seen_to_hold_isnt_asked_for() {
        let mut world = world(&[[1, 0, 1]]);
        let (amount, unseen) = (Thing { byte: 2, bits: 255, least: 1 }, Thing { byte: 5, bits: 4, least: 4 });
        world.tally.see(&[0, 0, 0, 0, 0, 4, 0, 0, 0, 0]);
        dream(&mut world, &[HIS, unseen, amount], 3);
        assert_eq!(takes(&world), [HIS, amount].map(win));
        world.roads.came(1, &nothing(), To::Won(2, 255));
        dream(&mut world, &[HIS, unseen, Thing { least: 9, ..amount }], 1);
        assert!(goers(&world).iter().all(|goers| !goers.is_empty()), "she goes on as she is, or fills up first");
        world.archive.hoard.0.push(Entry { byte: 5, mask: 4, kind: Kind::Proven });
        assert_eq!(takes(&world), [HIS, amount, unseen].map(win), "it shows now");
    }

    #[test]
    fn an_end_stays_whatever_becomes_of_what_its_dreams_took_and_takes_what_the_hoard_tells_of() {
        let mut world = world(&[]);
        let his = Thing { byte: 1, bits: 2, least: 2 };
        dream(&mut world, &[his], 3);
        for (mask, kind, took) in [(255, Kind::Item, vec![win(his)]), (2, Kind::Item, vec![win(his)]), (4, Kind::Item, vec![]), (2, Kind::Proven, vec![win(his)])] {
            world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask, kind }]), Vec::new());
            assert_eq!(takes(&world), took, "{mask} {kind:?}");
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
        let far = |world: &World| Ways::new(&world.roads, tell_apart(world, &all_took(&[HIS, HERS])), &Passages::new()).find(&LastSteps::from([LastStep::to(2, None)]), &held(3))[&0].price(1, &Hers::default());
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
            Ways::new(&world.roads, tell_apart(&world, &dreamt), &Passages::new()).find(&LastSteps::from([LastStep::to(3, None)]), &holding)[&0].price(1, &Hers::default())
        });
        let ([few, some, many], others) = (far(each_took(vec![vec![HERS], vec![HIS, Thing { byte: 2, bits: 255, least: 4 }]])), far(all_took(&[HIS, HERS])));
        assert!(few > some && some > many, "{few} {some} {many}");
        assert!(others.iter().all(|tries| *tries == others[0]), "{others:?}");
    }

    #[test]
    fn who_holds_all_but_knows_no_way_goes_once_one_is_known() {
        let mut world = world_of(&[([1, 0, 0], START), ([1, 2, 0], HER_ROOM)]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1]]);
        assert_eq!(who_goes(&world)[0].lost, 1);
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
        let told = &told(&world)[0];
        assert_eq!((told.going, told.lost, &told.foremost, &told.fullest), (0, 2, &None, &None));
    }

    #[test]
    fn two_dreams_are_not_sure_and_a_room_somebody_came_to_is_no_end_for_who_is_no_fuller() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 2);
        assert!(who_goes(&world).is_empty());
        dream(&mut world, &[HIS], 1);
        assert_eq!(ids(goers(&world)), [vec![1], vec![]]);
        world.rooms.insert(BEHIND, 4);
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        assert_eq!(told(&world).len(), 1);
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
    fn of_a_room_that_somebody_came_to_people_are_told_how_many_are_left_out() {
        let saves = [([1, 1, 32], START), ([1, 2, 64], STATUES), ([1, 8, 64], BEHIND)];
        let counts = |came: &[[u8; 3]]| told(&world_reached(came, &saves)).into_iter().map(|told| (told.going, told.lost, told.left_out)).collect::<Vec<_>>();
        assert_eq!(counts(&[[1, 1, 32]]), [(1, 0, Some(2))]);
        assert_eq!(counts(&[])[0].2, None);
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
        let mut toward = who_goes(&world.for_who_goes()).remove(0);
        for (id, much, room) in [(3, 9, START), (4, 16, START), (5, 16, BEHIND)] {
            let start = world.archive.find(Id(1)).unwrap();
            let save = Save { place: Place::Scroll { room, cell: [id as i64, 0], pushed: None }, visit: Visit { held: world.archive.hoard.held(&[1, 0, much]).into(), ..start.visit.clone() }, ..start.clone() };
            world.archive.offer(Id(id), save);
            join(&mut toward, &world, Id(id));
        }
        assert_eq!(toward.each().map(|(id, _)| id).filter(|id| id.0 != 2).collect::<Vec<_>>(), [Id(4)]);
    }

    #[test]
    fn a_new_end_takes_the_place_of_one_that_was_reached_which_stays_whatever_new_room_somebody_walks_into() {
        const FURTHER: Point = [20, 20];
        let mut world = world_reached(&[[1, 0, 1]], &[([1, 0, 9], START)]);
        let ends = |world: &World| ends_wanted(world).map(|(end, _)| end).collect::<Vec<_>>();
        assert_eq!(ends(&world), [BEHIND]);
        world.dreams.extend(vec![came(STATUES, FURTHER, &[HIS]); 3]);
        assert_eq!(ends(&world), [FURTHER]);
        world.rooms.insert(FURTHER, 5);
        assert_eq!(ends(&world), [FURTHER]);
        world.rooms.insert([21, 20], 6);
        assert_eq!(ends(&world), [FURTHER]);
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
        world.pushed = vec![Pushed { room: BEHIND, number: Move { byte: 0, rises: true }, leaves: vec![(9, 1, 1)], signs: Vec::new(), at: Some(9) }];
        world.tried(Tried { held: world.archive.hoard.held(&[0, 0, 8]), came: vec![STATUES, BEHIND], ..Tried::default() });
        world
    }

    #[test]
    fn where_nobody_knows_a_way_on_whoever_stands_there_goes_on_with_its_number_and_the_nearer_its_end_the_cheaper() {
        let mut world = world_with_hits(&[([0, 0, 1], BEHIND), ([6, 0, 1], BEHIND), ([6, 0, 1], START), ([6, 0, 16], START)]);
        let goers = goers(&world)[0].clone();
        assert_eq!(goers.keys().collect::<Vec<_>>(), [&1, &2, &3, &4]);
        assert_eq!((goers[&1], goers[&2]), (9, 3));
        assert!(goers[&4] > 9, "elsewhere the byte tells of something else: {}", goers[&4]);
        let missiles = (2, 255);
        let tells_apart = |world: &World| who_goes(&world.for_who_goes())[0].search.asks.things.contains(&missiles);
        assert!(tells_apart(&world));
        dream(&mut world, &[Thing { byte: 2, bits: 255, least: 8 }], NO_LUCK);
        assert!(tells_apart(&world), "nor less so once dreams took some");
    }

    /// No dream took any on the way there.
    fn world_where_hits_use_something_up(saves: &[([u8; 3], Point)]) -> World {
        let mut world = world_with_hits(saves);
        let taken = Taken { gone: 180, steps: 9, ..Taken::default() };
        world.costs.insert((BEHIND, HITS), Costs { supplies: BTreeMap::from([(2, taken)]), ..Costs::default() });
        let [poor, full] = [1, 8].map(|much| nothing().with((2, 255), much));
        let there = crate::roads::Stand { room: 4, before: None };
        (0..9).for_each(|_| world.roads.ended(there, &full, &[To::Watched(HITS), To::Step(HITS)]));
        (0..500).for_each(|_| world.roads.ended(there, &poor, &[To::Watched(HITS), To::Room(0)]));
        [To::Won(2, 255), To::Room(4)].into_iter().for_each(|to| world.roads.came(0, &nothing(), to));
        world
    }

    #[test]
    fn who_stands_at_the_last_fight_with_too_little_for_it_fetches_what_it_uses_up() {
        let world = world_where_hits_use_something_up(&[([0, 0, 1], BEHIND), ([8, 0, 60], BEHIND), ([0, 0, 200], START)]);
        let going = who_goes(&world.for_who_goes());
        assert_eq!([1, 2].map(|id| going[0].stand_of(&world, Id(id)).unwrap().1.1), [Some((2, 255)), None], "the second has enough for the one step that is left to her");
    }

    /// Else nobody leads her there, nor back.
    #[test]
    fn who_was_sent_out_of_the_last_room_to_fetch_more_is_still_led_there_once_she_is_outside() {
        let world = world_where_hits_use_something_up(&[([0, 0, 1], BEHIND), ([0, 0, 1], STATUES), ([0, 0, 1], START), ([0, 0, 200], START)]);
        let going = who_goes(&world.for_who_goes());
        let [fetches, goes_on] = [Some((2, 255)), None];
        assert_eq!([1, 2, 3, 4].map(|id| going[0].stand_of(&world, Id(id)).map(|(_, hers)| hers.1)), [fetches, fetches, fetches, goes_on].map(Some));
    }

    /// As when a dying one was the first in the last boss's room.
    #[test]
    fn however_many_who_have_nothing_stand_in_the_last_room_or_before_it_the_full_ones_go_there_too() {
        let empty = [vec![([0, 0, 0], BEHIND); 9], vec![([0, 0, 0], STATUES); 9], vec![([0, 0, 0], HIS_ROOM); 9]].concat();
        let saves = [empty, vec![([0, 0, 200], START)]].concat();
        let mut another_too = world_where_hits_use_something_up(&saves);
        another_too.costs.values_mut().for_each(|costs| { costs.supplies.insert(3, Taken { gone: 1, steps: 9, ..Taken::default() }); });
        for mut world in [world_with_hits(&saves), world_where_hits_use_something_up(&saves), another_too] {
            [1, 2].into_iter().for_each(|from| world.roads.came(from, &nothing(), To::Room(4)));
            // The first has the most of another supply, that hardly anybody needs.
            let hoard = Hoard([&world.archive.hoard.0[..], &[Entry { byte: 3, mask: 255, kind: Kind::Proven }]].concat());
            let held = world.archive.saves().map(|(id, save)| [&save.visit.held[..], &[if id == Id(1) { 250 } else { 0 }]].concat().into()).collect();
            world.archive.rehoard(hoard, held);
            world.roads.things.insert((3, 255));
            let (mut going, mut dice) = (who_goes(&world.for_who_goes()), Dice::new(&[1]));
            let turns = (0..1000).filter(|_| going[0].pick(&world, &mut dice).unwrap().0 == Id(28)).count();
            assert!(turns > 300, "{turns}");
        }
    }

    /// Kills him first, with a fight like the last one.
    #[test]
    fn what_she_fetched_for_a_fight_is_used_up_by_it_and_missing_in_the_next() {
        let world = world_where_hits_use_something_up(&[]);
        let last = fight(&world, wanted(&world, BEHIND)[0], None).unwrap();
        let his = Way { last: LastStep { wins: Some(win(HIS)), ..last.last.clone() }, ..last.clone() };
        let more: Win = (2, 255);
        let things = BTreeSet::from([win(HIS), more]);
        let first = BTreeMap::from([(win(HIS), vec![his.clone()]), (more, vec![LastStep::to(0, Some(To::Won(2, 255))).into()])]);
        let his_kill = BTreeSet::from([Goal::from(HIS)]);
        let last = Way { took: vec![his_kill.clone()], ..last };
        let asks = Asks { last: vec![last.clone()], first, fights: vec![his, last], fought_for: BTreeMap::from([(HIS.into(), his_kill.clone())]), most: BTreeMap::from([(2, 250)]), ..Asks::default() };
        let search = Search { asks, amounts: [some(180)].into(), ways: Arc::new(Mutex::new(Ways::new(&world.roads, things.clone(), &Passages::new()))) };
        let [_, items, amounts] = search.on_or_first(&mut search.ways.lock().unwrap(), &Holding::new(things.into_iter().map(|thing| (thing, 0))), &his_kill);
        let then = |wins| (&items | &amounts).iter().find(|step| step.wins == Some(wins)).unwrap().then.as_ref().unwrap().price(&Hers::default());
        assert!(then(more) > then(win(HIS)), "after it he and the last are to be beaten, and that with as little: {} and {}", then(more), then(win(HIS)));
    }

    #[test]
    fn of_a_number_whose_byte_is_a_supply_too_she_has_all_steps_before_her_wherever_else_she_holds_some() {
        let mut world = world_with_hits(&[([6, 0, 1], BEHIND), ([0, 0, 16], START), ([6, 0, 16], START)]);
        let hoard = Hoard([&world.archive.hoard.0[..], &[Entry { byte: 0, mask: 255, kind: Kind::Proven }]].concat());
        let held = [[6, 0, 1], [0, 0, 16], [6, 0, 16]].map(|memory| hoard.held(&memory).into()).to_vec();
        world.archive.rehoard(hoard, held);
        let goers = goers(&world)[0].clone();
        assert_eq!((goers[&1], goers[&2]), (3, goers[&3]));
    }

    #[test]
    fn whoever_stands_there_need_not_win_first_what_dreams_took_to_come_there() {
        let mut world = world_with_a_fight(&[([0, 0, 0], BEHIND, 0, 0), ([0, 0, 0], BEHIND, 0, 6), ([0, 0, 0], START, 0, 0)]);
        assert!(who_goes(&world.for_who_goes()).iter().all(|toward| !toward.search.asks.items.is_empty()), "while nobody stands there");
        world.rooms.insert(BEHIND, 4);
        world.pushed.push(Pushed { room: BEHIND, leaves: Vec::new(), signs: Vec::new(), ..world.pushed.last().unwrap().clone() });
        let came_there = |world: &mut World, with: u8, came: &[To]| world.roads.ended(crate::roads::Stand { room: 1, before: None }, &Holding::new([((3, 4), with)]), came);
        came_there(&mut world, 1, &[To::Room(4)]);
        came_there(&mut world, 0, &[To::Won(3, 4), To::Room(4)]);
        assert!(goers(&world)[0].is_empty(), "all who came there had it, or won it on the way");
        came_there(&mut world, 0, &[To::Room(4)]);
        assert_eq!(goers(&world), [BTreeMap::from([(1, 9), (2, 3), (3, 1 + 1 + 9)]), BTreeMap::new()], "each try that began next door came there");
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
    fn a_number_is_an_end_until_some_there_have_it_at_its_own_or_another_end_is_reached() {
        let ends = |world: &World| who_goes(&world.for_who_goes()).iter().map(|toward| (toward.end, toward.search.asks.last[0].last.to)).collect::<Vec<_>>();
        let mut world = world_with_hits(&[([8, 0, 1], BEHIND), ([9, 0, 1], START)]);
        assert_eq!(ends(&world), [(BEHIND, Some(To::Step(HITS)))], "elsewhere the byte tells of something else");
        world.pushed.push(Pushed { number: Move::down(1), at: Some(0), ..world.pushed[0].clone() });
        assert_eq!(ends(&world).len(), 1, "that is at its end, here and in no other room");
        world.archive.all_mut().for_each(|(_, save)| save.visit.held = [8, 254, 1].into());
        assert_eq!(ends(&world), [HITS, FALLS].map(|number| (BEHIND, Some(To::Step(number)))), "they take turns");
        world.archive.all_mut().for_each(|(_, save)| save.visit.held = [9, 255, 1].into());
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        assert_eq!(to_tell(&world, &Hoard::default()), [HITS, FALLS], "or nobody could see that it is");
        const ELSEWHERE: Point = [20, 20];
        world.rooms.insert(ELSEWHERE, 5);
        assert_eq!(to_tell(&world, &Hoard::default()), [HITS, FALLS], "she walked into any new room");
        world.pushed.push(Pushed { room: ELSEWHERE, leaves: Vec::new(), ..world.pushed[0].clone() });
        assert_eq!(ends_wanted(&world).map(|(end, _)| end).collect::<Vec<_>>(), [BEHIND], "a number won there once, perhaps by luck");
        world.pushed.last_mut().unwrap().leaves = vec![(9, 1, 1)];
        assert_eq!(ends_wanted(&world).map(|(end, _)| end).collect::<Vec<_>>(), [ELSEWHERE]);
        world.rooms.remove(&ELSEWHERE);
        assert_eq!(wanted(&world, ELSEWHERE), [Goal::Stand(ELSEWHERE)], "a dream saw its number, but nobody stood there yet");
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
        let all: u64 = (3 + 20 + 1 + 7 + 40 + 120) * 1400 / 100;
        assert_eq!(doors_behind(&world), [(1, Some(all.div_ceil(5)))], "nor what was asked of what happened in the tries, nor the tries after she came, are any part of it");
    }

    /// The statues were asked three times until one came, and more often since.
    #[test]
    fn once_somebody_stands_there_only_what_was_asked_until_the_last_came_counts() {
        let mut world = world(&[]);
        (world.frames, world.tries) = (10_000, 100);
        world.dreams = (0..9).map(|k| Dream { room: if k == 0 { START } else { STATUES }, tries: Some(1), ..if k == 3 { came(STATUES, BEHIND, &[HIS]) } else { Dream::default() } }).collect();
        let price = |world: &World| doors_behind(world)[0].1;
        assert_eq!(price(&world), Some(8 * 1400 / 100), "nobody stands there: all of them");
        world.rooms.insert(BEHIND, 4);
        assert_eq!(price(&world), Some(3 * 1400 / 100));
    }

    /// His from the west, hers from the east
    #[test]
    fn each_door_takes_what_its_own_dreams_took() {
        let mut world = world(&[[1, 0, 0], [0, 2, 0], [0, 0, 0]]);
        world.dreams = [(STATUES, HIS), (HIS_ROOM, HERS)].iter().flat_map(|&(door, took)| vec![Dream { tries: Some(1), ..came(door, BEHIND, &[took]) }; 3]).collect();
        assert_eq!(ids(goers(&world)), [vec![1, 2], vec![1, 2, 3]], "who has neither wins one of them first");
        let search = &searches(&world)[0].1;
        let doors_without = |lacks: Thing| search.last_steps_without(&mut Ways::default(), &[lacks.into()].into(), &nothing()).into_iter().map(|last| last.room).collect::<Vec<_>>();
        assert_eq!([doors_without(HERS), doors_without(HIS)], [[1], [2]], "for both are fought for");
    }

    /// Three dreams from START went through the statues' room, where nobody dreamt of the end.
    #[test]
    fn who_stands_in_the_room_that_dreams_went_through_goes_on_from_there() {
        let mut world = world(&[[0; 3], [0; 3]]);
        let (id, save) = world.archive.saves().map(|(id, save)| (id, save.clone())).next().unwrap();
        world.archive.offer(Id(9), Save { ground: Id(9), place: Place::Scroll { room: STATUES, cell: [0, 0], pushed: None }, ..save });
        world.dreams = vec![Dream { tries: Some(30), ends: vec![End { room: BEHIND, took: Vec::new(), at: 9, through: vec![START, STATUES] }], ..Dream::default() }; 3];
        let [on, _] = goers(&world);
        assert!(on[&9] < on[&id.0], "she is one room nearer: {on:?}");
        let [(room, at_first)] = doors_behind(&world)[..] else { panic!("one door") };
        assert_eq!(room, world.rooms[&STATUES]);
        world.dreams.push(Dream { room: STATUES, tries: Some(30), ..Dream::default() });
        assert!(doors_behind(&world)[0].1 > at_first, "what was dreamt there in vain counts too");
        world.roads = Roads::default();
        world.roads.things = all();
        world.roads.tried(0, &nothing());
        let [on, _] = goers(&world);
        assert!(on[&9] < on[&id.0], "nobody passed between the two in play, but those dreams did: {on:?}");
        world.rooms.remove(&STATUES);
        assert_eq!(doors_behind(&world)[0].0, world.rooms[&START], "nobody can begin where nobody stood");
    }

    /// Many who had 7 tried at the statues in vain. She sets out with 16, but nobody ever arrived there with as many.
    #[test]
    fn who_sets_out_with_more_than_anybody_ever_had_at_the_door_is_priced_by_those_who_failed_there_with_the_most() {
        let price = |took: u8| {
            let mut world = world(&[[0, 0, 16]]);
            dream(&mut world, &[Thing { byte: 2, bits: 255, least: took }], 3);
            (0..500).for_each(|_| world.roads.tried(1, &nothing().with((2, 255), level(7))));
            goers(&world)[0][&1]
        };
        assert_eq!(price(5), price(9) + 500, "that nobody there had what dreams took tells nothing of who has it");
    }

    /// Some dreams took many missiles, others an item and few, and many tried in vain with that item and few.
    #[test]
    fn who_holds_the_item_too_is_never_the_dearer() {
        let few = Thing { byte: 2, bits: 255, least: 5 };
        let mut world = world_of(&[([1, 0, 16], START), ([0, 0, 16], START)]);
        world.dreams.clear();
        dream(&mut world, &[Thing { least: 9, ..few }], 3);
        dream(&mut world, &[HIS, few], 3);
        (0..500).for_each(|_| world.roads.tried(1, &nothing().with((0, 1), 1).with((2, 255), level(7))));
        let [on, _] = goers(&world);
        assert!(on[&1] > 500 && on[&1] <= on[&2], "{on:?}");
        let other = Thing { byte: 0, bits: 128, least: 128 };
        world.roads.things.insert((other.byte, other.bits));
        world.dreams.iter_mut().skip(3).zip([HERS, HERS, other]).for_each(|(dream, junk)| dream.ends[0].took.push(junk));
        assert_eq!(goers(&world)[0], on, "each took junk as well that nobody there had");
    }

    /// As a dream that came past the statues in some odd way: one in twenty did without his.
    #[test]
    fn who_lacks_what_nearly_all_dreams_took_may_go_but_that_is_as_rare_as_the_dreams_that_did_without() {
        let mut world = world(&[[1, 2, 0], [0, 2, 0]]);
        dream(&mut world, &[HIS, HERS], 19);
        assert_eq!(ids(goers(&world)), [vec![1], vec![2]]);
        dream(&mut world, &[HERS], 1);
        world.dreams.iter_mut().for_each(|dream| dream.tries = Some(1));
        let [on, first] = goers(&world);
        assert_eq!([on[&1], on[&2]], [TO_COME + 1, 20 * TO_COME + 1]);
        assert!(first[&2] < on[&2], "so she wins his first");
    }

    #[test]
    fn what_she_could_find_bars_no_door_and_what_other_doors_dreams_fought_for_neither() {
        let mut world = world(&[[0; 3]]);
        let dreams = |door, took: &[Thing]| vec![Dream { tries: Some(1), ..came(door, BEHIND, took) }; 3];
        world.dreams = dreams(STATUES, &[FOUND]);
        let as_if_one_had = goers(&world)[0][&1];
        assert_eq!(as_if_one_had, 3 * TO_COME + 1, "as if one of the three had come without");
        world.dreams.extend(dreams(HER_ROOM, &[FOUND, HIS]));
        assert_eq!(goers(&world)[0][&1], as_if_one_had);
        world.dreams = dreams(STATUES, &[FOUND, HIS]);
        assert!(!goers(&world)[0].contains_key(&1), "but his is to be won first");
    }

    #[test]
    fn a_fight_that_leaves_several_things_is_fought_once() {
        let prices = [1, 3].map(|things| {
            let mut world = world_with_a_fight(&[([0, 0, 40], STATUES, 0, 0)]);
            let left: Vec<Thing> = [4, 8, 16][..things].iter().map(|&bits| Thing { byte: 3, bits, least: bits }).collect();
            world.pushed[2].leaves = vec![(3, left.iter().map(|thing| thing.bits).sum(), 28)];
            world.archive.hoard.0.iter_mut().filter(|entry| entry.byte == 3).for_each(|entry| entry.mask = 28);
            world.dreams = vec![came(HER_ROOM, BEHIND, &left); 3];
            world.tally.see(&[0, 0, 0, 28, 0, 0, 0, 0, 0, 0]); // or no dream could be lent it there
            world.roads.came(1, &nothing(), To::Room(0));
            (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
            let toward = &who_goes(&world.for_who_goes())[0];
            assert_eq!(toward.search.asks.items.len(), things);
            let (_, (price, ..)) = toward.stand_of(&world, Id(1)).unwrap();
            price
        });
        assert_eq!(prices[0], prices[1]);
    }

    #[test]
    fn she_lasts_if_she_does_in_the_fight_she_goes_for_whatever_others_would_take() {
        let mut world = world_with_a_fight(&[([0, 0, 18], STATUES, 0, 0), ([0, 0, 60], HER_ROOM, 0, 0)]);
        world.pushed[1] = Pushed { room: HER_ROOM, leaves: vec![(1, 2, 2)], at: Some(60), ..world.pushed[2].clone() };
        world.dreams.extend(vec![came(HIS_ROOM, BEHIND, &[HERS]); 3]);
        let number = Entry { byte: 4, mask: 255, kind: Kind::Up };
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let costs = world.costs[&(STATUES, number)].clone();
        world.costs.insert((HER_ROOM, number), costs);
        world.roads.came(1, &nothing(), To::Won(2, 255));
        let (means, (_, first, _)) = who_goes(&world.for_who_goes())[0].stand_of(&world, Id(1)).unwrap();
        assert_eq!((means.lacks.len(), first), (2, Some((3, 4))));
    }

    #[test]
    fn who_does_not_last_through_the_nearer_fight_goes_to_another_if_filling_up_costs_more() {
        let first = |tries_to_fill_up: usize| {
            let mut world = world_with_a_fight(&[([0, 0, 4], STATUES, 0, 0), ([0, 0, 60], HER_ROOM, 0, 0), ([0, 0, 4], STATUES, 0, 8)]);
            world.dreams.extend(vec![came(HIS_ROOM, BEHIND, &[HIS]); 3]);
            [(1, 2), (1, 3), (3, 1)].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), To::Room(to)));
            (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
            (0..1000).for_each(|_| { fought(&mut world, [0; 6], [0; 6]); world.roads.tried(2, &nothing()); });
            (0..tries_to_fill_up).for_each(|_| world.roads.tried(3, &nothing()));
            world.roads.came(3, &nothing(), To::Won(2, 255));
            let going = who_goes(&world.for_who_goes());
            [1, 3].map(|id| going[0].stand_of(&world, Id(id)).unwrap().1.1)
        };
        let fight = Some((3, 4));
        assert_eq!([first(1), first(9000)], [[Some((2, 255)), fight], [Some(win(HIS)), fight]], "the third has one step left, and enough for it");
    }

    #[test]
    fn who_fills_up_for_one_fight_is_not_priced_as_if_she_lasted_through_another() {
        let mut world = world_with_a_fight(&[([0, 0, 4], START, 0, 0), ([0, 0, 32], START, 0, 0), ([0, 0, 60], START, 0, 0), ([0, 0, 200], HIS_ROOM, 0, 0)]);
        world.pushed[1] = Pushed { room: HER_ROOM, leaves: vec![(1, 2, 2)], at: Some(60), ..world.pushed[2].clone() };
        world.dreams.extend(vec![came(HIS_ROOM, BEHIND, &[HERS]); 3]);
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let number = Entry { byte: 4, mask: 255, kind: Kind::Up };
        let costs = world.costs[&(STATUES, number)].clone();
        world.costs.insert((HER_ROOM, number), costs);
        (0..2000).for_each(|_| world.roads.tried(1, &nothing()));
        [(0, To::Won(2, 255)), (1, To::Room(0)), (3, To::Room(0)), (3, To::Room(1)), (2, To::Room(0))].into_iter().for_each(|(from, to)| world.roads.came(from, &nothing(), to));
        let going = who_goes(&world.for_who_goes());
        let of = |id| going[0].stand_of(&world, Id(id)).unwrap();
        let prices = [1, 2, 3].map(|id| of(id).1.0);
        assert!(prices[0] >= prices[1] && prices[1] >= prices[2], "who holds more is no dearer: {prices:?}");
    }

    #[test]
    fn ways_past_many_things_she_could_find_are_soon_found() {
        let mut world = world(&[[0; 3]]);
        let found: Vec<Thing> = (3..8).flat_map(|byte| (0..8).map(move |bit| Thing { byte, bits: 1 << bit, least: 1 << bit })).collect();
        let entries = found.iter().map(|thing| Entry { byte: thing.byte, mask: thing.bits, kind: Kind::Item }).collect::<Vec<_>>();
        world.archive.rehoard(Hoard([&world.archive.hoard.0[..], &entries].concat()), vec![vec![0; 44].into()]);
        world.tally.see(&[255; 10]);
        found.iter().for_each(|thing| world.roads.came(2, &nothing(), To::Won(thing.byte, thing.bits)));
        dream(&mut world, &[&found[..], &[HIS, HERS]].concat(), 3);
        assert_eq!(ids(goers(&world)), [vec![], vec![1]], "to go through all orders of forty would take for ever");
    }

    #[test]
    fn who_goes_where_no_fight_uses_a_supply_up_does_not_fetch_it() {
        let mut world = world_with_a_fight(&[([0, 0, 40], START, 0, 0), ([0, 0, 4], START, 0, 0)]);
        world.dreams.extend(vec![came(HER_ROOM, BEHIND, &[HIS]); 3]);
        world.roads.came(0, &nothing(), To::Won(2, 255));
        (0..9).for_each(|_| fought(&mut world, [0, 0, 0, 9, 0, 0], [0, 0, 0, 7, 0, 1]));
        let toward = &who_goes(&world.for_who_goes())[0];
        assert_eq!([1, 2].map(|id| toward.stand_of(&world, Id(id)).unwrap().1.1), [Some(win(HIS)); 2]);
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
        assert_eq!([hoard(1, Kind::Proven).of_byte(&[1], 0), hoard(255, Kind::Proven).of_byte(&[129], 0), hoard(1, Kind::Item).of_byte(&[1], 1)], [1, 129, 0]);
    }
}
