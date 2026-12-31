//! Two things: DWG files (dwg.rs), and the strength of parts (the rest). Strength is linear elasticity of a solid given by its closed surface (triangles), by the finite cell method: a regular grid of quadratic cells over the part,
//! integrated only where there is material. Written from the published method (Parvizian, Duester, Rank 2007) and textbook elasticity.
pub mod cells;
pub mod dwg;
pub mod geometry;
pub mod input;
pub mod solve;
