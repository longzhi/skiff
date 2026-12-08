//! Placeholder entry point for Skiff.
//!
//! Skiff is at the design stage. This binary exists so the workspace layout,
//! the CI pipeline and the command name are in place before the engine is.
//! It builds nothing yet and says so.

use std::process::ExitCode;

const VERSION: &str = env!("CARGO_PKG_VERSION");

const HELP: &str = "\
skiff: a Rust build engine (design stage, nothing is implemented yet)

Usage:
    skiff --version    Print the version
    skiff --help       Print this message

The planned commands mirror cargo (build, run, test, check).
See docs/design.md for the design and docs/review-01.md for its first review.";

/// What the placeholder prints for a given argument list, and its exit code.
fn respond(args: &[String]) -> (String, u8) {
    match args.first().map(String::as_str) {
        None | Some("--help") | Some("-h") | Some("help") => (HELP.to_string(), 0),
        Some("--version") | Some("-V") => (format!("skiff {VERSION}"), 0),
        Some(other) => (
            format!("skiff: `{other}` is not implemented yet. Skiff is at the design stage; see docs/design.md."),
            2,
        ),
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (message, code) = respond(&args);
    if code == 0 {
        println!("{message}");
    } else {
        eprintln!("{message}");
    }
    ExitCode::from(code)
}

#[cfg(test)]
mod tests {
    use super::respond;

    fn args(list: &[&str]) -> Vec<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn no_arguments_prints_help() {
        let (message, code) = respond(&args(&[]));
        assert_eq!(code, 0);
        assert!(message.contains("design stage"));
    }

    #[test]
    fn version_flag_prints_version() {
        let (message, code) = respond(&args(&["--version"]));
        assert_eq!(code, 0);
        assert!(message.starts_with("skiff "));
    }

    #[test]
    fn cargo_style_commands_are_refused_honestly() {
        let (message, code) = respond(&args(&["build"]));
        assert_eq!(code, 2);
        assert!(message.contains("not implemented"));
    }
}
