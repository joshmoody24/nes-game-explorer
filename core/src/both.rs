//! Lending and weakening in one asking: a copy of one of the room's saves holds each thing that some save holds, or not, by a coin, so that whoever a boss
//! is dead for meets him too. She plays on; what is new is taken apart as in lend.rs. The same tries show which numbers fall, and as soon as some do, every
//! other try sets some of them nearly gone, as in dreams.rs. What she reaches only so is no room to go to.
#![forbid(unsafe_code)]
use rustc_hash::FxHashSet;

use crate::console::Console;
use crate::dice::Dice;
use crate::dreams::{self, falling, weigh, Asked, Dream, Falls, Judged, Learned, Player, LOOK};
use crate::lend::{Lender, Line, STEPS};
use crate::place::Point;
use crate::play::Rules;

/// One room asked for frames at most. rooms: where somebody stood.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, rooms: &FxHashSet<Point>, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let player = Player::new(console, rules, learned.still(), frames);
    let balance = vec![0; learned.known.never_changed().len()];
    let lender = Lender::new(player, learned.known, rooms, learned.things, &[]);
    let mut asking = Asking { lender, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), balance, judged: Judged::default(), asked };
    while !asked.origins.is_empty() && asking.dream().is_some() {}
    let Asking { lender: Lender { player, left, ends, .. }, judged, .. } = asking;
    Dream { room: asked.room, both: true, left, ends, found: judged.named.into_values().collect(), frames: player.frames, seed }
}

struct Asking<'a> {
    lender: Lender<'a>,
    dice: Dice,
    /// Of each byte (dreams::weigh)
    balance: Vec<i32>,
    judged: Judged,
    asked: &'a Asked,
}

impl<'a> Asking<'a> {
    /// None, here and below: the frames are spent.
    fn dream(&mut self) -> Option<()> {
        let low: Vec<usize> = falling(&self.balance, self.lender.things).into_iter().filter(|&byte| self.judged.is_open(byte)).collect();
        if !low.is_empty() && self.dice.below(2) == 1 {
            let copy = self.someone()?;
            return self.lender.player.weaken(&copy.now, &low, &mut self.judged, &mut self.dice);
        }
        let buttons = self.lender.player.any_buttons(STEPS, &mut self.dice);
        match self.lender.one_to_go_on(&mut self.dice) {
            Some(line) => self.lender.follow(line, buttons, |_, _, _| ()),
            None => self.untouched(buttons),
        }
    }

    /// A try with nothing set low.
    fn untouched(&mut self, buttons: Vec<u16>) -> Option<()> {
        let copy = self.someone()?;
        let (start, from) = (copy.now.clone(), copy.now_at);
        let (mut falls, mut told, mut steps) = (None::<Falls>, None, 0);
        self.lender.follow(copy, std::iter::once(0).chain(buttons).collect(), |console, camera, now| {
            let falls = falls.get_or_insert_with(|| Falls::new(console, &start, now, from));
            falls.follow(camera);
            steps += 1;
            if steps <= dreams::STEPS {
                falls.count(console.whole_memory(now));
            }
            if steps == dreams::STEPS + LOOK { // so that a scroll begun is seen
                told = Some(falls.told(camera));
            }
        })?;
        told.into_iter().for_each(|told| weigh(&mut self.balance, told));
        Some(())
    }

    fn someone(&mut self) -> Option<Line<'a>> {
        loop {
            self.lender.player.pays(1)?;
            let origin = &self.asked.origins[self.dice.below(self.asked.origins.len() as u64) as usize];
            let mut held: Vec<_> = self.lender.things.iter().copied().filter(|_| self.dice.below(2) == 1).collect();
            self.dice.shuffle(&mut held);
            if let Some(line) = self.lender.led_in(self.lender.holds(origin, held), self.asked.room)? {
                return Some(line);
            }
        }
    }
}
