//! Who goes toward a goal by a few plans. Each dream that came there gives one: bring to the room of its last step what it took. That shows what was enough, not the least, so how much of it to
//! insist on is drawn anew each turn, anything from nothing to all. The nearest who holds as much goes, and of several there anybody.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::dreams::Win;
use crate::goals::{Asks, Goal};
use crate::lend::Thing;
use crate::lines::Id;
use crate::place::{Place, Point};
use crate::world::World;

const AS_IT_IS: f64 = 0.5; // of a plan's turns. In the others one of its amounts is forgotten, each as often: the dream was lent it, and it may not have mattered

/// What one dream took to come to a goal, and the room where its last step began
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
struct Plan {
    door: u32,
    takes: BTreeSet<Thing>,
}

impl Plan {
    /// Of each dream that came to the end; two that took the same are one. None shows how a number is moved on, but play does (Steps): whoever stands there needs nothing else.
    fn all_to(world: &World, end: Point, goal: Goal) -> BTreeSet<Plan> {
        let door = |room: Point| world.rooms.get(&room).copied();
        let here = || door(end).map(|door| Plan { door, takes: BTreeSet::new() });
        let Goal::Stand(_) = goal else { return here().into_iter().collect() };
        let came = world.dreams.iter().flat_map(|dream| world.came(dream).filter(|came| came.room == end).map(move |came| (world.door(dream, came), came)));
        came.filter_map(|(room, came)| Some(Plan { door: door(room)?, takes: came.took.iter().copied().collect() })).collect()
    }

    /// As it is, and then without each of its amounts.
    fn and_doubted(&self) -> Vec<BTreeSet<Thing>> {
        let doubted = self.takes.iter().filter(|thing| thing.is_amount()).map(|forgotten| &self.takes - &[*forgotten].into());
        std::iter::once(self.takes.clone()).chain(doubted).collect()
    }
}

/// Who goes by each of the plans
#[derive(Default)]
pub struct Plans {
    roads: FxHashMap<u32, Road>,
    /// All that any plan asks for
    things: Vec<Win>,
    /// Of each plan as it is, and then with something forgotten
    plans: Vec<Vec<Checkpoints>>,
    /// Asks for nothing, for while nobody holds any of what the plans ask for
    open: Checkpoints,
    /// The byte whose number is the goal. None: the goal is a room
    number: Option<usize>,
}

impl Plans {
    /// end: the room the goal is in. savers: all, those in one who hold the same.
    pub fn of(world: &World, asks: &Asks, end: Point, goal: Goal, savers: &[Vec<(Id, &Save)>]) -> Self {
        let all = Plan::all_to(world, end, goal);
        let (beyond, number) = match goal { Goal::Stand(_) => (Some(end), None), Goal::Hold { what, .. } => (None, Some(what.byte)) };
        let doors: BTreeSet<u32> = all.iter().map(|plan| plan.door).collect();
        let steps: BTreeMap<u32, Steps> = doors.iter().map(|&door| (door, Steps::seen(world, door, number))).collect();
        let taken = all.iter().flat_map(|plan| &plan.takes).map(|thing| (thing.byte, thing.bits));
        let things: BTreeSet<Win> = taken.chain(steps.values().flat_map(|steps| steps.use_up.keys().map(|&byte| (byte, 255)))).collect();
        let mut plans = Plans { roads: roads_to(world, doors, beyond), things: things.into_iter().collect(), number, ..Plans::default() };
        let savers = plans.seen(world, asks, savers);
        let checkpoints = |plan: &Plan| plan.and_doubted().iter().map(|takes| Checkpoints::asking(takes, plan.door, &steps[&plan.door], &plans.things, &savers)).collect();
        plans.plans = all.iter().map(checkpoints).collect();
        plans.each().for_each(|checkpoints| checkpoints.join(&savers));
        plans
    }

    pub fn join(&mut self, world: &World, asks: &Asks, savers: &[Vec<(Id, &Save)>]) {
        let savers = self.seen(world, asks, savers);
        self.each().for_each(|checkpoints| checkpoints.join(&savers));
    }

    /// And the room that comes next on her way. None: nobody goes.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> Option<(Id, Option<Point>)> {
        let id = self.by_a_plan(&world.archive, dice).or_else(|| self.open.nearest_with(0, &world.archive, dice))?;
        let room = world.room_of(&world.archive.find(id)?.place)?;
        Some((id, self.roads.get(&room)?.next))
    }

    /// Each plan as often, but for the part of it that nobody holds.
    fn by_a_plan(&mut self, archive: &Archive, dice: &mut Dice) -> Option<Id> {
        while self.plans.iter().flatten().any(|checkpoints| !checkpoints.is_empty()) {
            let at = dice.below(self.plans.len() as u64) as usize;
            let (as_it_is, doubted) = self.plans[at].split_first_mut()?;
            let checkpoints = if doubted.is_empty() || dice.chance(AS_IT_IS) { as_it_is } else { &mut doubted[dice.below(doubted.len() as u64) as usize] };
            let insists_on = 1 + dice.below(ALL);
            if let Some(id) = checkpoints.nearest_with(insists_on, archive, dice) {
                return Some(id);
            }
        }
        None
    }

    pub fn is_empty(&self) -> bool {
        self.open.is_empty()
    }

    /// How many may be sent now, by one of them or another
    pub fn going(&self) -> usize {
        let by_plans = self.plans.iter().flatten().flat_map(Checkpoints::ids).collect::<BTreeSet<_>>().len();
        if by_plans == 0 { self.open.ids().count() } else { by_plans }
    }

    fn each(&mut self) -> impl Iterator<Item = &mut Checkpoints> {
        self.plans.iter_mut().flatten().chain([&mut self.open])
    }

    fn seen(&self, world: &World, asks: &Asks, savers: &[Vec<(Id, &Save)>]) -> Savers {
        let hoard = &world.archive.hoard;
        let hers = |(byte, bits): Win, held: &[u8]| { let much = hoard.of_byte(held, byte); if bits == 255 { much } else { u8::from(much & bits == bits) } };
        let holds = |alike: &Vec<(Id, &Save)>| { let held = asks.goes_with(hoard, alike[0].1); self.things.iter().map(|&thing| hers(thing, &held)).collect() };
        let all = (0..).zip(savers).flat_map(|(alike, those)| those.iter().filter_map(move |(id, save)| {
            let room = world.room_of(&save.place)?;
            Some(Saver { away: self.roads.get(&room).map(|road| road.away), room, to_go: to_go(save, self.number), alike, id: *id })
        }));
        let mut all: Vec<Saver> = all.collect();
        all.sort_by_key(|her| her.away);
        Savers { holds: savers.iter().map(holds).collect(), all }
    }
}

/// How many steps the number in her room still takes, if one is noted there. only: a byte, if no other number counts
fn to_go(save: &Save, only: Option<usize>) -> Option<u8> {
    let Place::Scroll { pushed: Some((moved, to_go)), .. } = save.place else { return None };
    only.is_none_or(|byte| moved.byte == byte).then_some(to_go)
}

/// The way on from a room, the shortest that tries have passed, and of as short ones the most used
struct Road {
    /// How many rooms it is to one where a last step begins
    away: u32,
    next: Option<Point>,
}

fn roads_to(world: &World, doors: BTreeSet<u32>, beyond: Option<Point>) -> FxHashMap<u32, Road> {
    let at: FxHashMap<u32, Point> = world.rooms.iter().map(|(at, room)| (*room, *at)).collect();
    let mut into: FxHashMap<u32, Vec<(u32, u64)>> = FxHashMap::default();
    world.roads.passed().for_each(|(from, to, times)| into.entry(to).or_default().push((from, times)));
    let mut roads: FxHashMap<u32, Road> = doors.iter().map(|&door| (door, Road { away: 0, next: beyond })).collect();
    let mut last = doors;
    for away in 1.. {
        let mut behind: BTreeMap<u32, (u64, Point)> = BTreeMap::new();
        for (&to, &(from, times)) in last.iter().filter_map(|to| Some((to, into.get(to)?))).flat_map(|(to, all)| all.iter().map(move |one| (to, one))) {
            if !roads.contains_key(&from) {
                behind.entry(from).and_modify(|most| *most = (times, at[&to]).max(*most)).or_insert((times, at[&to]));
            }
        }
        if behind.is_empty() { break }
        last = behind.keys().copied().collect();
        roads.extend(behind.into_iter().map(|(from, (_, next))| (from, Road { away, next: Some(next) })));
    }
    roads
}

/// A number in a room that savers were seen to move on
/// TODO by Jan 7, 2027: fights.rs reckons what a step uses too, from all tries, and five times as much in one room. Put that on the bench, and take it if it is no worse.
struct Steps {
    /// Of each amount, by its byte, what the one in the middle of those seen used up a step; none that it used nothing of
    use_up: BTreeMap<usize, f64>,
    /// For who hasn't begun
    from_the_start: u8,
}

impl Steps {
    fn seen(world: &World, door: u32, number: Option<usize>) -> Self {
        let there = |save: &Save| to_go(save, number).filter(|_| world.room_of(&save.place) == Some(door));
        let (hoard, archive) = (&world.archive.hoard, &world.archive);
        let moved_on = |after: &Save| {
            let (to_go, before) = (there(after)?, archive.find(after.parent)?);
            let steps = there(before)?.checked_sub(to_go).filter(|steps| *steps > 0)?;
            Some((before.visit.held.clone(), after.visit.held.clone(), steps))
        };
        let seen: Vec<_> = archive.saves().filter_map(|(_, save)| moved_on(save)).collect();
        let a_step = |byte: usize| middle(seen.iter().map(|(before, after, steps)| (f64::from(hoard.of_byte(before, byte)) - f64::from(hoard.of_byte(after, byte))) / f64::from(*steps)).collect());
        let amounts = world.roads.things.iter().filter(|(_, bits)| *bits == 255).map(|(byte, _)| *byte);
        Steps {
            use_up: amounts.filter_map(|byte| Some((byte, a_step(byte).filter(|much| *much > 0.0)?))).collect(),
            from_the_start: archive.saves().filter_map(|(_, save)| there(save)).max().unwrap_or(0),
        }
    }
}

fn middle(mut all: Vec<f64>) -> Option<f64> {
    all.sort_by(f64::total_cmp);
    let of = all.len();
    (of > 0).then(|| (all[of / 2] + all[(of - 1) / 2]) / 2.0)
}

/// As plans see them, the nearest first but for who knows no road, before all.
struct Savers {
    /// Of those who hold the same, how much of each thing that plans ask for; of an item 1 or 0
    holds: Vec<Vec<u8>>,
    all: Vec<Saver>,
}

struct Saver {
    /// None: nobody came from her room to a last one
    away: Option<u32>,
    room: u32,
    to_go: Option<u8>,
    /// Her place in Savers::holds
    alike: usize,
    id: Id,
}

/// How much of what is asked for she holds, by the thing she is shortest of: 0 to ALL
type Part = u64;
const ALL: Part = 1 << 32;

/// A plan's points on the road, one in each room, and who waits there. All ask for the same, since what the road between them uses up isn't known well: the dead are kept nowhere.
#[derive(Default)]
struct Checkpoints {
    door: u32,
    from_the_start: u8,
    /// By their places in Plans::things
    items: Vec<usize>,
    /// With what the plan takes of it, and what a step in the last room uses up
    amounts: Vec<(usize, f64, f64)>,
    /// By the rooms they are away. Without those who hold no more than somebody nearer. Some gone since
    waiting: BTreeMap<u32, BTreeMap<Reverse<Part>, Vec<Id>>>,
}

impl Checkpoints {
    fn asking(takes: &BTreeSet<Thing>, door: u32, steps: &Steps, things: &[Win], savers: &Savers) -> Self {
        let taken = |win: &Win| takes.iter().find(|thing| (thing.byte, thing.bits) == *win);
        let amount = |k: usize, win: &Win| (k, taken(win).map_or(0.0, |thing| thing.least.into()), steps.use_up.get(&win.0).copied().unwrap_or(0.0));
        let amounts = (0..).zip(things).filter(|(_, (_, bits))| *bits == 255).map(|(k, win)| amount(k, win)).filter(|(_, took, a_step)| took + a_step > 0.0).collect();
        let items = (0..).zip(things).filter(|(_, win)| win.1 != 255 && taken(win).is_some()).map(|(k, _)| k).collect();
        Checkpoints { door, from_the_start: steps.from_the_start, items, amounts, waiting: BTreeMap::new() }.without_what_nobody_brings(savers)
    }

    /// An item that nobody holds together with all else and some of each amount is a goal of its own: the rarest are left out until somebody does.
    fn without_what_nobody_brings(mut self, savers: &Savers) -> Self {
        let holders = |item: &usize| savers.all.iter().filter(|her| savers.holds[her.alike][*item] > 0).count();
        self.items.sort_by_cached_key(|item| Reverse(holders(item)));
        let commonest_held = |her: &Saver| self.items.iter().take_while(|item| savers.holds[her.alike][**item] > 0).count();
        let brought = savers.all.iter().filter(|her| self.part_of_amounts(her, &savers.holds[her.alike]) > 0).map(commonest_held).max();
        self.items.truncate(brought.unwrap_or(0));
        self
    }

    fn part_of_amounts(&self, her: &Saver, holds: &[u8]) -> Part {
        let steps = f64::from(her.to_go.filter(|_| her.room == self.door).unwrap_or(self.from_the_start));
        let parts = self.amounts.iter().map(|&(k, took, a_step)| (holds[k], took + steps * a_step)).filter(|(_, asked)| *asked > 0.0);
        parts.map(|(much, asked)| ((f64::from(much) / asked).min(1.0) * ALL as f64) as Part).min().unwrap_or(ALL)
    }

    fn join(&mut self, savers: &Savers) {
        for (away, her) in savers.all.iter().filter_map(|her| Some((her.away?, her))) {
            let holds = &savers.holds[her.alike];
            let part = if self.items.iter().all(|&item| holds[item] > 0) { self.part_of_amounts(her, holds) } else { 0 };
            let is_nearer = |those: &BTreeMap<Reverse<Part>, Vec<Id>>| those.first_key_value().is_some_and(|(Reverse(most), _)| *most >= part);
            if part > 0 && !self.waiting.range(..away).any(|(_, those)| is_nearer(those)) {
                self.waiting.entry(away).or_default().entry(Reverse(part)).or_default().push(her.id);
            }
        }
    }

    /// Anybody of the nearest who hold so much.
    fn nearest_with(&mut self, part: Part, archive: &Archive, dice: &mut Dice) -> Option<Id> {
        self.waiting.values_mut().find_map(|there| loop {
            let enough: Vec<u64> = there.range(..=Reverse(part)).scan(0, |sum, (_, ids)| { *sum += ids.len() as u64; Some(*sum) }).collect();
            if enough.is_empty() { return None }
            let at = dice.drawn(&enough);
            let (&hers, ids) = there.range_mut(..=Reverse(part)).nth(at)?;
            let at = dice.below(ids.len() as u64) as usize;
            if archive.find(ids[at]).is_some() { return Some(ids[at]) }
            ids.swap_remove(at);
            if ids.is_empty() { there.remove(&hers); }
        })
    }

    fn is_empty(&self) -> bool {
        self.waiting.values().all(BTreeMap::is_empty)
    }

    fn ids(&self) -> impl Iterator<Item = Id> + '_ {
        self.waiting.values().flat_map(BTreeMap::values).flatten().copied()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Hoard, Kind};
    use crate::dreams::{Dream, Move};
    use crate::goals::Goal;
    use crate::lend::End;
    use crate::roads::{Holding, To};
    use crate::turns::{who_goes, Toward};

    const KEY: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const ROPE: Thing = Thing { byte: 0, bits: 2, least: 1 };
    const FIVE: Thing = Thing { byte: 1, bits: 255, least: 5 };
    const DOOR: i64 = 1;

    /// Who, in which room, holds [the key 1 and the rope 2, missiles], so many shots still missing in the door, made by whose try
    type Her = (u64, i64, [u8; 2], Option<u8>, u64);

    fn dream(took: &[Thing]) -> Dream {
        Dream { room: [DOOR, 0], ends: vec![End { room: [0, 0], took: took.to_vec(), at: 1, through: vec![[DOOR, 0]] }], ..Dream::default() }
    }

    /// A road of four rooms; behind the door in the second is where three dreams came, each taking this.
    fn world(took: &[Thing], savers: &[Her]) -> World {
        let mut world = World::new(vec![0; 2], &[], 100);
        world.archive.rehoard(Hoard(vec![Entry { byte: 0, mask: 3, kind: Kind::Item }, Entry { byte: 1, mask: 255, kind: Kind::Proven }]), Vec::new());
        world.tally.see(&[3, 255]);
        world.rooms = [([DOOR, 0], 0), ([2, 0], 1), ([3, 0], 2), ([4, 0], 3)].into_iter().collect();
        world.roads.things = [(0, 1), (0, 2), (1, 255)].into();
        (1..3).for_each(|room| world.roads.came(room, &Holding::default(), To::Room(room - 1)));
        world.dreams = vec![dream(took); 3];
        for &(id, room, held, missing, parent) in savers {
            let place = Place::Scroll { room: [room, 0], cell: [id as i64, 0], pushed: missing.map(|to_go| (Move::down(9), to_go)) };
            assert!(world.archive.offer(Id(id), Save { parent: Id(parent), ground: Id(id), ..Save::there(place, held.to_vec()) }));
        }
        world
    }

    /// Each one's part of the turns by plans
    fn turns(toward: &mut Toward, world: &World) -> BTreeMap<u64, f64> {
        let (mut dice, mut turns) = (Dice::new(&[1]), BTreeMap::new());
        (0..4000).for_each(|_| *turns.entry(toward.by_a_plan(world, &mut dice).unwrap().0.0).or_default() += 1.0 / 4000.0);
        turns
    }

    fn are(turns: &BTreeMap<u64, f64>, right: &[(u64, f64)]) -> bool {
        turns.keys().copied().eq(right.iter().map(|(id, _)| *id)) && right.iter().all(|(id, part)| (turns[id] - part).abs() < 0.03)
    }

    fn goes(world: &World) -> BTreeMap<u64, f64> {
        turns(&mut who_goes(world)[0], world)
    }

    /// Half the turns are by the plan as it is. The others forget the missiles: whoever stands at the door has those.
    #[test]
    fn a_dream_came_through_with_five_missiles_and_the_nearest_who_holds_five_goes() {
        let empty_handed = (1, DOOR, [0, 0], None, 0);
        let with = |missiles| (2, 2, [0, missiles], None, 0);
        let rich = (3, 3, [0, 200], None, 0);
        let turns = goes(&world(&[FIVE], &[empty_handed, with(5), rich]));
        assert!(are(&turns, &[(1, 0.5), (2, 0.5)]), "{turns:?}");
        let turns = goes(&world(&[FIVE], &[empty_handed, with(4), rich]));
        assert!(are(&turns, &[(1, 0.5), (2, 0.4), (3, 0.1)]), "four of five is four fifths: {turns:?}");
    }

    /// Savers were seen to shoot, one missile for each.
    #[test]
    fn the_shots_already_in_the_door_count() {
        let (whole, two_in, four_in) = ((1, DOOR, [1, 3], Some(5), 0), (2, DOOR, [1, 1], Some(3), 1), (3, DOOR, [1, 1], Some(1), 0));
        let rich = (4, 2, [1, 200], None, 0);
        let turns = goes(&world(&[KEY], &[whole, two_in, four_in, rich]));
        // To insist on up to a third all three will do, up to three of five the first and the last
        assert!(are(&turns, &[(1, 0.11 + 0.13), (2, 0.11), (3, 0.11 + 0.13 + 0.4)]), "{turns:?}");
    }

    #[test]
    fn who_lacks_the_key_is_not_sent_unless_nobody_could_bring_it() {
        let savers = |key| [(1, DOOR, [0, 9], None, 0), (2, 3, [key, 9], None, 0)];
        assert!(are(&goes(&world(&[KEY], &savers(1))), &[(2, 1.0)]));
        assert!(are(&goes(&world(&[KEY], &savers(0))), &[(1, 1.0)]), "to fetch it is a goal of its own");
    }

    /// Two amounts, so that with either forgotten the other is still asked for
    #[test]
    fn while_nobody_holds_any_of_it_whoever_is_nearest_goes_and_is_told() {
        let mut world = world(&[Thing { byte: 0, bits: 255, least: 5 }, FIVE], &[(1, 2, [0, 0], None, 0), (2, 3, [0, 0], None, 0)]);
        world.archive.hoard.0[0].mask = 255;
        assert!(are(&goes(&world), &[(1, 1.0)]));
        assert_eq!(who_goes(&world)[0].going_by_plans(), 1);
    }

    #[test]
    fn what_fewest_hold_is_left_out_if_nobody_brings_all() {
        let savers = [(1, DOOR, [2, 9], None, 0), (2, 2, [1, 9], None, 0), (3, 3, [1, 9], None, 0)];
        assert!(are(&goes(&world(&[KEY, ROPE], &savers)), &[(2, 1.0)]), "two hold the key, one the rope");
    }

    /// Half the turns are by the plan as it is, and the key is no part of it while nobody has both. The others forget the missiles.
    #[test]
    fn whoever_has_the_key_and_no_missile_does_not_bring_it() {
        let savers = [(1, DOOR, [1, 0], None, 0), (2, 2, [0, 5], None, 0)];
        let turns = goes(&world(&[KEY, FIVE], &savers));
        assert!(are(&turns, &[(1, 0.5), (2, 0.5)]), "{turns:?}");
    }

    /// One dream took the key, two took missiles: half the turns are by the first, and a quarter each by the other as it is and without the missiles.
    #[test]
    fn what_different_dreams_took_has_as_many_turns_however_many_they_are() {
        let mut world = world(&[FIVE], &[(1, DOOR, [1, 0], None, 0), (2, DOOR, [0, 5], None, 0)]);
        world.dreams[0] = dream(&[KEY]);
        let turns = goes(&world);
        assert!(are(&turns, &[(1, 0.5 + 0.125), (2, 0.25 + 0.125)]), "{turns:?}");
    }

    /// Two shots took one missile each, a third nine: one each is reckoned, and all have enough.
    #[test]
    fn a_shot_is_reckoned_at_what_the_one_in_the_middle_took() {
        let savers = [(1, DOOR, [1, 20], Some(5), 0), (2, DOOR, [1, 19], Some(4), 1), (3, DOOR, [1, 18], Some(3), 2), (4, DOOR, [1, 9], Some(2), 3)];
        let turns = goes(&world(&[KEY], &savers));
        assert!(are(&turns, &[(1, 0.25), (2, 0.25), (3, 0.25), (4, 0.25)]), "{turns:?}");
    }

    #[test]
    fn who_is_made_since_goes_at_once_and_whoever_is_gone_no_more() {
        let savers = [(1, DOOR, [0, 1], None, 0), (2, 2, [0, 5], None, 0), (3, DOOR, [0, 5], None, 0)];
        let mut toward = who_goes(&world(&[FIVE], &savers[..2])).remove(0);
        toward.join(&world(&[FIVE], &savers), &[Id(3)], true);
        let now = turns(&mut toward, &world(&[FIVE], &savers));
        assert!(are(&now, &[(1, 0.05 + 0.25), (3, 0.45 + 0.25)]), "{now:?}");
        let now = turns(&mut toward, &world(&[FIVE], &savers[1..2]));
        assert!(are(&now, &[(2, 1.0)]), "{now:?}");
    }

    #[test]
    fn she_knows_the_room_that_comes_next() {
        let world = world(&[KEY], &[(1, 3, [1, 0], None, 0)]);
        let aim = who_goes(&world)[0].by_a_plan(&world, &mut Dice::new(&[1])).unwrap().1;
        assert_eq!((aim.end, aim.next), ([0, 0], Some([2, 0])));
    }

    #[test]
    fn of_two_roads_as_short_she_takes_the_one_most_used() {
        let mut world = world(&[KEY], &[(1, 3, [1, 0], None, 0)]);
        [(2, 1), (2, 3), (3, 0)].into_iter().for_each(|(from, to)| world.roads.came(from, &Holding::default(), To::Room(to)));
        assert_eq!(who_goes(&world)[0].by_a_plan(&world, &mut Dice::new(&[1])).unwrap().1.next, Some([2, 0]), "two tries went there, one to the other");
    }

    #[test]
    fn toward_a_number_goes_whoever_lasts_for_what_is_left_of_it() {
        let world = world(&[KEY], &[(1, DOOR, [0, 9], Some(10), 0), (2, DOOR, [0, 4], Some(8), 1)]);
        let (turns, going) = toward_the_number(&world);
        // 9 missiles for 10 steps at 2.5 each: 0.36. The other 4 for 8: 0.2
        assert!(are(&turns, &[(1, (0.1 + 0.16) / 0.36), (2, 0.1 / 0.36)]), "{turns:?}");
        assert_eq!(going, 2);
    }

    /// She moved on another number of the room, and has all of this one before her.
    #[test]
    fn what_is_left_of_another_number_says_nothing() {
        let another = Place::Scroll { room: [DOOR, 0], cell: [3, 0], pushed: Some((Move::down(8), 1)) };
        let mut world = world(&[KEY], &[(1, DOOR, [0, 9], Some(10), 0), (2, DOOR, [0, 4], Some(8), 1)]);
        assert!(world.archive.offer(Id(3), Save { ground: Id(3), ..Save::there(another, vec![0, 9]) }));
        let (turns, _) = toward_the_number(&world);
        assert!((turns[&1] - turns[&3]).abs() < 0.03, "{turns:?}");
    }

    fn toward_the_number(world: &World) -> (BTreeMap<u64, f64>, usize) {
        let number = Goal::Hold { what: Entry { byte: 9, mask: 255, kind: Kind::Down }, least: 9, only_in: Some([DOOR, 0]), from: None };
        let savers: Vec<_> = world.archive.saves().map(|one| vec![one]).collect();
        let mut plans = Plans::of(world, &Asks::default(), [DOOR, 0], number, &savers);
        let (mut dice, mut turns) = (Dice::new(&[1]), BTreeMap::new());
        (0..4000).for_each(|_| *turns.entry(plans.pick(world, &mut dice).unwrap().0.0).or_default() += 1.0 / 4000.0);
        (turns, plans.going())
    }
}
