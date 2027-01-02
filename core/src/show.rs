//! `explorer show`: how far a run got, in people's words if a file of names/ tells them. Nothing here steers play, and nothing outside can read such a file.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::io::Write;
use std::path::Path;

use anyhow::{Context, Result};
use serde::Deserialize;

use crate::console::Console;
use crate::counts::{least, Entry, Kind};
use crate::goals::Goal;
use crate::lines::Id;
use crate::loans::Loans;
use crate::packed::Packer;
use crate::place::Point;
use crate::progress::{progress, rooms, Need, Progress, Saver};
use crate::turns::who_goes;
use crate::world::World;

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Names {
    /// What a save may have: (byte, mask), and it has it while any of those bits is set
    #[serde(default)]
    has: BTreeMap<String, (usize, u8)>,
    /// Bytes of which more is further
    #[serde(default)]
    most: BTreeMap<String, usize>,
}

impl Names {
    pub fn read(path: &Path) -> Result<Self> {
        let file = || format!("{}", path.display());
        toml::from_str(&std::fs::read_to_string(path).with_context(file)?).with_context(file)
    }

    fn goal(&self, goal: &Goal) -> String {
        match *goal {
            Goal::Stand(room) => format!("to stand in {}", at(room)),
            Goal::Hold { what: Entry { byte, kind, .. }, least, only_in: Some(room), .. } => {
                format!("to move byte {byte} {} in {}", if kind == Kind::Down { format!("down to {}", !least) } else { format!("up to {least}") }, at(room))
            }
            Goal::Hold { what, least, .. } if what.is_amount() => {
                format!("{least} {}", self.amount(what.byte).unwrap_or(format!("of byte {}", what.byte)))
            }
            Goal::Hold { what, .. } => self.has.iter().find(|(_, (byte, mask))| *byte == what.byte && mask & what.mask != 0).map_or(format!("{}&{}", what.byte, what.mask), |(name, _)| name.clone()),
        }
    }

    fn amount(&self, byte: usize) -> Option<String> {
        self.most.iter().find(|(_, its)| **its == byte).map(|(name, _)| name.clone())
    }

    fn goals<'a>(&self, goals: impl IntoIterator<Item = &'a Goal>) -> String {
        goals.into_iter().map(|goal| self.goal(goal)).collect::<Vec<_>>().join(", ")
    }
}

fn at([x, y]: Point) -> String {
    format!("{x},{y}")
}

/// How far she is with a goal and what stands in the way.
pub fn say(Progress { goal, ways, needs, going, lost, left_out, foremost, fullest }: &Progress, names: &Names) -> [String; 6] {
    let (amounts, items): (Vec<&Need>, Vec<&Need>) = needs.iter().partition(|need| need.goal.is_amount());
    let the_most: BTreeMap<_, _> = amounts.into_iter().map(|need| (need.goal.wins(), need)).collect(); // that is asked for: they come in order
    let held_by = |need: &&Need| format!("{} (held by {})", names.goal(&need.goal), need.held_by);
    let takes: Vec<String> = items.iter().chain(the_most.values()).map(held_by).collect();
    let took = || ways.iter().flat_map(|way| &way.took);
    let rarer_than = |saves: u64| {
        let rarer: Vec<String> = the_most.values().filter(|need| need.held_by < saves).map(held_by).collect();
        if rarer.is_empty() { String::new() } else { format!("; fewer hold the most that is asked for of a supply: {}", rarer.join(", ")) }
    };
    let in_the_way = match took().map(|took| took.held_by).max() {
        Some(0) => {
            let nobodys: BTreeSet<Goal> = items.iter().filter(|need| need.held_by == 0).map(|need| need.goal).collect();
            let lacks: BTreeSet<BTreeSet<Goal>> = took().map(|took| &took.items & &nobodys).collect();
            let least = lacks.iter().filter(|lack| !lacks.iter().any(|other| other != *lack && other.is_subset(lack)));
            match least.map(|lack| names.goals(lack)).collect::<Vec<_>>().join("; or ") {
                none if none.is_empty() => "each item is held by somebody, but nobody holds all that one dream took".into(),
                lacks => format!("nobody has {lacks}"),
            }
        }
        Some(saves) => {
            let what = match (goal, left_out) {
                (Goal::Hold { .. }, _) => "only to move it on",
                (_, None) => "only the way",
                (_, Some(_)) => "somebody stood there, and no dream showed a way on from there that anybody could go",
            };
            format!("{what}, for {saves} saves hold all items of some dream{}", rarer_than(saves))
        }
        None => format!("no dream tells what it takes{}", rarer_than(1)),
    };
    let saver = |saver: &Option<Saver>| saver.as_ref().map_or("nobody".into(), |Saver { id, room, price, lacks }| {
        format!("save {} in {}, some {price} tries away, {}", id.0, at(*room), if lacks.is_empty() { "with all items".into() } else { format!("without {}", names.goals(lacks)) })
    });
    let takes = if takes.is_empty() { "nothing that is known".into() } else { takes.join(", ") };
    let left_out = left_out.map_or(String::new(), |many| format!(", {many} are left out, for they are there already or hold no more than the fullest who came"));
    [names.goal(goal), format!("in the way: {in_the_way}"), format!("{going} go there, {lost} know no way{left_out}"), format!("foremost: {}", saver(foremost)), format!("fullest: {}", saver(fullest)), format!("takes {takes}")]
}

/// What dreams that were lent by dice tell of each way to where nobody stood yet: how many got on, what that takes, and of each supply how many got on with how much of it.
fn ways_on(loans: &BTreeMap<Point, Loans>, is_new: impl Fn(Point) -> bool, is_supply: impl Fn(usize) -> bool, names: &Names) -> Vec<String> {
    let ways = loans.iter().flat_map(|(from, loans)| loans.got_on().map(move |(end, got_on)| (from, loans, end, got_on))).filter(|(_, _, end, _)| is_new(*end));
    ways.flat_map(|(from, loans, end, got_on)| {
        let takes = loans.needs().find(|(room, _)| *room == end).map_or("nobody can say yet what it takes".into(), |(_, needs)| match &needs[..] {
            [] => "it takes nothing".into(),
            needs => format!("it takes {}", names.goals(&needs.iter().copied().map(Goal::from).collect::<Vec<_>>())),
        });
        let curve = |(byte, curve): (usize, Vec<(u8, u32, u32)>)| {
            let levels: Vec<String> = curve.iter().map(|&(level, lent, got_on)| format!("{}: {got_on}/{lent}", least(level))).collect();
            format!("    got on by the least {} lent: {}", names.amount(byte).unwrap_or(format!("of byte {byte}")), levels.join(", "))
        };
        std::iter::once(format!("way on: from {} to {}, {got_on} of {} dreams got on, {takes}", at(*from), at(end), loans.dreams())).chain(loans.curves(end).into_iter().filter(|(byte, _)| is_supply(*byte)).map(curve)).collect::<Vec<_>>()
    }).collect()
}

/// The highest value of something that any of some saves has, how many have it, and the shortest way to one.
#[derive(Clone, Default)]
struct Most {
    value: u8,
    with: usize,
    shortest: Option<(u64, Id)>,
}

impl Most {
    fn see(&mut self, value: u8, save: (u64, Id)) {
        if value > self.value {
            *self = Most { value, ..Most::default() };
        }
        if value > 0 && value == self.value {
            self.with += 1;
            self.shortest = Some(self.shortest.map_or(save, |shortest| shortest.min(save)));
        }
    }

    fn save(&self) -> String {
        self.shortest.map_or(String::new(), |(_, id)| format!("  (save {})", id.0))
    }
}

pub fn programs(world: &World) -> String {
    let who_began = if world.programs.first().is_some_and(|(since, _)| *since == 0) { "" } else { ", after whoever began it" };
    let played: BTreeSet<&String> = world.programs.iter().filter(|(since, _)| *since < world.frames).map(|(_, program)| program).collect();
    format!("programs that played it: {}{who_began}", played.len())
}

/// Lines of "what: number", some with a save's number behind it for clip.
/// first: the run's first state (Packer).
pub fn write(out: &mut impl Write, first: &[u8], world: &World, console: &Console, names: &Names) -> Result<()> {
    let mut packer = Packer::new(first)?;
    let (mut has, mut most) = (vec![Most::default(); names.has.len()], vec![Most::default(); names.most.len()]);
    let (mut lived_in, mut in_newest) = (BTreeSet::new(), Vec::new());
    let newest = rooms(world).last().copied();
    // One memory at a time: a million live saves' would be 10 GB.
    for (id, save) in world.archive.saves() {
        lived_in.extend(save.place.room());
        if newest.is_some() && save.place.room() == newest {
            in_newest.push(save.at);
        }
        let memory = console.whole_memory(&packer.unpack(&save.state)?);
        let save = (save.visit.length, id);
        has.iter_mut().zip(names.has.values()).for_each(|(has, (byte, mask))| has.see((memory[*byte] & mask != 0).into(), save));
        most.iter_mut().zip(names.most.values()).for_each(|(most, &byte)| most.see(memory[byte], save));
    }
    writeln!(out, "frames: {}", world.frames)?;
    writeln!(out, "tries: {}", world.tries)?;
    writeln!(out, "live saves: {}", world.archive.len())?;
    writeln!(out, "rooms: {}", lived_in.len())?;
    writeln!(out, "places: {}", world.archive.places())?;
    writeln!(out, "dreams: {}", world.dreams.len())?;
    let since = in_newest.iter().min().map_or("nobody is there now".into(), |at| format!("{} saves are there, the oldest made {} frames ago", in_newest.len(), world.frames - at));
    writeln!(out, "newest room: {}, of {} that anybody came to; {since}", newest.map_or("none".into(), at), world.rooms.len())?;
    let goals = progress(world, &who_goes(world));
    goals.iter().try_for_each(|one| writeln!(out, "goal: {}", say(one, names).join("\n    ")))?;
    if goals.is_empty() {
        writeln!(out, "goal: none, for no dream surely showed a way on that anybody could go")?;
    }
    let is_supply = |byte| world.archive.hoard.0.iter().any(|entry| entry.byte == byte && entry.is_amount());
    ways_on(&world.loans, |room| !world.rooms.contains_key(&room), is_supply, names).iter().try_for_each(|line| writeln!(out, "{line}"))?;
    writeln!(out, "beaten: {}{}", u8::from(world.beaten.is_some()), world.beaten.map_or(String::new(), |id| format!("  (save {})", id.0)))?;
    writeln!(out, "{}", programs(world))?;
    for (name, has) in names.has.keys().zip(&has) {
        writeln!(out, "saves with {name}: {}{}", has.with, has.save())?;
    }
    for (name, most) in names.most.keys().zip(&most) {
        writeln!(out, "most {name}: {}{}", most.value, most.save())?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::lend::Thing;
    use crate::loans::lent;
    use crate::progress::{KnownWay, Took};

    #[test]
    fn what_stands_in_the_way_is_told_in_the_words_of_names() {
        let names = Names { has: [("kraid killed".to_string(), (1, 0x83))].into(), most: [("missiles".to_string(), 2)].into() };
        let hold = |byte, mask, kind, least, only_in| Goal::Hold { what: Entry { byte, mask, kind }, least, only_in, from: None };
        let [his, hers] = [hold(1, 2, Kind::Won, 1, None), hold(3, 4, Kind::Won, 1, None)];
        let took = |items: &[Goal], held_by| Took { items: items.iter().copied().collect(), dreams: 3, held_by };
        let told_if = |left_out, goal, took: Vec<Took>, held_by: [u64; 2]| {
            let ways = vec![KnownWay { room: [1, 0], moves: None, took }];
            let needs = [(his, held_by[0]), (hers, held_by[1]), (hold(2, 255, Kind::Proven, 4, None), 9), (hold(2, 255, Kind::Proven, 8, None), 5)].map(|(goal, held_by)| Need { goal, held_by, ways: Vec::new() });
            let foremost = Some(Saver { id: Id(7), room: [1, 0], price: 30, lacks: [his].into() });
            say(&Progress { goal, ways, needs: needs.to_vec(), going: 3, lost: 2, left_out, foremost, fullest: None }, &names).join("; ")
        };
        let told = |goal, took, held_by| told_if(None, goal, took, held_by);
        let both = |held_by| vec![took(&[his, hers], held_by)];
        let one = told(Goal::Stand([-1, 9]), both(0), [2, 1]);
        assert_eq!(one, "to stand in -1,9; in the way: each item is held by somebody, but nobody holds all that one dream took; 3 go there, 2 know no way; foremost: save 7 in 1,0, some 30 tries away, without kraid killed; fullest: nobody; takes kraid killed (held by 2), 3&4 (held by 1), 8 missiles (held by 5)");
        assert!(told(Goal::Stand([0, 0]), both(0), [0, 1]).contains("in the way: nobody has kraid killed;"));
        assert!(told(Goal::Stand([0, 0]), vec![took(&[his, hers], 0), took(&[hers], 6)], [0, 6]).contains("in the way: only the way, for 6 saves hold all items of some dream; fewer hold the most that is asked for of a supply: 8 missiles (held by 5);"));
        assert!(told(Goal::Stand([0, 0]), vec![took(&[hers], 4)], [0, 4]).contains("4 saves hold all items of some dream; 3 go there"));
        assert!(told(Goal::Stand([0, 0]), vec![took(&[his, hers], 0), took(&[his], 0), took(&[hers], 0)], [0, 0]).contains("in the way: nobody has kraid killed; or 3&4;"), "who wins one of them needn't the other");
        assert!(told(hold(5, 255, Kind::Down, 255, Some([1, 2])), Vec::new(), [0, 0]).starts_with("to move byte 5 down to 0 in 1,2;"));
        let reached = told_if(Some(50), Goal::Stand([0, 0]), both(4), [4, 4]);
        assert!(reached.contains("in the way: somebody stood there, and no dream showed a way on from there that anybody could go, for 4 saves hold all"), "{reached}");
        assert!(reached.contains("3 go there, 2 know no way, 50 are left out, for they are there already or hold no more than the fullest who came;"), "{reached}");
        assert!(told(hold(5, 255, Kind::Up, 7, Some([1, 2])), both(4), [4, 4]).contains("in the way: only to move it on, for 4 saves hold all"));
        assert!(told(Goal::Stand([0, 0]), Vec::new(), [4, 4]).contains("in the way: no dream tells what it takes; 3 go there"));
        assert!(told(hold(5, 255, Kind::Up, 7, Some([1, 2])), Vec::new(), [0, 0]).starts_with("to move byte 5 up to 7 in 1,2;"));
    }
    #[test]
    fn of_a_way_on_it_is_told_what_it_takes_and_who_got_on_with_how_much_of_a_supply() {
        let names = Names { has: [("kraid killed".to_string(), (1, 2))].into(), most: [("missiles".to_string(), 2)].into() };
        let (his, missiles) = (Thing { byte: 1, bits: 2, least: 2 }, Thing { byte: 2, bits: 255, least: 3 });
        let mut loans = Loans::default();
        let there_is = [his, missiles, Thing { byte: 3, bits: 255, least: 1 }];
        (0..12).for_each(|_| { loans.add(&lent(&there_is, &there_is[..2]), [[3, 0]]); loans.add(&lent(&there_is, &[]), []); });
        loans.add(&lent(&there_is, &there_is[1..]), [[4, 0]]);
        let told = ways_on(&[([1, 0], loans)].into(), |room| room == [3, 0], |byte| byte == 2, &names);
        assert_eq!(told, ["way on: from 1,0 to 3,0, 12 of 25 dreams got on, it takes kraid killed, 3 missiles", "    got on by the least missiles lent: 0: 0/12, 1: 0/0, 2: 12/13"]);
        assert!(ways_on(&[([1, 0], Loans::default())].into(), |_| true, |_| true, &names).is_empty());
    }
}
