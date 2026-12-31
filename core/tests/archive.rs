//! Random finds at a few places, held to what an archive promises.
use explorer_core::archive::{Archive, Save};
use explorer_core::choice::{weights, Choice};
use explorer_core::counts::{Entry, Hoard, Kind, SURE};
use explorer_core::dice::Dice;
use explorer_core::dreams::Move;
use explorer_core::keep::Visit;
use explorer_core::lines::Id;
use explorer_core::packed::Packed;
use explorer_core::place::Place;
use explorer_core::world::World;
use proptest::prelude::*;

const KINDS: [Kind; 4] = [Kind::Item, Kind::Proven, Kind::Down, Kind::Won];

fn hoard(kinds: &[usize]) -> Hoard {
    Hoard(kinds.iter().enumerate().map(|(byte, &kind)| Entry { byte, mask: 255, kind: KINDS[kind] }).collect())
}

fn save(place: i64, held: &[u8], length: u64, parent: Id) -> Save {
    let place = Place::Scroll { room: [place / 2, 0], cell: [place, 0], pushed: None };
    let visit = Visit { held: held.into(), length };
    Save { place, visit, parent, position: [0, 0], look: Some(length as i64 % 3), at: 0, tries: 0, ground: Id(0), before: None, came_in: None, gave: Default::default(), state: Packed::default() }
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
            archive.tried(id, Some([0, 0]), 100);
        }
        archive.trim(id);
    }
    archive
}

fn kinds() -> impl Strategy<Value = Vec<usize>> {
    proptest::collection::vec(0..KINDS.len(), 5)
}

/// Pairs of live saves at one place of which the first makes the second unnecessary.
fn unnecessary(archive: &Archive) -> usize {
    let saves: Vec<_> = archive.saves().collect();
    let pairs = saves.iter().flat_map(|a| saves.iter().map(move |b| (a, b)));
    pairs.filter(|(a, b)| a.0 != b.0 && a.1.place == b.1.place && a.1.visit.replaces(&b.1.visit, &archive.hoard)).count()
}

/// Whether somebody at the place holds as much of all that surely counts.
fn is_covered(archive: &Archive, place: &Place, held: &[u8]) -> bool {
    archive.saves().any(|(_, save)| save.place == *place && archive.hoard.covers(&save.visit.held, held, SURE))
}

fn foremost(archive: &Archive) -> Vec<Id> {
    archive.foremost().map(|(id, _)| id).collect()
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(2000))]
    #[test]
    fn nobody_kept_is_unnecessary_at_its_place(kinds in kinds(), others in kinds(), offers in offers(), budget in 2..40usize) {
        let mut archive = filled(&kinds, &offers, budget);
        prop_assert!(archive.len() <= budget + budget / 16);
        prop_assert_eq!(unnecessary(&archive), 0);
        let mut anew = archive.clone();
        anew.rehoard(archive.hoard.clone(), archive.saves().map(|(_, save)| save.visit.held.clone()).collect());
        prop_assert_eq!(foremost(&archive), foremost(&anew));
        prop_assert!(foremost(&archive).is_sorted());
        prop_assert_eq!(foremost(&archive).len(), archive.saves().map(|(_, save)| save.place).collect::<std::collections::HashSet<_>>().len());
        let held = archive.saves().map(|(_, save)| save.visit.held.iter().rev().copied().collect()).collect();
        archive.rehoard(hoard(&others), held);
        prop_assert_eq!(unnecessary(&archive), 0);
    }

    /// Whoever held more of something that counts than each of the others there is there still.
    #[test]
    fn nobody_is_dropped_but_for_one_who_holds_as_much(kinds in kinds(), others in kinds(), offers in offers()) {
        let mut archive = filled(&kinds, &offers, usize::MAX / 2);
        for (place, held, ..) in &offers {
            prop_assert!(is_covered(&archive, &save(*place, held, 0, Id(0)).place, held));
        }
        let turned: Vec<(Place, Vec<u8>)> = archive.saves().map(|(_, save)| (save.place, save.visit.held.iter().rev().copied().collect())).collect();
        archive.rehoard(hoard(&others), turned.iter().map(|(_, held)| held[..].into()).collect());
        for (place, held) in &turned {
            prop_assert!(is_covered(&archive, place, held));
        }
    }

    #[test]
    fn whoever_goes_for_want_of_room_leaves_somebody_who_holds_as_much_while_all_such_have_room(kinds in kinds(), offers in offers(), budget in 1..40usize) {
        let mut archive = Archive::new(budget);
        archive.rehoard(hoard(&kinds), Vec::new());
        (1..).zip(&offers).for_each(|(id, (place, held, length, _))| { archive.offer(Id(id), save(*place, held, *length, Id(0))); });
        let covers = |one: &[u8], other: &[u8]| hoard(&kinds).covers(one, other, SURE);
        let had: Vec<_> = archive.saves().map(|(_, save)| save.visit.held.clone()).collect();
        let sole = had.iter().enumerate().filter(|(k, one)| had.iter().enumerate().all(|(other, its)| other == *k || !covers(its, one) || covers(one, its) && *k < other)).count();
        archive.trim(Id(0));
        prop_assert_eq!(archive.crowded_out as usize, had.len() - archive.len());
        let is_left = |held: &[u8]| archive.saves().any(|(_, save)| covers(&save.visit.held, held));
        prop_assert!(sole > budget || had.iter().all(|held| is_left(held)));
    }

    #[test]
    fn tries_go_on_from_nobody_but_who_had_all_her_items(kinds in kinds(), offers in offers()) {
        let mut archive = filled(&kinds, &[], usize::MAX / 2);
        for (k, (place, held, length, _)) in offers.iter().enumerate() {
            let id = Id(k as u64 + 1);
            let had_hers = |(at, its, ..): &Offer| at == place && (0..5).all(|k| kinds[k] != 0 || its[k] >= held[k]);
            prop_assert!(!archive.offer(id, save(*place, held, *length, Id(0))) || archive.find(id).unwrap().tries == 0 || offers[..k].iter().any(had_hers));
            archive.tried(id, None, 1);
        }
    }

    #[test]
    fn choice_draws_live_saves_by_weight(offers in offers(), seed: i64) {
        let archive = filled(&[0, 0, 1, 1, 1], &offers, 1000);
        let weight = weights(&archive.foremost().collect::<Vec<_>>());
        prop_assert!(archive.saves().all(|(_, save)| weight(save) >= 1));
        let mut world = World::new(Vec::new(), &[], 1000);
        world.archive = archive;
        let (mut choice, mut dice) = (Choice::new(1), Dice::new(&[seed]));
        for _ in 0..20 {
            prop_assert!(world.archive.find(choice.pick(&world, &mut dice).0).is_some());
        }
    }
}

#[test]
fn a_start_whose_finds_are_still_to_come_isnt_given_up_and_its_room_counts_after_it_is_gone() {
    let mut archive = Archive::new(1);
    archive.rehoard(hoard(&[]), Vec::new());
    (1..=3).for_each(|k| assert!(archive.offer(Id(k), save(k as i64, &[], 3, Id(0)))));
    (0..9).for_each(|_| archive.tried(Id(2), Some([0, 0]), 10));
    archive.trim(Id(2));
    assert!(archive.find(Id(2)).is_some());
    assert!(archive.offer(Id(4), save(4, &[], 3, Id(2))));
    archive.trim(Id(0));
    assert!(archive.find(Id(2)).is_none());
    archive.tried(Id(2), Some([0, 0]), 10);
    assert_eq!(archive.played[&[0, 0]], 100);
}

#[test]
fn a_new_item_makes_old_ground_young_and_tries_start_anew() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 1]), Vec::new());
    archive.offer(Id(1), save(0, &[0, 5], 3, Id(0)));
    archive.offer(Id(2), save(1, &[0, 5], 3, Id(0)));
    (0..9).for_each(|_| archive.tried(Id(1), Some([0, 0]), 10));
    archive.offer(Id(3), save(0, &[0, 7], 3, Id(1)));
    let tries = |archive: &Archive, id: u64| archive.find(Id(id)).map(|save| (save.tries, save.ground));
    assert_eq!((tries(&archive, 3), tries(&archive, 1)), (Some((9, Id(1))), None));
    archive.offer(Id(4), save(0, &[1, 1], 3, Id(3)));
    assert_eq!(tries(&archive, 4), Some((0, Id(4))));
    archive.tried(Id(3), Some([0, 0]), 10);
    archive.offer(Id(5), save(0, &[1, 2], 3, Id(4)));
    archive.offer(Id(6), save(0, &[0, 8], 3, Id(3)));
    assert_eq!([5, 6, 2].map(|id| tries(&archive, id).unwrap().0), [1, 10, 0], "a try counts for all who stand there, and who comes begins with what was tried there with her items");
}

/// Else a line that carries something somewhere ends where others are better off.
#[test]
fn who_has_more_of_anything_that_counts_stays_beside_the_better() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[1, 1]), Vec::new());
    let offers = [(1, [90, 0], 3, true), (2, [10, 5], 9, true), (3, [90, 4], 9, true), (4, [10, 5], 9, false), (5, [10, 5], 8, true), (6, [99, 9], 99, true)];
    let living: Vec<Vec<u64>> = offers.iter().map(|&(id, held, length, stays)| {
        assert_eq!(archive.offer(Id(id), save(0, &held, length, Id(0))), stays, "{id}");
        archive.saves().map(|(id, _)| id.0).collect()
    }).collect();
    assert_eq!(living[2..], [vec![2, 3], vec![2, 3], vec![3, 5], vec![6]], "more by a longer way is better, as much only by one no longer");
}

#[test]
fn one_save_a_place_is_foremost_by_what_stays_then_by_being_ahead_in_most_amounts_then_by_the_shorter_way() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 1, 1, 1]), Vec::new());
    let offers = [(0, [0, 90, 9, 9], 3), (0, [1, 2, 3, 0], 9), (1, [0, 90, 1, 1], 3), (1, [0, 5, 2, 2], 9), (2, [0, 90, 1, 1], 9), (2, [0, 5, 2, 1], 8)];
    for (id, (place, held, length)) in (1..).zip(offers) {
        assert!(archive.offer(Id(id), save(place, &held, length, Id(0))));
    }
    assert_eq!(foremost(&archive), [2, 4, 6].map(Id));
}

proptest! {
    #[test]
    fn a_number_that_counts_no_more_leaves_its_saves_at_the_plain_place(kinds in kinds(), offers in offers(), lefts in proptest::collection::vec(proptest::option::of(0..4u8), 80), budget in 2..40usize) {
        let mut archive = Archive::new(budget);
        archive.rehoard(hoard(&kinds), Vec::new());
        for (k, ((place, held, length, _), left)) in offers.iter().zip(lefts).enumerate() {
            let mut save = save(*place, held, *length, Id(0));
            let Place::Scroll { room, cell, .. } = save.place else { unreachable!() };
            save.place = Place::Scroll { room, cell, pushed: left.map(|left| (Move::down(7), left)) };
            archive.offer(Id(k as u64 + 1), save);
            archive.trim(Id(0));
        }
        let had: Vec<Save> = archive.saves().map(|(_, save)| save.clone()).collect();
        prop_assert!(archive.split_by_numbers() > 0 || had.iter().all(|save| save.place == save.place.plain()));
        archive.forget_pushed(&[]);
        prop_assert_eq!(archive.split_by_numbers(), 0);
        prop_assert_eq!(archive.saves().map(|(_, save)| save.place).collect::<rustc_hash::FxHashSet<_>>(), had.iter().map(|save| save.place.plain()).collect());
        prop_assert_eq!(unnecessary(&archive), 0);
        for save in had {
            prop_assert!(is_covered(&archive, &save.place.plain(), &save.visit.held));
        }
        let plain = archive.saves().all(|(_, save)| save.place == save.place.plain());
        prop_assert!(plain);
        let mut reread: Archive = rmp_serde::from_slice(&rmp_serde::to_vec_named(&archive).unwrap()).unwrap();
        reread.give_places();
        prop_assert_eq!(foremost(&archive), foremost(&reread));
    }
}
