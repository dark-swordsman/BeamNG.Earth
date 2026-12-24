//! Greyscale PNGs encoded quickly (fork experiment BNGE_FAST_PNG, server/fast.py png_bytes): the png crate's fdeflate
//! path in place of Pillow's zlib level 1. The pixels a reader gets are the same; the file's bytes are not.

use numpy::PyReadonlyArray2;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;

fn encode(w: usize, h: usize, depth: png::BitDepth, filter: png::FilterType, data: &[u8]) -> Result<Vec<u8>, String> {
    let (w, h) = (u32::try_from(w).map_err(|e| e.to_string())?, u32::try_from(h).map_err(|e| e.to_string())?);
    let mut out = Vec::with_capacity(data.len() / 2 + 1024);
    let mut enc = png::Encoder::new(&mut out, w, h);
    enc.set_color(png::ColorType::Grayscale);
    enc.set_depth(depth);
    enc.set_compression(png::Compression::Fast);
    enc.set_filter(filter);
    enc.set_adaptive_filter(png::AdaptiveFilterType::NonAdaptive);
    let mut wr = enc.write_header().map_err(|e| e.to_string())?;
    wr.write_image_data(data).map_err(|e| e.to_string())?;
    wr.finish().map_err(|e| e.to_string())?;
    Ok(out)
}

/// A heightmap (h, w) u16 as a 16-bit greyscale PNG, row 0 first.
#[pyfunction]
pub fn png_grey16<'py>(py: Python<'py>, a: PyReadonlyArray2<'py, u16>) -> PyResult<Bound<'py, PyBytes>> {
    let a = a.as_array();
    let (h, w) = a.dim();
    let out = py.detach(|| {
        let mut data = Vec::with_capacity(h * w * 2);
        for row in a.rows() {
            for v in row {
                data.extend_from_slice(&v.to_be_bytes());
            }
        }
        encode(w, h, png::BitDepth::Sixteen, png::FilterType::Paeth, &data)
    }).map_err(PyValueError::new_err)?;
    Ok(PyBytes::new(py, &out))
}

/// The samples of idx (h, w) that are `value` as a 0 / 255 greyscale PNG, row 0 first.
#[pyfunction]
pub fn png_mask<'py>(py: Python<'py>, idx: PyReadonlyArray2<'py, u8>, value: u8) -> PyResult<Bound<'py, PyBytes>> {
    let a = idx.as_array();
    let (h, w) = a.dim();
    let out = py.detach(|| {
        let data: Vec<u8> = a.iter().map(|&v| if v == value { 255 } else { 0 }).collect();
        encode(w, h, png::BitDepth::Eight, png::FilterType::Up, &data)
    }).map_err(PyValueError::new_err)?;
    Ok(PyBytes::new(py, &out))
}
