//! wishes <run> [most wishes] [digits of a price that count] [compare]: how many wishes there are until the search may stop, for each goal of a stored run. Nothing is played.
use std::collections::{BTreeMap, BTreeSet};
use std::time::Instant;

use explorer_core::file::Stored;
use explorer_core::goals::feed::{fed, Fed, UNIT};
use explorer_core::wishes::{is_enough, rounded, Much, Wish, Wishes};
use rustc_hash::{FxHashMap, FxHashSet};

const UNTIL_NEXT: u64 = 9_000; // MARKS.md

fn memory() -> String {
    std::fs::read_to_string("/proc/self/status").unwrap().lines().filter(|line| line.starts_with("VmHWM") || line.starts_with("VmRSS")).map(|line| line.split_whitespace().collect::<Vec<_>>().join(" ")).collect::<Vec<_>>().join(", ")
}

fn main() -> anyhow::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let limit: usize = args.get(1).map_or(1_000_000, |most| most.parse().unwrap());
    let digits: u32 = args.get(2).map_or(u64::BITS, |digits| digits.parse().unwrap());
    let world = Stored::read(std::path::Path::new(&args[0]))?.world;
    println!("{} at {}M frames, {} tries, {} savers, {} rooms; {}", args[0], world.frames / 1_000_000, world.tries, world.archive.len(), world.rooms.len(), memory());
    let began = Instant::now();
    let goals = fed(&world);
    println!("preparation {:.1} s for {} goals; {}", began.elapsed().as_secs_f64(), goals.len(), memory());
    for one in &goals {
        println!("\nGOAL {:?}\n{}", one.goal, one.told);
        println!("things {:?}\nmost {:?}", one.things, one.most.iter().map(|most| most / UNIT).collect::<Vec<_>>());
        let began = Instant::now();
        let mut savers: FxHashMap<u32, FxHashSet<Much>> = FxHashMap::default();
        for (_, save) in world.archive.saves() {
            if let Some(room) = world.room_of(&save.place) { savers.entry(room).or_default().insert(one.much(&world, room, &save.visit.held)); }
        }
        let groups: usize = savers.values().map(FxHashSet::len).sum();
        println!("savers in {groups} groups ({:.1} s)", began.elapsed().as_secs_f64());
        if args.get(3).is_some_and(|word| word == "compare") { compare(one, &savers, limit, digits); continue }

        let here = savers.clone();
        let mut all: Vec<Wish> = Vec::new();
        let mut seen = Seen::default();
        let mut first_met: Option<u64> = None;
        let mut stops: BTreeMap<&str, String> = BTreeMap::new();
        let began = Instant::now();
        let mut in_looking = 0.0; // who meets a wish is asked beside the search
        let mut wishes = Wishes::about(digits, one.first.iter().cloned(), &one.into, &one.most);
        while let Some((sum, room, need)) = wishes.next() {
            let tries = rounded(sum, digits);
            let secs = began.elapsed().as_secs_f64() - in_looking;
            if let Some(first) = first_met {
                for (what, at) in [("a. at the first", first), ("b. at twice her price", 2 * first), ("c. and until the next search", first + UNTIL_NEXT)] {
                    if tries > at { stops.entry(what).or_insert_with(|| seen.told(secs, wishes.waiting())); }
                }
                if tries > first + UNTIL_NEXT && tries > 2 * first { break }
            }
            let looking = Instant::now();
            if let Some(those) = savers.get_mut(&room) {
                let was = those.len();
                those.retain(|held| !is_enough(held, &need));
                if those.len() < was {
                    if first_met.is_none() { println!("first met: price {tries} in room {:?} by {} groups, {} wishes until then", place(&world, room), was - those.len(), seen.wishes); first_met = Some(tries); }
                    seen.met += was - those.len();
                    seen.stops += 1;
                }
            }
            in_looking += looking.elapsed().as_secs_f64();
            seen.wishes += 1;
            *seen.by_room.entry(room).or_default() += 1;
            let part = |is_in: &dyn Fn(usize) -> bool| -> (u32, Vec<u32>) { (room, need.iter().enumerate().map(|(k, much)| if is_in(k) { *much } else { 0 }).collect()) };
            let is_amount = |k: usize| one.things.get(k).is_none_or(|thing| thing.1 == 255);
            seen.amounts.insert(part(&is_amount));
            seen.on_off.insert(part(&|k| !is_amount(k)));
            all.push((tries, room, need.clone()));
            (0..need.len()).for_each(|k| { seen.much.entry(k).or_default().insert(need[k]); });
            if seen.wishes % 100_000 == 0 { println!("  {} wishes, price {tries}, {secs:.1} s, {} waiting, {}", seen.wishes, wishes.waiting(), memory()); }
            if seen.wishes >= limit { println!("OVER: cut off at price {tries}"); stops.insert("d. cut off", seen.told(secs, wishes.waiting())); break }
        }
        stops.insert("e. as it ended", seen.told(began.elapsed().as_secs_f64() - in_looking, wishes.waiting()));
        for (what, told) in &stops { println!("STOP {what}: {told}"); }
        println!("told apart by amounts alone {}, by on/off things alone {}", seen.amounts.len(), seen.on_off.len());
        look(&all, &here, one);
        let mut rooms: Vec<_> = seen.by_room.iter().collect();
        rooms.sort_by_key(|(_, wishes)| std::cmp::Reverse(**wishes));
        println!("rooms with the most: {:?}", rooms.iter().take(8).map(|(room, wishes)| (place(&world, **room), **wishes)).collect::<Vec<_>>());
        println!("different amounts of each thing: {:?}", (0..one.most.len()).map(|k| (one.things.get(k), seen.much[&k].len(), seen.much[&k].iter().map(|much| much / UNIT).collect::<BTreeSet<_>>().len())).collect::<Vec<_>>());
        println!("{}", memory());
    }
    Ok(())
}

fn place(world: &explorer_core::world::World, room: u32) -> [i64; 2] {
    *world.rooms.iter().find(|(_, its)| **its == room).unwrap().0
}

/// What every group of savers costs by prices that count to so many digits, against the exact ones
fn compare(one: &Fed, savers: &FxHashMap<u32, FxHashSet<Much>>, limit: usize, digits: u32) {
    let prices = |digits: u32| {
        let all: Vec<Wish> = Wishes::about(digits, one.first.iter().cloned(), &one.into, &one.most).take(limit).collect();
        println!("{digits} digits: {} wishes{}", all.len(), if all.len() == limit { ", CUT OFF" } else { "" });
        let mut by_room: FxHashMap<u32, Vec<&Wish>> = FxHashMap::default();
        all.iter().for_each(|wish| by_room.entry(wish.1).or_default().push(wish));
        savers.iter().flat_map(|(room, those)| those.iter().map(|held| by_room.get(room)?.iter().filter(|wish| is_enough(held, &wish.2)).map(|wish| wish.0).min()).collect::<Vec<_>>()).collect::<Vec<_>>()
    };
    let [exact, about] = [prices(u64::BITS), prices(digits)];
    let mut off: Vec<u64> = exact.iter().zip(&about).filter_map(|(exact, about)| Some((*about)? * 1000 / (*exact)?.max(1))).collect();
    off.sort_unstable();
    println!("groups with a price: {} and {}; the cut one in thousandths of the exact one, at the tenths: {:?}", exact.iter().flatten().count(), about.iter().flatten().count(), (0..=10).map(|k| off[k * (off.len() - 1) / 10]).collect::<Vec<_>>());
    let nearest = |prices: &[Option<u64>]| -> FxHashSet<usize> {
        let mut those: Vec<(u64, usize)> = prices.iter().enumerate().filter_map(|(k, price)| Some(((*price)?, k))).collect();
        those.sort_unstable();
        those.into_iter().take(100).map(|(_, k)| k).collect()
    };
    println!("of the 100 nearest groups by the one, {} are among the 100 nearest by the other", nearest(&exact).intersection(&nearest(&about)).count());
}

/// Of a sample of the wishes: whom are they for, and what do they gain on one that asks less?
fn look(all: &[Wish], savers: &FxHashMap<u32, FxHashSet<Much>>, one: &Fed) {
    let everybody: Vec<&Much> = savers.values().flatten().collect();
    let sample: Vec<&Wish> = all.iter().step_by((all.len() / 1000).max(1)).collect();
    let share = |those: usize| 100 * those / sample.len();
    let anywhere = sample.iter().filter(|(_, _, need)| everybody.iter().any(|held| is_enough(held, need))).count();
    let there = sample.iter().filter(|(_, room, need)| savers.get(room).is_some_and(|those| those.iter().any(|held| is_enough(held, need)))).count();
    println!("of {} wishes: {}% meets somebody in her room, {}% somebody anywhere", sample.len(), share(there), share(anywhere));
    let asked: Vec<usize> = (0..one.most.len()).map(|k| share(sample.iter().filter(|(.., need)| need[k] > 0).count())).collect();
    println!("asked for by so many in a hundred: {:?}", asked.iter().enumerate().map(|(k, share)| (one.things.get(k), *share)).collect::<Vec<_>>());
    let nearest = |(tries, room, need): &Wish| all.iter().filter(|(later, its, less)| its == room && later > tries && is_enough(need, less)).map(|its| its.0 * 1000 / tries.max(&1)).min();
    let mut dearer: Vec<u64> = sample.iter().filter_map(|wish| nearest(wish)).collect();
    dearer.sort_unstable();
    println!("{} of them asked more than a later one of their room; that one's price, in thousandths of hers, at the tenths: {:?}", dearer.len(), (0..=10).filter_map(|k| dearer.get((k * dearer.len().saturating_sub(1)) / 10)).collect::<Vec<_>>());
    let steps: Vec<_> = one.into.values().flatten().collect();
    println!("steps worth taking that ask for each: {:?}", (0..one.most.len()).map(|k| (one.things.get(k), steps.iter().filter(|step| step.least[k] > 0).count())).collect::<Vec<_>>());
    println!("first wishes: {:?}", one.first.iter().map(|(tries, room, need)| (*tries, *room, need.iter().map(|much| much / UNIT).collect::<Vec<_>>())).collect::<Vec<_>>());
}

#[derive(Default)]
struct Seen {
    amounts: FxHashSet<(u32, Vec<u32>)>,
    on_off: FxHashSet<(u32, Vec<u32>)>,
    wishes: usize,
    met: usize,
    stops: usize,
    by_room: FxHashMap<u32, usize>,
    much: BTreeMap<usize, BTreeSet<u32>>,
}

impl Seen {
    fn told(&self, secs: f64, waiting: usize) -> String {
        format!("{} wishes in {} rooms, {secs:.2} s, {waiting} waiting; {} groups of savers met, at {} wishes", self.wishes, self.by_room.len(), self.met, self.stops)
    }
}
