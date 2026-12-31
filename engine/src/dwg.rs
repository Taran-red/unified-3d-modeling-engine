//! Writes a drawing as DWG (AutoCAD 2000, AC1015), from the published description of the format by the Open Design Alliance.
//! Reads what this project's DXF files hold: layers, dashed line types, text styles, lines, circles, filled areas, words, one layout with viewports.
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
    out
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

struct Named { layers: HashMap<String, u32>, lines: HashMap<String, u32>, styles: HashMap<String, u32> }

fn look(m: &HashMap<String, u32>, name: &str, what: &str) -> Out<u32> { m.get(&name.to_uppercase()).copied().ok_or(format!("no {what} named {name:?}")) }

/// An entity's data after what all entities share.
fn drawn(e: &Item, by: &Named, b: &mut Bits, r: &mut Bits) -> Out<i32> {
    Ok(match e.kind.as_str() {
        "LWPOLYLINE" => {
            let (flags, wide, high, thick) = (e.int(70, 0)?, e.num(43, 0.0)?, e.num(38, 0.0)?, e.num(39, 0.0)?);
            let (mut at, mut bends): (Vec<[f64; 2]>, Vec<f64>) = (vec![], vec![]);
            for (c, v) in &e.t {
                let x = || v.trim().parse::<f64>().map_err(|_| format!("LWPOLYLINE: {c} is {v:?}"));
                match c {
                    10 => { at.push([x()?, 0.0]); bends.push(0.0); }
                    20 => at.last_mut().ok_or("LWPOLYLINE: y before x")?[1] = x()?,
                    42 => *bends.last_mut().ok_or("LWPOLYLINE: a bulge before its point")? = x()?,
                    40 | 41 if x()? != 0.0 => return Err("a polyline with widths of its own".into()),
                    _ => {}
                }
            }
            if at.is_empty() { return Err("a polyline without points".into()); }
            let bent = bends.iter().any(|&x| x != 0.0);
            b.bs(if flags & 1 != 0 { 512 } else { 0 } | if flags & 128 != 0 { 256 } else { 0 } | if wide != 0.0 { 4 } else { 0 }
                | if high != 0.0 { 8 } else { 0 } | if thick != 0.0 { 2 } else { 0 } | if bent { 16 } else { 0 });
            for v in [wide, high, thick] { if v != 0.0 { b.bd(v); } }
            b.bl(at.len() as u32);
            if bent { b.bl(at.len() as u32); }
            b.rds(&at[0]);
            for p in at.windows(2) { b.dd(p[1][0], p[0][0]); b.dd(p[1][1], p[0][1]); }
            if bent { b.bds(&bends); }
            77
        }
        "CIRCLE" => {
            b.bds(&e.point(10, [0.0; 3])?);
            b.bd(e.num(40, 0.0)?);
            b.bit(true);
            b.bit(true);
            18
        }
        "TEXT" => {
            let (at, other) = (e.point(10, [0.0; 3])?, e.point(11, [0.0; 3])?);
            b.rc(0b0000_0001); // all but the height above the plane
            b.rds(&at[..2]);
            b.dd(other[0], at[0]);
            b.dd(other[1], at[1]);
            b.bit(true);
            b.bit(true);
            b.rd(e.num(51, 0.0)?.to_radians());
            b.rd(e.num(50, 0.0)?.to_radians());
            b.rd(e.num(40, 1.0)?);
            b.rd(e.num(41, 1.0)?);
            b.tv(&words(&e.word(1, "")));
            for c in [71, 72, 73] { b.bs(e.int(c, 0)?); }
            r.h(5, look(&by.styles, &e.word(7, "Standard"), "text style")?);
            1
        }
        "MTEXT" => {
            let turn = e.num(50, 0.0)?.to_radians();
            let way = if e.all(11).next().is_some() { e.point(11, [1.0, 0.0, 0.0])? } else { [turn.cos(), turn.sin(), 0.0] };
            let text: String = e.all(3).chain(e.all(1)).collect();
            let high = e.num(40, 1.0)?;
            b.bds(&e.point(10, [0.0; 3])?);
            b.bds(&[0.0, 0.0, 1.0]);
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
            if e.int(70, 0)? != 1 { return Err("a hatch that isn't filled".into()); }
            b.bd(0.0);
            b.bds(&[0.0, 0.0, 1.0]);
            b.tv(&words(&e.word(2, "SOLID")));
            b.bit(true);
            b.bit(false);
            b.bl(e.int(91, 0)? as u32);
            // its outlines: 92 kind, 72 has bulges, 73 closed, 93 how many points, 10/20 and 42 for each, 97 what it belongs to
            let from = e.t.iter().position(|p| p.0 == 91).ok_or("a hatch without outlines")? + 1;
            let to = e.t.iter().position(|p| p.0 == 75).ok_or("a hatch without a style")?;
            let mut paths = 0;
            for p in e.t[from..to].split_inclusive(|p| p.0 == 97) {
                let path = Item { kind: "HATCH".into(), t: p.to_vec() };
                let kind = path.int(92, 0)?;
                if kind & 2 == 0 || path.int(97, 0)? != 0 { return Err("a hatch whose outline is no polyline".into()); }
                let bent = path.int(72, 0)? != 0;
                let at: Vec<&str> = path.all(10).collect();
                let (ys, bends): (Vec<&str>, Vec<&str>) = (path.all(20).collect(), path.all(42).collect());
                if at.len() != ys.len() || at.len() != path.int(93, 0)? as usize || bent && bends.len() != at.len() { return Err("a hatch with an outline that breaks off".into()); }
                let x = |v: &str| v.trim().parse::<f64>().map_err(|_| format!("HATCH: {v:?}"));
                b.bl(kind as u32);
                b.bit(bent);
                b.bit(path.int(73, 1)? != 0);
                b.bl(at.len() as u32);
                for k in 0..at.len() {
                    b.rds(&[x(at[k])?, x(ys[k])?]);
                    if bent { b.bd(x(bends[k])?); }
                }
                b.bl(0);
                paths += 1;
            }
            if paths != e.int(91, 0)? { return Err("a hatch with fewer outlines than it says".into()); }
            b.bs(e.int(75, 0)?);
            b.bs(e.int(76, 1)?);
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

/// The start of an entity: where it is, what comes before and after it, its layer, line and colour.
fn common(e: Option<&Item>, by: &Named, paper: bool, before: Option<u32>, after: Option<u32>, h: u32) -> Out<(Bits, Bits)> {
    let (mut b, mut r) = (Bits::default(), Bits::default());
    let line = e.map_or("BYLAYER".into(), |e| e.word(6, "BYLAYER").to_uppercase());
    let beside = before == Some(h - 1) && after == Some(h + 1);
    b.bit(false);
    b.two(if paper { 1 } else { 2 });
    b.bl(0);
    b.bit(beside);
    b.bs(e.map_or(Ok(256), |e| e.int(62, 256))?);
    b.bd(e.map_or(Ok(1.0), |e| e.num(48, 1.0))?);
    b.two(match line.as_str() { "BYLAYER" => 0, "BYBLOCK" => 1, "CONTINUOUS" => 2, _ => 3 });
    b.two(0);
    b.bs(e.map_or(Ok(0), |e| e.int(60, 0))?);
    b.rc(weight(e.map_or(Ok(-1), |e| e.int(370, -1))?)?);
    r.h(3, 0);
    if !beside { r.h(4, before.unwrap_or(0)); r.h(4, after.unwrap_or(0)); }
    r.h(5, look(&by.layers, &e.map_or("0".into(), |e| e.word(8, "0")), "layer")?);
    if !matches!(line.as_str(), "BYLAYER" | "BYBLOCK" | "CONTINUOUS") { r.h(5, look(&by.lines, &line, "line type")?); }
    Ok((b, r))
}

pub fn convert(dxf: &str) -> Out<Vec<u8>> {
    let all = tags(dxf)?;
    let head = Item { kind: "HEADER".into(), t: section(&all, "HEADER").to_vec() };
    let var = |name: &str, other: f64| head.t.iter().position(|p| p.0 == 9 && p.1 == name).and_then(|i| head.t.get(i + 1)).and_then(|p| p.1.trim().parse().ok()).unwrap_or(other);
    let tables = items(section(&all, "TABLES"));
    let mut f = File { objects: vec![], next: FIRST };
    let mut by = Named { layers: HashMap::new(), lines: HashMap::new(), styles: HashMap::new() };

    // line types: the three that every file has, then its own
    let mut lines = vec![];
    for e in [("ByBlock", 0x14), ("ByLayer", 0x15), ("Continuous", 0x16)] { by.lines.insert(e.0.to_uppercase(), e.1); }
    for e in tables.iter().filter(|e| e.kind == "LTYPE") {
        let name = e.word(2, "");
        let known = by.lines.get(&name.to_uppercase()).copied();
        let h = known.unwrap_or_else(|| f.new_handle());
        by.lines.insert(name.to_uppercase(), h);
        let dashes: Vec<f64> = e.all(49).map(|v| v.trim().parse().map_err(|_| format!("LTYPE: {v:?}"))).collect::<Out<_>>()?;
        if e.all(74).any(|v| v.trim() != "0") { return Err(format!("the line type {name:?} has shapes in it")); }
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
    for name in entities.iter().map(|e| e.word(8, "0")) {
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
    for paper in [false, true] {
        let block = f.new_handle();
        let mine: Vec<&Item> = entities.iter().filter(|e| (e.word(67, "0").trim() == "1") == paper).collect();
        let (first, n) = (f.next, mine.len() as u32);
        f.next += n + 1;
        for (k, e) in mine.iter().enumerate() {
            let h = first + k as u32;
            let (mut b, r0) = common(Some(e), &by, paper, (k > 0).then(|| h - 1), (k as u32 + 1 < n).then(|| h + 1), h)?;
            let mut own = Bits::default();
            let kind = drawn(e, &by, &mut b, &mut own)?;
            let mut r = r0;
            r.add(&own);
            f.put(h, kind, &b, &r);
            if kind == 34 && windows == 0 { windows = h; }
            let far = if kind == 18 { e.num(40, 0.0)? } else { 0.0 };
            let b = &mut boxes[paper as usize];
            for (c, axis) in [(10, 0), (20, 1)] {
                for v in e.all(c).filter_map(|v| v.trim().parse::<f64>().ok()) { b[0][axis] = b[0][axis].min(v - far); b[1][axis] = b[1][axis].max(v + far); }
            }
        }
        let name: &[u8] = if paper { b"*Paper_Space" } else { b"*Model_Space" };
        for (h, kind) in [(block, 4), (first + n, 5)] {
            let (mut b, r) = common(None, &by, paper, None, None, h)?;
            if kind == 4 { b.tv(name); }
            f.put(h, kind, &b, &r);
        }
        spaces[paper as usize] = f.new_handle();
        let mut b = entry(name);
        for _ in 0..4 { b.bit(false); }
        b.bit(false);
        b.bds(&[0.0; 3]);
        b.tv(b"");
        b.rc(0);
        b.tv(b"");
        b.bl(0);
        let mut r = refs(1);
        r.h(3, block);
        r.h(4, if n > 0 { first } else { 0 });
        r.h(4, if n > 0 { first + n - 1 } else { 0 });
        r.h(3, first + n);
        r.h(5, homes[paper as usize]);
        f.put(spaces[paper as usize], 49, &b, &r);
    }
    f.table(0, &[], &spaces);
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
    let mut b = entry(b"Standard");
    sizes(&mut b);
    b.bit(false);
    let mut r = refs(0xA);
    r.h(5, 0x11);
    for _ in 0..4 { r.h(5, 0); }
    f.put(0x27, 69, &b, &r);
    f.table(8, &[0x27], &[]);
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

/// The sizes of a dimension style, as metric drawings have them: the file has one because every file does, nothing uses it.
fn sizes(b: &mut Bits) {
    b.tv(b"");
    b.tv(b"");
    b.bds(&[1.0, 2.5, 0.625, 3.75, 1.25, 0.0, 0.0, 0.0, 0.0]);
    for on in [false, false, false, false, false, false] { b.bit(on); }
    for v in [1, 8, 0] { b.bs(v); }
    b.bds(&[2.5, 2.5, 0.0, 0.03937007874016, 1.0, 0.0, 1.0, 0.625]);
    b.bd(0.0);
    b.bit(false);
    b.bs(3);
    for on in [true, false, false, false] { b.bit(on); }
    for _ in 0..3 { b.bs(0); }
    for v in [0, 2, 2, 2, 3, 0, 0, 2, 44, 0, 0] { b.bs(v); }
    b.bit(false);
    b.bit(false);
    for v in [0, 8, 0, 0] { b.bs(v); }
    b.bit(false);
    b.bs(3);
    b.bs(-2);
    b.bs(-2);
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
    sizes(&mut dims);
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
