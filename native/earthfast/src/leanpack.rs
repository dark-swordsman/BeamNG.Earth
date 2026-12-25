//! BNGE_LEAN_SETS (fork experiment, off by default): a merged plan set (planset::plan_merge's PlanPack) held small, and
//! the points graded from it.
//!
//! PlanPack holds ~190 bytes a segment, 2 to 16 MB a set over downtown Chicago: each segment's two ends (its second end is the
//! next one's first), its plan's own values again and again (width, road, rank), and two columns (a cutting's wall, the
//! distance to an abutment) that are empty in 95-99 % of the rows. Here each vertex is held once, what is the same all
//! along a plan once a plan, and the empty rows not at all: the same values, bit for bit (`expand` gives PlanPack's own
//! arrays back). A call grades from the few segments near its points, made whole for it, so it looks at a set's
//! plans' boxes, not at each of its tens of thousands of segments.
use crate::gradebins::{self, Prm, Segs};
use crate::planset::PackOut;

use numpy::ndarray::{Array1, Array2};
use numpy::{IntoPyArray, PyArray1, PyArray2, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

/// A value compared by its bits (a NaN is itself).
trait Bits: Copy {
    fn same(&self, o: &Self) -> bool;
}
impl Bits for f64 {
    fn same(&self, o: &f64) -> bool {
        self.to_bits() == o.to_bits()
    }
}
impl Bits for i64 {
    fn same(&self, o: &i64) -> bool {
        self == o
    }
}
impl Bits for u8 {
    fn same(&self, o: &u8) -> bool {
        self == o
    }
}

/// One column over the plans' items (segments or vertices): a plan's one value where all its items have the same, else
/// each item's.
struct Col<T> {
    at: Vec<u32>, // per plan: where its values start, times 2, plus 1 where there is only one
    vals: Vec<T>,
}

impl<T: Bits> Col<T> {
    fn new(n: usize, len: impl Fn(usize) -> usize, get: impl Fn(usize, usize) -> T) -> Col<T> {
        let mut c = Col { at: Vec::with_capacity(n), vals: Vec::new() };
        for p in 0..n {
            let m = len(p);
            let start = (c.vals.len() as u32) * 2;
            if m == 0 {
                c.at.push(start);
                continue;
            }
            let v0 = get(p, 0);
            if (1..m).all(|q| get(p, q).same(&v0)) {
                c.at.push(start + 1);
                c.vals.push(v0);
            } else {
                c.at.push(start);
                c.vals.extend((0..m).map(|q| get(p, q)));
            }
        }
        c.vals.shrink_to_fit();
        c
    }
    #[inline(always)]
    fn get(&self, p: usize, q: usize) -> T {
        let a = self.at[p];
        self.vals[(a >> 1) as usize + if a & 1 == 1 { 0 } else { q }]
    }
    fn bytes(&self) -> usize {
        self.at.capacity() * 4 + self.vals.capacity() * std::mem::size_of::<T>()
    }
}

/// The rows of a (segments, K) column that are not all np.nan.
struct Rows<const K: usize> {
    seg: Vec<u32>,
    vals: Vec<[f64; K]>,
}

impl<const K: usize> Rows<K> {
    fn new(v: &[f64]) -> Rows<K> {
        let mut r = Rows { seg: Vec::new(), vals: Vec::new() };
        for (i, row) in v.chunks_exact(K).enumerate() {
            if row.iter().any(|x| !x.same(&f64::NAN)) {
                r.seg.push(i as u32);
                r.vals.push(std::array::from_fn(|c| row[c]));
            }
        }
        r.seg.shrink_to_fit();
        r.vals.shrink_to_fit();
        r
    }
    /// The first kept row at or after segment i.
    fn from(&self, i: usize) -> usize {
        self.seg.partition_point(|&s| (s as usize) < i)
    }
    /// Segment i's row; k: a place at or before its row, moved on (the segments asked in order).
    fn next(&self, k: &mut usize, i: usize) -> [f64; K] {
        while *k < self.seg.len() && (self.seg[*k] as usize) < i {
            *k += 1;
        }
        if *k < self.seg.len() && self.seg[*k] as usize == i { self.vals[*k] } else { [f64::NAN; K] }
    }
    fn bytes(&self) -> usize {
        self.seg.capacity() * 4 + self.vals.capacity() * 8 * K
    }
}

/// Segments with every value of theirs, as PlanPack's arrays (some of a set's, in its order).
#[derive(Default)]
struct Some_ {
    a: Vec<f64>, b: Vec<f64>, za: Vec<f64>, zb: Vec<f64>, ba: Vec<f64>, bb: Vec<f64>, h: Vec<f64>, rh: Vec<f64>,
    rid: Vec<i64>, rk: Vec<i64>, ab: Vec<u8>, abd: Vec<f64>, cut: Vec<f64>, st: Vec<u8>, lk: Vec<u8>, wd: Vec<f64>,
}

#[pyclass(frozen, module = "earthfast")]
pub struct BngeLeanPack {
    s0: Vec<u32>,          // (plans + 1,): each plan's first segment
    bx: Vec<[f64; 4]>,     // each plan's box
    xyz: Vec<[f64; 3]>,    // the plans' vertices one after another: plan p's from s0[p] + p
    bank: Col<f64>,        // by vertex
    h: Col<f64>, rh: Col<f64>, rid: Col<i64>, rk: Col<i64>, ab: Col<u8>, st: Col<u8>, lk: Col<u8>, // by segment
    wd: Option<Col<f64>>,
    cut: Rows<6>,
    abd: Rows<2>,
    cuts: Vec<bool>,       // has the plan a cutting (a finite value in its cut rows)
    #[pyo3(get)]
    nbytes: usize,
    #[pyo3(get)]
    max_h: f64,            // np.max(h, initial=0)
}

impl BngeLeanPack {
    /// planset::pack_core's arrays held small; None: no plan of 2 or more vertices.
    pub fn new(p: PackOut) -> Option<BngeLeanPack> {
        let (n, a, b, za, zb, ba, bb, h, rh, rid, rk, ab, abd, cut, st, lk, boxv, _of, s0, _nb, wd) = p?;
        let at = |p: usize| s0[p] as usize;
        let segs = |p: usize| at(p + 1) - at(p);
        let mut xyz = Vec::with_capacity(za.len() + n);
        for p in 0..n {
            for i in at(p)..at(p + 1) {
                xyz.push([a[2 * i], a[2 * i + 1], za[i]]);
            }
            if segs(p) > 0 {
                let i = at(p + 1) - 1;
                xyz.push([b[2 * i], b[2 * i + 1], zb[i]]);
            }
        }
        let bank = Col::new(n, |p| if segs(p) > 0 { segs(p) + 1 } else { 0 },
                            |p, q| if q < segs(p) { ba[at(p) + q] } else { bb[at(p) + q - 1] });
        let cut = Rows::<6>::new(&cut);
        let mut cuts = vec![false; n];
        for (k, row) in cut.vals.iter().enumerate() {
            if row.iter().any(|v| v.is_finite()) {
                cuts[s0.partition_point(|&s| s <= cut.seg[k] as i64) - 1] = true;
            }
        }
        // (np.max: a NaN wins)
        let max_h = h.iter().fold(0.0f64, |m, &v| if m.is_nan() || v.is_nan() { f64::NAN } else { m.max(v) });
        let mut out = BngeLeanPack {
            bx: boxv.chunks_exact(4).map(|c| [c[0], c[1], c[2], c[3]]).collect(),
            bank,
            h: Col::new(n, segs, |p, q| h[at(p) + q]),
            rh: Col::new(n, segs, |p, q| rh[at(p) + q]),
            rid: Col::new(n, segs, |p, q| rid[at(p) + q]),
            rk: Col::new(n, segs, |p, q| rk[at(p) + q]),
            ab: Col::new(n, segs, |p, q| ab[at(p) + q]),
            st: Col::new(n, segs, |p, q| st[at(p) + q]),
            lk: Col::new(n, segs, |p, q| lk[at(p) + q]),
            wd: wd.map(|w| Col::new(n, segs, |p, q| w[at(p) + q])),
            cut,
            abd: Rows::<2>::new(&abd),
            cuts,
            s0: s0.iter().map(|&v| v as u32).collect(),
            xyz,
            nbytes: 0,
            max_h,
        };
        out.nbytes = std::mem::size_of::<BngeLeanPack>() + out.s0.capacity() * 4 + out.bx.capacity() * 32
            + out.xyz.capacity() * 24 + out.bank.bytes() + out.h.bytes() + out.rh.bytes() + out.rid.bytes()
            + out.rk.bytes() + out.ab.bytes() + out.st.bytes() + out.lk.bytes()
            + out.wd.as_ref().map_or(0, |w| w.bytes()) + out.cut.bytes() + out.abd.bytes() + out.cuts.capacity();
        Some(out)
    }

    fn n(&self) -> usize {
        self.bx.len()
    }

    /// PlanPack.seg_keep's plans: those whose boxes meet (x0, y0, x1, y1) (a NaN: no test holds, kept).
    fn plans_in(&self, q: (f64, f64, f64, f64)) -> impl Iterator<Item = usize> + '_ {
        (0..self.n()).filter(move |&p| {
            let b = &self.bx[p];
            !(b[2] < q.0 || b[0] > q.2 || b[3] < q.1 || b[1] > q.3)
        })
    }

    /// The first vertex of plan p.
    #[inline(always)]
    fn v0(&self, p: usize) -> usize {
        // (every plan has 2 vertices or more: planset leaves the others out)
        self.s0[p] as usize + p
    }

    /// The segments of plan p that `near` takes (its ends and half width), put after those in `o`.
    fn add(&self, p: usize, o: &mut Some_, near: impl Fn(&[f64; 3], &[f64; 3], f64) -> bool) {
        let (i0, m) = (self.s0[p] as usize, (self.s0[p + 1] - self.s0[p]) as usize);
        let v = self.v0(p);
        let (mut kc, mut kd) = (usize::MAX, usize::MAX);
        for q in 0..m {
            let (a, b, h) = (&self.xyz[v + q], &self.xyz[v + q + 1], self.h.get(p, q));
            if !near(a, b, h) {
                continue;
            }
            if kc == usize::MAX {
                kc = self.cut.from(i0);
                kd = self.abd.from(i0);
            }
            o.a.extend_from_slice(&a[..2]);
            o.b.extend_from_slice(&b[..2]);
            o.za.push(a[2]);
            o.zb.push(b[2]);
            o.ba.push(self.bank.get(p, q));
            o.bb.push(self.bank.get(p, q + 1));
            o.h.push(h);
            o.rh.push(self.rh.get(p, q));
            o.rid.push(self.rid.get(p, q));
            o.rk.push(self.rk.get(p, q));
            o.ab.push(self.ab.get(p, q));
            o.st.push(self.st.get(p, q));
            o.lk.push(self.lk.get(p, q));
            o.cut.extend_from_slice(&self.cut.next(&mut kc, i0 + q));
            o.abd.extend_from_slice(&self.abd.next(&mut kd, i0 + q));
            if let Some(w) = &self.wd {
                o.wd.push(w.get(p, q));
            }
        }
    }
}

/// np.min / np.max of the points: a NaN wins.
fn np_bounds(x: &[f64]) -> (f64, f64) {
    let (mut lo, mut hi) = (f64::INFINITY, f64::NEG_INFINITY);
    for &v in x {
        if v.is_nan() {
            return (f64::NAN, f64::NAN);
        }
        lo = lo.min(v);
        hi = hi.max(v);
    }
    (lo, hi)
}

#[pymethods]
impl BngeLeanPack {
    /// The plans held.
    #[getter(n)]
    fn n_py(&self) -> usize {
        self.n()
    }

    /// grade_points_binned of the set at the points (px, py) over their heights base, its plans chosen by their boxes
    /// meeting the points' (PlanPack.seg_keep); prm: its scalars extrap .. abut_under in its order (sep as 0 / 1).
    fn grade<'py>(&self, py: Python<'py>, px: PyReadonlyArray1<'py, f64>, pyy: PyReadonlyArray1<'py, f64>,
                  base: PyReadonlyArray1<'py, f64>, prm: [f64; 23], bin_m: f64) -> PyResult<Bound<'py, PyArray1<f64>>> {
        let (px, pyy, base) = (px.as_slice()?, pyy.as_slice()?, base.as_slice()?);
        if px.len() != pyy.len() || px.len() != base.len() {
            return Err(PyValueError::new_err("BngeLeanPack.grade: the points' arrays disagree"));
        }
        let v = prm;
        let p = Prm { extrap: v[0], lift: v[1], slope_run: v[2], t_min: v[3], t_max: v[4], steep_run: v[5], steep_t_min: v[6],
                      blend_r: v[7], bucket: v[8], wall_cut: v[9], wall_t: v[10], wall_flat: v[11], wall_ahead: v[12],
                      sep: v[13] != 0.0, sep_from: v[14], sep_full: v[15], core_fade: v[16], side_fade: v[17],
                      sharp_step: v[18], yield_ramp: v[19], rank_fade: v[20], rank_height_fade: v[21], abut_under: v[22] };
        let out = py.detach(|| {
            let ((x0, x1), (y0, y1)) = (np_bounds(px), np_bounds(pyy));
            // (a segment whose box, grown by no less than either pass's reach, does not meet the points': no visit in
            // either (gradebins' own rule). A NaN among the points: every segment)
            let grow = p.t_max.max(p.rank_fade).max(0.0);
            let (mut o, mut sharp, mut any) = (Some_::default(), false, false);
            for q in self.plans_in((x0, y0, x1, y1)) {
                any = true;
                sharp |= self.cuts[q];
                self.add(q, &mut o, |a, b, h| {
                    let r = h + grow;
                    !(a[0].max(b[0]) + r < x0 || a[0].min(b[0]) - r > x1 || a[1].max(b[1]) + r < y0
                        || a[1].min(b[1]) - r > y1)
                });
            }
            if !any {
                return base.to_vec(); // (PlanPack.seg_keep: None, the heights as they came)
            }
            let m = o.za.len();
            let two = |v: Vec<f64>, k: usize| Array2::from_shape_vec((m, k), v).unwrap();
            let (a, b, cut, abd) = (two(o.a, 2), two(o.b, 2), two(o.cut, 6), two(o.abd, 2));
            let one = |v: Vec<f64>| Array1::from_vec(v);
            let (za, zb, ba, bb, h, rh, wd) = (one(o.za), one(o.zb), one(o.ba), one(o.bb), one(o.h), one(o.rh), one(o.wd));
            let (rid, rk) = (Array1::from_vec(o.rid), Array1::from_vec(o.rk));
            let (ab, st, lk) = (Array1::from_vec(o.ab), Array1::from_vec(o.st), Array1::from_vec(o.lk));
            let s = Segs { a: a.view(), b: b.view(), za: za.view(), zb: zb.view(),
                           width_delta: self.wd.as_ref().map(|_| wd.view()), h: h.view(), rh: rh.view(), rid: rid.view(),
                           rk: rk.view(), abut: ab.view(), cut: cut.view(), ba: ba.view(), bb: bb.view(), steep: st.view(),
                           link: lk.view(), abut_d: abd.view(), sharp };
            gradebins::binned(px.into(), pyy.into(), base.into(), &s, &p, None, bin_m)
        });
        Ok(out.into_pyarray(py))
    }

    /// PlanPack.near: (a, b, za, zb, h, rh, rid, rk, ab, cut, ba, bb, st, lk, abd, width_delta or None) of the plans
    /// whose boxes meet (x0, y0, x1, y1), or None.
    #[allow(clippy::type_complexity)]
    fn near<'py>(&self, py: Python<'py>, x0: f64, y0: f64, x1: f64, y1: f64) -> PyResult<Option<Vec<Py<PyAny>>>> {
        let (mut o, mut any) = (Some_::default(), false);
        for q in self.plans_in((x0, y0, x1, y1)) {
            any = true;
            self.add(q, &mut o, |_, _, _| true);
        }
        if !any {
            return Ok(None);
        }
        let m = o.za.len();
        let two = |v: Vec<f64>, k: usize| -> Py<PyAny> {
            let a: Bound<'py, PyArray2<f64>> = Array2::from_shape_vec((m, k), v).unwrap().into_pyarray(py);
            a.into_any().unbind()
        };
        let one = |v: Vec<f64>| v.into_pyarray(py).into_any().unbind();
        let int = |v: Vec<i64>| v.into_pyarray(py).into_any().unbind();
        let byte = |v: Vec<u8>| v.into_pyarray(py).into_any().unbind();
        let wd = if self.wd.is_some() { one(o.wd) } else { py.None() };
        Ok(Some(vec![two(o.a, 2), two(o.b, 2), one(o.za), one(o.zb), one(o.h), one(o.rh), int(o.rid), int(o.rk), byte(o.ab),
                     two(o.cut, 6), one(o.ba), one(o.bb), byte(o.st), byte(o.lk), two(o.abd, 2), wd]))
    }
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<BngeLeanPack>()
}
