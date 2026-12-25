//! Which roads end at a point (server/roads.py's _end_index and _end_nodes, fork experiment BNGE_ROAD_ENDS): a layer's line
//! ends as four numbers a row and one sorted list, where the Python kept dicts of tuples (~100 times the bytes).

use numpy::{PyReadonlyArray1, PyReadonlyArray2, PyUntypedArrayMethods};
use pyo3::exceptions::{PyIndexError, PyValueError};
use pyo3::prelude::*;

type Key = (i32, i32);

/// A coordinate in 1e-6 degrees: numpy's rint(v * 1e6), or (exact) the number Python's round(v, 6) stands for, which rounds
/// the decimal value of v itself and so parts from it within a float's error of a half.
fn micro(v: f64, exact: bool) -> Option<i32> {
    let m = v * 1e6;
    if !(m.abs() < 2e9) {
        return None;
    }
    if exact && ((m - m.floor()) - 0.5).abs() < 1e-3 {
        let s = format!("{v:.6}"); // (the exact decimal value, ties to even: as Python's)
        return s.replace('.', "").parse().ok();
    }
    Some(m.round_ties_even() as i32)
}

#[pyclass(module = "earthfast", frozen)]
pub struct RoadEnds {
    keys: Vec<Option<(Key, Key)>>,
    order: Vec<u32>, // (row * 2 + end), by key, then as they come
}

impl RoadEnds {
    fn key(&self, c: u32) -> Key {
        let (a, b) = self.keys[c as usize / 2].unwrap();
        if c % 2 == 0 { a } else { b }
    }
}

#[pymethods]
impl RoadEnds {
    /// starts, stops: each row's first and past-the-last coordinate in lonlat; a row of under 2 has no ends.
    #[new]
    fn new(starts: PyReadonlyArray1<'_, i64>, stops: PyReadonlyArray1<'_, i64>, lonlat: PyReadonlyArray2<'_, f64>,
           exact: bool) -> PyResult<Self> {
        let (a, b, ll) = (starts.as_slice()?, stops.as_slice()?, lonlat.as_slice()?);
        let bad = || PyValueError::new_err("road ends: a line or coordinate out of range");
        if a.len() != b.len() || lonlat.shape()[1] != 2 || a.len() >= 1 << 31 {
            return Err(bad());
        }
        let at = |i: i64| -> PyResult<Key> {
            let i = usize::try_from(i).map_err(|_| bad())?;
            let p = ll.get(2 * i..2 * i + 2).ok_or_else(bad)?;
            Ok((micro(p[0], exact).ok_or_else(bad)?, micro(p[1], exact).ok_or_else(bad)?))
        };
        let mut keys = Vec::with_capacity(a.len());
        for (&s, &e) in a.iter().zip(b) {
            keys.push(if e - s >= 2 { Some((at(s)?, at(e - 1)?)) } else { None });
        }
        let mut me = RoadEnds { keys, order: Vec::new() };
        let mut order: Vec<u32> = (0..me.keys.len() as u32).filter(|&i| me.keys[i as usize].is_some())
            .flat_map(|i| [2 * i, 2 * i + 1]).collect();
        order.sort_by_key(|&c| me.key(c)); // (stable)
        order.shrink_to_fit();
        me.order = order;
        Ok(me)
    }

    fn __len__(&self) -> usize {
        self.keys.len()
    }

    fn __sizeof__(&self) -> usize {
        64 + self.keys.capacity() * std::mem::size_of::<Option<(Key, Key)>>() + self.order.capacity() * 4
    }

    /// (start key, end key) of row i, or None.
    fn __getitem__(&self, i: isize) -> PyResult<Option<(Key, Key)>> {
        let j = if i < 0 { i + self.keys.len() as isize } else { i };
        usize::try_from(j).ok().and_then(|j| self.keys.get(j)).copied().ok_or_else(|| PyIndexError::new_err("list index out of range"))
    }

    /// [(row, end 0 / 1)] with an end at key, rows ascending; default for none.
    #[pyo3(signature = (key, default=None))]
    fn get<'py>(&self, py: Python<'py>, key: Key, default: Option<Bound<'py, PyAny>>) -> PyResult<Option<Bound<'py, PyAny>>> {
        let lo = self.order.partition_point(|&c| self.key(c) < key);
        let hits: Vec<(u32, u32)> = self.order[lo..].iter().take_while(|&&c| self.key(c) == key).map(|&c| (c / 2, c % 2)).collect();
        if hits.is_empty() { Ok(default) } else { Ok(Some(hits.into_pyobject(py)?.into_any())) }
    }
}
