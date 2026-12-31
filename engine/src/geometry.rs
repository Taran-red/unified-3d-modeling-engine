//! Triangles, and where a straight line is inside the solid they enclose.
pub type V = [f64; 3];

pub fn sub(a: V, b: V) -> V { [a[0] - b[0], a[1] - b[1], a[2] - b[2]] }
pub fn add(a: V, b: V) -> V { [a[0] + b[0], a[1] + b[1], a[2] + b[2]] }
pub fn mul(a: V, s: f64) -> V { [a[0] * s, a[1] * s, a[2] * s] }
pub fn dot(a: V, b: V) -> f64 { a[0] * b[0] + a[1] * b[1] + a[2] * b[2] }
pub fn cross(a: V, b: V) -> V { [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]] }
pub fn norm(a: V) -> f64 { dot(a, a).sqrt() }

#[derive(Clone, Copy, Debug)]
pub struct Tri {
    pub face: usize,
    pub p: [V; 3],
}

impl Tri {
    /// Twice the area times the way out.
    pub fn n2(&self) -> V { cross(sub(self.p[1], self.p[0]), sub(self.p[2], self.p[0])) }
    pub fn area(&self) -> f64 { norm(self.n2()) / 2.0 }
    pub fn out(&self) -> V {
        let n = self.n2();
        mul(n, 1.0 / norm(n).max(1e-300))
    }
}

pub fn bounds(tris: &[Tri]) -> (V, V) {
    let (mut lo, mut hi) = ([f64::MAX; 3], [f64::MIN; 3]);
    for t in tris {
        for q in t.p {
            for k in 0..3 {
                lo[k] = lo[k].min(q[k]);
                hi[k] = hi[k].max(q[k]);
            }
        }
    }
    (lo, hi)
}

/// How far a point is from a triangle.
pub fn gap(q: V, t: &Tri) -> f64 {
    let n = t.out();
    let mut inside = true;
    let mut least = f64::MAX;
    for k in 0..3 {
        let (a, b) = (t.p[k], t.p[(k + 1) % 3]);
        let e = sub(b, a);
        inside &= dot(cross(e, sub(q, a)), n) >= 0.0;
        let s = (dot(sub(q, a), e) / dot(e, e).max(1e-300)).clamp(0.0, 1.0);
        least = least.min(norm(sub(sub(q, a), mul(e, s))));
    }
    if inside { dot(sub(q, t.p[0]), n).abs() } else { least }
}

pub fn volume(tris: &[Tri]) -> f64 { tris.iter().map(|t| dot(t.p[0], cross(t.p[1], t.p[2])) / 6.0).sum() }

/// Every edge has to be used once in each direction.
pub fn closed(tris: &[Tri]) -> bool {
    let key = |v: V| v.map(|x| (x * 1e6).round() as i64);
    let mut edges = std::collections::HashMap::new();
    for t in tris {
        for k in 0..3 {
            let (a, b) = (key(t.p[k]), key(t.p[(k + 1) % 3]));
            if a != b {
                *edges.entry((a.min(b), a.max(b))).or_insert(0i32) += if a < b { 1 } else { -1 };
            }
        }
    }
    edges.values().all(|&n| n == 0)
}

/// The triangles sorted into columns along each axis, to shoot rays quickly.
pub struct Columns {
    lo: V,
    step: V,
    n: [usize; 3],
    cols: [Vec<Vec<u32>>; 3],
    tiny: f64,
}

impl Columns {
    pub fn new(tris: &[Tri], lo: V, step: V, n: [usize; 3]) -> Self {
        let mut cols: [Vec<Vec<u32>>; 3] = Default::default();
        for axis in 0..3 {
            let (u, v) = ((axis + 1) % 3, (axis + 2) % 3);
            cols[axis] = vec![Vec::new(); n[u] * n[v]];
            for (i, t) in tris.iter().enumerate() {
                if t.n2()[axis].abs() < 1e-14 * norm(t.n2()) {
                    continue; // seen edge-on
                }
                let r = |k: usize| {
                    let (a, b) = t.p.iter().fold((f64::MAX, f64::MIN), |(a, b), q| (a.min(q[k]), b.max(q[k])));
                    let c = |x: f64| (((x - lo[k]) / step[k]).floor().max(0.0) as usize).min(n[k] - 1);
                    (c(a - 1e-6 * step[k]), c(b + 1e-6 * step[k]))
                };
                let ((ua, ub), (va, vb)) = (r(u), r(v));
                for a in ua..=ub {
                    for b in va..=vb {
                        cols[axis][a * n[v] + b].push(i as u32);
                    }
                }
            }
        }
        let tiny = 1e-8 * step.iter().cloned().fold(f64::MAX, f64::min);
        Columns { lo, step, n, cols, tiny }
    }

    /// The pieces [a, b] along `axis` through the point that lie in the solid.
    pub fn inside(&self, tris: &[Tri], axis: usize, at: V, out: &mut Vec<(f64, f64)>) {
        let (u, v) = ((axis + 1) % 3, (axis + 2) % 3);
        // a hair aside, so that a ray never runs exactly along an edge
        let (x, y) = (at[u] + self.tiny, at[v] + self.tiny * std::f64::consts::SQRT_2);
        let c = |x: f64, k: usize| (((x - self.lo[k]) / self.step[k]).floor().max(0.0) as usize).min(self.n[k] - 1);
        let mut hits: Vec<(f64, i32)> = Vec::new();
        for &i in &self.cols[axis][c(x, u) * self.n[v] + c(y, v)] {
            let p = &tris[i as usize].p;
            let e = |a: usize, b: usize| (p[b][u] - p[a][u]) * (y - p[a][v]) - (p[b][v] - p[a][v]) * (x - p[a][u]);
            let (a, b, c) = (e(1, 2), e(2, 0), e(0, 1));
            if (a > 0.0 && b > 0.0 && c > 0.0) || (a < 0.0 && b < 0.0 && c < 0.0) {
                let s = a + b + c;
                hits.push(((a * p[0][axis] + b * p[1][axis] + c * p[2][axis]) / s, if s > 0.0 { -1 } else { 1 }));
            }
        }
        hits.sort_by(|a, b| a.0.total_cmp(&b.0));
        out.clear();
        let (mut depth, mut from) = (0, 0.0);
        for (z, way) in hits {
            // going up through a face that looks down is going in
            if way > 0 {
                if depth == 0 { from = z; }
                depth += 1;
            } else {
                depth -= 1;
                if depth == 0 && z > from { out.push((from, z)); }
            }
        }
    }

    pub fn has(&self, tris: &[Tri], at: V) -> bool {
        let mut s = Vec::new();
        self.inside(tris, 2, at, &mut s);
        s.iter().any(|&(a, b)| a <= at[2] && at[2] <= b)
    }
}
