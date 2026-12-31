//! u3d-engine strength <question.txt> <answer.txt>
//! u3d-engine dwg <drawing.dxf> <drawing.dwg> [more pairs]
use u3d_engine::{dwg, geometry::*, input, solve};

fn run(from: &str, to: &str) -> Result<(), String> {
    use std::fmt::Write;
    let p = input::read(&std::fs::read_to_string(from).map_err(|e| e.to_string())?)?;
    let a = solve::solve(&p)?;
    let g = &a.grid;
    let mut out = String::new();
    let f = |v: V| format!("{:.6e} {:.6e} {:.6e}", v[0], v[1], v[2]);
    writeln!(out, "grid {} cells {} nodes {} steps {} left {:.1e}", g.step.map(|s| format!("{s:.4}")).join(" "), g.cells.len(), g.nodes, a.steps, a.left).unwrap();
    writeln!(out, "loads {} {}", f(a.loads), f(a.turning)).unwrap();
    for (face, force, turn) in &a.holds { writeln!(out, "hold {face} {} {}", f(*force), f(*turn)).unwrap(); }
    let mut say = |key: String, q: V, c: Option<usize>| match c {
        Some(c) => {
            let (m, s) = a.at(c, q);
            writeln!(out, "{key} {} {} {:.6e} {}", f(q), f(m), solve::mises(&s), s.map(|x| format!("{x:.6e}")).join(" ")).unwrap();
        }
        None => writeln!(out, "{key} {} none", f(q)).unwrap(),
    };
    for q in &p.probes { say("probe".into(), *q, g.cell_at(*q)); }
    for s in solve::skin(&a, &p) {
        writeln!(out, "skin {} {} {} {:.6e} {}", s.face, f(s.at), f(s.moved), solve::mises(&s.stress), s.stress.map(|x| format!("{x:.6e}")).join(" ")).unwrap();
    }
    if p.clear.is_some() {
        for (i, seen) in solve::closer(&a, &p).iter().enumerate() {
            for l in seen { writeln!(out, "closer {i} {} {:.6e} {} {:.6e} {}", l.face, l.cell, f(l.at), l.peak, l.stress.map(|x| format!("{x:.6e}")).join(" ")).unwrap(); }
        }
    }
    std::fs::write(to, out).map_err(|e| e.to_string())
}

fn drawings(files: &[&str]) -> Result<(), String> {
    for pair in files.chunks(2) {
        let text = std::fs::read_to_string(pair[0]).map_err(|e| format!("{}: {e}", pair[0]))?;
        let made = dwg::convert(&text).map_err(|e| format!("{}: {e}", pair[0]))?;
        std::fs::write(pair[1], made).map_err(|e| format!("{}: {e}", pair[1]))?;
    }
    Ok(())
}

fn main() {
    let a: Vec<String> = std::env::args().skip(1).collect();
    let done = match a.iter().map(String::as_str).collect::<Vec<_>>()[..] {
        ["strength", from, to] => run(from, to),
        ["dwg", ref files @ ..] if !files.is_empty() && files.len() % 2 == 0 => drawings(files),
        ["--version"] => { println!("u3d-engine {}", env!("CARGO_PKG_VERSION")); Ok(()) }
        _ => Err("usage: u3d-engine strength <question.txt> <answer.txt> | dwg <drawing.dxf> <drawing.dwg> [more pairs]".into()),
    };
    if let Err(e) = done {
        eprintln!("{e}");
        std::process::exit(1);
    }
}
