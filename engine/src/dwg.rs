//! Writes a drawing as DWG (AutoCAD 2000, AC1015), from the published description of the format by the Open Design Alliance.
//! Reads what this project's DXF files hold, and most of what other 2D drawings do: layers, dashed line types, text and dimension styles, blocks with
//! attributes, lines, curves, areas full or hatched, words, dimensions, leaders, one layout with viewports.
//! Anything else in a DXF is an error, not left out silently.
use std::collections::HashMap;

type Out<T> = Result<T, String>;
type Tags = Vec<(i32, String)>;

// ---- bits

#[derive(Default, Clone)]
struct Bits { b: Vec<u8>, n: usize }

impl Bits {
    fn bit(&mut self, on: bool) {
        if self.n % 8 == 0 { self.b.push(0); }
        if on { *self.b.last_mut().unwrap() |= 0x80 >> (self.n % 8); }
        self.n += 1;
    }
    fn two(&mut self, v: u8) { self.bit(v & 2 != 0); self.bit(v & 1 != 0); }
    fn rc(&mut self, v: u8) { for k in (0..8).rev() { self.bit(v >> k & 1 != 0); } }
    fn raw(&mut self, v: &[u8]) { for &x in v { self.rc(x); } }
    fn rl(&mut self, v: u32) { self.raw(&v.to_le_bytes()); }
    fn rd(&mut self, v: f64) { self.raw(&v.to_le_bytes()); }
    fn bs(&mut self, v: i32) {
        match v {
            0 => self.two(2),
            256 => self.two(3),
            1..=255 => { self.two(1); self.rc(v as u8); }
            _ => { self.two(0); self.raw(&(v as u16).to_le_bytes()); }
        }
    }
    fn bl(&mut self, v: u32) {
        match v {
            0 => self.two(2),
            1..=255 => { self.two(1); self.rc(v as u8); }
            _ => { self.two(0); self.rl(v); }
        }
    }
    fn bd(&mut self, v: f64) {
        if v == 0.0 { self.two(2) } else if v == 1.0 { self.two(1) } else { self.two(0); self.rd(v); }
    }
    fn bds(&mut self, v: &[f64]) { for &x in v { self.bd(x); } }
    fn rds(&mut self, v: &[f64]) { for &x in v { self.rd(x); } }
    fn dd(&mut self, v: f64, usual: f64) { if v.to_bits() == usual.to_bits() { self.two(0) } else { self.two(3); self.rd(v); } }
    /// A direction out of the paper, and a thickness: one bit when they are what they usually are.
    fn out_of(&mut self, v: [f64; 3]) { let flat = v == [0.0, 0.0, 1.0]; self.bit(flat); if !flat { self.bds(&v); } }
    fn thick(&mut self, v: f64) { self.bit(v == 0.0); if v != 0.0 { self.bd(v); } }
    fn tv(&mut self, s: &[u8]) { self.bs(s.len() as i32); self.raw(s); }
    /// A handle: what kind of reference, how many bytes, the bytes from the largest.
    fn h(&mut self, code: u8, to: u32) {
        let bytes: Vec<u8> = to.to_be_bytes().into_iter().skip_while(|&x| x == 0).collect();
        self.rc(code << 4 | bytes.len() as u8);
        self.raw(&bytes);
    }
    fn add(&mut self, o: &Bits) { for k in 0..o.n { self.bit(o.b[k / 8] >> (7 - k % 8) & 1 != 0); } }
}

/// The check sum used all over the format: CRC-16 with the polynomial 0xA001.
fn crc(start: u16, data: &[u8]) -> u16 {
    data.iter().fold(start, |c, &x| (0..8).fold(c ^ x as u16, |c, _| if c & 1 != 0 { c >> 1 ^ 0xA001 } else { c >> 1 }))
}

fn modular(mut v: u32, out: &mut Vec<u8>) {
    while v > 0x7f { out.push(v as u8 | 0x80); v >>= 7; }
    out.push(v as u8);
}

fn signed(v: i64, out: &mut Vec<u8>) {
    let (minus, mut v) = (v < 0, v.unsigned_abs());
    while v > 0x3f { out.push(v as u8 & 0x7f | 0x80); v >>= 7; }
    out.push(v as u8 | if minus { 0x40 } else { 0 });
}

/// Words in the file's code page (1252); what it doesn't have is written as \U+XXXX.
fn words(s: &str) -> Vec<u8> {
    const HIGH: [u32; 32] = [0x20AC, 0, 0x201A, 0x192, 0x201E, 0x2026, 0x2020, 0x2021, 0x2C6, 0x2030, 0x160, 0x2039, 0x152, 0, 0x17D, 0,
        0, 0x2018, 0x2019, 0x201C, 0x201D, 0x2022, 0x2013, 0x2014, 0x2DC, 0x2122, 0x161, 0x203A, 0x153, 0, 0x17E, 0x178];
    let mut out = vec![];
    for c in s.chars() {
        let v = c as u32;
        if v < 0x80 || (0xA0..0x100).contains(&v) { out.push(v as u8); }
        else if let Some(k) = HIGH.iter().position(|&x| x == v) { out.push(0x80 + k as u8); }
        else { for u in c.encode_utf16(&mut [0; 2]) { out.extend(format!("\\U+{u:04X}").bytes()); } }
    }
    out
}

// ---- the DXF

fn tags(text: &str) -> Out<Tags> {
    let l: Vec<&str> = text.lines().collect();
    l.chunks(2).filter(|p| p.len() == 2).map(|p| p[0].trim().parse().map(|c| (c, p[1].to_string())).map_err(|_| format!("no group code: {:?}", p[0]))).collect()
}

struct Item { kind: String, t: Tags }

impl Item {
    fn all(&self, code: i32) -> impl Iterator<Item = &str> + '_ { self.t.iter().filter(move |p| p.0 == code).map(|p| p.1.as_str()) }
    fn word(&self, code: i32, other: &str) -> String { self.all(code).next().unwrap_or(other).to_string() }
    fn num(&self, code: i32, other: f64) -> Out<f64> {
        match self.all(code).next() {
            None => Ok(other),
            Some(v) => v.trim().parse().ok().filter(|x: &f64| x.is_finite()).ok_or(format!("{}: {code} is {v:?}", self.kind)),
        }
    }
    fn int(&self, code: i32, other: i32) -> Out<i32> { Ok(self.num(code, other as f64)? as i32) }
    fn point(&self, code: i32, other: [f64; 3]) -> Out<[f64; 3]> {
        Ok([self.num(code, other[0])?, self.num(code + 10, other[1])?, self.num(code + 20, other[2])?])
    }
}

fn items(t: &[(i32, String)]) -> Vec<Item> {
    let mut out: Vec<Item> = vec![];
    for (c, v) in t {
        if *c == 0 { out.push(Item { kind: v.clone(), t: vec![] }); } else if let Some(i) = out.last_mut() { i.t.push((*c, v.clone())); }
    }
    for i in &mut out { // columns of newer files, which repeat what stands before them
        if i.kind == "MTEXT" { if let Some(at) = i.t.iter().position(|p| p.0 == 101) { i.t.truncate(at); } }
    }
    out
}

/// A thing with what belongs to it: a block's attributes or a polyline's points, and the mark at their end.
struct Thing { e: Item, own: Vec<Item>, end: Option<Item> }

fn things(all: Vec<Item>) -> Out<Vec<Thing>> {
    let mut out: Vec<Thing> = vec![];
    let mut open = false;
    for i in all {
        match i.kind.as_str() {
            "ATTRIB" | "VERTEX" | "SEQEND" => {
                let last = out.last_mut().filter(|_| open).ok_or(format!("a {} that belongs to nothing", i.kind))?;
                if i.kind == "SEQEND" { last.end = Some(i); open = false; } else { last.own.push(i); }
            }
            _ => {
                if open { return Err(format!("a {} without its end", out.last().unwrap().e.kind)); }
                open = i.kind == "POLYLINE" || i.kind == "INSERT" && i.int(66, 0)? != 0;
                out.push(Thing { e: i, own: vec![], end: None });
            }
        }
    }
    if open { return Err("a block or polyline without its end".into()); }
    Ok(out)
}

fn section<'a>(t: &'a Tags, name: &str) -> &'a [(i32, String)] {
    let Some(a) = (1..t.len()).find(|&i| t[i].0 == 2 && t[i].1 == name && t[i - 1] == (0, "SECTION".into())) else { return &[] };
    let b = (a..t.len()).find(|&i| t[i] == (0, "ENDSEC".into())).unwrap_or(t.len());
    &t[a + 1..b]
}

// ---- the file

const ROOTS: [(u32, i32); 10] = [(1, 48), (2, 50), (3, 52), (5, 56), (6, 60), (7, 62), (8, 64), (9, 66), (0xA, 68), (0xB, 70)]; // tables: handle, type
const NAMED: u32 = 0xC;
const GROUPS: u32 = 0xD;
const PLOTSTYLES: u32 = 0xE;
const NORMAL: u32 = 0xF;
const ACAD: u32 = 0x12;
const MLINES: u32 = 0x17;
const MLINE: u32 = 0x18;
const SETUPS: u32 = 0x19;
const LAYOUTS: u32 = 0x1A;
const FIRST: u32 = 0x30;
const WEIGHTS: [i32; 24] = [0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90, 100, 106, 120, 140, 158, 200, 211];

fn weight(v: i32) -> Out<u8> {
    match v {
        -1 => Ok(29),
        -2 => Ok(30),
        -3 => Ok(31),
        _ => WEIGHTS.iter().position(|&w| w == v).map(|k| k as u8).ok_or(format!("a line weight of {v}")),
    }
}

struct File { objects: Vec<(u32, Vec<u8>)>, next: u32 }

impl File {
    fn new_handle(&mut self) -> u32 { self.next += 1; self.next - 1 }
    /// An object: its own data and its references.
    fn put(&mut self, handle: u32, kind: i32, body: &Bits, refs: &Bits) {
        let mut own = Bits::default();
        own.h(0, handle);
        own.bs(0); // no extended data
        own.add(body);
        let mut head = Bits::default();
        head.bs(kind);
        let mut all = head.clone();
        all.rl((head.n + 32 + own.n) as u32);
        all.add(&own);
        all.add(refs);
        let mut out = vec![];
        let n = all.b.len();
        if n < 0x8000 { out.extend((n as u16).to_le_bytes()); } else {
            out.extend((n as u16 & 0x7fff | 0x8000).to_le_bytes());
            out.extend(((n >> 15) as u16).to_le_bytes());
        }
        out.extend(&all.b);
        out.extend(crc(0xC0C1, &out).to_le_bytes());
        self.objects.push((handle, out));
    }
    /// A table: its entries, and those it keeps apart.
    fn table(&mut self, of: usize, entries: &[u32], hard: &[u32]) {
        let (mut b, mut r) = (Bits::default(), Bits::default());
        b.bl(0);
        b.bl(entries.len() as u32);
        if ROOTS[of].1 == 68 { b.rc(0); } // dimension styles have a byte more
        r.h(4, 0);
        r.h(3, 0);
        for &e in entries { r.h(2, e); }
        for &e in hard { r.h(3, e); }
        self.put(ROOTS[of].0, ROOTS[of].1, &b, &r);
    }
    fn dictionary(&mut self, handle: u32, owner: u32, entries: &[(&[u8], u32)], usual: Option<u32>) {
        let (mut b, mut r) = (Bits::default(), Bits::default());
        b.bl(0);
        b.bl(entries.len() as u32);
        b.bs(1);
        b.rc(0);
        r.h(4, owner);
        r.h(3, 0);
        for (name, to) in entries { b.tv(name); r.h(2, *to); }
        if let Some(u) = usual { r.h(5, u); }
        self.put(handle, if usual.is_some() { 500 } else { 42 }, &b, &r);
    }
}

/// What every entry of a table starts with.
fn entry(name: &[u8]) -> Bits {
    let mut b = Bits::default();
    b.bl(0);
    b.tv(name);
    b.bit(true);
    b.bs(0);
    b.bit(false);
    b
}

fn refs(owner: u32) -> Bits {
    let mut r = Bits::default();
    r.h(4, owner);
    r.h(3, 0);
    r.h(5, 0);
    r
}

/// Handles by name; those of blocks and text styles also by the handle they have in the DXF.
struct Named { layers: HashMap<String, u32>, lines: HashMap<String, u32>, styles: HashMap<String, u32>, blocks: HashMap<String, u32>, sizes: HashMap<String, u32>, old: HashMap<String, u32> }

fn look(m: &HashMap<String, u32>, name: &str, what: &str) -> Out<u32> { m.get(&name.to_uppercase()).copied().ok_or(format!("no {what} named {name:?}")) }

const FLAT: [f64; 3] = [0.0, 0.0, 1.0];

/// One outline of a hatch: a polyline, or edges of several kinds.
fn outline(path: &Item, b: &mut Bits, derived: &mut bool) -> Out<()> {
    let x = |v: &str| v.trim().parse::<f64>().map_err(|_| format!("HATCH: {v:?}"));
    let kind = path.int(92, 0)?;
    *derived |= kind & 4 != 0;
    b.bl(kind as u32);
    if kind & 2 != 0 {
        let bent = path.int(72, 0)? != 0;
        let (at, ys, bends): (Vec<&str>, Vec<&str>, Vec<&str>) = (path.all(10).collect(), path.all(20).collect(), path.all(42).collect());
        if at.len() != ys.len() || at.len() != path.int(93, 0)? as usize || bent && bends.len() != at.len() { return Err("a hatch with an outline that breaks off".into()); }
        b.bit(bent);
        b.bit(path.int(73, 1)? != 0);
        b.bl(at.len() as u32);
        for k in 0..at.len() {
            b.rds(&[x(at[k])?, x(ys[k])?]);
            if bent { b.bd(x(bends[k])?); }
        }
    } else {
        let at: Vec<usize> = (0..path.t.len()).filter(|&k| path.t[k].0 == 72).chain([path.t.len()]).collect();
        if at.len() as i32 - 1 != path.int(93, 0)? { return Err("a hatch with fewer edges than it says".into()); }
        b.bl(at.len() as u32 - 1);
        for w in at.windows(2) {
            let edge = Item { kind: "HATCH".into(), t: path.t[w[0]..w[1]].to_vec() };
            let (what, p, q) = (edge.int(72, 0)?, edge.point(10, [0.0; 3])?, edge.point(11, [0.0; 3])?);
            b.rc(what as u8);
            if what == 4 {
                let list = |c: i32| edge.all(c).map(x).collect::<Out<Vec<f64>>>();
                let (knots, xs, ys, weights, rational) = (list(40)?, list(10)?, list(20)?, list(42)?, edge.int(73, 0)? != 0);
                if xs.is_empty() || xs.len() != ys.len() || rational && weights.len() != xs.len() { return Err("a HATCH with an edge that breaks off".into()); }
                b.bl(edge.int(94, 3)? as u32);
                b.bit(rational);
                b.bit(edge.int(74, 0)? != 0);
                b.bl(knots.len() as u32);
                b.bl(xs.len() as u32);
                b.bds(&knots);
                for k in 0..xs.len() { b.rds(&[xs[k], ys[k]]); if rational { b.bd(weights[k]); } }
                continue;
            }
            b.rds(&p[..2]);
            match what {
                1 => { b.rds(&q[..2]); continue; }
                2 => {}
                3 => b.rds(&q[..2]),
                _ => return Err("a HATCH with an edge of an unknown kind".into()),
            }
            b.bds(&[edge.num(40, 1.0)?, edge.num(50, 0.0)?.to_radians(), edge.num(51, 360.0)?.to_radians()]);
            b.bit(edge.int(73, 1)? != 0);
        }
    }
    b.bl(0);
    Ok(())
}

/// An entity's data after what all entities share.
fn drawn(e: &Item, by: &Named, b: &mut Bits, r: &mut Bits) -> Out<i32> {
    let (up, thick) = (e.point(210, FLAT)?, e.num(39, 0.0)?);
    Ok(match e.kind.as_str() {
        "LWPOLYLINE" => {
            let (flags, wide, high) = (e.int(70, 0)?, e.num(43, 0.0)?, e.num(38, 0.0)?);
            let (mut at, mut bends, mut wides): (Vec<[f64; 2]>, Vec<f64>, Vec<[f64; 2]>) = (vec![], vec![], vec![]);
            for (c, v) in &e.t {
                let x = || v.trim().parse::<f64>().map_err(|_| format!("LWPOLYLINE: {c} is {v:?}"));
                match c {
                    10 => { at.push([x()?, 0.0]); bends.push(0.0); wides.push([0.0; 2]); }
                    20 => at.last_mut().ok_or("LWPOLYLINE: y before x")?[1] = x()?,
                    42 => *bends.last_mut().ok_or("LWPOLYLINE: a bulge before its point")? = x()?,
                    40 | 41 => wides.last_mut().ok_or("LWPOLYLINE: a width before its point")?[(c - 40) as usize] = x()?,
                    _ => {}
                }
            }
            if at.is_empty() { return Err("a polyline without points".into()); }
            let (bent, wider) = (bends.iter().any(|&x| x != 0.0), wides.iter().any(|x| x != &[0.0; 2]));
            b.bs(if up != FLAT { 1 } else { 0 } | if wider { 32 } else { 0 } | if flags & 1 != 0 { 512 } else { 0 } | if flags & 128 != 0 { 256 } else { 0 } | if wide != 0.0 { 4 } else { 0 }
                | if high != 0.0 { 8 } else { 0 } | if thick != 0.0 { 2 } else { 0 } | if bent { 16 } else { 0 });
            for v in [wide, high, thick] { if v != 0.0 { b.bd(v); } }
            if up != FLAT { b.bds(&up); }
            b.bl(at.len() as u32);
            if bent { b.bl(at.len() as u32); }
            if wider { b.bl(at.len() as u32); }
            b.rds(&at[0]);
            for p in at.windows(2) { b.dd(p[1][0], p[0][0]); b.dd(p[1][1], p[0][1]); }
            if bent { b.bds(&bends); }
            if wider { for w in &wides { b.bds(w); } }
            77
        }
        "CIRCLE" | "ARC" => {
            b.bds(&e.point(10, [0.0; 3])?);
            b.bd(e.num(40, 0.0)?);
            b.thick(thick);
            b.out_of(up);
            if e.kind == "CIRCLE" { return Ok(18); }
            for c in [50, 51] { b.bd(e.num(c, 0.0)?.to_radians()); }
            17
        }
        "LINE" => {
            let (p, q) = (e.point(10, [0.0; 3])?, e.point(11, [0.0; 3])?);
            let level = p[2] == 0.0 && q[2] == 0.0;
            b.bit(level);
            for k in 0..if level { 2 } else { 3 } { b.rd(p[k]); b.dd(q[k], p[k]); }
            b.thick(thick);
            b.out_of(up);
            19
        }
        "POINT" => {
            b.bds(&e.point(10, [0.0; 3])?);
            b.thick(thick);
            b.out_of(up);
            b.bd(e.num(50, 0.0)?.to_radians());
            27
        }
        "SOLID" | "TRACE" => {
            b.thick(thick);
            b.bd(e.num(30, 0.0)?);
            let third = e.point(12, [0.0; 3])?;
            for p in [e.point(10, [0.0; 3])?, e.point(11, [0.0; 3])?, third, e.point(13, third)?] { b.rds(&p[..2]); }
            b.out_of(up);
            if e.kind == "SOLID" { 31 } else { 32 }
        }
        "ELLIPSE" => {
            b.bds(&e.point(10, [0.0; 3])?);
            b.bds(&e.point(11, [1.0, 0.0, 0.0])?);
            b.bds(&up);
            b.bds(&[e.num(40, 1.0)?, e.num(41, 0.0)?, e.num(42, std::f64::consts::TAU)?]);
            35
        }
        "SPLINE" => {
            let list = |c: i32| e.all(c).map(|v| v.trim().parse::<f64>().map_err(|_| format!("SPLINE: {v:?}"))).collect::<Out<Vec<f64>>>();
            let (knots, weights, x, y, z, flags) = (list(40)?, list(41)?, list(10)?, list(20)?, list(30)?, e.int(70, 0)?);
            if x.is_empty() || x.len() != y.len() || x.len() != z.len() || !(weights.is_empty() || weights.len() == x.len()) { return Err("a SPLINE without its control points".into()); }
            b.bl(1);
            b.bl(e.int(71, 3)? as u32);
            for on in [!weights.is_empty(), flags & 1 != 0, flags & 2 != 0] { b.bit(on); }
            b.bds(&[e.num(42, 1e-7)?, e.num(43, 1e-7)?]);
            b.bl(knots.len() as u32);
            b.bl(x.len() as u32);
            b.bit(!weights.is_empty());
            b.bds(&knots);
            for k in 0..x.len() { b.bds(&[x[k], y[k], z[k]]); if !weights.is_empty() { b.bd(weights[k]); } }
            36
        }
        "POLYLINE" => {
            if e.int(70, 0)? & (8 | 16 | 64) != 0 { return Err("a POLYLINE in space".into()); }
            b.bs(e.int(70, 0)?);
            b.bs(e.int(75, 0)?);
            b.bds(&[e.num(40, 0.0)?, e.num(41, 0.0)?]);
            b.thick(thick);
            b.bd(e.num(30, 0.0)?);
            b.out_of(up);
            15
        }
        "VERTEX" => {
            b.rc(e.int(70, 0)? as u8);
            b.bds(&e.point(10, [0.0; 3])?);
            b.bds(&[e.num(40, 0.0)?, e.num(41, 0.0)?, e.num(42, 0.0)?, e.num(50, 0.0)?.to_radians()]);
            10
        }
        "INSERT" => {
            let (across, along) = (e.int(70, 1)?.max(1), e.int(71, 1)?.max(1));
            let size = [e.num(41, 1.0)?, e.num(42, 1.0)?, e.num(43, 1.0)?];
            b.bds(&e.point(10, [0.0; 3])?);
            if size == [1.0; 3] { b.two(3); } else { b.two(0); b.rd(size[0]); b.dd(size[1], size[0]); b.dd(size[2], size[0]); }
            b.bd(e.num(50, 0.0)?.to_radians());
            b.bds(&up);
            b.bit(e.int(66, 0)? != 0);
            let rows = across * along > 1;
            if rows { b.bs(across); b.bs(along); b.bds(&[e.num(44, 0.0)?, e.num(45, 0.0)?]); }
            r.h(5, look(&by.blocks, &e.word(2, ""), "block")?);
            if rows { 8 } else { 7 }
        }
        "DIMENSION" => {
            let flags = e.int(70, 0)?;
            b.bds(&up);
            b.rds(&e.point(11, [0.0; 3])?[..2]);
            b.bd(e.num(31, 0.0)?);
            b.rc(if flags & 128 == 0 { 1 } else { 0 } | if flags & 32 != 0 { 2 } else { 0 });
            b.tv(&words(&e.word(1, "")));
            b.bds(&[e.num(53, 0.0)?.to_radians(), e.num(51, 0.0)?.to_radians(), 1.0, 1.0, 1.0, 0.0]);
            b.bs(e.int(71, 5)?);
            b.bs(e.int(72, 1)?);
            b.bds(&[e.num(41, 1.0)?, e.num(42, 0.0)?]);
            b.rds(&e.point(12, [0.0; 3])?[..2]);
            let (kind, points): (i32, &[i32]) = match flags & 7 {
                0 => (21, &[13, 14, 10]),
                1 => (22, &[13, 14, 10]),
                2 => (24, &[13, 14, 15, 10]),
                3 => (26, &[15, 10]),
                4 => (25, &[10, 15]),
                5 => (23, &[10, 13, 14, 15]),
                6 => (20, &[10, 13, 14]),
                _ => return Err("a DIMENSION of an unknown kind".into()),
            };
            if kind == 24 { b.rds(&e.point(16, [0.0; 3])?[..2]); }
            for &c in points { b.bds(&e.point(c, [0.0; 3])?); }
            match kind {
                21 | 22 => b.bd(e.num(52, 0.0)?.to_radians()),
                25 | 26 => b.bd(e.num(40, 0.0)?),
                20 => b.rc((flags & 64 != 0) as u8),
                _ => {}
            }
            if kind == 21 { b.bd(e.num(50, 0.0)?.to_radians()); }
            r.h(5, look(&by.sizes, &e.word(3, "Standard"), "dimension style")?);
            r.h(5, look(&by.blocks, &e.word(2, ""), "block")?);
            kind
        }
        "LEADER" => {
            // on its own: the words at its end stay, but don't move with it any more
            let (x, y, z): (Vec<&str>, Vec<&str>, Vec<&str>) = (e.all(10).collect(), e.all(20).collect(), e.all(30).collect());
            if x.len() < 2 || x.len() != y.len() || x.len() != z.len() { return Err("a LEADER without its points".into()); }
            let number = |v: &str| v.trim().parse::<f64>().map_err(|_| format!("LEADER: {v:?}"));
            b.bit(false);
            b.bs(3);
            b.bs(e.int(72, 0)?);
            b.bl(x.len() as u32);
            for k in 0..x.len() { b.bds(&[number(x[k])?, number(y[k])?, number(z[k])?]); }
            b.bds(&[number(x[0])?, number(y[0])?, number(z[0])?]);
            b.bds(&up);
            b.bds(&e.point(211, [1.0, 0.0, 0.0])?);
            b.bds(&e.point(212, [0.0; 3])?);
            b.bds(&e.point(213, [0.0; 3])?);
            b.bds(&[e.num(40, 0.0)?, e.num(41, 0.0)?]);
            b.bit(e.int(74, 0)? != 0);
            b.bit(e.int(71, 1)? != 0);
            b.bs(0);
            b.bit(false);
            b.bit(false);
            r.h(5, 0);
            r.h(5, look(&by.sizes, &e.word(3, "Standard"), "dimension style")?);
            45
        }
        "TEXT" | "ATTRIB" | "ATTDEF" => {
            if e.t.iter().any(|p| p.0 == 101) { return Err(format!("an {} with several lines", e.kind)); }
            let (at, other) = (e.point(10, [0.0; 3])?, e.point(11, [0.0; 3])?);
            b.rc((at[2] == 0.0) as u8); // all but, mostly, the height above the plane
            if at[2] != 0.0 { b.rd(at[2]); }
            b.rds(&at[..2]);
            b.dd(other[0], at[0]);
            b.dd(other[1], at[1]);
            b.out_of(up);
            b.thick(thick);
            b.rd(e.num(51, 0.0)?.to_radians());
            b.rd(e.num(50, 0.0)?.to_radians());
            b.rd(e.num(40, 1.0)?);
            b.rd(e.num(41, 1.0)?);
            b.tv(&words(&e.word(1, "")));
            r.h(5, look(&by.styles, &e.word(7, "Standard"), "text style")?);
            for c in [71, 72, if e.kind == "TEXT" { 73 } else { 74 }] { b.bs(e.int(c, 0)?); }
            if e.kind == "TEXT" { return Ok(1); }
            b.tv(&words(&e.word(2, "")));
            b.bs(e.int(73, 0)?);
            b.rc(e.int(70, 0)? as u8);
            if e.kind == "ATTRIB" { return Ok(2); }
            b.tv(&words(&e.word(3, "")));
            3
        }
        "MTEXT" => {
            let turn = e.num(50, 0.0)?.to_radians();
            let way = if e.all(11).next().is_some() { e.point(11, [1.0, 0.0, 0.0])? } else { [turn.cos(), turn.sin(), 0.0] };
            let text: String = e.all(3).chain(e.all(1)).collect();
            let high = e.num(40, 1.0)?;
            b.bds(&e.point(10, [0.0; 3])?);
            b.bds(&up);
            b.bds(&way);
            b.bds(&[e.num(41, 0.0)?, high]);
            b.bs(e.int(71, 1)?);
            b.bs(e.int(72, 1)?);
            b.bds(&[high, high * 0.7 * text.chars().count() as f64]); // about the room it takes
            b.tv(&words(&text));
            b.bs(e.int(73, 1)?);
            b.bd(e.num(44, 1.0)?);
            b.bit(false);
            r.h(5, look(&by.styles, &e.word(7, "Standard"), "text style")?);
            44
        }
        "HATCH" => {
            let full = e.int(70, 0)? == 1;
            if e.int(450, 0)? != 0 { return Err("a HATCH that changes from one colour to another".into()); }
            b.bd(e.num(30, 0.0)?);
            b.bds(&up);
            b.tv(&words(&e.word(2, "SOLID")));
            b.bit(full);
            b.bit(false);
            b.bl(e.int(91, 0)? as u32);
            // its outlines: 92 kind, 93 how many points or edges, 97 how many things it belongs to (330 for each), which isn't kept
            let from = e.t.iter().position(|p| p.0 == 91).ok_or("a hatch without outlines")? + 1;
            let to = e.t.iter().position(|p| p.0 == 75).ok_or("a hatch without a style")?;
            let (mut paths, mut derived) = (0, false);
            let starts: Vec<usize> = (from..to).filter(|&k| e.t[k].0 == 92).chain([to]).collect();
            for w in starts.windows(2) {
                outline(&Item { kind: "HATCH".into(), t: e.t[w[0]..w[1]].to_vec() }, b, &mut derived)?;
                paths += 1;
            }
            if paths != e.int(91, 0)? { return Err("a hatch with fewer outlines than it says".into()); }
            let rest = Item { kind: "HATCH".into(), t: e.t[to..].to_vec() };
            b.bs(rest.int(75, 0)?);
            b.bs(rest.int(76, 1)?);
            if !full {
                b.bds(&[rest.num(52, 0.0)?.to_radians(), rest.num(41, 1.0)?]);
                b.bit(rest.int(77, 0)? != 0);
                b.bs(rest.int(78, 0)?);
                let at: Vec<usize> = (0..rest.t.len()).filter(|&k| rest.t[k].0 == 53).chain([rest.t.len()]).collect();
                if at.len() as i32 - 1 != rest.int(78, 0)? { return Err("a hatch with fewer lines in its pattern than it says".into()); }
                for w in at.windows(2) {
                    let line = Item { kind: "HATCH".into(), t: rest.t[w[0]..w[1]].to_vec() };
                    let dashes: Vec<f64> = line.all(49).map(|v| v.trim().parse().map_err(|_| format!("HATCH: {v:?}"))).collect::<Out<_>>()?;
                    b.bds(&[line.num(53, 0.0)?.to_radians(), line.num(43, 0.0)?, line.num(44, 0.0)?, line.num(45, 0.0)?, line.num(46, 0.0)?]);
                    b.bs(dashes.len() as i32);
                    b.bds(&dashes);
                }
            }
            if derived { b.bd(rest.num(47, 1.0)?); }
            b.bl(0);
            78
        }
        "VIEWPORT" => {
            b.bds(&e.point(10, [0.0; 3])?);
            b.bds(&[e.num(40, 1.0)?, e.num(41, 1.0)?]);
            b.bds(&e.point(17, [0.0; 3])?);
            b.bds(&e.point(16, [0.0, 0.0, 1.0])?);
            b.bds(&[e.num(51, 0.0)?.to_radians(), e.num(45, 1.0)?, e.num(42, 50.0)?, 0.0, 0.0, 0.0]);
            for (c, other) in [(12, 0.0), (13, 0.0), (14, 10.0), (15, 10.0)] { b.rds(&[e.num(c, other)?, e.num(c + 10, other)?]); }
            b.bs(e.int(72, 100)?);
            b.bl(0);
            b.bl(e.num(90, 0.0)? as u32);
            b.tv(b"");
            b.rc(0);
            b.bit(true);
            b.bit(true);
            b.bds(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0]);
            b.bs(0);
            r.h(4, 0);
            for _ in 0..3 { r.h(5, 0); }
            34
        }
        other => return Err(format!("{other} is nothing this program writes as DWG")),
    })
}

/// What an entity stands in: the model, the paper, or something with this handle.
#[derive(Clone, Copy, PartialEq)]
enum Home { Model, Paper, In(u32) }

/// The start of an entity: where it is, what comes before and after it, its layer, line and colour.
fn common(e: Option<&Item>, by: &Named, home: Home, before: Option<u32>, after: Option<u32>, h: u32) -> Out<(Bits, Bits)> {
    let (mut b, mut r) = (Bits::default(), Bits::default());
    let line = e.map_or("BYLAYER".into(), |e| e.word(6, "BYLAYER").to_uppercase());
    let beside = before == Some(h - 1) && after == Some(h + 1);
    b.bit(false);
    b.two(match home { Home::In(_) => 0, Home::Paper => 1, Home::Model => 2 });
    b.bl(0);
    b.bit(beside);
    b.bs(e.map_or(Ok(256), |e| e.int(62, 256))?);
    b.bd(e.map_or(Ok(1.0), |e| e.num(48, 1.0))?);
    b.two(match line.as_str() { "BYLAYER" => 0, "BYBLOCK" => 1, "CONTINUOUS" => 2, _ => 3 });
    b.two(0);
    b.bs(e.map_or(Ok(0), |e| e.int(60, 0))?);
    b.rc(weight(e.map_or(Ok(-1), |e| e.int(370, -1))?)?);
    if let Home::In(to) = home { r.h(4, to); }
    r.h(3, 0);
    if !beside { r.h(4, before.unwrap_or(0)); r.h(4, after.unwrap_or(0)); }
    r.h(5, look(&by.layers, &e.map_or("0".into(), |e| e.word(8, "0")), "layer")?);
    if !matches!(line.as_str(), "BYLAYER" | "BYBLOCK" | "CONTINUOUS") { r.h(5, look(&by.lines, &line, "line type")?); }
    Ok((b, r))
}

/// A row of things and what is in each: their data goes into the file. Returns the first and the last; `uses` collects which block stands where.
fn row(f: &mut File, all: &[Thing], by: &Named, home: Home, uses: &mut HashMap<u32, Vec<u32>>) -> Out<Vec<u32>> {
    let first = f.next;
    f.next += all.len() as u32;
    let n = all.len() as u32;
    let mut out = vec![];
    for (k, thing) in all.iter().enumerate() {
        let h = first + k as u32;
        let (mut b, mut r) = common(Some(&thing.e), by, home, (k > 0).then(|| h - 1), (k as u32 + 1 < n).then(|| h + 1), h)?;
        let mut own = Bits::default();
        let kind = drawn(&thing.e, by, &mut b, &mut own)?;
        if let Some(end) = &thing.end {
            let parts = f.next;
            let m = thing.own.len() as u32;
            f.next += m + 1;
            for (j, e) in thing.own.iter().enumerate() {
                let (at, j) = (parts + j as u32, j as u32);
                let (mut b, mut r) = common(Some(e), by, Home::In(h), (j > 0).then(|| at - 1), (j + 1 < m).then(|| at + 1), at)?;
                let mut more = Bits::default();
                let kind = drawn(e, by, &mut b, &mut more)?;
                r.add(&more);
                f.put(at, kind, &b, &r);
            }
            let (b, r) = common(Some(end), by, Home::In(h), None, None, parts + m)?;
            f.put(parts + m, 6, &b, &r);
            own.h(4, if m > 0 { parts } else { 0 });
            own.h(4, if m > 0 { parts + m - 1 } else { 0 });
            own.h(3, parts + m);
        }
        if kind == 7 || kind == 8 { uses.entry(look(&by.blocks, &thing.e.word(2, ""), "block")?).or_default().push(h); }
        r.add(&own);
        f.put(h, kind, &b, &r);
        out.push(h);
    }
    Ok(out)
}

/// A block whose things are written already: its name, the entities at its start and end, its first and last, whether it asks for attributes.
struct Block { name: Vec<u8>, head: u32, begin: u32, stop: u32, first: u32, last: u32, base: [f64; 3], asks: bool, about: Vec<u8>, home: u32 }

fn block(f: &mut File, name: Vec<u8>, head: u32, all: &[Thing], by: &Named, home: Home, base: [f64; 3], uses: &mut HashMap<u32, Vec<u32>>) -> Out<(Block, Vec<u32>)> {
    let begin = f.new_handle();
    let mine = row(f, all, by, home, uses)?;
    let stop = f.new_handle();
    for (h, kind) in [(begin, 4), (stop, 5)] {
        let (mut b, r) = common(None, by, home, None, None, h)?;
        if kind == 4 { b.tv(&name); }
        f.put(h, kind, &b, &r);
    }
    let ends = (mine.first().copied().unwrap_or(0), mine.last().copied().unwrap_or(0));
    Ok((Block { name, head, begin, stop, first: ends.0, last: ends.1, base, asks: all.iter().any(|x| x.e.kind == "ATTDEF"), about: vec![], home: 0 }, mine))
}

/// The entry of a block in its table, once everything that uses it is known.
fn block_entry(f: &mut File, x: &Block, uses: &[u32]) {
    let mut b = entry(&x.name);
    for on in [x.name.starts_with(b"*") && x.home == 0, x.asks, false, false, false] { b.bit(on); }
    b.bds(&x.base);
    b.tv(b"");
    for _ in uses { b.rc(1); }
    b.rc(0);
    b.tv(&x.about);
    b.bl(0);
    let mut r = refs(1);
    r.h(3, x.begin);
    r.h(4, x.first);
    r.h(4, x.last);
    r.h(3, x.stop);
    for &u in uses { r.h(4, u); }
    r.h(5, x.home);
    f.put(x.head, 49, &b, &r);
}

pub fn convert(dxf: &str) -> Out<Vec<u8>> {
    let all = tags(dxf)?;
    let head = Item { kind: "HEADER".into(), t: section(&all, "HEADER").to_vec() };
    let var = |name: &str, other: f64| head.t.iter().position(|p| p.0 == 9 && p.1 == name).and_then(|i| head.t.get(i + 1)).and_then(|p| p.1.trim().parse().ok()).unwrap_or(other);
    let tables = items(section(&all, "TABLES"));
    let mut f = File { objects: vec![], next: FIRST };
    let mut by = Named { layers: HashMap::new(), lines: HashMap::new(), styles: HashMap::new(), blocks: HashMap::new(), sizes: HashMap::new(), old: HashMap::new() };

    // line types: the three that every file has, then its own
    let mut lines = vec![];
    for e in [("ByBlock", 0x14), ("ByLayer", 0x15), ("Continuous", 0x16)] { by.lines.insert(e.0.to_uppercase(), e.1); }
    for e in tables.iter().filter(|e| e.kind == "LTYPE") {
        let name = e.word(2, "");
        if e.all(74).any(|v| v.trim() != "0") { continue; } // it has shapes in it: an error once something is drawn with it
        let known = by.lines.get(&name.to_uppercase()).copied();
        let h = known.unwrap_or_else(|| f.new_handle());
        by.lines.insert(name.to_uppercase(), h);
        let dashes: Vec<f64> = e.all(49).map(|v| v.trim().parse().map_err(|_| format!("LTYPE: {v:?}"))).collect::<Out<_>>()?;
        let mut b = entry(&words(&name));
        b.tv(&words(&e.word(3, "")));
        b.bd(e.num(40, 0.0)?);
        b.rc(b'A');
        b.rc(dashes.len() as u8);
        for d in &dashes { b.bd(*d); b.bs(0); b.rds(&[0.0, 0.0]); b.bds(&[1.0, 0.0]); b.bs(0); }
        b.raw(&[0; 256]);
        let mut r = refs(5);
        for _ in &dashes { r.h(5, 0); }
        f.put(h, 57, &b, &r);
        if !["BYBLOCK", "BYLAYER"].contains(&name.to_uppercase().as_str()) { lines.push(h); }
    }
    if f.objects.iter().filter(|o| o.0 < FIRST).count() != 3 { return Err("a DXF without its three line types".into()); }
    f.table(3, &lines, &[0x14, 0x15]);

    let mut styles = vec![];
    for e in tables.iter().filter(|e| e.kind == "STYLE" && !e.word(2, "").is_empty()) {
        let name = e.word(2, "");
        let h = if name.eq_ignore_ascii_case("Standard") { 0x11 } else { f.new_handle() };
        by.styles.insert(name.to_uppercase(), h);
        by.old.insert(e.word(5, ""), h);
        let mut b = entry(&words(&name));
        b.bit(false);
        b.bit(false);
        b.bds(&[e.num(40, 0.0)?, e.num(41, 1.0)?, e.num(50, 0.0)?.to_radians()]);
        b.rc(e.int(71, 0)? as u8);
        b.bd(e.num(42, 2.5)?);
        b.tv(&words(&e.word(3, "txt")));
        b.tv(&words(&e.word(4, "")));
        f.put(h, 53, &b, &refs(3));
        styles.push(h);
    }
    if !by.styles.contains_key("STANDARD") { return Err("a DXF without the text style Standard".into()); }
    f.table(2, &styles, &[]);

    let mut layers = vec![];
    for e in tables.iter().filter(|e| e.kind == "LAYER") {
        let name = e.word(2, "");
        let h = if name == "0" { 0x10 } else { f.new_handle() };
        by.layers.insert(name.to_uppercase(), h);
        let (colour, flags) = (e.int(62, 7)?, e.int(70, 0)?);
        let mut b = entry(&words(&name));
        b.bs(flags & 1 | if colour < 0 { 2 } else { 0 } | (flags & 2) << 1 | (flags & 4) << 1 | e.int(290, 1)?.min(1) << 4 | (weight(e.int(370, -3)?)? as i32) << 5);
        b.bs(colour.abs());
        let mut r = refs(2);
        r.h(5, NORMAL);
        r.h(5, look(&by.lines, &e.word(6, "Continuous"), "line type")?);
        f.put(h, 51, &b, &r);
        layers.push(h);
    }
    if !by.layers.contains_key("0") { return Err("a DXF without the layer 0".into()); }
    // a DXF may name a layer that it has no entry for: that layer is white, with thin full lines
    let entities = items(section(&all, "ENTITIES"));
    let mut defs: Vec<(Item, Vec<Item>)> = vec![];
    for i in items(section(&all, "BLOCKS")) {
        if i.kind == "BLOCK" { defs.push((i, vec![])); } else if i.kind != "ENDBLK" { defs.last_mut().ok_or("a DXF with things before its first block")?.1.push(i); }
    }
    for name in entities.iter().chain(defs.iter().flat_map(|d| d.1.iter())).map(|e| e.word(8, "0")) {
        if by.layers.contains_key(&name.to_uppercase()) { continue; }
        let h = f.new_handle();
        let mut b = entry(&words(&name));
        b.bs(16 | 31 << 5);
        b.bs(7);
        let mut r = refs(2);
        r.h(5, NORMAL);
        r.h(5, 0x16);
        f.put(h, 51, &b, &r);
        by.layers.insert(name.to_uppercase(), h);
        layers.push(h);
    }
    f.table(1, &layers, &[]);

    // the two spaces, each a block: its start, what is drawn, its end
    let layouts: Vec<Item> = items(section(&all, "OBJECTS")).into_iter().filter(|e| e.kind == "LAYOUT").map(|e| {
        let at = e.t.iter().position(|p| p.1 == "AcDbLayout").unwrap_or(0); // its own data; the plot settings come before
        Item { kind: format!("{at}"), t: e.t }
    }).collect();
    let (mut spaces, mut boxes) = ([0u32; 2], [[[1e20f64; 2], [-1e20f64; 2]]; 2]);
    let mut windows = 0; // the layout's first viewport
    let homes = [f.new_handle(), f.new_handle()];

    // the blocks: first a handle for each, as they stand in one another
    let mut kept: Vec<(u32, Item, Vec<Thing>)> = vec![];
    for (d, own) in defs {
        let name = d.word(2, "");
        let up = name.to_uppercase();
        if ["*MODEL_SPACE", "*PAPER_SPACE"].contains(&up.as_str()) { continue; }
        if up.starts_with("*PAPER_SPACE") {
            if own.is_empty() { continue; }
            return Err("a second layout with something on it".into());
        }
        if d.int(70, 0)? & 4 != 0 { return Err(format!("the block {name:?}, which is another file")); }
        let h = f.new_handle();
        if by.blocks.insert(up, h).is_some() { return Err(format!("two blocks named {name:?}")); }
        kept.push((h, d, things(own)?));
    }
    for e in tables.iter().filter(|e| e.kind == "BLOCK_RECORD") {
        if let Some(&h) = by.blocks.get(&e.word(2, "").to_uppercase()) { by.old.insert(e.word(5, ""), h); }
    }
    let mut dims = vec![];
    for e in tables.iter().filter(|e| e.kind == "DIMSTYLE" && !e.word(2, "").is_empty()) {
        let name = e.word(2, "");
        let h = if name.eq_ignore_ascii_case("Standard") { 0x27 } else { f.new_handle() };
        by.sizes.insert(name.to_uppercase(), h);
        dims.push((h, e));
    }
    if !by.sizes.contains_key("STANDARD") { return Err("a DXF without the dimension style Standard".into()); }
    for (h, e) in &dims {
        let mut b = entry(&words(&e.word(2, "")));
        sizes(&mut b, e)?;
        b.bit(false);
        let mut r = refs(0xA);
        r.h(5, by.old.get(&e.word(340, "")).copied().unwrap_or(0x11));
        for c in [341, 342, 343, 344] { r.h(5, by.old.get(&e.word(c, "")).copied().unwrap_or(0)); }
        f.put(*h, 69, &b, &r);
    }
    f.table(8, &dims.iter().map(|d| d.0).collect::<Vec<_>>(), &[]);

    let mut uses: HashMap<u32, Vec<u32>> = HashMap::new();
    let mut blocks = vec![];
    for (h, d, own) in &kept {
        let (mut x, _) = block(&mut f, words(&d.word(2, "")), *h, own, &by, Home::In(*h), d.point(10, [0.0; 3])?, &mut uses)?;
        x.about = words(&d.word(4, ""));
        blocks.push(x);
    }
    let (on_paper, in_model): (Vec<Thing>, Vec<Thing>) = things(entities)?.into_iter().partition(|x| x.e.word(67, "0").trim() == "1");
    for (paper, mine) in [(false, &in_model), (true, &on_paper)] {
        let k = paper as usize;
        spaces[k] = f.new_handle();
        let name: &[u8] = if paper { b"*Paper_Space" } else { b"*Model_Space" };
        let (mut x, placed) = block(&mut f, name.to_vec(), spaces[k], mine, &by, if paper { Home::Paper } else { Home::Model }, [0.0; 3], &mut uses)?;
        x.home = homes[k];
        blocks.push(x);
        for (thing, h) in mine.iter().zip(placed) {
            let e = &thing.e;
            if e.kind == "VIEWPORT" && windows == 0 { windows = h; }
            let far = if e.kind == "CIRCLE" { e.num(40, 0.0)? } else { 0.0 };
            let b = &mut boxes[k];
            let ends: &[(i32, usize)] = if e.kind == "LINE" { &[(10, 0), (20, 1), (11, 0), (21, 1)] } else { &[(10, 0), (20, 1)] };
            for &(c, axis) in ends {
                for v in e.all(c).filter_map(|v| v.trim().parse::<f64>().ok()) { b[0][axis] = b[0][axis].min(v - far); b[1][axis] = b[1][axis].max(v + far); }
            }
        }
    }
    for x in &blocks { block_entry(&mut f, x, uses.get(&x.head).map_or(&[], |u| u)); }
    f.table(0, &blocks.iter().map(|x| x.head).filter(|h| !spaces.contains(h)).collect::<Vec<_>>(), &spaces);
    for b in &mut boxes { if b[0][0] > b[1][0] { *b = [[0.0; 2], [0.0; 2]]; } }

    // the layouts: the page of each space
    let mut names = vec![];
    for paper in [false, true] {
        let e = layouts.iter().find(|e| {
            let at: usize = e.kind.parse().unwrap_or(0);
            let name = e.t[at..].iter().find(|p| p.0 == 1).map_or("", |p| p.1.as_str());
            (name == "Model") != paper
        }).ok_or("a DXF without its layouts")?;
        let (plot, own) = e.t.split_at(e.kind.parse().unwrap());
        let (plot, own) = (Item { kind: "LAYOUT".into(), t: plot.to_vec() }, Item { kind: "LAYOUT".into(), t: own.to_vec() });
        let mut b = Bits::default();
        b.bl(0);
        b.tv(&words(&plot.word(1, "")));
        b.tv(&words(&plot.word(2, "none_device")));
        b.bs(plot.int(70, 0)?);
        for c in 40..46 { b.bd(plot.num(c, 0.0)?); }
        b.tv(&words(&plot.word(4, "")));
        b.bds(&[plot.num(46, 0.0)?, plot.num(47, 0.0)?]);
        for c in [72, 73, 74] { b.bs(plot.int(c, 0)?); }
        for c in [48, 49, 140, 141] { b.bd(plot.num(c, 0.0)?); }
        b.tv(&words(&plot.word(6, "")));
        b.bds(&[plot.num(142, 1.0)?, plot.num(143, 1.0)?]);
        b.tv(&words(&plot.word(7, "")));
        b.bs(plot.int(75, 16)?);
        for (c, other) in [(147, 1.0), (148, 0.0), (149, 0.0)] { b.bd(plot.num(c, other)?); }
        let name = words(&own.word(1, ""));
        b.tv(&name);
        b.bl(own.int(71, paper as i32)? as u32);
        b.bs(own.int(70, 1)?);
        b.bds(&own.point(13, [0.0; 3])?);
        for c in [10, 11] { b.rds(&own.point(c, [0.0; 3])?[..2]); }
        b.bds(&own.point(12, [0.0; 3])?);
        b.bds(&own.point(16, [1.0, 0.0, 0.0])?);
        b.bds(&own.point(17, [0.0, 1.0, 0.0])?);
        b.bd(own.num(146, 0.0)?);
        b.bs(own.int(76, 0)?);
        let q = boxes[paper as usize];
        b.bds(&[q[0][0], q[0][1], 0.0, q[1][0], q[1][1], 0.0]);
        let mut r = Bits::default();
        r.h(4, LAYOUTS);
        r.h(3, 0);
        r.h(5, 0);
        r.h(4, spaces[paper as usize]);
        r.h(4, if paper { windows } else { 0x29 });
        r.h(5, 0);
        r.h(5, 0);
        f.put(homes[paper as usize], 82, &b, &r);
        names.push((name, homes[paper as usize]));
    }
    let names: Vec<(&[u8], u32)> = names.iter().map(|(n, h)| (n.as_slice(), *h)).collect();
    f.dictionary(LAYOUTS, NAMED, &names, None);

    // the view of the model
    let v = tables.iter().find(|e| e.kind == "VPORT" && e.word(2, "").eq_ignore_ascii_case("*Active")).ok_or("a DXF without a view of the model")?;
    let mut b = entry(b"*Active");
    let high = v.num(40, 1.0)?;
    b.bds(&[high, high * v.num(41, 1.0)?]);
    b.rds(&[v.num(12, 0.0)?, v.num(22, 0.0)?]);
    b.bds(&v.point(17, [0.0; 3])?);
    b.bds(&v.point(16, [0.0, 0.0, 1.0])?);
    b.bds(&[0.0, 50.0, 0.0, 0.0]);
    for on in [false, false, false, true] { b.bit(on); }
    b.rc(0);
    b.rds(&[0.0, 0.0, 1.0, 1.0]);
    b.bit(false);
    b.bs(1000);
    b.bit(true);
    b.two(3);
    b.bit(false);
    b.rds(&[10.0, 10.0]);
    b.bit(false);
    b.bit(false);
    b.bs(0);
    b.bd(0.0);
    b.rds(&[0.0, 0.0, 10.0, 10.0]);
    b.bit(false);
    b.bit(true);
    b.bds(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0]);
    b.bs(0);
    let mut r = refs(8);
    r.h(5, 0);
    r.h(5, 0);
    f.put(0x29, 65, &b, &r);
    f.table(6, &[0x29], &[]);

    let mut b = entry(b"ACAD");
    b.rc(0);
    f.put(ACAD, 67, &b, &refs(9));
    f.table(7, &[ACAD], &[]);
    for t in [4, 5, 9] { f.table(t, &[], &[]); }

    let top: [(&[u8], u32); 5] = [(b"ACAD_GROUP", GROUPS), (b"ACAD_LAYOUT", LAYOUTS), (b"ACAD_MLINESTYLE", MLINES), (b"ACAD_PLOTSETTINGS", SETUPS), (b"ACAD_PLOTSTYLENAME", PLOTSTYLES)];
    f.dictionary(NAMED, 0, &top, None);
    f.dictionary(GROUPS, NAMED, &[], None);
    f.dictionary(SETUPS, NAMED, &[], None);
    f.dictionary(MLINES, NAMED, &[(b"Standard", MLINE)], None);
    f.dictionary(PLOTSTYLES, NAMED, &[(b"Normal", NORMAL)], Some(NORMAL));
    let (mut b, mut r) = (Bits::default(), Bits::default());
    b.bl(0);
    r.h(4, PLOTSTYLES);
    r.h(3, 0);
    f.put(NORMAL, 80, &b, &r);
    let (mut b, mut r) = (Bits::default(), Bits::default());
    b.bl(0);
    b.tv(b"Standard");
    b.tv(b"");
    b.bs(0);
    b.bs(256);
    b.bds(&[std::f64::consts::FRAC_PI_2; 2]);
    b.rc(2);
    for y in [0.5, -0.5] { b.bd(y); b.bs(256); b.bs(0x7fff); } // the line type of the layer
    r.h(4, MLINES);
    r.h(3, 0);
    f.put(MLINE, 73, &b, &r);

    Ok(assemble(&mut f, &by, spaces, &boxes, &var))
}

/// The sizes of a dimension style; what it doesn't say is as metric drawings have it.
fn sizes(b: &mut Bits, e: &Item) -> Out<()> {
    let real = |b: &mut Bits, list: &[(i32, f64)]| -> Out<()> { for &(c, other) in list { b.bd(e.num(c, other)?); } Ok(()) };
    let short = |b: &mut Bits, list: &[(i32, i32)]| -> Out<()> { for &(c, other) in list { b.bs(e.int(c, other)?); } Ok(()) };
    let flags = |b: &mut Bits, list: &[(i32, i32)]| -> Out<()> { for &(c, other) in list { b.bit(e.int(c, other)? != 0); } Ok(()) };
    b.tv(&words(&e.word(3, "")));
    b.tv(&words(&e.word(4, "")));
    real(b, &[(40, 1.0), (41, 2.5), (42, 0.625), (43, 3.75), (44, 1.25), (45, 0.0), (46, 0.0), (47, 0.0), (48, 0.0)])?;
    flags(b, &[(71, 0), (72, 0), (73, 0), (74, 0), (75, 0), (76, 0)])?;
    short(b, &[(77, 1), (78, 8), (79, 0)])?;
    real(b, &[(140, 2.5), (141, 2.5), (142, 0.0), (143, 0.03937007874016), (144, 1.0), (145, 0.0), (146, 1.0), (147, 0.625), (148, 0.0)])?;
    flags(b, &[(170, 0)])?;
    short(b, &[(171, 3)])?;
    flags(b, &[(172, 1), (173, 0), (174, 0), (175, 0)])?;
    short(b, &[(176, 0), (177, 0), (178, 0), (179, 0), (271, 2), (272, 2), (273, 2), (274, 3), (275, 0), (276, 0), (277, 2), (278, 44), (279, 0), (280, 0)])?;
    flags(b, &[(281, 0), (282, 0)])?;
    short(b, &[(283, 0), (284, 8), (285, 0), (286, 0)])?;
    flags(b, &[(288, 0)])?;
    short(b, &[(289, 3), (371, -2), (372, -2)])
}

fn header(f: &File, by: &Named, spaces: [u32; 2], boxes: &[[[f64; 2]; 2]; 2], var: &dyn Fn(&str, f64) -> f64) -> Vec<u8> {
    let mut b = Bits::default();
    b.bds(&[412148564080.0, 1.0, 1.0, 1.0]);
    for _ in 0..4 { b.tv(b""); }
    b.bl(24);
    b.bl(0);
    b.h(5, 0);
    for on in [true, true, false, false, true, true, false, var("$PSLTSCALE", 1.0) != 0.0, false] { b.bit(on); } // up to LIMCHECK
    for on in [true, false, false, false] { b.bit(on); } // USRTIMER to SPLFRAME
    for on in [false, true] { b.bit(on); } // MIRRTEXT, WORLDVIEW
    for on in [var("$TILEMODE", 1.0) != 0.0, false, true] { b.bit(on); }
    b.bit(false);
    b.bit(false);
    b.bs(1);
    for v in [3020, 2, 4, 0, 0, 1, 0, 0, 0, 0, 0, 0, 8, 6, 6, 6, 6, 6, 6, 3, 70, 0, 64, 4, 0, 50] { b.bs(v); } // TREEDEPTH to TEXTQLTY
    b.bds(&[var("$LTSCALE", 1.0), 2.5, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.5, 1.0, 1.0]); // LTSCALE to CELTSCALE
    b.tv(b".");
    for v in [2451545, 0, 2451545, 0, 0, 0, 0, 0] { b.bl(v); } // a fixed date: the same drawing gives the same file
    b.bs(256);
    b.h(0, f.next);
    for h in [by.layers["0"], by.styles["STANDARD"], by.lines["BYLAYER"], 0x27, MLINE] { b.h(5, h); }
    b.bd(0.0);
    for q in [boxes[1], boxes[0]] { // the paper's, then the model's
        b.bds(&[0.0, 0.0, 0.0, q[0][0], q[0][1], 0.0, q[1][0], q[1][1], 0.0]);
        b.rds(&[0.0, 0.0, 420.0, 297.0]);
        b.bd(0.0);
        b.bds(&[0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0]);
        b.h(5, 0);
        b.h(5, 0);
        b.bs(0);
        b.h(5, 0);
        b.bds(&[0.0; 18]);
    }
    let mut dims = Bits::default();
    sizes(&mut dims, &Item { kind: "DIMSTYLE".into(), t: vec![] }).expect("sizes that are all left out");
    // the same list, but the header has the handles before the last two numbers
    let mut last = Bits::default();
    last.bs(-2);
    last.bs(-2);
    for k in 0..dims.n - last.n { b.bit(dims.b[k / 8] >> (7 - k % 8) & 1 != 0); }
    b.h(5, 0x11);
    for _ in 0..4 { b.h(5, 0); }
    b.add(&last);
    for (h, _) in ROOTS { b.h(3, h); }
    b.h(5, GROUPS);
    b.h(5, MLINES);
    b.h(3, NAMED);
    b.bs(1);
    b.bs(70);
    b.tv(b"");
    b.tv(b"");
    for h in [LAYOUTS, SETUPS, PLOTSTYLES] { b.h(5, h); }
    b.bl(0x1D | if var("$LWDISPLAY", 0.0) != 0.0 { 0 } else { 0x200 } | 0x2000 | 0x800); // new lines as heavy as their layer
    b.bs(var("$INSUNITS", 4.0) as i32);
    b.bs(0);
    b.tv(b"");
    b.tv(b"");
    for h in [spaces[1], spaces[0], by.lines["BYLAYER"], by.lines["BYBLOCK"], by.lines["CONTINUOUS"]] { b.h(5, h); }
    for _ in 0..4 { b.bs(0); }
    b.b
}

/// A part of the file between its two marks, with its size and check sum; the second mark is the first with every bit turned over.
fn marked(mark: [u8; 16], data: &[u8]) -> Vec<u8> {
    let mut inner = (data.len() as u32).to_le_bytes().to_vec();
    inner.extend(data);
    inner.extend(crc(0xC0C1, &inner).to_le_bytes());
    [mark.to_vec(), inner, mark.map(|x| !x).to_vec()].concat()
}

fn assemble(f: &mut File, by: &Named, spaces: [u32; 2], boxes: &[[[f64; 2]; 2]; 2], var: &dyn Fn(&str, f64) -> f64) -> Vec<u8> {
    const HEAD: usize = 0x15 + 4 + 5 * 9 + 2 + 16;
    let vars = marked([0xCF, 0x7B, 0x1F, 0x23, 0xFD, 0xDE, 0x38, 0xA9, 0x5F, 0x7C, 0x68, 0xB8, 0x4E, 0x6D, 0x33, 0x5F], &header(f, by, spaces, boxes, var));
    let mut c = Bits::default();
    c.bs(500);
    c.bs(0);
    c.tv(b"ObjectDBX Classes");
    c.tv(b"AcDbDictionaryWithDefault");
    c.tv(b"ACDBDICTIONARYWDFLT");
    c.bit(false);
    c.bs(0x1F3);
    let classes = marked([0x8D, 0xA1, 0xC4, 0xB8, 0xC4, 0xA9, 0xF8, 0xC5, 0xC0, 0xDC, 0xF4, 0x5F, 0xE7, 0xCF, 0xB6, 0x8A], &c.b);

    let mut out = vec![0; HEAD];
    let vars_at = out.len();
    out.extend(&vars);
    let classes_at = out.len();
    out.extend(&classes);
    out.extend([0; 0x200]);
    let objects_at = out.len();
    f.objects.sort_by_key(|o| o.0);
    let mut places = vec![];
    for (h, data) in &f.objects { places.push((*h, out.len())); out.extend(data); }

    // where each object is, in pieces of at most 2032 bytes; each starts counting afresh
    let map_at = out.len();
    let piece = |p: &[u8], out: &mut Vec<u8>| {
        let mut s = ((p.len() + 2) as u16).to_be_bytes().to_vec();
        s.extend(p);
        s.extend(crc(0xC0C1, &s).to_be_bytes());
        out.extend(s);
    };
    let (mut p, mut last) = (vec![], (0u32, 0i64));
    for (h, at) in places {
        let mut one = vec![];
        modular(h - last.0, &mut one);
        signed(at as i64 - last.1, &mut one);
        if p.len() + one.len() > 2028 {
            piece(&p, &mut out);
            p.clear();
            one.clear();
            modular(h, &mut one);
            signed(at as i64, &mut one);
        }
        p.extend(one);
        last = (h, at as i64);
    }
    piece(&p, &mut out);
    piece(&[], &mut out);
    let map_size = out.len() - map_at;

    let free_at = out.len();
    out.extend(0u32.to_le_bytes());
    out.extend((f.objects.len() as u32).to_le_bytes());
    out.extend(2451545u32.to_le_bytes());
    out.extend(0u32.to_le_bytes());
    out.extend((objects_at as u32).to_le_bytes());
    out.push(4);
    for v in [0x32u32, 0, 0x64, 0, 0x200, 0, 0xffffffff, 0] { out.extend(v.to_le_bytes()); }
    let free_size = out.len() - free_at;

    let parts = [(0u8, vars_at, vars.len()), (1, classes_at, classes.len()), (2, map_at, map_size), (3, free_at, free_size)];
    let units_at = out.len();
    out.extend([0, 0, var("$MEASUREMENT", 1.0) as u8, 0]);
    let second_at = out.len();
    let mark = [0xD4, 0x7B, 0x21, 0xCE, 0x28, 0x93, 0x9F, 0xBF, 0x53, 0x24, 0x40, 0x09, 0x12, 0x3C, 0xAA, 0x01];
    let mut b = Bits::default();
    b.bl(second_at as u32);
    b.raw(b"AC1015\0\0\0\0\0\x06");
    for _ in 0..4 { b.bit(false); }
    b.raw(&[0x18, 0x78, 0x01, 0x05]);
    for (n, at, size) in parts.into_iter().chain([(4, units_at, 4)]) { b.rc(n); b.bl(at as u32); b.bl(size as u32); }
    b.bs(14);
    for (n, h) in [f.next, 1, 2, 3, 5, 6, 7, 8, 9, 0xA, 0xB, NAMED, MLINE, GROUPS].into_iter().enumerate() {
        let bytes: Vec<u8> = h.to_be_bytes().into_iter().skip_while(|&x| x == 0).collect();
        b.rc(bytes.len() as u8);
        b.rc(n as u8);
        b.raw(&bytes);
    }
    let mut inner = ((b.b.len() + 4 + 2 + 8) as u32).to_le_bytes().to_vec();
    inner.extend(&b.b);
    inner.extend(crc(0xC0C1, &inner).to_le_bytes());
    inner.extend([0; 8]);
    out.extend(mark);
    out.extend(inner);
    out.extend(mark.map(|x| !x));

    let picture_at = out.len();
    let mark = [0x1F, 0x25, 0x6D, 0x07, 0xD4, 0x36, 0x28, 0x28, 0x9D, 0x57, 0xCA, 0x3F, 0x9D, 0x44, 0x10, 0x2B];
    out.extend(mark);
    out.extend([1, 0, 0, 0, 0]);
    out.extend(mark.map(|x| !x));

    let mut head = b"AC1015\0\0\0\0\0\x06\x01".to_vec();
    head.extend((picture_at as u32).to_le_bytes());
    head.extend([0x1B, 0x0F]);
    head.extend(30u16.to_le_bytes());
    head.extend(5u32.to_le_bytes());
    for (n, at, size) in parts.into_iter().chain([(4, units_at, 4)]) {
        head.push(n);
        head.extend((at as u32).to_le_bytes());
        head.extend((size as u32).to_le_bytes());
    }
    head.extend((crc(0, &head) ^ 0x3CC4).to_le_bytes());
    head.extend([0x95, 0xA0, 0x4E, 0x28, 0x99, 0x82, 0x1A, 0xE5, 0x5E, 0x41, 0xE0, 0x5F, 0x9D, 0x3A, 0x4D, 0x00]);
    assert_eq!(head.len(), HEAD);
    out[..HEAD].copy_from_slice(&head);
    out
}
