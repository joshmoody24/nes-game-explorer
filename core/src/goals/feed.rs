//! Scratch, on this branch alone: what wishes.rs needs, read out of a stored run. Its file says what tries held by doublings, and what they took not at all: that is seen from the savers
//! whose parent is kept.
use super::*;
use crate::fights::numbers;
use crate::roads::To;
use crate::wishes::{is_enough, worth_taking, After, Much, Step as Taken, Wish};

/// So a hit that takes 1.39 takes that.
pub const UNIT: u32 = 256;

pub struct Fed {
    pub goal: Goal,
    pub things: Vec<Win>,
    /// The numbers of the room she stands in come after the things
    pub numbers: BTreeMap<u32, Vec<Entry>>,
    pub first: Vec<Wish>,
    pub into: FxHashMap<u32, Vec<Taken>>,
    pub most: Much,
    pub told: String,
}

type Seen = (Vec<Much>, Vec<Vec<i64>>);

fn middle(mut those: Vec<i64>) -> i64 {
    those.sort_unstable();
    let last = those.len() - 1;
    (those[last / 2] + those[last.div_ceil(2)]) / 2
}

fn least_of(those: &[Much]) -> Much {
    those.iter().skip(1).fold(those[0].clone(), |least, one| least.iter().zip(one).map(|(one, other)| *one.min(other)).collect())
}

impl Fed {
    /// How much a save holds of all this
    pub fn much(&self, world: &World, room: u32, held: &[u8]) -> Much {
        much(&self.things, &self.numbers, self.most.len(), world, room, held)
    }
}

fn much(things: &[Win], numbers: &BTreeMap<u32, Vec<Entry>>, width: usize, world: &World, room: u32, held: &[u8]) -> Much {
    let hoard = &world.archive.hoard;
    let of_things = things.iter().map(|&(byte, bits)| u32::from(hoard.of_byte(held, byte) & bits) * UNIT);
    let of_room = numbers.get(&room).into_iter().flatten().map(|number| u32::from(hoard.much(held, number)) * UNIT);
    let mut all: Vec<u32> = of_things.chain(of_room).collect();
    all.resize(width, 0);
    all.into()
}

/// Of each goal.
pub fn fed(world: &World) -> Vec<Fed> {
    let hoard = &world.archive.hoard;
    let wanted: Ends = ends_wanted(world).collect();
    let mut points: Vec<Point> = vec![Point::default(); world.rooms.values().max().map_or(0, |last| *last as usize + 1)];
    world.rooms.iter().for_each(|(&at, &room)| points[room as usize] = at);
    let of_rooms: BTreeMap<u32, Vec<(Entry, u8, &Pushed)>> = world.rooms.iter().map(|(&at, &room)| (room, numbers(&world.pushed, hoard, at).map(|(k, one, end)| (hoard.0[k], end, one)).collect::<Vec<_>>())).filter(|(_, those)| !those.is_empty()).collect();
    searches(world).into_iter().map(|(end, search)| {
        let asks = &search.asks;
        let goal = asks.last.iter().find_map(|way| way.moves).unwrap_or(Goal::Stand(end));
        let dreams: Vec<(Point, &Vec<Thing>)> = wanted[&end].from.values().flatten().map(|came| (came.door, &came.took)).collect();
        let took: BTreeSet<Win> = dreams.iter().flat_map(|(_, took)| took.iter().map(|thing| (thing.byte, thing.bits))).collect();
        let things: Vec<Win> = asks.things.union(&took).copied().collect();
        let numbers: BTreeMap<u32, Vec<Entry>> = of_rooms.iter().map(|(&room, those)| (room, those.iter().map(|one| one.0).collect::<BTreeSet<_>>().into_iter().collect())).collect();
        let width = things.len() + numbers.values().map(Vec::len).max().unwrap_or(0);
        let slot = |room: u32, number: &Entry| things.len() + numbers[&room].iter().position(|its| its == number).expect("listed");
        // What a room's numbers are for who comes in, where no saver shows it
        let at_first = |room: u32| -> Vec<u32> { (things.len()..width).map(|k| {
            let Some(number) = numbers.get(&room).and_then(|those| those.get(k - things.len())) else { return 0 };
            let moves = Goal::Hold { what: *number, least: of_rooms[&room].iter().filter(|one| one.0 == *number).map(|one| one.1).max().unwrap_or(0), only_in: Some(points[room as usize]) };
            u32::from(moves.least().saturating_sub(fight(world, moves, None).map_or(0, |way| way.last.upto))) * UNIT
        }).collect() };

        let mut seen: FxHashMap<(u32, To), FxHashMap<Holding, Seen>> = FxHashMap::default();
        let mut most = vec![0; width];
        for (id, save) in world.archive.saves() {
            let Some(room) = world.room_of(&save.place) else { continue };
            let has = much(&things, &numbers, width, world, room, &save.visit.held);
            most.iter_mut().zip(&has).for_each(|(most, has)| *most = (*most).max(*has));
            let Some(parent) = world.lines.leg(id).ok().and_then(|leg| world.archive.find(leg.parent)) else { continue };
            let Some(from) = world.room_of(&parent.place) else { continue };
            let had = much(&things, &numbers, width, world, from, &parent.visit.held);
            let lost: Vec<i64> = had.iter().zip(&has).map(|(had, has)| i64::from(*had) - i64::from(*has)).collect();
            let mut came: Vec<To> = things.iter().zip(&lost).filter(|(_, lost)| **lost < 0).map(|(&(byte, bits), _)| To::Won(byte, bits)).collect();
            if from != room { came.push(To::Room(room)) } else {
                came.extend(numbers.get(&room).into_iter().flatten().filter(|number| lost[slot(room, number)] < 0).map(|number| To::Step(*number)));
            }
            if came.is_empty() { continue }
            // Of a room she came into, what its numbers are
            let changed: Vec<i64> = lost.iter().enumerate().map(|(k, lost)| if from != room && k >= things.len() { i64::from(has[k]) } else { *lost }).collect();
            let holding = holding(&asks.things, hoard, &parent.visit.held);
            for to in came {
                let those = seen.entry((from, to)).or_default().entry(holding.clone()).or_default();
                those.0.push(had.clone());
                those.1.push(changed.clone());
            }
        }
        (things.len()..width).for_each(|k| most[k] = 255 * UNIT);

        let ways = &mut *search.ways.lock().expect("a thread died");
        let mut priced: Vec<(u32, To, Holding, u64)> = ways.each_passage();
        for &(byte, bits) in &things {
            for room in world.roads.won_from(To::Won(byte, bits)).collect::<Vec<_>>() {
                let last = LastStep { upto: if bits == 255 { u8::MAX } else { 1 }, ..LastStep::to(room, Some(To::Won(byte, bits))) };
                priced.extend(ways.each_who_tried(&last).into_iter().map(|(held, tries)| (room, To::Won(byte, bits), held, tries)));
            }
        }
        for (&room, those) in &numbers {
            for &number in those {
                priced.extend(ways.each_who_tried(&LastStep::to(room, Some(To::Step(number)))).into_iter().map(|(held, tries)| (room, To::Step(number), held, tries)));
            }
        }
        let low = |held: &Holding| -> Much { things.iter().map(|&(byte, bits)| { let much = held.much((byte, bits)); u32::from(if bits == 255 { crate::counts::least(much) } else { much }) * UNIT }).chain(std::iter::repeat_n(0, width - things.len())).collect() };
        let (mut all, mut by_living) = (0, 0);
        let mut into: FxHashMap<u32, Vec<Taken>> = FxHashMap::default();
        for (from, to, held, tries) in priced {
            all += 1;
            let those = seen.get(&(from, to));
            let own = those.and_then(|those| those.get(&held));
            by_living += usize::from(own.is_some());
            let everybody = || those.map(|those| those.values().flat_map(|one| one.1.iter().cloned()).collect::<Vec<_>>());
            let mut least = own.map_or_else(|| low(&held), |own| least_of(&own.0));
            if own.is_none() {
                // Who came through may have needed the room's number at so much: all of them tell
                if let Some(those) = those { let lowest = least_of(&those.values().flat_map(|one| one.0.iter().cloned()).collect::<Vec<_>>()); least[things.len()..].copy_from_slice(&lowest[things.len()..]) }
            }
            let changes = own.map(|own| own.1.clone()).or_else(everybody);
            let typical: Vec<Option<i64>> = (0..width).map(|k| changes.as_ref().map(|those| middle(those.iter().map(|one| one[k]).collect()))).collect();
            let is_new_room = matches!(to, To::Room(_));
            let first = if let To::Room(room) = to { at_first(room) } else { Vec::new() };
            let mut gained = 1;
            let after: Box<[After]> = (0..width).map(|k| {
                let change = typical[k];
                if k >= things.len() {
                    return match to {
                        To::Room(_) => After::Is(change.map_or(first[k - things.len()], |has| has as u32)),
                        To::Step(number) if slot(from, &number) == k => After::Less(-(UNIT as i32)),
                        _ => After::Less(0),
                    };
                }
                let (byte, bits) = things[k];
                match to {
                    To::Won(won, those) if (won, those) == (byte, bits) => if bits == 255 {
                        gained = (change.unwrap_or(0).max(i64::from(UNIT)) as u64).div_ceil(u64::from(UNIT));
                        After::Less(-((gained * u64::from(UNIT)) as i32))
                    } else { After::Is(u32::from(bits) * UNIT) },
                    To::Step(number) if bits == 255 => {
                        let taken = world.costs.get(&(points[from as usize], number)).and_then(|costs| costs.supplies.get(&byte));
                        After::Less(taken.map_or(0, |taken| (taken.gone.max(0) as f64 / taken.steps.max(1) as f64 * f64::from(UNIT)).round() as i32))
                    }
                    // An item that comes or goes on the way is no toll
                    To::Room(_) if bits == 255 => After::Less(change.unwrap_or(0) as i32),
                    _ => After::Less(0),
                }
            }).collect();
            let to = if let To::Room(room) = to { room } else { debug_assert!(!is_new_room); from };
            into.entry(to).or_default().push(Taken { from, least, after, tries: tries * gained });
        }
        // Whoever has moved a number to its end has what that leaves.
        for (&room, those) in &of_rooms {
            for (number, end, one) in those {
                let left: Vec<usize> = one.wins().filter_map(|won| things.iter().position(|thing| *thing == (won.byte, won.bits))).collect();
                if left.is_empty() { continue }
                let mut least = vec![0; width];
                least[slot(room, number)] = u32::from(*end) * UNIT;
                let after = (0..width).map(|k| if left.contains(&k) { After::Is(if things[k].1 == 255 { most[k] } else { u32::from(things[k].1) * UNIT }) } else { After::Less(0) }).collect();
                into.entry(room).or_default().push(Taken { from: room, least: least.into(), after, tries: 0 });
            }
        }
        for thing in &left_by_numbers(&of_rooms) { if let Some(k) = things.iter().position(|its| its == thing) { most[k] = most[k].max(u32::from(thing.1) * UNIT) } }
        let before = into.values().map(Vec::len).sum::<usize>();
        let into: FxHashMap<u32, Vec<Taken>> = into.into_iter().map(|(room, steps)| (room, worth_taking(steps))).collect();
        let kept = into.values().map(Vec::len).sum::<usize>();

        let first: Vec<Wish> = asks.last.iter().flat_map(|way| {
            let room = way.last.room;
            let nothing: Much = vec![0; width].into();
            if let Some(number @ Goal::Hold { what, .. }) = way.moves {
                let mut need = nothing;
                need[slot(room, &what)] = u32::from(number.least()) * UNIT;
                return vec![(0, room, need)];
            }
            let vain = |need: &Much| world.roads.tries_with(room, &Holding::new(asks.things.iter().map(|thing| { let much = need[things.iter().position(|its| its == thing).expect("among them")].div_ceil(UNIT) as u8; (*thing, if thing.1 == 255 { level(much) } else { much }) })));
            let by_dream = dreams.iter().filter(|(door, _)| world.rooms.get(door) == Some(&room)).map(|(_, took)| {
                let need: Much = things.iter().map(|&(byte, bits)| took.iter().filter(|thing| (thing.byte, thing.bits) == (byte, bits)).map(|thing| u32::from(thing.least) * UNIT).max().unwrap_or(0)).chain(std::iter::repeat_n(0, width - things.len())).collect();
                (way.last.in_dreams.map_or(0, |dreams| dreams.tries) + vain(&need), room, need)
            }).collect::<Vec<_>>();
            by_dream.into_iter().chain([(vain(&nothing), room, nothing.clone())]).collect()
        }).collect();
        let could: usize = first.iter().filter(|one| is_enough(&most, &one.2)).count();
        let told = format!("{} things ({} amounts), {} numbers of a room at most, {} rooms with numbers; steps {all}, {by_living} of them with savers who show what they take, {before} with what numbers leave, {kept} worth taking, into {} rooms; {} first wishes, {could} of them within what is held", things.len(), things.iter().filter(|thing| thing.1 == 255).count(), width - things.len(), numbers.len(), into.len(), first.len());
        Fed { goal, things, numbers, first, into, most: most.into(), told }
    }).collect()
}

fn left_by_numbers(of_rooms: &BTreeMap<u32, Vec<(Entry, u8, &Pushed)>>) -> BTreeSet<Win> {
    of_rooms.values().flatten().flat_map(|one| one.2.wins()).filter(|won| !won.is_amount()).map(|won| (won.byte, won.bits)).collect()
}
