//! lasts RUN THREADS TRUE,BYTES [no-walk]: of each byte the run holds for a supply or asks about, what is left after a walk and after lending; then goals and who goes, with the list as it is and without the false ones.
use std::{collections::{BTreeMap, BTreeSet}, path::{Path, PathBuf}, sync::{Arc}};

use anyhow::{Context, Result};
use explorer_core::{console::Console, counts::{candidates, Hoard, Kind}, dice::Dice, game::{self, buttons}, goals::Goal, lines::Id, place::{Camera, Point}, play::{even_odds, FRAMES_PER_STEP}, pool::{Game, Pool}, progress::progress, run, supplies, translate, turns::who_goes, world::World};

const HOLDERS: usize = 400;
const STEPS: usize = 400;

struct Walk { start: Vec<u8>, came: Vec<Vec<u8>>, won: Vec<bool> }

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let env = |name: &str| std::env::var_os(name).map(PathBuf::from).context(name.to_owned());
    let game = Game { core: env("QUICKNES_CORE")?, rom: env("ROM")?, pieces: None };
    let pieces = translate::made(&game.core, &game.rom, &game::enter(&mut Console::open(&game.core, &game.rom, None)?)?)?;
    let game = Game { pieces: Some(pieces), ..game };
    let (began, world) = run::read(Path::new(&args[1]), &game)?;
    let truly: BTreeSet<usize> = args[3].split(',').map(|byte| byte.parse()).collect::<Result<_, _>>()?;
    let pool = Pool::new(&game, args[2].parse()?, &began.first)?;
    pool.begin_anew([1, 0])?;
    let mut dice = Dice::new(&[1]);
    let proven = world.evidence.proven();
    let listed: BTreeSet<usize> = world.archive.hoard.supplies().collect();
    let asked: Vec<usize> = (&candidates(&world.tally, &world.pushed, &world.evidence.ask_again()) | &proven).into_iter().collect();
    println!("frames {}M, saves {}, rooms {}, dreams {}; listed {listed:?}, proven {proven:?}, asked about {asked:?}", world.frames / 1_000_000, world.archive.len(), world.rooms.len(), world.dreams.len());

    // WALK
    let mut ids: Vec<Id> = world.archive.saves().map(|(id, _)| id).collect();
    dice.shuffle(&mut ids);
    ids.truncate(40_000);
    let states = ids.iter().map(|&id| Ok(world.save(id)?.state.clone())).collect::<Result<Vec<_>>>()?;
    let of = asked.clone();
    let held = pool.map(states, move |player, state| { let state = player.packer.unpack(state)?; Ok(of.iter().map(|&byte| player.console.byte(&state, byte)).collect::<Vec<u8>>()) })?;
    let mut who = BTreeSet::new();
    for k in 0..asked.len() { who.extend(ids.iter().zip(&held).filter(|(_, held)| held[k] > 0).map(|(id, _)| *id).take(HOLDERS)); }
    let tasks = who.iter().map(|&id| { let save = world.save(id)?; Ok((save.state.clone(), save.position, dice.throw() as i64)) }).collect::<Result<Vec<_>>>()?;
    let (of, hoard, whereabouts) = (asked.clone(), world.archive.hoard.clone(), began.whereabouts);
    let walks = pool.map(tasks, move |player, (state, position, seed)| {
        let mut state = player.packer.unpack(state)?;
        let console = &mut player.console;
        console.load(&state)?;
        let mut camera = Camera::new(console, &state, *position);
        let read = |console: &Console, state: &[u8]| of.iter().map(|&byte| console.byte(state, byte)).collect::<Vec<u8>>();
        let items = |memory: &[u8]| hoard.0.iter().zip(hoard.held(memory)).filter(|(entry, _)| !entry.is_amount()).map(|(_, held)| held).collect::<Vec<u8>>();
        let (start, first) = (read(console, &state), items(&console.whole_memory(&state)));
        let room = |console: &Console, camera: &Camera, state: &[u8]| whereabouts.place(camera.position, camera.scroll, &console.whole_memory(state), &[]).room().filter(|_| camera.sure());
        let mut seen: Vec<Point> = room(console, &camera, &state).into_iter().collect();
        let (mut came, mut won) = (Vec::new(), Vec::new());
        for &press in &even_odds(&mut Dice::new(&[*seed]), STEPS) {
            console.hold(buttons(press), FRAMES_PER_STEP);
            console.save(&mut state)?;
            camera.step(console, &state);
            let Some(now) = room(console, &camera, &state) else { continue };
            if seen.is_empty() { seen.push(now); }
            if !seen.contains(&now) {
                seen.push(now);
                came.push(read(console, &state));
                won.push(items(&console.whole_memory(&state)).iter().zip(&first).any(|(is, was)| is > was));
                if came.len() == 3 { break }
            }
        }
        Ok(Walk { start, came, won })
    })?;
    println!("WALK: {} tries of {STEPS} steps at even odds\n| byte | true | tries that held some | room | came | brought | left of it | share | share of each try, mean | gained | of what went, in tries that won something listed |", walks.len());
    for (k, byte) in asked.iter().enumerate() {
        let held: Vec<&Walk> = walks.iter().filter(|walk| walk.start[k] > 0).collect();
        for room in 0..3 {
            let came: Vec<(u64, u64, bool)> = held.iter().filter(|walk| walk.came.len() > room).map(|walk| (walk.start[k].into(), walk.came[room][k].into(), walk.won[room])).collect();
            let sum = |of: &dyn Fn(&(u64, u64, bool)) -> u64| came.iter().map(of).sum::<u64>();
            let (brought, left) = (sum(&|one| one.0), sum(&|one| one.0.min(one.1)));
            let (went, won) = (brought - left, sum(&|one| if one.2 { one.0.saturating_sub(one.1) } else { 0 }));
            let each = came.iter().map(|one| one.0.min(one.1) as f64 / one.0 as f64).sum::<f64>() / came.len().max(1) as f64;
            println!("| {byte} | {} | {} | {} | {} | {brought} | {left} | {:.2} | {each:.2} | {} | {won} of {went} |", truly.contains(byte), held.len(), room + 1, came.len(), left as f64 / brought.max(1) as f64, sum(&|one| one.1.saturating_sub(one.0)));
        }
    }
    println!("rooms come to: {:?}", walks.iter().fold([0; 4], |mut all, walk| { all[walk.came.len()] += 1; all }));

    // LENT, as the program asks
    let answers = supplies::ask(&pool, began.whereabouts, &world, &asked, &mut dice)?;
    let log = std::mem::take(&mut *supplies::LOG.lock().unwrap());
    println!("LENT\n| byte | true | listed | moments | a switch spends it | less is worse, same, better | lent the same | lent more, more at the end | of these both listen | much at the end | little | by evidence before |");
    for (byte, odds, _) in &answers {
        let its: Vec<_> = log.iter().filter(|one| one.0 == *byte).collect();
        let lent: Vec<_> = its.iter().filter(|one| one.3 > one.2).collect();
        let more = lent.iter().filter(|one| one.8 > one.7).count();
        let both = lent.iter().filter(|one| one.6 == [true; 2]).collect::<Vec<_>>();
        let is = |odds: i64| its.iter().filter(|one| one.5 == odds).count();
        let mean = |of: &dyn Fn(&(usize, u8, u8, u8, bool, i64, [bool; 2], u8, u8)) -> u8| lent.iter().map(|one| f64::from(of(one))).sum::<f64>() / lent.len().max(1) as f64;
        println!("| {byte} | {} | {} | {} | {} | {}, {}, {} | {} | {more} of {} | {} of {} | {:.1} of {:.1} | {:.1} of {:.1} | {} |", truly.contains(byte), listed.contains(byte), odds.len(), its.iter().filter(|one| one.4).count(), is(1833), is(-560), is(-1386),
            its.len() - lent.len(), lent.len(), both.iter().filter(|one| one.8 > one.7).count(), both.len(), mean(&|one| one.8), mean(&|one| one.3), mean(&|one| one.7), mean(&|one| one.2), world.evidence.told(*byte));
    }

    // GOALS
    let falsely: Vec<usize> = listed.difference(&truly).copied().collect();
    tell_goals("AS IT IS", &world, &falsely, &mut dice);
    let world = without(world, &falsely, &pool)?;
    tell_goals("WITHOUT THE FALSE", &world, &falsely, &mut dice);
    Ok(())
}

fn without(mut world: World, falsely: &[usize], pool: &Pool) -> Result<World> {
    world.evidence.strike(falsely);
    for _ in 0..2 { // what is told beside the list follows from the goals
        let hoard: Hoard = world.worth_holding(&world.evidence);
        let (known, its) = (hoard.0.iter().map(|entry| world.archive.hoard.told_by(entry)).collect::<Vec<_>>(), Arc::new(hoard.clone()));
        let saves: Vec<_> = world.archive.saves().map(|(_, save)| (save.state.clone(), save.visit.held.clone())).collect();
        let held = pool.map(saves, move |player, (state, held)| {
            let read = if known.iter().all(Option::is_some) { vec![0; its.0.len()] } else { its.held(&player.console.whole_memory(&player.packer.unpack(state)?)) };
            Ok(known.iter().enumerate().map(|(k, known)| known.map_or(read[k], |was| held[was])).collect::<Arc<[u8]>>())
        })?;
        world.judged(world.evidence.clone(), Some((hoard, held)));
    }
    Ok(world)
}

fn tell_goals(title: &str, world: &World, falsely: &[usize], dice: &mut Dice) {
    let hoard = &world.archive.hoard;
    let supplies: Vec<usize> = hoard.of(Kind::Proven).collect();
    println!("GOALS {title}: false {falsely:?}, supplies {:?}", supplies.iter().map(|&k| hoard.0[k].byte).collect::<Vec<_>>());
    let mut going = who_goes(world);
    let all = progress(world, &going);
    let asks_false = all.iter().filter(|one| one.needs.iter().any(|need| matches!(need.goal, Goal::Hold { what, .. } if falsely.contains(&what.byte) && what.is_amount()))).count();
    println!("{} goals, {asks_false} ask for a false one", all.len());
    for (one, toward) in all.iter().zip(&mut going) {
        let amounts: Vec<String> = one.needs.iter().filter_map(|need| if let Goal::Hold { what, least, .. } = need.goal { Some(if what.is_amount() { format!("{least} of {}", what.byte) } else { format!("{}&{}", what.byte, what.mask) }) } else { None }).collect();
        let (mut sent, mut prices, mut fetch, mut picks) = (BTreeMap::<Point, usize>::new(), Vec::new(), BTreeMap::<String, usize>::new(), 0);
        for _ in 0..400 {
            let Some((id, aim)) = toward.pick(world, dice) else { break };
            picks += 1;
            if let Some(room) = world.save(id).ok().and_then(|save| save.place.room()) { *sent.entry(room).or_default() += 1; }
            *fetch.entry(aim.first.map_or("on to it".into(), |(byte, bits)| format!("first {byte}&{bits}"))).or_default() += 1;
            if let explorer_core::goals::Sent::Nearest { price, .. } = aim.sent { prices.push(price); }
        }
        prices.sort_unstable();
        let mut sent: Vec<_> = sent.into_iter().map(|(room, times)| (times, room)).collect();
        sent.sort_unstable_by(|a, b| b.cmp(a));
        println!("  {:?} doors {:?} takes {}\n     foremost {:?}\n     400 picks: {picks}, median price {:?}; does first {fetch:?}; from {:?}", one.goal, one.ways.iter().map(|way| way.room).collect::<Vec<_>>(), amounts.join(", "),
            one.foremost.as_ref().map(|saver| (saver.id.0, saver.room, saver.price)), prices.get(prices.len() / 2), &sent[..sent.len().min(6)]);
    }
}

