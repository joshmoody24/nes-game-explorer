//! Lists of which many are the same: each different one is in memory once, for as long as somebody has it.
#![forbid(unsafe_code)]
use std::hash::Hash;
use std::sync::{Arc, Mutex};

use rustc_hash::{FxBuildHasher, FxHashSet};

pub struct Shared<T>(Mutex<Lists<T>>);

struct Lists<T> {
    lists: FxHashSet<Arc<[T]>>,
    /// How many there may be before those that nobody has any more go
    room: usize,
}

impl<T: Eq + Hash> Shared<T> {
    pub const fn new() -> Self {
        Shared(Mutex::new(Lists { lists: FxHashSet::with_hasher(FxBuildHasher), room: 1000 }))
    }

    /// This list, as whoever had the same before has it.
    pub fn once(&self, list: Vec<T>) -> Arc<[T]> {
        let mut all = self.0.lock().expect("a thread died");
        if let Some(same) = all.lists.get(&list[..]) {
            return same.clone();
        }
        if all.lists.len() >= all.room {
            all.lists.retain(|list| Arc::strong_count(list) > 1);
            all.room = all.room.max(2 * all.lists.len());
        }
        let list: Arc<[T]> = list.into();
        all.lists.insert(list.clone());
        list
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn equal_lists_are_one_and_one_that_nobody_has_goes() {
        let shared = Shared::new();
        let kept: Vec<Arc<[usize]>> = (0..1500).map(|k| shared.once(vec![k, 1])).collect();
        (0..100_000).for_each(|k| drop(shared.once(vec![k, 2])));
        assert!(kept.iter().enumerate().all(|(k, list)| list[..] == [k, 1] && Arc::ptr_eq(list, &shared.once(vec![k, 1]))));
        let all = shared.0.into_inner().unwrap();
        assert_eq!((all.lists.len(), all.room), (2000, 3000), "twice as many as somebody has, and all are looked through only when there is no room");
    }
}
