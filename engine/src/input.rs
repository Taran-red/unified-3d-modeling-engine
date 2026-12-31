//! The question, as lines of text: mm, N, MPa.
use crate::geometry::{Tri, V};

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Hold {
    Fixed,
    Slide, // held only square to its face
}

#[derive(Default, Clone)]
pub struct Problem {
    pub e: f64,
    pub nu: f64,
    pub cell: f64,
    pub body: V, // N/mm3
    pub tris: Vec<Tri>,
    pub holds: Vec<(usize, Hold)>,
    pub forces: Vec<(usize, V)>, // the whole force on a face, spread evenly
    pub pressures: Vec<(usize, f64)>,
    pub probes: Vec<V>,
    pub looks: Vec<V>,  // places to look closer at besides the ones found
    pub clear: Option<f64>, // look closer at the highest stresses, but not this near a held face
}

pub fn read(text: &str) -> Result<Problem, String> {
    let mut p = Problem::default();
    for (n, line) in text.lines().enumerate() {
        let mut w = line.split_whitespace();
        let Some(key) = w.next() else { continue };
        let rest: Vec<&str> = w.collect();
        let bad = || format!("line {}: can't read '{}'", n + 1, line.chars().take(80).collect::<String>());
        let num = |i: usize| -> Result<f64, String> {
            rest.get(i).and_then(|s| s.parse::<f64>().ok()).filter(|x| x.is_finite()).ok_or_else(bad)
        };
        let face = || -> Result<usize, String> { rest.first().and_then(|s| s.parse().ok()).ok_or_else(bad) };
        let vec = |i: usize| -> Result<V, String> { Ok([num(i)?, num(i + 1)?, num(i + 2)?]) };
        match key {
            "material" => (p.e, p.nu) = (num(0)?, num(1)?),
            "cell" => p.cell = num(0)?,
            "body" => p.body = vec(0)?,
            "tri" => p.tris.push(Tri { face: face()?, p: [vec(1)?, vec(4)?, vec(7)?] }),
            "fixed" => p.holds.push((face()?, Hold::Fixed)),
            "slide" => p.holds.push((face()?, Hold::Slide)),
            "force" => p.forces.push((face()?, vec(1)?)),
            "pressure" => p.pressures.push((face()?, num(1)?)),
            "probe" => p.probes.push(vec(0)?),
            "look" => p.looks.push(vec(0)?),
            "closer" => p.clear = Some(num(0)?),
            _ => return Err(bad()),
        }
    }
    if !(p.e > 0.0 && p.nu > -1.0 && p.nu < 0.5 && p.cell > 0.0) {
        return Err("needs a material (E > 0, -1 < nu < 0.5) and a cell size".into());
    }
    if p.tris.len() < 4 {
        return Err("needs a closed surface".into());
    }
    let known: std::collections::HashSet<usize> = p.tris.iter().map(|t| t.face).collect();
    for f in p.holds.iter().map(|h| h.0).chain(p.forces.iter().map(|f| f.0)).chain(p.pressures.iter().map(|f| f.0)) {
        if !known.contains(&f) {
            return Err(format!("there is no face {f}"));
        }
    }
    Ok(p)
}
