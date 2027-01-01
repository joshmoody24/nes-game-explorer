//! What play_on's words mean: the run's world, the threads that play in it, and the story told of it.
use std::{collections::BTreeMap, path::PathBuf, sync::{Arc, Mutex, RwLock, RwLockReadGuard}, time::Instant};

use anyhow::{ensure, Context, Result};
use explorer_core::{archive::Save, dice::Dice, file::Began, goals::{self, Goal}, place::Point, play::Learned, player::Whereabouts, pool::{Game, Pool}, world::World};

use crate::{dream, few::{self, FEW}, price::{self, Price}, tree::{Arrived, Saver, Tree}};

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
    pub frames: u64,
}

impl Way {
    pub fn new(game: &Game, threads: usize, began: &Began, world: World, seed: i64, out: PathBuf) -> Result<Self> {
        let pool = Pool::new(game, threads, &began.first)?;
        pool.begin_anew([seed, 0])?;
        Ok(Way { pool, threads, whereabouts: began.whereabouts, world: Arc::new(RwLock::new(world)), dice: Dice::new(&[seed]), out, began: Instant::now(), frames: 0 })
    }

    fn world(&self) -> RwLockReadGuard<'_, World> {
        self.world.read().expect("a thread died")
    }

    fn say(&self, what: &str) {
        println!("{:7.1}M {:5.0}s {what}", self.frames as f64 / 1e6, self.began.elapsed().as_secs_f64());
    }

    pub fn goal_with_fewest(&self, rounds: &BTreeMap<Goal, u32>) -> Option<Goal> {
        goals::searches(&self.world()).into_iter().map(|(end, search)| wished(end, &search)).min_by_key(|goal| rounds.get(goal).copied().unwrap_or(0))
    }

    pub fn price_of(&self, goal: Goal) -> Arc<Price> {
        let search = goals::searches(&self.world()).into_iter().find(|(end, search)| wished(*end, search) == goal).expect("it is a goal").1;
        self.say(&format!("GOAL {goal:?}. It takes {:?}, and uses up {:?}", search.asks.last.iter().map(|way| &way.took).collect::<Vec<_>>(), search.asks.use_up().collect::<Vec<_>>()));
        Arc::new(Price::new(goal, Arc::new(search)))
    }

    pub fn dream(&mut self, goal: Option<Goal>, frames: u64) -> Result<()> {
        let end = goal.and_then(|goal| goal.room());
        let dreams = dream::dream(&self.pool, self.threads, self.whereabouts, &self.world.read().expect("a thread died"), end, frames, &mut self.dice)?;
        self.frames += dreams.iter().map(|dream| dream.frames).sum::<u64>();
        if !dreams.is_empty() { self.say(&format!("  DREAM {}: {}", if end.is_some() { "with less" } else { "at the front, all lent" }, dream::told(&dreams))); }
        self.world.write().expect("a thread died").dreamt(dreams);
        Ok(())
    }

    /// Of the cheapest for the goal, of each place one: twice as many to draw from in each round, so others begin
    pub fn who_begins(&mut self, price: &Price, round: u32) -> Vec<Saver> {
        let world = self.world.read().expect("a thread died");
        let mut all: Vec<(u64, _, &Save)> = world.archive.saves().filter_map(|(id, save)| Some((price.of(&world, save)?, id, save))).collect();
        all.sort_by_key(|&(price, id, _)| (price, id));
        let mut seen = std::collections::BTreeSet::new();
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
                world.tried(explorer_core::play::Tried { start: few[k % few.len()].id, for_a_goal: true, ..tried });
                arrived.extend(one);
            }
            if !arrived.is_empty() { first_at.get_or_insert(tries); }
        }
        if arrived.is_empty() { self.say(&format!("  TURNS BACK: nobody came nearer in {tries} tries, from {}", self.told(price, few))); }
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
        few.iter().map(|Saver { save, .. }| {
            let held: Vec<String> = price.supplies().iter().map(|&byte| format!("{byte}:{}", world.archive.hoard.of_byte(&save.visit.held, byte))).collect();
            format!("{:?} {} price {} {}", save.place.room().unwrap_or([99, 99]), held.join(" "), price.of(&world, save).map_or("-".into(), |its| its.to_string()), price::told(&world, price.next(&world, save)))
        }).collect::<Vec<_>>().join(" | ")
    }

    /// x,y byte amount,amount..: the price for one who stands in that room, were she to hold so much
    pub fn tell_prices(&self, args: &[String]) -> Result<()> {
        ensure!(args.len() == 3, "x,y byte amounts");
        let at: Vec<i64> = args[0].split(',').map(str::parse).collect::<Result<_, _>>()?;
        let byte: usize = args[1].parse()?;
        let world = self.world();
        let save = world.archive.saves().map(|one| one.1).find(|save| save.place.room() == Some([at[0], at[1]])).context("nobody stands there")?;
        for (end, search) in goals::searches(&world) {
            let price = Price::new(wished(end, &search), Arc::new(search));
            let k = world.archive.hoard.0.iter().position(|entry| entry.byte == byte && entry.is_amount()).context("no such supply")?;
            println!("GOAL {:?} took {:?} supplies {:?}", price.goal, price.search.asks.last.iter().map(|way| &way.took).collect::<Vec<_>>(), price.supplies());
            for amount in args[2].split(',') {
                let mut held = save.visit.held.to_vec();
                held[k] = amount.parse()?;
                let mut one = save.clone();
                one.visit.held = held.into();
                println!("  {amount} of {byte}: {}", self.told(&price, &[Saver { id: one.parent, save: one }]));
            }
        }
        Ok(())
    }
}

/// As turns.rs's Toward::goal has it
fn wished(end: Point, search: &goals::Search) -> Goal {
    search.asks.last.iter().find_map(|way| way.moves).unwrap_or(Goal::Stand(end))
}
