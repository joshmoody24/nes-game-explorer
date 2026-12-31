//! Her hands: what to press to come somewhere from here, by how she moves now. Nobody tells them: a try by random presses shows how to get wherever it led.
//! They know nothing of rooms, so they are of use in new ones, and where they go wrong they look again at the end of each row of presses, a phrase.
#![forbid(unsafe_code)]
use std::ops::Range;
use std::slice::Iter;

use crate::dice::Dice;
use crate::game::{CELL, LONGEST_SLIDE};
use crate::place::{Point, SCREEN};

// All tuned in Metroid on rooms the hands had not learned in, and as good in tiny/ (FINDINGS "Hands that follow an intent").
const LESSON: usize = 1 << 16; // steps that they know at once: under a MB, and a second or two of play
const LONGEST_PHRASE: usize = 16; // steps
const DRAWN: usize = 128; // moments when she moved like now, of which the best is done again: of all of them it would always be the same few
const WISH_LASTS: usize = 30; // steps, or she would stand before a wall for the rest of a try

/// How far she came in a step, in px; None: nobody knows where she was, or she jumped as only the picture does
pub type Moved = Option<[i8; 2]>;

struct Step {
    press: u8,
    moved: Moved,
}

/// What hands are made of: tries by random presses alone. If hands taught hands, a button that they press seldom would be lost (FINDINGS, "Lines stop pressing SELECT by drift").
#[derive(Default)]
pub struct Lesson(Vec<Step>);

impl Lesson {
    /// The whole lesson, once this try makes it one; the next begins empty.
    pub fn add(&mut self, presses: &[u8], moves: &[Moved]) -> Option<Lesson> {
        let apart = std::iter::once(&None).chain(moves.iter().skip(1)); // no phrase goes on into the next try
        self.0.extend(presses.iter().zip(apart).map(|(&press, &moved)| Step { press, moved }));
        (self.0.len() >= LESSON).then(|| std::mem::take(self))
    }
}

/// Where she stands before and after a step, if that is known.
pub fn moved(from: Option<Point>, to: Option<Point>) -> Moved {
    let (from, to) = from.zip(to)?;
    let moved = [0, 1].map(|k| to[k] - from[k]);
    moved.iter().all(|px| px.abs() <= LONGEST_SLIDE).then(|| moved.map(|px| px as i8))
}

/// Her last move, and the one before
type Motion = [[i8; 2]; 2];

fn motion([before, last]: [Moved; 2]) -> Option<Motion> {
    Some([last?, before?])
}

pub struct Hands {
    /// Of many tries, one after the other
    steps: Vec<Step>,
    /// Every moment at which somebody knew how she moved, by that: the step that came next
    moments: Vec<(Motion, u32)>,
}

impl Hands {
    /// None: nobody saw her move, perhaps because no byte says where she is.
    pub fn of(Lesson(steps): Lesson) -> Option<Self> {
        let next = |(at, [before, last, next]): (usize, &[Step; 3])| Some((motion([before.moved, last.moved])?, next.moved.map(|_| at as u32 + 2)?));
        let mut moments: Vec<(Motion, u32)> = steps.array_windows().enumerate().filter_map(next).collect();
        moments.sort_unstable();
        steps.iter().any(|step| step.moved.is_some_and(|px| px != [0, 0])).then_some(Hands { steps, moments })
    }

    /// The moments when she moved as now; if they are few, those when her last move was this one; if those are few too, all.
    fn alike(&self, motion: Option<Motion>) -> Range<usize> {
        let those = |by: &dyn Fn(&Motion) -> std::cmp::Ordering| self.moments.partition_point(|(one, _)| by(one).is_lt())..self.moments.partition_point(|(one, _)| by(one).is_le());
        let nearly = motion.into_iter().flat_map(|now| [those(&|one| one.cmp(&now)), those(&|one| one[0].cmp(&now[0]))]);
        nearly.into_iter().find(|those| those.len() >= DRAWN).unwrap_or(0..self.moments.len())
    }

    /// What was pressed when it brought her nearest to there, a step counting as much as a px. before: her moves until now
    fn toward(&self, wish: Point, before: &[Moved], dice: &mut Dice) -> &[Step] {
        let (alike, wish) = (self.alike(before.last_chunk().copied().and_then(motion)), wish.map(|px| px as f32));
        let mut best = (f32::INFINITY, 0..0);
        for _ in 0..DRAWN {
            let begins = self.moments[alike.start + dice.below(alike.len() as u64) as usize].1 as usize;
            let mut left = wish;
            for (n, moved) in (1..=LONGEST_PHRASE).zip(self.steps[begins..].iter().map_while(|step| step.moved)) {
                left = [left[0] - f32::from(moved[0]), left[1] - f32::from(moved[1])];
                let badness = (left[0] * left[0] + left[1] * left[1]).sqrt() + n as f32;
                if badness < best.0 {
                    best = (badness, begins..begins + n);
                }
            }
        }
        &self.steps[best.1]
    }
}

/// Hands at work in one try: they go to one random point near her after the other.
pub struct Roaming<'a> {
    hands: &'a Hands,
    to: Point,
    /// Steps
    lasts: usize,
    phrase: Iter<'a, Step>,
}

impl<'a> Roaming<'a> {
    pub fn new(hands: &'a Hands) -> Self {
        Roaming { hands, to: [0, 0], lasts: 0, phrase: [].iter() }
    }

    /// before: the try's moves until now
    pub fn press(&mut self, here: Point, before: &[Moved], dice: &mut Dice) -> u8 {
        self.lasts = self.lasts.saturating_sub(1);
        if let Some(step) = self.phrase.next() {
            return step.press;
        }
        let cell = |point: Point| point.map(|px| px.div_euclid(CELL));
        if self.lasts == 0 || cell(here) == cell(self.to) {
            self.to = [0, 1].map(|k| here[k] - SCREEN[k] + dice.below(2 * SCREEN[k] as u64 + 1) as i64);
            self.lasts = WISH_LASTS;
        }
        self.phrase = self.hands.toward([0, 1].map(|k| self.to[k] - here[k]), before, dice).iter();
        self.phrase.next().expect("a phrase has a step").press
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A world where presses 0, 1 and 2 push her left, not at all or right, and she slides on. Where she is after these presses, and her moves
    fn slides(mut at: i64, presses: &mut dyn FnMut(i64, &[Moved]) -> u8, steps: usize) -> (i64, Vec<u8>, Vec<Moved>) {
        let (mut speed, mut pressed, mut moves) = (0, Vec::new(), Vec::new());
        for _ in 0..steps {
            let press = presses(at, &moves);
            speed = (speed + i64::from(press) - 1).clamp(-6, 6);
            moves.push(moved(Some([at, 0]), Some([at + speed, 0])));
            pressed.push(press);
            at += speed;
        }
        (at, pressed, moves)
    }

    #[test]
    fn she_comes_to_where_she_wishes_to_be() {
        let (mut dice, mut lesson) = (Dice::new(&[1]), Lesson::default());
        let mut held = 0;
        let whole = std::iter::repeat_with(|| {
            let (_, presses, moves) = slides(0, &mut |_, _| { if dice.chance(0.2) { held = dice.below(3) as u8 } held }, 50);
            lesson.add(&presses, &moves)
        }).flatten().next().unwrap();
        let hands = Hands::of(whole).unwrap();
        for to in [-150, -20, 33, 150] {
            let (mut phrase, mut came) = ([].iter(), false);
            slides(0, &mut |at, moves| {
                came |= (at - to).abs() <= 8;
                if phrase.len() == 0 {
                    phrase = hands.toward([to - at, 0], moves, &mut dice).iter();
                }
                phrase.next().unwrap().press
            }, 45);
            assert!(came, "to {to}");
        }
    }

    #[test]
    fn a_phrase_ends_where_its_try_ended_or_nobody_knew_where_she_was() {
        let mut lesson = Lesson::default();
        let whole = (0..).find_map(|n| {
            // One button in each half of a try, and the picture jumps between them
            let presses: Vec<u8> = (0..12).map(|step| (n * 2 % 30) as u8 + u8::from(step >= 6)).collect();
            let moves: Vec<Moved> = (0..12).map(|step| if step == 6 { None } else { Some([1, 0]) }).collect();
            lesson.add(&presses, &moves)
        });
        let hands = Hands::of(whole.unwrap()).unwrap();
        for seed in 0..200 {
            let phrase = hands.toward([500, 0], &[Some([1, 0]); 2], &mut Dice::new(&[seed]));
            assert!((1..=4).contains(&phrase.len()) && phrase.iter().all(|step| step.press == phrase[0].press));
        }
    }

    #[test]
    fn whoever_was_never_seen_to_move_has_no_hands() {
        for moves in [[None; 50], [Some([0, 0]); 50]] {
            let mut lesson = Lesson::default();
            assert!(Hands::of(std::iter::repeat_with(|| lesson.add(&[1; 50], &moves)).flatten().next().unwrap()).is_none());
        }
        assert_eq!([moved(Some([0, 0]), Some([LONGEST_SLIDE, -LONGEST_SLIDE])), moved(Some([0, 0]), Some([0, LONGEST_SLIDE + 1])), moved(None, Some([0, 0]))], [Some([32, -32]), None, None]);
    }
}
