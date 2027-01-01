//! One who goes on, and what grows from her: random tries from any save, kept by the archive's rules, as a dream has it (lend.rs's OwnWorld). Nothing is lent.
use anyhow::Result;
use explorer_core::{archive::{Archive, Save}, dice::Dice, lines::{Id, Lines}, listening::{self, WaitsEnd}, place::Point, play::{explore, By, Learned, Start, Tried}, player::Whereabouts, pool::Player, world::World};

use crate::{can::can_use_up, price::Price};

const STANDS_STILL: u32 = (explorer_core::play::STEPS_PER_TRY as u32) * explorer_core::play::FRAMES_PER_STEP; // as long as a try

#[derive(Clone)]
pub struct Saver {
    pub id: Id,
    pub save: Save,
}

/// Who came nearer to the goal
#[derive(Clone)]
pub struct Arrived {
    /// Of the few, who she came from, and what was pressed since
    pub from: usize,
    pub presses: Vec<u8>,
    pub save: Save,
    pub price: u64,
    pub can_use_up: bool,
}

pub struct Tree {
    from: usize,
    root: Option<Point>,
    price: u64,
    archive: Archive,
    lines: Lines,
    waits_end: WaitsEnd,
    dice: Dice,
}

impl Tree {
    pub fn new(from: usize, root: &Saver, price: u64, world: &World, dice: Dice) -> Self {
        let (mut archive, mut lines) = (Archive::new(usize::MAX), Lines::default());
        archive.hoard = world.archive.hoard.clone();
        let id = lines.begin(root.save.state.clone());
        archive.offer(id, root.save.clone());
        Tree { from, root: root.save.place.room(), price, archive, lines, waits_end: WaitsEnd::default(), dice }
    }

    /// Of each place the foremost, the likelier the fewer began there; half of them from the room where it all began, or a big tree forgets its wall.
    fn next(&mut self) -> (Id, Save) {
        let near = self.dice.chance(0.5);
        let those: Vec<(Id, &Save)> = self.archive.foremost().filter(|(_, save)| !near || save.place.room() == self.root).collect();
        let those = if those.is_empty() { self.archive.foremost().collect() } else { those };
        let weight = |save: &Save| 1.0 / (1 + save.tries) as f64;
        let mut left = self.dice.share() * those.iter().map(|(_, save)| weight(save)).sum::<f64>();
        let (id, save) = those.iter().find(|(_, save)| { left -= weight(save); left <= 0.0 }).unwrap_or(&those[0]);
        (*id, (*save).clone())
    }

    pub fn cheapest(&self, world: &World, price: &Price) -> Vec<(u64, Saver)> {
        self.archive.saves().filter_map(|(id, save)| Some((price.of(world, save)?, Saver { id, save: save.clone() }))).collect()
    }

    /// One try: what the run learns from it, the frames beside, and who came nearer
    pub fn goes_on(&mut self, player: &mut Player, world: &World, whereabouts: &Whereabouts, learned: &Learned, price: &Price) -> Result<(Tried, u64, Option<Arrived>)> {
        let (id, save) = self.next();
        let start = Start { place: save.place, position: save.position, before: save.before, length: save.visit.length, state: player.packer.unpack(&save.state)?, by: By::Random, way: Vec::new() };
        let segment = explore(&mut player.console, whereabouts, &mut self.waits_end, learned, &start, &mut self.dice, |_, _, _| ())?;
        self.archive.tried(id, save.place.room(), segment.tried.frames);
        let mut nearest: Option<(u64, Id)> = None;
        for (place, find) in segment.finds.into_iter().flat_map(|(place, finds)| finds.into_iter().map(move |find| (place, find))) {
            if !self.archive.wants(&place, &find.visit()) { continue }
            let presses = segment.presses[..(find.length - start.length) as usize].to_vec();
            let found = Save::new(id, place, find.with(|state| player.packer.pack(&state))?);
            let its = price.of(world, &found);
            let now = self.lines.go_on(id, presses);
            if !self.archive.offer(now, found) { continue }
            if let Some(its) = its.filter(|its| *its < self.price && nearest.is_none_or(|(best, _)| *its < best)) { nearest = Some((its, now)); }
        }
        let Some((_, now)) = nearest else { return Ok((segment.tried, 0, None)) };
        Ok((segment.tried, u64::from(STANDS_STILL), self.still_nearer(player, world, price, now)?))
    }

    /// What just happened to a number goes on happening: what she holds counts after standing still, and if the game still listens then.
    fn still_nearer(&mut self, player: &mut Player, world: &World, price: &Price, id: Id) -> Result<Option<Arrived>> {
        let Some(mut save) = self.archive.find(id).cloned() else { return Ok(None) };
        let state = player.packer.unpack(&save.state)?;
        player.console.load(&state)?;
        player.console.hold(0, STANDS_STILL);
        let later = player.console.now()?;
        let hoard = &world.archive.hoard;
        let held = hoard.held(&player.console.whole_memory(&later));
        let lasting: Vec<u8> = hoard.0.iter().enumerate().map(|(k, entry)| if entry.is_amount() { held[k].min(save.visit.held[k]) } else { save.visit.held[k] }).collect();
        let as_found = std::mem::replace(&mut save.visit.held, lasting.into());
        let Some(its) = price.of(world, &save).filter(|its| *its < self.price) else { return Ok(None) };
        if !listening::listens(&mut player.console, &later)? { return Ok(None) }
        let can_use_up = can_use_up(&mut player.console, &state, hoard, &price.supplies())?;
        save.visit.held = as_found;
        Ok(Some(Arrived { from: self.from, presses: self.lines.way(id)?, save, price: its, can_use_up }))
    }
}
