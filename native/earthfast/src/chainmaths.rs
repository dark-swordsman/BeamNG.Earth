//! BNGE_NATIVE_MATHS (server/nativemaths.py; fork experiment): the small loops the bridge and tunnel chains, the cell
//! plans and the sign placement spend their time calling numpy for, one line or point at a time. numpy's numbers bit for
//! bit: its pairwise sums, minimum / maximum / clip with NaN carried on, libm's hypot (dnp.hypot).
use crate::dm::Dm;
use crate::levels::np_pairwise;
use numpy::{IntoPyArray, PyArray1, PyArray2, PyReadonlyArray1, PyReadonlyArray2};
use pyo3::prelude::*;

/// numpy's minimum / maximum: NaN if either is.
#[inline]
fn np_min(a: f64, b: f64) -> f64 {
    if a <= b || a.is_nan() { a } else { b }
}
#[inline]
fn np_max(a: f64, b: f64) -> f64 {
    if a >= b || a.is_nan() { a } else { b }
}
#[inline]
fn np_clip(x: f64, lo: f64, hi: f64) -> f64 {
    np_min(np_max(x, lo), hi)
}
/// Python's max(a, b): a unless b > a.
#[inline]
fn py_max(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

/// roads._tents (decks::deck_tents) into out.
fn tents(s: &[f64], z: &[f64], grade: f64, f: &mut Vec<f64>, b: &mut Vec<f64>) {
    let n = z.len();
    f.clear();
    f.extend_from_slice(z);
    b.clear();
    b.extend_from_slice(z);
    for i in 1..n {
        let c = f[i - 1] - grade * (s[i] - s[i - 1]);
        if c > f[i] {
            f[i] = c;
        }
    }
    for i in (0..n.saturating_sub(1)).rev() {
        let c = b[i + 1] - grade * (s[i + 1] - s[i]);
        if c > b[i] {
            b[i] = c;
        }
    }
    for i in 0..n {
        f[i] = np_max(f[i], b[i]);
    }
}

/// roads._curve_try: a deck line's heights by one curve length. limits: (DECK_DESIGN_GRADE, DECK_CURVE_MIN,
/// DECK_CURVE_KMIN). None where the arrays' sizes differ or hold under 2 points (the caller's numpy answers).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn bnge_curve_try<'py>(py: Python<'py>, s: PyReadonlyArray1<'py, f64>, want: PyReadonlyArray1<'py, f64>,
                           cap: PyReadonlyArray1<'py, f64>, z0: f64, zl: f64, g0: f64, gl: f64, step: f64, l: f64,
                           k: f64, iters: usize, limits: (f64, f64, f64)) -> PyResult<Option<Bound<'py, PyArray1<f64>>>> {
    let (s, want, cap) = (s.as_slice()?, want.as_slice()?, cap.as_slice()?);
    let n = s.len();
    if n < 2 || want.len() != n || cap.len() != n {
        return Ok(None);
    }
    let (grade, wmin, kmin) = limits;
    let mut raise = vec![0.0f64; n];
    let mut z: Vec<f64> = want.to_vec();
    let mut pts = vec![0.0f64; n];
    let (mut hull, mut back, mut ext) = (Vec::with_capacity(n), Vec::with_capacity(n), Vec::new());
    for _ in 0..iters {
        for i in 0..n {
            pts[i] = want[i] + raise[i];
        }
        pts[0] = z0;
        pts[n - 1] = zl;
        tents(s, &pts, grade, &mut hull, &mut back);
        for i in 0..n {
            hull[i] = np_min(hull[i], cap[i]);
        }
        let g = |i: usize| (hull[i + 1] - hull[i]) / np_max(s[i + 1] - s[i], 1e-9);
        let (first, last) = (g(0), g(n - 2));
        let (mut lo, mut hi) = (first, first);
        for i in 1..n - 1 {
            let v = g(i);
            lo = np_min(lo, v);
            hi = np_max(hi, v);
        }
        let a = py_max(py_max(hi - lo, (first - g0).abs()), (last - gl).abs());
        let w = np_clip(k * a, py_max(wmin, kmin * a), py_max(wmin, 0.8 * l));
        let q = (w / step).round_ties_even();
        if !q.is_finite() || q.abs() > 1e7 {
            return Ok(None);
        }
        let m = ((q as i64) | 1).max(1) as usize;
        let r = m / 2;
        let one = 1.0 / m as f64;
        z.clear();
        if r > 0 {
            // (np.convolve's windows: every sample times 1 / m, then numpy's sum of each window)
            ext.clear();
            ext.extend((1..=r).rev().map(|j| (z0 - g0 * step * j as f64) * one));
            ext.extend(hull.iter().map(|&v| v * one));
            ext.extend((1..=r).map(|j| (zl + gl * step * j as f64) * one));
            z.extend((0..n).map(|i| 0.0 + np_pairwise(&ext[i..i + m])));
        } else {
            z.extend_from_slice(&hull);
        }
        let (c0, c1) = (z0 - z[0], (zl - z[n - 1]) - (z0 - z[0]));
        let lm = py_max(l, 1e-9);
        for i in 0..n {
            z[i] = z[i] + c0 + c1 * (s[i] / lm);
        }
        let mut top = 0.0f64;
        for i in 0..n {
            top = np_max(top, if i == 0 || i == n - 1 { 0.0 } else { want[i] - z[i] });
        }
        if top <= 0.02 {
            break;
        }
        for i in 1..n - 1 {
            raise[i] += np_max(want[i] - z[i], 0.0);
        }
        // (the ends' shortfall is 0: + 0.0)
    }
    Ok(Some(z.into_pyarray(py)))
}

#[inline]
fn seg_d(px: f64, py: f64, ax: f64, ay: f64, dx: f64, dy: f64, l2: f64) -> f64 {
    let t = np_clip(((px - ax) * dx + (py - ay) * dy) / l2, 0.0, 1.0);
    (ax + t * dx, ay + t * dy, px, py).far()
}
trait Far {
    fn far(self) -> f64;
}
impl Far for (f64, f64, f64, f64) {
    #[inline]
    fn far(self) -> f64 {
        (self.2 - self.0).dhypot(self.3 - self.1)
    }
}

/// roads._seg_dist: distance from the points p (N, 2) to the segments a-b (M, 2): (N, M).
#[pyfunction]
pub fn bnge_seg_dist<'py>(py: Python<'py>, p: PyReadonlyArray2<'py, f64>, a: PyReadonlyArray2<'py, f64>,
                          b: PyReadonlyArray2<'py, f64>) -> PyResult<Bound<'py, PyArray2<f64>>> {
    let (p, a, b) = (p.as_array(), a.as_array(), b.as_array());
    let (n, m) = (p.nrows(), a.nrows());
    if b.nrows() != m || (n > 0 && p.ncols() < 2) || (m > 0 && (a.ncols() < 2 || b.ncols() < 2)) {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_seg_dist: points (N, 2), segments (M, 2) twice"));
    }
    let seg: Vec<[f64; 5]> = (0..m)
        .map(|j| {
            let (dx, dy) = (b[[j, 0]] - a[[j, 0]], b[[j, 1]] - a[[j, 1]]);
            [a[[j, 0]], a[[j, 1]], dx, dy, np_max(dx * dx + dy * dy, 1e-12)]
        })
        .collect();
    let mut out = numpy::ndarray::Array2::<f64>::zeros((n, m));
    for i in 0..n {
        let (x, y) = (p[[i, 0]], p[[i, 1]]);
        for (j, g) in seg.iter().enumerate() {
            out[[i, j]] = seg_d(x, y, g[0], g[1], g[2], g[3], g[4]);
        }
    }
    Ok(out.into_pyarray(py))
}

/// The least distance from (x, y) to the polyline line (k >= 2, >= 2 columns), squared lengths under eps as eps
/// (bridgetypes._seg_dist: 1e-9, furniture._seg_dist_min: 1e-12). NaN where any segment's is (np.min).
#[pyfunction]
pub fn bnge_point_line(x: f64, y: f64, line: PyReadonlyArray2<'_, f64>, eps: f64) -> PyResult<f64> {
    let l = line.as_array();
    let k = l.nrows();
    if k < 2 || l.ncols() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_point_line: a line of 2 points and more"));
    }
    let mut best = f64::INFINITY;
    for j in 0..k - 1 {
        let (ax, ay) = (l[[j, 0]], l[[j, 1]]);
        let (dx, dy) = (l[[j + 1, 0]] - ax, l[[j + 1, 1]] - ay);
        let d = seg_d(x, y, ax, ay, dx, dy, np_max(dx * dx + dy * dy, eps));
        best = if j == 0 { d } else { np_min(best, d) };
    }
    Ok(best)
}

/// segment_crossings_lists (roads._crossings_by, roads._crossings) without copying the ground lines no part's box meets:
/// the scan's own first test, made while the arrays are read (a cell plan's 1,000 lines a call, most of them far).
#[pyfunction]
pub fn bnge_crossings(py: Python<'_>, parts: Vec<PyReadonlyArray2<'_, f64>>, ground: Vec<PyReadonlyArray2<'_, f64>>)
                      -> PyResult<Vec<(usize, usize, f64, f64, f64)>> {
    let bbox = |a: &numpy::ndarray::ArrayView2<f64>| {
        let (mut x0, mut y0, mut x1, mut y1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
        if let Some(v) = a.as_slice() {
            for p in v.chunks_exact(a.ncols().max(1)) {
                x0 = x0.min(p[0]); x1 = x1.max(p[0]);
                y0 = y0.min(p[1]); y1 = y1.max(p[1]);
            }
        } else {
            for r in 0..a.nrows() {
                x0 = x0.min(a[[r, 0]]); x1 = x1.max(a[[r, 0]]);
                y0 = y0.min(a[[r, 1]]); y1 = y1.max(a[[r, 1]]);
            }
        }
        (x0, y0, x1, y1)
    };
    let pack = |lines: &[numpy::ndarray::ArrayView2<f64>]| {
        let n: usize = lines.iter().map(|a| a.nrows()).sum();
        let mut pts = numpy::ndarray::Array2::<f64>::zeros((n, 2));
        let mut starts = numpy::ndarray::Array1::<i64>::zeros(lines.len() + 1);
        let mut k = 0usize;
        for (j, a) in lines.iter().enumerate() {
            for r in 0..a.nrows() {
                pts[[k, 0]] = a[[r, 0]];
                pts[[k, 1]] = a[[r, 1]];
                k += 1;
            }
            starts[j + 1] = k as i64;
        }
        (pts, starts)
    };
    let (pv, gv): (Vec<_>, Vec<_>) = (parts.iter().map(|a| a.as_array()).collect(),
                                      ground.iter().map(|a| a.as_array()).collect());
    if pv.iter().chain(&gv).any(|a| a.nrows() > 0 && a.ncols() < 2) {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_crossings: lines (k, >= 2)"));
    }
    let (mut lx0, mut ly0, mut lx1, mut ly1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    for a in pv.iter().filter(|a| a.nrows() >= 2) {
        let b = bbox(a);
        lx0 = lx0.min(b.0); ly0 = ly0.min(b.1); lx1 = lx1.max(b.2); ly1 = ly1.max(b.3);
    }
    let mut at = Vec::new();
    let mut near = Vec::new();
    for (g, a) in gv.iter().enumerate() {
        if a.nrows() < 2 {
            continue;
        }
        let (gx0, gy0, gx1, gy1) = bbox(a);
        if gx1 < lx0 || gx0 > lx1 || gy1 < ly0 || gy0 > ly1 {
            continue;
        }
        at.push(g);
        near.push(a.view());
    }
    if near.is_empty() {
        return Ok(Vec::new());
    }
    let ((pa, ps), (ga, gs)) = (pack(&pv), pack(&near));
    let mut out = py.detach(|| crate::segment_crossings_core(pa.view(), ps.view(), ga.view(), gs.view()));
    for r in out.iter_mut() {
        r.1 = at[r.1];
    }
    Ok(out)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(bnge_curve_try, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_seg_dist, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_point_line, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_crossings, m)?)?;
    Ok(())
}
