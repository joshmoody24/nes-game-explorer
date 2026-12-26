//! A file cut anywhere gives back its whole records, and goes on from there.
use std::path::Path;

use explorer_core::log::{Id, Log, Reader, Record, Tried};
use proptest::prelude::*;

fn told(path: &Path) -> (Vec<(Id, Record)>, u64) {
    let mut records = Vec::new();
    let whole = Reader::open(path).unwrap().replay(|id, record| { records.push((id, record)); Ok(()) }).unwrap();
    (records, whole)
}

proptest! {
    #[test]
    fn a_file_cut_anywhere_keeps_its_whole_records(presses in proptest::collection::vec(0..300u32, 1..20), cut in 0.0..1.0f64) {
        let path = std::env::temp_dir().join(format!("cut-{}.log", std::process::id()));
        let _ = std::fs::remove_file(&path);
        let record = |byte: &u32| Record::Tried(Tried { frames: u64::from(*byte), in_play: vec![*byte; *byte as usize], ..Tried::default() });
        let (mut log, ()) = Log::open(&path, |_| Ok((0, ()))).unwrap();
        prop_assert!(Log::open(&path, |_| -> anyhow::Result<(u64, ())> { panic!("read while another writes") }).is_err(), "two may write it");
        let written: Vec<(Id, Record)> = presses.iter().map(|byte| (log.append(&record(byte)).unwrap(), record(byte))).collect();
        log.flush().unwrap();
        drop(log);
        prop_assert_eq!(&told(&path).0, &written);

        let kept = (std::fs::metadata(&path).unwrap().len() as f64 * cut) as u64;
        std::fs::OpenOptions::new().write(true).open(&path).unwrap().set_len(kept).unwrap();
        let (records, whole) = told(&path);
        prop_assert_eq!(&records[..], &written[..records.len()]);
        prop_assert!(whole <= kept);

        let (mut log, ()) = Log::open(&path, |_| Ok((whole, ()))).unwrap();
        let added = log.append(&record(&7)).unwrap();
        log.flush().unwrap();
        prop_assert_eq!(told(&path).0.pop(), Some((added, record(&7))));
        prop_assert_eq!(Reader::open(&path).unwrap().record(added).unwrap(), record(&7));
    }
}
