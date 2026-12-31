//! What to wish for, worked backward from a goal over steps that were really taken: to stand in this room with at least so much, so many tries away from the goal. Before a step she needs
//! what she needs after it and what it takes. Her price is that of the cheapest wish of her room that she meets, so who holds more is never dearer. What a room or a thing is, nobody here knows.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::BinaryHeap;

use rustc_hash::FxHashMap;

/// How much of each thing, always in the same order, in any unit fine enough for what a step takes. The number of the room she stands in is one of them.
pub type Much = Box<[u32]>;

/// What a step does to how much she holds of a thing.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub enum After {
    /// She has so much less; below 0: she won some
    Less(i32),
    /// She has this much then, whatever she had: the number of the room she comes into
    Is(u32),
}

impl After {
    /// How much she needs before, to have so much after it. None: nobody has that then.
    fn needs(self, after: u32) -> Option<u32> {
        match self {
            After::Less(less) => Some(after.saturating_add_signed(less)),
            After::Is(much) => (after <= much).then_some(0),
        }
    }

    /// Whether who takes this one instead has as much then, with however much she began.
    fn leaves_no_less(self, other: After) -> bool {
        match (self, other) {
            (After::Less(one), After::Less(other)) => one <= other,
            (After::Is(one), After::Is(other)) => one >= other,
            _ => false,
        }
    }
}

/// A step that somebody took: into another room, or in one a win or a hit.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Step {
    pub from: u32,
    /// With no less than this somebody did it
    pub least: Much,
    pub after: Box<[After]>,
    pub tries: u64,
}

impl Step {
    fn needs(&self, after: &[u32]) -> Option<Much> {
        self.least.iter().zip(&self.after).zip(after).map(|((least, does), after)| Some(does.needs(*after)?.max(*least))).collect()
    }

    /// Whether nobody would ever take the other.
    fn is_no_worse(&self, other: &Step) -> bool {
        self.from == other.from && self.tries <= other.tries && is_enough(&other.least, &self.least) && self.after.iter().zip(&other.after).all(|(one, other)| one.leaves_no_less(*other))
    }
}

/// Without those that somebody poorer does as cheaply
pub fn worth_taking(mut steps: Vec<Step>) -> Vec<Step> {
    steps.sort_by_key(|step| (step.from, step.tries, step.least.iter().map(|least| u64::from(*least)).sum::<u64>()));
    steps.into_iter().fold(Vec::new(), |mut kept, step| {
        if !kept.iter().rev().take_while(|one| one.from == step.from).any(|one| one.is_no_worse(&step)) { kept.push(step) }
        kept
    })
}

pub fn is_enough(held: &[u32], need: &[u32]) -> bool {
    held.iter().zip(need).all(|(held, need)| held >= need)
}

/// So many tries before the goal, in this room, with at least so much
pub type Wish = (u64, u32, Much);

/// The price as far as so many binary digits of it tell
pub fn rounded(tries: u64, digits: u32) -> u64 {
    let unsure = (u64::BITS - tries.leading_zeros()).saturating_sub(digits);
    tries >> unsure << unsure
}

/// Its price as far as it counts, and how much it asks for of the most that anybody held, all together
type Waiting = (u64, u64, Wish);

/// All wishes worth having, the cheapest first as far as prices count: a saver's price is the least of those in her room that she meets. Whoever asks for them stops when she has seen enough.
pub struct Wishes<'a> {
    /// The steps that lead into each room, or are taken in it
    into: &'a FxHashMap<u32, Vec<Step>>,
    /// The most that anybody ever held of each thing: for more nobody can wish
    most: &'a [u32],
    /// How many binary digits of a price count
    digits: u32,
    queue: BinaryHeap<Reverse<Waiting>>,
    told: FxHashMap<u32, Vec<Much>>,
}

impl<'a> Wishes<'a> {
    /// Each at its price to the try
    pub fn new(goal: impl IntoIterator<Item = Wish>, into: &'a FxHashMap<u32, Vec<Step>>, most: &'a [u32]) -> Self {
        Wishes::about(u64::BITS, goal, into, most)
    }

    /// Prices are guesses. Of those that are alike in so many digits the wish that asks least comes first, and those that ask more for as good as the same price are none.
    pub fn about(digits: u32, goal: impl IntoIterator<Item = Wish>, into: &'a FxHashMap<u32, Vec<Step>>, most: &'a [u32]) -> Self {
        let mut wishes = Wishes { into, most, digits, queue: BinaryHeap::new(), told: FxHashMap::default() };
        goal.into_iter().for_each(|wish| wishes.wait(wish));
        wishes
    }

    fn wait(&mut self, wish: Wish) {
        if !is_enough(self.most, &wish.2) { return }
        let asks = wish.2.iter().zip(self.most).map(|(need, most)| (u64::from(*need) << 16) / u64::from((*most).max(1))).sum();
        self.queue.push(Reverse((rounded(wish.0, self.digits), asks, wish)));
    }

    pub fn waiting(&self) -> usize {
        self.queue.len()
    }
}

impl Iterator for Wishes<'_> {
    type Item = Wish;

    fn next(&mut self) -> Option<Wish> {
        loop {
            let Reverse((_, _, (tries, room, need))) = self.queue.pop()?;
            let cheaper = self.told.entry(room).or_default();
            if cheaper.iter().any(|asked| is_enough(&need, asked)) { continue }
            cheaper.push(need.clone());
            let into = self.into;
            into.get(&room).into_iter().flatten().filter_map(|step| Some((tries + step.tries, step.from, step.needs(&need)?))).for_each(|before| self.wait(before));
            return Some((tries, room, need));
        }
    }
}

#[cfg(test)]
mod tests {
    use std::collections::{BTreeMap, BTreeSet};

    use super::*;
    use crate::dice::Dice;
    use After::{Is, Less};

    /// Rooms on a line: where shots lie, a barrier, the last fight. Each holds shots, energy and the number of her room.
    const STORE: u32 = 0;
    const BARRIER: u32 = 1;
    const BOSS: u32 = 2;
    const ROUND: u32 = 3;
    const GOAL: u32 = 4;
    const NOTHING: [After; 3] = [Less(0); 3];
    const INTO_A_ROOM: [After; 3] = [Less(0), Less(0), Is(0)];

    struct World {
        into: FxHashMap<u32, Vec<Step>>,
        most: [u32; 3],
    }

    type State = (u32, [u32; 3]);

    fn step(from: u32, least: [u32; 3], after: [After; 3], tries: u64) -> Step {
        Step { from, least: least.into(), after: after.into(), tries }
    }

    /// Of a number with so many steps, each taking so much and so many tries.
    fn fight(room: u32, end: u32, [shots, energy]: [i32; 2], tries: u64) -> Vec<(u32, Step)> {
        (0..end).map(|done| (room, step(room, [shots.max(0) as u32, energy.max(0) as u32, done], [Less(shots), Less(energy), Less(-1)], tries))).collect()
    }

    fn walk(from: u32, to: u32, least: [u32; 3], tries: u64) -> (u32, Step) {
        (to, step(from, least, INTO_A_ROOM, tries))
    }

    /// One shot, or one unit of energy, at a time
    fn finds(room: u32, what: usize, tries: u64) -> (u32, Step) {
        let mut after = NOTHING;
        after[what] = Less(-1);
        (room, step(room, [0; 3], after, tries))
    }

    impl World {
        fn of(most: [u32; 3], steps: impl IntoIterator<Item = (u32, Step)>) -> Self {
            let mut into: FxHashMap<u32, Vec<Step>> = FxHashMap::default();
            steps.into_iter().for_each(|(to, step)| into.entry(to).or_default().push(step));
            World { into: into.into_iter().map(|(to, steps)| (to, worth_taking(steps))).collect(), most }
        }

        fn wishes(&self) -> Vec<Wish> {
            self.about(u64::BITS)
        }

        fn about(&self, digits: u32) -> Vec<Wish> {
            Wishes::about(digits, [(0, GOAL, [0; 3].into())], &self.into, &self.most).collect()
        }

        /// The steps she can take, and where each leaves her: none that takes more than she has.
        fn steps(&self, (room, held): State) -> Vec<(u64, State)> {
            let can = self.into.iter().flat_map(|(to, steps)| steps.iter().map(move |step| (*to, step))).filter(|(_, step)| step.from == room && is_enough(&held, &step.least));
            can.filter_map(|(to, step)| {
                let then = held.iter().zip(&step.after).zip(self.most).map(|((held, does), most)| Some(match does { Less(less) => u32::try_from(*held as i32 - less).ok()?, Is(much) => *much }.min(most)));
                Some((step.tries, (to, then.collect::<Option<Vec<_>>>()?.try_into().expect("three things"))))
            }).collect()
        }

        /// From every state the tries to the goal, by trying all steps from all states: no wishes in it.
        fn by_all_steps(&self) -> BTreeMap<State, u64> {
            let states: Vec<State> = (STORE..=GOAL).flat_map(|room| (0..=self.most[0]).flat_map(move |shots| (0..=self.most[1]).flat_map(move |energy| (0..=self.most[2]).map(move |number| (room, [shots, energy, number]))))).collect();
            let mut away: BTreeMap<State, u64> = states.iter().filter(|state| state.0 == GOAL).map(|state| (*state, 0)).collect();
            loop {
                let nearer: Vec<(State, u64)> = states.iter().filter_map(|state| {
                    let best = self.steps(*state).into_iter().filter_map(|(tries, then)| Some(tries + away.get(&then)?)).min()?;
                    away.get(state).is_none_or(|known| best < *known).then_some((*state, best))
                }).collect();
                if nearer.is_empty() { return away }
                away.extend(nearer);
            }
        }

        fn price(&self, state: State) -> Option<u64> {
            price(&self.wishes(), state)
        }

        /// The rooms where she stands, one after the other, and how much she holds of the first two things: as the cheapest wishes lead her.
        fn way(&self, state: State) -> Vec<State> {
            let wishes = self.wishes();
            std::iter::successors(Some(state), |state| {
                let on = self.steps(*state).into_iter().filter_map(|(tries, then)| Some((tries + price(&wishes, then)?, then))).min()?;
                (state.0 != GOAL).then_some(on.1)
            }).collect()
        }

        /// Where she wins shots or energy on her way
        fn fetches(&self, state: State) -> BTreeSet<(u32, usize)> {
            self.way(state).windows(2).flat_map(|two| (0..2).filter(|&k| two[1].1[k] > two[0].1[k]).map(|k| (two[0].0, k)).collect::<Vec<_>>()).collect()
        }

        fn rooms(&self, state: State) -> Vec<u32> {
            let mut rooms: Vec<u32> = self.way(state).into_iter().map(|one| one.0).collect();
            rooms.dedup();
            rooms
        }
    }

    fn price(wishes: &[Wish], (room, held): State) -> Option<u64> {
        wishes.iter().filter(|(_, its, need)| *its == room && is_enough(&held, need)).map(|wish| wish.0).min()
    }

    /// The barrier takes 8 x 2 shots, the last fight 27 x 1; shots lie only in the store.
    fn hall(more: impl IntoIterator<Item = (u32, Step)>) -> World {
        let ways = [walk(STORE, BARRIER, [0; 3], 5), walk(BARRIER, STORE, [0; 3], 5), walk(BARRIER, BOSS, [0, 0, 8], 5), walk(BOSS, BARRIER, [0; 3], 5), walk(BOSS, GOAL, [0, 0, 27], 1), finds(STORE, 0, 4)];
        World::of([70, 0, 27], ways.into_iter().chain(fight(BARRIER, 8, [2, 0], 3)).chain(fight(BOSS, 27, [1, 0], 3)).chain(more))
    }

    #[test]
    fn case_1_and_16_she_fetches_what_the_whole_way_takes_and_no_more() {
        let hall = hall([]);
        for shots in 0..=70 {
            let fetched = |state| hall.way(state).windows(2).filter(|two| two[1].1[0] > two[0].1[0]).count();
            assert_eq!(fetched((BARRIER, [shots, 0, 0])), 43usize.saturating_sub(shots as usize), "{shots} before the barrier");
            assert_eq!(hall.fetches((BOSS, [shots, 0, 0])).is_empty(), shots >= 27, "{shots} behind it");
        }
        assert_eq!(hall.fetches((BARRIER, [27, 0, 8])), [].into(), "she broke it already");
        // One is missing, and to go back takes the barrier again
        let near = self::hall([finds(BARRIER, 0, 40)]);
        assert_eq!(near.way((BARRIER, [26, 0, 8])).windows(2).filter(|two| two[1].1[0] > two[0].1[0]).count(), 1);
    }

    #[test]
    fn a_hit_takes_a_part_of_a_shot() {
        // In hundredths: 27 hits of 1.39 are 37.53
        let world = |most| World::of([most, 0, 27], fight(BOSS, 27, [139, 0], 3).into_iter().chain([walk(BOSS, GOAL, [0, 0, 27], 1)]));
        assert_eq!([3752, 3753, 3754].map(|shots| world(3800).price((BOSS, [shots, 0, 0])).is_some()), [false, true, true]);
    }

    #[test]
    fn case_2_who_has_no_shots_pays_what_those_paid_who_tried_without() {
        let hits = [([1, 0], 2), ([0, 30], 10)].map(|(least, tries)| (BOSS, step(BOSS, [least[0], least[1], 0], [Less(least[0] as i32), Less(0), Less(-1)], tries)));
        let world = World::of([9, 99, 5], hits.into_iter().chain([walk(BOSS, GOAL, [0, 0, 5], 1)]));
        assert_eq!([[0, 29], [0, 30], [0, 99], [5, 0], [4, 99]].map(|[shots, energy]| world.price((BOSS, [shots, energy, 0]))), [None, Some(51), Some(51), Some(11), Some(4 * 2 + 10 + 1)]);
    }

    #[test]
    fn case_4_she_fetches_where_she_stands() {
        assert_eq!(hall([finds(BARRIER, 0, 4)]).fetches((BARRIER, [40, 0, 0])), [(BARRIER, 0)].into());
    }

    #[test]
    fn case_5_enough_of_one_supply_is_not_enough_of_the_other() {
        let world = World::of([70, 200, 27], [walk(STORE, BOSS, [0; 3], 5), walk(BOSS, STORE, [0; 3], 5), walk(BOSS, GOAL, [0, 0, 27], 1), finds(STORE, 0, 4), finds(STORE, 1, 1)].into_iter().chain(fight(BOSS, 27, [1, 6], 3)));
        for shots in [0, 1, 26, 27, 43, 44, 63, 64] {
            for energy in [0, 1, 160, 161, 162, 200] {
                let lacks = [(27, shots, 0), (162, energy, 1)].into_iter().filter(|(all, has, _)| has < all).map(|(.., k)| (STORE, k)).collect();
                assert_eq!(world.fetches((BOSS, [shots, energy, 0])), lacks, "{shots} shots and {energy} energy");
            }
        }
    }

    #[test]
    fn case_6_and_11_who_is_left_with_nothing_behind_a_barrier_walks_round_the_next() {
        let world = World::of([70, 0, 32], fight(BARRIER, 32, [2, 0], 3).into_iter().chain(fight(BOSS, 20, [2, 0], 3)).chain([walk(BARRIER, BOSS, [0, 0, 32], 5), walk(BOSS, GOAL, [0, 0, 20], 1), walk(BOSS, ROUND, [0; 3], 100), walk(ROUND, GOAL, [0; 3], 1), finds(STORE, 0, 9), walk(BOSS, STORE, [0; 3], 9), walk(STORE, BARRIER, [0; 3], 9), walk(BARRIER, STORE, [0; 3], 9)]));
        assert_eq!(world.rooms((BARRIER, [64, 0, 0])), [BARRIER, BOSS, ROUND, GOAL]);
        assert_eq!(world.rooms((BOSS, [40, 0, 0])), [BOSS, GOAL]);
    }

    #[test]
    fn case_7_what_only_the_barrier_uses_up_is_fetched_for_it() {
        let world = World::of([70, 0, 27], [walk(STORE, BARRIER, [0; 3], 5), walk(BARRIER, STORE, [0; 3], 5), walk(BARRIER, BOSS, [0, 0, 8], 5), walk(BOSS, GOAL, [0, 0, 27], 1), finds(STORE, 0, 4)].into_iter().chain(fight(BARRIER, 8, [2, 0], 3)).chain(fight(BOSS, 27, [0, 0], 3)));
        assert_eq!([0, 15, 16].map(|shots| world.fetches((BARRIER, [shots, 0, 0])).is_empty()), [false, false, true]);
        assert!(world.fetches((BOSS, [0; 3])).is_empty());
    }

    #[test]
    fn case_8_9_and_13_a_number_bars_only_the_crossings_whose_crossers_had_moved_it() {
        // Past it into the round room they went as they came; through it with its last step, the win unseen
        let world = World::of([70, 0, 8], fight(BARRIER, 8, [2, 0], 3).into_iter().chain([walk(BARRIER, BOSS, [2, 0, 7], 5), walk(BARRIER, ROUND, [0; 3], 5), finds(BARRIER, 0, 100), walk(BOSS, GOAL, [0; 3], 1), walk(ROUND, GOAL, [0; 3], 5000)]));
        assert_eq!(world.price((BARRIER, [16, 0, 0])), Some(7 * 3 + 5 + 1), "it still bars");
        assert_eq!(world.price((BARRIER, [0; 3])), Some(16 * 100 + 7 * 3 + 5 + 1));
        assert_eq!(world.price((ROUND, [0; 3])), Some(5000));
        let beside = World::of([70, 0, 8], fight(BARRIER, 8, [2, 0], 3).into_iter().chain([walk(BARRIER, GOAL, [0; 3], 1900), finds(BARRIER, 0, 100)]));
        assert_eq!(beside.price((BARRIER, [0; 3])), Some(1900));
    }

    #[test]
    fn case_10_shots_that_lie_only_behind_the_barrier() {
        let world = World::of([70, 0, 27], [walk(BARRIER, BOSS, [0, 0, 8], 5), walk(BOSS, GOAL, [0, 0, 27], 1), finds(BOSS, 0, 4)].into_iter().chain(fight(BARRIER, 8, [2, 0], 3)).chain(fight(BOSS, 27, [1, 0], 3)));
        for shots in 0..=70 {
            assert_eq!(world.price((BARRIER, [shots, 0, 0])).is_some(), shots >= 16);
            if shots >= 16 { assert_eq!(world.fetches((BARRIER, [shots, 0, 0])).is_empty(), shots >= 43, "{shots}"); }
        }
    }

    #[test]
    fn case_12_and_14_a_purse_that_the_barrier_leaves_half_full() {
        for others in [[(5, 4, 3), (10, 4, 9)], [(25, 1, 3), (12, 8, 3)]] {
            let [(one, takes, tries), (other, its, slower)] = others;
            let hits = fight(BOSS, one, [takes, 0], tries).into_iter().chain(fight(ROUND, other, [its, 0], slower)).chain(fight(ROUND, other, [0, 0], 4 * slower));
            let world = World::of([160, 0, 32], hits.chain(fight(BARRIER, 6, [3, 0], 3)).chain([walk(BARRIER, BOSS, [0, 0, 6], 5), walk(BARRIER, ROUND, [0, 0, 6], 5), walk(BOSS, GOAL, [0, 0, one], 1), walk(ROUND, GOAL, [0, 0, other], 1), finds(BARRIER, 0, 6)]));
            let wishes = world.wishes();
            let prices: Vec<_> = (0..=160).map(|shots| price(&wishes, (BARRIER, [shots, 0, 0])).unwrap()).collect();
            assert!(prices.is_sorted_by(|less, more| more <= less));
        }
    }

    /// She stepped out before the barrier. That it is gone shows only if it left something that she holds, and somebody who held it came back.
    #[test]
    fn case_15_a_barrier_she_won_and_stepped_away_from() {
        let back = |held| (BARRIER, step(STORE, [0, held, 0], [Less(0), Less(0), Is(8)], 5));
        let hall = |back| World { most: [70, 1, 27], ..World::of([0; 3], hall([back]).into_iter()) };
        assert_eq!([0, 1].map(|held| hall(back(1)).fetches((STORE, [30, held, 0])).is_empty()), [false, true]);
        assert!(hall(back(0)).fetches((STORE, [30, 0, 0])).is_empty(), "WRONG: one who came back and holds nothing that says so opens it for all");
    }

    impl IntoIterator for World {
        type Item = (u32, Step);
        type IntoIter = std::vec::IntoIter<(u32, Step)>;

        fn into_iter(self) -> Self::IntoIter {
            self.into.into_iter().flat_map(|(to, steps)| steps.into_iter().map(move |step| (to, step))).collect::<Vec<_>>().into_iter()
        }
    }

    fn any_world(dice: &mut Dice) -> World {
        let most = [6, 4, 3];
        let steps = (0..dice.below(20) + 4).map(|_| {
            let mut amount = |most: u32| dice.below(u64::from(most) + 1) as u32;
            let (from, to) = (amount(3), amount(4));
            let least = most.map(|most| amount(most) * amount(1));
            let less = [amount(4) as i32 - 2, amount(4) as i32 - 2].map(Less);
            let number = if from == to { Less(amount(2) as i32 - 1) } else { Is(amount(1) * amount(3)) };
            (to, step(from, least, [less[0], less[1], number], u64::from(amount(9)) + 1))
        }).collect::<Vec<_>>();
        World::of(most, steps)
    }

    /// 10,000 worlds: who holds more is never dearer, and each price is what the cheapest of all chains of steps costs.
    #[test]
    fn a_price_is_that_of_the_cheapest_way_there_is_and_who_holds_more_is_never_dearer() {
        let mut dice = Dice::new(&[1]);
        let mut with_a_way = 0;
        for _ in 0..10_000 {
            let world = any_world(&mut dice);
            let (wishes, away) = (world.wishes(), world.by_all_steps());
            assert!(wishes.is_sorted_by_key(|wish| wish.0));
            for room in STORE..=GOAL {
                for held in (0..7 * 5 * 4).map(|k| [k / 20, k / 4 % 5, k % 4]) {
                    let hers = price(&wishes, (room, held));
                    assert_eq!(hers, away.get(&(room, held)).copied(), "{room} {held:?}");
                    with_a_way += usize::from(room != GOAL && hers.is_some());
                    for k in 0..3 {
                        let mut less = held;
                        less[k] = held[k].saturating_sub(1);
                        assert!(price(&wishes, (room, less)).is_none_or(|dearer| hers.is_some_and(|hers| hers <= dearer)));
                    }
                }
            }
        }
        assert!(with_a_way > 100_000, "{with_a_way}");
    }

    /// Whoever has a way has one still, and who holds more is never dearer.
    #[test]
    fn by_fewer_digits_there_are_fewer_wishes_and_a_price_is_a_little_off() {
        let mut dice = Dice::new(&[2]);
        let (mut exact, mut coarse, mut furthest) = (0, 0, 1.0_f64);
        for _ in 0..3_000 {
            let world = any_world(&mut dice);
            let [all, about] = [world.wishes(), world.about(3)];
            (exact, coarse) = (exact + all.len(), coarse + about.len());
            assert!(about.is_sorted_by_key(|wish| rounded(wish.0, 3)));
            for room in STORE..=GOAL {
                for held in (0..7 * 5 * 4).map(|k| [k / 20, k / 4 % 5, k % 4]) {
                    let [true_one, hers] = [&all, &about].map(|wishes| price(wishes, (room, held)));
                    assert_eq!(true_one.is_some(), hers.is_some());
                    for less in (0..3).filter(|k| held[*k] > 0).map(|k| std::array::from_fn(|its| held[its] - u32::from(its == k))) {
                        assert!(price(&about, (room, less)).is_none_or(|dearer| hers.is_some_and(|hers| hers <= dearer)));
                    }
                    if let Some((true_one, hers)) = true_one.zip(hers).filter(|(one, _)| *one > 0) { furthest = furthest.max(hers as f64 / true_one as f64).max(true_one as f64 / hers as f64) }
                }
            }
        }
        assert!(coarse < exact && furthest < 1.5, "{exact} {coarse} {furthest}");
    }
}
