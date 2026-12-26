//! The run's own dice: SplitMix64 (Steele, Lea, Flood 2014; Vigna's splitmix64.c). Whole numbers only, so that Python throws the same.

const GAMMA: u64 = 0x9E37_79B9_7F4A_7C15;

fn mixed(mut z: u64) -> u64 {
    z = (z ^ z >> 30).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    z = (z ^ z >> 27).wrapping_mul(0x94D0_49BB_1331_11EB);
    z ^ z >> 31
}

pub struct Dice {
    state: u64,
}

impl Dice {
    /// Other seeds, other throws: such as the run's seed and the worker's number.
    pub fn new(seeds: &[i64]) -> Self {
        Dice { state: seeds.iter().fold(0, |state: u64, &seed| mixed(state.wrapping_add(seed as u64).wrapping_add(GAMMA))) }
    }

    /// 64 even bits.
    pub fn throw(&mut self) -> u64 {
        self.state = self.state.wrapping_add(GAMMA);
        mixed(self.state)
    }

    /// A whole number under n.
    pub fn below(&mut self, n: u64) -> u64 {
        ((u128::from(self.throw()) * u128::from(n)) >> 64) as u64
    }

    /// True this share of the time, a share from 0 to 1.
    pub fn chance(&mut self, share: f64) -> bool {
        ((self.throw() >> 11) as f64) * (1.0 / (1u64 << 53) as f64) < share
    }

    /// A position, each as often as its whole-number weight says: cumulative holds the weights' running sums.
    pub fn drawn(&mut self, cumulative: &[u64]) -> usize {
        let at = self.below(*cumulative.last().expect("nothing to draw from"));
        cumulative.partition_point(|&sum| sum <= at)
    }

    pub fn shuffle<T>(&mut self, things: &mut [T]) {
        for last in (1..things.len()).rev() {
            things.swap(last, self.below(last as u64 + 1) as usize);
        }
    }

    /// A bell curve around 0 in whole numbers (spread 4): the ones among 64 even bits, less 32.
    pub fn nudge(&mut self) -> i32 {
        self.throw().count_ones() as i32 - 32
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn throws(mut dice: Dice, n: usize) -> Vec<u64> {
        (0..n).map(|_| dice.throw()).collect()
    }

    #[test]
    fn throws_the_published_values() {
        let published = [6457827717110365317, 3203168211198807973, 9817491932198370423, 4593380528125082431, 16408922859458223821];
        assert_eq!(throws(Dice { state: 1234567 }, 5), published);
    }

    /// The values Python's dice are held to as well.
    #[test]
    fn throws_as_python() {
        assert_eq!(throws(Dice::new(&[3]), 3), [13604808898340030615, 10945051594806084850, 11681288890759070000]);
        assert_eq!(throws(Dice::new(&[3, 0]), 3), [6084141021458535187, 848501515627942889, 16862452455912575047]);
        assert_eq!(throws(Dice::new(&[5, 123, -7]), 3), [10282847211768543133, 7801647706768238497, 14449145648712100644]);
        let dice = &mut Dice::new(&[3, 1]);
        assert_eq!([0; 12].map(|_| dice.below(72)), [2, 10, 65, 16, 55, 34, 49, 13, 34, 51, 20, 11]);
        assert_eq!([0; 12].map(|_| dice.chance(0.9)), [true; 12]);
        assert_eq!([0; 12].map(|_| dice.drawn(&[1, 1, 5, 105])), [3; 12]);
        let mut things = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9];
        dice.shuffle(&mut things);
        assert_eq!(things, [7, 0, 9, 2, 3, 5, 4, 8, 1, 6]);
        assert_eq!([0; 12].map(|_| dice.nudge()), [1, -5, 7, 0, 0, -3, 4, 2, 1, 0, -3, 0]);
        assert_eq!(dice.throw(), 12486129086787143992);
    }
}
