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

    pub fn without(&self, bytes: &BTreeSet<usize>) -> Self {
        Holding(self.0.iter().filter(|((byte, _), _)| !bytes.contains(byte)).map(|(&thing, &much)| (thing, much)).collect())
    }

    fn is_within(&self, other: &Holding) -> bool {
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

/// From a room to what is won there, or to where nobody came (None)
pub type LastSteps = BTreeSet<(u32, Option<To>)>;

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

    /// The same tries as if nobody had looked at these bytes.
    pub fn without(&self, bytes: &BTreeSet<usize>) -> Roads {
        let mut roads = Roads::default();
        let numbers: Vec<usize> = self.holdings.iter().map(|held| roads.number(&held.without(bytes))).collect();
        let together = |counts: &Counts| counts.iter().fold(Counts::default(), |mut sums, (&its, times)| { *sums.entry(numbers[its]).or_default() += times; sums });
        roads.rooms = self.rooms.iter().map(|(&from, exits)| {
            (from, Exits { tries: together(&exits.tries), came: exits.came.iter().map(|(&to, counts)| (to, together(counts))).collect() })
        }).collect();
        roads
    }

    /// For each room with a way, how many tries she is away from one of these last steps being done.
    pub fn tries_to(&self, last: &LastSteps, held: &Holding) -> Far {
        let her = Her::of(self, held);
        let mut before: FxHashMap<u32, Vec<u32>> = FxHashMap::default();
        for (&from, exits) in &self.rooms {
            exits.came.keys().for_each(|to| if let To::Room(to) = to { before.entry(*to).or_default().push(from) });
        }
        let mut far = Far::default();
        let mut next: BTreeSet<(u64, u32)> = last.iter().map(|&(room, to)| (self.length(&her, room, to), room)).collect();
        while let Some((tries, here)) = next.pop_first() {
            if far.contains_key(&here) {
                continue;
            }
            far.insert(here, tries);
            let open = before.get(&here).into_iter().flatten().filter(|from| !far.contains_key(from));
            next.extend(open.map(|&from| (tries + self.length(&her, from, Some(To::Room(here))), from)));
        }
        far
    }

    /// The rooms that her cheapest ways there lead to next.
    fn next(&self, far: &Far, from: u32, held: &Holding) -> BTreeSet<u32> {
        let her = Her::of(self, held);
        let tos = self.rooms.get(&from).into_iter().flat_map(|exits| exits.came.keys());
        let rooms = tos.filter_map(|to| if let To::Room(room) = to { Some((*room, far.get(room)? + self.length(&her, from, Some(*to)))) } else { None });
        rooms.filter(|(_, tries)| far.get(&from) == Some(tries)).map(|(room, _)| room).collect()
    }

    /// The rooms where tries that won this began.
    pub fn won_from(&self, thing: To) -> impl Iterator<Item = u32> + '_ {
        self.rooms.iter().filter(move |(_, exits)| exits.came.contains_key(&thing)).map(|(&room, _)| room)
    }

    /// The rate at which she gets through can only rise with what she holds. So, among tries of between so much and so much, hers in the midst: the most any
    /// lower end shows, each by the upper end that shows the least. Before any try one passage counts, at what it cost everybody.
    fn length(&self, her: &Her, from: u32, to: Option<To>) -> u64 {
        let (none, nobody) = (Exits::default(), Counts::default());
        let exits = self.rooms.get(&from).unwrap_or(&none);
        let came = to.and_then(|to| exits.came.get(&to)).unwrap_or(&nobody);
        let price = exits.tries.values().sum::<u64>().max(1).div_ceil(came.values().sum::<u64>().max(1));
        let like: Vec<(usize, u64, u64)> = exits.tries.iter().filter(|(&its, _)| her.is_less[its] || her.is_more[its]).map(|(its, &tries)| (*its, tries, came.get(its).copied().unwrap_or(0))).collect();
        let ends = |is_one: &[bool]| like.iter().map(|&(its, ..)| its).filter(|&its| is_one[its]).map(|its| &self.holdings[its]).chain([her.held]).collect::<Vec<_>>();
        let (lows, highs) = (ends(&her.is_less), ends(&her.is_more));
        let within = |ends: &[&Holding], is: &dyn Fn(&Holding, &Holding) -> bool| ends.iter().map(|end| like.iter().map(|&(its, ..)| is(end, &self.holdings[its])).collect::<Vec<bool>>()).collect::<Vec<_>>();
        let (over, under) = (within(&lows, &|end, its| end.is_within(its)), within(&highs, &|end, its| its.is_within(end)));
        let tries = |over: &[bool], under: &[bool]| {
            let (tries, came) = like.iter().zip(over).zip(under).filter(|((_, over), under)| **over && **under).fold((price, 1), |(tries, came), ((like, _), _)| (tries + like.1, came + like.2));
            tries.div_ceil(came)
        };
        over.iter().filter_map(|over| under.iter().map(|under| tries(over, under)).max()).min().expect("her own holding is an end")
    }
}

/// Which holdings are no more and no less than hers, by their numbers.
struct Her<'a> {
    held: &'a Holding,
    is_less: Vec<bool>,
    is_more: Vec<bool>,
}

impl<'a> Her<'a> {
    fn of(roads: &Roads, held: &'a Holding) -> Self {
        let of = |is: &dyn Fn(&Holding) -> bool| roads.holdings.iter().map(is).collect();
        Her { held, is_less: of(&|its| its.is_within(held)), is_more: of(&|its| held.is_within(its)) }
    }
}

/// Ways over the same roads, each found once.
pub struct Ways {
    without: BTreeSet<usize>,
    roads: Roads,
    far: FxHashMap<(LastSteps, Holding), Arc<Far>>,
}

impl Ways {
    /// Over roads, whatever is held of the bytes to do without.
    pub fn new(roads: &Roads, without: BTreeSet<usize>) -> Self {
        Ways { roads: roads.without(&without), without, far: FxHashMap::default() }
    }

    pub fn find(&mut self, last: &LastSteps, held: &Holding) -> Arc<Far> {
        let held = held.without(&self.without);
        self.far.entry((last.clone(), held.clone())).or_insert_with(|| Arc::new(self.roads.tries_to(last, &held))).clone()
    }

    /// The rooms that her cheapest ways there lead to next; none: the last step is there.
    pub fn next(&mut self, last: &LastSteps, from: u32, held: &Holding) -> BTreeSet<u32> {
        let far = self.find(last, held);
        self.roads.next(&far, from, &held.without(&self.without))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const MISSILES: (usize, u8) = (7, 255);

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

    fn far(roads: &Roads, missiles: u8, last: &[(u32, Option<To>)]) -> Far {
        roads.tries_to(&last.iter().copied().collect(), &with(missiles))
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
        assert_eq!(roads.tries_to(&BTreeSet::from([(1, None)]), &with(9))[&0], 1 + 5);
        assert_eq!(roads.tries_to(&BTreeSet::from([(1, None)]), &Holding::default())[&0], 1 + 5);
    }

    #[test]
    fn what_no_goal_takes_tells_no_passages_apart() {
        let mut roads = Roads::default();
        let clock = |time| Holding::new([(MISSILES, 3), ((8, 255), time)]);
        (1..=9).for_each(|time| goes(&mut roads, 0, &clock(time), (time == 9).then_some(To::Room(1))));
        let last = BTreeSet::from([(1, None)]);
        let far = |without: &[usize]| Ways::new(&roads, without.iter().copied().collect()).find(&last, &clock(1))[&0];
        assert_eq!([far(&[]), far(&[8])], [1 + 17, 1 + 9]);
    }

    #[test]
    fn she_goes_on_to_the_rooms_her_cheapest_ways_lead_to() {
        let clock = |time| Holding::new([(MISSILES, 1), ((8, 255), time)]);
        let mut all = roads(&[(0, 1, &[1], 1), (0, 1, &[], 9), (0, 1, &[2], 5), (0, 1, &[4], 5), (1, 1, &[3], 1), (2, 1, &[1], 1), (4, 1, &[1], 1), (3, 1, &[0], 1)]);
        goes(&mut all, 0, &clock(5), []);
        let last = BTreeSet::from([(3, Some(To::Room(0)))]);
        let next = |from| Ways::new(&all, BTreeSet::from([8])).next(&last, from, &clock(3));
        assert_eq!([0, 1, 2, 3, 9].map(next), [BTreeSet::from([2, 4]), BTreeSet::from([3]), BTreeSet::from([1]), BTreeSet::new(), BTreeSet::new()], "the last step is no way on");
    }

    #[test]
    fn the_last_step_costs_too() {
        let boss = To::Won(9, 1);
        let mut roads = roads(&[(0, 1, &[], 50), (0, 5, &[], 9)]);
        let last = BTreeSet::from([(0, Some(boss))]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &with(missiles))[&0]), [118, 68], "nobody won yet, she has tried less often");
        goes(&mut roads, 0, &with(5), [boss]);
        assert_eq!(roads.won_from(boss).collect::<Vec<_>>(), [0]);
        assert_eq!([1, 5].map(|missiles| roads.tries_to(&last, &with(missiles))[&0]), [110, 35]);
    }
}
