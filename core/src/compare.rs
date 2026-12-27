//! `explorer compare`: two programs play the same starts with the same dice at the same time, a few pairs of games after another, until it is clear at
//! each stage of the game which finds things sooner. A game has one thread: there the same dice play the same game, so two sides are alike until their
//! first difference, which takes most of the luck out of a pair.
#![forbid(unsafe_code)]
use std::collections::{HashMap, HashSet};
use std::fmt;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::str::FromStr;
use std::time::{Duration, Instant};

use anyhow::{ensure, Context, Error, Result};
use serde::Deserialize;

use crate::place::Place;
use crate::verdict::{answer, range, Answer, Range, MISSES};

/// So many pairs play at once, each on two threads.
const AT_ONCE: usize = 4;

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

/// What a pair of games showed of the new side against the old one, as logs of "so many times as fast": by frames, and by the clock.
#[derive(Clone, Debug, PartialEq)]
pub struct Pair {
    stage: usize,
    seed: i64,
    sooner: f64,
    clock: f64,
}

impl fmt::Display for Pair {
    fn fmt(&self, to: &mut fmt::Formatter) -> fmt::Result {
        write!(to, "pair {} {} {} {}", self.stage, self.seed, self.sooner, self.clock)
    }
}

/// The pairs among the lines a comparison printed, each once: two comparisons of the same sides at the same time play the same dice.
pub fn pairs(printed: &str) -> Result<Vec<Pair>> {
    let read = |line: &str| -> Result<Pair> {
        let [stage, seed, sooner, clock] = line.split(' ').collect::<Vec<_>>().try_into().ok().context("a pair cut short")?;
        Ok(Pair { stage: stage.parse()?, seed: seed.parse()?, sooner: sooner.parse()?, clock: clock.parse()? })
    };
    let lines = printed.lines().filter_map(|line| line.strip_prefix("pair "));
    let mut pairs = lines.map(|line| read(line).with_context(|| line.to_string())).collect::<Result<Vec<_>>>()?;
    let mut seen = HashSet::new();
    pairs.retain(|pair| seen.insert((pair.stage, pair.seed)));
    Ok(pairs)
}

/// A side at play. It ends with those beside it: when another game fails, nobody waits for this one.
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
    /// the length of a game
    pub frames: u64,
}

impl Comparison<'_> {
    /// Plays on from the pairs known, until it is clear at every stage or the time wouldn't hold more. Every pair is written as it ends, then what they say.
    pub fn play(&self, out: &mut impl Write, mut known: Vec<Pair>, first_seed: i64, time: Duration) -> Result<Vec<Answer>> {
        ensure!(known.iter().all(|pair| pair.stage < self.counted.stages.len()), "the pairs known are of other stages");
        let began = Instant::now();
        let mut longest = Duration::ZERO;
        while began.elapsed() + longest < time {
            let next = self.next(&known, first_seed);
            if next.is_empty() {
                break;
            }
            let playing = Instant::now();
            let Some(pairs) = self.games(&next, began + time)? else { break };
            for pair in pairs {
                writeln!(out, "{pair}")?;
                known.push(pair);
            }
            out.flush()?;
            longest = longest.max(playing.elapsed());
        }
        write!(out, "{}", self.told(&known))?;
        Ok(self.answers(&known).into_iter().map(|(_, answer)| answer).collect())
    }

    /// Where it stands at each stage. All the ranges hold at once but for MISSES.
    fn answers(&self, known: &[Pair]) -> Vec<(Range, Answer)> {
        let of_stage = |stage| {
            let seen: Vec<f64> = known.iter().filter(|pair| pair.stage == stage).map(|pair| pair.sooner).collect();
            let range = range(&seen, MISSES / self.counted.stages.len() as f64);
            let answer = answer(&range, self.within);
            (range, answer)
        };
        (0..self.counted.stages.len()).map(of_stage).collect()
    }

    /// The stage and dice of the pairs to play next: of the stages not yet clear, each time the one with the fewest.
    fn next(&self, known: &[Pair], first_seed: i64) -> Vec<(usize, i64)> {
        let mut played: Vec<(i64, usize)> = self
            .answers(known)
            .iter()
            .enumerate()
            .filter(|(_, (_, answer))| *answer == Answer::TooClose)
            .map(|(stage, _)| (known.iter().filter(|pair| pair.stage == stage).count() as i64, stage))
            .collect();
        let one = |_| {
            let (count, stage) = played.iter_mut().min()?;
            *count += 1;
            Some((*stage, first_seed + *count - 1))
        };
        (0..AT_ONCE).map_while(one).collect()
    }

    /// None: they didn't end in time.
    fn games(&self, of: &[(usize, i64)], until: Instant) -> Result<Option<Vec<Pair>>> {
        let folder = tempfile::tempdir()?;
        let file = |pair: usize, side: usize| folder.path().join(format!("{pair}-{side}.run"));
        let begin = |pair: usize, side: usize| -> Result<Playing> {
            let ((stage, seed), Side { program, told }) = (of[pair], &self.sides[side]);
            let mut play = Command::new(program);
            play.arg("play").arg(self.rom).arg(file(pair, side)).args([
                "--seed",
                &seed.to_string(),
                "--frames",
                &self.frames.to_string(),
                "--threads",
                "1",
            ]);
            play.args(self.counted.stages[stage].from.iter().flat_map(|from| [PathBuf::from("--from"), self.starts.join(from)])).args(told);
            let log = std::fs::File::create(file(pair, side).with_extension("log"))?;
            play.stdout(log.try_clone()?).stderr(log).spawn().map(Playing).with_context(|| program.clone())
        };
        let began = Instant::now();
        let mut playing = Vec::new();
        for (pair, side) in (0..of.len()).flat_map(|pair| [(pair, 0), (pair, 1)]) {
            playing.push((pair, side, begin(pair, side)?));
        }
        let mut seconds = vec![[0.0; 2]; of.len()];
        while !playing.is_empty() {
            if Instant::now() > until {
                return Ok(None);
            }
            let mut still = Vec::new();
            for (pair, side, mut game) in playing {
                match game.0.try_wait()? {
                    None => still.push((pair, side, game)),
                    Some(done) if done.success() => seconds[pair][side] = began.elapsed().as_secs_f64(),
                    Some(done) => {
                        let (stage, seed) = of[pair];
                        let said = std::fs::read_to_string(file(pair, side).with_extension("log"))?;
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
        let shown = |(pair, (&(stage, seed), [old, new])): (usize, (&(usize, i64), &[f64; 2]))| {
            Ok(Pair {
                stage,
                seed,
                sooner: sooner(&self.finds(0, &file(pair, 0))?, &self.finds(1, &file(pair, 1))?, self.frames),
                clock: (old / new).ln(),
            })
        };
        of.iter().zip(&seconds).enumerate().map(shown).collect::<Result<_>>().map(Some)
    }

    /// The frames at which a run came to each thing its beginning didn't have, earliest first. Each side reads its own files: another build may write them
    /// another way.
    fn finds(&self, side: usize, run: &Path) -> Result<Vec<u64>> {
        #[derive(Deserialize)]
        struct Save {
            at: u64,
            place: Option<Place>,
            bytes: Vec<u8>,
        }
        let (playing, value) = self.counted.playing;
        let asked = std::iter::once(&playing).chain(&self.counted.found).map(u16::to_string);
        let program = &self.sides[side].program;
        let told = Command::new(program).arg("bytes").arg(self.rom).arg(run).args(asked).stderr(Stdio::inherit()).output()?;
        ensure!(told.status.success(), "{program} bytes ended with {}", told.status);
        let mut first = HashMap::new();
        for line in told.stdout.split(|&byte| byte == b'\n').filter(|line| !line.is_empty()) {
            let Save { at, place, bytes } = serde_json::from_slice(line)?;
            // Where a try got lost, only programs until Dec 26 wrote down.
            if bytes[0] == value && place != Some(Place::Lost) {
                first.entry(bytes[1..].to_vec()).or_insert(at);
            }
        }
        ensure!(!first.is_empty(), "no save of {program} is in play: are playing's byte and value right?");
        let mut found: Vec<u64> = first.into_values().filter(|&at| at > 0).collect();
        found.sort_unstable();
        Ok(found)
    }

    /// A line for each stage, and the whole in one.
    fn told(&self, known: &[Pair]) -> String {
        let answers = self.answers(known);
        let of_stage = |(n, (stage, (range, answer))): (usize, (&Stage, &(Range, Answer)))| {
            let of: Vec<&Pair> = known.iter().filter(|pair| pair.stage == n).collect();
            let note = match answer {
                _ if !of.is_empty() && of.iter().all(|pair| pair.sooner == 0.0) => {
                    "; the change did nothing here: both sides found everything at the same frames".into()
                }
                Answer::TooClose if range.half.is_finite() => {
                    format!(
                        "; not more than {:.2} times faster, not more than {:.2} times slower",
                        (range.middle + range.half).exp(),
                        (range.half - range.middle).exp()
                    )
                }
                _ => String::new(),
            };
            format!("{:<16}{answer}: {range}, {} pairs{note}; {}\n", stage.name, of.len(), speed(known, n))
        };
        let named: Vec<(&str, Answer)> =
            self.counted.stages.iter().zip(&answers).map(|(stage, (_, answer))| (stage.name.as_str(), *answer)).collect();
        let stages: String = self.counted.stages.iter().zip(&answers).enumerate().map(of_stage).collect();
        let short: Vec<String> = named
            .iter()
            .zip(&answers)
            .enumerate()
            .map(|(n, ((name, answer), (range, _)))| format!("{name} {answer} {:.2} at {}", range.middle.exp(), speed(known, n)))
            .collect();
        format!("How soon the new side finds things, by frames, against the old one; in brackets where the truth lies: all of them hold, 19 times in 20\n{stages}{}: {}\n", whole(&named), short.join(", "))
    }
}

/// By the clock: a side that needs fewer frames may still need more time for them.
fn speed(known: &[Pair], stage: usize) -> String {
    let of: Vec<f64> = known.iter().filter(|pair| pair.stage == stage).map(|pair| pair.clock).collect();
    format!("{:.2} times the frames a second", (of.iter().sum::<f64>() / of.len().max(1) as f64).exp())
}

/// The stages' answers in a word, and which of them could still change it.
fn whole(stages: &[(&str, Answer)]) -> String {
    let [better, worse, open] = [Answer::Better, Answer::Worse, Answer::TooClose].map(|answer| {
        let names: Vec<&str> = stages.iter().filter(|(_, of)| *of == answer).map(|(name, _)| *name).collect();
        names.join(" and ")
    });
    let so_far = match (better.is_empty(), worse.is_empty()) {
        (false, false) => "MIXED".to_string(),
        (false, true) => Answer::Better.to_string(),
        (true, false) => Answer::Worse.to_string(),
        (true, true) if open.is_empty() => return Answer::Same.to_string(),
        (true, true) => return Answer::TooClose.to_string(),
    };
    if open.is_empty() {
        so_far
    } else {
        format!("{so_far} SO FAR, {open} open")
    }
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
    fn pairs_are_read_as_they_were_written_and_each_counts_once() {
        let pair = Pair { stage: 1, seed: 7, sooner: 1.0 / 3.0, clock: -0.1 };
        assert_eq!(pairs(&format!("compiled\n{pair}\nSAME: ...\n{pair}\n")).unwrap(), [pair], "two comparisons at once played it");
        assert!(pairs("pair 7 1").is_err());
    }

    #[test]
    fn a_gain_at_one_stage_hides_neither_a_loss_at_another_nor_that_it_is_open() {
        use Answer::*;
        for (stages, told) in [
            ([Better, Worse], "MIXED"),
            ([Better, Same], "BETTER"),
            ([Same, Worse], "WORSE"),
            ([TooClose, Better], "BETTER SO FAR, begin open"),
            ([Worse, TooClose], "WORSE SO FAR, late open"),
            ([Same, Same], "SAME"),
            ([Same, TooClose], "TOO CLOSE"),
        ] {
            assert_eq!(whole(&[("begin", stages[0]), ("late", stages[1])]), told);
        }
    }
}
