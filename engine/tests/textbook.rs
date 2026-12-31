//! Cases with an exact answer in any textbook on elasticity.
use u3d_engine::{geometry::*, input::*, solve::*};

fn quad(t: &mut Vec<Tri>, face: usize, a: V, b: V, c: V, d: V) {
    t.push(Tri { face, p: [a, b, c] });
    t.push(Tri { face, p: [a, c, d] });
}

/// A straight body from a ring of points (counter-clockwise), an optional ring inside it, and a height. Faces: 0 below, 1 above, 2 outside, 3 inside.
fn tube(outer: &[[f64; 2]], inner: &[[f64; 2]], h: f64) -> Vec<Tri> {
    let mut t = Vec::new();
    let n = outer.len();
    for i in 0..n {
        let (a, b, c, d) = (outer[i], outer[(i + 1) % n], inner[i], inner[(i + 1) % n]);
        let p = |q: [f64; 2], z: f64| [q[0], q[1], z];
        quad(&mut t, 2, p(a, 0.0), p(b, 0.0), p(b, h), p(a, h));
        quad(&mut t, 3, p(d, 0.0), p(c, 0.0), p(c, h), p(d, h));
        quad(&mut t, 1, p(a, h), p(b, h), p(d, h), p(c, h));
        quad(&mut t, 0, p(b, 0.0), p(a, 0.0), p(c, 0.0), p(d, 0.0));
    }
    t
}

/// Faces 0..6: x-, x+, y-, y+, z-, z+.
fn block(s: V) -> Vec<Tri> {
    let [x, y, z] = s;
    let mut t = Vec::new();
    quad(&mut t, 0, [0., 0., 0.], [0., 0., z], [0., y, z], [0., y, 0.]);
    quad(&mut t, 1, [x, 0., 0.], [x, y, 0.], [x, y, z], [x, 0., z]);
    quad(&mut t, 2, [0., 0., 0.], [x, 0., 0.], [x, 0., z], [0., 0., z]);
    quad(&mut t, 3, [0., y, 0.], [0., y, z], [x, y, z], [x, y, 0.]);
    quad(&mut t, 4, [0., 0., 0.], [0., y, 0.], [x, y, 0.], [x, 0., 0.]);
    quad(&mut t, 5, [0., 0., z], [x, 0., z], [x, y, z], [0., y, z]);
    t
}

/// Turned about two axes, so that no face lies along the grid.
fn turned(t: Vec<Tri>, a: f64, b: f64) -> (Vec<Tri>, impl Fn(V) -> V) {
    let f = move |p: V| {
        let q = [p[0] * a.cos() - p[1] * a.sin(), p[0] * a.sin() + p[1] * a.cos(), p[2]];
        [q[0], q[1] * b.cos() - q[2] * b.sin(), q[1] * b.sin() + q[2] * b.cos()]
    };
    (t.into_iter().map(|t| Tri { face: t.face, p: t.p.map(f) }).collect(), f)
}

fn circle(r: f64, n: usize) -> Vec<[f64; 2]> {
    (0..n).map(|i| (i as f64 + 0.5) * std::f64::consts::TAU / n as f64).map(|a| [r * a.cos(), r * a.sin()]).collect()
}

fn near(got: f64, want: f64, part: f64, what: &str) {
    println!("{what}: {got:.5} for {want:.5} ({:+.2} %)", 100.0 * (got / want - 1.0));
    assert!((got - want).abs() <= part * want.abs(), "{what}: {got} for {want}");
}

fn balance(a: &Answer) {
    let (f, m) = a.holds.iter().fold((a.loads, a.turning), |(f, m), h| (add(f, h.1), add(m, h.2)));
    let size = a.holds.iter().map(|h| norm(h.1)).sum::<f64>() + norm(a.loads);
    assert!(norm(f) < 1e-4 * size && norm(m) < 1e-2 * size, "out of balance: {f:?} {m:?} of {size}");
}

const STEEL: (f64, f64) = (210000.0, 0.3);

#[test]
fn a_pulled_bar_that_lies_askew() {
    let (tris, f) = turned(block([100.0, 20.0, 10.0]), 0.4, 0.3);
    let way = f([1.0, 0.0, 0.0]);
    let p = Problem { e: STEEL.0, nu: STEEL.1, cell: 5.0, tris, holds: vec![(0, Hold::Slide), (2, Hold::Slide), (4, Hold::Slide)],
        forces: vec![(1, mul(way, 20000.0))], ..Default::default() };
    let a = solve(&p).unwrap();
    balance(&a);
    let q = f([60.0, 10.0, 5.0]);
    let (m, s) = a.at(a.grid.cell_at(q).unwrap(), q);
    near(mises(&s), 100.0, 0.002, "stress in the bar");
    near(dot(m, way), 100.0 / STEEL.0 * 60.0, 0.002, "stretch");
}

#[test]
fn a_cantilever_askew() {
    let (l, w, h, force) = (200.0, 20.0, 20.0, 1000.0);
    let (tris, f) = turned(block([l, w, h]), 0.5, 0.35);
    let down = f([0.0, 0.0, -1.0]);
    let p = Problem { e: STEEL.0, nu: STEEL.1, cell: 8.0, tris, holds: vec![(0, Hold::Fixed)], forces: vec![(1, mul(down, force))], ..Default::default() };
    let a = solve(&p).unwrap();
    println!("cells {} steps {}", a.grid.cells.len(), a.steps);
    balance(&a);
    let i = w * h * h * h / 12.0;
    let q = f([l, w / 2.0, h / 2.0]);
    let shear = force * l / (5.0 / 6.0 * w * h * STEEL.0 / 2.6);
    near(dot(a.at(a.grid.cell_at(sub(q, mul(f([1.0, 0.0, 0.0]), 1e-6))).unwrap(), q).0, down), force * l.powi(3) / (3.0 * STEEL.0 * i) + shear, 0.01, "tip");
    let q = f([l / 2.0, w / 2.0, h - 1e-6]);
    near(mises(&a.at(a.grid.cell_at(q).unwrap(), q).1), force * l / 2.0 * h / 2.0 / i, 0.02, "bending stress");
}

#[test]
fn a_thick_pipe_under_pressure() {
    let (ri, ro, h, q) = (20.0, 40.0, 12.0, 50.0);
    let p = Problem { e: STEEL.0, nu: STEEL.1, cell: 4.0, tris: tube(&circle(ro, 240), &circle(ri, 240), h),
        holds: vec![(0, Hold::Slide), (1, Hold::Slide)], pressures: vec![(3, q)], ..Default::default() };
    // held along its length only: a very soft body force free case would spin, so pin it by symmetry of the load
    let a = match solve(&p) { Ok(a) => a, Err(e) => panic!("{e}") };
    let hoop = |r: f64| q * ri * ri / (ro * ro - ri * ri) * (1.0 + ro * ro / (r * r));
    for (r, part) in [(ri + 0.05, 0.03), (30.0, 0.01), (ro - 0.05, 0.03)] {
        for turn in [0.3f64, 1.1, 2.5, 4.0] {
            let x = [r * turn.cos(), r * turn.sin(), h / 2.0];
            let s = a.at(a.grid.cell_at(x).unwrap(), x).1;
            let (c, n) = (turn.cos(), turn.sin());
            near(s[0] * n * n + s[1] * c * c - 2.0 * s[3] * n * c, hoop(r), part, &format!("hoop stress at r {r}"));
        }
    }
}

/// A plate w wide, 4 thick, with a hole of radius r in the middle, pulled along x with 100 MPa.
fn holed(w: f64, r: f64, cell: f64, askew: f64) -> (Answer, Problem) {
    let n = 160;
    let inner = circle(r, n);
    let outer: Vec<[f64; 2]> = inner.iter().map(|q| { let m = q[0].abs().max(q[1].abs()); [q[0] / m * w / 2.0, q[1] / m * w / 2.0] }).collect();
    let mut tris = tube(&outer, &inner, 4.0);
    for t in tris.iter_mut() { // ends of the plate get faces of their own
        for (f, s) in [(4, -1.0), (5, 1.0)] { if t.face == 2 && t.p.iter().all(|q| (q[0] - s * w / 2.0).abs() < 1e-6) { t.face = f; } }
    }
    let tris = turned(tris, askew, 0.0).0;
    let p = Problem { e: STEEL.0, nu: STEEL.1, cell, tris, holds: vec![(4, Hold::Slide), (0, Hold::Slide)], pressures: vec![(5, -100.0)], ..Default::default() };
    (solve(&p).unwrap(), p)
}

#[test]
fn a_plate_with_a_hole() {
    // Kirsch, corrected for the width: 3.03 times the stress far away
    for (cell, askew) in [(1.5, 0.0), (1.5, 0.3), (1.2, 0.8)] {
        let (a, p) = holed(60.0, 6.0, cell, askew);
        println!("cells {} steps {}", a.grid.cells.len(), a.steps);
        let (mut sum, mut n) = (0.0, 0.0);
        for s in skin(&a, &p).iter().filter(|s| s.face == 3) {
            let turn = s.at[1].atan2(s.at[0]) - askew;
            if turn.sin().abs() > 0.997 { sum += mises(&s.stress); n += 1.0; }
        }
        near(sum / n, 313.0, 0.05, "stress at the hole"); // Kt 3.13 for d/w 0.2 on the whole width
    }
}

#[test]
fn no_false_peak_where_a_cell_is_nearly_empty() {
    for (cell, askew) in [(3.0, 0.3), (2.6, 0.17), (2.3, 0.4), (2.9, 0.7), (3.3, 0.05), (2.5, 0.55)] {
        let (a, p) = holed(40.0, 6.0, cell, askew);
        let top = skin(&a, &p).into_iter().filter(|s| s.face == 3).map(|s| mises(&s.stress)).fold(0.0, f64::max);
        println!("cell {cell} turned {askew}: {top:.0}");
        assert!((300.0..430.0).contains(&top), "{top} at cell {cell}, turned {askew}"); // Kt 3.6 for d/w 0.3
    }
}

#[test]
fn what_nothing_holds_is_said() {
    let p = |holds| Problem { e: STEEL.0, nu: STEEL.1, cell: 5.0, tris: block([40.0, 20.0, 10.0]), holds, forces: vec![(1, [0.0, 0.0, -100.0])], ..Default::default() };
    assert!(solve(&p(vec![])).is_err());
    assert!(solve(&p(vec![(0, Hold::Slide)])).is_err(), "it can slide away");
    assert!(solve(&p(vec![(0, Hold::Fixed)])).is_ok());
}

#[test]
fn a_hole_smaller_than_a_cell_is_seen_by_looking_closer() {
    // Kirsch for d/w 0.067: 3.01 times the stress on the whole width, a little more inside the thickness
    for (cell, askew) in [(4.0, 0.0), (3.4, 0.5), (4.6, 0.25)] {
        let (a, mut p) = holed(60.0, 2.0, cell, askew);
        p.clear = Some(1.5); // the ends are held and pulled, and the outline has a bevel there
        let seen = closer(&a, &p);
        let best = seen.iter().max_by(|a, b| a.last().unwrap().peak.total_cmp(&b.last().unwrap().peak)).unwrap();
        println!("cell {cell}: {:?}", best.iter().map(|l| (l.cell, l.peak, l.at, l.face)).collect::<Vec<_>>());
        let (l, way) = (best.last().unwrap(), [askew.cos(), askew.sin()]);
        let along = l.stress[0] * way[0] * way[0] + l.stress[1] * way[1] * way[1] + 2.0 * l.stress[3] * way[0] * way[1];
        near(along, 306.0, 0.04, "stress along the plate, beside the small hole");
        assert!(best.last().unwrap().at[0].hypot(best.last().unwrap().at[1]) < 2.1);
    }
}

#[test]
fn looking_closer_changes_nothing_where_the_stress_is_even() {
    // along the edge of the pulled face the cut cells are a few per cent off, in the first answer as well: that must not grow
    let (tris, _) = turned(block([100.0, 20.0, 10.0]), 0.4, 0.3);
    let p = Problem { e: STEEL.0, nu: STEEL.1, cell: 5.0, tris, holds: vec![(0, Hold::Slide), (2, Hold::Slide), (4, Hold::Slide)],
        pressures: vec![(1, -100.0)], ..Default::default() };
    let a = solve(&p).unwrap();
    for l in closer(&a, &p) { println!("{:.2?}", l.iter().map(|l| (l.cell, l.peak, l.at, l.face)).collect::<Vec<_>>()); near(l.last().unwrap().peak, 100.0, 0.05, "even stress"); }
}
