//! Random finds at a few places, held to what an archive promises.
use explorer_core::archive::{Archive, Save};
use explorer_core::choice::{weights, Choice};
use explorer_core::counts::{Entry, Hoard, Kind};
use explorer_core::dice::Dice;
use explorer_core::dreams::Boss;
use explorer_core::keep::Visit;
use explorer_core::log::Id;
use explorer_core::place::Place;
use proptest::prelude::*;

const KINDS: [Kind; 4] = [Kind::Item, Kind::Unsure, Kind::Supply, Kind::Proven];

fn hoard(kinds: &[usize]) -> Hoard {
    Hoard(kinds.iter().enumerate().map(|(byte, &kind)| Entry { byte: byte as u32, mask: 255, kind: KINDS[kind] }).collect())
}

fn save(place: i64, held: &[u8], length: u64, parent: Id) -> Save {
    let place = Place::Scroll { room: [place / 2, 0], cell: [place, 0], health: None };
    let visit = Visit { held: held.to_vec(), length };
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
        archive.trim(&[]);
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
        let (mut choice, mut dice) = (Choice::default(), Dice::new(&[seed]));
        for _ in 0..20 {
            prop_assert!(archive.get(choice.pick(&archive, &mut dice)).is_some());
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

/// What each place's saves weigh all told, whatever health they are kept by.
fn weighs(archive: &Archive) -> std::collections::BTreeMap<i64, u64> {
    let mut all = std::collections::BTreeMap::new();
    for ((_, save), weight) in archive.saves().zip(weights(archive)) {
        let Place::Scroll { cell: [x, _], .. } = save.place else { unreachable!() };
        *all.entry(x).or_default() += weight;
    }
    all
}

proptest! {
    /// Before, a false boss's room took half of all tries.
    #[test]
    fn a_place_split_by_a_health_weighs_what_it_would_unsplit(kinds in proptest::collection::vec(0..4usize, 5), offers in offers(), healths in 1..6u8) {
        let played = |healths: &[Option<(usize, u8)>]| {
            let mut archive = Archive::new(usize::MAX / 2);
            archive.rehoard(hoard(&kinds), Vec::new());
            for (k, (at, held, length, tried)) in offers.iter().enumerate() {
                let first = 10 * (k as u64 + 1);
                let healths = if *at == 0 { healths } else { &[None] };
                for (copy, &health) in healths.iter().enumerate() {
                    let mut save = save(*at, held, *length, Id(0));
                    let Place::Scroll { room, cell, .. } = save.place else { unreachable!() };
                    save.place = Place::Scroll { room, cell, health };
                    archive.offer(Id(first + copy as u64), save);
                }
                if *tried {
                    archive.tried(Id(first + k as u64 % healths.len() as u64), 100);
                }
            }
            archive
        };
        let split = played(&(0..healths).map(|left| Some((7, left))).collect::<Vec<_>>());
        let (whole, split, saves) = (weighs(&played(&[None])), weighs(&split), split.len() as u64);
        for (place, weight) in whole {
            prop_assert!(split[&place] <= weight.max(saves) && split[&place] + if place == 0 { saves } else { 0 } >= weight, "{place}: {weight} whole, {} split", split[&place]);
        }
    }

    #[test]
    fn a_boss_nobody_names_any_more_leaves_his_saves_at_the_plain_place(kinds in proptest::collection::vec(0..4usize, 5), offers in offers(), healths in proptest::collection::vec(proptest::option::of(0..4u8), 80), budget in 2..40usize) {
        let mut archive = Archive::new(budget);
        archive.rehoard(hoard(&kinds), Vec::new());
        for (k, ((place, held, length, _), health)) in offers.iter().zip(healths).enumerate() {
            let mut save = save(*place, held, *length, Id(0));
            let Place::Scroll { room, cell, .. } = save.place else { unreachable!() };
            save.place = Place::Scroll { room, cell, health: health.map(|left| (7, left)) };
            archive.offer(Id(k as u64 + 1), save);
            archive.trim(&[Boss { room, health: 7, death: Vec::new() }]);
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
