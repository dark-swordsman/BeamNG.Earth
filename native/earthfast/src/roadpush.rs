//! The move out of a road's corridor per canopy pixel (vegetation._build's push), held only where a road is.
//!
//! As an array it is (3, rows, cols) f32: 50 MB for a 2048 x 2048 canopy cell, while only the corridors' pixels are ever
//! written. RoadPush holds the same values in 8 x 8 pixel tiles made when a corridor first writes into them (fork
//! experiment BNGE_VEG_LEAN). A pixel in no tile reads as the array's start values: no move, no road (infinity).
use numpy::ndarray::ArrayViewMut3;
use numpy::{IntoPyArray, PyArray1, PyReadonlyArray1, PyReadonlyArray3};
use pyo3::exceptions::{PyIndexError, PyValueError};
use pyo3::prelude::*;

const SIDE: usize = 8;
const TILE: usize = SIDE * SIDE * 3;
const PER_CHUNK: usize = 256; // (tiles an allocation: 192 KB, never moved as more are added)
const NONE: u32 = u32::MAX;

/// Where road_corridors keeps the move out of each pixel's nearest corridor.
pub trait PushStore {
    /// The distance to the nearest road so far, infinity where none.
    fn dist(&self, r: usize, c: usize) -> f32;
    fn set(&mut self, r: usize, c: usize, v: [f32; 3]);
}

impl PushStore for ArrayViewMut3<'_, f32> {
    #[inline]
    fn dist(&self, r: usize, c: usize) -> f32 {
        self[[2, r, c]]
    }
    #[inline]
    fn set(&mut self, r: usize, c: usize, v: [f32; 3]) {
        self[[0, r, c]] = v[0];
        self[[1, r, c]] = v[1];
        self[[2, r, c]] = v[2];
    }
}

#[pyclass]
pub struct RoadPush {
    rows: usize,
    cols: usize,
    across: usize,
    index: Vec<u32>,
    chunks: Vec<Vec<f32>>,
    tiles: usize,
}

impl RoadPush {
    pub fn size(&self) -> (usize, usize) {
        (self.rows, self.cols)
    }
    #[inline]
    fn slot(&self, r: usize, c: usize) -> (usize, usize) {
        ((r / SIDE) * self.across + c / SIDE, ((r % SIDE) * SIDE + c % SIDE) * 3)
    }
    #[inline]
    fn get(&self, r: usize, c: usize) -> [f32; 3] {
        let (t, at) = self.slot(r, c);
        match self.index[t] {
            NONE => [0.0, 0.0, f32::INFINITY],
            k => {
                let (k, at) = (k as usize / PER_CHUNK, (k as usize % PER_CHUNK) * TILE + at);
                let v = &self.chunks[k][at..at + 3];
                [v[0], v[1], v[2]]
            }
        }
    }
}

impl PushStore for RoadPush {
    #[inline]
    fn dist(&self, r: usize, c: usize) -> f32 {
        self.get(r, c)[2]
    }
    #[inline]
    fn set(&mut self, r: usize, c: usize, v: [f32; 3]) {
        let (t, at) = self.slot(r, c);
        if self.index[t] == NONE {
            if self.tiles % PER_CHUNK == 0 {
                self.chunks.push(Vec::with_capacity(PER_CHUNK * TILE));
            }
            let last = self.chunks.last_mut().expect("a chunk");
            for _ in 0..SIDE * SIDE {
                last.extend_from_slice(&[0.0, 0.0, f32::INFINITY]);
            }
            self.index[t] = self.tiles as u32;
            self.tiles += 1;
        }
        let k = self.index[t] as usize;
        let at = (k % PER_CHUNK) * TILE + at;
        self.chunks[k / PER_CHUNK][at..at + 3].copy_from_slice(&v);
    }
}

#[pymethods]
impl RoadPush {
    #[new]
    fn new(rows: usize, cols: usize) -> PyResult<Self> {
        let across = cols.div_ceil(SIDE);
        let n = across.checked_mul(rows.div_ceil(SIDE)).filter(|&n| n < NONE as usize)
            .ok_or_else(|| PyValueError::new_err("RoadPush: grid too large"))?;
        Ok(Self { rows, cols, across, index: vec![NONE; n], chunks: Vec::new(), tiles: 0 })
    }

    #[getter]
    fn shape(&self) -> (usize, usize) {
        (self.rows, self.cols)
    }

    /// The bytes held.
    #[getter]
    fn nbytes(&self) -> usize {
        self.index.len() * 4 + self.chunks.len() * PER_CHUNK * TILE * 4
    }

    /// (dx, dy) of the pixels (rows, cols), as push[0, rows, cols] and push[1, rows, cols].
    #[allow(clippy::type_complexity)]
    fn at<'py>(&self, py: Python<'py>, rows: PyReadonlyArray1<'py, i64>, cols: PyReadonlyArray1<'py, i64>)
            -> PyResult<(Bound<'py, PyArray1<f32>>, Bound<'py, PyArray1<f32>>)> {
        let (r, c) = (rows.as_array(), cols.as_array());
        if r.len() != c.len() {
            return Err(PyValueError::new_err("RoadPush.at: a row and a column per pixel"));
        }
        let (mut x, mut y) = (Vec::with_capacity(r.len()), Vec::with_capacity(r.len()));
        for (&r, &c) in r.iter().zip(c.iter()) {
            if r < 0 || c < 0 || r as usize >= self.rows || c as usize >= self.cols {
                return Err(PyIndexError::new_err("RoadPush.at: off the grid"));
            }
            let v = self.get(r as usize, c as usize);
            x.push(v[0]);
            y.push(v[1]);
        }
        Ok((x.into_pyarray(py), y.into_pyarray(py)))
    }
}

/// natural_trees' push: the tiles or the whole array.
#[derive(FromPyObject)]
pub enum PushIn<'py> {
    Tiles(PyRef<'py, RoadPush>),
    Whole(PyReadonlyArray3<'py, f32>),
}

impl PushIn<'_> {
    pub fn shape(&self) -> (usize, usize) {
        match self {
            PushIn::Tiles(t) => (t.rows, t.cols),
            PushIn::Whole(a) => {
                let s = a.as_array();
                (s.shape()[1], s.shape()[2])
            }
        }
    }
    pub fn at(&self, r: usize, c: usize) -> (f64, f64) {
        match self {
            PushIn::Tiles(t) => {
                let v = t.get(r, c);
                (v[0] as f64, v[1] as f64)
            }
            PushIn::Whole(a) => {
                let a = a.as_array();
                (a[[0, r, c]] as f64, a[[1, r, c]] as f64)
            }
        }
    }
}
