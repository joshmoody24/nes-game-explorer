//! Threads that each have a console of their own, and do together whatever they are given.
#![forbid(unsafe_code)]
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::sync::mpsc::{channel, Sender};
use std::sync::Arc;
use std::thread;

use anyhow::{Context, Result};

use crate::console::Console;
use crate::dice::Dice;
use crate::dreams::Origin;
use crate::log::{Id, Packer, Reader};
use crate::play::{Experience, Rules};

/// What a thread has for as long as it lives.
pub struct Player {
    pub console: Console,
    pub experience: Experience,
    pub dice: Dice,
    pub packer: Packer,
    /// How many of the run's anchors its experience holds
    pub anchors: usize,
}

impl Player {
    /// A stored save's state.
    pub fn state(&mut self, log: &Reader, id: Id) -> Result<Vec<u8>> {
        self.packer.unpack(log, &log.save(id)?.state)
    }

    /// The save as the start of a dream.
    pub fn stands(&mut self, log: &Reader, id: Id) -> Result<Origin> {
        let save = log.save(id)?;
        Ok(Origin { state: self.packer.unpack(log, &save.state)?, position: save.position, way_in: Vec::new() })
    }

    /// The save from which its line came into its room, and the buttons that led in; the save itself where the line began in the room.
    pub fn comes_in(&mut self, log: &Reader, rules: &Rules, id: Id) -> Result<Origin> {
        let mut inside = log.save(id)?;
        let room = inside.place.room();
        while inside.parent != Id(0) {
            let parent = log.save(inside.parent)?;
            if parent.place.room() != room {
                let way_in = inside.presses.iter().map(|&press| rules.presses[usize::from(press)]).collect();
                return Ok(Origin { state: self.packer.unpack(log, &parent.state)?, position: parent.position, way_in });
            }
            inside = parent;
        }
        self.stands(log, id)
    }
}

/// What a console is made of.
#[derive(Clone)]
pub struct Game {
    pub core: PathBuf,
    pub rom: PathBuf,
    /// The ROM's translated code for this core
    pub pieces: Option<PathBuf>,
}

impl Game {
    pub fn console(&self) -> Result<Console> {
        Console::open(&self.core, &self.rom, self.pieces.as_deref())
    }
}

type Job = Box<dyn FnOnce(&mut Player) + Send>;

pub struct Pool(Vec<Sender<Job>>);

impl Pool {
    /// first: the run's first state (Packer). seeds: what a thread's dice start from, beside its number.
    pub fn new(game: &Game, threads: usize, first: &[u8], seeds: [i64; 2]) -> Result<Self> {
        (0..threads).map(|number| {
            let (jobs, given) = channel::<Job>();
            let (ready, is_ready) = channel();
            let (game, first) = (game.clone(), first.to_vec());
            thread::spawn(move || {
                let player = || -> Result<Player> {
                    let console = game.console()?;
                    let [seed, so_far] = seeds;
                    Ok(Player { experience: Experience::new(&console), console, dice: Dice::new(&[seed, number as i64, so_far]), packer: Packer::new(&first)?, anchors: 0 })
                };
                match player() {
                    Ok(mut player) => {
                        let _ = ready.send(Ok(()));
                        given.into_iter().for_each(|job| job(&mut player));
                    }
                    Err(error) => { let _ = ready.send(Err(error)); }
                }
            });
            is_ready.recv().context("a thread died")??;
            Ok(jobs)
        }).collect::<Result<_>>().map(Pool)
    }

    /// Has every thread do the same thing at once, and waits for all.
    pub fn each<R: Send + 'static>(&self, thing: impl Fn(&mut Player) -> Result<R> + Send + Sync + 'static) -> Result<Vec<R>> {
        let thing = Arc::new(thing);
        let waiting: Vec<_> = self.0.iter().map(|jobs| {
            let (thing, (tell, told)) = (thing.clone(), channel());
            jobs.send(Box::new(move |player| {
                let answer = thing(player);
                drop(thing); // before it tells: what a thing holds, such as a run's locked file, is free once each returns
                let _ = tell.send(answer);
            })).map(|()| told)
        }).collect::<Result<_, _>>().ok().context("a thread died")?;
        waiting.into_iter().map(|told| told.recv().context("a thread died")?).collect()
    }

    /// What of answers for each of things, in their order.
    pub fn map<T: Send + Sync + 'static, R: Send + 'static>(&self, things: Vec<T>, of: impl Fn(&mut Player, &T) -> Result<R> + Send + Sync + 'static) -> Result<Vec<R>> {
        let next = AtomicUsize::new(0);
        let parts = self.each(move |player| {
            let mine = std::iter::from_fn(|| { let k = next.fetch_add(1, Relaxed); things.get(k).map(|thing| (k, thing)) });
            mine.map(|(k, thing)| Ok((k, of(player, thing)?))).collect::<Result<Vec<_>>>()
        })?;
        let mut answers: Vec<_> = parts.into_iter().flatten().collect();
        answers.sort_unstable_by_key(|(k, _)| *k);
        Ok(answers.into_iter().map(|(_, answer)| answer).collect())
    }
}
