//! Case 02, variant A: legal.

pub fn ok() -> u32 {
    1
}

/// Private and never called.
#[allow(dead_code)]
fn unused() -> u32 {
    0
}
