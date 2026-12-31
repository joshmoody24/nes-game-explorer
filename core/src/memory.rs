//! Whether the memory this program may take is full: then a run holds fewer saves, instead of being killed.
#![forbid(unsafe_code)]
use std::fs::read_to_string;
use std::path::Path;

use anyhow::{Context, Result};

const STEPS: u64 = 64;

/// Bytes
pub struct Memory {
    pub allowed: u64,
    /// The most that was taken, when somebody has to go
    full_at: u64,
}

impl Memory {
    /// What the limits on its groups allow, and what is free now: so ask before the program takes much.
    pub fn new() -> Result<Self> {
        let groups = read_to_string("/proc/self/cgroup")?;
        let group = Path::new("/sys/fs/cgroup").join(groups.lines().find_map(|line| line.strip_prefix("0::/")).unwrap_or(""));
        let limits = group.ancestors().filter_map(|group| read_to_string(group.join("memory.max")).ok()?.trim().parse().ok());
        Ok(Self::of(limits.fold(told("/proc/meminfo", "MemAvailable:")?, u64::min)))
    }

    /// A quarter stays free: all saves played again at a start can take more than playing on does.
    fn of(allowed: u64) -> Self {
        Memory { allowed, full_at: allowed / 4 * 3 }
    }

    /// Whether somebody has to go; once for each step it grows. What the saves gone held is taken again by the next, not given back: only growing
    /// tells that too few went.
    pub fn is_full(&mut self) -> Result<bool> {
        Ok(self.took(told("/proc/self/status", "VmHWM:")?))
    }

    fn took(&mut self, most: u64) -> bool {
        let full = most >= self.full_at;
        if full {
            self.full_at = most + self.allowed / STEPS;
        }
        full
    }
}

/// The kernel's kilobytes behind name in a file, as bytes.
fn told(file: &str, name: &str) -> Result<u64> {
    let kilobytes = read_to_string(file)?.lines().find_map(|line| line.strip_prefix(name)?.split_whitespace().next()?.parse::<u64>().ok());
    Ok(1024 * kilobytes.with_context(|| format!("{file} has no {name}"))?)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn it_is_full_at_three_quarters_and_again_only_once_it_grew() {
        let mut memory = Memory::of(6400);
        assert_eq!([0, 4799, 4800, 4800, 4899, 4900, 4999, 6000, 6099, 6100].map(|most| memory.took(most)), [false, false, true, false, false, true, false, true, false, true]);
    }

    #[test]
    fn this_program_may_take_more_than_it_has() {
        let mut memory = Memory::new().unwrap();
        assert!(memory.allowed > 1 << 24 && !memory.is_full().unwrap());
        memory.full_at = 1 << 20;
        assert!(memory.is_full().unwrap() && !memory.is_full().unwrap());
    }
}
