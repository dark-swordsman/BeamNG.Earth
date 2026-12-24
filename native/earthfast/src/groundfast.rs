//! The generated ground's per-texel lookups that were numpy passes over the whole square (fork experiment
//! BNGE_FAST_KERNELS): the canopy heights under the texels and the data cell of each.

use numpy::ndarray::Array2;
use numpy::{IntoPyArray, PyArray2, PyReadonlyArray2};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use crate::fastk::floor_i;

type Raster<'py> = (PyReadonlyArray2<'py, u8>, f64, f64, f64, f64, u8);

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
    let out = py.detach(|| {
        let mut out = Array2::from_elem(mx.dim(), empty);
        for (data, x0, y0, dx, dy, none) in &rs {
            let (h, w) = data.dim();
            let (x1, y1) = (x0 + w as f64 * dx, y0 - h as f64 * dy);
            for ((o, &x), &y) in out.iter_mut().zip(&mx).zip(&my) {
                if x >= *x0 && x < x1 && y <= *y0 && y > y1 {
                    let c = floor_i((x - x0) / dx).0;
                    let r = floor_i((y0 - y) / dy).0;
                    // (the box's test and the pixel's may round apart at the far edges: Raster.sample's nodata there)
                    *o = if c >= 0 && r >= 0 && (c as usize) < w && (r as usize) < h {
                        data[[r as usize, c as usize]]
                    } else {
                        *none
                    };
                }
            }
        }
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
    let got = py.detach(|| {
        let top = (nz - 1) as f64;
        // (floor then clamp, as numpy's; a NaN's cast is not used: the grid has none)
        let cell = |v: f64| ((v / span * nz as f64).floor().max(0.0).min(top)) as i64;
        let (mut lx, mut hx, mut ly, mut hy) = (f64::INFINITY, f64::NEG_INFINITY, f64::INFINITY, f64::NEG_INFINITY);
        for (&x, &y) in mx.iter().zip(&my) {
            if !(x.is_finite() && y.is_finite()) {
                return None;
            }
            (lx, hx) = (lx.min(x), hx.max(x));
            (ly, hy) = (ly.min(y), hy.max(y));
        }
        // (the steps are monotone: the box's corners bound every texel's cell)
        let (x0, x1) = (cell(lx + half), cell(hx + half));
        let (y0, y1) = (cell(half - hy), cell(half - ly));
        let n = (x1 - x0 + 1) * (y1 - y0 + 1);
        if n > 256 {
            return None;
        }
        let ny = y1 - y0 + 1;
        let mut seen = [false; 256];
        let mut at = Array2::<u8>::zeros(mx.dim());
        for ((o, &x), &y) in at.iter_mut().zip(&mx).zip(&my) {
            let q = (cell(x + half) - x0) * ny + cell(half - y) - y0;
            seen[q as usize] = true;
            *o = q as u8;
        }
        let mut number = [0u8; 256];
        let mut codes = Vec::new();
        for q in 0..n {
            if seen[q as usize] {
                number[q as usize] = codes.len() as u8;
                codes.push((x0 + q / ny) * nz + y0 + q % ny);
            }
        }
        at.mapv_inplace(|q| number[q as usize]);
        Some((codes, at))
    });
    Ok(got.map(|(codes, at)| (codes, at.into_pyarray(py))))
}
