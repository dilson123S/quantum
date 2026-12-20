use crate::{costs, labels, ticks::Tape, types::*};
pub type Row = [f64; 23];
// Input: request, side, absolute SL/TP, expiry, fee, latency, widen, slip, omit, relative ticks, level, reference risk, reference time, reference TP distance
pub fn resolve(q: &Tape, r: &[f64], extra: bool) -> Row {
    let mut o = [f64::NAN; 23];
    o[0] = 0.;
    let t = TimestampMillis(r[0] as i64);
    let s = r[1] as i64;
    let wide = r[7] > 0.;
    let slip = r[8] as i64;
    let j = q.at(t.0 + r[6] as i64) + r[9] as usize;
    if j >= q.t.len() || q.t[j] > t.0 + r[6] as i64 + 5000 || q.t[j] >= r[4] as i64 {
        return o;
    }
    let (b, a) = q.quote(j, wide);
    let p = PriceTicks((if s == 1 { a } else { b }) + s * slip);
    let d = r[10] as i64;
    let (sl, tp) = if d > 0 {
        (
            p.0 - s * d,
            p.0 + s
                * (if r[14] > 0. {
                    r[14] as i64
                } else {
                    (3 * d + 1) / 2
                }),
        )
    } else {
        (r[2] as i64, r[3] as i64)
    };
    let dist = s * (p.0 - sl);
    let ref_d = PriceDistance(if r[12] > 0. { r[12] as i64 } else { dist });
    let y = if s == 1 { b } else { a };
    o[1..7].copy_from_slice(&[
        q.t[j] as f64,
        p.0 as f64,
        sl as f64,
        tp as f64,
        b as f64,
        a as f64,
    ]);
    if dist <= 0
        || s * (tp - p.0) <= 0
        || s * (y - sl) < r[11] as i64
        || s * (tp - y) < r[11] as i64
    {
        o[0] = -1.;
        return o;
    }
    if r[13] > 0. {
        for h in q.at(r[13] as i64)..j {
            let (x, z) = q.quote(h, wide);
            let v = if s == 1 { x } else { z };
            if s * (v - sl) <= 0 || s * (tp - v) <= 0 {
                o[0] = -3.;
                return o;
            }
        }
    }
    let (mut pos, mut neg) = (0, 0);
    for i in j..q.t.len() {
        if i > j && q.t[i] - q.t[i - 1] > 60000 {
            break;
        }
        let (l, h) = q.quote(i, wide);
        let v = if s == 1 { l } else { h };
        let path = s * (v - p.0);
        pos = pos.max(path);
        neg = neg.min(path);
        let why = if s * (v - sl) <= 0 {
            1
        } else if s * (tp - v) <= 0 {
            2
        } else if q.t[i] >= r[4] as i64 {
            3
        } else {
            continue;
        };
        let x = PriceTicks((if why == 2 { tp } else { v }) - s * slip);
        let gross = (s * (l + h - b - a)) as f64 * 0.5;
        let sp = (a - b + h - l) as f64 * 0.5;
        let cap = if why == 2 { (s * (v - tp)) as f64 } else { 0. };
        let net = costs::net(s, p, x, r[5], ref_d).0;
        let den = ref_d.0 as f64;
        o[0] = why as f64;
        o[7..19].copy_from_slice(&[
            q.t[i] as f64,
            x.0 as f64,
            l as f64,
            h as f64,
            gross,
            sp,
            cap,
            net,
            pos as f64 / den,
            -neg as f64 / den,
            (q.t[i] - q.t[j]) as f64,
            den,
        ]);
        if extra {
            o[19..].copy_from_slice(&labels::horizons(q, t.0))
        }
        return o;
    }
    o[0] = -2.;
    o
}
