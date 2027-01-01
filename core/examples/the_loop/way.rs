//! What play_on's words mean: the run's world, the threads that play in it, and the story told of it.
use std::{collections::{BTreeMap, BTreeSet}, path::PathBuf, sync::{Arc, Mutex, RwLock, RwLockReadGuard}, time::Instant};

use anyhow::{Context, Result};
use explorer_core::{archive::Save, counts::Kind, dice::Dice, dreams::{self, Dream, Move}, fights, file::Began, game, goals::{self, Goal}, keep::Visit, lines::Id, place::{Place, Point}, play::Learned, player::Whereabouts, pool::{Game, Pool}, world::World};

use crate::{dream::{self, Dreamers}, few::{self, FEW}, price::{self, Price}, can::can_use_up, tree::{Arrived, Saver, Tree}};

const FEWEST_TRIES: usize = 64; // before a cut, so that no single lucky first decides
const AT_ONCE: usize = 8; // tries of a tree before all look at each other's

pub struct Way {
    pool: Pool,
    threads: usize,
    whereabouts: Whereabouts,
    world: Arc<RwLock<World>>,
    dice: Dice,
    out: PathBuf,
    began: Instant,
    /// How many dreams the file told of
    dreamt_before: usize,
    pub frames: u64,
}

impl Way {
    pub fn new(game: &Game, threads: usize, began: &Began, world: World, seed: i64, out: PathBuf) -> Result<Self> {
        let pool = Pool::new(game, threads, &began.first)?;
        pool.begin_anew([seed, 0])?;
        Ok(Way { pool, threads, whereabouts: began.whereabouts, dreamt_before: world.dreams.len(), world: Arc::new(RwLock::new(world)), dice: Dice::new(&[seed]), out, began: Instant::now(), frames: 0 })
    }

    fn world(&self) -> RwLockReadGuard<'_, World> {
        self.world.read().expect("a thread died")
    }

    fn say(&self, what: &str) {
        println!("{:7.1}M {:5.0}s {what}", self.frames as f64 / 1e6, self.began.elapsed().as_secs_f64());
    }

    pub fn was_in(&self, room: Point) -> bool {
        self.world().rooms.contains_key(&room)
    }

    pub fn goal_with_fewest(&self, rounds: &BTreeMap<Goal, u32>) -> Option<Goal> {
        goals::searches(&self.world()).into_iter().map(|(end, search)| wished(end, &search)).min_by_key(|goal| rounds.get(goal).copied().unwrap_or(0))
    }

    /// None: it's a goal no longer
    pub fn price_of(&self, goal: Goal) -> Option<Arc<Price>> {
        let search = goals::searches(&self.world()).into_iter().find(|(end, search)| wished(*end, search) == goal)?.1;
        let price = Price::new(goal, search, &self.world());
        self.say(&format!("GOAL {goal:?}. It takes {}", price.told_need()));
        Some(Arc::new(price))
    }

    /// What does this goal take, or a way on from the newest room, if there is none? Of what is enough, half is asked for next, until that came to nothing often.
    pub fn dream(&mut self, goal: Option<Goal>, frames: u64) -> Result<()> {
        let rooms = goal.map_or(Vec::new(), |goal| rooms_before(&self.world(), goal));
        let dreams = self.dreamers().with_all(&rooms, frames)?;
        self.say(&format!("  DREAM, all lent: {}", dream::told(&dreams)));
        self.wake(goal, dreams);
        let Some(Goal::Stand(end)) = goal else { return Ok(()) };
        loop {
            let dreams = self.dreamers().with_less(end, frames * FEW as u64)?; // no longer than all of the few together
            if dreams.is_empty() { return Ok(()) }
            self.say(&format!("  DREAM, with less: {}", dream::told(&dreams)));
            self.wake(goal, dreams);
        }
    }

    fn dreamers(&mut self) -> Dreamers<'_> {
        Dreamers { pool: &self.pool, threads: self.threads, whereabouts: self.whereabouts, world: self.world.clone(), dice: &mut self.dice }
    }

    /// The world keeps what they tell. Once they surely tell how she comes to the goal, what was dreamt of it before this program began says nothing any more: that lent notes of doors opened elsewhere.
    fn wake(&mut self, goal: Option<Goal>, dreams: Vec<Dream>) {
        self.frames += dreams.iter().map(|dream| dream.frames).sum::<u64>();
        let mut world = self.world.write().expect("a thread died");
        if let Some(Goal::Stand(end)) = goal {
            if dreams.iter().filter(|dream| world.came_to(end, dream).is_some()).count() >= dreams::NO_LUCK {
                let of_old = world.dreams.len().min(self.dreamt_before);
                let rooms: BTreeSet<Point> = dreams.iter().map(|dream| dream.room).collect();
                for old in world.dreams[..of_old].iter_mut().filter(|old| rooms.contains(&old.room)) { (old.ends, old.tries) = (Vec::new(), None); }
            }
        }
        world.dreamt(dreams);
    }

    /// Of the cheapest for the goal, of each place one: twice as many to draw from in each round, so others begin
    pub fn who_begins(&mut self, price: &Price, round: u32) -> Vec<Saver> {
        let world = self.world.read().expect("a thread died");
        let mut all: Vec<(u64, _, &Save)> = world.archive.saves().filter_map(|(id, save)| Some((price.of(&world, save)?, id, save))).collect();
        all.sort_by_key(|&(price, id, _)| (price, id));
        let mut seen = BTreeSet::new();
        all.retain(|(.., save)| seen.insert(save.place));
        all.truncate(FEW << round);
        let merits: Vec<Vec<i64>> = all.iter().map(|(its, _, save)| few::merits(*its, true, save, &world.archive.hoard, &price.supplies())).collect();
        let few: Vec<Saver> = few::by_contests(&merits, &mut self.dice).into_iter().map(|k| Saver { id: all[k].1, save: all[k].2.clone() }).collect();
        drop(world);
        self.say(&format!("  BEGIN, of {}: {}", merits.len(), self.told(price, &few)));
        few
    }

    pub fn has_reached(&self, price: &Price, few: &[Saver]) -> bool {
        few.iter().any(|one| price.is_reached(&self.world(), &one.save))
    }

    /// Each grows a tree; who came nearer. It goes on for twice the tries that the first needed, or until the frames are over.
    pub fn grow(&mut self, price: &Arc<Price>, few: &[Saver], until: u64) -> Result<Vec<Arrived>> {
        let trees: Vec<Arc<Mutex<Tree>>> = {
            let world = self.world.read().expect("a thread died");
            (0..self.threads.max(few.len())).map(|k| {
                let one = &few[k % few.len()];
                Arc::new(Mutex::new(Tree::new(k % few.len(), one, price.of(&world, &one.save).unwrap_or(u64::MAX), &world, Dice::new(&[self.dice.throw() as i64]))))
            }).collect()
        };
        let learned = { let world = self.world(); Arc::new(Learned { hoard: world.archive.hoard.clone(), pushed: world.pushed.clone() }) };
        let (mut arrived, mut tries, mut first_at): (Vec<Arrived>, usize, Option<usize>) = (Vec::new(), 0, None);
        let mut came: BTreeMap<Point, usize> = BTreeMap::new();
        while self.frames < until && first_at.is_none_or(|first| tries < FEWEST_TRIES.max(2 * first)) {
            let (world, whereabouts, learned, price) = (self.world.clone(), self.whereabouts, learned.clone(), price.clone());
            let round = self.pool.map(trees.clone(), move |player, tree| {
                let (world, mut tree) = (world.read().expect("a thread died"), tree.lock().expect("a thread died"));
                (0..AT_ONCE).map(|_| tree.goes_on(player, &world, &whereabouts, &learned, &price)).collect::<Result<Vec<_>>>()
            })?;
            let mut world = self.world.write().expect("a thread died");
            for (k, (tried, beside, one)) in round.into_iter().enumerate().flat_map(|(k, tries)| tries.into_iter().map(move |one| (k, one))) {
                self.frames += tried.frames + beside;
                tries += 1;
                tried.came.iter().collect::<BTreeSet<_>>().into_iter().for_each(|&room| *came.entry(room).or_default() += 1);
                world.tried(explorer_core::play::Tried { start: few[k % few.len()].id, for_a_goal: true, ..tried });
                arrived.extend(one);
            }
            if !arrived.is_empty() { first_at.get_or_insert(tries); }
        }
        if arrived.is_empty() {
            let mut best: BTreeMap<Option<Point>, (u64, Saver)> = BTreeMap::new();
            for tree in &trees {
                for (its, one) in tree.lock().expect("a thread died").cheapest(&self.world(), price) {
                    let old = best.entry(one.save.place.room()).or_insert_with(|| (its, one.clone()));
                    if its < old.0 { *old = (its, one); }
                }
            }
            let best: Vec<Saver> = best.into_values().map(|(_, one)| one).collect();
            self.say(&format!("  CHEAPEST in each room, before standing still: {}", self.told(price, &best)));
        }
        if arrived.is_empty() { self.say(&format!("  TURNS BACK: nobody came nearer in {tries} tries, from {}; tries that came to each room: {came:?}", self.told(price, few))); }
        Ok(arrived)
    }

    /// The few of those who came nearer, written into the world.
    pub fn go_on(&mut self, price: &Price, few: &[Saver], arrived: Vec<Arrived>) -> Vec<Saver> {
        let mut world = self.world.write().expect("a thread died");
        let merits: Vec<Vec<i64>> = arrived.iter().map(|one| few::merits(one.price, one.can_use_up, &one.save, &world.archive.hoard, &price.supplies())).collect();
        let on: Vec<Saver> = few::by_contests(&merits, &mut self.dice).into_iter().map(|k| {
            let Arrived { from, presses, save, .. } = &arrived[k];
            let root = &few[*from];
            let (id, save) = world.line_goes_on(&root.save, presses.clone(), Save { parent: root.id, ..save.clone() });
            world.archive.offer(id, save.clone());
            Saver { id, save }
        }).collect();
        drop(world);
        self.say(&format!("  {} came nearer, go on: {}", arrived.len(), self.told(price, &on)));
        on
    }

    /// The buttons stay, if she stands there
    pub fn tell_the_end(&self, price: &Price, few: &[Saver]) {
        let world = self.world();
        let Some(one) = few.iter().find(|one| price.is_reached(&world, &one.save)) else { return };
        let ways: Result<Vec<u8>> = world.lines.way(one.id);
        self.say(&format!("ARRIVED at {:?}: {}", price.goal, self.told(price, std::slice::from_ref(one))));
        match ways {
            Ok(way) => std::fs::write(self.out.join(format!("line-{}.txt", one.id.0)), format!("{way:?}\n")).expect("the folder is there"),
            Err(error) => self.say(&format!("  her buttons aren't known: {error}")),
        }
    }

    /// Where each stands, what she holds of what the goal takes, what the rest costs, and what she does next
    fn told(&self, price: &Price, few: &[Saver]) -> String {
        let world = self.world();
        let mut alike: BTreeMap<String, usize> = BTreeMap::new();
        few.iter().map(|Saver { save, .. }| {
            let held: Vec<String> = price.supplies().iter().map(|&byte| format!("{byte}:{}", world.archive.hoard.of_byte(&save.visit.held, byte))).collect();
            format!("{:?} {} price {} {}", save.place.room().unwrap_or([99, 99]), held.join(" "), price.of(&world, save).map_or("-".into(), |its| its.to_string()), price::told(&world, price.next(&world, save)))
        }).for_each(|one| *alike.entry(one).or_default() += 1);
        alike.iter().map(|(one, times)| format!("{times}x {one}")).collect::<Vec<_>>().join(" | ")
    }

    /// x,y byte=amount,byte=amount ..: the price of each goal for who comes into that room, were she to hold so much
    pub fn tell_prices(&self, args: &[String]) -> Result<()> {
        let at = point(&args[0])?;
        let world = self.world();
        let hoard = &world.archive.hoard;
        let came_in = |id: Id, save: &Save| save.came_in.as_ref().is_some_and(|entrance| entrance.by == id);
        let (id, save) = world.archive.saves().find(|(id, save)| save.place.room() == Some(at) && came_in(*id, save)).context("nobody came in there")?;
        for one in world.pushed.iter().filter(|one| Some(one.room) == save.place.room()) {
            let fight = fights::to_its_end(&world, one).and_then(|moves| fights::fight(&world, moves, None));
            println!("NUMBER {} at {:?} from {:?}, {} marks; steps {:?}, uses {:?}", one.number, one.at, one.from, one.leaves.len(), fight.as_ref().map(|way| way.last.upto), fight.map(|way| way.uses));
        }
        let mut levels: BTreeMap<_, [usize; 2]> = BTreeMap::new();
        for (id, its) in world.archive.saves().filter(|(_, its)| its.place.room() == save.place.room()) {
            if let Place::Scroll { pushed, .. } = its.place { levels.entry(pushed).or_default()[usize::from(came_in(id, its))] += 1; }
        }
        println!("LEVELS {levels:?}");
        println!("HOARD {:?}", hoard.0.iter().filter(|entry| entry.kind != Kind::Item).map(|entry| (entry.byte, entry.mask, entry.kind)).collect::<Vec<_>>());
        for (end, search) in goals::searches(&world) {
            let price = Price::new(wished(end, &search), search, &world);
            println!("GOAL {:?} took {:?} supplies {:?}", price.goal, price.search.asks.last.iter().map(|way| &way.took).collect::<Vec<_>>(), price.supplies());
            for holder in &args[1..] {
                let (mut held, mut place) = (save.visit.held.to_vec(), save.place);
                for one in holder.split(',') {
                    let (byte, amount) = one.split_once('=').context("byte=amount")?;
                    let (byte, amount) = (byte.parse::<usize>()?, amount.parse::<u8>()?);
                    if let (Place::Scroll { pushed, .. }, true) = (&mut place, hoard.0.iter().all(|entry| entry.byte != byte)) { *pushed = Some((Move::down(byte), amount)); }
                    for (entry, held) in hoard.0.iter().zip(&mut held).filter(|(entry, _)| entry.byte == byte) {
                        *held = if entry.kind == Kind::Down { !amount } else { amount & entry.mask };
                    }
                }
                let one = Save { visit: Visit { held: held.into(), ..save.visit.clone() }, place, ..save.clone() };
                println!("  {holder}: {}", self.told(&price, &[Saver { id, save: one }]));
            }
            let (supplies, its_hoard) = (price.supplies(), hoard.clone());
            let there: Vec<_> = world.archive.saves().filter(|(_, its)| its.place.room() == save.place.room()).map(|(_, its)| its.state.clone()).take(200).collect();
            let uses = self.pool.map(there, move |player, state| {
                let mut state = player.packer.unpack(state)?;
                supplies.iter().for_each(|&byte| state[player.console.offset(byte)] = 9);
                [0, 4].into_iter().map(|press| {
                    player.console.load(&state)?;
                    player.console.hold(game::PRESSES[press], 8);
                    let now = player.console.now()?;
                    supplies.iter().map(|&byte| can_use_up(&mut player.console, &now, &its_hoard, &[byte].into())).collect::<Result<Vec<_>>>()
                }).collect::<Result<Vec<_>>>()
            })?;
            let mut times = BTreeMap::new();
            uses.into_iter().for_each(|one| *times.entry(one).or_insert(0) += 1);
            println!("  who there can use up each, as she stands and after SELECT: {times:?}");
        }
        Ok(())
    }
}

/// From where its last step is made, as far as dreams told
fn rooms_before(world: &World, goal: Goal) -> Vec<Point> {
    let last: BTreeSet<u32> = goals::searches(world).into_iter().filter(|(end, search)| wished(*end, search) == goal).flat_map(|(_, search)| search.asks.last).map(|way| way.last.room).collect();
    world.rooms.iter().filter(|(_, number)| last.contains(number)).map(|(room, _)| *room).collect()
}

/// As turns.rs's Toward::goal has it
fn wished(end: Point, search: &goals::Search) -> Goal {
    search.asks.last.iter().find_map(|way| way.moves).unwrap_or(Goal::Stand(end))
}

/// x,y
pub fn point(written: &str) -> Result<Point> {
    let (x, y) = written.split_once(',').context("x,y")?;
    Ok([x.parse()?, y.parse()?])
}
