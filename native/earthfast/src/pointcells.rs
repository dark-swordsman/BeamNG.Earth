//! BNGE_POINT_CELLS (server/pointcells.py; fork experiment): which map cells, which planning region and which bridge
//! decks many points lie near, in one pass without numpy's intermediate arrays. The same answers: a point's row is
//! taken from the latitudes between which it is certain, and worked out by the formula itself (libm's, as the Python's)
//! within a millimetre of an edge.
use crate::geotiles;
use numpy::{PyReadonlyArray1, PyReadonlyArray2, PyUntypedArrayMethods};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

const MARGIN_DEG: f64 = 1e-8; // (~1 mm; the formulas' own error is under 1e-12 degrees)
const FAST_Z: u32 = 20; // (finer rows: each point by the formula)

/// Rows found before, by the latitudes strictly between which every point has them.
struct Rows<F: Fn(f64) -> i64> {
    z: u32,
    exact: F,
    seen: Vec<(f64, f64, i64)>,
}

impl<F: Fn(f64) -> i64> Rows<F> {
    fn new(z: u32, exact: F) -> Self {
        Rows { z, exact, seen: Vec::with_capacity(8) }
    }

    #[inline]
    fn of(&mut self, lat: f64) -> i64 {
        for &(lo, hi, r) in &self.seen {
            if lat > lo && lat < hi {
                return r;
            }
        }
        let r = (self.exact)(lat);
        if self.z <= FAST_Z && self.seen.len() < 8 && r >= 0 && r < 1i64 << self.z {
            let (hi, lo) = (geotiles::lat_of(r as f64, self.z), geotiles::lat_of((r + 1) as f64, self.z));
            if lat > lo && lat < hi {
                self.seen.push((lo + MARGIN_DEG, hi - MARGIN_DEG, r));
            }
        }
        r
    }
}

/// mapcells.cells_near_points: the cells (y, x), sorted, that the box pad_lat, pad_lon round any of the points meets;
/// None with a point that is not finite (numpy's answer then).
#[pyfunction]
pub fn bnge_near_cells(py: Python<'_>, lat: PyReadonlyArray1<'_, f64>, lon: PyReadonlyArray1<'_, f64>, pad_lat: f64,
                       pad_lon: f64, z: u32) -> PyResult<Option<Vec<(i64, i64)>>> {
    let (la, lo) = (lat.as_slice()?, lon.as_slice()?);
    if la.len() != lo.len() || z > 30 {
        return Err(PyValueError::new_err("bnge_near_cells: lat and lon differ in length, or a zoom beyond 30"));
    }
    if !pad_lat.is_finite() || !pad_lon.is_finite() || la.iter().chain(lo).any(|v| !v.is_finite()) {
        return Ok(None);
    }
    Ok(Some(py.detach(|| {
        let n = 1i64 << z;
        let nf = n as f64;
        let mut rows = Rows::new(z, |lat: f64| {
            let lat = lat.max(-crate::mapcells::MAX_LAT).min(crate::mapcells::MAX_LAT);
            let y = (0.5 - libm::asinh(libm::tan(lat * (std::f64::consts::PI / 180.0))) / (2.0 * std::f64::consts::PI)) * nf;
            (y.floor() as i64).max(0).min(n - 1)
        });
        let col = |lon: f64| ((lon / 360.0 + 0.5) * nf).floor() as i64;
        let mut out = std::collections::BTreeSet::new();
        let mut last = (0i64, -1i64, 0i64, -1i64);
        for (&a, &o) in la.iter().zip(lo) {
            let b = (col(o - pad_lon), col(o + pad_lon), rows.of(a + pad_lat), rows.of(a - pad_lat));
            if b == last {
                continue;
            }
            last = b;
            for x in b.0..=b.1 {
                for y in b.2..=b.3 {
                    out.insert((y, x.rem_euclid(n)));
                }
            }
        }
        out.into_iter().collect()
    })))
}

/// geotiles.tile_of's tile (x, y) at zoom z when every point lies in one, else None.
#[pyfunction]
pub fn bnge_one_tile(py: Python<'_>, lat: PyReadonlyArray1<'_, f64>, lon: PyReadonlyArray1<'_, f64>, z: u32)
                     -> PyResult<Option<(i64, i64)>> {
    let (la, lo) = (lat.as_slice()?, lon.as_slice()?);
    if la.is_empty() || la.len() != lo.len() || z > 30 {
        return Ok(None);
    }
    let first = geotiles::tile_of(la[0], lo[0], z);
    Ok(py.detach(|| {
        let nf = (1u64 << z) as f64;
        let top = nf - 1.0;
        let mut rows = Rows::new(z, |lat: f64| geotiles::tile_of(lat, 0.0, z).1);
        // (the last points first: a grid that crosses an edge does so between its corners)
        for (&a, &o) in la.iter().zip(lo).rev() {
            let x = ((o + 180.0) / 360.0 * nf).floor().max(0.0).min(top) as i64;
            if x != first.0 || rows.of(a) != first.1 {
                return None;
            }
        }
        Some(first)
    }))
}

/// grading._Planner._near_pack: the boxes (n, 4: min e, min n, max e, max n) within r of the points' own box and, of
/// more than one point, of a point itself; in order.
#[pyfunction]
pub fn bnge_boxes_near(py: Python<'_>, boxes: PyReadonlyArray2<'_, f64>, e: PyReadonlyArray1<'_, f64>,
                       n: PyReadonlyArray1<'_, f64>, r: f64) -> PyResult<Vec<usize>> {
    let b = boxes.as_slice()?;
    let (e, n) = (e.as_slice()?, n.as_slice()?);
    if e.len() != n.len() || (!b.is_empty() && boxes.shape()[1] != 4) {
        return Err(PyValueError::new_err("bnge_boxes_near: (n, 4) boxes and as many e as n"));
    }
    if e.is_empty() || e.iter().chain(n).any(|v| v.is_nan()) {
        return Ok(vec![]);
    }
    Ok(py.detach(|| {
        let f = |v: &[f64]| v.iter().fold((f64::INFINITY, f64::NEG_INFINITY), |(a, b), &x| (a.min(x), b.max(x)));
        let ((e0, e1), (n0, n1)) = (f(e), f(n));
        let mut out = Vec::new();
        for (i, q) in b.chunks_exact(4).enumerate() {
            if !(q[2] >= e0 - r && q[3] >= n0 - r && q[0] <= e1 + r && q[1] <= n1 + r) {
                continue;
            }
            let (x0, x1, y0, y1) = (q[0] - r, q[2] + r, q[1] - r, q[3] + r);
            if e.len() == 1 || e.iter().zip(n).any(|(&x, &y)| x >= x0 && x <= x1 && y >= y0 && y <= y1) {
                out.push(i);
            }
        }
        out
    }))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(bnge_near_cells, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_one_tile, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_boxes_near, m)?)?;
    Ok(())
}
