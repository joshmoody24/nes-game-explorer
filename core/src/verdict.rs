//! When enough was seen: from the differences between two sides so far, which is better, and how sure that is. It may be asked after every new one.
#![forbid(unsafe_code)]
use std::fmt;

use anyhow::{ensure, Context, Result};

/// How often a range may miss the truth, over all the times it is asked of one comparison.
pub const MISSES: f64 = 0.05;
/// How big a difference the range is quickest to see, in the differences' own spread. Another value would be as right, only slower for some sizes.
const LIKELY_SIZE: f64 = 1.0;

/// Differences are logs of "so many times as fast": 0 is no difference. So are the range's ends.
#[derive(Clone, Debug, PartialEq)]
pub struct Range {
    pub middle: f64,
    pub half: f64,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Answer {
    Better,
    Worse,
    Same,
    TooClose,
}

/// Where the true mean of the differences lies. Robbins' and Lai's range for a mean whose spread isn't known: the points that a bet with odds
/// 1 / misses against them hasn't ruled out yet. It holds at every moment at once, unlike the usual one, so stopping when it looks good is fair.
pub fn range(differences: &[f64], misses: f64) -> Range {
    let n = differences.len() as f64;
    let middle = differences.iter().sum::<f64>() / n.max(1.0);
    let squares: f64 = differences.iter().map(|difference| (difference - middle).powi(2)).sum();
    let wide = 1.0 + n * LIKELY_SIZE.powi(2);
    let odds = (wide / misses.powi(2)).powf(1.0 / n);
    let half = if n < 2.0 || odds >= wide { f64::INFINITY } else { (squares * (odds - 1.0) / (1.0 - odds / wide) / n).sqrt() };
    Range { middle, half }
}

/// From a pair of numbers a line, the old side's and the new one's.
pub fn differences(pairs: &str) -> Result<Vec<f64>> {
    let read = |line: &str| {
        let (old, new) = line.trim().split_once(char::is_whitespace).context("a line is two numbers")?;
        let [old, new]: [f64; 2] = [old.parse()?, new.trim().parse()?];
        ensure!(old > 0.0 && new > 0.0 && (new / old).is_finite(), "both numbers must be above 0");
        Ok((new / old).ln())
    };
    pairs.lines().filter(|line| !line.trim().is_empty()).map(|line| read(line).with_context(|| line.to_string())).collect()
}

/// within: how many times as fast still counts as the same (1.25)
pub fn answer(range: &Range, within: f64) -> Answer {
    let (low, high) = (range.middle - range.half, range.middle + range.half);
    match within.ln() {
        _ if low > 0.0 => Answer::Better,
        _ if high < 0.0 => Answer::Worse,
        margin if -margin < low && high < margin => Answer::Same,
        _ => Answer::TooClose,
    }
}

impl fmt::Display for Answer {
    fn fmt(&self, to: &mut fmt::Formatter) -> fmt::Result {
        to.write_str(match self {
            Answer::Better => "BETTER",
            Answer::Worse => "WORSE",
            Answer::Same => "SAME",
            Answer::TooClose => "TOO CLOSE",
        })
    }
}

impl fmt::Display for Range {
    fn fmt(&self, to: &mut fmt::Formatter) -> fmt::Result {
        let [low, middle, high] = [self.middle - self.half, self.middle, self.middle + self.half].map(f64::exp);
        match self.half.is_finite() {
            true => write!(to, "{middle:.2} times as fast ({low:.2} to {high:.2})"),
            false => write!(to, "{middle:.2} times as fast (too few pairs for a range)"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dice::Dice;

    /// Sums of dice: near enough to a bell, spread 1.
    fn noise(dice: &mut Dice) -> f64 {
        (0..12).map(|_| dice.below(1 << 20) as f64 / (1 << 20) as f64).sum::<f64>() - 6.0
    }

    /// Asked after every difference, as a comparison does: how many of 1,000 give each answer within 60 rounds.
    fn answers(shift: f64, spread: f64) -> [usize; 4] {
        let mut dice = Dice::new(&[7]);
        let mut count = [0; 4];
        for _ in 0..1000 {
            let mut seen = Vec::new();
            let mut last = Answer::TooClose;
            while last == Answer::TooClose && seen.len() < 60 {
                seen.push(shift + spread * noise(&mut dice));
                last = answer(&range(&seen, MISSES), 1.25);
            }
            count[last as usize] += 1;
        }
        count
    }

    #[test]
    fn two_equal_sides_are_told_apart_at_most_once_in_twenty_though_it_is_asked_after_every_round() {
        for spread in [0.02, 0.1, 0.3, 1.0] {
            let [better, worse, ..] = answers(0.0, spread);
            assert!(better + worse <= 50, "spread {spread}: {better} better, {worse} worse");
        }
    }

    #[test]
    fn a_real_difference_is_found_and_never_called_the_other_way() {
        let [better, worse, same, _] = answers(1.5_f64.ln(), 0.5);
        assert!(better >= 950 && worse + same <= 5, "{better} {worse} {same}");
        let [better, worse, same, _] = answers(-(1.5_f64.ln()), 0.5);
        assert!(worse >= 950 && better + same <= 5, "{better} {worse} {same}");
    }

    #[test]
    fn little_noise_and_no_difference_is_the_same_and_much_noise_is_too_close() {
        let [_, _, same, _] = answers(0.0, 0.2);
        assert!(same >= 950, "{same}");
        let [_, _, _, close] = answers(0.0, 3.0);
        assert!(close >= 950, "{close}");
    }

    #[test]
    fn the_range_is_the_one_in_the_books() {
        let one_up_one_down: Vec<f64> = (0..12).map(|n| f64::from(n % 2) * 2.0 - 1.0).collect();
        for (misses, errors) in [(0.05, 3.68), (0.05 / 3.0, 4.43)] {
            let Range { middle, half } = range(&one_up_one_down, misses);
            let standard_error = (12.0_f64 / 11.0 / 12.0).sqrt();
            assert!(middle == 0.0 && (half / standard_error - errors).abs() < 0.01, "{}", half / standard_error);
        }
        assert_eq!(Range { middle: 3.0_f64.ln(), half: 2.0_f64.ln() }.to_string(), "3.00 times as fast (1.50 to 6.00)");
    }

    #[test]
    fn few_differences_say_nothing_however_alike() {
        for n in 0..5 {
            assert_eq!(answer(&range(&vec![0.7 + n as f64 * 1e-9; n], MISSES), 1.25), Answer::TooClose, "{n}");
        }
    }

    #[test]
    fn pairs_of_numbers_are_read_and_what_has_no_ratio_is_refused() {
        assert_eq!(differences("2 4\n\n 3\t3 \n").unwrap(), [2.0_f64.ln(), 0.0]);
        for wrong in ["1", "0 1", "1 0", "1 -1", "1 NaN", "inf inf", "1 2 3"] {
            assert!(differences(wrong).is_err(), "{wrong}");
        }
    }

    #[test]
    fn sides_that_play_the_very_same_games_are_the_same() {
        assert_eq!(answer(&range(&[0.0; 6], MISSES), 1.25), Answer::Same);
    }
}
