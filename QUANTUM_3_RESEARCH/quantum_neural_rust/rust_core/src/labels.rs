use crate::ticks::Tape;
pub fn horizons(q: &Tape, t: i64) -> [f64; 4] {
    let i = q.t.partition_point(|&u| u < t);
    let mut r = [f64::NAN; 4];
    if i == 0 || t - q.t[i - 1] > 5000 {
        return r;
    }
    let m = (q.a[i - 1] + q.b[i - 1]) as f64;
    let mut j = i;
    for (k, h) in [15, 30, 60, 90].iter().enumerate() {
        let end = t + h * 60000;
        while j < q.t.len() && q.t[j] < end {
            if q.t[j] - q.t[j - 1] > 60000 {
                return r;
            }
            j += 1
        }
        if end - q.t[j - 1] <= 5000 {
            r[k] = (((q.a[j - 1] + q.b[j - 1]) as f64) / m).ln();
        }
    }
    r
}
