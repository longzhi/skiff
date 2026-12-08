//! Case 01, variant B: rejected with E0034. The only change from variant A is the
//! impl inside `never_called`, a function nothing calls.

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

/// Never called. The impl below is still global.
#[allow(dead_code)]
fn never_called() {
    impl B for S {}
}
