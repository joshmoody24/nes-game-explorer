//! Saves to begin a run from, in one file from elsewhere: a run's best, a hard spot, another program's. Packed with zstd: for each start a line of
//! JSON (the header below), then the state's bytes.
#![forbid(unsafe_code)]
use std::fs::File;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::Path;

use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};

use crate::game::Press;
use crate::place::Point;

#[derive(Clone, Debug, PartialEq)]
pub struct Start {
    pub name: String,
    pub state: Vec<u8>,
    /// Where its camera is in the world the file's starts share; None: nobody knows
    pub position: Option<Point>,
    /// All that was held from power-on until this state, where that is known
    pub held: Vec<Press>,
}

#[derive(Serialize, Deserialize)]
struct Header {
    name: String,
    position: Option<Point>,
    held: Vec<Press>,
    state_size: usize,
}

pub fn read(path: &Path) -> Result<Vec<Start>> {
    let file = File::open(path).with_context(|| format!("{}", path.display()))?;
    let mut file = BufReader::new(zstd::Decoder::new(file)?);
    let mut starts = Vec::new();
    loop {
        let mut line = String::new();
        if file.read_line(&mut line)? == 0 {
            ensure!(!starts.is_empty(), "{} holds no start", path.display());
            return Ok(starts);
        }
        let Header { name, position, held, state_size } = serde_json::from_str(&line).with_context(|| format!("start {} of {}", starts.len(), path.display()))?;
        let mut state = vec![0; state_size];
        file.read_exact(&mut state).with_context(|| format!("{} ends within {name}", path.display()))?;
        starts.push(Start { name, state, position, held });
    }
}

pub fn write(path: &Path, starts: &[Start]) -> Result<()> {
    let mut file = zstd::Encoder::new(File::create(path)?, 9)?;
    for Start { name, state, position, held } in starts {
        serde_json::to_writer(&mut file, &Header { name: name.clone(), position: *position, held: held.clone(), state_size: state.len() })?;
        file.write_all(b"\n")?;
        file.write_all(state)?;
    }
    Ok(file.finish()?.sync_all()?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_was_written_is_read_and_a_cut_file_is_refused() {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("two.starts");
        let start = |name: &str, state: &[u8], position| Start { name: name.into(), state: state.into(), position, held: vec![(8, 5), (0, 120)] };
        let two = [start("a", b"line\nin a state\n", Some([-3, 7])), start("b", b"", None)];
        write(&path, &two).unwrap();
        assert_eq!(read(&path).unwrap(), two);
        let whole = std::fs::read(&path).unwrap();
        std::fs::write(&path, &whole[..whole.len() - 9]).unwrap();
        assert!(read(&path).is_err());
    }
}
