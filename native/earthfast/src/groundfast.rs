//! The generated ground's per-texel lookups that were numpy passes over the whole square (fork experiment
//! BNGE_FAST_KERNELS): the canopy heights under the texels and the data cell of each.

use numpy::ndarray::Array2;
use numpy::{IntoPyArray, PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use crate::fastk::floor_i;

type Raster<'py> = (PyReadonlyArray2<'py, u8>, f64, f64, f64, f64, u8);

/// Texels looked at together: a row's neighbours mostly lie in one raster and one data cell.
const RUN: usize = 64;

/// The least and greatest of v; a NaN makes both NaN (no comparison with them holds).
#[inline]
fn range(v: &[f64]) -> (f64, f64) {
    let (mut lo, mut hi, mut sum) = (f64::INFINITY, f64::NEG_INFINITY, 0.0);
    for &x in v {
        lo = if x < lo { x } else { lo };
        hi = if x > hi { x } else { hi };
        sum += x * 0.0;
    }
    (lo + sum, hi + sum)
}

/// genground.canopy_grid: the canopy height (`empty` where none) at the texels (mx, my) (h, w) from the rasters
/// (data, x0, y0, dx, dy, its nodata or 0: maprasters.Raster, nearest pixel), a later raster over an earlier one.
#[pyfunction]
pub fn gg_canopy<'py>(py: Python<'py>, mx: PyReadonlyArray2<'py, f64>, my: PyReadonlyArray2<'py, f64>,
                      rasters: Vec<Raster<'py>>, empty: u8) -> PyResult<Bound<'py, PyArray2<u8>>> {
    let (mx, my) = (mx.as_array(), my.as_array());
    if mx.dim() != my.dim() {
        return Err(PyValueError::new_err("gg_canopy: mx and my of one shape"));
    }
    let rs: Vec<_> = rasters.iter().map(|(d, x0, y0, dx, dy, none)| (d.as_array(), *x0, *y0, *dx, *dy, *none)).collect();
    let dim = mx.dim();
    let out = py.detach(|| {
        let mut out = vec![empty; mx.len()];
        let (mx, my) = (mx.as_standard_layout(), my.as_standard_layout());
        let (mx, my) = (mx.as_slice().expect("standard"), my.as_slice().expect("standard"));
        for ((o, x), y) in out.chunks_mut(RUN).zip(mx.chunks(RUN)).zip(my.chunks(RUN)) {
            let ((lx, hx), (ly, hy)) = (range(x), range(y));
            for (data, x0, y0, dx, dy, none) in &rs {
                let (h, w) = data.dim();
                let (x1, y1) = (x0 + w as f64 * dx, y0 - h as f64 * dy);
                // (not "past": a NaN's range is looked at texel by texel)
                if hx < *x0 || lx >= x1 || ly > *y0 || hy <= y1 {
                    continue;
                }
                for ((o, &x), &y) in o.iter_mut().zip(x).zip(y) {
                    if x >= *x0 && x < x1 && y <= *y0 && y > y1 {
                        let c = floor_i((x - x0) / dx).0;
                        let r = floor_i((y0 - y) / dy).0;
                        // (the box's test and the pixel's may round apart at the far edges: Raster.sample's nodata)
                        *o = if c >= 0 && r >= 0 && (c as usize) < w && (r as usize) < h {
                            data[[r as usize, c as usize]]
                        } else {
                            *none
                        };
                    }
                }
            }
        }
        let out = Array2::from_shape_vec(dim, out).expect("sized");
        out
    });
    Ok(out.into_pyarray(py))
}

/// genground.shade's data cells: (codes, their number per texel): code = tx * nz + ty of each texel's cell on the
/// nz x nz grid of side `span` metres round 0 (half: span's half as the caller's floats have it), clamped to it; the
/// codes ascending. None where the texels lie in more than 256 cells' box.
#[pyfunction]
#[allow(clippy::type_complexity)]
pub fn gg_cells<'py>(py: Python<'py>, mx: PyReadonlyArray2<'py, f64>, my: PyReadonlyArray2<'py, f64>, half: f64,
                     span: f64, nz: i64) -> PyResult<Option<(Vec<i64>, Bound<'py, PyArray2<u8>>)>> {
    let (mx, my) = (mx.as_array(), my.as_array());
    if mx.dim() != my.dim() || mx.is_empty() || nz < 1 {
        return Err(PyValueError::new_err("gg_cells: mx and my of one shape, not empty"));
    }
    let dim = mx.dim();
    let got = py.detach(|| {
        let top = nz - 1;
        // (floor then clamp, as numpy's)
        let cell = |v: f64| floor_i(v / span * nz as f64).0.clamp(0, top);
        let (mx, my) = (mx.as_standard_layout(), my.as_standard_layout());
        let (mx, my) = (mx.as_slice().expect("standard"), my.as_slice().expect("standard"));
        let runs: Vec<_> = mx.chunks(RUN).zip(my.chunks(RUN)).map(|(x, y)| (range(x), range(y))).collect();
        let (mut lx, mut hx, mut ly, mut hy) = (f64::INFINITY, f64::NEG_INFINITY, f64::INFINITY, f64::NEG_INFINITY);
        for &((a, b), (c, d)) in &runs {
            if ![a, b, c, d].iter().all(|v| v.abs() < 1e12) {
                return None;
            }
            (lx, hx, ly, hy) = (lx.min(a), hx.max(b), ly.min(c), hy.max(d));
        }
        // (the steps are monotone: a box's corners bound its texels' cells)
        let (x0, x1) = (cell(lx + half), cell(hx + half));
        let (y0, y1) = (cell(half - hy), cell(half - ly));
        let ny = y1 - y0 + 1;
        let n = (x1 - x0 + 1) * ny;
        if n > 256 {
            return None;
        }
        let of = |x: f64, y: f64| ((cell(x + half) - x0) * ny + cell(half - y) - y0) as u8;
        let mut seen = [false; 256];
        let mut at = vec![0u8; mx.len()];
        for (((o, x), y), &((a, b), (c, d))) in at.chunks_mut(RUN).zip(mx.chunks(RUN)).zip(my.chunks(RUN)).zip(&runs) {
            let q = of(a, d);
            if q == of(b, c) && q == of(a, c) {
                o.fill(q);
                seen[q as usize] = true;
                continue;
            }
            for ((o, &x), &y) in o.iter_mut().zip(x).zip(y) {
                *o = of(x, y);
                seen[*o as usize] = true;
            }
        }
        let mut number = [0u8; 256];
        let mut codes = Vec::new();
        for q in 0..n {
            if seen[q as usize] {
                number[q as usize] = codes.len() as u8;
                codes.push((x0 + q / ny) * nz + y0 + q % ny);
            }
        }
        if codes.len() > 1 {
            at.iter_mut().for_each(|q| *q = number[*q as usize]);
        } else {
            at.fill(0);
        }
        let at = Array2::from_shape_vec(dim, at).expect("sized");
        Some((codes, at))
    });
    Ok(got.map(|(codes, at)| (codes, at.into_pyarray(py))))
}
