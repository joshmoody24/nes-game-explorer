//! What it takes to get from one room to another, and to win something there: as many tries as it costs her, by what she holds. Whoever holds no more than
//! she does and came through shows that she can; whoever holds no less and failed counts against her.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet, BinaryHeap};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::counts::{least, level, Entry};
use crate::dreams::Win;
use crate::place::Point;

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

    pub fn with(&self, thing: (usize, u8), much: u8) -> Self {
        Holding(self.0.iter().map(|(&thing, &much)| (thing, much)).chain([(thing, much)]).collect())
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
    /// More of this byte's bits than she began with; of an amount (255) each unit is one
    Won(usize, u8),
    /// A step of the number of a fight (fights.rs)
    Step(Entry),
    /// Such a step would have been noted: of all other tries nobody knows whether they made one
    Watched(Entry),
}

/// The tries that would tell of it if they had come to this.
fn told_by<'a>(to: Option<To>, tries: &'a Counts, came: &'a BTreeMap<To, Counts>) -> Option<&'a Counts> {
    if let Some(To::Step(number)) = to { came.get(&To::Watched(number)) } else { Some(tries) }
}

/// Whether its tries to win this tell her how hard it is: who holds enough has won it, unless she holds as much. Who can't get there, as with a full tank, fails for all below.
/// Who doesn't say how much of one of the asked he holds tried before anybody looked for it, and tells nothing.
fn tells(asked: &BTreeSet<Win>, its: &Holding, hers: &Holding, thing: Win, upto: u8) -> bool {
    let enough = if thing.1 == 255 { level(upto) } else { 1 };
    (its.0.contains_key(&thing) || !asked.contains(&thing)) && (its.much(thing) < enough || its.much(thing) <= hers.much(thing))
}

/// Tries by the number of their holding, or how often they came
type Counts = FxHashMap<usize, u64>;

pub type LastSteps = BTreeSet<LastStep>;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct LastStep {
    pub room: u32,
    /// None: to where nobody came
    pub to: Option<To>,
    /// What is won by it, at once or step by step
    pub wins: Option<Win>,
    /// How much of what is won there is enough; an item is one
    pub upto: u8,
    /// What it cost there, if any came
    pub in_dreams: Option<u64>,
    /// How many tries are to come after it
    pub then: u64,
}

impl LastStep {
    pub fn to(room: u32, to: Option<To>) -> Self {
        let wins = if let Some(To::Won(byte, bits)) = to { Some((byte, bits)) } else { None };
        LastStep { room, to, wins, upto: 1, in_dreams: None, then: 0 }
    }

    /// How many units who holds this has still to win there
    pub fn lacks(&self, held: &Holding) -> u8 {
        self.wins.map_or(1, |thing| self.upto.saturating_sub(least(held.much(thing))))
    }

    fn asked(&self) -> Asked {
        (self.room, self.to, self.in_dreams)
    }
}

/// From room to room where dreams came through, each with what it cost them
pub type Passages = BTreeMap<(u32, u32), u64>;

/// How the cheapest way from a room begins, whoever stands there and wherever
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct Step {
    /// None: to where nobody came
    pub to: Option<To>,
    /// To win something: for each unit
    pub tries: u64,
    /// What the way costs from there on, but for what is to be won on it
    pub rest: u64,
    pub last: LastStep,
    /// The tries for each unit that is to be won on the way, after this step
    pub each: u64,
}

impl Step {
    /// None: a way leads to there first, or to where nobody came
    fn wins(&self) -> Option<Win> {
        self.last.wins.filter(|_| self.to == self.last.to)
    }

    /// For who lacks so much of what is to be won on the way
    pub fn price(&self, lacks: u8) -> Price {
        let times = if self.wins().is_some() { lacks } else { 1 };
        Price { first: [self.tries, 1], times: times.into(), rest: self.rest + u64::from(lacks) * self.each }
    }
}

#[cfg(test)]
impl From<u64> for Step {
    fn from(tries: u64) -> Self {
        Step { to: None, tries, rest: 0, last: LastStep::to(0, None), each: 0 }
    }
}

/// The rooms with a way
pub type Far = FxHashMap<u32, Step>;

/// What a way costs who stands on a spot
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Price {
    /// Of the first step: tries, and how many of them came through, or how much they won
    first: [u64; 2],
    /// How often she has to: for each unit she lacks
    times: u64,
    rest: u64,
}

impl Price {
    pub fn tries(&self) -> u64 {
        self.after(0)
    }

    /// Once so many more tries from there were vain
    pub fn after(&self, more: u64) -> u64 {
        let [tries, came] = self.first;
        ((tries + more) * self.times).div_ceil(came) + self.rest
    }

    pub fn left(&self) -> Left {
        (self.times, self.rest)
    }
}

/// How often the first step has to be made, and what is left after it: the same for all in a room who go for the same and lack as much of it
pub type Left = (u64, u64);

#[cfg(test)]
impl From<u64> for Price {
    fn from(tries: u64) -> Self {
        Price { first: [tries, 1], times: 1, rest: 0 }
    }
}

/// Where a try begins
#[derive(Clone, Copy, Debug)]
pub struct Stand {
    pub room: u32,
    /// Her spot in it: place.rs's cell
    pub spot: Point,
    /// The room her line came from, if from any
    pub before: Option<u32>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Exits {
    /// Begun in the room
    tries: Counts,
    came: BTreeMap<To, Counts>,
    /// By the room they had just come from: the tries, and those of them that went back there. They stand at its door, so they say nothing about how others get there.
    returned: BTreeMap<u32, [Counts; 2]>,
}

/// Begun on one spot
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Outcomes {
    tries: Counts,
    came: BTreeMap<To, Counts>,
}

/// What came of tries, by the room where they began and what they held there.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Roads {
    /// What a try is noted by: how much was held of each of these
    pub things: BTreeSet<(usize, u8)>,
    rooms: BTreeMap<u32, Exits>,
    /// By room and cell
    spots: BTreeMap<(u32, Point), Outcomes>,
    holdings: Vec<Holding>,
    numbers: FxHashMap<Holding, usize>,
}

impl Roads {
    /// A try from there ended, and came to all this, the rooms in the order it saw them.
    pub fn ended(&mut self, Stand { room, spot, before }: Stand, held: &Holding, came: &[To]) {
        let back = before.and_then(|before| came.iter().position(|to| *to == To::Room(before)));
        // Who goes back and on from there didn't find the way on from here.
        let came = || came.iter().enumerate().filter(|(k, to)| back.is_none_or(|back| *k <= back || !matches!(to, To::Room(_)))).map(|(_, to)| *to);
        self.tried(room, held);
        came().for_each(|to| self.came(room, held, to));
        let number = self.number(held);
        let count = |counts: &mut Counts| *counts.entry(number).or_default() += 1;
        if let Some(before) = before {
            let [tries, went_back] = self.rooms.entry(room).or_default().returned.entry(before).or_default();
            count(tries);
            back.into_iter().for_each(|_| count(went_back));
        }
        let outcomes = self.spots.entry((room, spot)).or_default();
        count(&mut outcomes.tries);
        came().for_each(|to| count(outcomes.came.entry(to).or_default()));
    }

    pub fn tried(&mut self, from: u32, held: &Holding) {
        let number = self.number(held);
        *self.rooms.entry(from).or_default().tries.entry(number).or_default() += 1;
    }

    /// What a try that was told came to: each once, but of an amount each unit.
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

    /// A way that begins with this step, for who holds this, lacks so much of what is to be won on it, and stands there: beside what the step costs in the room, those
    /// count who tried it from her spot. Vain tries of who held less than she say nothing about her, nor do those who came through with more.
    pub fn price(&self, step: &Step, lacks: u8, (room, spot): (u32, Point), her: &mut Compared) -> Price {
        let outcomes = self.spots.get(&(room, spot));
        let came = outcomes.and_then(|outcomes| outcomes.came.get(&step.to?));
        let tried = outcomes.and_then(|outcomes| told_by(step.to, &outcomes.tries, &outcomes.came));
        let first = tried.into_iter().flatten().fold([step.tries, 1], |[tries, through], (its, all)| {
            let came = came.and_then(|came| came.get(its)).copied().unwrap_or(0);
            let (is_no_more, is_no_less) = her.with(*its, &self.holdings);
            // Who holds enough of what is to be won, and more than she, has won it.
            let is_no_less = is_no_less && step.wins().is_none_or(|thing| tells(&self.things, &self.holdings[*its], her.held, thing, step.last.upto));
            let those_who_came = came.min(*all); // each at least a unit
            [tries + if is_no_more { those_who_came } else { 0 } + if is_no_less { all - those_who_came } else { 0 }, through + if is_no_more { came } else { 0 }]
        });
        Price { first, ..step.price(lacks) }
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
    #[cfg(test)]
    pub fn as_if_asked_for(&self, things: BTreeSet<(usize, u8)>) -> Roads {
        self.noted(things.clone(), |held| Holding::new(things.iter().map(|&thing| (thing, held.much(thing)))))
    }

    /// But for the spots: ways are found from room to room.
    fn noted(&self, things: BTreeSet<(usize, u8)>, held: impl Fn(&Holding) -> Holding) -> Roads {
        let mut roads = Roads { things, ..Roads::default() };
        let numbers: Vec<usize> = self.holdings.iter().map(|its| roads.number(&held(its))).collect();
        let together = |counts: &Counts| counts.iter().fold(Counts::default(), |mut sums, (&its, times)| { *sums.entry(numbers[its]).or_default() += times; sums });
        roads.rooms = self.rooms.iter().map(|(&from, Exits { tries, came, returned })| {
            let returned = returned.iter().map(|(&room, counts)| (room, counts.each_ref().map(together))).collect();
            (from, Exits { tries: together(tries), came: came.iter().map(|(&to, counts)| (to, together(counts))).collect(), returned })
        }).collect();
        roads
    }

    #[cfg(test)]
    pub fn tries_to(&self, last: &LastSteps, held: &Holding) -> FxHashMap<u32, u64> {
        let things: BTreeSet<_> = self.holdings.iter().chain([held]).flat_map(|held| held.0.keys().copied()).collect();
        Ways::new(&self.as_if_asked_for(things.clone()), things, &Passages::new()).find(last, held).iter().map(|(&room, step)| (room, step.price(1).tries())).collect()
    }

    /// The rooms where tries that won this began.
    pub fn won_from(&self, thing: To) -> impl Iterator<Item = u32> + '_ {
        self.rooms.iter().filter(move |(_, exits)| exits.came.contains_key(&thing)).map(|(&room, _)| room)
    }
}

/// Her holding, and what is known of how others compare with it: on thousands of spots she meets the same ones.
pub struct Compared<'a> {
    held: &'a Holding,
    /// By the number of a holding, whether it is no more and whether it is no less
    known: FxHashMap<usize, (bool, bool)>,
}

impl<'a> Compared<'a> {
    pub fn new(held: &'a Holding) -> Self {
        Compared { held, known: FxHashMap::default() }
    }

    fn with(&mut self, number: usize, holdings: &[Holding]) -> (bool, bool) {
        *self.known.entry(number).or_insert_with(|| {
            let its = &holdings[number];
            (self.held.0.iter().all(|(thing, much)| its.0.get(thing).is_some_and(|its| its <= much)), self.held.is_within(its))
        })
    }
}

/// A room's tries laid out so that all these passages out of it are priced at once: thousands who each hold something else ask for all of them.
struct Laid {
    /// Those tried there, by their numbers
    holdings: Vec<usize>,
    /// Of each, which of the others hold no less, and which no more
    above: Vec<Vec<u64>>,
    below: Vec<Vec<u64>>,
    /// Of each, its tries, and what they tell of which passage
    tries: Vec<u64>,
    came: Vec<Vec<(usize, Told)>>,
    in_dreams: Vec<Option<u64>>,
    /// What each passage cost in dreams, or everybody if none tell
    at_first: Vec<u64>,
}

/// Of the tries that tell of the passage how many came through: not those of who had just come from where it leads; and of the others, all and who went back
type Told = [u64; 3];

impl Laid {
    fn of(rows: &Rows, exits: &Exits, passages: &[(Option<To>, Option<u64>)]) -> Self {
        let holdings: Vec<usize> = exits.tries.keys().copied().collect();
        let told = |to: Option<To>, its: usize| {
            let of = |counts: Option<&Counts>| counts.and_then(|counts| counts.get(&its)).copied().unwrap_or(0);
            let returned = if let Some(To::Room(room)) = to { exits.returned.get(&room) } else { None };
            let [from_there, went_back] = [0, 1].map(|k| of(returned.map(|counts| &counts[k])));
            let silent = exits.tries[&its] - of(told_by(to, &exits.tries, &exits.came));
            [of(to.and_then(|to| exits.came.get(&to))) - went_back, from_there + silent, went_back]
        };
        let which = |is_in: &dyn Fn(usize) -> bool| bits(holdings.iter().map(|&its| is_in(its)));
        let laid = Laid {
            above: holdings.iter().map(|&one| which(&|its| rows.is_within(one, its))).collect(),
            below: holdings.iter().map(|&one| which(&|its| rows.is_within(its, one))).collect(),
            tries: holdings.iter().map(|its| exits.tries[its]).collect(),
            came: holdings.iter().map(|its| passages.iter().map(|(to, _)| told(*to, *its)).enumerate().filter(|(_, told)| *told != [0; 3]).collect()).collect(),
            in_dreams: passages.iter().map(|(_, in_dreams)| *in_dreams).collect(),
            at_first: Vec::new(),
            holdings,
        };
        Laid { at_first: laid.at_first(|_| true), ..laid }
    }

    /// tells: whose tries, by the number of their holding.
    fn at_first(&self, tells: impl Fn(usize) -> bool) -> Vec<u64> {
        let (tries, told) = self.sums(&bits(self.holdings.iter().map(|&its| tells(its))));
        self.in_dreams.iter().zip(told).map(|(in_dreams, [came, left_out, went_back])| {
            // Where only those came through who had come from there, no less than all others tried in vain
            in_dreams.unwrap_or_else(|| if came > 0 || went_back == 0 { (tries - left_out).div_ceil(came.max(1)).max(1) } else { tries.div_ceil(went_back).max(tries - left_out) })
        }).collect()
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
            ones(those).map(part).chain([(0, vec![[0; 3]; self.in_dreams.len()])]).collect::<Vec<_>>()
        };
        let (lows, highs) = (parts(&less, &self.above), parts(&more, &self.below));
        at_first.iter().enumerate().map(|(passage, at_first)| {
            let price = |low: &Sums, high: &Sums| {
                let [came, left_out] = [0, 1].map(|k| same.1[passage][k] + low.1[passage][k] + high.1[passage][k]);
                (at_first + same.0 + low.0 + high.0 - left_out).div_ceil(1 + came)
            };
            lows.iter().filter_map(|low| highs.iter().map(|high| price(low, high)).max()).min().expect("her own holding is an end")
        }).collect()
    }

    /// Of all these holdings.
    fn sums(&self, those: &[u64]) -> Sums {
        let (mut tries, mut all) = (0, vec![[0; 3]; self.in_dreams.len()]);
        for its in ones(those) {
            tries += self.tries[its];
            self.came[its].iter().for_each(|(passage, told)| all[*passage].iter_mut().zip(told).for_each(|(all, told)| *all += told));
        }
        (tries, all)
    }
}

/// Tries, and what they tell of each passage
type Sums = (u64, Vec<Told>);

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
    /// By what is held
    steps: FxHashMap<Holding, Steps>,
    far: FxHashMap<(LastSteps, Holding), Arc<Far>>,
}

/// What every step costs who holds the same: thousands of tries tell of it, and it is the same wherever she goes.
struct Steps {
    her: Her,
    /// By the room it leads to, from which room and the tries
    to: FxHashMap<u32, Vec<(u32, u64)>>,
    /// The tries of each last step asked for so far, by what it wins and how much is enough
    last: FxHashMap<(Asked, Option<Win>, u8), u64>,
}

/// A last step, and what it cost in dreams
type Asked = (u32, Option<To>, Option<u64>);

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
        Ways { rooms, roads, rows, things, last: FxHashMap::default(), steps: FxHashMap::default(), far: FxHashMap::default() }
    }

    pub fn find(&mut self, last: &LastSteps, held: &Holding) -> Arc<Far> {
        if last.is_empty() {
            return Arc::default();
        }
        let key = (last.clone(), held.only(&self.things));
        if let Some(far) = self.far.get(&key) {
            return far.clone();
        }
        for step in last {
            self.last.entry(step.asked()).or_insert_with(|| Laid::of(&self.rows, self.roads.rooms.get(&step.room).unwrap_or(&Exits::default()), &[(step.to, step.in_dreams)]));
        }
        let mut steps = self.steps.remove(&key.1).unwrap_or_else(|| self.steps(&key.1));
        self.ask_last(last, &key.1, &mut steps);
        let far = Arc::new(tries_to(last, &key.1, &steps));
        self.steps.insert(key.1.clone(), steps);
        self.far.insert(key, far.clone());
        far
    }

    fn steps(&self, held: &Holding) -> Steps {
        let her = self.rows.compare(held);
        let mut steps: FxHashMap<u32, Vec<(u32, u64)>> = FxHashMap::default();
        for (&from, (to, laid)) in &self.rooms {
            to.iter().zip(laid.prices(&her)).for_each(|(&to, price)| steps.entry(to).or_default().push((from, price)));
        }
        Steps { her, to: steps, last: FxHashMap::default() }
    }

    fn ask_last(&self, last: &LastSteps, held: &Holding, steps: &mut Steps) {
        let to_win = |her: &Her, thing: Win, upto| {
            let tells: Vec<bool> = self.roads.holdings.iter().map(|its| tells(&self.things, its, held, thing, upto)).collect();
            Her { is_less: her.is_less.clone(), is_more: her.is_more.iter().zip(&tells).map(|(is_more, tells)| *is_more && *tells).collect(), tells: Some(tells) }
        };
        let mut winning: BTreeMap<(Win, u8), Her> = BTreeMap::new();
        for step in last {
            let asked = (step.asked(), step.wins, step.upto);
            if !steps.last.contains_key(&asked) {
                let her = step.wins.map_or(&steps.her, |thing| winning.entry((thing, step.upto)).or_insert_with(|| to_win(&steps.her, thing, step.upto)));
                steps.last.insert(asked, self.last[&asked.0].prices(her)[0]);
            }
        }
    }
}

/// For each room with a way, how many tries she is away from one of these last steps being done, and from what comes after it.
fn tries_to(last: &LastSteps, held: &Holding, steps: &Steps) -> Far {
    let last_step = |step: &LastStep| {
        let tries = steps.last[&(step.asked(), step.wins, step.upto)];
        Reverse((u64::from(step.lacks(held)) * tries + step.then, step.room, Step { to: step.to, tries, rest: step.then, last: *step, each: 0 }))
    };
    let mut far = Far::default();
    let mut next: BinaryHeap<Reverse<(u64, u32, Step)>> = last.iter().map(last_step).collect();
    while let Some(Reverse((all, here, step))) = next.pop() {
        if far.contains_key(&here) {
            continue;
        }
        far.insert(here, step);
        let [each, tries_there] = if step.wins().is_some() { [step.tries, 0] } else { [step.each, step.tries] };
        let on = |to, tries| Step { to: Some(To::Room(to)), tries, rest: step.rest + tries_there, each, ..step };
        next.extend(steps.to.get(&here).into_iter().flatten().filter(|(from, _)| !far.contains_key(from)).map(|&(from, tries)| Reverse((all + tries, from, on(here, tries)))));
    }
    far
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
        last.iter().map(|&(room, to)| LastStep::to(room, to)).collect()
    }

    fn far(roads: &Roads, missiles: u8, last: &[(u32, Option<To>)]) -> FxHashMap<u32, u64> {
        roads.tries_to(&steps(last), &with(missiles))
    }

    #[test]
    fn a_way_is_as_long_as_the_tries_it_costs() {
        let all = roads(&[(0, 1, &[1], 1), (0, 1, &[], 9), (0, 1, &[2], 5), (1, 1, &[3], 1), (2, 1, &[1], 1), (3, 1, &[0], 1)]);
        assert_eq!(far(&all, 1, &[(3, Some(To::Room(0)))]), FxHashMap::from_iter([(3, 1), (1, 2), (2, 3), (0, 6)]), "three tries to 2 and two from there, not fifteen to 1");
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
        let far = |things: &[(usize, u8)]| Ways::new(&roads, things.iter().copied().collect(), &Passages::new()).find(&last, &clock(1))[&0].price(1).tries();
        assert_eq!([far(&[MISSILES, (8, 255)]), far(&[MISSILES])], [1 + 17, 1 + 9]);
    }

    #[test]
    fn a_passage_begins_at_what_it_cost_in_dreams_whatever_it_cost_others() {
        let roads = roads(&[(0, 1, &[1], 1), (0, 1, &[], 99), (0, 9, &[], 30), (1, 1, &[2], 1)]);
        let sword = Holding::new([((1, 1), 1)]);
        let things = BTreeSet::from([MISSILES, (1, 1)]);
        let roads = roads.as_if_asked_for(things.clone());
        let far = |held: &Holding, dreamt: &[((u32, u32), u64)]| Ways::new(&roads, things.clone(), &dreamt.iter().copied().collect()).find(&steps(&[(2, None)]), held).get(&0).map(|step| step.price(1).tries());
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
        let price = |held: &Holding, things: &[(usize, u8)]| Ways::new(&roads, things.iter().copied().collect(), &Passages::new()).find(&steps(&[(1, None)]), held)[&0].price(1).tries() - 1;
        let her = |missiles, item_too| Holding::new([(MISSILES, missiles), (item, item_too)]);
        assert_eq!([price(&with(0), &[MISSILES]), price(&her(0, 0), &both)], [5051, 5051]);
        assert_eq!([price(&with(4), &[MISSILES]), price(&her(4, 0), &both), price(&her(4, 1), &both)], [2, 51, 51], "who came through may have had the item: she begins at what it cost everybody");
    }

    #[test]
    fn a_try_from_before_anybody_looked_for_a_thing_tells_nothing_of_it() {
        let kill = (2, 1);
        let mut roads = Roads::default();
        (0..5).for_each(|_| goes(&mut roads, 0, &with(1), [To::Won(2, 1)]));
        (0..95).for_each(|_| goes(&mut roads, 0, &with(1), []));
        let price = |roads: &Roads| Ways::new(roads, BTreeSet::from([MISSILES, kill]), &Passages::new()).find(&steps(&[(0, Some(To::Won(2, 1)))]), &Holding::new([(MISSILES, 1), (kill, 0)]))[&0].price(1).tries();
        assert_eq!(price(&roads), 1);
        (0..4).for_each(|_| goes(&mut roads, 0, &Holding::new([(MISSILES, 1), (kill, 0)]), []));
        assert_eq!(price(&roads), 8, "at first 4 tries for nothing, then as many again");
        goes(&mut roads, 0, &Holding::new([(MISSILES, 1), (kill, 0)]), [To::Won(2, 1); 4]);
        assert_eq!(price(&roads), 2, "at first 5 for 4, then 5 more for 4");
    }

    #[test]
    fn only_tries_that_were_watched_for_a_step_tell_what_it_costs_in_the_room_and_on_the_spot() {
        let number = Entry { byte: 3, mask: 255, kind: crate::counts::Kind::Up };
        let (step, watched) = (To::Step(number), To::Watched(number));
        let her = Holding::new([(MISSILES, 1), ((2, 1), 0)]);
        let mut roads = Roads { things: her.things(), ..Roads::default() };
        let mut price = |times, came: &[To]| {
            (0..times).for_each(|_| roads.ended(Stand { room: 0, spot: [0, 0], before: None }, &her, came));
            let far = Ways::new(&roads, her.things(), &Passages::new()).find(&LastSteps::from([LastStep { wins: Some((2, 1)), upto: 8, ..LastStep::to(0, Some(step)) }]), &her)[&0];
            [far.price(1), roads.price(&far, 1, (0, [0, 0]), &mut Compared::new(&her))].map(|price| price.tries())
        };
        assert_eq!(price(5000, &[]), [1, 1]);
        assert_eq!(price(5000, &[To::Won(2, 1)]), [1, 1], "the whole fight, nobody knows in how many steps");
        assert_eq!(price(10, &[watched]), [20, 30], "at first 10 for nothing, then as many again, and again on the spot");
        assert_eq!(price(10, &[watched, step]), [2, 2]);
    }

    #[test]
    fn who_was_not_asked_about_a_thing_is_not_taken_to_have_none_of_it() {
        let (last, sword) = (steps(&[(1, None)]), ((1, 1), 1));
        let mut roads = Roads::default();
        (0..100).for_each(|_| goes(&mut roads, 0, &Holding::new([sword]), [To::Room(1)])); // with ten missiles, but nobody looked
        (0..5000).for_each(|_| goes(&mut roads, 0, &Holding::new([sword, (MISSILES, 0)]), []));
        let price = |roads: &Roads, things: &[(usize, u8)], missiles| Ways::new(roads, things.iter().copied().collect(), &Passages::new()).find(&last, &Holding::new([sword, (MISSILES, missiles)]))[&0].price(1).tries() - 1;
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
        let win = To::Won(9, 1);
        let alive = |missiles| Holding::new([(MISSILES, missiles), ((9, 1), 0)]);
        let mut roads = Roads::default();
        [(1, 50), (5, 9)].into_iter().for_each(|(missiles, times)| (0..times).for_each(|_| goes(&mut roads, 0, &alive(missiles), [])));
        let last = steps(&[(0, Some(win))]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &alive(missiles))[&0]), [118, 68], "nobody won yet, she has tried less often");
        goes(&mut roads, 0, &alive(5), [win]);
        assert_eq!(roads.won_from(win).collect::<Vec<_>>(), [0]);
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
        (0..10_000).for_each(|_| goes(&mut roads, 0, &with(8), []));
        let last = steps(&[(0, Some(To::Won(7, 255)))]);
        let mut ways = Ways::new(&roads, BTreeSet::from([MISSILES]), &Passages::new());
        assert_eq!([1, 4, 8].map(|missiles| ways.find(&last, &with(missiles))[&0].price(1).tries()), [1, 3, 169], "the same ways, asked by one after another");
        assert_eq!(ways.find(&last, &Holding::default())[&0].price(1).tries(), 1, "nobody tried with so few: it is worth a try");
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
        let price = |roads: &Roads, missiles, dreamt| roads.tries_to(&LastSteps::from([LastStep { in_dreams: dreamt, ..LastStep::to(0, None) }]), &with(missiles))[&0];
        assert_eq!([price(&all, 5, None), price(&all, 5, Some(70)), price(&all, 5, Some(9000))], [5000, 70, 9000]);
        assert_eq!([price(&all, 1, None), price(&all, 1, Some(70))], [10_000, 5070]);
        (0..30).for_each(|_| goes(&mut all, 0, &with(5), []));
        assert_eq!([price(&all, 5, Some(70)), price(&all, 9, Some(70))], [100, 70], "more may be enough");
    }

    /// So many tries by who came there from this room.
    fn end(roads: &mut Roads, spot: i64, before: u32, came: &[To], times: usize) {
        (0..times).for_each(|_| roads.ended(Stand { room: 0, spot: [spot, 0], before: Some(before) }, &with(1), came));
    }

    #[test]
    fn who_has_just_come_out_of_a_room_says_nothing_about_the_way_there() {
        let mut roads = Roads::default();
        end(&mut roads, 0, 2, &[], 98);
        end(&mut roads, 0, 2, &[To::Room(1)], 2);
        let honest = far(&roads, 1, &[(1, None)]);
        end(&mut roads, 1, 1, &[To::Room(1), To::Room(3)], 40);
        end(&mut roads, 1, 1, &[], 40);
        assert_eq!(far(&roads, 1, &[(1, None)]), honest);
        assert_eq!(far(&roads, 1, &[(3, None)]).len(), 1, "who goes back and on from there didn't find the way on");
        end(&mut roads, 1, 1, &[To::Room(3), To::Room(1)], 1);
        assert_eq!(far(&roads, 1, &[(3, None)]).len(), 2);
    }

    #[test]
    fn where_only_those_came_who_had_been_there_the_price_is_theirs_until_as_many_others_fail() {
        let mut roads = Roads::default();
        end(&mut roads, 1, 1, &[To::Room(1)], 2);
        end(&mut roads, 1, 1, &[], 18);
        let price = |roads: &Roads| far(roads, 1, &[(1, None)])[&0] - 1;
        assert_eq!(price(&roads), 10);
        end(&mut roads, 1, 2, &[], 100);
        assert_eq!(price(&roads), 200, "at first as many as failed, and those again");
    }

    #[test]
    fn a_spot_grows_dearer_by_its_vain_tries_and_cheaper_by_who_came_through() {
        let mut roads = Roads::default();
        let step = Step { to: Some(To::Room(1)), rest: 5, ..10.into() };
        end(&mut roads, 0, 2, &[], 20);
        end(&mut roads, 1, 2, &[To::Room(1)], 4);
        let price = |spot| roads.price(&step, 1, (0, [spot, 0]), &mut Compared::new(&with(1)));
        assert_eq!([0, 1, 2].map(|spot| price(spot).tries()), [30 + 5, 3 + 5, 10 + 5]);
        assert_eq!(price(1).after(6), 4 + 5);
    }

    #[test]
    fn at_a_spot_too_only_those_count_who_compare_with_her() {
        let price = |to, tries: &[(Holding, &[To])], her: &Holding| {
            let mut roads = Roads::default();
            tries.iter().for_each(|(held, came)| roads.ended(Stand { room: 0, spot: [0, 0], before: None }, held, came));
            roads.price(&Step { to: Some(to), last: LastStep { upto: 63, ..LastStep::to(0, Some(to)) }, ..9.into() }, 1, (0, [0, 0]), &mut Compared::new(her)).first
        };
        let door = |missiles, came: bool| price(To::Room(1), &[(with(missiles), if came { &[To::Room(1)] } else { &[] })], &with(5));
        assert_eq!([door(4, false), door(5, false), door(6, false)], [[9, 1], [10, 1], [10, 1]], "who held less and failed says nothing");
        assert_eq!([door(4, true), door(5, true), door(6, true)], [[10, 2], [10, 2], [9, 1]], "nor who came through with more");
        assert_eq!(price(To::Room(1), &[(Holding::default(), &[To::Room(1)])], &with(5)), [9, 1], "of who doesn't say nobody knows that she held no more");
        let refill = To::Won(MISSILES.0, MISSILES.1);
        assert_eq!([5, 6].map(|missiles| price(refill, &[(with(missiles), &[])], &with(5))), [[10, 1], [9, 1]], "who is as full as is to be has won");
        assert_eq!(price(refill, &[(with(5), &[refill; 3]), (with(5), &[])], &with(5)), [11, 4], "two tries, three won in one of them");
    }

    /// A try in two wins two, next door; and from there the way on costs 7.
    #[test]
    fn filling_up_costs_the_tries_for_each_that_is_lacking() {
        let refill = To::Won(MISSILES.0, MISSILES.1);
        let mut roads = roads(&[(0, 1, &[1], 1)]);
        (0..100).for_each(|k| goes(&mut roads, 1, &with(1), vec![refill; if k % 2 == 0 { 8 } else { 0 }]));
        let mut price = |each, lacks, room| {
            (0..each).for_each(|_| goes(&mut roads, 1, &with(1), []));
            let far = Ways::new(&roads, BTreeSet::from([MISSILES]), &Passages::new()).find(&LastSteps::from([LastStep { upto: 9, then: 7, ..LastStep::to(1, Some(refill)) }]), &with(1));
            roads.price(&far[&room], lacks, (room, [0, 0]), &mut Compared::new(&with(1))).tries()
        };
        assert_eq!([1, 2, 8].map(|lacks| price(0, lacks, 1)), [1, 2, 8].map(|lacks| lacks as u64 + 7), "four a try");
        assert_eq!([1, 2, 8].map(|lacks| price(if lacks == 1 { 1500 } else { 0 }, lacks, 1)), [1, 2, 8].map(|lacks| 4 * lacks as u64 + 7), "1600 tries for 400");
        assert_eq!([1, 2, 8].map(|lacks| price(0, lacks, 0)), [1, 2, 8].map(|lacks| 1 + 4 * lacks as u64 + 7), "and the way there");
    }

    #[test]
    fn a_few_dear_steps_are_nearer_than_many_cheap_ones() {
        let refill = To::Won(MISSILES.0, MISSILES.1);
        let mut roads = roads(&[(0, 1, &[1, 2], 1)]);
        (0..100).for_each(|k| goes(&mut roads, 1, &with(1), (k % 4 == 0).then_some(refill)));
        (0..100).for_each(|k| goes(&mut roads, 2, &with(1), (k % 20 == 0).then_some(refill)));
        let lasts = [(1, 9), (2, 2)].map(|(room, upto)| LastStep { upto, ..LastStep::to(room, Some(refill)) });
        let far = Ways::new(&roads, BTreeSet::from([MISSILES]), &Passages::new()).find(&LastSteps::from(lasts), &with(1));
        assert_eq!(far[&0].last.room, 2);
    }

    #[test]
    fn who_is_full_and_still_not_there_makes_it_dear_for_all_who_are_to_be_fuller() {
        let refill = To::Won(MISSILES.0, MISSILES.1);
        let mut roads = Roads::default();
        (0..50).for_each(|_| goes(&mut roads, 0, &with(1), [refill]));
        (0..10_000).for_each(|_| goes(&mut roads, 0, &with(4), []));
        let price = |upto| roads.tries_to(&LastSteps::from([LastStep { upto, ..LastStep::to(0, Some(refill)) }]), &with(1))[&0];
        assert_eq!([8, 15].map(price), [1; 2], "of the fourth level she is by then, as he is");
        assert!(price(16) > 200);
    }
}
