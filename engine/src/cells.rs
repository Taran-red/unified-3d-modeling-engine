//! The grid: which cells hold material, and the stiffness of each.
use crate::geometry::*;

pub const N: usize = 27; // nodes of a quadratic cell
pub const D: usize = 81;
pub const PACKED: usize = D * (D + 1) / 2;
pub const GAUSS: [(f64, f64); 3] = [(-0.774596669241483377, 5.0 / 9.0), (0.0, 8.0 / 9.0), (0.774596669241483377, 5.0 / 9.0)];

pub fn at(i: usize, j: usize) -> usize {
    if i >= j { i * (i + 1) / 2 + j } else { j * (j + 1) / 2 + i }
}

/// Shape functions and their slopes at a point of the cell (-1..1 each way), slopes per mm.
pub fn shape(x: V, half: V) -> ([f64; N], [V; N]) {
    let f = |t: f64| [t * (t - 1.0) / 2.0, 1.0 - t * t, t * (t + 1.0) / 2.0];
    let g = |t: f64| [t - 0.5, -2.0 * t, t + 0.5];
    let (a, b, c) = (f(x[0]), f(x[1]), f(x[2]));
    let (da, db, dc) = (g(x[0]), g(x[1]), g(x[2]));
    let (mut s, mut d) = ([0.0; N], [[0.0; 3]; N]);
    for i in 0..3 {
        for j in 0..3 {
            for k in 0..3 {
                let n = i * 9 + j * 3 + k;
                s[n] = a[i] * b[j] * c[k];
                d[n] = [da[i] * b[j] * c[k] / half[0], a[i] * db[j] * c[k] / half[1], a[i] * b[j] * dc[k] / half[2]];
            }
        }
    }
    (s, d)
}

/// Adds the stiffness of a point with weight w (mm3).
pub fn stiffen(k: &mut [f64], d: &[V; N], lam: f64, mu: f64, w: f64) {
    let (l, m) = (lam * w, mu * w);
    for a in 0..N {
        for b in 0..=a {
            let dd = m * dot(d[a], d[b]);
            for i in 0..3 {
                let row = 3 * a + i;
                let top = if a == b { i + 1 } else { 3 };
                for j in 0..top {
                    let mut v = l * d[a][i] * d[b][j] + m * d[a][j] * d[b][i];
                    if i == j { v += dd; }
                    k[row * (row + 1) / 2 + 3 * b + j] += v;
                }
            }
        }
    }
}

pub struct Cell {
    pub ijk: [usize; 3],
    pub nodes: [u32; N],
    pub own: Option<usize>, // its own stiffness; a full cell shares one
    pub full: f64,          // the part of it that is material
}

pub struct Grid {
    pub lo: V,
    pub step: V,
    pub n: [usize; 3],
    pub cells: Vec<Cell>,
    pub find: Vec<u32>, // grid place -> cell, or MAX
    pub nodes: usize,
    pub place: Vec<[u32; 3]>, // of each node, in half steps
    pub shared: Vec<f64>,
    pub own: Vec<Vec<f64>>,
    pub weight: Vec<[f64; N]>, // volume of material belonging to each node, for body forces
    pub cols: Columns,
}

thread_local! { static ALONE: std::cell::Cell<bool> = const { std::cell::Cell::new(false) }; }

/// How many threads to use; one, within work that already runs side by side.
pub fn threads() -> usize {
    if ALONE.with(|a| a.get()) { return 1; }
    std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4).clamp(1, 16)
}

/// Runs f over 0..n, at most `most` at a time, each on one thread.
pub fn abreast<T: Send, F: Fn(usize) -> T + Sync>(n: usize, most: usize, f: F) -> Vec<T> {
    spawn(n, threads().min(most), |i| { ALONE.with(|a| a.set(true)); f(i) })
}

/// Runs f over 0..n on all processors and keeps the order.
pub fn parallel<T: Send, F: Fn(usize) -> T + Sync>(n: usize, f: F) -> Vec<T> {
    if threads() == 1 { return (0..n).map(f).collect(); }
    spawn(n, threads(), f)
}

fn spawn<T: Send, F: Fn(usize) -> T + Sync>(n: usize, many: usize, f: F) -> Vec<T> {
    let next = std::sync::atomic::AtomicUsize::new(0);
    let mut parts: Vec<(usize, T)> = std::thread::scope(|s| {
        let hs: Vec<_> = (0..many).map(|_| s.spawn(|| {
            let mut got = Vec::new();
            loop {
                let i = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                if i >= n { return got; }
                got.push((i, f(i)));
            }
        })).collect();
        hs.into_iter().flat_map(|h| h.join().unwrap()).collect()
    });
    parts.sort_by_key(|p| p.0);
    parts.into_iter().map(|p| p.1).collect()
}

impl Grid {
    pub fn top(&self) -> V { std::array::from_fn(|k| self.lo[k] + self.n[k] as f64 * self.step[k] + 1e-6 * self.step[k]) }
    pub fn half(&self) -> V { mul(self.step, 0.5) }
    pub fn middle(&self, c: [usize; 3]) -> V { std::array::from_fn(|k| self.lo[k] + (c[k] as f64 + 0.5) * self.step[k]) }
    pub fn slot(&self, c: [usize; 3]) -> usize { (c[0] * self.n[1] + c[1]) * self.n[2] + c[2] }
    pub fn cell_at(&self, p: V) -> Option<usize> {
        if (0..3).any(|k| { let x = (p[k] - self.lo[k]) / self.step[k]; x < -1e-6 || x > self.n[k] as f64 + 1e-6 }) { return None; }
        let c: [usize; 3] = std::array::from_fn(|k| (((p[k] - self.lo[k]) / self.step[k]).floor().max(0.0) as usize).min(self.n[k] - 1));
        Some(self.find[self.slot(c)] as usize).filter(|&i| i != u32::MAX as usize)
    }
    pub fn local(&self, c: usize, p: V) -> V {
        let m = self.middle(self.cells[c].ijk);
        std::array::from_fn(|k| (p[k] - m[k]) / (0.5 * self.step[k]))
    }

    /// Over the whole part, or only over a window of it.
    pub fn new(tris: &[Tri], size: f64, lam: f64, mu: f64, window: Option<(V, V)>) -> Result<Grid, String> {
        let (lo, hi) = window.unwrap_or_else(|| bounds(tris));
        let n: [usize; 3] = std::array::from_fn(|k| (((hi[k] - lo[k]) / size).ceil() as usize).max(1));
        if n.iter().product::<usize>() > 4_000_000 {
            return Err("the cells are too small for a part of this size".into());
        }
        let step: V = std::array::from_fn(|k| (hi[k] - lo[k]) / n[k] as f64);
        let cols = Columns::new(tris, lo, step, n);
        // which triangles run through which cell
        let mut through: std::collections::BTreeMap<usize, Vec<u32>> = Default::default();
        let slot = |c: [usize; 3]| (c[0] * n[1] + c[1]) * n[2] + c[2];
        for (i, t) in tris.iter().enumerate() {
            let c = |x: f64, k: usize| (((x - lo[k]) / step[k]).floor().max(0.0) as usize).min(n[k] - 1);
            let (a, b) = bounds(std::slice::from_ref(t));
            let r: [(usize, usize); 3] = std::array::from_fn(|k| (c(a[k] - 1e-9 * step[k], k), c(b[k] + 1e-9 * step[k], k)));
            for x in r[0].0..=r[0].1 {
                for y in r[1].0..=r[1].1 {
                    for z in r[2].0..=r[2].1 {
                        let m: V = [lo[0] + (x as f64 + 0.5) * step[0], lo[1] + (y as f64 + 0.5) * step[1], lo[2] + (z as f64 + 0.5) * step[2]];
                        if meets(t, m, mul(step, 0.5 * (1.0 - 1e-6))) {
                            through.entry(slot([x, y, z])).or_default().push(i as u32);
                        }
                    }
                }
            }
        }
        let half = mul(step, 0.5);
        let mut shared = vec![0.0; PACKED];
        let vol8 = half[0] * half[1] * half[2];
        for (x, wx) in GAUSS { for (y, wy) in GAUSS { for (z, wz) in GAUSS {
            stiffen(&mut shared, &shape([x, y, z], half).1, lam, mu, wx * wy * wz * vol8);
        } } }
        let total = n[0] * n[1] * n[2];
        let kinds = parallel(total, |s| -> Option<(f64, [f64; N], Option<Vec<f64>>)> {
            let c = [s / (n[1] * n[2]), s / n[2] % n[1], s % n[2]];
            let m: V = std::array::from_fn(|k| lo[k] + (c[k] as f64 + 0.5) * step[k]);
            match through.get(&s) {
                None => cols.has(tris, m).then(|| {
                    let mut w = [0.0; N];
                    for (x, wx) in GAUSS { for (y, wy) in GAUSS { for (z, wz) in GAUSS {
                        let sh = shape([x, y, z], half).0;
                        for a in 0..N { w[a] += sh[a] * wx * wy * wz * vol8; }
                    } } }
                    (1.0, w, None)
                }),
                Some(ts) => cut(tris, ts, &cols, m, half, &shared, lam, mu),
            }
        });
        let nn: [usize; 3] = std::array::from_fn(|k| 2 * n[k] + 1);
        let mut number = vec![u32::MAX; nn[0] * nn[1] * nn[2]];
        let (mut cells, mut own, mut weight, mut place) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
        let mut find = vec![u32::MAX; total];
        for (s, kind) in kinds.into_iter().enumerate() {
            let Some((full, w, k)) = kind else { continue };
            let ijk = [s / (n[1] * n[2]), s / n[2] % n[1], s % n[2]];
            let mut nodes = [0u32; N];
            for (a, node) in nodes.iter_mut().enumerate() {
                let p = [2 * ijk[0] + a / 9, 2 * ijk[1] + a / 3 % 3, 2 * ijk[2] + a % 3];
                let slot = (p[0] * nn[1] + p[1]) * nn[2] + p[2];
                if number[slot] == u32::MAX {
                    number[slot] = place.len() as u32;
                    place.push(p.map(|x| x as u32));
                }
                *node = number[slot];
            }
            find[s] = cells.len() as u32;
            let mine = k.map(|k| { own.push(k); own.len() - 1 });
            cells.push(Cell { ijk, nodes, own: mine, full });
            weight.push(w);
        }
        if cells.is_empty() {
            return Err("there is no material inside the surface".into());
        }
        Ok(Grid { lo, step, n, cells, find, nodes: place.len(), place, shared, own, weight, cols })
    }
}

/// Does a triangle run through a box? By separating planes.
fn meets(t: &Tri, m: V, h: V) -> bool {
    let p = t.p.map(|q| sub(q, m));
    let e = [sub(p[1], p[0]), sub(p[2], p[1]), sub(p[0], p[2])];
    let apart = |a: V| {
        let q = p.map(|x| dot(x, a));
        let r = h[0] * a[0].abs() + h[1] * a[1].abs() + h[2] * a[2].abs();
        q[0].min(q[1]).min(q[2]) > r || q[0].max(q[1]).max(q[2]) < -r
    };
    for k in 0..3 {
        let mut a = [0.0; 3];
        a[k] = 1.0;
        if apart(a) || e.iter().any(|&x| { let c = cross(x, a); norm(c) > 1e-12 * norm(x) && apart(c) }) {
            return false;
        }
    }
    !apart(t.n2())
}

/// A cell that the surface runs through: lines along the way the surface faces most, integrated exactly between where they go in and come out.
#[allow(clippy::too_many_arguments)]
fn cut(tris: &[Tri], through: &[u32], cols: &Columns, m: V, half: V, shared: &[f64], lam: f64, mu: f64) -> Option<(f64, [f64; N], Option<Vec<f64>>)> {
    const PIECES: usize = 4;
    let mut facing = [0.0; 3];
    for &i in through {
        let n = tris[i as usize].n2();
        for k in 0..3 { facing[k] += n[k].abs(); }
    }
    let axis = (0..3).max_by(|&a, &b| facing[a].total_cmp(&facing[b])).unwrap();
    let (u, v) = ((axis + 1) % 3, (axis + 2) % 3);
    let (mut k, mut w, mut vol) = (vec![0.0; PACKED], [0.0; N], 0.0);
    let mut spans = Vec::new();
    let small = 1.0 / PIECES as f64;
    for a in 0..PIECES * 3 {
        for b in 0..PIECES * 3 {
            let place = |i: usize| (-1.0 + small * (2 * (i / 3) + 1) as f64 + small * GAUSS[i % 3].0, small * GAUSS[i % 3].1);
            let ((x, wx), (y, wy)) = (place(a), place(b));
            let mut p = m;
            p[u] += x * half[u];
            p[v] += y * half[v];
            cols.inside(tris, axis, p, &mut spans);
            for &(from, to) in &spans {
                let (from, to) = (((from - m[axis]) / half[axis]).max(-1.0), ((to - m[axis]) / half[axis]).min(1.0));
                if to <= from { continue; }
                for (z, wz) in GAUSS {
                    let mut q = [0.0; 3];
                    q[u] = x;
                    q[v] = y;
                    q[axis] = (from + to) / 2.0 + z * (to - from) / 2.0;
                    let dv = wx * wy * wz * (to - from) / 2.0 * half[0] * half[1] * half[2];
                    let (s, d) = shape(q, half);
                    stiffen(&mut k, &d, lam, mu, dv);
                    vol += dv;
                    for a in 0..N { w[a] += s[a] * dv; }
                }
            }
        }
    }
    let full = vol / (8.0 * half[0] * half[1] * half[2]);
    if full < 1e-6 { return None; }
    // a breath of stiffness where there is no material, so that a sliver of a cell can still be solved
    for (a, b) in k.iter_mut().zip(shared) { *a += 1e-8 * b; }
    Some((full, w, Some(k)))
}
