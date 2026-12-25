//! The lane parts column of a road layer (railtags.LANE_PARTS) as arrays (laneparts.py, BNGE_LANE_ARRAYS): each part's
//! two fractions, its way's number and a small number for its tags, each different tag set once. As Python objects a
//! part is a tuple, two floats, a text and mostly a dict of its own that is empty: ~250 bytes for what 26 say.

use numpy::{IntoPyArray, PyArray1, PyArrayMethods, PyReadonlyArray1, PyUntypedArrayMethods};
use pyo3::exceptions::{PyIndexError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyFloat, PyList, PyString, PyTuple};
use std::collections::HashMap;

use crate::textrows::Owned;

const NO_WAY: i64 = -1;

/// A way's number where str(number) is the text again.
fn way_number(s: &str) -> Option<i64> {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > 18 || !b.iter().all(u8::is_ascii_digit) || (b[0] == b'0' && b.len() > 1) {
        return None;
    }
    s.parse().ok()
}

type Packed<'py> = (Bound<'py, PyArray1<i32>>, Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<i64>>,
                    Bound<'py, PyArray1<u16>>, Vec<Bound<'py, PyDict>>);

/// (row (n + 1): the parts of row i are row[i] .. row[i + 1], a None row's number stored as !row (negative); start, end,
/// way (-1: None), tags' number, the different tag sets) of the column's rows: None or a list of (float, float, str of a
/// number or None, dict of str to str). None where a row is anything else: the column stays as it is.
#[pyfunction]
pub fn lane_rows_pack<'py>(py: Python<'py>, rows: Vec<Bound<'py, PyAny>>) -> PyResult<Option<Packed<'py>>> {
    let (mut off, mut a, mut b, mut way, mut tag) =
        (Vec::with_capacity(rows.len() + 1), Vec::<f64>::new(), Vec::<f64>::new(), Vec::<i64>::new(), Vec::<u16>::new());
    let mut sets: Vec<Bound<'py, PyDict>> = Vec::new();
    let mut at: HashMap<Vec<(String, String)>, u16> = HashMap::new();
    let mut seen: HashMap<usize, u16> = HashMap::new(); // (the shard's own tag sets come as the same objects)
    for r in &rows {
        let here = a.len() as i32;
        if r.is_none() {
            off.push(!here);
            continue;
        }
        off.push(here);
        let Ok(l) = r.cast_exact::<PyList>() else { return Ok(None) };
        for p in l.iter() {
            let Ok(t) = p.cast_exact::<PyTuple>() else { return Ok(None) };
            if t.len() != 4 {
                return Ok(None);
            }
            let (x, y, w, d) = (t.get_item(0)?, t.get_item(1)?, t.get_item(2)?, t.get_item(3)?);
            let (Ok(x), Ok(y), Ok(d)) = (x.cast_exact::<PyFloat>(), y.cast_exact::<PyFloat>(), d.cast_exact::<PyDict>())
                else { return Ok(None) };
            let w = if w.is_none() {
                NO_WAY
            } else {
                let Ok(s) = w.cast_exact::<PyString>() else { return Ok(None) };
                let Some(v) = s.to_str().ok().and_then(way_number) else { return Ok(None) };
                v
            };
            let id = d.as_ptr() as usize;
            let c = if let Some(&c) = seen.get(&id) {
                c
            } else {
                let mut key = Vec::with_capacity(d.len());
                for (k, v) in d.iter() {
                    let (Ok(k), Ok(v)) = (k.cast_exact::<PyString>(), v.cast_exact::<PyString>()) else { return Ok(None) };
                    let (Ok(k), Ok(v)) = (k.to_str(), v.to_str()) else { return Ok(None) };
                    key.push((k.to_owned(), v.to_owned())); // (in the dict's own order: it comes back so)
                }
                let next = at.len();
                let c = match at.get(&key) {
                    Some(&c) => c,
                    None => {
                        let Ok(c) = u16::try_from(next) else { return Ok(None) };
                        at.insert(key, c);
                        sets.push(d.clone());
                        c
                    }
                };
                seen.insert(id, c);
                c
            };
            a.push(x.value());
            b.push(y.value());
            way.push(w);
            tag.push(c);
        }
    }
    if a.len() >= i32::MAX as usize {
        return Ok(None);
    }
    off.push(a.len() as i32);
    for v in [&mut a, &mut b] {
        v.shrink_to_fit();
    }
    way.shrink_to_fit();
    tag.shrink_to_fit();
    Ok(Some((off.into_pyarray(py), a.into_pyarray(py), b.into_pyarray(py), way.into_pyarray(py), tag.into_pyarray(py), sets)))
}

/// The rows, checked once and read only by contract, as textrows::TextRows.
#[pyclass(module = "earthfast", subclass, frozen)]
pub struct LaneRows {
    off: Py<PyArray1<i32>>,
    a: Py<PyArray1<f64>>,
    b: Py<PyArray1<f64>>,
    way: Py<PyArray1<i64>>,
    tag: Py<PyArray1<u16>>,
    sets: Vec<Py<PyDict>>,
    n: usize,
}

fn damaged() -> PyErr {
    PyValueError::new_err("damaged lane parts column")
}

fn from(v: i32) -> usize {
    (if v < 0 { !v } else { v }) as usize
}

impl LaneRows {
    fn row<'py>(&self, py: Python<'py>, i: usize) -> PyResult<Bound<'py, PyAny>> {
        let off = self.off.bind(py);
        let (x, y) = (off.get_owned(i).ok_or_else(damaged)?, off.get_owned(i + 1).ok_or_else(damaged)?);
        if x < 0 {
            return Ok(py.None().into_bound(py));
        }
        let (a, b, way, tag) = (self.a.bind(py), self.b.bind(py), self.way.bind(py), self.tag.bind(py));
        let out = PyList::empty(py);
        for k in from(x)..from(y) {
            let w = way.get_owned(k).ok_or_else(damaged)?;
            let w = if w < 0 { py.None().into_bound(py) } else { PyString::new(py, &w.to_string()).into_any() };
            let d = self.sets.get(tag.get_owned(k).ok_or_else(damaged)? as usize).ok_or_else(damaged)?;
            out.append((a.get_owned(k).ok_or_else(damaged)?, b.get_owned(k).ok_or_else(damaged)?, w, d.bind(py)))?;
        }
        Ok(out.into_any())
    }
}

#[pymethods]
impl LaneRows {
    #[new]
    fn new(off: PyReadonlyArray1<'_, i32>, a: PyReadonlyArray1<'_, f64>, b: PyReadonlyArray1<'_, f64>, way: PyReadonlyArray1<'_, i64>,
           tag: PyReadonlyArray1<'_, u16>, sets: Vec<Bound<'_, PyDict>>) -> PyResult<Self> {
        let o = off.as_slice()?;
        let m = a.len();
        if o.is_empty() || from(o[0]) != 0 || o[o.len() - 1] < 0 || from(o[o.len() - 1]) != m || b.len() != m || way.len() != m
            || tag.len() != m || o.windows(2).any(|p| from(p[0]) > from(p[1]) || (p[0] < 0 && from(p[0]) != from(p[1])))
            || tag.as_slice()?.iter().any(|&c| c as usize >= sets.len()) {
            return Err(damaged());
        }
        let n = o.len() - 1;
        Ok(LaneRows { off: off.as_array_ptr_owned(), a: a.as_array_ptr_owned(), b: b.as_array_ptr_owned(), way: way.as_array_ptr_owned(),
                      tag: tag.as_array_ptr_owned(), sets: sets.into_iter().map(Bound::unbind).collect(), n })
    }

    fn __len__(&self) -> usize {
        self.n
    }

    /// Row k (an int), a list of its own; anything else: the class's own _take(k).
    fn __getitem__<'py>(slf: &Bound<'py, Self>, k: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        let at = if k.is_instance_of::<pyo3::types::PyBool>() { None } else { k.extract::<i64>().ok() };
        let Some(i) = at else { return slf.call_method1("_take", (k,)) };
        let me = slf.get();
        let j = if i < 0 { i + me.n as i64 } else { i };
        if j < 0 || j >= me.n as i64 {
            return Err(PyIndexError::new_err(format!("index {i} is out of bounds for axis 0 with size {}", me.n)));
        }
        me.row(slf.py(), j as usize)
    }

    fn tolist<'py>(&self, py: Python<'py>) -> PyResult<Vec<Bound<'py, PyAny>>> {
        (0..self.n).map(|i| self.row(py, i)).collect()
    }
}
