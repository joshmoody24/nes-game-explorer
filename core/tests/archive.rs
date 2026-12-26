//! Random finds at a few places, held to what an archive promises.
use explorer_core::archive::{Archive, Save};
use explorer_core::choice::{weights, Choice};
use explorer_core::counts::{Entry, Hoard, Kind};
use explorer_core::dice::Dice;
use explorer_core::dreams::Boss;
use explorer_core::keep::Visit;
use explorer_core::log::Id;
use explorer_core::place::Place;
use explorer_core::world::World;
use proptest::prelude::*;

const KINDS: [Kind; 4] = [Kind::Item, Kind::Unsure, Kind::Supply, Kind::Proven];

fn hoard(kinds: &[usize]) -> Hoard {
    Hoard { entries: kinds.iter().enumerate().map(|(byte, &kind)| Entry { byte: byte as u32, mask: 255, kind: KINDS[kind] }).collect(), bosses: Vec::new() }
}

fn save(place: i64, held: &[u8], length: u64, parent: Id) -> Save {
    let place = Place::Scroll { room: [place / 2, 0], cell: [place, 0] };
    let visit = Visit { held: held.to_vec(), left: Vec::new(), length };
    Save { place, visit, parent, position: [0, 0], look: length as i64 % 3, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(0) }
}

type Offer = (i64, Vec<u8>, u64, bool);

fn offers() -> impl Strategy<Value = Vec<Offer>> {
    proptest::collection::vec((0..4i64, proptest::collection::vec(0..4u8, 5), 0..6u64, any::<bool>()), 1..80)
}

fn filled(kinds: &[usize], offers: &[Offer], budget: usize) -> Archive {
    let mut archive = Archive::new(budget);
    archive.rehoard(hoard(kinds), Vec::new());
    for (k, (place, held, length, tried)) in offers.iter().enumerate() {
        let id = Id(k as u64 + 1);
        archive.offer(id, save(*place, held, *length, Id(k as u64 / 2)));
        if *tried {
            archive.tried(id, 100);
        }
        archive.trim();
    }
    archive
}

/// Every visit a place remembers.
fn visits(archive: &Archive, at: Place) -> Vec<Visit> {
    archive.compared().into_values().filter(|(place, _)| *place == at).map(|(_, visit)| visit.clone()).collect()
}

/// Pairs of live saves at one place of which the first beats the second.
fn beaten(archive: &Archive) -> usize {
    let saves: Vec<_> = archive.saves().collect();
    saves.iter().flat_map(|a| saves.iter().map(move |b| (a, b))).filter(|(a, b)| a.0 != b.0 && a.1.place == b.1.place && a.1.visit.beats(&b.1.visit)).count()
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(2000))]
    #[test]
    fn nobody_kept_is_beaten_at_its_place(kinds in proptest::collection::vec(0..4usize, 5), others in proptest::collection::vec(0..4usize, 5), offers in offers(), budget in 2..40usize) {
        let mut archive = filled(&kinds, &offers, budget);
        prop_assert!(archive.len() <= budget + budget / 16);
        prop_assert_eq!(beaten(&archive), 0);
        let turned = archive.compared().values().map(|(_, visit)| Visit { held: visit.held.iter().rev().copied().collect(), ..(*visit).clone() }).collect();
        archive.rehoard(hoard(&others), turned);
        prop_assert_eq!(beaten(&archive), 0);
    }

    /// What was once held at a place somebody there still holds, or more: of the items, and of the proven supplies all told by whoever has as many items.
    #[test]
    fn no_item_is_lost(kinds in proptest::collection::vec(0..4usize, 5), offers in offers()) {
        let archive = filled(&kinds, &offers, usize::MAX / 2);
        for (place, held, ..) in &offers {
            let at = save(*place, held, 0, Id(0)).place;
            prop_assert!(visits(&archive, at).iter().any(|visit| archive.hoard.has_every_item_of(&visit.held, held)));
            let healthiest = visits(&archive, at).iter().map(|visit| archive.hoard.health(&visit.held)[..2].to_vec()).max();
            prop_assert!(healthiest >= Some(archive.hoard.health(held)[..2].to_vec()));
        }
    }

    /// Beside the healthiest stays one who opened the door (the second byte: open or not), if any did.
    #[test]
    fn an_opener_stays(offers in offers()) {
        let offers: Vec<Offer> = offers.into_iter().map(|(place, mut held, length, tried)| { held[1] &= 1; (place, held, length, tried) }).collect();
        let archive = filled(&[0, 1, 3, 3, 3], &offers, usize::MAX / 2);
        for place in 0..4 {
            let visits = visits(&archive, save(place, &[0; 5], 0, Id(0)).place);
            let Some(most) = visits.iter().map(|visit| visit.held[0]).max() else { continue };
            let healthiest = visits.iter().filter(|visit| visit.held[0] == most).max_by_key(|visit| archive.hoard.health(&visit.held)).unwrap();
            let opened = offers.iter().any(|(at, held, ..)| *at == place && held[0] == most && held[1] > healthiest.held[1]);
            prop_assert!(!opened || visits.iter().any(|visit| visit.held[1] > healthiest.held[1]));
        }
    }

    /// A pruned save's place is no news to one that holds the same after as long a way.
    #[test]
    fn the_pruned_is_not_kept_again(offers in offers()) {
        let mut archive = filled(&[0, 1, 2, 3, 3], &offers, 2);
        let known: Vec<_> = archive.compared().into_iter().map(|(id, (_, visit))| (id, visit.clone())).collect();
        let pruned: Vec<_> = known.into_iter().filter(|(id, _)| archive.get(*id).is_none()).collect();
        for (id, visit) in pruned {
            let place = offers[id.0 as usize - 1].0;
            prop_assert!(!archive.offer(Id(1000 + id.0), save(place, &visit.held, visit.length, Id(0))));
        }
    }

    #[test]
    fn choice_draws_live_saves_by_weight(offers in offers(), seed: i64) {
        let archive = filled(&[0, 1, 2, 3, 3], &offers, 1000);
        let weights = weights(&archive);
        prop_assert_eq!(weights.len(), archive.len());
        prop_assert!(weights.iter().all(|&weight| weight >= 1));
        let mut world = World::new(Vec::new(), &[], 1000);
        world.archive = archive;
        let (mut choice, mut dice) = (Choice::default(), Dice::new(&[seed]));
        for _ in 0..20 {
            prop_assert!(world.archive.get(choice.pick(&world, &mut dice).0).is_some());
        }
    }
}

#[test]
fn a_new_item_makes_old_ground_young_and_tries_start_anew() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 3]), Vec::new());
    archive.offer(Id(1), save(0, &[0, 5], 3, Id(0)));
    archive.offer(Id(2), save(1, &[0, 5], 3, Id(0)));
    (0..9).for_each(|_| archive.tried(Id(1), 10));
    archive.offer(Id(3), save(0, &[0, 7], 3, Id(1)));
    let better = archive.get(Id(3)).unwrap();
    assert_eq!((better.tries, better.ground), (9, Id(1)));
    archive.offer(Id(4), save(0, &[1, 1], 3, Id(3)));
    let with_item = archive.get(Id(4)).unwrap();
    assert_eq!((with_item.tries, with_item.ground), (0, Id(4)));
    assert!(archive.get(Id(3)).is_none());
}

const HEALTH: usize = 7;
const TIMER: usize = 8;

/// At cell 0, 1,000 cells alike being there, each with a save tried 100 times.
struct Cells(Archive);

impl Cells {
    fn new(kinds: &[usize]) -> Self {
        let mut archive = Archive::new(usize::MAX / 2);
        archive.rehoard(hoard(kinds), Vec::new());
        for cell in 0..1000 {
            archive.offer(Id(cell + 1), Save { look: 0, ..save(cell as i64, &vec![0; kinds.len()], 9, Id(0)) });
            (0..100).for_each(|_| archive.tried(Id(cell + 1), 100));
        }
        Cells(archive)
    }

    fn with(kinds: &[usize], at_0: impl IntoIterator<Item = (Vec<(usize, u8)>, Vec<u8>)>) -> Self {
        let mut cells = Cells::new(kinds);
        for (k, (left, held)) in at_0.into_iter().enumerate() {
            let mut save = Save { look: 0, ..save(0, &held, 9, Id(0)) };
            save.visit.left = left;
            assert!(cells.0.offer(Id(2000 + k as u64), save));
        }
        cells
    }

    /// Of the draw, in thousandths; were cell 0 like any other, 1.
    fn share(&self, of: impl Fn(Id, &Save) -> bool) -> f64 {
        let weights = weights(&self.0);
        let its: u64 = self.0.saves().zip(&weights).filter(|((id, save), _)| of(*id, save)).map(|(_, weight)| weight).sum();
        1000.0 * its as f64 / weights.iter().sum::<u64>() as f64
    }

    fn at_0(&self) -> f64 {
        self.share(|_, save| save.place == place_0())
    }
}

fn place_0() -> Place {
    save(0, &[], 0, Id(0)).place
}

fn bits(of: u8) -> Vec<u8> {
    (0..6).map(|bit| of >> bit & 1).collect()
}

/// Were its amounts not news, untried or tried as often as other cells: where they are first seen it can draw what one untried save would, no more.
#[test]
fn a_false_boss_draws_no_more_than_one_save_would() {
    let kinds = [("sure items", [0; 6]), ("unsure bits that differ", [1; 6])];
    let left = |amount| vec![(HEALTH, amount), (TIMER, 200 - amount)];
    for (name, kinds) in kinds {
        let held = |amount: u8| if kinds[0] == 1 { bits(amount) } else { vec![0; 6] };
        let mut cells = Cells::with(&kinds, (1..=50).map(|amount| (left(amount), held(amount))));
        assert!(cells.0.len() >= 1049 && cells.at_0() < 21.0, "{name}: {}, {}", cells.0.len(), cells.at_0());
        for amount in 1..=50 {
            let id = Id(3000 + u64::from(amount));
            let visit = Visit { held: held(amount), left: left(amount), length: 9 };
            assert!(cells.0.offer(id, Save { look: 0, visit, ..save(1, &[], 9, Id(0)) }));
            (0..2).for_each(|_| cells.0.tried(id, 100));
        }
        let beside = cells.share(|_, save| save.place == self::save(1, &[], 9, Id(0)).place);
        assert!((1.0..2.1).contains(&beside), "{name}: {beside}"); // on young ground it weighs twice the middle one
    }
}

#[test]
fn a_boss_nobody_names_any_more_leaves_the_cell_as_it_was() {
    let mut cells = Cells::with(&[0; 2], (1..=50).map(|left| (vec![(HEALTH, left)], vec![0; 2])));
    let nameless = cells.0.compared().into_values().map(|(_, visit)| Visit { left: Vec::new(), ..visit.clone() }).collect();
    assert_eq!((cells.0.len(), cells.0.kept_for_bosses()), (1050, 50));
    cells.0.rehoard(hoard(&[0; 2]), nameless);
    assert_eq!((cells.0.len(), cells.0.kept_for_bosses()), (1000, 0));
}

/// Wearing him down keeps a cell as new as if nobody had been there; what was seen in the room before doesn't.
#[test]
fn only_an_amount_new_to_the_room_makes_a_cell_worth_trying_anew() {
    let after = |seen_beside| {
        let mut cells = Cells::new(&[3]);
        let mut fight = |id, cell, held, left| {
            let visit = Visit { held: vec![held], left: vec![(HEALTH, left)], length: 9 };
            assert!(cells.0.offer(Id(id), Save { look: 0, visit, ..save(cell, &[], 9, Id(0)) }));
        };
        fight(2000, 1, 9, seen_beside);
        fight(2001, 0, 9, 96);
        fight(2002, 0, 5, 40);
        (0..1000).for_each(|k| cells.0.tried(Id(2001 + k % 2), 100));
        let before = cells.at_0();
        assert!(cells.0.offer(Id(3000), Save { look: 0, visit: Visit { held: vec![4], left: vec![(HEALTH, 12)], length: 9 }, ..save(0, &[], 9, Id(0)) }));
        cells.at_0() / before
    };
    let (new, seen) = (after(39), after(12));
    assert!(new > 10.0 && (0.9..1.1).contains(&seen), "{new}, {seen}");
}

/// As if nobody had been named: more items beat fewer.
#[test]
fn who_killed_him_drives_those_who_fight_him_from_the_cell() {
    let untried = Cells::with(&[0; 6], [(Vec::new(), vec![1; 6])]).at_0();
    for held in [|_| vec![0; 6], |left| bits(left)] {
        let fighters = (1..=32).map(|left| (vec![(HEALTH, left)], held(left)));
        let cells = Cells::with(&[0; 6], fighters.chain([(vec![(HEALTH, 0)], vec![1; 6])]));
        assert_eq!(cells.0.len(), 1000);
        assert_eq!(cells.at_0(), untried);
    }
}

/// Until his death is known to be an item he stays by his amount, however hurt; and the lowest health so far is worth more than the often tried.
#[test]
fn killer_and_who_has_worn_him_down_most_play_though_hurt() {
    let mut cells = Cells::with(&[3], [(vec![(HEALTH, 96)], vec![50]), (vec![(HEALTH, 12)], vec![3]), (vec![(HEALTH, 0)], vec![1])]);
    (0..100).for_each(|_| cells.0.tried(Id(2000), 100));
    assert!([2000, 2001, 2002].iter().all(|&id| cells.0.get(Id(id)).is_some()));
    assert!(cells.share(|id, _| id == Id(2001)) > 4.0 * cells.share(|id, _| id == Id(2000)));
}

/// The rule in numbers: 2^20 / sqrt(1 + a group's tries since its youngest ground), times how many grounds are as old, over the groups at its spot and those
/// with its look; the least tried of the group share it.
#[test]
fn weights_are_these() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 0]), Vec::new());
    let saves = [(0, [1, 0], 5, None, 3), (0, [0, 1], 6, None, 0), (2, [0, 0], 5, None, 8), (4, [0, 0], 7, Some(9), 0), (4, [0, 0], 7, Some(8), 0), (4, [0, 0], 7, Some(7), 4), (4, [0, 0], 7, Some(6), 1_u32)];
    for (id, (cell, held, look, left, tries)) in (1..).zip(saves) {
        let visit = Visit { held: held.to_vec(), left: left.map(|left| (HEALTH, left)).into_iter().collect(), length: 9 };
        assert!(archive.offer(Id(id), Save { look, visit, ..save(cell, &[], 9, Id(0)) }));
        (0..tries).for_each(|_| archive.tried(Id(id), 100));
    }
    let (once, eight_times) = (741_455, 349_525);
    assert_eq!(weights(&archive), [(1 << 19) / (2 * 2), (1 << 20) * 2 / 2, eight_times * 3 / 2, once * 4 / 2, once * 4 / 2, 1, 1]);
}

fn fight(cell: i64, held: &[u8], length: u64, left: u8) -> Save {
    let mut fight = save(cell, held, length, Id(0));
    fight.visit.left = vec![(HEALTH, left)];
    fight
}

#[test]
fn an_amount_left_keeps_its_save_until_somebody_with_more_items_comes() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 3]), Vec::new());
    assert!(archive.offer(Id(1), fight(0, &[0, 9], 9, 5)));
    assert!(archive.offer(Id(2), fight(0, &[0, 1], 9, 3)));
    assert!(archive.offer(Id(3), fight(0, &[0, 12], 9, 5)));
    assert_eq!(archive.saves().map(|(id, _)| id).collect::<Vec<_>>(), [Id(2), Id(3)]);
    let there = fight(0, &[0, 1], 9, 3);
    assert_eq!(archive.visits(&there.place, &there.visit.left), [there.visit]);
    assert!(archive.offer(Id(4), fight(0, &[1, 1], 9, 5)));
    assert_eq!(archive.saves().map(|(id, _)| id).collect::<Vec<_>>(), [Id(4)]);
    assert!(!archive.offer(Id(5), fight(0, &[0, 12], 9, 3)));
}

#[test]
fn of_two_alike_the_shorter_way_stays() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0]), Vec::new());
    assert!([(1, 5, true), (2, 6, false), (3, 4, true)].into_iter().all(|(id, length, stays)| archive.offer(Id(id), save(0, &[0], length, Id(0))) == stays));
    assert_eq!(archive.len(), 1);
}

#[test]
fn the_shorter_way_stays_though_another_is_as_healthy() {
    for others in [[[2, 0], [1, 1]], [[1, 1], [2, 0]]] {
        let mut archive = Archive::new(100);
        archive.rehoard(hoard(&[1, 1]), Vec::new());
        assert!((1..).zip(others).all(|(id, held)| archive.offer(Id(id), save(0, &held, 9, Id(0)))));
        assert!(archive.offer(Id(3), save(0, &[1, 1], 8, Id(0))));
        assert_eq!((archive.len(), beaten(&archive)), (2, 0));
    }
}

#[test]
fn tries_without_an_item_do_not_count_with_it() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0]), Vec::new());
    archive.offer(Id(1), save(1, &[1], 9, Id(0)));
    archive.offer(Id(2), save(0, &[0], 9, Id(0)));
    archive.tried(Id(2), 100);
    archive.offer(Id(3), save(0, &[1], 9, Id(0)));
    let with_item = archive.get(Id(3)).unwrap();
    assert_eq!((with_item.tries, with_item.ground), (0, Id(2)));
}

#[test]
fn lacking_an_item_is_no_news() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 0]), Vec::new());
    archive.offer(Id(1), save(0, &[1, 0], 9, Id(0)));
    archive.offer(Id(2), save(1, &[1, 1], 9, Id(0)));
    archive.offer(Id(3), save(0, &[0, 1], 9, Id(0)));
    assert_eq!(archive.get(Id(3)).unwrap().ground, Id(2));
}

type Fight = (Vec<u8>, u64, [u8; 2]);

proptest! {
    #![proptest_config(ProptestConfig::with_cases(2000))]
    /// Whoever comes, somebody as healthy with as much left of each boss is there afterwards, unless one there has more items.
    #[test]
    fn each_amount_left_keeps_its_healthiest(kinds in proptest::collection::vec(0..4usize, 5), fights in proptest::collection::vec((proptest::collection::vec(0..4u8, 5), 0..6u64, any::<[u8; 2]>()), 1..60)) {
        let mut archive = Archive::new(usize::MAX / 2);
        archive.rehoard(hoard(&kinds), Vec::new());
        let fights: Vec<Visit> = fights.into_iter().map(|(held, length, [a, b]): Fight| Visit { held, left: vec![(HEALTH, a % 4), (TIMER, b % 4)], length }).collect();
        for (k, visit) in fights.iter().enumerate() {
            let mut fight = save(0, &visit.held, visit.length, Id(0));
            fight.visit = visit.clone();
            let wanted = archive.wants(&fight.place, visit);
            prop_assert_eq!(archive.offer(Id(k as u64 + 1), fight), wanted);
            let live: Vec<&Visit> = archive.saves().map(|(_, save)| &save.visit).collect();
            let poorer = live.iter().any(|other| archive.hoard.has_more_items(&other.held, &visit.held));
            let kept = |level| live.iter().any(|other| other.left.contains(level) && archive.hoard.health(&other.held) >= archive.hoard.health(&visit.held));
            prop_assert!(poorer || visit.left.iter().all(kept), "{visit:?} in {live:?}");
        }
        prop_assert_eq!(beaten(&archive), 0);
    }
}

#[test]
fn a_seat_emptied_by_more_items_goes_to_nobody_that_is_beaten() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 0, 2]), Vec::new());
    let mut offer = |id, held: [u8; 3], left| archive.offer(Id(id), fight(0, &held, 9, left));
    assert!(offer(1, [1, 0, 3], 5));
    assert!(offer(2, [0, 1, 2], 5), "as good as the first but for her items");
    assert!(offer(3, [2, 0, 3], 6), "and the first gives up its seat");
    assert!(!offer(4, [0, 1, 1], 5), "the second is still there and beats it");
}

#[test]
fn a_full_archive_gives_up_first_whom_only_a_name_keeps() {
    let mut archive = Archive::new(100);
    let boss = Boss { room: [0, 0], health: HEALTH, death: vec![(9, 1, 1)] };
    archive.rehoard(Hoard { bosses: vec![boss], ..hoard(&[0]) }, Vec::new());
    (0..90).for_each(|cell| { archive.offer(Id(cell + 1), save(cell as i64, &[0], 9, Id(0))); });
    (0..90).for_each(|cell| archive.tried(Id(cell + 1), 100));
    for left in 1..=50 {
        archive.offer(Id(100 + u64::from(left)), fight(0, &[0], 9, left));
    }
    archive.trim();
    assert_eq!((archive.len(), archive.places()), (100, 90));
    assert!((0..90).all(|cell| archive.get(Id(cell + 1)).is_some()));
    assert!((1..=3).all(|left| archive.get(Id(100 + left)).is_some()), "the furthest along are spared");
}

#[test]
fn the_most_tried_for_nothing_go_first_but_not_who_won_what_a_boss_leaves() {
    let mut archive = Archive::new(100);
    let boss = Boss { room: [0, 0], health: HEALTH, death: vec![(0, 0, 1), (1, 1, 0)] };
    archive.rehoard(Hoard { bosses: vec![boss], ..hoard(&[0, 0]) }, Vec::new());
    archive.offer(Id(1), save(1000, &[1, 0], 9, Id(0)));
    (0..1000).for_each(|_| archive.tried(Id(1), 100));
    for id in 2..=107 {
        archive.offer(Id(id), save(1000 + id as i64, &[0, 1], 9, Id(0)));
        (0..id).for_each(|_| archive.tried(Id(id), 100));
    }
    archive.trim();
    assert_eq!(archive.saves().map(|(id, _)| id).collect::<Vec<_>>(), (1..=100).map(Id).collect::<Vec<_>>());
}
