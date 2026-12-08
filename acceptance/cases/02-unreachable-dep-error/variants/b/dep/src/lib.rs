//! Case 02, variant B: rejected with E0308, although `unused` is private and never called.

pub fn ok() -> u32 {
    1
}

/// Private and never called. Its body no longer type-checks.
#[allow(dead_code)]
fn unused() -> u32 {
    "wrong"
}
