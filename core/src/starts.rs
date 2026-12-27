//! Saves to begin a run from, in one file from elsewhere: a run's best, a hard spot, another program's. Packed with zstd: a line of JSON with what that
//! run had learnt (or null), then for each start a line of JSON (the header below) and the state's bytes. Those on the
//! oldest ground first: a run takes the earlier for the older.
#![forbid(unsafe_code)]
use std::fs::File;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;

use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};

use crate::console::Press;
use crate::place::Point;
use crate::play::FRAMES_PER_STEP;
use crate::world::Learnt;

#[derive(Clone, Debug, PartialEq)]
pub struct Start {
    pub name: String,
    pub state: Vec<u8>,
    /// Where its camera is in the world the file's starts share; None: nobody knows
    pub position: Option<Point>,
    /// All that was held from the game's first moment of play until this state; empty: only its length is known
    pub held: Vec<Press>,
    /// Steps from the game's first moment of play
    pub length: u64,
}

impl Start {
    /// What was held, a step at a time, each as its number among the presses a run can make.
    pub fn presses(&self, of: &[u16]) -> Result<Vec<u8>> {
        let steps = |&(held, frames): &Press| {
            let press = of.iter().position(|&press| press == held).filter(|_| frames % FRAMES_PER_STEP == 0);
            let press = press.with_context(|| format!("{}: buttons {held} for {frames} frames are no steps of a run", self.name))?;
            Ok(vec![press as u8; (frames / FRAMES_PER_STEP) as usize])
        };
        Ok(self.held.iter().map(steps).collect::<Result<Vec<_>>>()?.concat())
    }
}

#[derive(Serialize, Deserialize)]
struct Header {
    name: String,
    position: Option<Point>,
    held: Vec<Press>,
    length: u64,
    state_size: usize,
}

/// The first start's state.
pub fn first(path: &Path) -> Result<Vec<u8>> {
    Ok(read(path)?.1.next().with_context(|| format!("{} holds no start", path.display()))??.state)
}

/// One start at a time: a run's live saves can be hundreds of thousands, some 10 GB of states.
pub fn read(path: &Path) -> Result<(Option<Learnt>, impl Iterator<Item = Result<Start>>)> {
    let named = path.display().to_string();
    let file = File::open(path).with_context(|| named.clone())?;
    let mut file = BufReader::new(zstd::Decoder::new(file)?);
    let mut learnt = String::new();
    file.read_line(&mut learnt)?;
    let learnt = serde_json::from_str(&learnt).with_context(|| format!("{named}: what its run had learnt"))?;
    ensure!(!file.fill_buf()?.is_empty(), "{named} holds no start");
    let mut next = move || -> Result<Option<Start>> {
        let mut line = String::new();
        if file.read_line(&mut line)? == 0 {
            return Ok(None);
        }
        let Header { name, position, held, length, state_size } = serde_json::from_str(&line).with_context(|| format!("{named}: a start's first line"))?;
        let mut state = vec![0; state_size];
        file.read_exact(&mut state).with_context(|| format!("{named} ends within {name}"))?;
        Ok(Some(Start { name, state, position, held, length }))
    };
    Ok((learnt, std::iter::from_fn(move || next().transpose())))
}

pub fn write(path: &Path, learnt: Option<&Learnt>, starts: &[Start]) -> Result<()> {
    let mut file = zstd::Encoder::new(File::create(path)?, 9)?;
    serde_json::to_writer(&mut file, &learnt)?;
    file.write_all(b"\n")?;
    for Start { name, state, position, held, length } in starts {
        serde_json::to_writer(&mut file, &Header { name: name.clone(), position: *position, held: held.clone(), length: *length, state_size: state.len() })?;
        file.write_all(b"\n")?;
        file.write_all(state)?;
    }
    Ok(file.finish()?.sync_all()?)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Pickups, Tally};
    use crate::dreams::{Dream, Found, Move};
    use crate::supplies::Evidence;

    #[test]
    fn what_was_written_is_read_and_a_cut_file_is_refused() {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("two.starts");
        let start = |name: &str, state: &[u8], position| Start { name: name.into(), state: state.into(), position, held: vec![(8, 4), (0, 116)], length: 30 };
        let two = [start("a", b"line\nin a state\n", Some([-3, 7])), start("b", b"", None)];
        assert_eq!(two[0].presses(&[0, 8]).unwrap().len(), 30);
        assert!(two[0].presses(&[0]).is_err());
        let mut tally = Tally::new(vec![0; 3]);
        tally.count(&[0, 0, 0], &[0, 9, 1], Some([-3, 7]));
        let mut pickups = Pickups::new(&[2]);
        pickups.see(&[(1, 9)], &[0]);
        let dreams = vec![Dream { room: [-3, 7], frames: 5, found: vec![Found { number: Move::down(1), marks: vec![(2, 3, 1)], wins: 7, tries: 9 }], ..Dream::default() }];
        let mut evidence = Evidence::default();
        evidence.add(1, &[[-1; 8]], 4);
        let learnt = Learnt { tally, pickups, evidence, dreams, made: 6 };
        write(&path, Some(&learnt), &two).unwrap();
        let all = |path| -> Result<_> {
            let (learnt, starts) = read(path)?;
            Ok((learnt, starts.collect::<Result<Vec<_>>>()?))
        };
        assert_eq!(all(&path).unwrap(), (Some(learnt), two.to_vec()));
        let whole = std::fs::read(&path).unwrap();
        std::fs::write(&path, &whole[..whole.len() - 9]).unwrap();
        assert!(all(&path).is_err());
    }
}
