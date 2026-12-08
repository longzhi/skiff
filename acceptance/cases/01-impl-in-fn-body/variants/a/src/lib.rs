//! Case 01, variant A: legal. `S` implements only `A`, so `S.tag()` is unambiguous.

pub struct S;

pub trait A {
    fn tag(&self) -> &'static str {
        "A"
    }
}

pub trait B {
    fn tag(&self) -> &'static str {
        "B"
    }
}

impl A for S {}

pub fn user() -> &'static str {
    S.tag()
}

/// Never called. Variant B adds an impl to this body and changes nothing else.
#[allow(dead_code)]
fn never_called() {}
