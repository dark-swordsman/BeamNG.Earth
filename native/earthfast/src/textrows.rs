//! A text column as its distinct texts in order and a code a row (server/textcodes.py, fork experiment BNGE_TEXT_CODES).
//! The texts are UTF-8 (a lone surrogate as its three bytes, Python's surrogatepass), which sorts as numpy's code points
//! do, so the codes sort and compare as the texts. The arrays may be views of a file mapped by several processes.

use numpy::{IntoPyArray, PyArray1, PyArrayMethods, PyReadonlyArray1, PyReadonlyArray2, PyUntypedArrayMethods};
use pyo3::exceptions::{PyIndexError, PyValueError};
use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyBool, PyBytes, PyList, PyString};
use std::collections::HashMap;

const KEPT: usize = 256; // at most this many texts: kept as np.str_ once one is read

fn put_utf8(c: u32, out: &mut Vec<u8>) {
    match c {
        0..=0x7f => out.push(c as u8),
        0x80..=0x7ff => out.extend([0xc0 | (c >> 6) as u8, 0x80 | (c & 63) as u8]),
        0x800..=0xffff => out.extend([0xe0 | (c >> 12) as u8, 0x80 | (c >> 6 & 63) as u8, 0x80 | (c & 63) as u8]),
        _ => out.extend([0xf0 | (c >> 18) as u8, 0x80 | (c >> 12 & 63) as u8, 0x80 | (c >> 6 & 63) as u8,
                         0x80 | (c & 63) as u8]),
    }
}

/// put_utf8's code points back (other bytes: some code points, never past the end of b).
fn code_points(b: &[u8], out: &mut Vec<u32>) {
    let mut i = 0;
    let at = |i: usize| (b.get(i).copied().unwrap_or(0) & 63) as u32;
    while i < b.len() {
        let c = b[i] as u32;
        let (v, n) = match c {
            0..=0x7f => (c, 1),
            0xc0..=0xdf => ((c & 31) << 6 | at(i + 1), 2),
            0xe0..=0xef => ((c & 15) << 12 | at(i + 1) << 6 | at(i + 2), 3),
            _ => ((c & 7) << 18 | at(i + 1) << 12 | at(i + 2) << 6 | at(i + 3), 4),
        };
        out.push(v);
        i += n;
    }
}

/// (codes (uint8 / uint16 / int32), offsets uint32, text uint8) of a unicode array's UCS-4 rows (n, w), or None where it
/// has none (a code point past Unicode's, 4 GB of text).
#[pyfunction]
pub fn text_codes<'py>(py: Python<'py>, rows: PyReadonlyArray2<'py, u32>)
        -> PyResult<Option<(Bound<'py, PyAny>, Bound<'py, PyArray1<u32>>, Bound<'py, PyArray1<u8>>)>> {
    let (n, w) = (rows.shape()[0], rows.shape()[1]);
    let s = rows.as_slice().map_err(|_| PyValueError::new_err("text_codes: rows must be C-contiguous"))?;
    let made = crate::release(py, s.len(), || {
        let mut at: HashMap<&[u32], u32> = HashMap::new();
        let mut words: Vec<&[u32]> = Vec::new();
        let mut codes: Vec<u32> = Vec::with_capacity(n);
        for i in 0..n {
            let r = &s[i * w..(i + 1) * w];
            if i > 0 && r == &s[(i - 1) * w..i * w] {
                codes.push(codes[i - 1]);
                continue;
            }
            let r = &r[..r.iter().rposition(|&c| c != 0).map_or(0, |k| k + 1)];
            codes.push(*at.entry(r).or_insert_with(|| {
                words.push(r);
                words.len() as u32 - 1
            }));
        }
        let mut order: Vec<u32> = (0..words.len() as u32).collect();
        order.sort_unstable_by_key(|&k| words[k as usize]);
        let mut rank = vec![0u32; words.len()];
        let (mut off, mut text) = (vec![0u32], Vec::new());
        for (r, &k) in order.iter().enumerate() {
            rank[k as usize] = r as u32;
            for &c in words[k as usize] {
                if c > 0x10ffff {
                    return None;
                }
                put_utf8(c, &mut text);
            }
            off.push(u32::try_from(text.len()).ok()?);
        }
        for c in codes.iter_mut() {
            *c = rank[*c as usize];
        }
        text.shrink_to_fit(); // (held as long as the layer: not the room it grew by)
        off.shrink_to_fit();
        Some((codes, off, text, words.len()))
    });
    let Some((codes, off, text, k)) = made else { return Ok(None) };
    let codes = if k <= 256 {
        codes.iter().map(|&c| c as u8).collect::<Vec<_>>().into_pyarray(py).into_any()
    } else if k <= 65536 {
        codes.iter().map(|&c| c as u16).collect::<Vec<_>>().into_pyarray(py).into_any()
    } else {
        codes.iter().map(|&c| c as i32).collect::<Vec<_>>().into_pyarray(py).into_any()
    };
    Ok(Some((codes, off.into_pyarray(py), text.into_pyarray(py))))
}

enum Codes {
    B(Py<PyArray1<u8>>),
    H(Py<PyArray1<u16>>),
    I(Py<PyArray1<i32>>),
}

/// The rows. Its arrays are checked once (contiguous, every code and offset in bounds) and read only by contract
/// (textcodes gives nobody else a writable one); a write past that contract is caught as an index error, never read past
/// the arrays' ends.
#[pyclass(module = "earthfast", subclass, frozen)]
pub struct TextRows {
    codes: Codes,
    off: Py<PyArray1<u32>>,
    text: Py<PyArray1<u8>>,
    n: usize,
    kept: PyOnceLock<Vec<Py<PyAny>>>,
}

static NP_STR: PyOnceLock<Py<PyAny>> = PyOnceLock::new();

fn np_str<'py>(py: Python<'py>, s: Bound<'py, PyString>) -> PyResult<Bound<'py, PyAny>> {
    NP_STR.get_or_try_init(py, || Ok::<_, PyErr>(py.import("numpy")?.getattr("str_")?.unbind()))?.bind(py).call1((s,))
}

fn py_text<'py>(py: Python<'py>, b: &[u8]) -> PyResult<Bound<'py, PyString>> {
    match std::str::from_utf8(b) {
        Ok(s) => Ok(PyString::new(py, s)),
        Err(_) => Ok(PyBytes::new(py, b).call_method1("decode", ("utf-8", "surrogatepass"))?.cast_into::<PyString>()?),
    }
}

fn damaged() -> PyErr {
    PyValueError::new_err("damaged text column")
}

impl TextRows {
    fn code(&self, py: Python<'_>, i: usize) -> PyResult<usize> {
        match &self.codes {
            Codes::B(a) => a.bind(py).get_owned(i).map(|c| c as usize),
            Codes::H(a) => a.bind(py).get_owned(i).map(|c| c as usize),
            Codes::I(a) => a.bind(py).get_owned(i).map(|c| c as usize),
        }.ok_or_else(damaged)
    }

    fn words(&self, py: Python<'_>) -> usize {
        self.off.bind(py).len() - 1
    }

    fn with_word<T>(&self, py: Python<'_>, c: usize, f: impl FnOnce(&[u8]) -> PyResult<T>) -> PyResult<T> {
        let off = self.off.bind(py);
        let (a, b) = (off.get_owned(c).ok_or_else(damaged)?, off.get_owned(c + 1).ok_or_else(damaged)?);
        let text = self.text.bind(py).try_readonly().map_err(|_| damaged())?;
        f(text.as_slice()?.get(a as usize..b as usize).ok_or_else(damaged)?)
    }
}

#[pymethods]
impl TextRows {
    #[new]
    #[pyo3(signature = (codes, off, text, *_more))]
    fn new(codes: Bound<'_, PyAny>, off: PyReadonlyArray1<'_, u32>, text: PyReadonlyArray1<'_, u8>,
           _more: Bound<'_, pyo3::types::PyTuple>) -> PyResult<Self> {
        let o = off.as_slice()?;
        if o.first() != Some(&0) || *o.last().unwrap() as usize != text.as_slice()?.len() || o.windows(2).any(|p| p[0] > p[1]) {
            return Err(damaged());
        }
        let k = o.len() - 1;
        fn check<'py, T: numpy::Element + Copy>(a: &Bound<'py, PyArray1<T>>, ok: impl Fn(T) -> bool)
                -> PyResult<(Py<PyArray1<T>>, usize)> {
            let r = a.try_readonly().map_err(|_| damaged())?;
            if !r.as_slice()?.iter().all(|&c| ok(c)) {
                return Err(damaged());
            }
            Ok((a.clone().unbind(), r.len()))
        }
        let (codes, n) = if let Ok(a) = codes.cast::<PyArray1<u8>>() {
            let (a, n) = check(a, |c| (c as usize) < k)?;
            (Codes::B(a), n)
        } else if let Ok(a) = codes.cast::<PyArray1<u16>>() {
            let (a, n) = check(a, |c| (c as usize) < k)?;
            (Codes::H(a), n)
        } else {
            let (a, n) = check(codes.cast::<PyArray1<i32>>()?, |c| c >= 0 && (c as usize) < k)?;
            (Codes::I(a), n)
        };
        Ok(TextRows { codes, off: off.as_array_ptr_owned(), text: text.as_array_ptr_owned(), n, kept: PyOnceLock::new() })
    }

    fn __len__(&self) -> usize {
        self.n
    }

    /// Row k as np.str_ (an int); anything else: the class's own _take(k), as numpy indexes.
    fn __getitem__<'py>(slf: &Bound<'py, Self>, k: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyAny>> {
        let py = slf.py();
        let at = if k.is_instance_of::<PyBool>() { None } else { k.extract::<i64>().ok() };
        let Some(i) = at else { return slf.call_method1("_take", (k,)) };
        let me = slf.get();
        let j = if i < 0 { i + me.n as i64 } else { i };
        if j < 0 || j >= me.n as i64 {
            return Err(PyIndexError::new_err(format!("index {i} is out of bounds for axis 0 with size {}", me.n)));
        }
        let c = me.code(py, j as usize)?;
        let words = me.words(py);
        if words > KEPT {
            return me.with_word(py, c, |b| np_str(py, py_text(py, b)?));
        }
        let kept = me.kept.get_or_try_init(py, || {
            (0..words).map(|c| me.with_word(py, c, |b| Ok(np_str(py, py_text(py, b)?)?.unbind()))).collect::<PyResult<Vec<_>>>()
        })?;
        Ok(kept.get(c).ok_or_else(damaged)?.bind(py).clone())
    }

    /// The distinct texts, in order.
    fn words_list<'py>(&self, py: Python<'py>) -> PyResult<Vec<Bound<'py, PyString>>> {
        (0..self.words(py)).map(|c| self.with_word(py, c, |b| py_text(py, b))).collect()
    }

    /// Every row as str (the rows of one text the same object).
    fn tolist<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let mut words: Vec<Option<Bound<'py, PyString>>> = vec![None; self.words(py)];
        let mut out = Vec::with_capacity(self.n);
        for i in 0..self.n {
            let c = self.code(py, i)?;
            let w = words.get_mut(c).ok_or_else(damaged)?;
            if w.is_none() {
                *w = Some(self.with_word(py, c, |b| py_text(py, b))?);
            }
            out.push(w.clone().unwrap());
        }
        PyList::new(py, out)
    }

    /// (the code of the text whose UTF-8 is v, or the one it would go before; is it there).
    fn find(&self, py: Python<'_>, v: &[u8]) -> PyResult<(usize, bool)> {
        let (mut lo, mut hi) = (0, self.words(py));
        let n = hi;
        while lo < hi {
            let m = (lo + hi) / 2;
            if self.with_word(py, m, |b| Ok(b < v))? { lo = m + 1 } else { hi = m }
        }
        Ok((lo, lo < n && self.with_word(py, lo, |b| Ok(b == v))?))
    }

    /// The rows (all: None) as UCS-4 code points, width a row, zero-padded, one after another.
    fn ucs4<'py>(&self, py: Python<'py>, width: usize, rows: Option<PyReadonlyArray1<'py, i64>>)
            -> PyResult<Bound<'py, PyArray1<u32>>> {
        let m = match &rows { Some(r) => r.len(), None => self.n };
        let out = PyArray1::<u32>::zeros(py, m * width, false);
        {
            let mut rw = out.try_readwrite().map_err(|_| damaged())?;
            let buf = rw.as_slice_mut()?;
            let mut done: Vec<Option<u32>> = vec![None; self.words(py)]; // the row a text was first written at
            let mut cps: Vec<u32> = Vec::new();
            for j in 0..m {
                let i = match &rows { Some(r) => usize::try_from(r.as_slice()?[j]).map_err(|_| damaged())?, None => j };
                let c = self.code(py, i)?;
                if let Some(at) = *done.get(c).ok_or_else(damaged)? {
                    buf.copy_within(at as usize * width..(at as usize + 1) * width, j * width);
                    continue;
                }
                cps.clear();
                self.with_word(py, c, |b| { code_points(b, &mut cps); Ok(()) })?;
                if cps.len() > width {
                    return Err(damaged());
                }
                buf[j * width..j * width + cps.len()].copy_from_slice(&cps);
                done[c] = Some(j as u32);
            }
        }
        Ok(out)
    }
}

pub trait Owned<T: numpy::Element> {
    fn as_array_ptr_owned(&self) -> Py<PyArray1<T>>;
}

impl<T: numpy::Element> Owned<T> for PyReadonlyArray1<'_, T> {
    fn as_array_ptr_owned(&self) -> Py<PyArray1<T>> {
        let b: &Bound<'_, PyArray1<T>> = self;
        b.clone().unbind()
    }
}
