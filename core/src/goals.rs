//! Goals, worked backward from an end: a room that dreams came to and nobody stood in (lend.rs). Who holds all it takes goes there; who lacks something goes
//! where that was won. Who lacks more than another stays, unless she stands next door (choice.rs).
#![forbid(unsafe_code)]
use std::collections::{hash_map, BTreeMap, BTreeSet, VecDeque};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::archive::Save;
use crate::counts::{Entry, Hoard, Kind};
use crate::dreams::{Win, A_PIECE};
use crate::lend::{takes, End, Thing, A_LOOK};
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::roads::{Far, Holding, LastSteps, To, Ways};
use crate::world::World;

/// What saves lack for an end, and hold of what tells passages apart
type Kin = (BTreeSet<Thing>, Holding);

/// What a crowd lacks, and whether it goes to win that first
type Errand = (BTreeSet<Thing>, bool);

/// The dreams that came to a room.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Dreamt {
    /// Where the saves stood
    from: BTreeSet<Point>,
    /// What each took
    took: Vec<Vec<Thing>>,
    /// How many came without each doubted thing, and how many with all, at equal odds
    came: BTreeMap<Option<Thing>, usize>,
}

impl Dreamt {
    /// Three dreams: the fewest of which one may be wrong and most are still right.
    pub fn is_sure(&self) -> bool {
        surely(self.took.len()) >= 1.0
    }

    /// What most took, as far as new buttons need it. Before they tell, what enough dreams did without isn't taken: who has none may only need more tries, and
    /// else she would never go.
    pub fn takes(&self) -> Vec<Thing> {
        let did_without = |thing: &Thing| self.took.iter().filter(|took| !took.iter().any(|took| (took.byte, took.bits) == (thing.byte, thing.bits))).count();
        takes(&self.took).into_iter().filter(|thing| self.needs(thing).unwrap_or_else(|| surely(did_without(thing)) < 1.0)).collect()
    }

    /// Whether new buttons come there less than half as often without it; None: not enough came to say, or it was never left out.
    fn needs(&self, thing: &Thing) -> Option<bool> {
        if thing.is_amount() {
            return None;
        }
        let of = |without| self.came.get(&without).copied().unwrap_or(0);
        let (without, with) = (of(Some(*thing)), of(None));
        if 2.0 * surely(without) > with as f64 {
            Some(false)
        } else {
            (2.0 * at_most(without) < surely(with)).then_some(true)
        }
    }

    fn doubted(&self) -> impl Iterator<Item = Thing> + '_ {
        takes(&self.took).into_iter().filter(|thing| self.is_sure() && !thing.is_amount())
    }

}

/// How much she holds of each of these things, but no more than it asks.
pub fn holds(takes: &[Thing], hoard: &Hoard, held: &[u8]) -> Vec<u8> {
    takes.iter().map(|thing| (value(hoard, held, thing.byte) & thing.bits).min(thing.least)).collect()
}

/// What is missing in what she holds of them.
pub fn lacks(takes: &[Thing], holds: &[u8]) -> BTreeSet<Thing> {
    takes.iter().zip(holds).filter(|(thing, holds)| **holds < thing.least).map(|(thing, _)| *thing).collect()
}

pub type Ends = BTreeMap<Point, Dreamt>;

/// So many count as few as they may well stand for: one alone as none.
fn surely(times: usize) -> f64 {
    times as f64 - (times as f64).sqrt()
}

/// And as many as they may well stand for.
fn at_most(times: usize) -> f64 {
    times as f64 + (times as f64 + 1.0).sqrt()
}

/// came: those of an asking of the room from. doubting: whether that left things out by turns.
pub fn dreamt(ends: &mut Ends, from: Point, came: &[End], doubting: bool) {
    for end in came {
        let dreamt = ends.entry(end.room).or_default();
        dreamt.from.insert(from);
        dreamt.took.push(end.took.clone());
        if doubting {
            *dreamt.came.entry(end.without).or_default() += 1;
        }
    }
}

fn open_ends(world: &World) -> impl Iterator<Item = (Point, &Dreamt)> {
    world.ends.iter().filter(|(room, _)| !world.rooms.contains_key(*room)).map(|(room, dreamt)| (*room, dreamt))
}

/// Of which it is known what they take: dreams that come there again tell nothing new.
pub fn sure_ends(world: &World) -> impl Iterator<Item = (Point, &Dreamt)> {
    open_ends(world).filter(|(_, dreamt)| dreamt.is_sure())
}

/// Each end as the run tells of it. lost: of the sure ones, how many knew no way when that was last found.
pub fn told(world: &World, lost: &BTreeMap<Point, usize>) -> Vec<String> {
    let thing = |thing: &Thing| if thing.is_amount() { format!("{} from {}", thing.byte, thing.least) } else { format!("{}&{}", thing.byte, thing.bits) };
    open_ends(world).map(|(room, dreamt)| {
        let came = dreamt.came.iter().map(|(without, times)| format!("{times} without {}", without.as_ref().map_or("any loss".into(), thing))).collect::<Vec<_>>();
        let lost = lost.get(&room).unwrap_or(&0);
        format!("{},{} takes {}, by {} dreams ({}); {lost} know no way", room[0], room[1], dreamt.takes().iter().map(thing).collect::<Vec<_>>().join(" "), dreamt.took.len(), came.join(", "))
    }).collect()
}

/// What a byte of a save's memory held, as far as its entries tell.
fn value(hoard: &Hoard, held: &[u8], byte: usize) -> u8 {
    hoard.0.iter().zip(held).filter(|(entry, _)| entry.byte as usize == byte).fold(0, |value, (_, held)| value | held)
}

/// The bits that a boss's death sets.
pub fn kills(world: &World) -> BTreeSet<Win> {
    let bits = |&(byte, bits, now): &(usize, u8, u8)| (0..8).map(|bit| 1 << bit).filter(move |bit| bits & now & bit != 0).map(move |bit| (byte, bit));
    let supplies: Vec<usize> = world.archive.hoard.of(Kind::Proven).map(|k| world.archive.hoard.0[k].byte as usize).collect();
    world.bosses.iter().flat_map(|boss| &boss.death).flat_map(bits).filter(|(byte, _)| !supplies.contains(byte)).collect()
}

/// What tells passages apart: items, kills, and supplies by their levels.
pub fn holding(hoard: &Hoard, kills: &BTreeSet<Win>, held: &[u8]) -> Holding {
    let supplies = hoard.of(Kind::Proven).map(|k| hoard.0[k].byte as usize).zip(hoard.levels(held));
    let items = hoard.of(Kind::Item).map(|k| ((hoard.0[k].byte as usize, hoard.0[k].mask), held[k]));
    Holding::new(items.chain(kills.iter().map(|&(byte, bit)| ((byte, bit), value(hoard, held, byte) & bit))).chain(supplies.map(|(byte, level)| ((byte, 255), level))))
}

/// What is won when an entry rises by these bits.
pub fn won(entry: &Entry, bits: u8) -> impl Iterator<Item = To> {
    let (byte, is_amount) = (entry.byte as usize, entry.is_amount());
    let parts = (0..8).map(|bit| 1 << bit).filter(move |bit| !is_amount && bits & bit != 0);
    (is_amount && bits != 0).then_some(255).into_iter().chain(parts).map(move |bits| To::Won(byte, bits))
}

/// What to lend: every item and kill that some save holds, asleep or awake, and of each number, a proven supply or an item that counts, the most that any holds.
/// A number that kills leave bits of is lent by those alone: with both, half the dreams would name the one and half the other, and neither would count as needed.
pub fn to_lend(world: &World) -> Vec<Thing> {
    let hoard = &world.archive.hoard;
    let mut most = vec![0u8; hoard.0.len()];
    let mut some = vec![0u8; hoard.0.len()];
    for (_, save) in world.archive.with_sleepers() {
        most.iter_mut().zip(&mut some).zip(&save.visit.held).for_each(|((most, some), &held)| (*most, *some) = ((*most).max(held), *some | held));
    }
    let items = hoard.items().filter(|entry| entry.mask.count_ones() == 1).map(|entry| (entry.byte as usize, entry.mask));
    let kills = kills(world);
    let bits = items.chain(kills.iter().copied()).filter(|&(byte, bits)| value(hoard, &some, byte) & bits != 0).map(|(byte, bits)| Thing { byte, bits, least: bits });
    let is_number = |entry: &Entry| entry.mask == 255 && matches!(entry.kind, Kind::Proven | Kind::Item) && !kills.iter().any(|&(byte, _)| byte == entry.byte as usize);
    let amounts = hoard.0.iter().zip(&most).filter(|&(entry, &most)| is_number(entry) && most > 1).map(|(entry, &least)| Thing { byte: entry.byte as usize, bits: 255, least });
    bits.chain(amounts).collect::<BTreeSet<_>>().into_iter().collect()
}

/// Which rooms to lend in for so many frames, and whether only to look. Looks at all rooms and whole pieces have had equal frames in the end; of the pieces
/// every other one is for a room from which an end was dreamt that isn't sure yet, or not what it takes, the rest for rooms where dreams left a mark. Of each kind those asked least
/// first, then those played longest. awake: the rooms where somebody could begin.
pub fn to_ask(world: &World, awake: &[Point], frames: u64) -> Vec<(Point, bool)> {
    let (mut pieces, mut looks): (FxHashMap<Point, usize>, FxHashMap<Point, usize>) = Default::default();
    world.lendings.iter().for_each(|lending| *if lending.looked { &mut looks } else { &mut pieces }.entry(lending.room).or_default() += 1);
    let least_asked = |rooms: BTreeSet<Point>, asked: &FxHashMap<Point, usize>| {
        let mut rooms: Vec<Point> = rooms.into_iter().filter(|room| awake.contains(room)).collect();
        rooms.sort_by_key(|room| (asked.get(room).copied(), std::cmp::Reverse(world.archive.played.get(room))));
        rooms
    };
    let unsure = least_asked(open_ends(world).filter(|(_, dreamt)| !dreamt.is_sure() || dreamt.doubted().any(|thing| dreamt.needs(&thing).is_none())).flat_map(|(_, dreamt)| &dreamt.from).copied().collect(), &pieces);
    let askings = world.lendings.iter().map(|lending| (lending.room, &lending.left)).chain(world.dreams.iter().map(|dream| (dream.room, &dream.left)));
    let marked = least_asked(askings.filter(|(_, marks)| !marks.is_empty()).map(|(room, _)| room).collect(), &pieces);
    let mut to_look = least_asked(world.archive.played.keys().copied().collect(), &looks).into_iter();
    let (mut unsure, mut marked) = (unsure.iter().cycle(), marked.iter().cycle());
    let spent = |looked: bool| world.lendings.iter().filter(|lending| lending.looked == looked).map(|lending| lending.frames).sum::<u64>();
    let (mut looking, mut in_pieces, mut left) = (spent(true), spent(false), frames);
    let mut asked = Vec::new();
    while left > 0 {
        let turns = if asked.len() % 2 == 0 { [&mut unsure, &mut marked] } else { [&mut marked, &mut unsure] };
        let next = if in_pieces > looking { None } else { turns.into_iter().find_map(Iterator::next) };
        let (room, price) = match next {
            Some(room) => { in_pieces += A_PIECE; ((*room, false), A_PIECE) }
            None => { let Some(room) = to_look.next() else { break }; looking += A_LOOK; ((room, true), A_LOOK) }
        };
        asked.push(room);
        left = left.saturating_sub(price);
    }
    asked
}

/// Of these things those that a sure end dreamt from this room may only seem to take.
pub fn doubted(world: &World, room: Point, things: &[Thing]) -> Vec<Thing> {
    let doubted = open_ends(world).filter(|(_, dreamt)| dreamt.from.contains(&room)).flat_map(|(_, dreamt)| dreamt.doubted());
    doubted.filter(|thing| things.contains(thing)).collect::<BTreeSet<_>>().into_iter().collect()
}

/// The supplies that no dream took on its way to an end. By all of them few tries would compare, and finding the ways would take twenty times as long.
fn spare(world: &World) -> BTreeSet<usize> {
    let taken: BTreeSet<usize> = world.ends.values().flat_map(|end| &end.took).flatten().map(|thing| thing.byte).collect();
    let hoard = &world.archive.hoard;
    hoard.of(Kind::Proven).map(|k| hoard.0[k].byte as usize).filter(|byte| !taken.contains(byte)).collect()
}

pub fn ways(world: &World) -> Ways {
    Ways::new(&world.roads, spare(world))
}

/// What to do at last, and in which rooms, for who lacks these for an end: win one of them, or go through to the end.
fn last_steps(world: &World, end: &Dreamt, lacked: &BTreeSet<Thing>, fetches: bool) -> LastSteps {
    let numbers = |rooms: Vec<Point>| rooms.into_iter().filter_map(|room| world.rooms.get(&room).copied()).collect::<Vec<u32>>();
    if !fetches {
        return numbers(end.from.iter().copied().collect()).into_iter().map(|room| (room, None)).collect();
    }
    let hoard = &world.archive.hoard;
    let where_won = |thing: &Thing| {
        let gained = numbers(world.gained_in(thing).into_keys().collect());
        let entry = hoard.position(thing.byte as u32, thing.bits).map(|k| hoard.0[k]);
        let wins = entry.map_or_else(|| vec![To::Won(thing.byte, thing.bits)], |entry| won(&entry, thing.bits).collect()); // as World::tried tells them
        wins.into_iter().flat_map(|won| gained.iter().copied().chain(world.roads.won_from(won)).map(move |room| (room, Some(won))).collect::<Vec<_>>()).collect::<Vec<_>>()
    };
    // An amount comes last: it is used up on the way to the rest.
    let lacks_but_amounts = lacked.iter().all(Thing::is_amount);
    lacked.iter().filter(|thing| lacks_but_amounts || !thing.is_amount()).flat_map(where_won).collect()
}

/// Asleep or awake.
pub struct Walker {
    pub id: Id,
    /// How many tries she is away from the end, or from winning what she lacks
    pub price: u64,
}

/// Those who lack the same for an end.
#[derive(Default)]
pub struct Crowd {
    pub saves: Vec<Walker>,
    /// The price from every room, by the ways of who is nearest: by those of two who hold different things the same room is not as near
    far: Arc<Far>,
    /// What the nearest holds
    held: Holding,
}

/// Who goes toward an end, by what they lack for it, and how many more know no way. Who lacks more than another who has a way stays; but too little of an
/// amount only makes it less likely, so that who lacks nothing else goes on as well.
pub fn crowds(world: &World, end: &Dreamt, takes: &[Thing], ways: &mut Ways) -> (BTreeMap<Errand, Crowd>, usize) {
    let (hoard, kills) = (&world.archive.hoard, kills(world));
    let mut kinds: Vec<(Kin, Vec<(Id, u32)>)> = Vec::new();
    let mut numbers: FxHashMap<Kin, usize> = FxHashMap::default();
    let mut number_of: FxHashMap<&[u8], usize> = FxHashMap::default(); // saves are many, what they hold is mostly the same
    for (id, save) in world.archive.with_sleepers() {
        let Some(&room) = save.place.room().and_then(|room| world.rooms.get(&room)) else { continue };
        let number = *number_of.entry(&save.visit.held).or_insert_with_key(|held| {
            let kind = (lacks(takes, &holds(takes, hoard, held)), holding(hoard, &kills, held));
            *numbers.entry(kind).or_insert_with_key(|kind| {
                kinds.push((kind.clone(), Vec::new()));
                kinds.len() - 1
            })
        });
        kinds[number].1.push((id, room));
    }
    kinds.sort_by_key(|((lacked, _), _)| lacked.len());
    let (mut crowds, mut lost): (BTreeMap<Errand, Crowd>, usize) = (BTreeMap::new(), 0);
    for ((lacked, holding), saves) in &kinds {
        let goes_on = lacked.iter().all(Thing::is_amount);
        let fetches = !lacked.is_empty() && !crowds.iter().any(|((less, _), crowd)| less.len() < lacked.len() && less.is_subset(lacked) && !crowd.saves.is_empty());
        let mut know_no_way = saves.clone();
        for fetches in [false, true].into_iter().filter(|&errand| if errand { fetches } else { goes_on }) {
            let far = ways.find(&last_steps(world, end, lacked, fetches), holding);
            know_no_way.retain(|(_, room)| !far.contains_key(room));
            let crowd = crowds.entry((lacked.clone(), fetches)).or_default();
            let walkers: Vec<Walker> = saves.iter().filter_map(|&(id, room)| Some(Walker { id, price: *far.get(&room)? })).collect();
            let nearest = |walkers: &[Walker]| walkers.iter().map(|walker| walker.price).min().unwrap_or(u64::MAX);
            if nearest(&walkers) < nearest(&crowd.saves) {
                (crowd.far, crowd.held) = (far, holding.clone());
            }
            crowd.saves.extend(walkers);
        }
        lost += if goes_on || fetches { know_no_way.len() } else { 0 };
    }
    (crowds, lost)
}

/// What a try toward a goal went for.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Aim {
    pub end: Point,
    /// For it, of what dreams took there
    pub lacks: Vec<Thing>,
    /// Whether she went to win some of that, not to the end itself
    pub fetches: bool,
    /// How many tries her way was reckoned to cost
    pub price: u64,
    /// Of them, how many more than the nearest of those who go for the same
    pub beyond: u64,
}

/// A save that goes, and how often it was tried when that was found.
#[derive(Clone, Copy)]
pub struct Goer {
    pub id: Id,
    /// Without a boss's health
    pub place: Place,
    pub price: u64,
    pub tries: u64,
    /// Inside the room: as in Steps, u32::MAX where nobody knows
    pub steps: u32,
}

impl Goer {
    pub fn of(id: Id, save: &Save, price: u64, steps: &Steps) -> Self {
        let place = save.place.without_health();
        Goer { id, place, price, tries: save.tries, steps: steps.get(&place).copied().unwrap_or(u32::MAX) }
    }
}

/// By spot: how many tries, one after another, led from it to the next room on the way
pub type Steps = FxHashMap<Place, u32>;

/// The spots between which tries went that left a save which still lives.
struct Went {
    /// From a room to another
    out: BTreeMap<(u32, u32), BTreeSet<Place>>,
    /// To each spot, from others of its room
    inside: FxHashMap<Place, BTreeSet<Place>>,
}

impl Went {
    fn of(world: &World) -> Self {
        let mut went = Went { out: BTreeMap::new(), inside: FxHashMap::default() };
        let number = |place: &Place| place.room().and_then(|room| world.rooms.get(&room)).copied();
        for (_, save) in world.archive.with_sleepers() {
            let from = save.came_in.as_ref().and_then(|entrance| entrance.from);
            if let Some((from, room, to)) = from.and_then(|from| Some((from, number(&from)?, number(&save.place)?))) {
                went.out.entry((room, to)).or_default().insert(from);
            }
            if let Some(parent) = world.archive.find(save.parent).filter(|parent| parent.place.room() == save.place.room()) {
                went.inside.entry(save.place.without_health()).or_default().insert(parent.place.without_health());
            }
        }
        went
    }

    /// next: the rooms a way leads to from each.
    fn steps(&self, mut next: impl FnMut(u32) -> BTreeSet<u32>) -> Steps {
        let mut leads: FxHashMap<u32, BTreeSet<u32>> = FxHashMap::default();
        let on_way = self.out.iter().filter(|((from, to), _)| leads.entry(*from).or_insert_with(|| next(*from)).contains(to));
        let mut coming: VecDeque<(Place, u32)> = on_way.flat_map(|(_, spots)| spots).map(|&spot| (spot, 1)).collect();
        let mut steps = Steps::default();
        while let Some((spot, count)) = coming.pop_front() {
            if let hash_map::Entry::Vacant(new) = steps.entry(spot) {
                new.insert(count);
                coming.extend(self.inside.get(&spot).into_iter().flatten().map(|&from| (from, count + 1)));
            }
        }
        steps
    }
}

pub struct Party {
    pub lacks: BTreeSet<Thing>,
    /// Goes to win that first
    pub fetches: bool,
    /// As in Crowd
    pub far: Arc<Far>,
    /// Each save's part of the turns, but for the half that is the front's
    pub turns: Vec<(Goer, u64)>,
    pub steps: Steps,
}

/// Who goes toward a sure end.
pub struct Going {
    pub end: Point,
    pub takes: Vec<Thing>,
    /// Where dreams came to it from, and what the last step from there cost all who tried
    pub doors: BTreeMap<Point, u64>,
    pub parties: Vec<Party>,
    /// How many more know no way
    pub lost: usize,
}

/// weight: any save's.
pub fn going(world: &World, weight: &dyn Fn(&Save) -> u64) -> Vec<Going> {
    let (mut ways, went) = (ways(world), Went::of(world));
    sure_ends(world).map(|(end, dreamt)| {
        let takes = dreamt.takes();
        let through = ways.find(&last_steps(world, dreamt, &BTreeSet::new(), false), &Holding::default());
        let doors = dreamt.from.iter().filter_map(|room| Some((*room, *through.get(world.rooms.get(room)?)?))).collect();
        let (crowds, lost) = crowds(world, dreamt, &takes, &mut ways);
        let party = |((lacks, fetches), Crowd { saves, far, held }): (Errand, Crowd)| {
            let last = last_steps(world, dreamt, &lacks, fetches);
            let steps = went.steps(|from| ways.next(&last, from, &held));
            let goers = saves.into_iter().map(|Walker { id, price }| {
                let save = world.archive.find(id).expect("of the archive");
                (Goer::of(id, save, price, &steps), weight(save))
            });
            Party { turns: turns(goers.collect()), lacks, fetches, far, steps }
        };
        Going { end, takes, doors, parties: crowds.into_iter().filter(|(_, crowd)| !crowd.saves.is_empty()).map(party).collect(), lost }
    }).collect()
}

/// Equal for ever wider rings around the nearest, each twice as wide as the one before, if the nearest are stuck: a price is a guess, lowest where nobody like
/// her has tried yet. By what a save is beyond the nearest, not by the whole price: the last step may cost all of them so much that no walk shows beside it.
fn turns(saves: Vec<(Goer, u64)>) -> Vec<(Goer, u64)> {
    let least = saves.iter().map(|(goer, _)| goer.price).min().unwrap_or(0);
    let ring = |goer: &Goer| (goer.price - least).max(1).ilog2();
    let mut rings: BTreeMap<u32, u64> = BTreeMap::new();
    saves.iter().for_each(|(goer, weight)| *rings.entry(ring(goer)).or_default() += weight);
    let turns = |goer: &Goer, weight: u64| (((1u64 << 40) as f64 * weight as f64 / (rings.len() as u64 * rings[&ring(goer)]) as f64) as u64).max(1);
    saves.into_iter().map(|(goer, weight)| { let turns = turns(&goer, weight); (goer, turns) }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Entrance;
    use crate::counts::Entry;
    use crate::dreams::{Boss, Dream};
    use crate::keep::Visit;
    use crate::lend::Lending;
    use crate::world::Tried;
    use crate::packed::Packed;

    const HIS: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const HERS: Thing = Thing { byte: 1, bits: 2, least: 2 };
    const START: Point = [0, 0];
    const HIS_ROOM: Point = [2, 0];
    const HER_ROOM: Point = [7, 7];
    const STATUES: Point = [1, 0];
    const BEHIND: Point = [9, 9];

    /// His kill is won in HIS_ROOM, hers in HER_ROOM; roads lead there and to the statues from START, where the saves stand, by number from 1.
    fn world(saves: &[[u8; 3]]) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        let hoard = vec![entry(0, 1, Kind::Item), entry(0, 128, Kind::Item), entry(1, 2, Kind::Unsure), entry(2, 255, Kind::Proven)];
        world.archive.rehoard(Hoard(hoard), Vec::new());
        world.bosses = vec![Boss { room: HIS_ROOM, health: 9, death: vec![(0, 1, 1)] }, Boss { room: HER_ROOM, health: 9, death: vec![(1, 2, 2)] }];
        world.rooms = FxHashMap::from_iter([(START, 0), (STATUES, 1), (HIS_ROOM, 2), (HER_ROOM, 3)]);
        world.roads.tried(0, &Holding::default());
        [1, 2, 3].into_iter().for_each(|to| world.roads.came(0, &Holding::default(), To::Room(to)));
        for (id, memory) in (1..).zip(saves) {
            let place = Place::Scroll { room: START, cell: [id as i64, 0], health: None };
            let visit = Visit { held: world.archive.hoard.held(memory), length: 1 };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id), came_in: None, state: Packed::default() });
        }
        world
    }

    fn dream(world: &mut World, took: &[Thing], times: usize) {
        for _ in 0..times {
            let lending = Lending { room: STATUES, looked: false, doubted: Vec::new(), left: vec![(0, 1, 1)], ends: vec![End { room: BEHIND, took: took.to_vec(), without: None }], frames: 0, seed: 0 };
            dreamt(&mut world.ends, STATUES, &lending.ends, false);
            world.lendings.push(lending);
        }
    }

    /// Each with the price of her way: who goes to the end lacking nothing, and who fetches.
    fn goers(world: &World) -> [BTreeMap<u64, u64>; 2] {
        let parties: Vec<Party> = going(&world.for_who_goes(), &|_| 1).into_iter().flat_map(|going| going.parties).collect();
        [false, true].map(|fetches| parties.iter().filter(|party| party.fetches == fetches).flat_map(|party| &party.turns).map(|(goer, _)| (goer.id.0, goer.price)).collect())
    }

    fn ids(goers: [BTreeMap<u64, u64>; 2]) -> [Vec<u64>; 2] {
        goers.map(|goers| goers.into_keys().collect())
    }

    #[test]
    fn who_holds_all_goes_there_and_who_lacks_a_kill_where_it_is_won() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        world.roads.tried(1, &Holding::default());
        world.roads.came(1, &Holding::default(), To::Won(0, 1));
        world.gained.entry((2, 255)).or_default().insert(START, 1);
        let steps = |lacked: &[Thing]| last_steps(&world, &world.ends[&BEHIND], &lacked.iter().copied().collect(), !lacked.is_empty()).into_iter().collect::<Vec<_>>();
        let (his, hers) = ([(1, Some(To::Won(0, 1))), (2, Some(To::Won(0, 1)))], (3, Some(To::Won(1, 2))));
        assert_eq!([steps(&[]), steps(&[HIS]), steps(&[HERS]), steps(&[HIS, HERS])], [vec![(1, None)], his.to_vec(), vec![hers], vec![his[0], his[1], hers]], "his was won once by a try from the statues");
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        assert_eq!([steps(&[amount]), steps(&[amount, HIS])], [vec![(0, Some(To::Won(2, 255)))], his.to_vec()], "she would use the amount up on her way to him");
    }

    /// Each of these holds so much, there.
    fn world_of(saves: &[([u8; 3], Point)]) -> World {
        let mut world = world(&saves.iter().map(|&(memory, _)| memory).collect::<Vec<_>>());
        dream(&mut world, &[HIS, HERS], 3);
        for ((id, save), &(_, room)) in world.archive.all_mut().zip(saves) {
            save.place = Place::Scroll { room, cell: [id.0 as i64, 0], health: None };
        }
        world
    }

    fn goers_of(saves: &[([u8; 3], Point)]) -> [Vec<u64>; 2] {
        ids(goers(&world_of(saves)))
    }

    #[test]
    fn who_holds_too_little_of_an_amount_goes_on_and_fills_up() {
        let of = |saves: &[[u8; 3]]| {
            let mut world = world(saves);
            dream(&mut world, &[HIS, Thing { byte: 2, bits: 255, least: 4 }], 3);
            world.gained.entry((2, 255)).or_default().insert(START, 1);
            ids(goers(&world))
        };
        assert_eq!(of(&[[1, 0, 3], [0, 0, 9]]), [vec![1], vec![1, 2]], "without the item she only fetches");
        assert_eq!(of(&[[1, 0, 3], [1, 2, 4]]), [vec![1, 2], vec![]], "nobody need fill up once one holds enough");
    }

    #[test]
    fn who_lacks_more_than_another_stays() {
        let of = |saves: &[[u8; 3]]| goers_of(&saves.iter().map(|&memory| (memory, START)).collect::<Vec<_>>());
        assert_eq!(of(&[[1, 0, 0], [0, 2, 0], [0, 0, 0]]), [vec![], vec![1, 2]]);
        assert_eq!(of(&[[1, 0, 0], [0, 2, 0], [1, 2, 0]]), [vec![3], vec![]], "one holds all: a second needn't fetch");
        assert_eq!(of(&[[0, 0, 0]]), [vec![], vec![1]]);
    }

    #[test]
    fn what_is_missing_is_told_by_how_much_is_held() {
        let world = world(&[]);
        let five = Thing { byte: 2, bits: 255, least: 5 };
        let of = |memory: &[u8]| holds(&[HERS, five], &world.archive.hoard, &world.archive.hoard.held(memory));
        assert_eq!([of(&[1, 3, 9]), of(&[1, 1, 5]), of(&[1, 2, 4])], [[2, 5], [0, 5], [2, 4]]);
        assert_eq!([lacks(&[HERS, five], &[2, 5]), lacks(&[HERS, five], &[0, 4])], [BTreeSet::new(), BTreeSet::from([HERS, five])]);
    }

    #[test]
    fn the_door_costs_what_all_who_began_there_paid_whatever_they_held() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        let doors = |world: &World| going(world, &|_| 1).remove(0).doors;
        assert_eq!(doors(&world), BTreeMap::from([(STATUES, 1)]));
        for held in [[1, 0, 0], [0, 2, 0], [0, 0, 0]] {
            world.tried(Tried { held: world.archive.hoard.held(&held), came: vec![STATUES], ..Tried::default() });
        }
        assert!(doors(&world)[&STATUES] > 3);
    }

    fn at(room: Point, cell: i64) -> Place {
        Place::Scroll { room, cell: [cell, 0], health: None }
    }

    /// Who is nearest of those who hold all, once each of these came from there into the room where it stands, and each of these from that save.
    fn nearest(world: &World, came: &[(u64, Place)], parents: &[(u64, u64)]) -> Vec<u64> {
        let mut world = world.clone();
        for (id, save) in world.archive.all_mut() {
            let from = came.iter().find(|(by, _)| *by == id.0).map(|&(_, from)| from);
            save.came_in = from.map(|from| Entrance { by: id, position: [0, 0], from: Some(from), state: Packed::default() });
            save.parent = Id(parents.iter().find(|(by, _)| *by == id.0).map_or(0, |&(_, parent)| parent));
        }
        let party = going(&world, &|_| 1).remove(0).parties.remove(0);
        let least = party.turns.iter().map(|(goer, _)| goer.steps).min();
        party.turns.iter().filter(|(goer, _)| Some(goer.steps) == least).map(|(goer, _)| goer.id.0).collect()
    }

    #[test]
    fn the_nearest_spot_is_one_from_which_somebody_went_on_her_way() {
        let weak = [0, 0, 0];
        let world = world_of(&[([1, 2, 0], START), ([1, 2, 0], START), ([1, 2, 0], START), (weak, STATUES), (weak, HIS_ROOM)]);
        let elsewhere = (5, at(START, 1));
        assert_eq!(nearest(&world, &[elsewhere, (4, at(START, 2))], &[]), [2], "whatever she held who went, but not whoever went elsewhere");
        assert_eq!(nearest(&world, &[elsewhere, (4, at(HIS_ROOM, 2))], &[]), [1, 2, 3], "she came in from another room");
        assert_eq!(nearest(&world, &[], &[]), [1, 2, 3], "nobody ever went");
    }

    #[test]
    fn if_nobody_stands_there_the_nearest_spot_is_by_the_tries_that_led_there_one_after_another() {
        let weak = [0, 0, 0];
        let world = world_of(&[([1, 2, 0], START), ([1, 2, 0], START), ([1, 2, 0], START), (weak, STATUES), (weak, START), (weak, START), (weak, HIS_ROOM)]);
        let nearest = |parents: &[(u64, u64)]| nearest(&world, &[(4, at(START, 5))], parents);
        assert_eq!(nearest(&[]), [1, 2, 3], "nobody knows how to get there");
        assert_eq!(nearest(&[(5, 2)]), [2]);
        assert_eq!(nearest(&[(5, 6), (6, 3), (3, 1)]), [3]);
        assert_eq!(nearest(&[(5, 6), (6, 5)]), [1, 2, 3], "round and round");
        assert_eq!(nearest(&[(5, 7), (7, 2)]), [1, 2, 3], "not by another room");
    }

    #[test]
    fn vain_tries_lengthen_the_way_for_who_compares_with_them() {
        let mut world = world(&[[1, 0, 1], [1, 0, 9], [0, 2, 0]]);
        dream(&mut world, &[HIS, HERS, Thing { byte: 2, bits: 255, least: 1 }], 3);
        let far = |world: &World| goers(world)[1].values().copied().collect::<Vec<_>>();
        assert_eq!(far(&world), [2, 2, 2], "one passage and one try to win");
        for _ in 0..99 {
            let vain = Tried { held: world.archive.hoard.held(&[1, 0, 1]), came: vec![START], ..Tried::default() };
            world.tried(vain);
        }
        assert_eq!(far(&world), [101, 101, 52], "the third holds no kill of theirs: the one like her came through");
    }

    #[test]
    fn who_lacks_an_item_learns_nothing_from_those_who_had_it() {
        let mut world = world(&[[1, 0, 0], [129, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 3);
        for memory in [[1, 0, 0], [129, 0, 0]] {
            for _ in 0..30 {
                let came = if memory[0] == 129 { vec![START, HER_ROOM] } else { vec![START] };
                world.tried(Tried { held: world.archive.hoard.held(&memory), came, ..Tried::default() });
            }
        }
        assert_eq!(goers(&world)[1], BTreeMap::from([(1, 18), (2, 3)]));
    }

    #[test]
    fn a_supply_tells_passages_apart_once_a_dream_took_it() {
        let mut world = world(&[]);
        dream(&mut world, &[HIS, HERS], 3);
        assert_eq!(spare(&world), BTreeSet::from([2]));
        dream(&mut world, &[Thing { byte: 2, bits: 255, least: 1 }], 1);
        assert!(spare(&world).is_empty(), "though most dreams did without it");
    }

    #[test]
    fn who_holds_all_but_knows_no_way_keeps_nobody_at_home() {
        let mut world = world_of(&[([1, 0, 0], START), ([1, 2, 0], HER_ROOM)]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1]]);
        assert_eq!(going(&world, &|_| 1)[0].lost, 1);
        world.roads.tried(3, &Holding::default());
        world.roads.came(3, &Holding::default(), To::Room(0));
        assert_eq!(ids(goers(&world)), [vec![2], vec![]]);
    }

    #[test]
    fn who_knows_no_way_is_counted() {
        let mut world = world(&[[1, 0, 0], [1, 0, 1]]);
        dream(&mut world, &[HIS, HERS], 3);
        world.rooms.remove(&HER_ROOM);
        assert!(ids(goers(&world)).iter().all(Vec::is_empty));
        let lost = going(&world.for_who_goes(), &|_| 1).into_iter().map(|going| (going.end, going.lost)).collect();
        assert!(told(&world, &lost)[0].ends_with("; 2 know no way"));
    }

    #[test]
    fn two_dreams_are_not_sure_and_a_room_somebody_stood_in_is_no_end() {
        let mut world = world(&[[1, 0, 0]]);
        dream(&mut world, &[HIS], 2);
        assert!(going(&world, &|_| 1).is_empty());
        dream(&mut world, &[HIS], 1);
        assert_eq!(ids(goers(&world)), [vec![1], vec![]]);
        world.rooms.insert(BEHIND, 4);
        assert!(going(&world, &|_| 1).is_empty() && told(&world, &BTreeMap::new()).is_empty());
    }

    #[test]
    fn what_new_buttons_do_without_is_not_taken() {
        let mut world = world(&[[1, 0, 0], [0, 2, 0]]);
        dream(&mut world, &[HIS, HERS], 2);
        assert!(doubted(&world, STATUES, &[HIS, HERS]).is_empty(), "not sure yet");
        dream(&mut world, &[HIS, HERS], 1);
        assert_eq!([doubted(&world, STATUES, &[HIS, HERS]), doubted(&world, STATUES, &[HIS]), doubted(&world, START, &[HIS])], [vec![HIS, HERS], vec![HIS], vec![]]);
        let mut came = |without, times| {
            for _ in 0..times {
                let ends = vec![End { room: BEHIND, took: vec![HIS, HERS], without }];
                dreamt(&mut world.ends, STATUES, &ends, true);
            }
            let end = &world.ends[&BEHIND];
            (end.takes(), [HIS, HERS].map(|thing| end.needs(&thing)))
        };
        assert_eq!(came(None, 4), (vec![HIS, HERS], [None, None]));
        assert_eq!(came(Some(HERS), 3), (vec![HIS, HERS], [None, None]), "three of four may be luck");
        assert_eq!(came(None, 1), (vec![HIS, HERS], [Some(true), None]));
        assert_eq!(came(Some(HERS), 2), (vec![HIS], [Some(true), Some(false)]));
        assert_eq!(ids(goers(&world)), [vec![1], vec![]], "who lacks only hers has all it takes");
    }

    #[test]
    fn what_three_dreams_did_without_is_not_taken_until_new_buttons_tell() {
        let mut world = world(&[[1, 0, 0], [0, 0, 0]]);
        dream(&mut world, &[HIS, HERS], 4);
        dream(&mut world, &[HERS], 2);
        let takes = |world: &World| world.ends[&BEHIND].takes();
        assert_eq!(takes(&world), [HIS, HERS], "of two one may be wrong");
        assert_eq!(ids(goers(&world)), [vec![], vec![1]], "she has his");
        dream(&mut world, &[HERS], 1);
        assert_eq!(takes(&world), [HERS]);
        assert_eq!(ids(goers(&world)), [vec![], vec![1, 2]]);
        let end = |without| End { room: BEHIND, took: vec![HIS, HERS], without };
        dreamt(&mut world.ends, STATUES, &vec![end(None); 5], true);
        assert_eq!(takes(&world), [HIS, HERS]);
    }

    #[test]
    fn an_amount_is_not_needed_because_all_came_with_it() {
        let mut world = world(&[]);
        dream(&mut world, &[], 3);
        let amount = Thing { byte: 2, bits: 255, least: 4 };
        dreamt(&mut world.ends, STATUES, &vec![End { room: BEHIND, took: vec![amount], without: None }; 5], true);
        assert_eq!(world.ends[&BEHIND].takes(), [], "nobody asked without it");
    }

    #[test]
    fn looks_and_pieces_get_equal_frames_and_unsure_ends_every_other_piece() {
        let mut world = world(&[]);
        world.archive.played = FxHashMap::from_iter([(START, 5), (HIS_ROOM, 9), (HER_ROOM, 1)]);
        let asked = |world: &World, frames| to_ask(world, &[START, HIS_ROOM, HER_ROOM, STATUES], frames);
        assert!(asked(&world, 0).is_empty());
        assert_eq!(asked(&world, 2 * A_LOOK), [(HIS_ROOM, true), (START, true)]);
        let lending = |room, looked, left, frames| Lending { room, looked, doubted: Vec::new(), left: if left { vec![(0, 1, 1)] } else { Vec::new() }, ends: Vec::new(), frames, seed: 0 };
        world.lendings.push(lending(HIS_ROOM, true, false, A_LOOK));
        world.lendings.push(lending(START, true, true, A_LOOK));
        assert_eq!(asked(&world, 1), [(START, false)], "dear as it is, a piece is due");
        world.lendings.push(lending(START, false, true, A_PIECE));
        assert_eq!(asked(&world, 1), [(HER_ROOM, true)]);
        world.lendings.push(lending(HER_ROOM, true, false, 4 * A_PIECE));
        dream(&mut world, &[HIS], 1);
        assert_eq!(asked(&world, 2 * A_PIECE), [(STATUES, false), (START, false)]);
        assert_eq!(to_ask(&world, &[START], A_PIECE), [(START, false)], "a room where nobody is awake takes nobody's turn");
    }

    #[test]
    fn a_mark_is_followed_up_whichever_way_of_dreaming_left_it() {
        let mut world = world(&[]);
        world.archive.played = FxHashMap::from_iter([(START, 5), (HIS_ROOM, 9)]);
        world.lendings.push(Lending { room: START, looked: true, doubted: Vec::new(), left: Vec::new(), ends: Vec::new(), frames: A_LOOK, seed: 0 });
        let asked = |world: &World| to_ask(world, &[START, HIS_ROOM], 1);
        assert_eq!(asked(&world), [(HIS_ROOM, true)]);
        world.dreams.push(Dream { room: START, both: true, left: vec![(0, 1, 1)], ..Dream::default() });
        assert_eq!(asked(&world), [(START, false)]);
    }

    /// Its byte 0 has the most of three numbers: an item that counts, of which his death leaves a bit, a proven supply, and one that nothing proved.
    fn with_numbers() -> World {
        let mut world = world(&[]);
        let number = |byte, kind| Entry { byte, mask: 255, kind };
        world.archive.rehoard(Hoard(vec![number(0, Kind::Item), number(1, Kind::Supply), number(2, Kind::Proven)]), Vec::new());
        for (id, held) in [(1, [3, 9, 5]), (2, [2, 9, 9])] {
            let visit = Visit { held: held.to_vec(), length: 1 };
            let place = Place::Scroll { room: START, cell: [0, 0], health: None };
            world.archive.offer(Id(id), Save { place, visit, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id), came_in: None, state: Packed::default() });
        }
        world
    }

    fn number(byte: usize, least: u8) -> Thing {
        Thing { byte, bits: 255, least }
    }

    #[test]
    fn of_every_number_the_most_is_lent_that_any_save_holds_asleep_or_awake() {
        let mut world = with_numbers();
        assert_eq!((world.archive.len(), world.archive.with_sleepers().count()), (1, 2));
        assert_eq!(to_lend(&world), [HIS, number(2, 9)], "his death leaves a bit of the one that counts");
        world.bosses.clear();
        assert_eq!(to_lend(&world), [number(0, 3), number(2, 9)]);
        world.archive.rehoard(Hoard(vec![Entry { byte: 2, mask: 255, kind: Kind::Item }]), vec![vec![1], vec![1]]);
        assert_eq!(to_lend(&world), [], "where one is all there is nothing could be taken back");
    }

    #[test]
    fn who_has_too_few_of_an_item_that_counts_goes_where_it_is_won() {
        let mut world = with_numbers();
        dream(&mut world, &[number(0, 4)], 3);
        assert_eq!(ids(goers(&world)), [vec![1, 2], vec![]], "nobody ever won it: they only go on as they are");
        world.tried(Tried { held: vec![3, 9, 5], came: vec![HIS_ROOM], won: vec![4, 0, 0], ..Tried::default() });
        assert_eq!(goers(&world)[1], BTreeMap::from([(1, 2), (2, 2)]), "and now also there: one try to his room, and one in it, where whoever tried won");
    }

    #[test]
    fn a_kill_is_held_whatever_its_byte_is_taken_for() {
        let hoard = |mask, kind| Hoard(vec![Entry { byte: 0, mask, kind }]);
        assert_eq!([value(&hoard(1, Kind::Unsure), &[1], 0), value(&hoard(255, Kind::Supply), &[129], 0), value(&hoard(1, Kind::Item), &[1], 1)], [1, 129, 0]);
    }

    #[test]
    fn every_ring_has_equal_turns() {
        let of = |saves: &[(u64, u64)]| {
            let goer = |beyond| Goer { id: Id(1), place: at(START, 0), price: 9 + beyond, tries: 0, steps: u32::MAX };
            turns(saves.iter().map(|&(beyond, weight)| (goer(beyond), weight)).collect()).into_iter().map(|(_, turns)| turns as f64 / (1u64 << 40) as f64).collect::<Vec<_>>()
        };
        let is = |turns: Vec<f64>, right: &[f64]| turns.len() == right.len() && turns.iter().zip(right).all(|(turns, right)| (turns - right).abs() < 1e-6);
        assert!(is(of(&[(0, 9), (4, 100), (3, 5), (7, 300)]), &[1.0 / 3.0, 1.0 / 12.0, 1.0 / 3.0, 0.25]));
        assert!(is(of(&[(0, 1), (9, 3), (1, 1)]), &[0.25, 0.5, 0.25]));
        assert!(of(&[]).is_empty());
    }
}
