//! `explorer race`: two programs, or one with two settings, play the same game from the same start and the same seeds, at the same time.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::io::Write;
use std::path::Path;
use std::process::{Child, Command};
use std::time::Instant;

use anyhow::{ensure, Context, Result};

/// One side: a program (an `explorer`), and what its play command is told besides.
#[derive(Clone)]
pub struct Side {
    pub name: String,
    pub program: String,
    pub told: Vec<String>,
}

impl Side {
    /// "name=program and more words"
    pub fn read(text: &str) -> Result<Self> {
        let (name, words) = text.split_once('=').context("a side is \"name=program options...\"")?;
        let mut words = words.split_whitespace().map(String::from);
        Ok(Side { name: name.into(), program: words.next().context("a side needs a program")?, told: words.collect() })
    }

    /// What its own show says of a run. Each side reads its own files: another build may write them another way.
    fn shown(&self, rom: &Path, names: Option<&Path>, run: &Path) -> Result<BTreeMap<String, f64>> {
        let out = Command::new(&self.program).arg("show").arg(rom).arg(run).args(names.iter().flat_map(|names| [Path::new("--names"), names])).output().with_context(|| self.program.clone())?;
        ensure!(out.status.success(), "{} show: {}", self.program, String::from_utf8_lossy(&out.stderr));
        Ok(numbers(&String::from_utf8(out.stdout)?))
    }
}

fn numbers(shown: &str) -> BTreeMap<String, f64> {
    let number = |line: &str| {
        let (what, rest) = line.rsplit_once(": ")?;
        Some((what.to_string(), rest.split_whitespace().next()?.parse().ok()?))
    };
    shown.lines().filter_map(number).collect()
}

/// A side at play. It ends with the race: when the other side fails, nobody waits for this one.
struct Playing(Child);

impl Drop for Playing {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

/// Plays both sides on each seed, side by side, and writes the table of the seeds so far as each ends. told: what both are told (frames, threads, a start).
pub fn run(out: &mut impl Write, rom: &Path, names: Option<&Path>, sides: &[Side; 2], seeds: &[i64], told: &[String], folder: &Path) -> Result<()> {
    std::fs::create_dir_all(folder)?;
    let mut shown: Vec<[BTreeMap<String, f64>; 2]> = Vec::new();
    for seed in seeds {
        let file = |side: &Side| folder.join(format!("{}-{seed}.run", side.name));
        for side in sides {
            ensure!(!file(side).exists(), "{} is there already: a race begins anew", file(side).display());
        }
        let begin = |side: &Side| -> Result<Playing> {
            let seed = seed.to_string();
            Command::new(&side.program).arg("play").arg(rom).arg(file(side)).args(["--seed", &seed]).args(told).args(&side.told).spawn().map(Playing).with_context(|| side.program.clone())
        };
        let began = Instant::now();
        let mut playing = [begin(&sides[0])?, begin(&sides[1])?];
        let mut seconds = [None; 2];
        while seconds.contains(&None) {
            for (playing, seconds) in playing.iter_mut().zip(&mut seconds).filter(|(_, seconds)| seconds.is_none()) {
                if let Some(done) = playing.0.try_wait()? {
                    ensure!(done.success(), "a side ended with {done} on seed {seed}");
                    *seconds = Some(began.elapsed().as_secs_f64());
                }
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        let mut of_seed = [sides[0].shown(rom, names, &file(&sides[0]))?, sides[1].shown(rom, names, &file(&sides[1]))?];
        for (shown, seconds) in of_seed.iter_mut().zip(seconds.into_iter().flatten()) {
            let speed = shown.get("frames").map(|frames| (frames / seconds).round());
            shown.extend(speed.map(|speed| ("frames a second".into(), speed)));
        }
        shown.push(of_seed);
        writeln!(out, "{}", table(sides, &seeds[..shown.len()], &shown))?;
    }
    Ok(())
}

/// A line for each thing shown: each seed's number on both sides, and on how many seeds which side has more.
fn table(sides: &[Side; 2], seeds: &[i64], shown: &[[BTreeMap<String, f64>; 2]]) -> String {
    let names: std::collections::BTreeSet<&String> = shown.iter().flatten().flat_map(BTreeMap::keys).collect();
    let cell = |number: Option<&f64>| number.map_or("-".into(), f64::to_string);
    let line = |what: &str, cells: Vec<String>, more: String| {
        format!("{what:<28}{}  {more}\n", cells.iter().map(|cell| format!("{cell:>22}")).collect::<String>())
    };
    let [one, other] = sides.each_ref().map(|side| side.name.as_str());
    let heads = seeds.iter().map(|seed| format!("seed {seed}: {one} | {other}")).collect();
    let mut text = line("", heads, format!("seeds with more: {one} | {other}"));
    for name in names {
        let numbers = shown.iter().map(|sides| sides.each_ref().map(|side| side.get(name)));
        let more = |a: usize| numbers.clone().filter(|pair| pair[a] > pair[1 - a]).count();
        text += &line(name, numbers.clone().map(|[one, other]| format!("{} | {}", cell(one), cell(other))).collect(), format!("{} | {}", more(0), more(1)));
    }
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_table_counts_the_seeds_each_side_won() {
        let sides = ["a=x", "b=y --odd-tries"].map(|side| Side::read(side).unwrap());
        assert_eq!(sides[1].told, ["--odd-tries"]);
        let shown = [("rooms: 3  (save 9)", "rooms: 5"), ("rooms: 4", "rooms: 4\nkraid killed at frame: 7")].map(|(a, b)| [numbers(a), numbers(b)]);
        let table = table(&sides, &[1, 2], &shown);
        let row = |name: &str| table.lines().find(|line| line.starts_with(name)).unwrap().split_whitespace().collect::<Vec<_>>().join(" ");
        assert_eq!(row("rooms"), "rooms 3 | 5 4 | 4 0 | 1");
        assert_eq!(row("kraid"), "kraid killed at frame - | - - | 7 0 | 1");
    }
}
