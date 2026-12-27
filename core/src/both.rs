//! Lending and dreaming of numbers in one asking: a copy of one of the room's saves holds each thing that some save holds, or not, by a coin, so that whoever a
//! boss is dead for meets him too. She plays on; what is new is taken apart as in lend.rs, and of the numbers that moved it is asked what if they went on, as in dreams.rs.
#![forbid(unsafe_code)]
use rustc_hash::FxHashSet;

use crate::console::Console;
use crate::dice::Dice;
use crate::dreams::{Asked, Dream, Learned, Moves, Player, Watched};
use crate::lend::{Lender, Line, STEPS};
use crate::place::Point;
use crate::play::Rules;

/// One room asked for frames at most. rooms: where somebody stood.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, rooms: &FxHashSet<Point>, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let player = Player::new(console, rules, learned.still(), frames);
    let lender = Lender::new(player, learned.known, rooms, learned.things, &[]);
    let mut asking = Asking { lender, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), moves: Moves::default(), asked };
    while !asked.origins.is_empty() && asking.dream().is_some() {}
    let Asking { lender: Lender { player, left, ends, .. }, moves, .. } = asking;
    Dream { room: asked.room, both: true, left, ends, found: moves.named.into_values().collect(), frames: player.frames, seed }
}

struct Asking<'a> {
    lender: Lender<'a>,
    dice: Dice,
    moves: Moves,
    asked: &'a Asked,
}

impl<'a> Asking<'a> {
    /// None, here and below: the frames are spent.
    fn dream(&mut self) -> Option<()> {
        let buttons = self.lender.player.any_buttons(STEPS, &mut self.dice);
        if let Some(line) = self.lender.one_to_go_on(&mut self.dice) {
            return self.lender.follow(line, buttons, |_, _, _| ());
        }
        let copy = self.someone()?;
        let (rules, mut watched) = (self.lender.player.rules, Watched::new(self.asked.room, copy.now.clone()));
        self.lender.follow(copy, buttons.clone(), |console, camera, now| watched.see(console, rules, camera, now))?;
        self.moves.ask(&mut self.lender.player, &watched, &buttons, self.lender.things, &mut self.dice)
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
