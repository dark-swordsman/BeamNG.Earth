//! BNGE_NATIVE_MATHS (server/nativemaths.py; fork experiment): the small loops the bridge and tunnel chains, the cell
//! plans and the sign placement spend their time calling numpy for, one line or point at a time. numpy's numbers bit for
//! bit: its pairwise sums, minimum / maximum / clip with NaN carried on, libm's hypot (dnp.hypot).
use crate::dm::Dm;
use crate::levels::np_pairwise;
use numpy::{IntoPyArray, PyArray1, PyArray2, PyArrayMethods, PyReadonlyArray1, PyReadonlyArray2};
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

/// over_tunnel for many tunnels (grading.Grader._over_tunnels): each line's own test, the points sorted once for all of
/// them and only when a line's box (+ its half width) meets the points'.
#[pyfunction]
pub fn bnge_over_tunnels(mut mask: numpy::PyReadwriteArray1<'_, bool>, e: PyReadonlyArray1<'_, f64>,
                         n: PyReadonlyArray1<'_, f64>, lines: Vec<(PyReadonlyArray2<'_, f64>, f64)>, keep_in: f64)
                         -> PyResult<()> {
    let (ev, nv) = (e.as_slice()?, n.as_slice()?);
    let mv = mask.as_slice_mut()?;
    let np_ = ev.len();
    if np_ == 0 || nv.len() != np_ || mv.len() != np_ {
        return Ok(());
    }
    let (mut x0, mut y0, mut x1, mut y1) = (f64::INFINITY, f64::INFINITY, f64::NEG_INFINITY, f64::NEG_INFINITY);
    for i in 0..np_ {
        x0 = x0.min(ev[i]);
        x1 = x1.max(ev[i]);
        y0 = y0.min(nv[i]);
        y1 = y1.max(nv[i]);
    }
    let mut order: Vec<usize> = Vec::new();
    let mut sorted_e: Vec<f64> = Vec::new();
    let mut sj: Vec<f64> = Vec::new();
    for (line, hw) in &lines {
        let (xv, hw) = (line.as_array(), *hw);
        let k = xv.nrows();
        if k < 2 {
            continue;
        }
        if xv.ncols() < 2 {
            return Err(pyo3::exceptions::PyValueError::new_err("bnge_over_tunnels: lines (k, >= 2)"));
        }
        sj.clear();
        let mut total = -1.0f64;
        for j in 0..k - 1 {
            let (a0, a1, b0, b1) = (xv[[j, 0]], xv[[j, 1]], xv[[j + 1, 0]], xv[[j + 1, 1]]);
            if a0.min(b0) - hw > x1 || a0.max(b0) + hw < x0 || a1.min(b1) - hw > y1 || a1.max(b1) + hw < y0 {
                continue;
            }
            if sj.is_empty() {
                sj.push(0.0);
                for q in 0..k - 1 {
                    let (d0, d1) = (xv[[q + 1, 0]] - xv[[q, 0]], xv[[q + 1, 1]] - xv[[q, 1]]);
                    let s = sj[q] + (d0 * d0 + d1 * d1).max(1e-12).sqrt();
                    sj.push(s);
                }
                total = sj[k - 1];
            }
            if sorted_e.is_empty() {
                order = (0..np_).filter(|&i| ev[i].is_finite() && nv[i].is_finite()).collect();
                order.sort_unstable_by(|&p, &q| ev[p].total_cmp(&ev[q]));
                sorted_e = order.iter().map(|&i| ev[i]).collect();
                if sorted_e.is_empty() {
                    return Ok(());
                }
            }
            let (ab0, ab1) = (b0 - a0, b1 - a1);
            let l2 = (ab0 * ab0 + ab1 * ab1).max(1e-12);
            let len = l2.sqrt();
            let (lo_e, hi_e) = (a0.min(b0) - hw, a0.max(b0) + hw);
            let (lo_n, hi_n) = (a1.min(b1) - hw, a1.max(b1) + hw);
            let first = sorted_e.partition_point(|&x| x < lo_e);
            let last = sorted_e.partition_point(|&x| x <= hi_e);
            for &i in &order[first..last.max(first)] {
                if mv[i] || nv[i] < lo_n || nv[i] > hi_n {
                    continue;
                }
                let t = ((ev[i] - a0) * ab0 + (nv[i] - a1) * ab1) / l2;
                if !(t > 0.0 && t < 1.0) {
                    continue;
                }
                let s_ = sj[j] + t * len;
                if !(s_ > keep_in && s_ < total - keep_in) {
                    continue;
                }
                if ((ev[i] - a0) * ab1 - (nv[i] - a1) * ab0).abs() / len <= hw {
                    mv[i] = true;
                }
            }
        }
    }
    Ok(())
}

/// roads._deck_beside: the lines sampled every step m along them (np.arange, np.interp) and decks::deck_beside on them.
#[pyfunction]
pub fn bnge_deck_beside<'py>(py: Python<'py>, lines: Vec<PyReadonlyArray2<'py, f64>>, widths: PyReadonlyArray1<'py, f64>,
                             step: f64, touch: f64) -> PyResult<Bound<'py, PyArray2<i64>>> {
    let (mut pts, mut poff, mut qs, mut qoff) = (Vec::new(), vec![0i64], Vec::new(), vec![0i64]);
    let (mut s, mut x, mut y, mut t) = (Vec::new(), Vec::new(), Vec::new(), Vec::new());
    for l in &lines {
        let a = l.as_array();
        let k = a.nrows();
        if k > 0 && a.ncols() < 2 {
            return Err(pyo3::exceptions::PyValueError::new_err("bnge_deck_beside: lines (k, >= 2)"));
        }
        x.clear(); y.clear(); s.clear(); t.clear();
        x.extend((0..k).map(|i| a[[i, 0]]));
        y.extend((0..k).map(|i| a[[i, 1]]));
        for i in 0..k {
            pts.push(x[i]);
            pts.push(y[i]);
        }
        poff.push(poff[poff.len() - 1] + k as i64);
        if k >= 2 {
            s.push(0.0);
            let mut c = 0.0f64;
            for i in 0..k - 1 {
                let d = (x[i + 1] - x[i]).dhypot(y[i + 1] - y[i]);
                c = if i == 0 { d } else { c + d };
                s.push(c);
            }
            let n = ((s[k - 1] + 1e-9) / step).ceil();
            if !n.is_finite() || n > 1e8 {
                return Err(pyo3::exceptions::PyValueError::new_err("bnge_deck_beside: a line's length"));
            }
            t.extend((0..n.max(0.0) as usize).map(|i| i as f64 * step));
            let (qx, qy) = (crate::dm::interp(&t, &s, &x, None, None), crate::dm::interp(&t, &s, &y, None, None));
            for i in 0..t.len() {
                qs.push(qx[i]);
                qs.push(qy[i]);
            }
        }
        qoff.push((qs.len() / 2) as i64);
    }
    let two = |v: Vec<f64>| numpy::ndarray::Array2::from_shape_vec((v.len() / 2, 2), v).unwrap().into_pyarray(py);
    let (q, p) = (two(qs), two(pts));
    Ok(crate::decks::deck_beside(py, q.readonly(), qoff.into_pyarray(py).readonly(), p.readonly(),
                                 poff.into_pyarray(py).readonly(), widths, touch))
}

/// The arcs along a polyline's first two columns, 0 first: np.r_[0, cumsum of its segments' lengths]; hyp: dnp.hypot's
/// lengths, else dnp.norm's (the root of the squares' sum).
#[pyfunction]
pub fn bnge_arc<'py>(py: Python<'py>, line: PyReadonlyArray2<'py, f64>, hyp: bool) -> PyResult<Bound<'py, PyArray1<f64>>> {
    let a = line.as_array();
    let k = a.nrows();
    if a.ncols() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_arc: a line (k, >= 2)"));
    }
    let mut out = Vec::with_capacity(k.max(1));
    out.push(0.0);
    let mut c = 0.0f64;
    for i in 1..k {
        let (dx, dy) = (a[[i, 0]] - a[[i - 1, 0]], a[[i, 1]] - a[[i - 1, 1]]);
        let d = if hyp { dx.dhypot(dy) } else { (dx * dx + dy * dy).sqrt() };
        c = if i == 1 { d } else { c + d };
        out.push(c);
    }
    Ok(out.into_pyarray(py))
}

/// numpy's argmax: the first NaN, else the first greatest.
#[inline]
fn np_argmax(n: usize, at: impl Fn(usize) -> f64) -> (usize, f64) {
    let (mut k, mut best) = (0usize, at(0));
    for i in 1..n {
        if best.is_nan() {
            break;
        }
        let v = at(i);
        if v > best || v.is_nan() {
            k = i;
            best = v;
        }
    }
    (k, best)
}

/// roads.simplify's kept rows: Douglas-Peucker on xy, and on z (the third column) scaled by tol / ztol when given.
#[pyfunction]
#[pyo3(signature = (pts, tol, ztol=None))]
pub fn bnge_simplify<'py>(py: Python<'py>, pts: PyReadonlyArray2<'py, f64>, tol: f64, ztol: Option<f64>)
                          -> PyResult<Bound<'py, PyArray1<bool>>> {
    let p = pts.as_array();
    let n = p.nrows();
    if n < 3 || p.ncols() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_simplify: a line of 3 points and more"));
    }
    let zs = ztol.filter(|_| p.ncols() >= 3).map(|z| tol / z);
    let mut keep = vec![false; n];
    keep[0] = true;
    keep[n - 1] = true;
    let mut stack = vec![(0usize, n - 1)];
    while let Some((i, j)) = stack.pop() {
        if j <= i + 1 {
            continue;
        }
        let (ax, ay) = (p[[i, 0]], p[[i, 1]]);
        let (dx, dy) = (p[[j, 0]] - ax, p[[j, 1]] - ay);
        let l = crate::py_hypot(dx, dy);
        let (k, d) = np_argmax(j - i - 1, |q| {
            let (rx, ry) = (p[[i + 1 + q, 0]] - ax, p[[i + 1 + q, 1]] - ay);
            let flat = if l < 1e-9 { rx.dhypot(ry) } else { (dx * ry - dy * rx).abs() / l };
            let Some(sc) = zs else { return flat };
            let t = if l >= 1e-9 { np_clip((rx * dx + ry * dy) / (l * l), 0.0, 1.0) } else { 0.0 };
            let (z0, z1) = (p[[i, 2]], p[[j, 2]]);
            np_max(flat, (p[[i + 1 + q, 2]] - (z0 + t * (z1 - z0))).abs() * sc)
        });
        if d > tol {
            let m = i + 1 + k;
            keep[m] = true;
            stack.push((i, m));
            stack.push((m, j));
        }
    }
    Ok(keep.into_pyarray(py))
}

/// navgraph._rdp: the rows Douglas-Peucker keeps by the distance to the finite chord.
#[pyfunction]
pub fn bnge_rdp<'py>(py: Python<'py>, p: PyReadonlyArray2<'py, f64>, tol: f64) -> PyResult<Bound<'py, PyArray1<i64>>> {
    let p = p.as_array();
    let n = p.nrows();
    if n < 1 || p.ncols() != 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_rdp: a line (k, 2)"));
    }
    let mut keep = vec![false; n];
    keep[0] = true;
    keep[n - 1] = true;
    let mut stack = vec![(0usize, n - 1)];
    while let Some((a, b)) = stack.pop() {
        if b <= a + 1 {
            continue;
        }
        let (ax, ay) = (p[[a, 0]], p[[a, 1]]);
        let (dx, dy) = (p[[b, 0]] - ax, p[[b, 1]] - ay);
        let l = crate::py_hypot(dx, dy);
        let (k, d) = np_argmax(b - a - 1, |q| {
            let (rx, ry) = (p[[a + 1 + q, 0]] - ax, p[[a + 1 + q, 1]] - ay);
            let t = if l > 1e-9 { np_clip((rx * dx + ry * dy) / (l * l), 0.0, 1.0) } else { 0.0 };
            (rx - t * dx).dhypot(ry - t * dy)
        });
        if d > tol {
            let m = a + 1 + k;
            keep[m] = true;
            stack.push((a, m));
            stack.push((m, b));
        }
    }
    Ok((0..n).filter(|&i| keep[i]).map(|i| i as i64).collect::<Vec<_>>().into_pyarray(py))
}

/// exitsigns._nearest's one line: (segment, distance, t, nearest x, y) of the point (x, y).
#[pyfunction]
pub fn bnge_nearest_seg(x: f64, y: f64, line: PyReadonlyArray2<'_, f64>) -> PyResult<(usize, f64, f64, f64, f64)> {
    let l = line.as_array();
    let k = l.nrows();
    if k < 2 || l.ncols() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_nearest_seg: a line of 2 points and more"));
    }
    let mut best = (0usize, f64::NAN, 0.0, 0.0, 0.0);
    for j in 0..k - 1 {
        let (ax, ay) = (l[[j, 0]], l[[j, 1]]);
        let (dx, dy) = (l[[j + 1, 0]] - ax, l[[j + 1, 1]] - ay);
        // (0.0 +: numpy's sum of two -0 is 0)
        let t = np_clip((0.0 + (x - ax) * dx + (y - ay) * dy) / np_max(dx * dx + dy * dy, 1e-12), 0.0, 1.0);
        let (qx, qy) = (ax + t * dx, ay + t * dy);
        let (ex, ey) = (qx - x, qy - y);
        let d = (ex * ex + ey * ey).sqrt();
        if j == 0 || d < best.1 || (d.is_nan() && !best.1.is_nan()) {
            best = (j, d, t, qx, qy);
        }
        if d.is_nan() {
            break;          // (numpy's argmin: the first NaN)
        }
    }
    Ok(best)
}

/// The columns of pts (k, c) read at the stations at by np.interp over the stations xp: rampmerges.sample, _at_edge.
#[pyfunction]
pub fn bnge_interp_rows<'py>(py: Python<'py>, at: PyReadonlyArray1<'py, f64>, xp: PyReadonlyArray1<'py, f64>,
                             pts: PyReadonlyArray2<'py, f64>, cols: usize) -> PyResult<Bound<'py, PyArray2<f64>>> {
    let (at, xp, pts) = (at.as_array().to_vec(), xp.as_array().to_vec(), pts.as_array());
    if xp.is_empty() || pts.nrows() != xp.len() || pts.ncols() < cols {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_interp_rows: a station for each row"));
    }
    let mut out = numpy::ndarray::Array2::<f64>::zeros((at.len(), cols));
    for c in 0..cols {
        let fp = pts.column(c).to_vec();
        for (o, v) in out.column_mut(c).iter_mut().zip(crate::dm::interp(&at, &xp, &fp, None, None)) {
            *o = v;
        }
    }
    Ok(out.into_pyarray(py))
}

/// busstations.centroid of (n, 2) points: the ring's by area, else the opened ring's mean (numpy's sum down the rows).
/// None: numpy's to answer (no point, more columns, rows not one after the other).
pub fn centroid(xy: PyReadonlyArray2<'_, f64>) -> PyResult<Option<(f64, f64)>> {
    let r = xy.as_array();
    let mut n = r.nrows();
    if n == 0 || r.ncols() != 2 || r.as_slice().is_none() {
        return Ok(None);
    }
    if n >= 2 && np_max((r[[0, 0]] - r[[n - 1, 0]]).abs(), (r[[0, 1]] - r[[n - 1, 1]]).abs()) < 1e-6 {
        n -= 1;
    }
    let (mut x, mut y) = (0.0f64, 0.0f64);
    for i in 0..n {
        x += r[[i, 0]];
        y += r[[i, 1]];
    }
    Ok(Some(crate::stationgeom::ring_centroid(xy)?.unwrap_or((x / n as f64, y / n as f64))))
}

/// centroid() for its test.
#[pyfunction]
pub fn bnge_centroid(xy: PyReadonlyArray2<'_, f64>) -> PyResult<Option<(f64, f64)>> {
    centroid(xy)
}

/// Is BNGE_NATIVE_MATHS on (for the switch's parts inside other kernels)?
pub fn on() -> bool {
    static ON: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ON.get_or_init(|| std::env::var("BNGE_NATIVE_MATHS")
        .is_ok_and(|v| matches!(v.trim().to_lowercase().as_str(), "1" | "on" | "true" | "yes")))
}

/// The length of a polyline's first two columns: numpy's pairwise sum of its segments' dnp.hypot.
#[pyfunction]
pub fn bnge_path_len(line: PyReadonlyArray2<'_, f64>) -> PyResult<f64> {
    let a = line.as_array();
    if a.ncols() < 2 {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_path_len: a line (k, >= 2)"));
    }
    let d: Vec<f64> =
        (1..a.nrows()).map(|i| (a[[i, 0]] - a[[i - 1, 0]]).dhypot(a[[i, 1]] - a[[i - 1, 1]])).collect();
    Ok(crate::junctionsnap::np_sum(&d))
}

/// (n, 4): each line's min x, min y, max x, max y over its first two columns (NaN carried on, as numpy's min / max).
#[pyfunction]
pub fn bnge_line_boxes<'py>(py: Python<'py>, lines: Vec<PyReadonlyArray2<'py, f64>>)
                            -> PyResult<Bound<'py, PyArray2<f64>>> {
    let mut out = Vec::with_capacity(lines.len() * 4);
    for l in &lines {
        let a = l.as_array();
        if a.ncols() < 2 || a.nrows() == 0 {
            return Err(pyo3::exceptions::PyValueError::new_err("bnge_line_boxes: lines (k >= 1, >= 2)"));
        }
        let mut b = [a[[0, 0]], a[[0, 1]], a[[0, 0]], a[[0, 1]]];
        for r in a.rows() {
            b = [np_min(b[0], r[0]), np_min(b[1], r[1]), np_max(b[2], r[0]), np_max(b[3], r[1])];
        }
        out.extend(b);
    }
    out.into_pyarray(py).reshape([lines.len(), 4])
}

/// Per span i of ends (n, 4: its first x, y, its last x, y): is another span's end within near m (dnp.hypot) of one of
/// its ends; skip: the spans that are not asked for others whose own skip is false (_lower_underpasses' stubs).
#[pyfunction]
pub fn bnge_ends_joined(ends: PyReadonlyArray2<'_, f64>, skip: Vec<bool>, near: f64) -> PyResult<Vec<bool>> {
    let e = ends.as_array();
    let n = e.nrows();
    if e.ncols() != 4 || skip.len() != n {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_ends_joined: ends (n, 4), skip (n,)"));
    }
    let far = near * 1.001;     // (past it on one axis: past near whatever the rounding)
    let meets = |i: usize, j: usize| {
        [(0, 0), (0, 2), (2, 0), (2, 2)].iter().any(|&(a, b)| {
            let (dx, dy) = (e[[j, a]] - e[[i, b]], e[[j, a + 1]] - e[[i, b + 1]]);
            !(dx.abs() > far || dy.abs() > far) && dx.dhypot(dy) < near
        })
    };
    Ok((0..n).map(|i| (0..n).any(|j| j != i && !(skip[j] && !skip[i]) && meets(i, j))).collect())
}

/// railstationmesh._clip_half's walk: the part of the polygon (k, 2) where v (k,), its corners' heights over the cut, is
/// 0 or more (Sutherland-Hodgman).
#[pyfunction]
pub fn bnge_clip_half<'py>(py: Python<'py>, poly: PyReadonlyArray2<'py, f64>, v: PyReadonlyArray1<'py, f64>)
                           -> PyResult<Bound<'py, PyArray2<f64>>> {
    let (p, v) = (poly.as_array(), v.as_array());
    let n = p.nrows();
    if p.ncols() != 2 || v.len() != n {
        return Err(pyo3::exceptions::PyValueError::new_err("bnge_clip_half: poly (k, 2), v (k,)"));
    }
    let mut out = Vec::with_capacity(2 * n + 8);
    for i in 0..n {
        let j = (i + 1) % n;
        let (va, vb) = (v[i], v[j]);
        if va >= 0.0 {
            out.extend([p[[i, 0]], p[[i, 1]]]);
        }
        if (va >= 0.0) != (vb >= 0.0) {
            let t = va / (va - vb);
            out.extend([p[[i, 0]] + (p[[j, 0]] - p[[i, 0]]) * t, p[[i, 1]] + (p[[j, 1]] - p[[i, 1]]) * t]);
        }
    }
    let k = out.len() / 2;
    out.into_pyarray(py).reshape([k, 2])
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(bnge_curve_try, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_seg_dist, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_point_line, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_crossings, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_over_tunnels, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_deck_beside, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_arc, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_simplify, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_rdp, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_nearest_seg, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_interp_rows, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_centroid, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_path_len, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_line_boxes, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_ends_joined, m)?)?;
    m.add_function(wrap_pyfunction!(bnge_clip_half, m)?)?;
    Ok(())
}
