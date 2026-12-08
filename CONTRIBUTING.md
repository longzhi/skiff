# Contributing to Skiff

Skiff is at the design stage. There is no engine to patch yet, so the most
valuable contributions are evidence and objections.

## Ways to contribute now

### Share measurements

Run the scan on your machine and open an issue with the output:

```
python3 tools/skiff_scan.py ~/code
```

The script is read-only. Its output contains directory paths and package names.
Before posting, remove anything you do not want public: the "Largest target
directories" list and the names of private packages. The aggregate numbers in
sections 1 to 4 are what matters.

### Break the design

If you think part of [docs/design.md](docs/design.md) is wrong, the strongest
form of the argument is a small program that shows it. The first review changed
the design in eight places this way. Turn the program into an acceptance case
(see [acceptance/README.md](acceptance/README.md)) or describe it in an issue
with the exact commands and the toolchain version.

### Review

Read the design and say what is unclear, unconvincing or missing. Questions the
design itself lists as open are at the end of the "Limits, risks and open
questions" section.

## Ground rules for changes

- State what was measured and what was not. A number in this repository is
  either a measurement with its method and scope, or it is labelled a target.
- The official toolchain is the reference for correct behaviour. Where Skiff and
  rustc disagree, Skiff is wrong until shown otherwise.
- Keep documents in plain English and say each thing once.

## Code

```
cargo fmt --all
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
python3 acceptance/run.py --mode clean
python3 acceptance/run.py --mode cached
```

All five must pass. Scripts under `tools/` and `acceptance/` use only the Python
standard library and support Python 3.8 or later.

## Licensing of contributions

Skiff is dual licensed under MIT and Apache-2.0. Unless you explicitly state
otherwise, any contribution you intentionally submit for inclusion is licensed
under both, without additional terms or conditions.

## Conduct

This project follows the [Rust Code of Conduct](https://www.rust-lang.org/policies/code-of-conduct).
See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
