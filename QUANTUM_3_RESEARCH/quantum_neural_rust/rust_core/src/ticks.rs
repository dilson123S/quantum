use crate::validation::*;
pub struct Tape<'a> {
    pub t: &'a [i64],
    pub b: &'a [i64],
    pub a: &'a [i64],
}
impl Tape<'_> {
    pub fn valid(&self) -> bool {
        let n = self.t.len();
        n == self.a.len()
            && n == self.b.len()
            && ordered(self.t)
            && self
                .b
                .iter()
                .zip(self.a)
                .all(|(&b, &a)| b > 0 && b <= a && a <= 1_000_000_000)
    }
    pub fn at(&self, x: i64) -> usize {
        self.t.partition_point(|&v| v < x)
    }
    pub fn quote(&self, i: usize, wide: bool) -> (i64, i64) {
        let (b, a) = (self.b[i], self.a[i]);
        if !wide {
            return (b, a);
        }
        let e = (a - b + 1) / 2;
        (b - e / 2, a + (e - e / 2))
    }
}
