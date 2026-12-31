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
        moments.iter().any(|(motion, _)| motion[0] != [0, 0]).then_some(Hands { steps, moments })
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

/// From here to there by this point, unless she is nearer already
pub fn way_by(by: Point, here: Point, there: Point) -> Vec<Point> {
    let to_go = |from: Point| (0..2).map(|k| (there[k] - from[k]).pow(2)).sum::<i64>();
    if to_go(here) <= to_go(by) { vec![there] } else { vec![by, there] }
}

/// Hands at work in one try: along the way she was given, if any, and then to one random point near her after the other.
pub struct Roaming<'a> {
    hands: &'a Hands,
    way: Iter<'a, Point>,
    to: Point,
    /// Steps
    lasts: usize,
    phrase: Iter<'a, Step>,
}

impl<'a> Roaming<'a> {
    pub fn new(hands: &'a Hands, way: &'a [Point]) -> Self {
        Roaming { hands, way: way.iter(), to: [0, 0], lasts: 0, phrase: [].iter() }
    }

    /// before: the try's moves until now
    pub fn press(&mut self, here: Point, before: &[Moved], dice: &mut Dice) -> u8 {
        self.lasts = self.lasts.saturating_sub(1);
        if let Some(step) = self.phrase.next() {
            return step.press;
        }
        let cell = |point: Point| point.map(|px| px.div_euclid(CELL));
        if self.lasts == 0 || cell(here) == cell(self.to) {
            (self.to, self.lasts) = match self.way.next() {
                Some(&to) => (to, usize::MAX), // when this lapsed too, she came less far (FINDINGS "Hands that follow an intent")
                None => ([0, 1].map(|k| here[k] - SCREEN[k] + dice.below(2 * SCREEN[k] as u64 + 1) as i64), WISH_LASTS),
            };
        }
        self.phrase = self.hands.toward([0, 1].map(|k| self.to[k] - here[k]), before, dice).iter();
        self.phrase.next().expect("a phrase has a step").press
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A world where presses 1 and 2 push her left and right, and she slides on, and 3 and 4 move her up and down as long as they last. What was pressed, and her moves
    fn plays(presses: &mut dyn FnMut(Point, &[Moved]) -> u8, steps: usize) -> (Vec<u8>, Vec<Moved>) {
        let (mut at, mut speed, mut pressed, mut moves) = ([0, 0], 0, Vec::new(), Vec::new());
        for _ in 0..steps {
            let press = presses(at, &moves);
            speed = (speed + [0, -1, 1, 0, 0][usize::from(press)]).clamp(-6, 6);
            let to = [at[0] + speed, at[1] + [0, 0, 0, -5, 5][usize::from(press)]];
            moves.push(moved(Some(at), Some(to)));
            pressed.push(press);
            at = to;
        }
        (pressed, moves)
    }

    /// Of these tries over and over
    fn learned(mut tries: impl FnMut() -> (Vec<u8>, Vec<Moved>)) -> Option<Hands> {
        let mut lesson = Lesson::default();
        let whole = std::iter::repeat_with(|| { let (presses, moves) = tries(); lesson.add(&presses, &moves) }).flatten().next().unwrap();
        assert!((65_536..66_000).contains(&whole.0.len()));
        Hands::of(whole)
    }

    #[test]
    fn she_goes_the_way_she_was_given_and_then_elsewhere() {
        let (mut dice, mut held) = (Dice::new(&[1]), 0);
        let hands = learned(|| plays(&mut |_, _| { if dice.chance(0.2) { held = dice.below(5) as u8 } held }, 50)).unwrap();
        for way in [[[-150, 0], [0, 90]], [[33, -60], [150, 60]], [[150, 0], [-20, -90]]] {
            let is_there = |at: Point, to: Point| (0..2).all(|k| (at[k] - to[k]).abs() <= CELL);
            let (mut roaming, mut ahead, mut left) = (Roaming::new(&hands, &way), &way[..], false);
            plays(&mut |at, moves| {
                match ahead {
                    [to, rest @ ..] if is_there(at, *to) => ahead = rest,
                    [] => left |= !is_there(at, way[1]),
                    _ => assert!(moves.len() < 150, "after {} steps she has {ahead:?} still to go", moves.len()),
                }
                roaming.press(at, moves, &mut dice)
            }, 500);
            assert!(ahead.is_empty() && left);
        }
    }

    #[test]
    fn who_is_nearer_already_goes_straight_on() {
        let goes_by = |here| way_by([10, -20], here, [30, -40]) == [[10, -20], [30, -40]];
        assert_eq!([[9, -20], [10, -19], [10, -20], [11, -20], [31, -65], [31, -10]].map(goes_by), [true, true, false, false, false, true]);
        assert_eq!(way_by([10, -20], [11, -20], [30, -40]), [[30, -40]]);
    }

    #[test]
    fn her_random_points_lie_on_all_sides_of_her_and_no_further_than_a_screen() {
        let hands = learned(|| (vec![1; 50], vec![Some([1, 0]); 50])).unwrap();
        let (mut dice, here) = (Dice::new(&[1]), [1000, -500]);
        let points: Vec<Point> = std::iter::repeat_with(|| { let mut roaming = Roaming::new(&hands, &[]); roaming.press(here, &[], &mut dice); roaming.to }).take(2000).collect();
        for k in 0..2 {
            let (least, most) = (points.iter().map(|to| to[k]).min().unwrap(), points.iter().map(|to| to[k]).max().unwrap());
            assert!((here[k] - SCREEN[k]..here[k] - SCREEN[k] + 9).contains(&least) && (here[k] + SCREEN[k] - 8..=here[k] + SCREEN[k]).contains(&most), "{least} to {most}");
        }
    }

    #[test]
    fn she_does_what_helped_when_she_moved_as_now_and_of_two_ways_the_shorter() {
        let (stands, slides) = ([Some([0, 0]); 2], [Some([-3, 0]); 2]);
        let tries = [(stands, 1, 5, 2), (stands, 2, 1, 10), (slides, 1, -5, 2), (slides, 3, 5, 2)];
        let mut each = tries.iter().cycle();
        let hands = learned(|| {
            let (before, press, px, steps) = each.next().unwrap();
            // The first of a try's moves counts for nothing
            ([vec![0; 3], vec![*press; *steps]].concat(), [&[None][..], before, &vec![Some([*px, 0]); *steps]].concat())
        }).unwrap();
        let pressed = |before: [Moved; 2]| hands.toward([10, 0], &before, &mut Dice::new(&[1])).iter().map(|step| step.press).collect::<Vec<_>>();
        assert_eq!([stands, slides].map(pressed), [[1, 1], [3, 3]]);
    }

    #[test]
    fn a_phrase_ends_where_its_try_ended_or_nobody_knew_where_she_was() {
        let mut tries = 0u8;
        let hands = learned(|| {
            tries = (tries + 1) % 15;
            // One button in each half of a try, and the picture jumps between them
            ((0..12).map(|step| tries * 2 + u8::from(step >= 6)).collect(), (0..12).map(|step| if step == 6 { None } else { Some([1, 0]) }).collect())
        }).unwrap();
        for seed in 0..200 {
            let phrase = hands.toward([500, 0], &[Some([1, 0]); 2], &mut Dice::new(&[seed]));
            assert!((1..=4).contains(&phrase.len()) && phrase.iter().all(|step| step.press == phrase[0].press));
        }
    }

    #[test]
    fn whoever_was_never_seen_to_move_has_no_hands() {
        assert!([None, Some([0, 0])].iter().all(|moved| learned(|| (vec![1; 50], vec![*moved; 50])).is_none()));
        assert_eq!([moved(Some([0, 0]), Some([LONGEST_SLIDE, -LONGEST_SLIDE])), moved(Some([0, 0]), Some([0, LONGEST_SLIDE + 1])), moved(None, Some([0, 0]))], [Some([32, -32]), None, None]);
    }
}
