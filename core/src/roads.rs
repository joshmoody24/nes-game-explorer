//! What it takes to get from one room to another, and to win something there: as many tries as it costs her, by what she holds. Whoever holds no more than
//! she does and came through shows that she can; whoever holds no less and failed counts against her.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

/// How much a save holds of each of some things, by byte and bits; 0 is said too, and what isn't said nobody knows. Of two holdings neither may be the greater
/// (is_within); their order is for maps alone.
#[derive(Clone, Debug, Default, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub struct Holding(BTreeMap<(usize, u8), u8>);

impl Holding {
    pub fn new(held: impl IntoIterator<Item = ((usize, u8), u8)>) -> Self {
        Holding(held.into_iter().collect())
    }

    /// What it tells of
    pub fn things(&self) -> BTreeSet<(usize, u8)> {
        self.0.keys().copied().collect()
    }

    /// And of all else none, as far as is known.
    pub fn has(&self) -> impl Iterator<Item = ((usize, u8), u8)> + '_ {
        self.0.iter().filter(|(_, much)| **much > 0).map(|(&thing, &much)| (thing, much))
    }

    pub fn only(&self, things: &BTreeSet<(usize, u8)>) -> Self {
        Holding(self.0.iter().filter(|(thing, _)| things.contains(thing)).map(|(&thing, &much)| (thing, much)).collect())
    }

    pub fn much(&self, thing: (usize, u8)) -> u8 {
        self.0.get(&thing).copied().unwrap_or(0)
    }

    pub fn is_within(&self, other: &Holding) -> bool {
        self.has().all(|(thing, much)| other.much(thing) >= much)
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

fn won(to: Option<To>) -> Option<(usize, u8)> {
    if let Some(To::Won(byte, bits)) = to { Some((byte, bits)) } else { None }
}

/// Tries by the number of their holding
type Counts = FxHashMap<usize, u64>;

/// From a room to what is won there, or to where nobody came (None)
pub type LastSteps = BTreeMap<(u32, Option<To>), LastStep>;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash)]
pub struct LastStep {
    /// What it cost there, if any came
    pub in_dreams: Option<u64>,
    /// How many tries are to come after it
    pub then: u64,
}

/// From room to room where dreams came through, each with what it cost them
pub type Passages = BTreeMap<(u32, u32), u64>;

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
    /// What a try is noted by: how much was held of each of these
    #[serde(default)]
    pub things: BTreeSet<(usize, u8)>,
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

    /// How many different holdings were tried: they are never forgotten.
    pub fn holdings(&self) -> usize {
        self.holdings.len()
    }

    /// The same tries by these things alone; of who wasn't asked about one of them, it isn't said.
    fn only(&self, things: &BTreeSet<(usize, u8)>) -> Roads {
        self.noted(things.clone(), |held| held.only(things))
    }

    /// The same tries by these things, of which who doesn't say is taken to have held none.
    pub fn as_if_asked_for(&self, things: BTreeSet<(usize, u8)>) -> Roads {
        self.noted(things.clone(), |held| Holding::new(things.iter().map(|&thing| (thing, held.much(thing)))))
    }

    fn noted(&self, things: BTreeSet<(usize, u8)>, held: impl Fn(&Holding) -> Holding) -> Roads {
        let mut roads = Roads { things, ..Roads::default() };
        let numbers: Vec<usize> = self.holdings.iter().map(|its| roads.number(&held(its))).collect();
        let together = |counts: &Counts| counts.iter().fold(Counts::default(), |mut sums, (&its, times)| { *sums.entry(numbers[its]).or_default() += times; sums });
        roads.rooms = self.rooms.iter().map(|(&from, exits)| {
            (from, Exits { tries: together(&exits.tries), came: exits.came.iter().map(|(&to, counts)| (to, together(counts))).collect() })
        }).collect();
        roads
    }

    #[cfg(test)]
    pub fn tries_to(&self, last: &LastSteps, held: &Holding) -> Far {
        let things: BTreeSet<_> = self.holdings.iter().chain([held]).flat_map(|held| held.0.keys().copied()).collect();
        Ways::new(&self.as_if_asked_for(things.clone()), things, &Passages::new()).find(last, held).as_ref().clone()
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
    in_dreams: Vec<Option<u64>>,
    /// What each passage cost in dreams, or everybody if none tell
    at_first: Vec<u64>,
}

impl Laid {
    fn of(rows: &Rows, exits: &Exits, passages: &[(Option<To>, Option<u64>)]) -> Self {
        let holdings: Vec<usize> = exits.tries.keys().copied().collect();
        let came = |to: &Option<To>| to.and_then(|to| exits.came.get(&to));
        let which = |is_in: &dyn Fn(usize) -> bool| bits(holdings.iter().map(|&its| is_in(its)));
        let laid = Laid {
            above: holdings.iter().map(|&one| which(&|its| rows.is_within(one, its))).collect(),
            below: holdings.iter().map(|&one| which(&|its| rows.is_within(its, one))).collect(),
            tries: holdings.iter().map(|its| exits.tries[its]).collect(),
            came: holdings.iter().map(|its| passages.iter().enumerate().filter_map(|(passage, (to, _))| Some((passage, *came(to)?.get(its)?))).collect()).collect(),
            in_dreams: passages.iter().map(|(_, in_dreams)| *in_dreams).collect(),
            at_first: Vec::new(),
            holdings,
        };
        Laid { at_first: laid.at_first(|_| true), ..laid }
    }

    /// tells: whose tries, by the number of their holding.
    fn at_first(&self, tells: impl Fn(usize) -> bool) -> Vec<u64> {
        let (tries, came) = self.sums(&bits(self.holdings.iter().map(|&its| tells(its))));
        self.in_dreams.iter().zip(came).map(|(in_dreams, came)| in_dreams.unwrap_or(tries.max(1).div_ceil(came.max(1)))).collect()
    }

    /// The tries that each passage costs her.
    /// The rate at which she gets through can only rise with what she holds. So, among tries of between so much and so much, hers in the midst: the most any
    /// lower end shows, each by the upper end that shows the least. Before any try one passage counts, at what it cost at first: vain tries of those who hold
    /// less of something say nothing about her.
    fn prices(&self, her: &Her) -> Vec<u64> {
        let which = |is_in: &dyn Fn(usize) -> bool| bits(self.holdings.iter().map(|&its| is_in(its)));
        let at_first = if let Some(tells) = &her.tells { &self.at_first(|its| tells[its]) } else { &self.at_first };
        let (less, more) = (which(&|its| her.is_less[its] && !her.is_more[its]), which(&|its| her.is_more[its] && !her.is_less[its]));
        let same = self.sums(&which(&|its| her.is_less[its] && her.is_more[its]));
        // Whoever compares and holds no less than the one end and no more than the other: some who hold less than she and some who hold more.
        let parts = |those: &[u64], within: &[Vec<u64>]| {
            let part = |end: usize| self.sums(&those.iter().zip(&within[end]).map(|(those, within)| those & within).collect::<Vec<_>>());
            ones(those).map(part).chain([(0, vec![0; self.in_dreams.len()])]).collect::<Vec<_>>()
        };
        let (lows, highs) = (parts(&less, &self.above), parts(&more, &self.below));
        at_first.iter().enumerate().map(|(passage, at_first)| {
            let price = |low: &Sums, high: &Sums| (at_first + same.0 + low.0 + high.0).div_ceil(1 + same.1[passage] + low.1[passage] + high.1[passage]);
            lows.iter().filter_map(|low| highs.iter().map(|high| price(low, high)).max()).min().expect("her own holding is an end")
        }).collect()
    }

    /// Of all these holdings.
    fn sums(&self, those: &[u64]) -> Sums {
        let (mut tries, mut came) = (0, vec![0; self.in_dreams.len()]);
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
    /// Whether it says how much of each thing
    is_known: Vec<bool>,
}

impl Rows {
    fn of(holdings: &[Holding], things: &BTreeSet<(usize, u8)>) -> Self {
        let amounts: BTreeSet<_> = holdings.iter().flat_map(Holding::has).collect();
        let bits: Bits = amounts.into_iter().zip(0..).collect();
        Rows {
            rows: holdings.iter().map(|held| up_to(&bits, held)).collect(),
            is_known: holdings.iter().map(|held| things.iter().all(|thing| held.0.contains_key(thing))).collect(),
            bits,
        }
    }

    fn is_within(&self, one: usize, other: usize) -> bool {
        one == other || self.is_known[one] && is_within(&self.rows[one], &self.rows[other])
    }

    /// Which are no more and which no less than this. Of what isn't said, only that it is no less than none.
    fn compare(&self, held: &Holding) -> Her {
        let hers = up_to(&self.bits, held);
        let next = |(thing, much): ((usize, u8), u8)| self.bits.range((thing, much)..=(thing, u8::MAX)).next().map(|(_, bit)| *bit);
        let more: Option<Vec<usize>> = held.has().map(next).collect(); // None: nobody holds as much
        let more = more.map(|bits| row(&self.bits, bits));
        Her {
            is_less: self.rows.iter().zip(&self.is_known).map(|(its, is_known)| *is_known && is_within(its, &hers)).collect(),
            is_more: self.rows.iter().map(|its| more.as_ref().is_some_and(|more| is_within(more, its))).collect(),
            tells: None,
        }
    }
}

type Bits = BTreeMap<((usize, u8), u8), usize>;

fn up_to(bits: &Bits, held: &Holding) -> Vec<u64> {
    row(bits, held.has().flat_map(|(thing, much)| bits.range((thing, 0)..=(thing, much))).map(|(_, bit)| *bit))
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
    /// Whose tries tell what it costs at first; None: everybody's
    tells: Option<Vec<bool>>,
}

/// Ways over the same roads, each found once.
pub struct Ways {
    things: BTreeSet<(usize, u8)>,
    roads: Roads,
    rows: Rows,
    /// The rooms that each leads to, in play or in dreams, and its passages there
    rooms: BTreeMap<u32, (Vec<u32>, Laid)>,
    last: FxHashMap<Asked, Laid>,
    far: FxHashMap<(LastSteps, Holding), Arc<Far>>,
}

/// A last step, and what it cost in dreams
type Asked = ((u32, Option<To>), Option<u64>);

impl Ways {
    /// Told apart by what is held of these things alone.
    pub fn new(roads: &Roads, things: BTreeSet<(usize, u8)>, dreamt: &Passages) -> Self {
        let roads = roads.only(&things);
        let rows = Rows::of(&roads.holdings, &things);
        let rooms = roads.rooms.iter().map(|(&room, exits)| {
            let played = exits.came.keys().filter_map(|to| if let To::Room(to) = to { Some((*to, None)) } else { None });
            let to: BTreeMap<u32, Option<u64>> = played.chain(dreamt.range((room, 0)..=(room, u32::MAX)).map(|(&(_, to), &price)| (to, Some(price)))).collect();
            let laid = Laid::of(&rows, exits, &to.iter().map(|(&room, &in_dreams)| (Some(To::Room(room)), in_dreams)).collect::<Vec<_>>());
            (room, (to.into_keys().collect(), laid))
        }).collect();
        Ways { rooms, roads, rows, things, last: FxHashMap::default(), far: FxHashMap::default() }
    }

    pub fn find(&mut self, last: &LastSteps, held: &Holding) -> Arc<Far> {
        if last.is_empty() {
            return Arc::default();
        }
        let key = (last.clone(), held.only(&self.things));
        if let Some(far) = self.far.get(&key) {
            return far.clone();
        }
        for ((room, to), LastStep { in_dreams, .. }) in last {
            self.last.entry(((*room, *to), *in_dreams)).or_insert_with(|| Laid::of(&self.rows, self.roads.rooms.get(room).unwrap_or(&Exits::default()), &[(*to, *in_dreams)]));
        }
        let far = Arc::new(self.tries_to(last, &key.1));
        self.far.insert(key, far.clone());
        far
    }

    /// For each room with a way, how many tries she is away from one of these last steps being done, and from what comes after it.
    fn tries_to(&self, last: &LastSteps, held: &Holding) -> Far {
        let her = self.rows.compare(held);
        let mut before: FxHashMap<u32, Vec<(u32, u64)>> = FxHashMap::default();
        for (&from, (to, laid)) in &self.rooms {
            to.iter().zip(laid.prices(&her)).for_each(|(&to, price)| before.entry(to).or_default().push((from, price)));
        }
        // Who holds more of it than she has won it or is fuller: what they won or didn't says nothing about her. Who doesn't say may be one of them, and
        // counts only in what it cost at first.
        let to_win = |thing: (usize, u8)| {
            let tells = self.roads.holdings.iter().map(|its| its.much(thing) <= held.much(thing)).collect::<Vec<_>>();
            let is_more = (0..).zip(&her.is_more).map(|(its, is_more)| *is_more && tells[its] && self.roads.holdings[its].0.contains_key(&thing)).collect();
            Her { is_less: her.is_less.clone(), is_more, tells: Some(tells) }
        };
        let to_win: BTreeMap<(usize, u8), Her> = last.keys().filter_map(|&(_, to)| won(to)).map(|thing| (thing, to_win(thing))).collect();
        let last_price = |(&(room, to), step): (&(u32, Option<To>), &LastStep)| (self.last[&((room, to), step.in_dreams)].prices(won(to).map_or(&her, |thing| &to_win[&thing]))[0] + step.then, room);
        let mut far = Far::default();
        let mut next: BTreeSet<(u64, u32)> = last.iter().map(last_price).collect();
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
        last.iter().map(|&step| (step, LastStep::default())).collect()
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
    fn where_nobody_like_her_tried_and_no_dream_tells_it_costs_what_it_cost_everybody() {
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
        let far = |things: &[(usize, u8)]| Ways::new(&roads, things.iter().copied().collect(), &Passages::new()).find(&last, &clock(1))[&0];
        assert_eq!([far(&[MISSILES, (8, 255)]), far(&[MISSILES])], [1 + 17, 1 + 9]);
    }

    #[test]
    fn a_passage_begins_at_what_it_cost_in_dreams_whatever_it_cost_others() {
        let roads = roads(&[(0, 1, &[1], 1), (0, 1, &[], 99), (0, 9, &[], 30), (1, 1, &[2], 1)]);
        let sword = Holding::new([((1, 1), 1)]);
        let things = BTreeSet::from([MISSILES, (1, 1)]);
        let roads = roads.as_if_asked_for(things.clone());
        let far = |held: &Holding, dreamt: &[((u32, u32), u64)]| Ways::new(&roads, things.clone(), &dreamt.iter().copied().collect()).find(&steps(&[(2, None)]), held).get(&0).copied();
        assert_eq!([far(&sword, &[]), far(&sword, &[((0, 1), 3)]), far(&sword, &[((0, 1), 300)])], [Some(130 + 1 + 1), Some(3 + 1 + 1), Some(300 + 1 + 1)]);
        assert_eq!(far(&with(9), &[((0, 1), 300)]), Some(215 + 1 + 1), "with the vain tries of those who held as much, and one who held less and came");
        assert_eq!([far(&sword, &[((0, 2), 5)]), far(&with(9), &[((0, 2), 5)])], [Some(5 + 1), Some(35 + 1)], "nobody played that passage yet");
    }

    #[test]
    fn a_thing_asked_about_later_erases_nothing_that_is_known_of_the_others() {
        let (item, both) = ((1, 1), [MISSILES, (1, 1)]);
        let mut roads = Roads::default();
        (0..5000).for_each(|_| goes(&mut roads, 0, &with(0), []));
        (0..100).for_each(|_| goes(&mut roads, 0, &with(4), [To::Room(1)]));
        let price = |held: &Holding, things: &[(usize, u8)]| Ways::new(&roads, things.iter().copied().collect(), &Passages::new()).find(&steps(&[(1, None)]), held)[&0] - 1;
        let her = |missiles, item_too| Holding::new([(MISSILES, missiles), (item, item_too)]);
        assert_eq!([price(&with(0), &[MISSILES]), price(&her(0, 0), &both)], [5051, 5051]);
        assert_eq!([price(&with(4), &[MISSILES]), price(&her(4, 0), &both), price(&her(4, 1), &both)], [2, 51, 51], "who came through may have had the item: she begins at what it cost everybody");
    }

    #[test]
    fn who_does_not_say_if_he_had_won_it_counts_only_in_what_it_cost_at_first() {
        let kill = (2, 1);
        let mut roads = Roads::default();
        (0..5).for_each(|_| goes(&mut roads, 0, &with(1), [To::Won(2, 1)]));
        (0..95).for_each(|_| goes(&mut roads, 0, &with(1), []));
        let price = |roads: &Roads| Ways::new(roads, BTreeSet::from([MISSILES, kill]), &Passages::new()).find(&steps(&[(0, Some(To::Won(2, 1)))]), &Holding::new([(MISSILES, 1), (kill, 0)]))[&0];
        assert_eq!(price(&roads), 20);
        (0..4).for_each(|_| goes(&mut roads, 0, &Holding::new([(MISSILES, 1), (kill, 0)]), [To::Won(2, 1)]));
        assert_eq!(price(&roads), 4, "at first 104 for 9, then 4 more for 4");
    }

    #[test]
    fn who_was_not_asked_about_a_thing_is_not_taken_to_have_none_of_it() {
        let (last, sword) = (steps(&[(1, None)]), ((1, 1), 1));
        let mut roads = Roads::default();
        (0..100).for_each(|_| goes(&mut roads, 0, &Holding::new([sword]), [To::Room(1)])); // with ten missiles, but nobody looked
        (0..5000).for_each(|_| goes(&mut roads, 0, &Holding::new([sword, (MISSILES, 0)]), []));
        let price = |roads: &Roads, things: &[(usize, u8)], missiles| Ways::new(roads, things.iter().copied().collect(), &Passages::new()).find(&last, &Holding::new([sword, (MISSILES, missiles)]))[&0] - 1;
        assert_eq!([price(&roads, &[MISSILES], 0), price(&roads, &[MISSILES], 9)], [51 + 5000, 51], "they are but among everybody, where a price begins");
        assert_eq!(price(&roads, &[(1, 1)], 0), 51, "where missiles don't matter they tell as much as any");
        let taken_for_none = roads.as_if_asked_for(BTreeSet::from([MISSILES, (1, 1)]));
        assert_eq!([price(&taken_for_none, &[MISSILES], 0), price(&taken_for_none, &[MISSILES, (1, 1)], 9)], [51, 51]);
    }

    #[test]
    fn rows_tell_who_holds_no_more_as_the_holdings_do() {
        let mut dice = Dice::new(&[7]);
        let holdings: Vec<Holding> = (0..60).map(|k| Holding::new((0..40).map(|byte| ((byte, 255), k / 10 + u8::from(dice.chance(0.02)))))).collect();
        let rows = Rows::of(&holdings, &BTreeSet::new());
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
        let alive = |missiles| Holding::new([(MISSILES, missiles), ((9, 1), 0)]);
        let mut roads = Roads::default();
        [(1, 50), (5, 9)].into_iter().for_each(|(missiles, times)| (0..times).for_each(|_| goes(&mut roads, 0, &alive(missiles), [])));
        let last = steps(&[(0, Some(boss))]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &alive(missiles))[&0]), [118, 68], "nobody won yet, she has tried less often");
        goes(&mut roads, 0, &alive(5), [boss]);
        assert_eq!(roads.won_from(boss).collect::<Vec<_>>(), [0]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &alive(missiles))[&0]), [110, 35]);
    }

    #[test]
    fn who_has_won_it_already_makes_it_no_dearer_to_win() {
        let (his, hers) = ((1, 1), (2, 1));
        let kills = |those: &[(usize, u8)]| Holding::new(those.iter().map(|&kill| (kill, 1)));
        let mut roads = Roads::default();
        (0..5).for_each(|_| goes(&mut roads, 0, &kills(&[his]), [To::Won(2, 1)]));
        (0..10_000).for_each(|_| goes(&mut roads, 0, &kills(&[his, hers]), []));
        let price = |roads: &Roads, held: &Holding| roads.tries_to(&steps(&[(0, Some(To::Won(2, 1)))]), held)[&0];
        assert_eq!([price(&roads, &kills(&[his])), price(&roads, &kills(&[]))], [1, 1]);
        (0..60).for_each(|_| goes(&mut roads, 0, &kills(&[his]), []));
        assert_eq!(price(&roads, &kills(&[his])), 13, "at first 65 tries for 5, then as many again for 5 and one");
        assert_eq!(roads.tries_to(&steps(&[(0, None)]), &kills(&[his]))[&0], 2 * 10_065, "what isn't won costs what it cost everybody");
    }

    #[test]
    fn who_is_fuller_than_she_makes_it_no_dearer_to_fill_up() {
        let mut roads = Roads::default();
        (0..50).for_each(|_| goes(&mut roads, 0, &with(1), [To::Won(7, 255)]));
        (0..90).for_each(|k| goes(&mut roads, 0, &with(4), (k < 10).then_some(To::Won(7, 255))));
        (0..10_000).for_each(|_| goes(&mut roads, 0, &with(9), []));
        let last = steps(&[(0, Some(To::Won(7, 255)))]);
        let mut ways = Ways::new(&roads, BTreeSet::from([MISSILES]), &Passages::new());
        assert_eq!([1, 4, 9].map(|missiles| ways.find(&last, &with(missiles))[&0]), [1, 3, 169], "the same ways, asked by one after another");
        assert_eq!(ways.find(&last, &Holding::default())[&0], 1, "nobody tried with so few: it is worth a try");
    }

    #[test]
    fn that_who_is_fuller_was_filled_up_makes_it_no_cheaper_for_her() {
        let mut roads = Roads::default();
        (0..10).for_each(|_| goes(&mut roads, 0, &with(1), []));
        (0..10).for_each(|_| goes(&mut roads, 0, &with(4), [To::Won(7, 255)]));
        let last = steps(&[(0, Some(To::Won(7, 255)))]);
        assert_eq!([1, 4].map(|missiles| roads.tries_to(&last, &with(missiles))[&0]), [20, 2], "at first 10 tries for nothing, then as many again");
    }

    #[test]
    fn the_last_step_begins_at_what_it_cost_in_dreams_and_her_own_vain_tries_make_it_dearer() {
        let mut all = roads(&[(0, 1, &[], 5000)]);
        let price = |roads: &Roads, missiles, dreamt| roads.tries_to(&LastSteps::from([((0, None), LastStep { in_dreams: dreamt, then: 0 })]), &with(missiles))[&0];
        assert_eq!([price(&all, 5, None), price(&all, 5, Some(70)), price(&all, 5, Some(9000))], [5000, 70, 9000]);
        assert_eq!([price(&all, 1, None), price(&all, 1, Some(70))], [10_000, 5070]);
        (0..30).for_each(|_| goes(&mut all, 0, &with(5), []));
        assert_eq!([price(&all, 5, Some(70)), price(&all, 9, Some(70))], [100, 70], "more may be enough");
    }
}
