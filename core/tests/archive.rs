//! Random finds at a few places, held to what an archive promises.
use explorer_core::archive::{Archive, Save};
use explorer_core::choice::{weights, Choice};
use explorer_core::counts::{Entry, Hoard, Kind};
use explorer_core::dice::Dice;
use explorer_core::dreams::{Boss, Move};
use explorer_core::keep::Visit;
use explorer_core::lines::Id;
use explorer_core::packed::Packed;
use explorer_core::place::Place;
use explorer_core::world::World;
use proptest::prelude::*;

const KINDS: [Kind; 4] = [Kind::Item, Kind::Unsure, Kind::Supply, Kind::Proven];

fn hoard(kinds: &[usize]) -> Hoard {
    Hoard(kinds.iter().enumerate().map(|(byte, &kind)| Entry { byte: byte as u32, mask: 255, kind: KINDS[kind] }).collect())
}

fn save(place: i64, held: &[u8], length: u64, parent: Id) -> Save {
    let place = Place::Scroll { room: [place / 2, 0], cell: [place, 0], health: None };
    let visit = Visit { held: held.to_vec(), length };
    Save { place, visit, parent, position: [0, 0], look: length as i64 % 3, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(0), before: None, came_in: None, state: Packed::default() }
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
            archive.tried(id, Some([0, 0]), 100, false);
        }
        archive.trim(&[], id);
    }
    archive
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
        let held = archive.compared().values().map(|visit| visit.held.iter().rev().copied().collect()).collect();
        archive.rehoard(hoard(&others), held);
        prop_assert_eq!(beaten(&archive), 0);
    }

    /// What was once held at a place somebody there still holds, or more: of the items, and of the proven supplies all told by whoever has as many items.
    #[test]
    fn no_item_is_lost(kinds in proptest::collection::vec(0..4usize, 5), offers in offers()) {
        let archive = filled(&kinds, &offers, usize::MAX / 2);
        for (place, held, ..) in &offers {
            let at = save(*place, held, 0, Id(0)).place;
            prop_assert!(archive.visits(&at).iter().any(|visit| archive.hoard.has_every_item_of(&visit.held, held)));
            let healthiest = archive.visits(&at).iter().map(|visit| archive.hoard.health(&visit.held)[..2].to_vec()).max();
            prop_assert!(healthiest >= Some(archive.hoard.health(held)[..2].to_vec()));
        }
    }

    /// Whoever held as much of nothing less than what others there hold is there still, awake or asleep, and nobody sleeps in vain.
    #[test]
    fn nobody_is_dropped_but_for_one_who_holds_as_much(kinds in proptest::collection::vec(0..4usize, 5), others in proptest::collection::vec(0..4usize, 5), offers in offers()) {
        let mut archive = filled(&kinds, &offers, usize::MAX / 2);
        let (mut there, mut all) = (archive.compared(), offers.iter().map(|(place, held, ..)| (save(*place, held, 0, Id(0)).place, held.clone())).collect::<Vec<_>>());
        for again in [false, true] {
            if again {
                all = archive.with_sleepers().map(|(_, save)| (save.place, save.visit.held.iter().rev().copied().collect())).collect();
                let held = there.values().map(|visit| visit.held.iter().rev().copied().collect()).collect();
                archive.rehoard(hoard(&others), held);
                there = archive.compared();
            }
            let kept: Vec<_> = archive.with_sleepers().map(|(id, save)| (id, save.place, save.visit.held.clone())).collect();
            prop_assert_eq!(there.len(), kept.len());
            for (place, held) in &all {
                prop_assert!(kept.iter().any(|(_, at, its)| at == place && archive.hoard.covers(its, held)));
            }
            for (id, place, held) in kept.iter().filter(|(id, ..)| archive.get(*id).is_none()) {
                prop_assert!(!kept.iter().any(|(other, at, its)| other != id && at == place && archive.hoard.covers(its, held)));
            }
        }
    }

    /// Beside the healthiest stays one who opened the door (the second byte: open or not), if any did.
    #[test]
    fn an_opener_stays(offers in offers()) {
        let offers: Vec<Offer> = offers.into_iter().map(|(place, mut held, length, tried)| { held[1] &= 1; (place, held, length, tried) }).collect();
        let archive = filled(&[0, 1, 3, 3, 3], &offers, usize::MAX / 2);
        for place in 0..4 {
            let visits = archive.visits(&save(place, &[0; 5], 0, Id(0)).place);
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
        let known: Vec<_> = archive.compared().into_iter().map(|(id, visit)| (id, visit.clone())).collect();
        let pruned: Vec<_> = known.into_iter().filter(|(id, _)| archive.find(*id).is_none()).collect();
        for (id, visit) in pruned {
            let place = offers[id.0 as usize - 1].0;
            prop_assert!(!archive.offer(Id(1000 + id.0), save(place, &visit.held, visit.length, Id(0))));
        }
    }

    #[test]
    fn choice_draws_live_saves_by_weight(offers in offers(), seed: i64) {
        let archive = filled(&[0, 1, 2, 3, 3], &offers, 1000);
        prop_assert!(archive.with_sleepers().map(|(_, save)| weights(&archive)(save)).all(|weight| weight >= 1));
        let mut world = World::new(Vec::new(), &[], 1000);
        world.archive = archive;
        let (mut choice, mut dice) = (Choice::new(1), Dice::new(&[seed]));
        for _ in 0..20 {
            prop_assert!(world.archive.get(choice.pick(&world, &mut dice).0).is_some());
        }
    }
}

#[test]
fn a_start_whose_finds_are_still_to_come_isnt_given_up_and_its_room_counts_after_it_is_gone() {
    let mut archive = Archive::new(1);
    archive.rehoard(hoard(&[]), Vec::new());
    (1..=3).for_each(|k| assert!(archive.offer(Id(k), save(k as i64, &[], 3, Id(0)))));
    (0..9).for_each(|_| archive.tried(Id(2), Some([0, 0]), 10, false));
    archive.trim(&[], Id(2));
    assert!(archive.get(Id(2)).is_some());
    assert!(archive.offer(Id(4), save(4, &[], 3, Id(2))));
    archive.trim(&[], Id(0));
    assert!(archive.get(Id(2)).is_none());
    archive.tried(Id(2), Some([0, 0]), 10, false);
    assert_eq!(archive.played[&[0, 0]], 100);
}

#[test]
fn a_new_item_makes_old_ground_young_and_tries_start_anew() {
    let mut archive = Archive::new(100);
    archive.rehoard(hoard(&[0, 3]), Vec::new());
    archive.offer(Id(1), save(0, &[0, 5], 3, Id(0)));
    archive.offer(Id(2), save(1, &[0, 5], 3, Id(0)));
    (0..9).for_each(|_| archive.tried(Id(1), Some([0, 0]), 10, false));
    archive.offer(Id(3), save(0, &[0, 7], 3, Id(1)));
    let better = archive.get(Id(3)).unwrap();
    assert_eq!((better.tries, better.ground), (9, Id(1)));
    archive.offer(Id(4), save(0, &[1, 1], 3, Id(3)));
    let with_item = archive.get(Id(4)).unwrap();
    assert_eq!((with_item.tries, with_item.ground), (0, Id(4)));
    assert!(archive.get(Id(3)).is_none());
}

proptest! {
    #[test]
    fn a_boss_nobody_names_any_more_leaves_his_saves_at_the_plain_place(kinds in proptest::collection::vec(0..4usize, 5), offers in offers(), healths in proptest::collection::vec(proptest::option::of(0..4u8), 80), budget in 2..40usize) {
        let mut archive = Archive::new(budget);
        archive.rehoard(hoard(&kinds), Vec::new());
        for (k, ((place, held, length, _), health)) in offers.iter().zip(healths).enumerate() {
            let mut save = save(*place, held, *length, Id(0));
            let Place::Scroll { room, cell, .. } = save.place else { unreachable!() };
            save.place = Place::Scroll { room, cell, health: health.map(|left| (Move::down(7), left)) };
            archive.offer(Id(k as u64 + 1), save);
            archive.trim(&[Boss { room, health: Move::down(7), death: Vec::new(), signs: Vec::new() }], Id(0));
        }
        let had: Vec<Save> = archive.saves().map(|(_, save)| save.clone()).collect();
        prop_assert!(archive.split_by_bosses() > 0 || had.iter().all(|save| save.place == save.place.without_health()));
        archive.forget_bosses(&[]);
        prop_assert_eq!(archive.split_by_bosses(), 0);
        prop_assert_eq!(archive.saves().map(|(_, save)| save.place).collect::<rustc_hash::FxHashSet<_>>(), had.iter().map(|save| save.place.without_health()).collect());
        prop_assert_eq!(beaten(&archive), 0);
        for save in had {
            let there = archive.visits(&save.place.without_health());
            prop_assert!(there.iter().any(|visit| archive.hoard.has_every_item_of(&visit.held, &save.visit.held)));
        }
        let plain = archive.saves().all(|(_, save)| save.place == save.place.without_health());
        prop_assert!(plain);
    }
}
