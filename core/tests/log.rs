//! A file cut anywhere gives back its whole records, and goes on from there.
use std::path::Path;

use explorer_core::dice::Dice;
use explorer_core::keep::Visit;
use explorer_core::log::{Id, Log, Packed, Packer, Reader, Record, SaveRecord, Tried};
use explorer_core::place::Place;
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

        let whole_file = std::fs::read(&path).unwrap();
        let mut damaged = whole_file.clone();
        damaged[(whole_file.len() as f64 * cut) as usize] ^= 1 << (whole_file.len() % 8);
        std::fs::write(&path, damaged).unwrap();
        prop_assert!(Reader::open(&path).unwrap().replay(|_, _| Ok(())).is_err());
        std::fs::write(&path, whole_file).unwrap();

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

fn save(state: Packed) -> Record {
    let place = Place::Scroll { room: [0, 0], cell: [0, 0] };
    Record::Save(SaveRecord { parent: Id(0), presses: Vec::new(), place, position: [0, 0], look: 0, visit: Visit { held: Vec::new(), left: Vec::new(), length: 1 }, style: Vec::new(), state })
}

#[test]
fn a_state_is_packed_against_an_earlier_one_where_that_halves_it() {
    let path = tempfile::NamedTempFile::new().unwrap().into_temp_path();
    let (mut log, reader) = Log::open(&path, |reader| Ok((0, reader.clone()))).unwrap();
    let mut dice = Dice::new(&[1]);
    let mut noise = |state: &[u8], bytes: usize| -> Vec<u8> { state.iter().enumerate().map(|(k, &byte)| if k < bytes { dice.below(256) as u8 } else { byte }).collect() };
    let first = noise(&[0; 9000], 9000);
    let (key, other) = (noise(&first, 2000), noise(&first, 2000));
    let near = noise(&key, 100);
    let mut packer = Packer::new(&first).unwrap();
    let mut put = |packed: &Packed| {
        let id = log.append(&save(packed.clone())).unwrap();
        log.flush().unwrap();
        id
    };

    let start = put(&packer.pack(&reader, None, &key).unwrap());
    let of_the_line = reader.key(start).unwrap();
    assert_eq!(of_the_line, Some(start));
    let packed = packer.pack(&reader, of_the_line, &near).unwrap();
    assert!(postcard::to_stdvec(&packed).unwrap().len() < 300);
    let next = put(&packed);
    assert_eq!(reader.key(next).unwrap(), Some(start), "a key's own line goes on with it");
    let strange = packer.pack(&reader, of_the_line, &other).unwrap();
    let after = put(&strange);
    assert_eq!(reader.key(after).unwrap(), Some(after), "where the key helps little the state is a key itself");
    for (packed, state) in [(&packed, &near), (&strange, &other)] {
        assert_eq!(&Packer::new(&first).unwrap().unpack(&reader, packed).unwrap(), state);
    }
}
