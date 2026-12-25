//! Which of the kernels' faster forms are used (fork experiment BNGE_FAST_KERNELS, server/fast.py): each gives the same
//! bytes as the form it stands in for, which stays in place. One word of bits for the process, off (0) until set.

use std::sync::atomic::{AtomicU32, Ordering};

use pyo3::prelude::*;

static BITS: AtomicU32 = AtomicU32::new(0);

/// genground.rs: gen_ground's noise per row, region windows on their own lattice, barriers looked up.
pub const GROUND: u32 = 1;
/// lib.rs / vegmask.rs: the tree cells' road corridors and disc maxima.
pub const TREES: u32 = 2;
/// The photo's other per-texel kernels.
pub const PHOTO: u32 = 4;
/// bldclear.rs: a footprint's samples measured once against the roads that can matter (its own switch,
/// BNGE_QUICK_CLEAR, so past the eight bits BNGE_FAST_KERNELS=1 sets).
pub const CLEAR: u32 = 256;
/// paintpar.rs: the road paint's coverage held only where a road is (its own switch, BNGE_COVER_LEAN).
pub const COVER: u32 = 512;
/// fartex.rs, gradebins.rs: the season's colour ratios two rows at a time, the points' segments as runs of bins (its own
/// switch, BNGE_KERNEL_LEAN).
pub const LEAN: u32 = 1024;

#[inline]
pub fn on(bit: u32) -> bool {
    BITS.load(Ordering::Relaxed) & bit != 0
}

/// Set the faster forms in use (bits: GROUND 1, TREES 2, PHOTO 4, CLEAR 256, COVER 512, LEAN 1024), returning the bits before.
#[pyfunction]
pub fn set_fast_kernels(bits: u32) -> u32 {
    BITS.swap(bits, Ordering::Relaxed)
}

/// (x.floor() as i64, x.floor()) for a finite x of a magnitude under 2^62, without the C library's call (the baseline
/// x86-64 target has no rounding instruction).
#[inline(always)]
pub fn floor_i(x: f64) -> (i64, f64) {
    let t = x as i64;
    let f = t as f64;
    if f > x { (t - 1, f - 1.0) } else { (t, f) }
}

/// v.round().clamp(0.0, 255.0) as u8, without the C library's call: halves away from zero, NaN 0.
#[inline(always)]
pub fn round_u8(v: f32) -> u8 {
    let v = if v > 0.0 { if v < 255.0 { v } else { 255.0 } } else { 0.0 };     // (NaN: 0)
    let t = v as i32;
    (t + (v - t as f32 >= 0.5) as i32) as u8
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn floors_and_rounds_as_std() {
        for x in [-3.0, -2.5, -1e-300, -0.0, 0.0, 0.3, 1.0, 1e9 + 0.5, -1e9 - 0.5, f64::from_bits(1.0f64.to_bits() - 1)] {
            assert_eq!(floor_i(x), (x.floor() as i64, x.floor()));
        }
        let mut v = -3.0f32;
        while v < 260.0 {
            for w in [v, f32::from_bits(v.to_bits() + 1), f32::from_bits(v.to_bits().wrapping_sub(1))] {
                assert_eq!(round_u8(w), w.round().clamp(0.0, 255.0) as u8, "{w}");
            }
            v += 0.125;
        }
        for w in [f32::NAN, f32::INFINITY, f32::NEG_INFINITY, 0.49999997, 254.5, 255.4999] {
            assert_eq!(round_u8(w), w.round().clamp(0.0, 255.0) as u8, "{w}");
        }
    }
}
