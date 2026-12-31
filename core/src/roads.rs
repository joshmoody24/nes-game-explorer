//! What it takes to get from one room to another, and to win something there: as many tries as it costs her, by what she holds. Whoever holds no more than
//! she does and came through shows that she can; whoever holds no less and failed counts against her.
#![forbid(unsafe_code)]
use std::cell::OnceCell;
use std::cmp::{Ordering, Reverse};
use std::collections::{BTreeMap, BTreeSet, BinaryHeap};
use std::hash::{Hash, Hasher};
use std::sync::Arc;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize, Serializer};

use crate::counts::{least, level, Entry};
use crate::dreams::Win;
use crate::packed::in_order;
use crate::shared::Shared;

/// How much a save holds of each of some things, by byte and bits; 0 is said too, and what isn't said nobody knows. Of two holdings neither may be the greater
/// (is_within); their order is for maps alone. A run has hundreds of thousands: each is a byte a thing, and in a file a map.
#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
#[serde(from = "BTreeMap<Win, u8>")]
pub struct Holding {
    /// In order
    things: Arc<[Win]>,
    /// Of each
    much: Arc<[u8]>,
}

/// Nearly all holdings tell of the same things.
static THINGS: Shared<Win> = Shared::new();

impl Holding {
    pub fn new(held: impl IntoIterator<Item = (Win, u8)>) -> Self {
        BTreeMap::from_iter(held).into()
    }

    /// What it says
    fn told(&self) -> impl ExactSizeIterator<Item = (Win, u8)> + '_ {
        self.things.iter().copied().zip(self.much.iter().copied())
    }

    /// What it tells of
    pub fn things(&self) -> BTreeSet<Win> {
        self.things.iter().copied().collect()
    }

    /// And of all else none, as far as is known.
    pub fn has(&self) -> impl Iterator<Item = (Win, u8)> + '_ {
        self.told().filter(|(_, much)| *much > 0)
    }

    pub fn only(&self, things: &BTreeSet<Win>) -> Self {
        if self.things.iter().eq(things) { return self.clone() }
        Holding::new(things.iter().filter_map(|&thing| Some((thing, self.says(thing)?))))
    }

    /// None: tries from before it told passages apart don't say.
    pub fn says(&self, thing: Win) -> Option<u8> {
        self.things.binary_search(&thing).ok().map(|k| self.much[k])
    }

    pub fn much(&self, thing: Win) -> u8 {
        self.says(thing).unwrap_or(0)
    }

    pub fn with(&self, thing: Win, much: u8) -> Self {
        let Ok(at) = self.things.binary_search(&thing) else { return Holding::new(self.told().chain([(thing, much)])) };
        let mut all = self.much.to_vec();
        all[at] = much;
        Holding { things: self.things.clone(), much: all.into() }
    }

    /// Of each amount no more than that, if it says how much
    fn at_most(&self, most: &Holding) -> Self {
        let much = self.told().map(|(thing, much)| if thing.1 == 255 { most.says(thing).map_or(much, |most| much.min(most)) } else { much });
        Holding { things: self.things.clone(), much: much.collect() }
    }

    pub fn is_within(&self, other: &Holding) -> bool {
        self.has().all(|(thing, much)| other.much(thing) >= much)
    }
}

impl From<BTreeMap<Win, u8>> for Holding {
    fn from(held: BTreeMap<Win, u8>) -> Self {
        Holding { things: THINGS.once(held.keys().copied().collect()), much: held.into_values().collect() }
    }
}

impl Default for Holding {
    fn default() -> Self {
        Holding::new([])
    }
}

impl Serialize for Holding {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        to.collect_map(self.told())
    }
}

/// Equal ones hold as much
impl Hash for Holding {
    fn hash<H: Hasher>(&self, to: &mut H) {
        self.much.hash(to);
    }
}

impl PartialOrd for Holding {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// That of the maps they stand for
impl Ord for Holding {
    fn cmp(&self, other: &Self) -> Ordering {
        self.told().cmp(other.told())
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

/// Whether his tries to win this tell how hard it is: who holds enough has won it. Who can't get there, as with a full tank, fails for all below.
/// Who doesn't say how much of one of the asked he holds tried before anybody looked for it, and tells nothing.
fn tells(asked: &BTreeSet<Win>, his: &Holding, thing: Win, upto: u8) -> bool {
    let enough = if thing.1 == 255 { level(upto) } else { 1 };
    (his.says(thing).is_some() || !asked.contains(&thing)) && his.much(thing) < enough
}

/// Tries by the number of their holding, or how often they came
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(transparent)]
struct Counts(#[serde(serialize_with = "in_order")] FxHashMap<usize, u64>);

/// From a room to what a try can come to there
pub type Passage = (u32, Option<To>);

pub type LastSteps = BTreeSet<LastStep>;

#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct LastStep {
    pub room: u32,
    /// None: to where nobody came
    pub to: Option<To>,
    /// What is won by it, at once or step by step. None: that it was made is all there is
    pub wins: Option<Win>,
    /// How much of what is won there is enough, or how many steps; an item is one
    pub upto: u8,
    /// None: none came
    pub in_dreams: Option<InDreams>,
    /// What a unit takes of what she holds
    pub uses: Arc<[Use]>,
    /// None: it's the end
    pub then: Option<Arc<Then>>,
}

/// How much of a supply one step of a fight takes.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Use {
    pub byte: usize,
    /// In thousandths of a unit, for ways are put in order
    pub by_a_step: u32,
    /// The tries that a step costs more for who has none of it left
    pub without: u64,
}

/// A fight to be won on the way from its room into those found later
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Fight {
    pub step: LastStep,
    /// Where its number wins
    pub end: u8,
    /// Rooms found later that it doesn't bar
    pub open: BTreeSet<u32>,
}

impl Fight {
    /// What was found before is reached without.
    fn bars(&self, room: u32) -> bool {
        room > self.step.room && !self.open.contains(&room)
    }
}

/// The way on from where something was won
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Then {
    pub step: Step,
    /// So much of this supply was fetched
    pub fetched: Option<(usize, u8)>,
}

/// She who is to go a way.
#[derive(Clone, Copy)]
pub struct Hers<'a> {
    /// How much she holds of a supply, by its byte
    pub much: &'a dyn Fn(usize) -> u8,
    /// How many steps of a fight on the way are before her
    pub left: &'a dyn Fn(&Fight) -> u8,
}

impl Default for Hers<'_> {
    fn default() -> Self {
        Hers { much: &|_| 0, left: &|fight| fight.step.upto }
    }
}

impl Then {
    pub fn price(&self, hers: &Hers) -> u64 {
        let much = |byte| self.fetched.filter(|fetched| fetched.0 == byte).map_or_else(|| (hers.much)(byte), |(_, much)| much);
        let hers = Hers { much: &much, ..*hers };
        self.step.price_of_all(&hers)
    }
}

impl LastStep {
    pub fn to(room: u32, to: Option<To>) -> Self {
        let wins = if let Some(To::Won(byte, bits)) = to { Some((byte, bits)) } else { None };
        LastStep { room, to, wins, upto: 1, in_dreams: None, uses: [].into(), then: None }
    }

    /// How much of what it wins she lacks
    pub fn lacks(&self, much: &dyn Fn(usize) -> u8) -> u8 {
        self.upto.saturating_sub(self.wins.map_or(0, |(byte, bits)| much(byte) & bits))
    }

    pub fn passage(&self) -> Passage {
        (self.room, self.to)
    }

    /// For who stands where it is made
    fn there(&self, tries: u64, fights: &Fights) -> Step {
        // Who wins something there may do that first
        let goes_on = matches!(self.to, None | Some(To::Step(_)));
        let before = fights.get(&self.room).into_iter().flatten().filter(|fight| goes_on && self.to != fight.step.to);
        Step { to: self.to, tries, rest: 0, last: self.clone().into(), each: 0, fights: before.cloned().collect() }
    }

    fn asked(&self) -> Asked {
        (self.room, self.to, self.in_dreams, self.wins, if self.wins.is_some_and(|(_, bits)| bits == 255) { least(level(self.upto)) } else { 1 })
    }
}

/// What a passage cost in dreams
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct InDreams {
    pub tries: u64,
    /// In play somebody tried there with all that some dream took of what is asked for. Then more than the most that anybody had there tells nothing new: the way there uses it up, so whoever sets out with more
    /// arrives with no more than they had.
    pub was_tried: bool,
}

/// From room to room where dreams came through
pub type Passages = BTreeMap<(u32, u32), InDreams>;

/// How the cheapest way from a room begins, whoever stands there and wherever
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct Step {
    /// None: to where nobody came
    pub to: Option<To>,
    /// The last step: for each unit
    pub tries: u64,
    /// What the way costs from there on, but for what is to be won on it
    pub rest: u64,
    pub last: Arc<LastStep>,
    /// The tries for each unit that is to be won on the way, after this step
    pub each: u64,
    /// Those that come before the last step, from that back
    pub fights: Arc<[Arc<Fight>]>,
}

impl Step {
    /// Else a way leads to there first.
    fn is_last(&self) -> bool {
        self.to == self.last.to
    }

    /// How much of what is to be won on the way she lacks by the time she is there
    pub fn lacks(&self, hers: &Hers) -> u8 {
        self.last.lacks(&|byte| (hers.much)(byte).saturating_sub(self.taken(byte, 0, hers)))
    }

    pub fn price_of_all(&self, hers: &Hers) -> u64 {
        self.price(self.lacks(hers), hers)
    }

    /// For who lacks so much of what is to be won on the way
    pub fn price(&self, lacks: u8, hers: &Hers) -> u64 {
        let [each, on_the_way] = if self.is_last() { [self.tries, 0] } else { [self.each, self.tries] };
        let left = |byte| (hers.much)(byte).saturating_sub(self.taken(byte, lacks, hers));
        u64::from(lacks) * each + on_the_way + self.rest + self.running_dry(lacks, hers) + self.last.then.as_ref().map_or(0, |then| then.price(&Hers { much: &left, ..*hers }))
    }

    /// What each part of the way takes of her, from the last back: its steps, and of what
    fn parts<'a>(&'a self, lacks: u8, hers: &'a Hers) -> impl Iterator<Item = (u8, &'a [Use])> + Clone {
        std::iter::once((lacks, &*self.last.uses)).chain(self.fights.iter().map(|fight| ((hers.left)(fight), &*fight.step.uses)))
    }

    /// What it costs more that she runs out of something on the way: she lacks it at the last steps, however little each took. Of several the one that costs the most.
    fn running_dry(&self, lacks: u8, hers: &Hers) -> u64 {
        if self.last.uses.is_empty() && self.fights.is_empty() { return 0 }
        let mut missing: Vec<(usize, u64)> = Vec::new(); // of two or three
        for byte in self.parts(lacks, hers).flat_map(|(_, uses)| uses).map(|one| one.byte) {
            if missing.iter().all(|its| its.0 != byte) { missing.push((byte, self.takes_of(byte, lacks, hers).saturating_sub(1000 * u64::from((hers.much)(byte))))); }
        }
        if missing.iter().all(|its| its.1 == 0) { return 0 }
        self.parts(lacks, hers).map(|(steps, uses)| uses.iter().map(|one| {
            let (_, missing) = missing.iter_mut().find(|its| its.0 == one.byte).expect("it is one of theirs");
            let without = (u64::from(steps) * u64::from(one.by_a_step)).min(*missing);
            *missing -= without;
            (without * one.without).div_ceil(u64::from(one.by_a_step))
        }).max().unwrap_or(0)).sum()
    }

    /// How much of this supply it takes of her up to its last step, in thousandths
    fn takes_of(&self, byte: usize, lacks: u8, hers: &Hers) -> u64 {
        self.parts(lacks, hers).map(|(steps, uses)| uses.iter().filter(|one| one.byte == byte).map(|one| u64::from(steps) * u64::from(one.by_a_step)).sum::<u64>()).sum()
    }

    fn taken(&self, byte: usize, lacks: u8, hers: &Hers) -> u8 {
        self.takes_of(byte, lacks, hers).div_ceil(1000).min(255) as u8
    }

    /// How much of it the whole way takes to its end, or until she fetches more
    pub fn takes(&self, byte: usize) -> u8 {
        let then = self.last.then.as_ref().filter(|then| then.fetched.is_none_or(|(fetched, _)| fetched != byte)).map_or(0, |then| then.step.takes(byte));
        self.taken(byte, self.last.upto, &Hers::default()).saturating_add(then)
    }
}

impl From<u64> for Step {
    fn from(tries: u64) -> Self {
        Step { to: None, tries, rest: 0, last: LastStep::to(0, None).into(), each: 0, fights: [].into() }
    }
}

/// The rooms with a way
pub type Far = FxHashMap<u32, Step>;

/// Where a try begins
#[derive(Clone, Copy, Debug)]
pub struct Stand {
    pub room: u32,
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

/// What came of tries, by the room where they began and what they held there.
/// Whoever finds who goes reads a copy while the others play on: it shares each room until a try begins there, and all holdings.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(from = "Written")]
pub struct Roads {
    /// What a try is noted by: how much was held of each of these
    pub things: BTreeSet<Win>,
    rooms: BTreeMap<u32, Arc<Exits>>,
    holdings: Vec<Holding>,
    /// Follows from holdings
    #[serde(skip_serializing)]
    numbers: FxHashMap<Holding, usize>,
}

/// What a file has of Roads
#[derive(Deserialize)]
struct Written {
    things: BTreeSet<Win>,
    rooms: BTreeMap<u32, Arc<Exits>>,
    holdings: Vec<Holding>,
}

impl From<Written> for Roads {
    fn from(Written { things, rooms, holdings }: Written) -> Self {
        Roads { numbers: holdings.iter().cloned().zip(0..).collect(), things, rooms, holdings }
    }
}

impl Roads {
    /// A try from there ended, and came to all this, the rooms in the order it saw them.
    pub fn ended(&mut self, Stand { room, before }: Stand, held: &Holding, came: &[To]) {
        let back = before.and_then(|before| came.iter().position(|to| *to == To::Room(before)));
        // Who goes back and on from there didn't find the way on from here.
        let came = || came.iter().enumerate().filter(|(k, to)| back.is_none_or(|back| *k <= back || !matches!(to, To::Room(_)))).map(|(_, to)| *to);
        self.tried(room, held);
        came().for_each(|to| self.came(room, held, to));
        let number = self.number(held);
        let count = |counts: &mut Counts| *counts.0.entry(number).or_default() += 1;
        if let Some(before) = before {
            let [tries, went_back] = self.exits(room).returned.entry(before).or_default();
            count(tries);
            back.into_iter().for_each(|_| count(went_back));
        }
    }

    pub fn tried(&mut self, from: u32, held: &Holding) {
        let number = self.number(held);
        *self.exits(from).tries.0.entry(number).or_default() += 1;
    }

    /// What a try that was told came to: each once, but of an amount each unit.
    pub fn came(&mut self, from: u32, held: &Holding, to: To) {
        let number = self.number(held);
        *self.exits(from).came.entry(to).or_default().0.entry(number).or_default() += 1;
    }

    fn exits(&mut self, room: u32) -> &mut Exits {
        Arc::make_mut(self.rooms.entry(room).or_default())
    }

    fn number(&mut self, held: &Holding) -> usize {
        self.numbers.get(held).copied().unwrap_or_else(|| {
            self.holdings.push(held.clone());
            self.numbers.insert(held.clone(), self.holdings.len() - 1);
            self.holdings.len() - 1
        })
    }

    /// How many different holdings were tried: they are never forgotten.
    pub fn holdings(&self) -> usize {
        self.holdings.len()
    }

    /// The same tries by these things alone; of who wasn't asked about one of them, it isn't said.
    fn only(&self, things: &BTreeSet<Win>) -> Roads {
        self.noted(things.clone(), |held| held.only(things))
    }

    /// The same tries by these things, of which who doesn't say is taken to have held none.
    #[cfg(test)]
    pub fn as_if_asked_for(&self, things: BTreeSet<Win>) -> Roads {
        self.noted(things.clone(), |held| Holding::new(things.iter().map(|&thing| (thing, held.much(thing)))))
    }

    fn noted(&self, things: BTreeSet<Win>, held: impl Fn(&Holding) -> Holding) -> Roads {
        let mut roads = Roads { things, ..Roads::default() };
        let numbers: Vec<usize> = self.holdings.iter().map(|its| roads.number(&held(its))).collect();
        let together = |counts: &Counts| counts.0.iter().fold(Counts::default(), |mut sums, (&its, times)| { *sums.0.entry(numbers[its]).or_default() += times; sums });
        roads.rooms = self.rooms.iter().map(|(&from, exits)| {
            let Exits { tries, came, returned } = &**exits;
            let returned = returned.iter().map(|(&room, counts)| (room, counts.each_ref().map(together))).collect();
            (from, Arc::new(Exits { tries: together(tries), came: came.iter().map(|(&to, counts)| (to, together(counts))).collect(), returned }))
        }).collect();
        roads
    }

    #[cfg(test)]
    pub fn tries_to(&self, last: &LastSteps, held: &Holding) -> FxHashMap<u32, u64> {
        let things: BTreeSet<_> = self.holdings.iter().chain([held]).flat_map(|held| held.things()).collect();
        Ways::new(&self.as_if_asked_for(things.clone()), things, &Passages::new()).find(last, held).iter().map(|(&room, step)| (room, step.price(1, &Hers::default()))).collect()
    }

    /// Whether anybody ever came from there to the other
    pub fn is_walked(&self, from: u32, to: u32) -> bool {
        self.rooms.get(&from).is_some_and(|exits| exits.came.contains_key(&To::Room(to)))
    }

    /// Whether anybody who tried anything there had all this, of what tries are noted by
    pub fn was_tried_with(&self, room: u32, all: &Holding) -> bool {
        let noted = all.only(&self.things);
        self.rooms.get(&room).is_some_and(|exits| exits.tries.0.keys().any(|&its| noted.is_within(&self.holdings[its])))
    }

    /// The most of each thing that anybody had who tried anything there
    pub fn most_there(&self, room: u32) -> Holding {
        self.most_of(room, |_| true)
    }

    /// The most of each thing that any of these had who tried anything there
    fn most_of(&self, room: u32, who: impl Fn(&Holding) -> bool) -> Holding {
        let tried = self.rooms.get(&room).into_iter().flat_map(|exits| exits.tries.0.keys()).map(|&its| &self.holdings[its]).filter(|held| who(held)).flat_map(Holding::told);
        tried.fold(BTreeMap::new(), |mut most, (thing, much)| { most.entry(thing).and_modify(|most: &mut u8| *most = much.max(*most)).or_insert(much); most }).into()
    }

    pub fn times_won(&self, thing: To) -> u64 {
        self.rooms.values().filter_map(|exits| exits.came.get(&thing)).flat_map(|counts| counts.0.values()).sum()
    }

    /// What those held who came to this room, as they set out
    pub fn came_to(&self, room: u32) -> impl Iterator<Item = &Holding> {
        self.rooms.values().filter_map(move |exits| exits.came.get(&To::Room(room))).flat_map(|counts| counts.0.keys()).map(|&number| &self.holdings[number])
    }

    /// Whether anybody who hadn't this as she set out came to the room, and didn't win it on the way: where no more came than won it, each may have.
    pub fn came_without(&self, room: u32, thing: Win) -> bool {
        self.rooms.values().any(|exits| {
            let times = |to: To, its: &usize| exits.came.get(&to).and_then(|counts| counts.0.get(its)).copied().unwrap_or(0);
            let hadnt = exits.tries.0.keys().filter(|&&its| self.holdings[its].says(thing) == Some(0));
            hadnt.into_iter().any(|its| times(To::Room(room), its) > times(To::Won(thing.0, thing.1), its))
        })
    }

    /// The rooms known to touch each: who tried anything there says so by the one she had come from.
    pub fn beside(&self) -> BTreeMap<u32, BTreeSet<u32>> {
        let mut beside: BTreeMap<u32, BTreeSet<u32>> = BTreeMap::new();
        for (&room, exits) in &self.rooms {
            for &before in exits.returned.keys() {
                beside.entry(room).or_default().insert(before);
                beside.entry(before).or_default().insert(room);
            }
        }
        beside
    }

    /// The rooms where tries that won this began.
    pub fn won_from(&self, thing: To) -> impl Iterator<Item = u32> + '_ {
        self.rooms.iter().filter(move |(_, exits)| exits.came.contains_key(&thing)).map(|(&room, _)| room)
    }
}

/// Who tried in a room. To compare them all with each other takes most of the time that finding ways does, so it is done once for all passages out of it.
#[derive(Default)]
struct Tried {
    exits: Arc<Exits>,
    /// What they held, by its numbers
    holdings: Vec<usize>,
    /// Of each, the tries
    tries: Vec<u64>,
    /// Of each, which of them hold no less, and which no more
    above: Vec<Vec<u64>>,
    below: Vec<Vec<u64>>,
}

impl Tried {
    fn of(rows: &Rows, exits: &Arc<Exits>) -> Self {
        let (holdings, tries): (Vec<usize>, _) = exits.tries.0.iter().unzip();
        let above = rows.above(&holdings);
        Tried { exits: exits.clone(), below: turned(&above, holdings.len()), above, holdings, tries }
    }
}

/// What passages out of a room cost whoever comes, by what she holds
struct Prices {
    /// She counts as having no more than this. None: with what she has
    most: Option<Holding>,
    /// What each passage costs whom no try tells about. The cheaper of what dreams and play show: else a door that only the fullest passed keeps the dreams' price for all others
    at_first: Vec<u64>,
    /// By the number of what somebody held who tried there: what they cost her
    of_tried: Vec<(usize, Vec<u64>)>,
}

impl Prices {
    /// tells: whose tries, by the number of their holding.
    fn of(tried: &Tried, most: Option<Holding>, passages: &[(Option<To>, Option<InDreams>)], tells: impl Fn(usize) -> bool) -> Self {
        let laid = Laid::of(tried, passages, bits(tried.holdings.iter().map(|&its| tells(its))));
        let at_first = laid.at_first();
        let by_tries: BTreeMap<usize, Vec<u64>> = ones(&laid.telling).map(|its| (its, laid.prices(&at_first, its))).collect();
        let no_dearer_than_with_less = |its: usize| ones(&both(&laid.telling, &tried.below[its])).map(|less| by_tries[&less].clone()).reduce(|one, other| pairwise(u64::min, one, &other));
        let of_tried = ones(&laid.telling).filter_map(|its| Some((tried.holdings[its], no_dearer_than_with_less(its)?))).collect();
        Prices { most, of_tried, at_first }
    }

    /// The tries that each passage costs her: what it costs at first, but no less than whoever holds no less, for vain tries of those who hold less of something say nothing about
    /// her, and no more than whoever holds no more. So who holds more is never dearer.
    fn hers(&self, rows: &Rows, her: &Her) -> Vec<u64> {
        let more_there = self.most.as_ref().map(|most| rows.more(&her.held.at_most(most)));
        let more = more_there.as_ref().unwrap_or(&her.more);
        let of = |is_in: &dyn Fn(usize) -> bool, pick, start| self.of_tried.iter().filter(|(its, _)| is_in(*its)).fold(start, |all, (_, prices)| pairwise(pick, all, prices));
        of(&|its| rows.is_less(&her.up_to, its), u64::min, of(&|its| rows.is_more(more, its), u64::max, self.at_first.clone()))
    }
}

fn pairwise(pick: fn(u64, u64) -> u64, one: Vec<u64>, other: &[u64]) -> Vec<u64> {
    one.into_iter().zip(other).map(|(one, other)| pick(one, *other)).collect()
}

/// A room's tries laid out so that all these passages out of it are priced at once.
struct Laid<'a> {
    tried: &'a Tried,
    /// Whose tries tell of these passages
    telling: Vec<u64>,
    /// What the tries with each holding tell of which passage
    came: Vec<Vec<(usize, Told)>>,
    in_dreams: Vec<Option<InDreams>>,
}

/// Of the tries that tell of the passage how many came through: not those of who had just come from where it leads; and of the others, all and who went back
type Told = [u64; 3];

impl<'a> Laid<'a> {
    fn of(tried: &'a Tried, passages: &[(Option<To>, Option<InDreams>)], telling: Vec<u64>) -> Self {
        let exits = &tried.exits;
        let told = |to: Option<To>, its: usize| {
            let of = |counts: Option<&Counts>| counts.and_then(|counts| counts.0.get(&its)).copied().unwrap_or(0);
            let returned = if let Some(To::Room(room)) = to { exits.returned.get(&room) } else { None };
            let [from_there, went_back] = [0, 1].map(|k| of(returned.map(|counts| &counts[k])));
            let silent = exits.tries.0[&its] - of(told_by(to, &exits.tries, &exits.came));
            [of(to.and_then(|to| exits.came.get(&to))) - went_back, from_there + silent, went_back]
        };
        Laid {
            came: tried.holdings.iter().map(|its| passages.iter().map(|(to, _)| told(*to, *its)).enumerate().filter(|(_, told)| *told != [0; 3]).collect()).collect(),
            in_dreams: passages.iter().map(|(_, in_dreams)| *in_dreams).collect(),
            tried,
            telling,
        }
    }

    fn at_first(&self) -> Vec<u64> {
        let (tries, told) = self.sums(&self.telling);
        self.in_dreams.iter().zip(told).map(|(in_dreams, [came, left_out, went_back])| {
            let in_play = (came > 0).then(|| (tries - left_out).div_ceil(came));
            // Where only those came through who had come from there, no less than all others tried in vain
            let in_vain = || (tries - left_out).max(if went_back > 0 { tries.div_ceil(went_back) } else { 1 });
            in_dreams.map(|dreams| dreams.tries).into_iter().chain(in_play).min().unwrap_or_else(in_vain)
        }).collect()
    }

    /// What each passage costs somebody who tried there, by the tries of all who compare with her.
    /// Isotonic regression, by its min-max formula: the rate at which she gets through can only rise with what she holds. So, among tries of between so much and so much, hers in the midst: the most any
    /// lower end shows, each by the upper end that shows the least. Before any try one passage counts, at what it cost at first.
    fn prices(&self, at_first: &[u64], hers: usize) -> Vec<u64> {
        let [less, more] = [&self.tried.below, &self.tried.above].map(|compared| both(&self.telling, &compared[hers]));
        // Whoever compares and holds no less than the one end and no more than the other: some who hold less than she and some who hold more, she herself among both.
        let parts = |those: &[u64], within: &[Vec<u64>]| ones(those).map(|end| self.sums(&both(those, &within[end]))).collect::<Vec<_>>();
        let (lows, highs) = (parts(&less, &self.tried.above), parts(&more, &self.tried.below));
        let own = self.sums(&both(&less, &more));
        at_first.iter().enumerate().map(|(passage, at_first)| {
            let price = |low: &Sums, high: &Sums| {
                let [came, left_out] = [0, 1].map(|k| low.1[passage][k] + high.1[passage][k] - own.1[passage][k]);
                (at_first + low.0 + high.0 - own.0 - left_out).div_ceil(1 + came)
            };
            lows.iter().filter_map(|low| highs.iter().map(|high| price(low, high)).max()).min().expect("her own holding is an end")
        }).collect()
    }

    /// Of all these holdings.
    fn sums(&self, those: &[u64]) -> Sums {
        let (mut tries, mut all) = (0, vec![[0; 3]; self.in_dreams.len()]);
        for its in ones(those) {
            tries += self.tried.tries[its];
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

fn both(one: &[u64], other: &[u64]) -> Vec<u64> {
    one.iter().zip(other).map(|(one, other)| one & other).collect()
}

fn ones(bits: &[u64]) -> impl Iterator<Item = usize> + '_ {
    bits.iter().enumerate().flat_map(|(word, &bits)| std::iter::successors(Some(bits), |bits| Some(bits & bits.wrapping_sub(1))).take_while(|bits| *bits != 0).map(move |bits| 64 * word + bits.trailing_zeros() as usize))
}

/// Of each bit, which of these rows have it.
fn turned(rows: &[Vec<u64>], width: usize) -> Vec<Vec<u64>> {
    let mut columns = vec![vec![0; rows.len().div_ceil(64)]; width];
    for (k, row) in rows.iter().enumerate() {
        ones(row).for_each(|bit| columns[bit][k / 64] |= 1 << (k % 64));
    }
    columns
}

/// Of each holding, by its number, a bit for each amount of each thing that anybody holds: whether it is as much. They are compared with each other millions of times.
#[derive(Default)]
struct Rows {
    bits: Bits,
    rows: Vec<Vec<u64>>,
    /// Whether it says how much of each thing
    is_known: Vec<bool>,
}

impl Rows {
    fn of(holdings: &[Holding], things: &BTreeSet<Win>) -> Self {
        let amounts: BTreeSet<_> = holdings.iter().flat_map(Holding::has).collect();
        let bits: Bits = amounts.into_iter().zip(0..).collect();
        Rows {
            rows: holdings.iter().map(|held| up_to(&bits, held)).collect(),
            is_known: holdings.iter().map(|held| things.iter().all(|thing| held.says(*thing).is_some())).collect(),
            bits,
        }
    }

    /// Of each of those, which of them hold no less: all that hold each of its amounts. Of one that isn't known, only itself.
    fn above(&self, those: &[usize]) -> Vec<Vec<u64>> {
        let holds = turned(&those.iter().map(|&its| self.rows[its].clone()).collect::<Vec<_>>(), self.bits.len());
        let above = |(k, &its): (usize, &usize)| {
            let mut left = bits((0..those.len()).map(|other| self.is_known[its] || other == k));
            ones(&self.rows[its]).for_each(|bit| left.iter_mut().zip(&holds[bit]).for_each(|(left, holds)| *left &= holds));
            left
        };
        those.iter().enumerate().map(above).collect()
    }

    fn her(&self, held: &Holding) -> Her {
        Her { held: held.clone(), up_to: up_to(&self.bits, held), more: self.more(held) }
    }

    /// Whether it is no more than that. Of what isn't said, only that it is no less than none.
    fn is_less(&self, up_to: &[u64], its: usize) -> bool {
        self.is_known[its] && is_within(&self.rows[its], up_to)
    }

    /// The bits of all who hold no less than this; None: nobody holds as much
    fn more(&self, held: &Holding) -> Option<Vec<u64>> {
        let next = |(thing, much): (Win, u8)| self.bits.range((thing, much)..=(thing, u8::MAX)).next().map(|(_, bit)| *bit);
        let bits: Option<Vec<usize>> = held.has().map(next).collect();
        bits.map(|bits| row(&self.bits, bits))
    }

    fn is_more(&self, more: &Option<Vec<u64>>, its: usize) -> bool {
        more.as_ref().is_some_and(|more| is_within(more, &self.rows[its]))
    }
}

type Bits = BTreeMap<(Win, u8), usize>;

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

/// What tells which holdings are no more and which no less than hers
struct Her {
    held: Holding,
    /// Her bits
    up_to: Vec<u64>,
    /// Rows::more
    more: Option<Vec<u64>>,
}

/// Ways over the same roads. What a step costs is kept, the ways aren't: with hundreds of teams they took gigabytes, and to find one again is cheap.
#[derive(Default)]
pub struct Ways {
    things: BTreeSet<Win>,
    roads: Roads,
    rows: Rows,
    tried: BTreeMap<u32, Tried>,
    /// From a room to others, in play or in dreams, and the passages there: of a room those apart where she counts as having no more than anybody had there
    passages: Vec<(u32, Vec<u32>, Prices)>,
    last: FxHashMap<Asked, Prices>,
    /// By the room and the supply: the most of each thing that anybody had who tried there with none of it
    most_without: FxHashMap<(u32, usize), Holding>,
    barriers: Vec<Fight>,
    /// By what is held
    steps: FxHashMap<Holding, Steps>,
}

/// What every step costs who holds the same: thousands of tries tell of it, and it is the same wherever she goes.
struct Steps {
    her: Her,
    /// Once somebody asks for a whole way
    fights: Option<Fights>,
    /// By the room it leads to, from which room and the tries; once somebody asks for a whole way
    to: OnceCell<FxHashMap<u32, Vec<(u32, u64)>>>,
    /// The tries of each last step asked for so far, by what it wins and how much is enough
    last: FxHashMap<Asked, u64>,
}

/// By their rooms
type Fights = BTreeMap<u32, Vec<Arc<Fight>>>;

/// The passage of a last step, what it cost in dreams, what it wins and how much is enough
type Asked = (u32, Option<To>, Option<InDreams>, Option<Win>, u8);

fn was_tried(in_dreams: &Option<InDreams>) -> bool {
    in_dreams.is_some_and(|dreams| dreams.was_tried)
}

impl Ways {
    /// Told apart by what is held of these things alone.
    pub fn new(roads: &Roads, things: BTreeSet<Win>, dreamt: &Passages) -> Self {
        let roads = roads.only(&things);
        let rows = Rows::of(&roads.holdings, &things);
        let who: BTreeMap<u32, Tried> = roads.rooms.iter().map(|(&room, exits)| (room, Tried::of(&rows, exits))).collect();
        let passages = roads.rooms.iter().flat_map(|(&from, exits)| {
            let played = exits.came.keys().filter_map(|to| if let To::Room(to) = to { Some((*to, None)) } else { None });
            let to: BTreeMap<u32, Option<InDreams>> = played.chain(dreamt.range((from, 0)..=(from, u32::MAX)).map(|(&(_, to), &price)| (to, Some(price)))).collect();
            let (tried, others): (Vec<_>, Vec<_>) = to.into_iter().partition(|(_, in_dreams)| was_tried(in_dreams));
            let priced = |(to, most): (Vec<(u32, Option<InDreams>)>, _)| {
                let prices = Prices::of(&who[&from], most, &to.iter().map(|&(room, in_dreams)| (Some(To::Room(room)), in_dreams)).collect::<Vec<_>>(), |_| true);
                (from, to.into_iter().map(|(room, _)| room).collect(), prices)
            };
            let most = (!tried.is_empty()).then(|| roads.most_there(from));
            [(others, None), (tried, most)].into_iter().filter(|(to, _)| !to.is_empty()).map(priced).collect::<Vec<_>>()
        }).collect();
        Ways { tried: who, passages, roads, rows, things, last: FxHashMap::default(), most_without: FxHashMap::default(), barriers: Vec::new(), steps: FxHashMap::default() }
    }

    /// With these on the way
    pub fn past(self, barriers: Vec<Fight>) -> Self {
        Ways { barriers, ..self }
    }

    pub fn find(&mut self, last: &LastSteps, held: &Holding) -> Far {
        if last.is_empty() {
            return Far::default();
        }
        let held = held.only(&self.things);
        self.ask_last(last, &held);
        self.ask_fights(&held);
        let steps = &self.steps[&held];
        let to = steps.to.get_or_init(|| self.between_rooms(&steps.her));
        tries_to(last, &held, steps, to)
    }

    /// The tries for a unit of this step while she holds this
    fn each(&mut self, last: &LastStep, held: &Holding) -> u64 {
        let held = held.only(&self.things);
        self.ask_last([last], &held);
        self.steps[&held].last[&last.asked()]
    }

    /// This last step for who stands where it is made
    pub fn there(&mut self, last: &LastStep, held: &Holding) -> Step {
        let held = held.only(&self.things);
        self.ask_fights(&held);
        last.there(self.each(last, &held), self.steps[&held].fights.as_ref().expect("asked for"))
    }

    /// The same step, with what it costs to have none left of what it uses up
    pub fn using(&mut self, last: LastStep, held: &Holding) -> LastStep {
        let with = self.each(&last, held);
        let dearer = |one: &Use| Use { without: self.without(&last, held, one.byte).saturating_sub(with), ..one.clone() };
        LastStep { uses: last.uses.iter().map(dearer).collect(), ..last }
    }

    /// The tries for a unit of this step while she has none of this supply. Of others she counts as having no more than anybody had who tried it there without: that more of them would do
    /// instead is a hope that nobody ever tests, for by then the way has used them up too.
    fn without(&mut self, last: &LastStep, held: &Holding, byte: usize) -> u64 {
        let most = self.most_without.entry((last.room, byte)).or_insert_with(|| self.roads.most_of(last.room, |its| its.says((byte, 255)) == Some(0)));
        let hers = held.at_most(most).with((byte, 255), 0);
        self.each(last, &hers)
    }

    fn ask_fights(&mut self, held: &Holding) {
        if self.steps.get(held).is_some_and(|steps| steps.fights.is_some()) { return }
        let mut all = Fights::new();
        for fight in self.barriers.clone() {
            // All that such a step costs, not only what it costs more: else who holds more might be dearer, for the passage was priced by itself
            let uses = fight.step.uses.iter().map(|one| Use { without: self.without(&fight.step, held, one.byte), ..one.clone() }).collect();
            all.entry(fight.step.room).or_default().push(Arc::new(Fight { step: LastStep { uses, ..fight.step }, ..fight }));
        }
        self.ask_last([], held);
        self.steps.get_mut(held).expect("just asked for").fights = Some(all);
    }

    fn between_rooms(&self, her: &Her) -> FxHashMap<u32, Vec<(u32, u64)>> {
        let mut steps: FxHashMap<u32, Vec<(u32, u64)>> = FxHashMap::default();
        for (from, to, prices) in &self.passages {
            to.iter().zip(prices.hers(&self.rows, her)).for_each(|(&to, price)| steps.entry(to).or_default().push((*from, price)));
        }
        steps
    }

    fn ask_last<'a>(&mut self, last: impl IntoIterator<Item = &'a LastStep>, held: &Holding) {
        let steps = self.steps.entry(held.clone()).or_insert_with(|| Steps { her: self.rows.her(held), fights: None, to: OnceCell::new(), last: FxHashMap::default() });
        for step in last {
            let prices = self.last.entry(step.asked()).or_insert_with(|| {
                let most = was_tried(&step.in_dreams).then(|| self.roads.most_there(step.room));
                let its_tell = |its: usize| step.wins.is_none_or(|thing| tells(&self.things, &self.roads.holdings[its], thing, step.upto));
                Prices::of(self.tried.get(&step.room).unwrap_or(&Tried::default()), most, &[(step.to, step.in_dreams)], its_tell)
            });
            steps.last.entry(step.asked()).or_insert_with(|| prices.hers(&self.rows, &steps.her)[0]);
        }
    }
}

/// Dijkstra from the last steps back: for each room with a way, how many tries she is away from one of these last steps being done, and from what comes after it.
fn tries_to(last: &LastSteps, held: &Holding, steps: &Steps, to: &FxHashMap<u32, Vec<(u32, u64)>>) -> Far {
    let much = |byte| least(held.much((byte, 255)));
    let hers = Hers { much: &much, ..Hers::default() };
    let price = |step: &Step| step.price_of_all(&hers);
    let fights = steps.fights.as_ref().expect("asked for");
    let mut far = Far::default();
    // By room, what the ways found so far cost who has nothing left. A dearer way that costs her less may be the cheaper one before a barrier, which takes its part first.
    let mut with_nothing: FxHashMap<u32, u64> = FxHashMap::default();
    let mut next: BinaryHeap<Reverse<(u64, u32, Step)>> = last.iter().map(|last| last.there(steps.last[&last.asked()], fights)).map(|step| Reverse((price(&step), step.last.room, step))).collect();
    while let Some(Reverse((all, here, step))) = next.pop() {
        let price_with_nothing = step.price_of_all(&Hers::default());
        if with_nothing.get(&here).is_some_and(|least| *least <= price_with_nothing) { continue }
        with_nothing.insert(here, price_with_nothing);
        far.entry(here).or_insert_with(|| step.clone());
        let [each, tries_there] = if step.is_last() { [step.tries, 0] } else { [step.each, step.tries] };
        let on = |to, tries| Step { to: Some(To::Room(to)), tries, rest: step.rest + tries_there, each, last: step.last.clone(), fights: step.fights.clone() };
        next.extend(to.get(&here).into_iter().flatten().map(|&(from, tries)| {
            let on = on(here, tries);
            let before: Vec<_> = fights.get(&from).into_iter().flatten().filter(|fight| fight.bars(here)).collect();
            if before.is_empty() { return Reverse((all + tries, from, on)) }
            let on = Step { fights: on.fights.iter().chain(before).cloned().collect(), ..on };
            Reverse((price(&on), from, on))
        }));
    }
    far
}

#[cfg(test)]
mod tests {
    use proptest::collection::vec;
    use proptest::prelude::*;

    use std::hash::BuildHasher;

    use rustc_hash::FxBuildHasher;

    use super::*;
    use crate::counts::Kind;
    use crate::dice::Dice;

    const MISSILES: Win = (7, 255);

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

    #[test]
    fn that_more_of_one_supply_does_instead_of_another_is_not_believed_untried() {
        let (energy, number) = ((8, 255), Entry { byte: 1, mask: 255, kind: Kind::Up });
        let holds = |missiles, energetic| with(missiles).with(energy, energetic);
        let mut roads = Roads { things: [MISSILES, energy].into(), ..Roads::default() };
        (0..500).for_each(|_| goes(&mut roads, 0, &holds(0, 2), [To::Watched(number)]));
        (0..50).for_each(|_| goes(&mut roads, 0, &holds(3, 2), [To::Watched(number), To::Step(number)]));
        let mut ways = Ways::new(&roads, roads.things.clone(), &Passages::new());
        let use_up = Use { byte: 7, by_a_step: 1000, without: 0 };
        let hit = LastStep { uses: [use_up].into(), ..LastStep::to(0, Some(To::Step(number))) };
        let without = [2, 4].map(|energetic| ways.using(hit.clone(), &holds(3, energetic)).uses[0].without);
        assert_eq!(without[0], without[1]);
        assert!(without[0] > 400, "{without:?}");
    }

    /// Behind a barrier that takes all 64 she holds, a fight takes 40 more, or a long walk nothing.
    #[test]
    fn who_is_left_with_nothing_behind_a_barrier_goes_the_way_that_takes_nothing() {
        let number = |byte| Entry { byte, mask: 255, kind: Kind::Up };
        let mut roads = Roads { things: [MISSILES].into(), ..Roads::default() };
        let hits = |roads: &mut Roads, room, its| {
            (0..900).for_each(|_| goes(roads, room, &with(0), [To::Watched(number(its))]));
            (0..99).for_each(|_| goes(roads, room, &with(7), [To::Watched(number(its)), To::Step(number(its))]));
        };
        hits(&mut roads, 0, 1);
        (0..99).for_each(|_| goes(&mut roads, 0, &with(7), [To::Room(1)]));
        hits(&mut roads, 1, 2);
        (0..900).for_each(|k| goes(&mut roads, 1, &with(0), (k % 9 == 0).then_some(To::Room(2))));
        let fight = |room, its, upto| LastStep { upto, uses: [Use { byte: 7, by_a_step: 8000, without: 0 }].into(), ..LastStep::to(room, Some(To::Step(number(its)))) };
        let mut ways = Ways::new(&roads, [MISSILES].into(), &Passages::new()).past(vec![Fight { step: fight(0, 1, 8), end: 8, open: BTreeSet::new() }]);
        let hers = with(7);
        let fighting = ways.using(fight(1, 2, 5), &hers);
        let price = |far: Far| far[&0].price_of_all(&Hers { much: &|_| 64, ..Hers::default() });
        let walking = LastStep::to(1, Some(To::Room(2)));
        let [both, one, other] = [vec![fighting.clone(), walking.clone()], vec![fighting], vec![walking]].map(|last| price(ways.find(&last.into_iter().collect(), &hers)));
        assert!(other < one, "{one} {other}");
        assert_eq!(both, other);
    }

    /// The first barrier takes all 64 she holds; round the second leads a long walk.
    #[test]
    fn who_is_left_with_nothing_behind_a_barrier_walks_round_the_next() {
        let number = |byte| Entry { byte, mask: 255, kind: Kind::Up };
        let mut roads = Roads { things: [MISSILES].into(), ..Roads::default() };
        for (room, its) in [(0, 1), (1, 2)] {
            (0..900).for_each(|_| goes(&mut roads, room, &with(0), [To::Watched(number(its))]));
            (0..99).for_each(|_| goes(&mut roads, room, &with(7), [To::Watched(number(its)), To::Step(number(its)), To::Room([1, 3][room as usize])]));
        }
        (0..900).for_each(|k| goes(&mut roads, 1, &with(0), (k % 9 == 0).then_some(To::Room(2))));
        [(2, 3), (3, 4)].into_iter().for_each(|(from, to)| (0..99).for_each(|_| goes(&mut roads, from, &with(0), [To::Room(to)])));
        let barrier = |room, its, open: &[u32]| Fight {
            step: LastStep { upto: 8, uses: [Use { byte: 7, by_a_step: 8000, without: 0 }].into(), ..LastStep::to(room, Some(To::Step(number(its)))) },
            end: 8,
            open: open.iter().copied().collect(),
        };
        let price = |second: Option<Fight>| {
            let mut ways = Ways::new(&roads, [MISSILES].into(), &Passages::new()).past([barrier(0, 1, &[])].into_iter().chain(second).collect());
            let far = ways.find(&[LastStep::to(3, Some(To::Room(4)))].into(), &with(7));
            far[&0].price_of_all(&Hers { much: &|_| 64, ..Hers::default() })
        };
        let [free, round] = [price(None), price(Some(barrier(1, 2, &[2])))];
        assert!(free < round && round < free + 200, "{free} {round}");
    }

    proptest! {
        #![proptest_config(ProptestConfig { failure_persistence: None, ..ProptestConfig::with_cases(400) })]
        /// Two rooms, each with a barrier or none, then fights that take more or less and are more or less hopeless without: whichever is the cheapest, more missiles never make it dearer.
        #[test]
        fn who_holds_more_is_never_dearer(barriers in vec(proptest::option::of((1..9u8, 1..9u32)), 2), ends in vec((1..11u8, 0..9u32, 0..30u64), 1..4)) {
            let number = |byte| Entry { byte, mask: 255, kind: Kind::Up };
            let mut roads = Roads { things: [MISSILES].into(), ..Roads::default() };
            let mut hits = |room, its, luck: u64| (0..300).for_each(|k| {
                goes(&mut roads, room, &with(0), [To::Watched(number(its))].into_iter().chain((k < luck).then_some(To::Step(number(its)))));
                goes(&mut roads, room, &with(8), [To::Watched(number(its))].into_iter().chain((k % 9 == 0).then_some(To::Step(number(its)))));
            });
            [0, 1].into_iter().for_each(|room| hits(room as u32, room, 0));
            ends.iter().zip(2..).for_each(|(end, its)| hits(2, its, end.2));
            [0, 1].into_iter().for_each(|room| (0..99).for_each(|_| goes(&mut roads, room, &with(8), [To::Room(room + 1)])));
            let step = |room, its, upto, by_a_step: u32| LastStep { upto, uses: Some(Use { byte: 7, by_a_step: 1000 * by_a_step, without: 0 }).into_iter().filter(|_| by_a_step > 0).collect(), ..LastStep::to(room, Some(To::Step(number(its)))) };
            let on_the_way = barriers.iter().zip(0..).filter_map(|(one, room)| one.map(|(upto, takes)| Fight { step: step(room as u32, room, upto, takes), end: upto, open: BTreeSet::new() }));
            let mut ways = Ways::new(&roads, [MISSILES].into(), &Passages::new()).past(on_the_way.collect());
            let mut price = |much: u8| {
                let hers = with(level(much));
                let last = ends.iter().zip(2..).map(|(&(upto, takes, _), its)| ways.using(step(2, its, upto, takes), &hers)).collect();
                ways.find(&last, &hers)[&0].price_of_all(&Hers { much: &|_| much, ..Hers::default() })
            };
            let prices: Vec<u64> = (0..=160).map(&mut price).collect();
            prop_assert!(prices.is_sorted_by(|less, more| less >= more), "{prices:?}");
        }
    }

    #[test]
    fn a_file_has_counts_in_order_whichever_came_first() {
        let [one, other] = [Counts((0..99).map(|its| (its, 1)).collect()), Counts((0..99).rev().map(|its| (its, 1)).collect())];
        assert_eq!(rmp_serde::to_vec(&one).unwrap(), rmp_serde::to_vec(&other).unwrap());
    }

    #[test]
    fn two_rooms_lie_beside_each_other_once_anybody_tried_in_one_who_came_from_the_other() {
        let mut roads = Roads::default();
        for (room, before) in [(0, None), (1, Some(0)), (0, Some(1)), (2, Some(1))] {
            roads.ended(Stand { room, before }, &with(0), &[]);
        }
        assert_eq!(roads.beside(), [(0, [1].into()), (1, [0, 2].into()), (2, [1].into())].into());
    }

    #[test]
    fn a_holding_is_the_map_it_was_made_of_and_equal_lists_of_things_are_one() {
        let mut dice = Dice::new(&[3]);
        let maps: Vec<BTreeMap<Win, u8>> = (0..60).map(|_| (0..4).map(|byte| ((byte, 255), dice.below(4) as u8)).filter(|(_, much)| *much < 3).collect()).collect();
        for one in &maps {
            let held = Holding::from(one.clone());
            assert_eq!([held.told().collect::<BTreeMap<_, _>>(), held.has().chain(one.iter().filter(|(_, much)| **much == 0).map(|(&thing, _)| (thing, 0))).collect()], [one.clone(), one.clone()]);
            let written = rmp_serde::to_vec(&held).unwrap();
            assert_eq!((&written, rmp_serde::from_slice(&written).unwrap()), (&rmp_serde::to_vec(one).unwrap(), held.clone()));
            for other in &maps {
                let its = Holding::from(other.clone());
                assert_eq!((held.cmp(&its), held.partial_cmp(&its), held == its), (one.cmp(other), one.partial_cmp(other), one == other), "{one:?} {other:?}");
                assert_eq!(FxBuildHasher.hash_one(&held) == FxBuildHasher.hash_one(&its), one.values().eq(other.values()), "one hash for many makes finding slow");
                assert_eq!(Arc::ptr_eq(&held.things, &its.things), one.keys().eq(other.keys()));
            }
        }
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

    /// One thing each: whoever holds more of both compares with more of those who tried.
    #[test]
    fn who_holds_more_pays_for_no_vain_tries_that_who_holds_less_does_not_pay_for() {
        let holds = |much: [u8; 2]| Holding::new([MISSILES, (8, 255)].into_iter().zip(much));
        let price = |tries: &[([u8; 2], u64, u64)], her| {
            let mut roads = Roads::default();
            tries.iter().for_each(|&(held, vain, came)| (0..vain + came).for_each(|k| goes(&mut roads, 0, &holds(held), (k < came).then_some(To::Room(1)))));
            roads.tries_to(&steps(&[(0, Some(To::Room(1)))]), &holds(her))[&0]
        };
        let others_failed_with_the_other = [([0, 0], 99, 1), ([0, 3], 900, 0)];
        assert_eq!([[1, 0], [1, 3]].map(|her| price(&others_failed_with_the_other, her)), [1000; 2]);
        let one_came_with_the_other = [([0, 3], 0, 90), ([3, 3], 900, 0)];
        assert_eq!([[0, 0], [1, 0]].map(|her| price(&one_came_with_the_other, her)), [11; 2]);
    }

    /// Of who tried there: the cheapest of all lower ends, each at its dearest upper end; and no dearer than whoever holds no more. Of anybody else what it costs at first, but between those who hold no more and no less.
    #[test]
    fn a_price_is_that_of_all_between_two_who_compare_with_her_and_none_who_holds_less_pays_less() {
        let mut dice = Dice::new(&[5]);
        let all_holdings: Vec<Holding> = (0..27).map(|k| Holding::new([1, 3, 9].map(|part| ((part, 255), [0, 1, 200][k / part % 3])))).collect();
        for round in 0..100 {
            let mut roads = Roads::default();
            let tried: BTreeMap<&Holding, [u64; 2]> = (0..12).map(|k| (&all_holdings[dice.below(27) as usize], [(round * k) % 40 + 1, ((round + k) % 3).min((round * k) % 40 + 1)])).collect();
            for (held, [tries, came]) in &tried {
                (0..*tries).for_each(|k| goes(&mut roads, 0, held, (k < *came).then_some(To::Room(1))));
            }
            let [tries, came] = tried.values().copied().fold([0, 0], sum);
            let at_first = tries.div_ceil(came.max(1));
            let by_comparing = |her: &Holding| {
                let compares = |held: &Holding| held.is_within(her) || her.is_within(held);
                let price = |low: &Holding, high: &Holding| {
                    let [tries, came] = tried.iter().filter(|(held, _)| low.is_within(held) && held.is_within(high) && compares(held)).map(|(_, told)| *told).fold([at_first, 1], sum);
                    tries.div_ceil(came)
                };
                tried.keys().filter(|low| low.is_within(her)).map(|low| tried.keys().filter(|high| her.is_within(high)).map(|high| price(low, high)).max().unwrap()).min().unwrap()
            };
            let of_tried = |her: &Holding| tried.keys().filter(|less| less.is_within(her)).map(|less| by_comparing(less)).min();
            let price = |her: &Holding| roads.tries_to(&steps(&[(0, Some(To::Room(1)))]), her)[&0];
            let prices: Vec<(&Holding, u64)> = all_holdings.iter().map(|her| (her, price(her))).collect();
            for (her, price) in &prices {
                let no_less = tried.keys().filter(|more| her.is_within(more)).filter_map(|more| of_tried(more)).max();
                assert_eq!(*price, at_first.max(no_less.unwrap_or(0)).min(of_tried(her).unwrap_or(u64::MAX)));
                assert!(prices.iter().filter(|(less, _)| less.is_within(her)).all(|(_, with_less)| price <= with_less));
            }
        }
    }

    #[test]
    fn what_no_goal_takes_tells_no_passages_apart() {
        let mut roads = Roads::default();
        let clock = |time| Holding::new([(MISSILES, 3), ((8, 255), time)]);
        (1..=9).for_each(|time| goes(&mut roads, 0, &clock(time), (time == 9).then_some(To::Room(1))));
        let last = steps(&[(1, None)]);
        let far = |things: &[Win]| Ways::new(&roads, things.iter().copied().collect(), &Passages::new()).find(&last, &clock(1))[&0].price(1, &Hers::default());
        assert_eq!([far(&[MISSILES, (8, 255)]), far(&[MISSILES])], [1 + 17, 1 + 9]);
    }

    #[test]
    fn a_passage_begins_at_what_it_cost_in_dreams_or_others_whichever_is_less() {
        let roads = roads(&[(0, 1, &[1], 1), (0, 1, &[], 99), (0, 9, &[], 30), (1, 1, &[2], 1)]);
        let sword = Holding::new([((1, 1), 1)]);
        let things = BTreeSet::from([MISSILES, (1, 1)]);
        let roads = roads.as_if_asked_for(things.clone());
        let far = |held: &Holding, dreamt: &[((u32, u32), u64)]| Ways::new(&roads, things.clone(), &dreamt.iter().map(|&(rooms, tries)| (rooms, InDreams { tries, was_tried: false })).collect()).find(&steps(&[(2, None)]), held).get(&0).map(|step| step.price(1, &Hers::default()));
        assert_eq!([far(&sword, &[]), far(&sword, &[((0, 1), 3)]), far(&sword, &[((0, 1), 300)])], [Some(130 + 1 + 1), Some(3 + 1 + 1), Some(130 + 1 + 1)]);
        assert_eq!(far(&with(9), &[((0, 1), 100)]), Some(115 + 1 + 1), "with the vain tries of those who held as much, and one who held less and came");
        assert_eq!([far(&sword, &[((0, 2), 5)]), far(&with(9), &[((0, 2), 5)])], [Some(5 + 1), Some(35 + 1)], "nobody played that passage yet");
    }

    /// In a game nobody with fewer than 64 had come through, one of 36 with more did, and dreams said 4,647: a million turns began a room farther back.
    #[test]
    fn who_stands_at_a_door_that_others_passed_in_play_is_nearer_than_who_stands_farther_back() {
        let [fewer, enough] = [57, 64].map(level);
        let mut roads = roads(&[(0, enough, &[1], 1), (1, enough, &[2], 100), (1, enough, &[], 3500)]);
        let price = |roads: &Roads, room, missiles| {
            let dreamt = Passages::from([((1, 2), InDreams { tries: 4647, was_tried: false })]);
            Ways::new(&roads.as_if_asked_for([MISSILES].into()), [MISSILES].into(), &dreamt).find(&steps(&[(2, None)]), &with(missiles))[&room].price(1, &Hers::default())
        };
        assert!(price(&roads, 1, fewer) < price(&roads, 0, enough));
        (0..9000).for_each(|_| goes(&mut roads, 1, &with(fewer), []));
        assert!(price(&roads, 1, fewer) > 9000, "her own vain tries tell");
    }

    #[test]
    fn who_has_more_than_anybody_had_there_counts_as_the_fullest_who_was_once_they_tried_with_enough() {
        let other = ((1, 1), 1);
        let holding = |missiles, sword| Holding::new([(MISSILES, missiles), ((1, 1), sword)]);
        let mut roads = Roads::default();
        [(3, 0, 100), (7, 0, 50), (1, 1, 30)].into_iter().for_each(|(missiles, sword, times)| (0..times).for_each(|_| goes(&mut roads, 0, &holding(missiles, sword), [])));
        goes(&mut roads, 1, &holding(9, 0), [To::Room(2)]); // or nobody has 9
        let price = |was_tried, held: &Holding| {
            let last = LastStep { in_dreams: Some(InDreams { tries: 20, was_tried }), ..LastStep::to(0, None) };
            Ways::new(&roads, held.things(), &Passages::new()).find(&[last].into(), held)[&0].price(1, &Hers::default())
        };
        assert_eq!([3, 7, 8, 9, 200].map(|missiles| price(true, &holding(missiles, 0))), [170, 70, 70, 70, 70]);
        assert_eq!([3, 7, 8, 9, 200].map(|missiles| price(false, &holding(missiles, 0))), [170, 70, 20, 20, 20], "that nobody had enough tells nothing of who has it");
        assert_eq!(price(true, &Holding::new([other, (MISSILES, 9)])), 20, "nor who had enough, but not the sword");
        let passage = |was_tried| {
            let dreamt = Passages::from([((0, 1), InDreams { tries: 20, was_tried })]);
            Ways::new(&roads, holding(9, 0).things(), &dreamt).find(&steps(&[(1, Some(To::Room(2)))]), &holding(9, 0))[&0].price(1, &Hers::default())
        };
        assert_eq!([passage(true), passage(false)], [71, 21], "on the way as at its end");
    }

    #[test]
    fn a_try_from_before_anybody_looked_for_a_thing_tells_nothing_of_it() {
        let kill = (2, 1);
        let mut roads = Roads::default();
        (0..5).for_each(|_| goes(&mut roads, 0, &with(1), [To::Won(2, 1)]));
        (0..95).for_each(|_| goes(&mut roads, 0, &with(1), []));
        let price = |roads: &Roads| Ways::new(roads, BTreeSet::from([MISSILES, kill]), &Passages::new()).find(&steps(&[(0, Some(To::Won(2, 1)))]), &Holding::new([(MISSILES, 1), (kill, 0)]))[&0].price(1, &Hers::default());
        assert_eq!(price(&roads), 1);
        (0..4).for_each(|_| goes(&mut roads, 0, &Holding::new([(MISSILES, 1), (kill, 0)]), []));
        assert_eq!(price(&roads), 8, "at first 4 tries for nothing, then as many again");
        goes(&mut roads, 0, &Holding::new([(MISSILES, 1), (kill, 0)]), [To::Won(2, 1); 4]);
        assert_eq!(price(&roads), 2, "at first 5 for 4, then 5 more for 4");
    }

    #[test]
    fn only_tries_that_were_watched_for_a_step_tell_what_it_costs() {
        let number = Entry { byte: 3, mask: 255, kind: crate::counts::Kind::Up };
        let (step, watched) = (To::Step(number), To::Watched(number));
        let her = Holding::new([(MISSILES, 1), ((2, 1), 0)]);
        let mut roads = Roads { things: her.things(), ..Roads::default() };
        let mut price = |times, came: &[To]| {
            (0..times).for_each(|_| roads.ended(Stand { room: 0, before: None }, &her, came));
            let far = Ways::new(&roads, her.things(), &Passages::new()).find(&LastSteps::from([LastStep { wins: Some((2, 1)), upto: 8, ..LastStep::to(0, Some(step)) }]), &her)[&0].clone();
            far.price(1, &Hers::default())
        };
        assert_eq!(price(5000, &[]), 1);
        assert_eq!(price(5000, &[To::Won(2, 1)]), 1, "the whole fight, nobody knows in how many steps");
        assert_eq!(price(10, &[watched]), 20, "at first 10 for nothing, then as many again");
        assert_eq!(price(10, &[watched, step]), 2);
    }

    #[test]
    fn who_was_not_asked_about_a_thing_is_not_taken_to_have_none_of_it() {
        let (last, sword) = (steps(&[(1, None)]), ((1, 1), 1));
        let mut roads = Roads::default();
        (0..100).for_each(|_| goes(&mut roads, 0, &Holding::new([sword]), [To::Room(1)])); // with ten missiles, but nobody looked
        (0..5000).for_each(|_| goes(&mut roads, 0, &Holding::new([sword, (MISSILES, 0)]), []));
        let price = |roads: &Roads, things: &[Win], missiles| Ways::new(roads, things.iter().copied().collect(), &Passages::new()).find(&last, &Holding::new([sword, (MISSILES, missiles)]))[&0].price(1, &Hers::default()) - 1;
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
        let others = (0..60).map(|k| Holding::new((0..40).map(|byte| ((byte + usize::from(k / 30), 255), 2 * (k / 10) + u8::from(dice.chance(0.02))))));
        for held in others.chain(holdings.iter().cloned()) {
            let her = rows.her(&held);
            assert_eq!((0..60).map(|its| rows.is_less(&her.up_to, its)).collect::<Vec<_>>(), holdings.iter().map(|its| its.is_within(&held)).collect::<Vec<_>>(), "{held:?}");
            assert_eq!((0..60).map(|its| rows.is_more(&her.more, its)).collect::<Vec<_>>(), holdings.iter().map(|its| held.is_within(its)).collect::<Vec<_>>(), "{held:?}");
        }
    }

    #[test]
    fn who_tried_in_a_room_is_above_whom_she_covers_and_who_does_not_say_is_below_nobody() {
        let mut dice = Dice::new(&[8]);
        let holdings: Vec<Holding> = (0..200).map(|k| Holding::new((usize::from(k % 9 == 0)..4).map(|byte| ((byte, 255), dice.below(3) as u8)))).collect();
        let exits = Exits { tries: Counts((0..200).step_by(2).map(|its| (its, 1)).collect()), ..Exits::default() };
        let Tried { holdings: those, above, below, .. } = Tried::of(&Rows::of(&holdings, &[(0, 255)].into()), &exits.into());
        let is_within = |one: usize, other: usize| one == other || !one.is_multiple_of(9) && holdings[one].is_within(&holdings[other]);
        assert_eq!(above, those.iter().map(|&one| bits(those.iter().map(|&its| is_within(one, its)))).collect::<Vec<_>>());
        assert_eq!(below, those.iter().map(|&one| bits(those.iter().map(|&its| is_within(its, one)))).collect::<Vec<_>>());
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
    fn who_is_fuller_than_she_makes_it_no_dearer_to_fill_up() {
        let mut roads = Roads::default();
        (0..50).for_each(|_| goes(&mut roads, 0, &with(1), [To::Won(7, 255)]));
        (0..90).for_each(|k| goes(&mut roads, 0, &with(4), (k < 10).then_some(To::Won(7, 255))));
        (0..10_000).for_each(|_| goes(&mut roads, 0, &with(8), []));
        let last = LastSteps::from([LastStep { upto: least(8), ..LastStep::to(0, Some(To::Won(7, 255))) }]);
        let mut ways = Ways::new(&roads, BTreeSet::from([MISSILES]), &Passages::new());
        assert_eq!([0, 1, 4].map(|missiles| ways.find(&last, &with(missiles))[&0].price(1, &Hers::default())), [3; 3], "the same ways, asked by one after another");
    }

    #[test]
    fn the_last_step_begins_at_what_it_cost_in_dreams_and_her_own_vain_tries_make_it_dearer() {
        let mut all = roads(&[(0, 1, &[], 5000)]);
        let price = |roads: &Roads, missiles, dreamt: Option<u64>| roads.tries_to(&LastSteps::from([LastStep { in_dreams: dreamt.map(|tries| InDreams { tries, was_tried: false }), ..LastStep::to(0, None) }]), &with(missiles))[&0];
        assert_eq!([price(&all, 5, None), price(&all, 5, Some(70)), price(&all, 5, Some(9000))], [5000, 70, 9000]);
        assert_eq!([price(&all, 1, None), price(&all, 1, Some(70))], [10_000, 5070]);
        (0..30).for_each(|_| goes(&mut all, 0, &with(5), []));
        assert_eq!([price(&all, 5, Some(70)), price(&all, 9, Some(70))], [100, 70], "more may be enough");
    }

    /// So many tries by who came there from this room.
    fn end(roads: &mut Roads, before: u32, came: &[To], times: usize) {
        (0..times).for_each(|_| roads.ended(Stand { room: 0, before: Some(before) }, &with(1), came));
    }

    #[test]
    fn who_has_just_come_out_of_a_room_says_nothing_about_the_way_there() {
        let mut roads = Roads::default();
        end(&mut roads, 2, &[], 98);
        end(&mut roads, 2, &[To::Room(1)], 2);
        let honest = far(&roads, 1, &[(1, None)]);
        end(&mut roads, 1, &[To::Room(1), To::Room(3)], 40);
        end(&mut roads, 1, &[], 40);
        assert_eq!(far(&roads, 1, &[(1, None)]), honest);
        assert_eq!(far(&roads, 1, &[(3, None)]).len(), 1, "who goes back and on from there didn't find the way on");
        end(&mut roads, 1, &[To::Room(3), To::Room(1)], 1);
        assert_eq!(far(&roads, 1, &[(3, None)]).len(), 2);
    }

    #[test]
    fn where_only_those_came_who_had_been_there_the_price_is_theirs_until_as_many_others_fail() {
        let mut roads = Roads::default();
        end(&mut roads, 1, &[To::Room(1)], 2);
        end(&mut roads, 1, &[], 18);
        let price = |roads: &Roads| far(roads, 1, &[(1, None)])[&0] - 1;
        assert_eq!(price(&roads), 10);
        end(&mut roads, 2, &[], 100);
        assert_eq!(price(&roads), 200, "at first as many as failed, and those again");
    }

    /// A try in two wins two, next door; and from there the way on costs 7.
    #[test]
    fn filling_up_costs_the_tries_for_each_that_is_lacking() {
        let refill = To::Won(MISSILES.0, MISSILES.1);
        let mut roads = roads(&[(0, 1, &[1], 1)]);
        (0..100).for_each(|k| goes(&mut roads, 1, &with(1), vec![refill; if k % 2 == 0 { 8 } else { 0 }]));
        let mut price = |each, lacks, room| {
            (0..each).for_each(|_| goes(&mut roads, 1, &with(1), []));
            let far = Ways::new(&roads, BTreeSet::from([MISSILES]), &Passages::new()).find(&LastSteps::from([LastStep { upto: 9, then: Some(Then { step: 7.into(), fetched: None }.into()), ..LastStep::to(1, Some(refill)) }]), &with(1));
            far[&room].price(lacks, &Hers::default())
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
