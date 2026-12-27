//! What it takes to get from one room to another, and to win something there: as many tries as it costs her, by what she holds. Whoever holds no more than
//! she does and came through shows that she can; whoever holds no less and failed counts against her.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

/// How much a save holds of what tells passages apart, by byte and bits. Of two holdings neither may be the greater.
#[derive(Clone, Debug, Default, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct Holding(BTreeMap<(usize, u8), u8>);

impl Holding {
    pub fn new(held: impl IntoIterator<Item = ((usize, u8), u8)>) -> Self {
        Holding(held.into_iter().filter(|&(_, much)| much > 0).collect())
    }

    pub fn only(&self, things: &BTreeSet<(usize, u8)>) -> Self {
        Holding(self.0.iter().filter(|(thing, _)| things.contains(thing)).map(|(&thing, &much)| (thing, much)).collect())
    }

    pub fn much(&self, thing: (usize, u8)) -> u8 {
        self.0.get(&thing).copied().unwrap_or(0)
    }

    pub fn with(&self, thing: (usize, u8), much: u8) -> Self {
        Holding(self.0.iter().map(|(&thing, &much)| (thing, much)).chain([(thing, much)]).collect())
    }

    pub fn is_within(&self, other: &Holding) -> bool {
        self.0.iter().all(|(thing, much)| other.0.get(thing) >= Some(much))
    }
}

/// What a try can come to.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub enum To {
    /// By its number in World::rooms
    Room(u32),
    /// More of this byte's bits than she began with
    Won(usize, u8),
}

/// Tries by the number of their holding
type Counts = FxHashMap<usize, u64>;

/// From a room to what is won there, or to where nobody came (None), each with what it cost in dreams that held no more than she, if any came
pub type LastSteps = BTreeMap<(u32, Option<To>), Option<u64>>;

/// The rooms with a way, each with the tries it takes
pub type Far = FxHashMap<u32, u64>;

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Exits {
    /// Begun in the room
    tries: Counts,
    came: BTreeMap<To, Counts>,
}

/// What came of tries, by the room where they began and what they held there.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Roads {
    rooms: BTreeMap<u32, Exits>,
    holdings: Vec<Holding>,
    numbers: FxHashMap<Holding, usize>,
}

impl Roads {
    pub fn tried(&mut self, from: u32, held: &Holding) {
        let number = self.number(held);
        *self.rooms.entry(from).or_default().tries.entry(number).or_default() += 1;
    }

    /// What a try that was told came to, each once.
    pub fn came(&mut self, from: u32, held: &Holding, to: To) {
        let number = self.number(held);
        *self.rooms.entry(from).or_default().came.entry(to).or_default().entry(number).or_default() += 1;
    }

    fn number(&mut self, held: &Holding) -> usize {
        *self.numbers.entry(held.clone()).or_insert_with(|| {
            self.holdings.push(held.clone());
            self.holdings.len() - 1
        })
    }

    /// The same tries as if nobody had looked at anything else, as what counted once.
    fn only(&self, things: &BTreeSet<(usize, u8)>) -> Roads {
        let mut roads = Roads::default();
        let numbers: Vec<usize> = self.holdings.iter().map(|held| roads.number(&held.only(things))).collect();
        let together = |counts: &Counts| counts.iter().fold(Counts::default(), |mut sums, (&its, times)| { *sums.entry(numbers[its]).or_default() += times; sums });
        roads.rooms = self.rooms.iter().map(|(&from, exits)| {
            (from, Exits { tries: together(&exits.tries), came: exits.came.iter().map(|(&to, counts)| (to, together(counts))).collect() })
        }).collect();
        roads
    }

    #[cfg(test)]
    pub fn tries_to(&self, last: &LastSteps, held: &Holding) -> Far {
        Ways::new(self, self.holdings.iter().chain([held]).flat_map(|held| held.0.keys().copied()).collect()).find(last, held).as_ref().clone()
    }

    /// The rooms where tries that won this began.
    pub fn won_from(&self, thing: To) -> impl Iterator<Item = u32> + '_ {
        self.rooms.iter().filter(move |(_, exits)| exits.came.contains_key(&thing)).map(|(&room, _)| room)
    }
}

/// A room's tries laid out so that all these passages out of it are priced at once: thousands who each hold something else ask for all of them.
struct Laid {
    /// Those tried there, by their numbers
    holdings: Vec<usize>,
    /// Of each, which of the others hold no less, and which no more
    above: Vec<Vec<u64>>,
    below: Vec<Vec<u64>>,
    /// Of each, its tries, and how often it came through which passage
    tries: Vec<u64>,
    came: Vec<Vec<(usize, u64)>>,
    /// What each passage cost everybody
    at_first: Vec<u64>,
}

impl Laid {
    fn of(rows: &Rows, exits: &Exits, passages: &[Option<To>]) -> Self {
        let holdings: Vec<usize> = exits.tries.keys().copied().collect();
        let came = |to: &Option<To>| to.and_then(|to| exits.came.get(&to));
        let which = |is_in: &dyn Fn(usize) -> bool| bits(holdings.iter().map(|&its| is_in(its)));
        let sum = |counts: &Counts| counts.values().sum::<u64>().max(1);
        Laid {
            above: holdings.iter().map(|&one| which(&|its| rows.is_within(one, its))).collect(),
            below: holdings.iter().map(|&one| which(&|its| rows.is_within(its, one))).collect(),
            tries: holdings.iter().map(|its| exits.tries[its]).collect(),
            came: holdings.iter().map(|its| passages.iter().enumerate().filter_map(|(passage, to)| Some((passage, *came(to)?.get(its)?))).collect()).collect(),
            at_first: passages.iter().map(|to| sum(&exits.tries).div_ceil(came(to).map_or(1, sum))).collect(),
            holdings,
        }
    }

    /// The tries that each passage costs her.
    /// The rate at which she gets through can only rise with what she holds. So, among tries of between so much and so much, hers in the midst: the most any
    /// lower end shows, each by the upper end that shows the least. Before any try one passage counts, at what it cost everybody, but
    /// at no more than this.
    fn prices(&self, her: &Her, at_most: u64) -> Vec<u64> {
        let which = |is_in: &dyn Fn(usize) -> bool| bits(self.holdings.iter().map(|&its| is_in(its)));
        let (less, more) = (which(&|its| her.is_less[its] && !her.is_more[its]), which(&|its| her.is_more[its] && !her.is_less[its]));
        let same = self.sums(&which(&|its| her.is_less[its] && her.is_more[its]));
        // Whoever compares and holds no less than the one end and no more than the other: some who hold less than she and some who hold more.
        let parts = |those: &[u64], within: &[Vec<u64>]| {
            let part = |end: usize| self.sums(&those.iter().zip(&within[end]).map(|(those, within)| those & within).collect::<Vec<_>>());
            ones(those).map(part).chain([(0, vec![0; self.at_first.len()])]).collect::<Vec<_>>()
        };
        let (lows, highs) = (parts(&less, &self.above), parts(&more, &self.below));
        self.at_first.iter().enumerate().map(|(passage, at_first)| {
            let price = |low: &Sums, high: &Sums| (at_most.min(*at_first) + same.0 + low.0 + high.0).div_ceil(1 + same.1[passage] + low.1[passage] + high.1[passage]);
            lows.iter().filter_map(|low| highs.iter().map(|high| price(low, high)).max()).min().expect("her own holding is an end")
        }).collect()
    }

    /// Of all these holdings.
    fn sums(&self, those: &[u64]) -> Sums {
        let (mut tries, mut came) = (0, vec![0; self.at_first.len()]);
        for its in ones(those) {
            tries += self.tries[its];
            self.came[its].iter().for_each(|&(passage, times)| came[passage] += times);
        }
        (tries, came)
    }
}

/// Tries, and how many of them came through each passage
type Sums = (u64, Vec<u64>);

fn bits(those: impl ExactSizeIterator<Item = bool>) -> Vec<u64> {
    let mut bits = vec![0; those.len().div_ceil(64)];
    those.enumerate().filter(|(_, is_in)| *is_in).for_each(|(k, _)| bits[k / 64] |= 1 << (k % 64));
    bits
}

fn ones(bits: &[u64]) -> impl Iterator<Item = usize> + '_ {
    bits.iter().enumerate().flat_map(|(word, &bits)| std::iter::successors(Some(bits), |bits| Some(bits & bits.wrapping_sub(1))).take_while(|bits| *bits != 0).map(move |bits| 64 * word + bits.trailing_zeros() as usize))
}

/// Of each holding, by its number, a bit for each amount of each thing that anybody holds: whether it is as much. They are compared with each other millions of times.
struct Rows {
    bits: Bits,
    rows: Vec<Vec<u64>>,
}

impl Rows {
    fn of(holdings: &[Holding]) -> Self {
        let amounts: BTreeSet<_> = holdings.iter().flat_map(|held| held.0.iter().map(|(&thing, &much)| (thing, much))).collect();
        let bits: BTreeMap<_, usize> = amounts.into_iter().zip(0..).collect();
        Rows { rows: holdings.iter().map(|held| row(&bits, held.0.iter().flat_map(|(&thing, &much)| up_to(&bits, thing, much)))).collect(), bits }
    }

    fn is_within(&self, one: usize, other: usize) -> bool {
        is_within(&self.rows[one], &self.rows[other])
    }

    /// Which are no more and which no less than this.
    fn compare(&self, held: &Holding) -> Her {
        let hers = row(&self.bits, held.0.iter().flat_map(|(&thing, &much)| up_to(&self.bits, thing, much)));
        let next = |(&thing, &much): (&(usize, u8), &u8)| self.bits.range((thing, much)..=(thing, u8::MAX)).next().map(|(_, bit)| *bit);
        let more: Option<Vec<usize>> = held.0.iter().map(next).collect(); // None: nobody holds as much
        let more = more.map(|bits| row(&self.bits, bits));
        Her {
            is_less: self.rows.iter().map(|its| is_within(its, &hers)).collect(),
            is_more: self.rows.iter().map(|its| more.as_ref().is_some_and(|more| is_within(more, its))).collect(),
        }
    }
}

type Bits = BTreeMap<((usize, u8), u8), usize>;

fn up_to(bits: &Bits, thing: (usize, u8), much: u8) -> impl Iterator<Item = usize> + '_ {
    bits.range((thing, 0)..=(thing, much)).map(|(_, bit)| *bit)
}

fn row(bits: &Bits, set: impl IntoIterator<Item = usize>) -> Vec<u64> {
    let mut row = vec![0; bits.len().div_ceil(64)];
    set.into_iter().for_each(|bit| row[bit / 64] |= 1 << (bit % 64));
    row
}

fn is_within(one: &[u64], other: &[u64]) -> bool {
    one.iter().zip(other).all(|(one, other)| one & !other == 0)
}

/// Which holdings are no more and no less than hers, by their numbers.
struct Her {
    is_less: Vec<bool>,
    is_more: Vec<bool>,
}

/// Ways over the same roads, each found once.
pub struct Ways {
    things: BTreeSet<(usize, u8)>,
    roads: Roads,
    rows: Rows,
    /// The rooms that each leads to, and its passages there
    rooms: BTreeMap<u32, (Vec<u32>, Laid)>,
    last: FxHashMap<(u32, Option<To>), Laid>,
    far: FxHashMap<(LastSteps, Holding), Arc<Far>>,
}

impl Ways {
    /// Told apart by what is held of these things alone.
    pub fn new(roads: &Roads, things: BTreeSet<(usize, u8)>) -> Self {
        let roads = roads.only(&things);
        let rows = Rows::of(&roads.holdings);
        let rooms = roads.rooms.iter().map(|(&room, exits)| {
            let to: Vec<u32> = exits.came.keys().filter_map(|to| if let To::Room(room) = to { Some(*room) } else { None }).collect();
            let laid = Laid::of(&rows, exits, &to.iter().map(|&room| Some(To::Room(room))).collect::<Vec<_>>());
            (room, (to, laid))
        }).collect();
        Ways { rooms, roads, rows, things, last: FxHashMap::default(), far: FxHashMap::default() }
    }

    pub fn find(&mut self, last: &LastSteps, held: &Holding) -> Arc<Far> {
        let held = held.only(&self.things);
        if let Some(far) = self.far.get(&(last.clone(), held.clone())) {
            return far.clone();
        }
        for &(room, to) in last.keys() {
            self.last.entry((room, to)).or_insert_with(|| Laid::of(&self.rows, self.roads.rooms.get(&room).unwrap_or(&Exits::default()), &[to]));
        }
        let far = Arc::new(self.tries_to(last, &held));
        self.far.insert((last.clone(), held), far.clone());
        far
    }

    /// For each room with a way, how many tries she is away from one of these last steps being done.
    fn tries_to(&self, last: &LastSteps, held: &Holding) -> Far {
        let her = self.rows.compare(held);
        let mut before: FxHashMap<u32, Vec<(u32, u64)>> = FxHashMap::default();
        for (&from, (to, laid)) in &self.rooms {
            to.iter().zip(laid.prices(&her, u64::MAX)).for_each(|(&to, price)| before.entry(to).or_default().push((from, price)));
        }
        let mut far = Far::default();
        let mut next: BTreeSet<(u64, u32)> = last.iter().map(|(step, dreamt)| (self.last[step].prices(&her, dreamt.unwrap_or(u64::MAX))[0], step.0)).collect();
        while let Some((tries, here)) = next.pop_first() {
            if far.contains_key(&here) {
                continue;
            }
            far.insert(here, tries);
            next.extend(before.get(&here).into_iter().flatten().filter(|(from, _)| !far.contains_key(from)).map(|&(from, price)| (tries + price, from)));
        }
        far
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dice::Dice;

    const MISSILES: (usize, u8) = (7, 255);

    fn sum(one: [u64; 2], other: [u64; 2]) -> [u64; 2] {
        [one[0] + other[0], one[1] + other[1]]
    }

    fn with(missiles: u8) -> Holding {
        Holding::new([(MISSILES, missiles)])
    }

    fn goes(roads: &mut Roads, from: u32, held: &Holding, came: impl IntoIterator<Item = To>) {
        roads.tried(from, held);
        came.into_iter().for_each(|to| roads.came(from, held, to));
    }

    /// From a room, with so many missiles, to these rooms, so many times.
    fn roads(tries: &[(u32, u8, &[u32], usize)]) -> Roads {
        let mut roads = Roads::default();
        tries.iter().for_each(|&(from, missiles, came, times)| (0..times).for_each(|_| goes(&mut roads, from, &with(missiles), came.iter().map(|&to| To::Room(to)))));
        roads
    }

    /// Of which no dream tells.
    fn steps(last: &[(u32, Option<To>)]) -> LastSteps {
        last.iter().map(|&step| (step, None)).collect()
    }

    fn far(roads: &Roads, missiles: u8, last: &[(u32, Option<To>)]) -> Far {
        roads.tries_to(&steps(last), &with(missiles))
    }

    #[test]
    fn a_way_is_as_long_as_the_tries_it_costs() {
        let all = roads(&[(0, 1, &[1], 1), (0, 1, &[], 9), (0, 1, &[2], 5), (1, 1, &[3], 1), (2, 1, &[1], 1), (3, 1, &[0], 1)]);
        assert_eq!(far(&all, 1, &[(3, Some(To::Room(0)))]), Far::from_iter([(3, 1), (1, 2), (2, 3), (0, 6)]), "three tries to 2 and two from there, not fifteen to 1");
    }

    #[test]
    fn who_holds_less_came_through_so_she_can_and_who_holds_more_failed_so_she_cant() {
        let door = |tries: &[(u32, u8, &[u32], usize)], missiles| far(&roads(tries), missiles, &[(1, Some(To::Room(0)))])[&0] - 1;
        let shut = [(0, 1, &[][..], 900), (0, 3, &[1], 10), (0, 3, &[], 90), (1, 3, &[0], 1)];
        assert_eq!([door(&shut, 1), door(&shut, 3), door(&shut, 5)], [1000, 19, 19], "a door that takes three");
        let open = [(0, 1, &[1][..], 100), (0, 3, &[], 50), (1, 3, &[0], 1)];
        assert_eq!([door(&open, 1), door(&open, 3)], [2, 2]);
        let hard = [(0, 3, &[][..], 900), (0, 2, &[1], 1), (1, 3, &[0], 1)];
        assert_eq!(door(&hard, 2), 901, "one that came through may have been lucky, as those who hold more tell");
    }

    #[test]
    fn where_nobody_like_her_tried_it_costs_what_it_cost_everybody() {
        let mut roads = Roads::default();
        let sword = Holding::new([((1, 1), 1)]);
        (0..10).for_each(|k| goes(&mut roads, 0, &sword, (k < 2).then_some(To::Room(1))));
        assert_eq!(roads.tries_to(&steps(&[(1, None)]), &with(9))[&0], 1 + 5);
        assert_eq!(roads.tries_to(&steps(&[(1, None)]), &Holding::default())[&0], 1 + 5);
    }

    /// The cheapest of all lower ends, each at its dearest upper end.
    #[test]
    fn a_price_is_that_of_all_between_two_who_compare_with_her() {
        let mut dice = Dice::new(&[5]);
        let mut any = || Holding::new([1, 2, 3].map(|byte| ((byte, 255), [0, 1, 200][dice.below(3) as usize])));
        for round in 0..300 {
            let (mut roads, her) = (Roads::default(), any());
            let tried: Vec<(Holding, u64, u64)> = (0..12).map(|k| (any(), (round * k) % 40 + 1, (round + k) % 3)).collect();
            for (held, tries, came) in &tried {
                (0..*tries).for_each(|k| goes(&mut roads, 0, held, (k < *came).then_some(To::Room(1))));
            }
            let of = |low: &Holding, high: &Holding, sums: [u64; 2]| tried.iter().filter(|(held, ..)| low.is_within(held) && held.is_within(high) && (held.is_within(&her) || her.is_within(held)))
                .fold(sums, |sums, (_, tries, came)| sum(sums, [*tries, *came.min(tries)]));
            let ends = |is: &dyn Fn(&Holding) -> bool| tried.iter().map(|(held, ..)| held).filter(|held| is(held)).chain([&her]).collect::<Vec<_>>();
            let all = tried.iter().fold([0, 0], |sums, (_, tries, came)| sum(sums, [*tries, *came.min(tries)]));
            let price = |low, high| { let [tries, came] = of(low, high, [all[0].div_ceil(all[1].max(1)), 1]); tries.div_ceil(came) };
            let (lows, highs) = (ends(&|held| held.is_within(&her)), ends(&|held| her.is_within(held)));
            let least = lows.iter().map(|low| highs.iter().map(|high| price(low, high)).max().unwrap()).min().unwrap();
            assert_eq!(roads.tries_to(&steps(&[(0, Some(To::Room(1)))]), &her)[&0], least);
        }
    }

    #[test]
    fn what_no_goal_takes_tells_no_passages_apart() {
        let mut roads = Roads::default();
        let clock = |time| Holding::new([(MISSILES, 3), ((8, 255), time)]);
        (1..=9).for_each(|time| goes(&mut roads, 0, &clock(time), (time == 9).then_some(To::Room(1))));
        let last = steps(&[(1, None)]);
        let far = |things: &[(usize, u8)]| Ways::new(&roads, things.iter().copied().collect()).find(&last, &clock(1))[&0];
        assert_eq!([far(&[MISSILES, (8, 255)]), far(&[MISSILES])], [1 + 17, 1 + 9]);
    }

    #[test]
    fn what_counted_once_splits_the_tries_no_more() {
        let mut roads = Roads::default();
        for once in [(8, 4), (9, 255)] {
            (0..100).for_each(|k| goes(&mut roads, 0, &Holding::new([(once, 4)]), (k < 90).then_some(To::Room(1))));
        }
        (0..100).for_each(|_| goes(&mut roads, 0, &Holding::default(), None));
        let far = |things: &[(usize, u8)]| Ways::new(&roads, things.iter().copied().collect()).find(&steps(&[(1, None)]), &Holding::default())[&0];
        assert_eq!([far(&[(8, 255)]), far(&[(8, 4), (9, 255)])], [1 + 2, 1 + 102]);
    }

    #[test]
    fn rows_tell_who_holds_no_more_as_the_holdings_do() {
        let mut dice = Dice::new(&[7]);
        let holdings: Vec<Holding> = (0..60).map(|k| Holding::new((0..40).map(|byte| ((byte, 255), k / 10 + u8::from(dice.chance(0.02)))))).collect();
        let rows = Rows::of(&holdings);
        assert!(rows.rows[0].len() > 1);
        for (one, held) in holdings.iter().enumerate() {
            holdings.iter().enumerate().for_each(|(other, its)| assert_eq!(rows.is_within(one, other), held.is_within(its), "{held:?} {its:?}"));
        }
        let others = (0..60).map(|k| Holding::new((0..40).map(|byte| ((byte + usize::from(k / 30), 255), 2 * (k / 10) + u8::from(dice.chance(0.02))))));
        for held in others.chain(holdings.iter().cloned()) {
            let her = rows.compare(&held);
            assert_eq!(her.is_less, holdings.iter().map(|its| its.is_within(&held)).collect::<Vec<_>>(), "{held:?}");
            assert_eq!(her.is_more, holdings.iter().map(|its| held.is_within(its)).collect::<Vec<_>>(), "{held:?}");
        }
    }

    #[test]
    fn the_last_step_costs_too() {
        let boss = To::Won(9, 1);
        let mut roads = roads(&[(0, 1, &[], 50), (0, 5, &[], 9)]);
        let last = steps(&[(0, Some(boss))]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &with(missiles))[&0]), [118, 68], "nobody won yet, she has tried less often");
        goes(&mut roads, 0, &with(5), [boss]);
        assert_eq!(roads.won_from(boss).collect::<Vec<_>>(), [0]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &with(missiles))[&0]), [110, 35]);
    }

    #[test]
    fn who_holds_what_dreams_came_with_begins_at_what_it_cost_them_and_pays_for_her_own_vain_tries() {
        let mut all = roads(&[(0, 1, &[], 5000)]);
        let price = |roads: &Roads, missiles, dreamt| roads.tries_to(&LastSteps::from([((0, None), dreamt)]), &with(missiles))[&0];
        assert_eq!([price(&all, 5, None), price(&all, 5, Some(70)), price(&all, 5, Some(9000))], [5000, 70, 5000], "dreams make nothing dearer");
        assert_eq!(price(&all, 1, None), 10_000);
        (0..30).for_each(|_| goes(&mut all, 0, &with(5), []));
        assert_eq!([price(&all, 5, Some(70)), price(&all, 9, Some(70))], [100, 70], "more may be enough");
    }
}
