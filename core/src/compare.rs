//! `explorer compare`: two programs play the same starts with the same dice at the same time, round after round, until it is clear which finds things
//! sooner. A round is one pair of games from each stage, each game on one thread: there the same dice play the same game, so sides that don't differ
//! in what they do come out exactly equal.
#![forbid(unsafe_code)]
use std::collections::HashMap;
use std::fmt;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::str::FromStr;
use std::time::{Duration, Instant};

use anyhow::{ensure, Context, Error, Result};
use serde::Deserialize;

use crate::verdict::{answer, range, Answer};

/// names/metroid.compare.toml
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Counted {
    playing: (u16, u8),
    found: Vec<u16>,
    #[serde(rename = "stage")]
    stages: Vec<Stage>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Stage {
    name: String,
    from: Option<PathBuf>,
    frames: u64,
}

impl Counted {
    pub fn read(path: &Path) -> Result<Self> {
        let counted: Self = toml::from_str(&std::fs::read_to_string(path).with_context(|| path.display().to_string())?)?;
        ensure!(!counted.stages.is_empty(), "{} names no stage", path.display());
        Ok(counted)
    }
}

/// An `explorer`, and what its play is told besides.
#[derive(Clone)]
pub struct Side {
    program: String,
    told: Vec<String>,
}

impl FromStr for Side {
    type Err = Error;

    fn from_str(text: &str) -> Result<Self> {
        let mut words = text.split_whitespace().map(String::from);
        Ok(Side { program: words.next().context("a side needs a program")?, told: words.collect() })
    }
}

/// What a round showed of the new side against the old one, as logs of "so many times as fast": in each stage by frames, and of all its games by the clock.
#[derive(Clone, Debug, PartialEq)]
pub struct Round {
    seed: i64,
    clock: f64,
    stages: Vec<f64>,
}

impl fmt::Display for Round {
    fn fmt(&self, to: &mut fmt::Formatter) -> fmt::Result {
        write!(to, "round {} {}", self.seed, self.clock)?;
        self.stages.iter().try_for_each(|stage| write!(to, " {stage}"))
    }
}

/// The rounds among the lines a comparison printed.
pub fn rounds(printed: &str) -> Result<Vec<Round>> {
    let read = |line: &str| -> Result<Round> {
        let mut words = line.split(' ');
        let mut next = || words.next().context("a round cut short");
        Ok(Round { seed: next()?.parse()?, clock: next()?.parse()?, stages: words.map(str::parse).collect::<Result<_, _>>()? })
    };
    printed.lines().filter_map(|line| line.strip_prefix("round ")).map(|line| read(line).with_context(|| line.to_string())).collect()
}

/// A side at play. It ends with its round: when another game fails, nobody waits for this one.
struct Playing(Child);

impl Drop for Playing {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

pub struct Comparison<'a> {
    pub rom: &'a Path,
    /// the old side, then the new one
    pub sides: [Side; 2],
    pub counted: Counted,
    /// the folder of the stages' saves
    pub starts: &'a Path,
    /// how many times as fast still counts as the same
    pub within: f64,
    /// how many times as many frames a game has as its stage says
    pub longer: u64,
}

impl Comparison<'_> {
    /// Plays on from the rounds known, until it is clear or the time wouldn't hold another round. Every round is written as it ends, then the table.
    pub fn play(&self, out: &mut impl Write, mut known: Vec<Round>, first_seed: i64, time: Duration) -> Result<Answer> {
        ensure!(known.iter().all(|round| round.stages.len() == self.counted.stages.len()), "the rounds known are of other stages");
        let began = Instant::now();
        let mut longest = Duration::ZERO;
        while self.answer(&known) == Answer::TooClose && began.elapsed() + longest < time {
            let of_round = Instant::now();
            let seed = known.iter().map(|round| round.seed + 1).fold(first_seed, i64::max);
            let round = self.round(seed)?;
            longest = longest.max(of_round.elapsed());
            writeln!(out, "{round}")?;
            out.flush()?;
            known.push(round);
        }
        write!(out, "{}", self.table(&known))?;
        Ok(self.answer(&known))
    }

    fn frames(&self, stage: &Stage) -> u64 {
        stage.frames * self.longer
    }

    fn answer(&self, rounds: &[Round]) -> Answer {
        answer(&range(&overall(rounds)), self.within)
    }

    fn round(&self, seed: i64) -> Result<Round> {
        let folder = tempfile::tempdir()?;
        let file = |stage: usize, side: usize| folder.path().join(format!("{stage}-{side}.run"));
        let begin = |n: usize, stage: &Stage, side: usize| -> Result<Playing> {
            let Side { program, told } = &self.sides[side];
            let mut play = Command::new(program);
            play.arg("play").arg(self.rom).arg(file(n, side)).args([
                "--seed",
                &seed.to_string(),
                "--frames",
                &self.frames(stage).to_string(),
                "--threads",
                "1",
            ]);
            play.args(stage.from.iter().flat_map(|from| [PathBuf::from("--from"), self.starts.join(from)])).args(told);
            let log = std::fs::File::create(file(n, side).with_extension("log"))?;
            play.stdout(log.try_clone()?).stderr(log).spawn().map(Playing).with_context(|| program.clone())
        };
        let began = Instant::now();
        let mut playing = Vec::new();
        for (n, stage) in self.counted.stages.iter().enumerate() {
            playing.push(((n, 0), begin(n, stage, 0)?));
            playing.push(((n, 1), begin(n, stage, 1)?));
        }
        let mut seconds = [0.0; 2];
        while !playing.is_empty() {
            let mut still = Vec::new();
            for ((stage, side), mut game) in playing {
                match game.0.try_wait()? {
                    None => still.push(((stage, side), game)),
                    Some(done) if done.success() => seconds[side] += began.elapsed().as_secs_f64(),
                    Some(done) => {
                        let said = std::fs::read_to_string(file(stage, side).with_extension("log"))?;
                        anyhow::bail!(
                            "{} ended with {done} on seed {seed}, {}: {}",
                            self.sides[side].program,
                            self.counted.stages[stage].name,
                            said.trim()
                        );
                    }
                }
            }
            playing = still;
            std::thread::sleep(Duration::from_millis(50));
        }
        let of_stage = |(n, stage): (usize, &Stage)| Ok(sooner(&self.finds(0, &file(n, 0))?, &self.finds(1, &file(n, 1))?, self.frames(stage)));
        let stages = self.counted.stages.iter().enumerate().map(of_stage).collect::<Result<_>>()?;
        Ok(Round { seed, clock: (seconds[0] / seconds[1]).ln(), stages })
    }

    /// The frames at which a run came to each thing its beginning didn't have, earliest first. Each side reads its own files: another build may write them
    /// another way.
    fn finds(&self, side: usize, run: &Path) -> Result<Vec<u64>> {
        #[derive(Deserialize)]
        struct Save {
            at: u64,
            bytes: Vec<u8>,
        }
        let (playing, value) = self.counted.playing;
        let asked = std::iter::once(&playing).chain(&self.counted.found).map(u16::to_string);
        let program = &self.sides[side].program;
        let told = Command::new(program).arg("bytes").arg(self.rom).arg(run).args(asked).stderr(Stdio::inherit()).output()?;
        ensure!(told.status.success(), "{program} bytes ended with {}", told.status);
        let mut first = HashMap::new();
        for line in told.stdout.split(|&byte| byte == b'\n').filter(|line| !line.is_empty()) {
            let Save { at, bytes } = serde_json::from_slice(line)?;
            if bytes[0] == value {
                first.entry(bytes[1..].to_vec()).or_insert(at);
            }
        }
        ensure!(!first.is_empty(), "no save of {program} is in play: are playing's byte and value right?");
        let mut found: Vec<u64> = first.into_values().filter(|&at| at > 0).collect();
        found.sort_unstable();
        Ok(found)
    }

    fn table(&self, rounds: &[Round]) -> String {
        let row = |name: &str, differences: &[f64]| format!("{name:<20}{}\n", range(differences));
        let stages = self
            .counted
            .stages
            .iter()
            .enumerate()
            .map(|(n, stage)| row(&stage.name, &rounds.iter().map(|round| round.stages[n]).collect::<Vec<_>>()));
        let clock: Vec<f64> = rounds.iter().map(|round| round.clock).collect();
        let (all, answer) = (range(&overall(rounds)), self.answer(rounds));
        let note = match answer {
            _ if rounds.iter().all(|round| round.stages.iter().all(|&stage| stage == 0.0)) => {
                "; both sides found everything at the same frames: the change did nothing here".into()
            }
            Answer::TooClose if all.half.is_finite() => format!(
                "; it is not more than {:.2} times faster and not more than {:.2} times slower",
                (all.middle + all.half).exp(),
                (all.half - all.middle).exp()
            ),
            _ => String::new(),
        };
        format!(
            "How soon the new side finds things, by frames, against the old one; in brackets where the truth lies, wrong at most 1 time in 20\n{}{}{answer}: {all}, {} rounds{note}\n",
            stages.collect::<String>(),
            row("frames a second", &clock),
            rounds.len()
        )
    }
}

/// A round's stages count alike.
fn overall(rounds: &[Round]) -> Vec<f64> {
    rounds.iter().map(|round| round.stages.iter().sum::<f64>() / round.stages.len() as f64).collect()
}

/// How many times sooner the new side made its first find, its second and so on, as the mean of the logs; what a side never found counts as found at the end.
/// It is the area between the two curves of finds over log time, so one lucky game's 66 finds against 17 weigh as so many times sooner, not as 49.
fn sooner(old: &[u64], new: &[u64], end: u64) -> f64 {
    let before_the_end = |finds: &[u64]| finds.iter().map(|&at| (end as f64 / at.min(end) as f64).ln()).sum::<f64>();
    (before_the_end(new) - before_the_end(old)) / old.len().max(new.len()).max(1) as f64
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn twice_as_fast_is_twice_as_fast_and_the_other_way_round() {
        let (slow, fast) = ([200, 600, 1000], [100, 300, 500]);
        assert!((sooner(&slow, &fast, 1000).exp() - 2.0).abs() < 1e-9);
        assert!((sooner(&fast, &slow, 1000).exp() - 0.5).abs() < 1e-9);
        assert_eq!(sooner(&fast, &fast, 1000), 0.0);
    }

    #[test]
    fn what_one_side_never_found_counts_as_found_at_the_end() {
        assert_eq!(sooner(&[100], &[100, 500], 1000), sooner(&[100, 1000], &[100, 500], 1000));
        assert_eq!(sooner(&[], &[], 1000), 0.0);
        assert_eq!(sooner(&[], &[1010], 1000), 0.0, "a last try that ends late");
    }

    #[test]
    fn rounds_are_read_as_they_were_written() {
        let round = Round { seed: 7, clock: -0.1, stages: vec![0.0, 1.0 / 3.0] };
        assert_eq!(rounds(&format!("compiled\n{round}\nSAME: ...\n")).unwrap(), [round]);
        assert!(rounds("round 7").is_err());
    }
}
