//! Which of the places' foremost saves is played next: rarely tried ones, with a rare look, on young ground. Every other free turn first draws a room, newer ones more often.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::mpsc::{channel, Receiver, Sender, TryRecvError};
use std::time::{Duration, Instant};

use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::goals::{rooms_wanted, Aim, Sent};
use crate::lines::Id;
use crate::progress::{progress, Progress};
use crate::turns::{who_goes, Toward};
use crate::walk::Walk;
use crate::world::World;

const NEWS: u64 = 50; // the saves are weighed anew once one in so many is new or gone: weighing takes 10 ms at 80,000 saves, and all wait

const TOWARD_GOALS: f64 = 0.5; // of the tries while there are goals (Josh, Dec 25)

/// Of the turns toward an end. Prices are a guess, and who gets through may be anybody who stands beside it: nobody knows which is better, so both have as many.
const NEXT_DOOR: f64 = 0.5;

/// Of the other turns toward a new end whose fights use something up: nobody knows whether more of it or going on is worth more. Only for the time being: it goes, and walk.rs with it, once filling up is a goal like any other (Josh, Dec 31).
/// TODO by Jan 7, 2027: it is one now. Both go if the hungry game (tools/hungry) and a late start fill up without them.
const FILL_UP: f64 = 0.5;

const BY_ROOM: f64 = 0.5; // of the free turns: if all went by room, old rooms that need many tries would get too few; if none did, the newest would

/// The newest save that was asked about, who goes and how far they are, and the run's tries up to then
type Found = (Id, Vec<Toward>, Vec<Progress>, Option<u64>);

fn find_who_goes(world: World) -> Found {
    let going = who_goes(&world);
    let progress = progress(&world, &going);
    (world.archive.newest(), going, progress, Some(world.tries))
}

/// Finds who goes in one copy of the world after the other. One thread for all: an answer takes a gigabyte, malloc keeps that much in each of its arenas that ever held one,
/// and a new thread may get any of them.
struct Finder(Sender<(World, Sender<Found>)>);

impl Finder {
    fn new(find: impl Fn(World) -> Found + Send + 'static) -> Self {
        let (ask, asked) = channel::<(World, Sender<Found>)>();
        std::thread::spawn(move || asked.into_iter().for_each(|(world, tell)| drop(tell.send(find(world)))));
        Finder(ask)
    }

    fn ask(&self, world: World) -> Receiver<Found> {
        let (tell, told) = channel();
        self.0.send((world, tell)).expect("finding who goes failed");
        told
    }
}

pub struct Choice {
    threads: usize,
    /// The foremost of each place. The others there wait until a goal asks for them
    crowd: Drawn,
    /// The same saves by room, the newest room first
    rooms: Vec<Drawn>,
    /// The run's saves made and its rooms when they were weighed, and how often one that is gone was drawn since; None: they are to be weighed
    weighed_at: Option<(u64, usize)>,
    gone: u64,
    toward: Vec<Toward>,
    /// Saves made since who goes was asked that haven't joined yet
    newcomers: Vec<Id>,
    finder: Finder,
    /// Found meanwhile: that can take a second and more, and the world stands still for whoever reads it
    finding: Option<Receiver<Found>>,
    /// As who goes was last found
    pub progress: Vec<Progress>,
    /// The diary doesn't tell of that yet
    pub has_news: bool,
    /// The run's tries that the prices in use know of, if there are any
    pub priced_at: Option<u64>,
    /// Since the program began: turns while an end was known that somebody should go to, and those of them toward one
    pub turns: [u64; 2],
    /// All that everybody waited for who goes
    pub took: Duration,
    pub walk: Walk,
}

/// Tries since the weights were found count at once.
fn keeps_her_turn(save: &Save, tries: u64, dice: &mut Dice) -> bool {
    dice.chance(rarely_tried(save.tries) as f64 / rarely_tried(tries) as f64)
}

#[derive(Default)]
struct Drawn {
    /// With each its tries when they were weighed
    those: Vec<(Id, u64)>,
    /// Running sums of their weights
    cumulative: Vec<u64>,
}

impl Drawn {
    fn of(weighed: impl Iterator<Item = ((Id, u64), u64)>) -> Self {
        let (those, weights) = weighed.unzip();
        Drawn { those, cumulative: cumulative(weights).collect() }
    }

    /// None: who was drawn is gone.
    fn pick(&self, archive: &Archive, dice: &mut Dice) -> Option<Id> {
        loop {
            let (id, tries) = self.those[dice.drawn(&self.cumulative)];
            if keeps_her_turn(archive.find(id)?, tries, dice) {
                return Some(id);
            }
        }
    }
}

impl Choice {
    pub fn new(threads: usize) -> Self {
        Choice { threads, crowd: Drawn::default(), rooms: Vec::new(), weighed_at: None, gone: 0, toward: Vec::new(), newcomers: Vec::new(), finder: Finder::new(find_who_goes), finding: None, progress: Vec::new(), has_news: true, priced_at: None, turns: [0; 2], took: Duration::ZERO, walk: Walk::default() }
    }

    /// Saves may have gone, or hold something else, and who goes is asked anew. Call it from one thread always: malloc keeps the room of a freed copy for the thread that
    /// made it.
    pub fn new_round(&mut self, world: &World) {
        self.weighed_at = None;
        self.walk = Walk::default();
        self.leave_out_unwanted(world);
        let began = Instant::now();
        if self.finding.is_none() && !rooms_wanted(world).is_empty() {
            self.finding = Some(self.finder.ask(world.for_who_goes()));
        }
        self.took += began.elapsed();
        self.hear_who_goes(world);
    }

    /// Many threads play on by the last answer; one alone waits, so that it plays the same by the same dice.
    fn hear_who_goes(&mut self, world: &World) {
        let Some(finding) = &self.finding else { return };
        let began = Instant::now();
        let heard = if self.threads == 1 { finding.recv().map_err(TryRecvError::from) } else { finding.try_recv() };
        let (newest, toward, progress, priced_at) = match heard {
            Err(TryRecvError::Empty) => return,
            heard => heard.expect("finding who goes failed"),
        };
        (self.finding, self.toward, self.progress, self.has_news, self.priced_at) = (None, toward, progress, true, priced_at);
        self.newcomers = world.archive.since(newest).map(|(id, _)| id).collect();
        self.let_join(world);
        self.leave_out_unwanted(world);
        self.took += began.elapsed();
    }

    /// Only as who goes is found anew. In between an end that somebody reached keeps its turns: the first there is often weak, and who holds more is still on her way.
    fn leave_out_unwanted(&mut self, world: &World) {
        let wanted = rooms_wanted(world);
        self.toward.retain(|toward| wanted.contains_key(&toward.end));
        let known = self.progress.len();
        self.progress.retain(|one| one.goal.room().is_some_and(|end| wanted.contains_key(&end)));
        self.has_news |= self.progress.len() < known;
    }

    /// And what for, if toward a goal.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> (Id, Option<Aim>) {
        self.hear_who_goes(world);
        self.let_join(world);
        self.turns[0] += u64::from(!self.progress.is_empty());
        let supplies = self.supplies();
        let mut toward: Vec<&mut Toward> = self.toward.iter_mut().filter(|toward| !toward.is_empty()).collect();
        let is_for_a_goal = !toward.is_empty() && dice.chance(TOWARD_GOALS);
        while is_for_a_goal && !toward.is_empty() {
            let turn = dice.below(toward.len() as u64) as usize;
            if let Some((id, aim)) = who_is_sent(toward[turn], &mut self.walk, world, &supplies, dice) {
                self.turns[1] += 1;
                return (id, Some(aim));
            }
            toward.remove(turn);
        }
        let goes_by_room = dice.chance(BY_ROOM);
        loop {
            if self.weighed_at.is_none_or(|(made, rooms)| rooms < world.rooms.len() || (world.made - made + self.gone) * NEWS > self.crowd.those.len() as u64) {
                self.weigh(world);
            }
            let those = if goes_by_room { &self.rooms[dice.drawn(&by_rank(self.rooms.len()))] } else { &self.crowd };
            match those.pick(&world.archive, dice) {
                Some(id) => return (id, None),
                None => self.gone += 1,
            }
        }
    }

    /// All that the fights on the way to any end use up
    pub fn supplies(&self) -> BTreeSet<usize> {
        self.toward.iter().flat_map(|toward| toward.search.asks.use_up()).collect()
    }

    /// Who was made joins those who go before the next is picked, not here: whoever writes a try keeps everybody waiting.
    pub fn found(&mut self, id: Id) {
        self.newcomers.push(id);
    }

    fn let_join(&mut self, world: &World) {
        let newcomers = std::mem::take(&mut self.newcomers);
        self.toward.iter_mut().for_each(|toward| toward.join(world, &newcomers, self.threads == 1));
    }

    fn weigh(&mut self, world: &World) {
        let foremost: Vec<(Id, &Save)> = world.archive.foremost().collect(); // once: finding them takes most of the time, and all wait
        let weight = weights(&foremost);
        let mut rooms: BTreeMap<_, Vec<_>> = BTreeMap::new();
        foremost.iter().for_each(|&(id, save)| rooms.entry(Reverse(world.room_of(&save.place))).or_default().push(((id, save.tries), weight(save))));
        self.crowd = Drawn::of(rooms.values().flatten().copied());
        self.rooms = rooms.into_values().map(|those| Drawn::of(those.into_iter())).collect();
        (self.weighed_at, self.gone) = (Some((world.made, world.rooms.len())), 0);
    }
}

/// Next door comes before filling up: it is there for when the reckoning is wrong, and that she needs more is reckoned too. While nobody stands there, all is as without it.
fn who_is_sent(toward: &mut Toward, walk: &mut Walk, world: &World, supplies: &BTreeSet<usize>, dice: &mut Dice) -> Option<(Id, Aim)> {
    if let Some(sent) = dice.chance(NEXT_DOOR).then(|| toward.any_next_door(world, dice)).flatten() {
        return Some(sent);
    }
    let fills_up = toward.fills_up(world) && dice.chance(FILL_UP);
    if let Some(id) = fills_up.then(|| walk.starts(world, supplies)).flatten() {
        return Some((id, Aim { end: toward.end, next: None, first: None, sent: Sent::FillsUp }));
    }
    toward.pick(world, dice)
}

/// Running sums of 1, 1/2, 1/3 ...
fn by_rank(many: usize) -> Vec<u64> {
    cumulative((1..=many as u64).map(|rank| (1 << 32) / rank).collect()).collect()
}

pub fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
    weights.into_iter().scan(0, |sum, weight| { *sum += weight; Some(*sum) })
}

/// What a save's turns are by: how the foremost look and how old their ground is.
pub fn weights(foremost: &[(Id, &Save)]) -> impl Fn(&Save) -> u64 {
    let look = |save: &Save| save.look.expect("a save has a look once it was played again (Stored::played)");
    let mut looks: FxHashMap<i64, u64> = FxHashMap::default();
    foremost.iter().for_each(|(_, save)| *looks.entry(look(save)).or_default() += 1);
    let mut ages: Vec<Id> = foremost.iter().map(|(_, save)| save.ground).collect();
    ages.sort_unstable();
    let at_least_as_old = move |save: &Save| ages.partition_point(|&ground| ground <= save.ground) as u64;
    move |save| {
        (rarely_tried(save.tries) * at_least_as_old(save) / looks.get(&look(save)).unwrap_or(&1)).max(1)
    }
}

/// 2^20 / sqrt(1 + tries), rounded down.
pub fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::place::Point;

    use crate::counts::{Entry, Hoard, Kind};
    use crate::keep::Visit;
    use crate::dreams::Dream;
    use crate::lend::{End, Thing};
    use crate::place::Place;
    use crate::roads::{Far, Holding, LastStep, Step, To};

    fn holds(item: u8, amount: u8) -> Holding {
        Holding::new([((0, 1), item), ((2, 255), amount)])
    }

    /// Three dreams that came from next door to the end, each taking this.
    fn came(took: &[Thing]) -> Vec<Dream> {
        vec![Dream { room: [1, 0], ends: vec![End { room: [2, 0], took: took.to_vec(), at: 1, through: vec![[1, 0]] }], ..Dream::default() }; 3]
    }

    /// One place's saves: more room for missiles but weak; and strong with less room. Both can do what dreams did next door.
    fn world(has_goal: bool) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        world.archive.rehoard(Hoard(vec![entry(0, 1, Kind::Item), entry(1, 255, Kind::Item), entry(2, 255, Kind::Proven)]), Vec::new());
        world.tally.see(&[1, 2, 9]);
        for (id, held) in (1..).zip([vec![1, 2, 1], vec![1, 1, 9]]) {
            let place = Place::Scroll { room: [0, 0], cell: [0, 0], pushed: None };
            let save = Save { look: Some(id as i64), ground: Id(id), ..Save::there(place, held) };
            world.archive.offer(Id(id), save);
        }
        if has_goal {
            world.rooms = [([0, 0], 0), ([1, 0], 1)].into_iter().collect();
            world.roads.tried(0, &holds(0, 0));
            world.roads.came(0, &holds(0, 0), To::Room(1));
            world.dreams = came(&[ITEM]);
        }
        world
    }

    /// Of a run of one thread, as a round begins.
    fn choice(world: &World) -> Choice {
        let mut choice = Choice::new(1);
        choice.new_round(world);
        choice
    }

    #[test]
    fn only_a_goal_sends_who_isnt_foremost() {
        let picked = |has_goal| {
            let (world, mut dice) = (world(has_goal), Dice::new(&[1]));
            let mut choice = choice(&world);
            (0..99).map(|_| choice.pick(&world, &mut dice)).map(|(id, aim)| (id.0, aim.is_some())).collect::<BTreeSet<_>>()
        };
        assert_eq!(picked(false), BTreeSet::from([(1, false)]));
        assert_eq!(picked(true), BTreeSet::from([(1, false), (1, true), (2, true)]));
    }

    #[test]
    fn who_goes_toward_a_goal_knows_its_end_the_room_that_comes_next_and_the_price() {
        let (world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let aims: Vec<Aim> = (0..99).filter_map(|_| choice.pick(&world, &mut dice).1).collect();
        assert!(aims.iter().all(|aim| *aim == Aim { end: [2, 0], next: Some([1, 0]), first: None, sent: Sent::Nearest { price: 2, halvings: 0 } }), "one try to come through, one to win");
    }

    /// Of who holds so much and stands next door.
    fn next_door(world: &World, id: u64, held: [u8; 3]) -> Save {
        Save { place: Place::Scroll { room: [1, 0], cell: [id as i64, 0], pushed: None }, parent: Id(1), visit: Visit { held: held.into(), length: 1 }, ..world.archive.find(Id(1)).unwrap().clone() }
    }

    /// As a run does, whoever's try left it: the next pick lets it join.
    fn found(world: &mut World, choice: &mut Choice, id: u64, save: Save) {
        world.archive.offer(Id(id), save);
        choice.found(Id(id));
        choice.pick(world, &mut Dice::new(&[1]));
    }

    /// Whom they send in so many turns, each with hers
    fn by_the_prices(choice: &mut Choice, world: &World, dice: &mut Dice) -> BTreeMap<Id, u64> {
        (0..999).filter_map(|_| { let (id, aim) = choice.pick(world, dice); if let Sent::Nearest { price, .. } = aim?.sent { Some((id, price)) } else { None } }).collect()
    }

    const ITEM: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const FIVE: Thing = Thing { byte: 2, bits: 255, least: 5 };

    /// The dreams took the item and five of the supply.
    fn world_of_a_door() -> World {
        let mut world = world(true);
        world.dreams = came(&[ITEM, FIVE]);
        world
    }

    #[test]
    fn who_uses_up_half_of_what_she_held_and_comes_no_nearer_leaves_the_turns_to_who_kept_it() {
        let mut world = world_of_a_door();
        let mut choice = choice(&world);
        // One comes next door with all, and one try after another shoots.
        [(13, 9), (14, 4), (15, 3)].into_iter().for_each(|(id, supply)| { let save = next_door(&world, id, [1, 1, supply]); found(&mut world, &mut choice, id, save) });
        let mut dice = Dice::new(&[1]);
        let after = by_the_prices(&mut choice, &world, &mut dice);
        assert_eq!([13, 14, 15].map(|id| after.get(&Id(id))), [Some(&1), None, None]);
        choice.new_round(&world);
        assert_eq!(by_the_prices(&mut choice, &world, &mut dice), after, "found anew it is the same");
    }

    /// As before a door that no dream says shots are for: she stands beside it with shots and little strength, as many who failed there did, and who is strong and has none
    /// is still a room away.
    #[test]
    fn who_stands_beside_the_door_with_what_it_takes_has_half_the_turns_though_she_is_priced_dearer() {
        let mut world = world_of_a_door();
        (0..99).for_each(|_| world.roads.tried(1, &holds(1, 1)));
        let shoots = next_door(&world, 3, [1, 9, 1]);
        world.archive.offer(Id(3), shoots);
        let (mut choice, mut dice) = (choice(&world), Dice::new(&[1]));
        assert_eq!(nearest(&choice), [2]);
        let sent: Vec<u64> = (0..4000).filter_map(|_| { let (id, aim) = choice.pick(&world, &mut dice); aim.map(|_| id.0) }).collect();
        let part = sent.iter().filter(|id| **id == 3).count() as f64 / sent.len() as f64;
        assert!((0.47..0.53).contains(&part), "{part}");
    }

    /// Ten of the supply can be won, and then it is fifty tries to the end.
    #[test]
    fn who_goes_does_the_cheaper_and_who_has_won_some_leaves_behind_who_holds_less() {
        let world = world(true);
        let first = Step { rest: 50, last: LastStep { upto: 10, ..LastStep::to(0, Some(To::Won(2, 255))) }, to: Some(To::Won(2, 255)), ..Step::from(1) };
        let leads = |to_go_on: u64| {
            let ways = [(0, to_go_on.into()), (0, first.clone())].map(|way| Far::from_iter([way])).into();
            let mut toward = Toward::by(ways);
            [(3, 4), (4, 4), (5, 5), (6, 6), (7, 5), (8, 7), (9, 7)].map(|(id, supply)| {
                let save = Save { place: Place::Scroll { room: [0, 0], cell: [0, 0], pushed: None }, ..next_door(&world, id, [0, 0, supply]) };
                toward.send(&world, [(Id(id), &save)].into_iter());
                assert_eq!(toward.lost, 0);
                toward.nearest()
            })
        };
        assert_eq!(leads(100), [vec![3], vec![3, 4], vec![5], vec![6], vec![6], vec![8], vec![8, 9]]);
        assert_eq!(leads(10)[6], [3, 4, 5, 6, 7, 8, 9], "nobody wins any first, and all are as near");
    }

    #[test]
    fn nobody_goes_once_the_last_next_door_is_gone() {
        let mut world = world(true);
        let weak = [3, 4].map(|id| next_door(&world, id, [0, 0, 0]));
        let hoard = world.archive.hoard.clone();
        world.archive = Archive::new(100);
        world.archive.rehoard(hoard, Vec::new());
        for (id, save) in (3..).zip(weak) {
            world.archive.offer(Id(id), save);
        }
        let (mut choice, mut dice) = (choice(&world), Dice::new(&[1]));
        assert_eq!(nearest(&choice), [3, 4]);
        let other = world.archive.find(Id(3)).unwrap().clone();
        world.made = 9;
        world.archive = Archive::new(100);
        world.archive.offer(Id(5), other);
        assert!((0..99).map(|_| choice.pick(&world, &mut dice)).all(|(id, aim)| id == Id(5) && aim.is_none()));
    }

    /// Who holds all stands two rooms from the end. A try comes next door.
    #[test]
    fn who_came_nearer_goes_on_before_who_goes_is_found_anew() {
        let mut world = world(true);
        let mut choice = choice(&world);
        world.rooms.insert([5, 0], 2);
        let astray = Save { place: Place::Scroll { room: [5, 0], cell: [80, 0], pushed: None }, ..next_door(&world, 7, [1, 2, 1]) };
        found(&mut world, &mut choice, 7, astray);
        assert_eq!(nearest(&choice), [1, 2], "she knows no way");
        let [near, weak] = [(3, [1, 2, 1]), (4, [0, 2, 1])].map(|(id, held)| next_door(&world, id, held));
        found(&mut world, &mut choice, 3, near.clone());
        found(&mut world, &mut choice, 4, weak);
        choice.found(Id(5));
        choice.pick(&world, &mut Dice::new(&[1]));
        assert_eq!(nearest(&choice), [3, 4], "next door it is worth a try without what it takes, and 5 wasn't kept");
        let mut dice = Dice::new(&[1]);
        assert_eq!(by_the_prices(&mut choice, &world, &mut dice), [(1, 2), (2, 2), (3, 1), (4, 1)].map(|(id, price)| (Id(id), price)).into());
        found(&mut world, &mut choice, 6, Save { visit: Visit { held: [1, 2, 9].into(), length: 1 }, ..near });
        assert!(world.archive.find(Id(3)).is_none());
        (0..99).for_each(|_| { choice.pick(&world, &mut dice); });
        assert_eq!(nearest(&choice), [4, 6], "a better save has her place in front");
    }

    /// Undrawn betweentimes, as many are in a long run between two findings of who goes.
    #[test]
    fn a_spot_bettered_again_and_again_keeps_its_turns() {
        let mut world = world(true);
        let mut choice = choice(&world);
        for id in 3..103 {
            let better = next_door(&world, id, [1, 2, id as u8]);
            world.archive.offer(Id(id), Save { place: Place::Scroll { room: [1, 0], cell: [0, 0], pushed: None }, ..better });
            choice.found(Id(id));
            choice.let_join(&world);
        }
        assert_eq!(nearest(&choice).len(), 100, "undrawn");
        let mut dice = Dice::new(&[1]);
        let hers = (0..99).filter(|_| choice.pick(&world, &mut dice).0 == Id(102)).count();
        assert!(world.archive.find(Id(101)).is_none() && hers > 15, "{hers}: a quarter, half of the goal's");
        assert_eq!(nearest(&choice), [102]);
    }

    #[test]
    fn if_who_is_in_front_is_gone_who_is_next_nearest_goes() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let near = next_door(&world, 3, [1, 2, 1]);
        found(&mut world, &mut choice, 3, near.clone());
        world.archive.offer(Id(6), Save { visit: Visit { held: [1, 2, 9].into(), length: 1 }, ..near });
        assert!((0..99).all(|_| choice.pick(&world, &mut dice).0 != Id(3)));
        assert_eq!(nearest(&choice), [1, 2]);
    }

    fn nearest(choice: &Choice) -> Vec<u64> {
        choice.toward[0].nearest()
    }

    #[test]
    fn who_is_the_first_of_all_to_know_a_way_goes_before_who_goes_is_found_anew() {
        for threads in [1, 2] {
            let (mut world, mut choice, mut dice) = (world(true), Choice::new(threads), Dice::new(&[1]));
            let she = world.archive.find(Id(1)).unwrap().clone();
            world.archive.lose(&[Id(1), Id(2)]);
            world.rooms.insert([5, 5], 2);
            let no_way_out = Place::Scroll { room: [5, 5], cell: [0, 0], pushed: None };
            world.archive.offer(Id(3), Save { place: no_way_out, visit: Visit { held: [0, 1, 1].into(), length: 1 }, ..she.clone() });
            choice.new_round(&world);
            while choice.finding.is_some() { choice.hear_who_goes(&world); }
            assert!((0..99).all(|_| choice.pick(&world, &mut dice).1.is_none()));
            world.archive.offer(Id(4), she);
            choice.found(Id(4));
            let goes = |_| { std::thread::sleep(Duration::from_millis(1)); choice.pick(&world, &mut dice).1.is_some() };
            assert!((0..999).any(goes) && nearest(&choice) == [4], "with {threads} threads");
        }
    }

    #[test]
    fn who_was_found_while_who_goes_was_asked_goes_on_in_the_new_answer() {
        let (mut world, mut choice) = (world(true), Choice::new(2));
        let answered = |world: &World, choice: &mut Choice| while choice.finding.is_some() { choice.hear_who_goes(world); };
        choice.finding = Some(choice.finder.ask(world.for_who_goes()));
        world.archive.offer(Id(3), next_door(&world, 3, [1, 2, 1]));
        answered(&world, &mut choice);
        assert_eq!(nearest(&choice), [3]);
        choice.new_round(&world);
        answered(&world, &mut choice);
        assert_eq!(nearest(&choice), [3], "who was in the answer doesn't join again");
    }

    #[test]
    fn a_free_draw_leaves_who_goes_for_a_goal_in_front() {
        let (world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let two = || Drawn::of([((Id(2), 0), 1)].into_iter());
        (choice.crowd, choice.rooms, choice.weighed_at) = (two(), vec![two()], Some((world.made, world.rooms.len())));
        (0..99).for_each(|_| { choice.pick(&world, &mut dice); });
        assert_eq!(nearest(&choice), [1, 2]);
    }

    #[test]
    fn who_was_tried_oftener_goes_less_often() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        (0..99).for_each(|_| world.archive.tried(Id(2), None, 1));
        let newcomer = Save { visit: Visit { held: [1, 3, 0].into(), length: 1 }, ..world.archive.find(Id(2)).unwrap().clone() };
        assert!(world.archive.offer(Id(3), newcomer));
        let mut choice = choice(&world);
        let picked: Vec<Id> = (0..4000).map(|_| choice.pick(&world, &mut dice)).filter(|(_, aim)| aim.is_some()).map(|(id, _)| id).collect();
        let turns = [1, 2, 3].map(|id| picked.iter().filter(|picked| **picked == Id(id)).count() as f64);
        assert!([0, 1].iter().all(|&k| turns[k] > 0.0 && 5.0 * turns[k] < turns[2]), "{turns:?}");
    }

    /// Ten of the twelve who go to the first of two ends are gone, nobody of those who go to the other.
    #[test]
    fn an_end_keeps_its_turns_when_most_who_go_there_are_gone() {
        let mut world = world(true);
        let mut other = choice(&world).toward.remove(0);
        other.end = [9, 9];
        let one = world.archive.find(Id(1)).unwrap().clone();
        let offer = |world: &mut World, id: u64, supply| world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64 % 10, 1], pushed: None }, visit: Visit { held: [1, 2, supply].into(), length: 1 }, ..one.clone() });
        (10..20).for_each(|id| assert!(offer(&mut world, id, 1)));
        let mut choice = choice(&world);
        choice.toward.push(other);
        (20..30).for_each(|id| assert!(offer(&mut world, id, 9)));
        let mut dice = Dice::new(&[1]);
        let ends: Vec<Point> = (0..20_000).filter_map(|_| Some(choice.pick(&world, &mut dice).1?.end)).collect();
        assert!((0.48..0.52).contains(&(ends.iter().filter(|end| **end == [2, 0]).count() as f64 / ends.len() as f64)));
        assert!((9000..11_000).contains(&ends.len()));
    }

    #[test]
    fn goals_have_their_half_however_often_the_few_who_go_were_tried() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        (3..203).for_each(|id| { world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], pushed: None }, ..next_door(&world, id, [0, 0, 0]) }); });
        let mut choice = choice(&world);
        let toward = (0..4000).filter(|_| { let (id, aim) = choice.pick(&world, &mut dice); world.archive.tried(id, None, 1); aim.is_some() }).count();
        assert!((1900..2100).contains(&toward), "{toward}");
        assert_eq!(choice.turns, [4000, toward as u64], "as the minute line tells");
    }

    #[test]
    fn free_play_has_every_turn_once_all_who_go_are_gone() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let other = Save { place: Place::Scroll { room: [5, 0], cell: [0, 0], pushed: None }, ..world.archive.find(Id(1)).unwrap().clone() };
        world.archive = Archive::new(100);
        world.archive.offer(Id(5), other);
        world.made = 9;
        assert!((0..99).map(|_| choice.pick(&world, &mut dice)).all(|(id, aim)| id == Id(5) && aim.is_none()));
        assert!(choice.toward.iter().all(Toward::is_empty));
    }

    /// 200 saves of like weight, each at a place of its own.
    fn many() -> World {
        let mut world = world(false);
        let one = world.archive.find(Id(1)).unwrap().clone();
        for id in 3..202 {
            world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], pushed: None }, look: Some(id as i64), ..one.clone() });
        }
        world
    }

    #[test]
    fn tries_since_the_saves_were_weighed_count_at_once() {
        let (mut world, mut choice, mut dice) = (many(), Choice::new(1), Dice::new(&[1]));
        let mut turns = |world: &World| (0..20_000).filter(|_| choice.pick(world, &mut dice).0 == Id(201)).count() as f64;
        let before = turns(&world);
        (0..99).for_each(|_| world.archive.tried(Id(201), None, 1));
        assert!((0.03..0.25).contains(&(turns(&world) / before)), "a tenth as often, by the root of a hundred");
    }

    #[test]
    fn the_saves_are_weighed_anew_once_one_in_fifty_is_new_or_gone() {
        let (mut world, mut choice, mut dice) = (many(), Choice::new(1), Dice::new(&[1]));
        world.made = 100;
        choice.pick(&world, &mut dice);
        for (id, is_weighed) in (301..).zip([false, false, false, false, true]) {
            let better = Save { visit: Visit { held: [1, 9, 0].into(), length: 1 }, ..world.archive.find(Id(id - 201)).unwrap().clone() };
            assert!(world.archive.offer(Id(id), better));
            world.made += 1;
            choice.gone = 0;
            choice.pick(&world, &mut dice);
            assert_eq!(choice.weighed_at == Some((world.made, world.rooms.len())), is_weighed);
        }
        choice.gone = 5;
        choice.pick(&world, &mut dice);
        assert_eq!(choice.gone, 0);
    }

    fn reached_and_another_dreamt_of(world: &mut World) {
        world.rooms.insert([2, 0], 2);
        world.dreams.extend(came(&[]).into_iter().map(|dream| Dream { ends: vec![End { room: [3, 0], took: Vec::new(), at: 1, through: vec![[1, 0]] }], ..dream }));
    }

    #[test]
    fn many_threads_play_on_until_who_goes_is_found() {
        let (mut world, mut choice, mut dice) = (world(true), Choice::new(2), Dice::new(&[1]));
        let mut goals = |world: &World, choice: &mut Choice| {
            choice.new_round(world);
            (0..99).filter(|_| choice.pick(world, &mut dice).1.is_some()).count()
        };
        let (_still_finding, finding) = channel();
        choice.finding = Some(finding);
        assert_eq!(goals(&world, &mut choice), 0);
        choice.finding = None;
        goals(&world, &mut choice);
        choice.finder.ask(world.for_who_goes()).recv().unwrap(); // after the one before it, on the same thread
        let pick = |world: &World, choice: &mut Choice| { let mut dice = Dice::new(&[1]); (0..99).filter(|_| choice.pick(world, &mut dice).1.is_some()).count() };
        assert!(pick(&world, &mut choice) > 0 && choice.finding.is_none(), "heard at once, not a round later");
        reached_and_another_dreamt_of(&mut world);
        assert!(pick(&world, &mut choice) > 0, "somebody stands there, but who holds more is still on her way");
        choice.new_round(&world);
        assert!((0..99).all(|_| choice.pick(&world, &mut dice).1.is_none_or(|aim| aim.end != [2, 0])));
    }

    #[test]
    fn one_thread_finds_who_goes_every_time() {
        let (world, mut choice) = (world(true), Choice::new(2));
        let (tell, threads) = channel();
        choice.finder = Finder::new(move |world| {
            tell.send(std::thread::current().id()).unwrap();
            find_who_goes(world)
        });
        for _ in 0..3 {
            choice.new_round(&world);
            while choice.finding.is_some() { choice.hear_who_goes(&world); }
        }
        let threads: Vec<_> = threads.try_iter().collect();
        assert_eq!(threads, [threads[0]; 3]);
    }

    #[test]
    fn nobody_is_looked_for_while_there_is_nowhere_to_go_and_at_once_when_there_is() {
        let (mut world, mut choice) = (world(true), Choice::new(2));
        let dreams = std::mem::take(&mut world.dreams);
        for tries in [0, 1000] {
            world.tries = tries;
            choice.new_round(&world);
            assert!(choice.finding.is_none());
        }
        for _ in 0..2 {
            world.dreams = dreams.clone();
            choice.new_round(&world);
            assert!(choice.finding.is_some() || !choice.toward.is_empty(), "found at once, or soon");
            while choice.finding.is_some() { choice.hear_who_goes(&world); }
            assert_eq!((choice.toward.len(), choice.progress.len()), (1, 1));
            choice.has_news = false;
            world.dreams.clear();
            choice.new_round(&world);
            choice.pick(&world, &mut Dice::new(&[1]));
            assert!(choice.finding.is_none() && choice.toward.is_empty() && choice.progress.is_empty() && choice.has_news);
        }
    }

    #[test]
    fn who_goes_is_found_anew_each_round_and_the_last_answer_holds_until_then() {
        for threads in [1, 2] {
            let (mut world, mut choice, mut dice) = (world(true), choice(&world(true)), Dice::new(&[1]));
            choice.threads = threads;
            choice.new_round(&world);
            assert!(threads == 2 || choice.finding.is_none(), "one alone has waited");
            world.archive.lose(&[Id(1)]);
            let goers: Vec<(Id, bool)> = (0..99).map(|_| choice.pick(&world, &mut dice)).map(|(id, aim)| (id, aim.is_some())).collect();
            assert!(goers.contains(&(Id(2), true)) && !goers.iter().any(|(id, _)| *id == Id(1)), "who is gone since goes no more");
        }
    }

    /// Three rooms found one after the other, the oldest with two hundred savers, the newest with one who was tried a lot.
    #[test]
    fn half_of_the_free_turns_go_by_room_the_newest_most_and_the_oldest_never_nothing() {
        let (mut world, mut dice) = (many(), Dice::new(&[1]));
        let one = world.archive.find(Id(1)).unwrap().clone();
        world.rooms = (0..3).map(|room| ([room.into(), 0], room)).collect();
        for room in 1..3 {
            world.archive.offer(Id(300 + room), Save { place: Place::Scroll { room: [room as i64, 0], cell: [0, 0], pushed: None }, look: Some(300 + room as i64), ..one.clone() });
        }
        let mut choice = choice(&world);
        choice.pick(&world, &mut dice);
        (0..9999).for_each(|_| world.archive.tried(Id(302), None, 1));
        let picked: Vec<Id> = (0..20_000).map(|_| choice.pick(&world, &mut dice).0).collect();
        let shares = [302, 301].map(|id| picked.iter().filter(|picked| **picked == Id(id)).count() as f64 / 20_000.0);
        assert!((shares[0] - 6.0 / 22.0).abs() < 0.02 && (shares[1] - 3.0 / 22.0).abs() < 0.02, "{shares:?}: half of 6/11 and of 3/11, the rest is the oldest's");
        let [youngest, oldest] = [201, 3].map(|id| picked.iter().filter(|picked| **picked == Id(id)).count());
        assert!(youngest > 5 * oldest, "{youngest} {oldest}: the ground counts inside a room too");

        world.rooms.insert([3, 0], 3);
        world.archive.offer(Id(303), Save { place: Place::Scroll { room: [3, 0], cell: [0, 0], pushed: None }, look: Some(303), ..one });
        assert!((0..99).any(|_| choice.pick(&world, &mut dice).0 == Id(303)), "a new room has its turns at once");
    }

    #[test]
    fn who_was_found_for_an_end_that_is_sought_no_more_stays() {
        let (mut world, mut choice, mut dice) = (world(true), Choice::new(2), Dice::new(&[1]));
        choice.finding = Some(choice.finder.ask(world.for_who_goes()));
        reached_and_another_dreamt_of(&mut world);
        while choice.finding.is_some() { choice.hear_who_goes(&world); }
        assert!((0..99).all(|_| choice.pick(&world, &mut dice).1.is_none()));
    }

    #[test]
    fn what_was_learnt_since_is_used_from_the_next_round_on_though_nobody_was_tried() {
        let mut world = world(true);
        let mut choice = choice(&world);
        assert_eq!(choice.toward[0].search.asks.things.len(), 1);
        world.dreams = came(&[]);
        choice.new_round(&world);
        assert_eq!(choice.toward[0].search.asks.things.len(), 0);
    }

    #[test]
    fn who_is_gone_since_the_last_look_plays_no_more() {
        let (mut world, mut dice) = (world(false), Dice::new(&[1]));
        let mut choice = choice(&world);
        choice.pick(&world, &mut dice);
        let better = Save { visit: Visit { held: [1, 3, 9].into(), length: 1 }, ..world.archive.find(Id(1)).unwrap().clone() };
        world.archive.offer(Id(3), better);
        assert_eq!(choice.pick(&world, &mut dice).0, Id(3));
    }
}
