//! Linear elasticity of a solid given by its closed surface (triangles), by the finite cell method: a regular grid of quadratic cells over the part,
//! integrated only where there is material. Written from the published method (Parvizian, Duester, Rank 2007) and textbook elasticity.
pub mod cells;
pub mod geometry;
pub mod input;
pub mod solve;
