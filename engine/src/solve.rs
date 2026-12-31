//! Supports, loads, the equations and what comes out.
use crate::cells::*;
use crate::geometry::*;
use crate::input::{Hold, Problem};

pub struct Answer {
    pub grid: Grid,
    pub u: Vec<f64>,
    pub steps: usize,
    pub left: f64,           // what is left of the residual, relative
    pub loads: V,            // everything put on, N
    pub turning: V,          // its moment about the origin, N mm
    pub holds: Vec<(usize, V, V)>, // per held face: the force and the moment it gives
    lam: f64,
    mu: f64,
}

/// Points on a triangle with an area each, none further apart than `reach`; of a window, only what lies in it.
pub fn spread(t: &Tri, reach: f64, window: Option<(V, V)>, f: &mut dyn FnMut(V, f64)) {
    if let Some((lo, hi)) = window {
        // what is left of it within the window, in triangles
        let mut ring = t.p.to_vec();
        for k in 0..3 { for (at, way) in [(lo[k], 1.0), (hi[k], -1.0)] {
            let from = std::mem::take(&mut ring);
            for (i, &a) in from.iter().enumerate() {
                let b = from[(i + 1) % from.len()];
                let (da, db) = ((a[k] - at) * way, (b[k] - at) * way);
                if da >= 0.0 { ring.push(a); }
                if da * db < 0.0 { ring.push(add(a, mul(sub(b, a), da / (da - db)))); }
            }
        } }
        for i in 2..ring.len() { spread(&Tri { face: t.face, p: [ring[0], ring[i - 1], ring[i]] }, reach, None, f); }
        return;
    }
    let [a, b, c] = t.p;
    let long = norm(sub(b, a)).max(norm(sub(c, b))).max(norm(sub(a, c)));
    if long > reach {
        // halve the longest side: long thin triangles stay few
        let (p, q, r) = if norm(sub(b, a)) == long { (a, b, c) } else if norm(sub(c, b)) == long { (b, c, a) } else { (c, a, b) };
        let m = mul(add(p, q), 0.5);
        spread(&Tri { face: t.face, p: [p, m, r] }, reach, None, f);
        spread(&Tri { face: t.face, p: [m, q, r] }, reach, None, f);
        return;
    }
    let area = t.area() / 3.0;
    for w in [[2.0 / 3.0, 1.0 / 6.0, 1.0 / 6.0], [1.0 / 6.0, 2.0 / 3.0, 1.0 / 6.0], [1.0 / 6.0, 1.0 / 6.0, 2.0 / 3.0]] {
        f(add(add(mul(a, w[0]), mul(b, w[1])), mul(c, w[2])), area);
    }
}

impl Grid {
    /// The cell a point of the surface belongs to: just inside the material.
    pub fn behind(&self, p: V, out: V) -> Option<usize> {
        let small = self.step.iter().cloned().fold(f64::MAX, f64::min);
        [1e-5, 1e-3, 1e-2, 0.05, 0.2].iter().find_map(|d| self.cell_at(sub(p, mul(out, d * small))))
    }
}

/// A sum of products in lanes, which the compiler turns into vector instructions.
macro_rules! lanes {
    ($name:ident, $t:ty) => {
        fn $name(a: &[$t], b: &[$t]) -> $t {
            let mut s = [0.0; 8];
            let (x, y) = (a.chunks_exact(8), b.chunks_exact(8));
            let rest: $t = x.remainder().iter().zip(y.remainder()).map(|(a, b)| a * b).sum();
            for (p, q) in x.zip(y) { for i in 0..8 { s[i] += p[i] * q[i]; } }
            s.iter().sum::<$t>() + rest
        }
    };
}
lanes!(wide, f64);
lanes!(narrow, f32);

fn product(k: &[f64], x: &[f64; D], y: &mut [f64; D]) {
    let mut at = 0;
    for i in 0..D {
        let (row, xi) = (&k[at..at + i], x[i]);
        for (r, yj) in row.iter().zip(&mut y[..i]) { *yj += r * xi; }
        y[i] += wide(row, &x[..i]) + k[at + i] * xi;
        at += i + 1;
    }
}

/// Cholesky of a packed symmetric matrix, in place.
fn factor(k: &mut [f64], n: usize) {
    for i in 0..n {
        let ri = i * (i + 1) / 2;
        for j in 0..=i {
            let rj = j * (j + 1) / 2;
            let s = wide(&k[ri..ri + j], &k[rj..rj + j]);
            let v = k[ri + j] - s;
            k[ri + j] = if i == j { v.max(1e-300).sqrt() } else { v / k[rj + j] };
        }
    }
}

fn back(k: &[f64], b: &mut [f64]) {
    let n = b.len();
    for i in 0..n {
        let r = i * (i + 1) / 2;
        let s = wide(&k[r..r + i], &b[..i]);
        b[i] = (b[i] - s) / k[r + i];
    }
    for i in (0..n).rev() {
        let r = i * (i + 1) / 2;
        b[i] /= k[r + i];
        let v = b[i];
        for (x, a) in b[..i].iter_mut().zip(&k[r..r + i]) { *x -= a * v; }
    }
}

struct System<'a> {
    g: &'a Grid,
    blocks: Vec<Vec<f32>>, // each cell with all that its neighbours add, solved
    which: Vec<u32>,       // cell -> block: cells amid full ones share one
    coarse: Vec<f64>,
    modes: usize,
    clump: Vec<u32>,
    arm: Vec<V>,
}

impl System<'_> {
    fn k(&self, c: usize) -> &[f64] { stiffness(self.g, c) }

    fn gather(&self, c: usize, x: &[f64]) -> [f64; D] {
        let n = &self.g.cells[c].nodes;
        std::array::from_fn(|i| x[3 * n[i / 3] as usize + i % 3])
    }

    /// Sums f over the cells on all processors, each with a vector of its own.
    fn sum<F: Fn(usize, &mut [f64]) + Sync>(&self, n: usize, len: usize, f: F) -> Vec<f64> {
        // starting a thread costs about as much as 200 cells
        let (t, next) = (threads().min(n / 400 + 1), std::sync::atomic::AtomicUsize::new(0));
        if t == 1 {
            let mut y = vec![0.0; len];
            for c in 0..n { f(c, &mut y); }
            return y;
        }
        let parts: Vec<Vec<f64>> = std::thread::scope(|s| {
            let hs: Vec<_> = (0..t).map(|_| s.spawn(|| {
                let mut y = vec![0.0; len];
                loop {
                    let from = next.fetch_add(64, std::sync::atomic::Ordering::Relaxed);
                    if from >= n { return y; }
                    for c in from..(from + 64).min(n) { f(c, &mut y); }
                }
            })).collect();
            hs.into_iter().map(|h| h.join().unwrap()).collect()
        });
        let mut it = parts.into_iter();
        let mut y = it.next().unwrap();
        for p in it { for (a, b) in y.iter_mut().zip(p) { *a += b; } }
        y
    }

    fn times(&self, x: &[f64]) -> Vec<f64> {
        self.sum(self.g.cells.len(), x.len(), |c, y| {
            let (v, mut r) = (self.gather(c, x), [0.0; D]);
            product(self.k(c), &v, &mut r);
            for i in 0..D { y[3 * self.g.cells[c].nodes[i / 3] as usize + i % 3] += r[i]; }
        })
    }

    /// How each node follows a clump that moves as a rigid body.
    fn rigid(arm: V, m: usize) -> V {
        match m {
            0..=2 => std::array::from_fn(|k| (k == m) as usize as f64),
            _ => cross(std::array::from_fn(|k| (k == m - 3) as usize as f64), arm),
        }
    }

    fn ease(&self, r: &[f64]) -> Vec<f64> {
        let mut z = self.sum(self.g.cells.len(), r.len(), |c, y| {
            let k = &self.blocks[self.which[c] as usize];
            let v = self.gather(c, r);
            let mut x: [f32; D] = std::array::from_fn(|i| v[i] as f32);
            let mut at = 0;
            for i in 0..D {
                let s = narrow(&k[at..at + i], &x[..i]);
                x[i] = (x[i] - s) * k[at + i];
                at += i + 1;
            }
            for i in (0..D).rev() {
                at -= i + 1;
                x[i] *= k[at + i];
                let q = x[i];
                for (a, b) in x[..i].iter_mut().zip(&k[at..at + i]) { *a -= b * q; }
            }
            for i in 0..D { y[3 * self.g.cells[c].nodes[i / 3] as usize + i % 3] += x[i] as f64; }
        });
        let mut c = vec![0.0; self.modes];
        for n in 0..self.g.nodes {
            for m in 0..6 {
                let d = Self::rigid(self.arm[n], m);
                c[6 * self.clump[n] as usize + m] += d[0] * r[3 * n] + d[1] * r[3 * n + 1] + d[2] * r[3 * n + 2];
            }
        }
        back(&self.coarse, &mut c);
        for n in 0..self.g.nodes {
            for m in 0..6 {
                let (d, q) = (Self::rigid(self.arm[n], m), c[6 * self.clump[n] as usize + m]);
                for i in 0..3 { z[3 * n + i] += d[i] * q; }
            }
        }
        z
    }

    fn new(g: &Grid) -> System<'_> {
        // which cells meet at which node
        let mut meet: Vec<Vec<(u32, u8)>> = vec![Vec::new(); g.nodes];
        for (c, cell) in g.cells.iter().enumerate() {
            for (a, &n) in cell.nodes.iter().enumerate() { meet[n as usize].push((c as u32, a as u8)); }
        }
        let amid = |c: usize| {
            let round = g.cells[c].nodes.iter().flat_map(|&n| &meet[n as usize]);
            let corners = [0, 2, 6, 8, 18, 20, 24, 26];
            g.cells[c].own.is_none() && corners.iter().all(|&a| meet[g.cells[c].nodes[a] as usize].len() == 8)
                && round.clone().all(|&(d, _)| g.cells[d as usize].own.is_none())
        };
        let alike = parallel(g.cells.len(), amid);
        let (mut list, mut which, mut shared) = (Vec::new(), Vec::new(), None);
        for (c, &same) in alike.iter().enumerate() {
            let b = if same { *shared.get_or_insert_with(|| { list.push(c); list.len() - 1 }) } else { list.push(c); list.len() - 1 };
            which.push(b as u32);
        }
        let blocks = parallel(list.len(), |b| {
            let c = list[b];
            let mut a = vec![0.0; PACKED];
            let mut round: std::collections::HashMap<u32, Vec<(usize, usize)>> = Default::default();
            for (i, &n) in g.cells[c].nodes.iter().enumerate() {
                for &(d, j) in &meet[n as usize] { round.entry(d).or_default().push((i, j as usize)); }
            }
            for (d, pairs) in round {
                let k = stiffness(g, d as usize);
                for &(i, pi) in &pairs { for &(j, pj) in &pairs {
                    if j > i { continue; }
                    for x in 0..3 { for y in 0..3 {
                        if 3 * i + x >= 3 * j + y { a[at(3 * i + x, 3 * j + y)] += k[at(3 * pi + x, 3 * pj + y)]; }
                    } }
                } }
            }
            factor(&mut a, D);
            let mut f: Vec<f32> = a.iter().map(|&x| x as f32).collect();
            for i in 0..D { f[at(i, i)] = (1.0 / a[at(i, i)]) as f32; }
            f
        });
        // clumps of cells that can move as a whole, so that a long part is solved as quickly as a short one
        let big = ((g.cells.len() as f64 / 150.0).cbrt().ceil() as u32).max(1) * 2;
        let mut names = std::collections::HashMap::new();
        let clump: Vec<u32> = g.place.iter().map(|p| {
            let key = std::array::from_fn::<u32, 3, _>(|k| (p[k] / big).min((2 * g.n[k] as u32 - 1) / big));
            let next = names.len() as u32;
            *names.entry(key).or_insert(next)
        }).collect();
        let mut mid = vec![([0.0; 3], 0.0); names.len()];
        let spot = |n: usize| -> V { std::array::from_fn(|k| g.place[n][k] as f64 * g.step[k] / 2.0) };
        for n in 0..g.nodes {
            let m = &mut mid[clump[n] as usize];
            *m = (add(m.0, spot(n)), m.1 + 1.0);
        }
        let size = norm(g.step) * big as f64 / 2.0;
        let arm: Vec<V> = (0..g.nodes).map(|n| {
            let (s, c) = mid[clump[n] as usize];
            mul(sub(spot(n), mul(s, 1.0 / c)), 1.0 / size)
        }).collect();
        let modes = 6 * names.len();
        let mut sys = System { g, blocks, which, coarse: Vec::new(), modes, clump, arm };
        let coarse = sys.sum(g.cells.len(), modes * (modes + 1) / 2, |c, y| {
            let n = &g.cells[c].nodes;
            let mut mine: Vec<u32> = n.iter().map(|&x| sys.clump[x as usize]).collect();
            mine.sort_unstable();
            mine.dedup();
            let mut moved = Vec::new();
            for &q in &mine {
                for m in 0..6 {
                    let x: [f64; D] = std::array::from_fn(|i| {
                        let node = n[i / 3] as usize;
                        if sys.clump[node] == q { System::rigid(sys.arm[node], m)[i % 3] } else { 0.0 }
                    });
                    let mut r = [0.0; D];
                    product(sys.k(c), &x, &mut r);
                    moved.push((6 * q as usize + m, x, r));
                }
            }
            for (i, x, _) in &moved { for (j, _, r) in &moved {
                if i >= j { y[at(*i, *j)] += x.iter().zip(r).map(|(a, b)| a * b).sum::<f64>(); }
            } }
        });
        sys.coarse = coarse;
        for i in 0..modes { sys.coarse[at(i, i)] *= 1.0 + 1e-10; }
        factor(&mut sys.coarse, modes);
        sys
    }
}

fn stiffness(g: &Grid, c: usize) -> &[f64] { g.cells[c].own.map_or(&g.shared, |i| &g.own[i]) }

fn inner(a: &[f64], b: &[f64]) -> f64 { wide(a, b) }

/// A part of the part, cut out of an answer: its cut sides move as that answer says.
pub struct Window<'a> {
    pub of: &'a Answer,
    pub lo: V,
    pub hi: V,
    pub cut: [[bool; 2]; 3], // which of its sides cut through the part; the others lie on its bounds
}

pub fn solve(p: &Problem) -> Result<Answer, String> { solve_in(p, p.cell, None) }

pub fn solve_in(p: &Problem, cell: f64, window: Option<&Window>) -> Result<Answer, String> {
    if let Some(w) = window { return solve_part(p, cell, Some(w)); }
    if !closed(&p.tris) { return Err("the surface isn't closed".into()); }
    if volume(&p.tris) <= 0.0 { return Err("the surface is inside out".into()); }
    if p.holds.is_empty() { return Err("nothing holds the part".into()); }
    solve_part(p, cell, None)
}

fn solve_part(p: &Problem, cell: f64, window: Option<&Window>) -> Result<Answer, String> {
    let lam = p.e * p.nu / ((1.0 + p.nu) * (1.0 - 2.0 * p.nu));
    let mu = p.e / (2.0 * (1.0 + p.nu));
    let clock = std::time::Instant::now();
    let tell = |what: &str| if std::env::var_os("U3D_TIMES").is_some() { eprintln!("{what} {:.2} s", clock.elapsed().as_secs_f64()) };
    let mut g = Grid::new(&p.tris, cell, lam, mu, window.map(|w| (w.lo, w.hi)))?;
    let only = window.map(|w| (w.lo, w.hi));
    // seen from the middle of the window, which moves and turns with the part: that leaves only what is strained
    let frame = window.map_or(([0.0; 3], [0.0; 3], [0.0; 3]), |w| {
        let m = mul(add(w.lo, w.hi), 0.5);
        let (u, turn) = w.of.motion(m);
        (m, u, turn)
    });
    let rigid = |x: V| add(frame.1, cross(frame.2, sub(x, frame.0)));
    tell("grid");
    let reach = g.step.iter().cloned().fold(f64::MAX, f64::min) / 3.0;
    let mut b = vec![0.0; 3 * g.nodes];
    let (mut loads, mut turning) = ([0.0; 3], [0.0; 3]);
    for (c, w) in g.cells.iter().zip(&g.weight) {
        for a in 0..N { for k in 0..3 { b[3 * c.nodes[a] as usize + k] += w[a] * p.body[k]; } }
    }
    let area = |f: usize| p.tris.iter().filter(|t| t.face == f).map(Tri::area).sum::<f64>();
    let forces: Vec<(usize, V)> = p.forces.iter().map(|&(f, v)| (f, mul(v, 1.0 / area(f)))).collect();
    let mut missed = 0.0;
    for t in &p.tris {
        let out = t.out();
        let mut q = [0.0; 3];
        for (f, v) in &forces { if *f == t.face { q = add(q, *v); } }
        for (f, v) in &p.pressures { if *f == t.face { q = add(q, mul(out, -v)); } }
        if q == [0.0; 3] { continue; }
        spread(t, reach, only, &mut |x, da| {
            let Some(c) = g.behind(x, out) else { missed += da; return };
            let s = shape(g.local(c, x), g.half()).0;
            for a in 0..N { for k in 0..3 { b[3 * g.cells[c].nodes[a] as usize + k] += s[a] * q[k] * da; } }
        });
    }
    if missed > 0.0 && window.is_none() { return Err(format!("{missed:.3} mm2 of a loaded face lies on no material")); }
    // the load as the equations have it, for the balance: shape functions add up to 1 and keep places
    for n in 0..g.nodes {
        let (x, f): (V, V) = (std::array::from_fn(|k| g.lo[k] + g.place[n][k] as f64 * g.step[k] / 2.0), [b[3 * n], b[3 * n + 1], b[3 * n + 2]]);
        loads = add(loads, f);
        turning = add(turning, cross(x, f));
    }
    // supports as very stiff springs over the held faces
    let stiff = 1e4 * p.e / g.step.iter().cloned().fold(f64::MAX, f64::min);
    let mut springs: Vec<(usize, usize, [f64; N], V, f64, V)> = Vec::new(); // hold, cell, shape, way (0: every way), stiffness, place
    for (h, &(f, how)) in p.holds.iter().enumerate() {
        for t in p.tris.iter().filter(|t| t.face == f) {
            let out = t.out();
            spread(t, reach, only, &mut |x, da| {
                if let Some(c) = g.behind(x, out) {
                    let s = shape(g.local(c, x), g.half()).0;
                    springs.push((h, c, s, if how == Hold::Slide { out } else { [0.0; 3] }, stiff * da, x));
                }
            });
        }
    }
    let (held, mut follow) = (springs.len(), Vec::<V>::new());
    // the cut sides of a window
    if let Some(w) = window {
        for k in 0..3 { for side in 0..2 {
            if !w.cut[k][side] { continue; }
            let (i, j) = ((k + 1) % 3, (k + 2) % 3);
            for c in 0..g.cells.len() {
                if g.cells[c].ijk[k] != if side == 0 { 0 } else { g.n[k] - 1 } { continue; }
                let (m, h) = (g.middle(g.cells[c].ijk), g.half());
                for a in 0..9 { for b in 0..9 {
                    let place = |i: usize| (((2 * (i / 3) + 1) as f64 + GAUSS[i % 3].0) / 3.0 - 1.0, GAUSS[i % 3].1 / 3.0);
                    let ((x, wx), (y, wy)) = (place(a), place(b));
                    let mut q = m;
                    q[k] += if side == 0 { -h[k] } else { h[k] };
                    q[i] += x * h[i];
                    q[j] += y * h[j];
                    if g.cells[c].own.is_some() && !g.cols.has(&p.tris, q) { continue; }
                    let Some(d) = w.of.grid.cell_at(q) else { continue };
                    springs.push((usize::MAX, c, shape(g.local(c, q), h).0, [0.0; 3], stiff * wx * wy * h[i] * h[j], q));
                    follow.push(sub(w.of.at(d, q).0, rigid(q)));
                } }
            }
        } }
    }
    for ((_, c, s, way, w, _), to) in springs.iter().zip((0..).map(|i: usize| if i < held { mul(rigid(springs[i].5), -1.0) } else { follow[i - held] })) {
        if window.is_none() { break; }
        let f = if *way == [0.0; 3] { mul(to, *w) } else { mul(*way, w * dot(to, *way)) };
        for a in 0..N { for k in 0..3 { b[3 * g.cells[*c].nodes[a] as usize + k] += s[a] * f[k]; } }
    }
    let mut by: std::collections::BTreeMap<usize, Vec<usize>> = Default::default();
    for (i, q) in springs.iter().enumerate() { by.entry(q.1).or_default().push(i); }
    let by: Vec<(usize, Vec<usize>)> = by.into_iter().collect();
    let extra = parallel(by.len(), |i| {
        // points that push the same way share their directions
        let mut ways: Vec<(V, Vec<f64>)> = Vec::new();
        for &q in &by[i].1 {
            let (_, _, s, way, w, _) = &springs[q];
            let m = match ways.iter().position(|x| x.0 == *way) {
                Some(m) => m,
                None => { ways.push((*way, vec![0.0; N * (N + 1) / 2])); ways.len() - 1 }
            };
            for a in 0..N { for b in 0..=a { ways[m].1[a * (a + 1) / 2 + b] += w * s[a] * s[b]; } }
        }
        let mut k = stiffness(&g, by[i].0).to_vec();
        for (way, m) in &ways {
            for a in 0..N { for b in 0..=a { for i in 0..3 { for j in 0..3 {
                if 3 * a + i < 3 * b + j { continue; }
                let d = if *way == [0.0; 3] { (i == j) as usize as f64 } else { way[i] * way[j] };
                k[at(3 * a + i, 3 * b + j)] += m[a * (a + 1) / 2 + b] * d;
            } } } }
        }
        k
    });
    for ((c, _), k) in by.iter().zip(extra) {
        match g.cells[*c].own {
            Some(o) => g.own[o] = k,
            None => { g.own.push(k); g.cells[*c].own = Some(g.own.len() - 1); }
        }
    }
    tell("loads and supports");
    let sys = System::new(&g);
    tell("preparation");
    let (mut u, mut r) = (vec![0.0; b.len()], b.clone());
    let first = inner(&b, &b).sqrt();
    if first == 0.0 { return Err("nothing loads the part".into()); }
    let mut z = sys.ease(&r);
    let mut d = z.clone();
    let mut rz = inner(&r, &z);
    let (start, mut steps, mut left) = (rz, 0, 1.0);
    while steps < 4000 {
        let q = sys.times(&d);
        let dq = inner(&d, &q);
        if dq.partial_cmp(&0.0) != Some(std::cmp::Ordering::Greater) { break; }
        let a = rz / dq;
        for i in 0..u.len() { u[i] += a * d[i]; r[i] -= a * q[i]; }
        z = sys.ease(&r);
        let new = inner(&r, &z);
        steps += 1;
        left = (new.abs() / start).sqrt();
        if left < 1e-8 { break; }
        let beta = new / rz;
        rz = new;
        for i in 0..d.len() { d[i] = z[i] + beta * d[i]; }
    }
    tell("steps");
    drop(sys);
    if window.is_some() {
        for n in 0..g.nodes {
            let m = rigid(std::array::from_fn(|k| g.lo[k] + g.place[n][k] as f64 * g.step[k] / 2.0));
            for k in 0..3 { u[3 * n + k] += m[k]; }
        }
    }
    if left > 1e-6 { return Err("no steady answer: the part isn't held firmly, or falls into pieces".into()); }
    let mut holds: Vec<(usize, V, V)> = p.holds.iter().map(|h| (h.0, [0.0; 3], [0.0; 3])).collect();
    for (h, c, s, way, w, x) in &springs {
        if window.is_some() { break; }
        let mut m = [0.0; 3];
        for a in 0..N { for k in 0..3 { m[k] += s[a] * u[3 * g.cells[*c].nodes[a] as usize + k]; } }
        let f = if *way == [0.0; 3] { mul(m, -w) } else { mul(*way, -w * dot(m, *way)) };
        holds[*h].1 = add(holds[*h].1, f);
        holds[*h].2 = add(holds[*h].2, cross(*x, f));
    }
    Ok(Answer { grid: g, u, steps, left, loads, turning, holds, lam, mu })
}

/// One look at a place: the size of the cells, and the highest stress there.
#[derive(Clone, Debug)]
pub struct Look {
    pub cell: f64,
    pub peak: f64,
    pub at: V,
    pub stress: [f64; 6],
    pub face: usize,
}

const FINER: f64 = 2.5;   // cells of a window, against the ones it was cut from
const AROUND: [f64; 2] = [3.5, 2.5]; // cells from the middle of a window to its sides: the first has to reach past what the coarse cells missed
const SEEN: f64 = 1.3;    // cells around the middle where the peak is looked for
const STEADY: f64 = 0.04; // finer still, and the flat pieces of a round surface would count as sharp edges
const DEEPEST: usize = 4;
const PLACES: usize = 6;  // that are looked at closer
const LOW: f64 = 0.7;     // of the highest: places below that can't become the peak

/// Looks closer and closer at the places with the highest stress, until it changes no more. The first look of each is the answer's own.
pub fn closer(a: &Answer, p: &Problem) -> Vec<Vec<Look>> {
    let clear = p.clear.unwrap_or(0.0);
    let tight: Vec<&Tri> = p.tris.iter().filter(|t| p.holds.iter().any(|h| h.0 == t.face)).collect();
    let free = |q: V| clear == 0.0 || tight.iter().all(|t| gap(q, t) > clear);
    let big = |g: &Grid| g.step.iter().cloned().fold(0.0, f64::max);
    let h = big(&a.grid);
    let look = |s: &Spot, cell: f64| Look { cell, peak: mises(&s.stress), at: s.at, stress: s.stress, face: s.face };
    let mut all = skin(a, p);
    all.sort_by(|x, y| mises(&y.stress).total_cmp(&mises(&x.stress)));
    let mut first: Vec<Look> = Vec::new();
    for s in &all {
        if first.len() == PLACES || first.first().is_some_and(|f| mises(&s.stress) < LOW * f.peak) { break; }
        if first.iter().all(|f| norm(sub(f.at, s.at)) > 2.0 * h) && free(s.at) { first.push(look(s, h)); }
    }
    for q in &p.looks {
        if let Some(s) = all.iter().min_by(|x, y| norm(sub(x.at, *q)).total_cmp(&norm(sub(y.at, *q)))) { first.push(look(s, h)); }
    }
    let (from, to) = bounds(&p.tris);
    abreast(first.len(), 6, |i| {
        let mut seen = vec![first[i].clone()];
        let mut last: Option<Answer> = None;
        while seen.len() <= DEEPEST {
            let of = last.as_ref().unwrap_or(a);
            let (h, x) = (big(&of.grid), seen.last().unwrap().at);
            let (mut lo, mut hi, mut cut) = ([0.0; 3], [0.0; 3], [[true; 2]; 3]);
            for k in 0..3 {
                (lo[k], hi[k]) = (x[k] - AROUND[last.is_some() as usize] * h, x[k] + AROUND[last.is_some() as usize] * h);
                // never beyond what the coarser answer covers
                let (g0, g1) = (of.grid.lo[k], of.grid.lo[k] + of.grid.n[k] as f64 * of.grid.step[k]);
                if lo[k] < from[k] + 0.3 * h { (lo[k], cut[k][0]) = (from[k], false); }
                if hi[k] > to[k] - 0.3 * h { (hi[k], cut[k][1]) = (to[k], false); }
                (lo[k], hi[k]) = (lo[k].max(g0), hi[k].min(g1));
            }
            let Ok(now) = solve_in(p, h / FINER, Some(&Window { of, lo, hi, cut })) else { break };
            let near: Vec<Spot> = skin(&now, p).into_iter().filter(|s| (0..3).all(|k| (s.at[k] - x[k]).abs() <= SEEN * h) && free(s.at)).collect();
            let Some(top) = near.iter().max_by(|a, b| mises(&a.stress).total_cmp(&mises(&b.stress))) else { break };
            let (before, l) = (seen.last().unwrap().peak, look(top, h / FINER));
            let steady = (l.peak / before - 1.0).abs() < STEADY;
            seen.push(l);
            if steady { break; }
            last = Some(now);
        }
        seen
    })
}

impl Answer {
    /// How the part moves and turns at a place, as a rigid body would.
    fn motion(&self, x: V) -> (V, V) {
        let Some(c) = self.grid.cells.iter().enumerate().min_by(|a, b| {
            let d = |c: &Cell| norm(sub(self.grid.middle(c.ijk), x)) + if c.full < 0.35 { 1e9 } else { 0.0 };
            d(a.1).total_cmp(&d(b.1))
        }).map(|c| c.0) else { return ([0.0; 3], [0.0; 3]) };
        let g = &self.grid;
        let q = g.middle(g.cells[c].ijk);
        let (s, d) = shape([0.0; 3], g.half());
        let (mut m, mut turn) = ([0.0; 3], [0.0; 3]);
        for a in 0..N {
            let u: V = std::array::from_fn(|i| self.u[3 * g.cells[c].nodes[a] as usize + i]);
            m = add(m, mul(u, s[a]));
            turn = add(turn, mul(cross(d[a], u), 0.5));
        }
        (add(m, cross(turn, sub(x, q))), turn)
    }

    /// Movement and stress (xx yy zz xy yz zx) at a point, as the given cell has them.
    pub fn at(&self, c: usize, p: V) -> (V, [f64; 6]) {
        let g = &self.grid;
        let (s, d) = shape(g.local(c, p), g.half());
        let (mut m, mut e) = ([0.0; 3], [[0.0; 3]; 3]);
        for a in 0..N {
            for i in 0..3 {
                let u = self.u[3 * g.cells[c].nodes[a] as usize + i];
                m[i] += s[a] * u;
                for j in 0..3 { e[i][j] += d[a][j] * u; }
            }
        }
        let t = self.lam * (e[0][0] + e[1][1] + e[2][2]);
        let f = |i: usize, j: usize| self.mu * (e[i][j] + e[j][i]);
        (m, [t + f(0, 0), t + f(1, 1), t + f(2, 2), f(0, 1), f(1, 2), f(2, 0)])
    }
}

pub struct Spot {
    pub face: usize,
    pub at: V,
    pub moved: V,
    pub stress: [f64; 6],
}

/// A cell with next to no material has next to no say in the answer, and its own stress is noise: ask the nearest one with enough.
const ENOUGH: f64 = 0.35;

fn trusted(g: &Grid, p: V, out: V) -> Option<usize> {
    let first = g.behind(p, out)?;
    if g.cells[first].full >= ENOUGH { return Some(first); }
    let from = g.cells[first].ijk;
    let mut best: Option<(f64, usize)> = None;
    for i in -1i64..=1 { for j in -1i64..=1 { for k in -1i64..=1 {
        let c = [from[0] as i64 + i, from[1] as i64 + j, from[2] as i64 + k];
        if (0..3).any(|a| c[a] < 0 || c[a] >= g.n[a] as i64) { continue; }
        let f = g.find[g.slot(c.map(|x| x as usize))];
        if f == u32::MAX || g.cells[f as usize].full < ENOUGH { continue; }
        let x = g.local(f as usize, p);
        let d: f64 = x.iter().map(|x| (x.abs() - 1.0).max(0.0).powi(2)).sum(); // how far it has to reach
        if best.is_none_or(|b| d < b.0) { best = Some((d, f as usize)); }
    } } }
    Some(best.map_or(first, |b| b.1))
}

/// Movement and stress over the whole surface.
pub fn skin(a: &Answer, p: &Problem) -> Vec<Spot> {
    let reach = a.grid.step.iter().cloned().fold(f64::MAX, f64::min);
    let mut out = Vec::new();
    for t in &p.tris {
        let n = t.out();
        spread(t, reach, Some((a.grid.lo, a.grid.top())), &mut |q, _| {
            if let Some(c) = trusted(&a.grid, q, n) {
                let (moved, stress) = a.at(c, q);
                out.push(Spot { face: t.face, at: q, moved, stress });
            }
        });
    }
    out
}

pub fn mises(s: &[f64; 6]) -> f64 {
    (((s[0] - s[1]).powi(2) + (s[1] - s[2]).powi(2) + (s[2] - s[0]).powi(2)) / 2.0 + 3.0 * (s[3] * s[3] + s[4] * s[4] + s[5] * s[5])).sqrt()
}
