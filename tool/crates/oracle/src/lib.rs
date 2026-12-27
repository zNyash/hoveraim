//! Test support shared by every crate's oracle tests (dev-only, never shipped): load a fixture case
//! written by `analysis/oracle/make_fixtures.py` and compare JSON the way the oracle needs.
#![deny(clippy::print_stdout, clippy::print_stderr)]

use std::error::Error;
use std::fmt::Write as _;
use std::fs;
use std::path::PathBuf;

use serde_json::Value;

/// `tool/fixtures`, where `make_fixtures.py` writes inputs and cases.
pub fn fixtures_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../fixtures")
}

/// One oracle case: where it lives, its input file and what Python produced.
pub struct Case {
    /// Folder of the case (`fixtures/<module>`).
    pub dir: PathBuf,
    /// The input file the Python reader ran on, when the case has one.
    pub input: Option<PathBuf>,
    /// Reader arguments from the case file.
    pub args: Value,
    /// Python's result; `None` when Python raised.
    pub expected: Option<Value>,
    /// Error kind Python raised, as named in the case file.
    pub expected_error: Option<String>,
}

/// Read `fixtures/<module>/<name>.json`.
pub fn load_case(module: &str, name: &str) -> Result<Case, Box<dyn Error>> {
    load_case_from(fixtures_dir().join(module), name)
}

/// Read `<dir>/<name>.json`; `load_case` with the folder given, so tests can point it at a temp dir.
pub fn load_case_from(dir: PathBuf, name: &str) -> Result<Case, Box<dyn Error>> {
    let text = fs::read_to_string(dir.join(format!("{name}.json")))?;
    let mut case: Value = serde_json::from_str(&text)?;
    let input = case["input"].as_str().map(|file| dir.join(file));
    let expected_error = case["expected_error"].as_str().map(str::to_owned);
    Ok(Case {
        input,
        args: case["args"].take(),
        expected: case.get_mut("expected").map(Value::take),
        expected_error,
        dir,
    })
}

/// How two floats are compared.
#[derive(Clone, Copy)]
pub enum Tolerance {
    /// Equal under `==` (so `-0.0` equals `0.0`).
    Exact,
    /// `|a-b| <= r * max(|a|,|b|)`, or both below 1e-12.
    Relative(f64),
}

/// Every difference between `actual` and `expected`, one line each, as `$.path: actual != expected`.
pub fn json_diff(actual: &Value, expected: &Value, tol: Tolerance) -> Vec<String> {
    let mut out = Vec::new();
    diff_at("$", actual, expected, tol, &mut out);
    out
}

/// Panic with the first 20 differences when the values do not match.
pub fn assert_oracle(actual: &Value, expected: &Value, tol: Tolerance) {
    let diff = json_diff(actual, expected, tol);
    if !diff.is_empty() {
        let mut shown = String::new();
        for line in diff.iter().take(20) {
            let _ = writeln!(shown, "{line}");
        }
        panic!("{} difference(s) from the oracle:\n{shown}", diff.len());
    }
}

fn diff_at(path: &str, actual: &Value, expected: &Value, tol: Tolerance, out: &mut Vec<String>) {
    match (actual, expected) {
        (Value::Number(a), Value::Number(e)) => {
            let same = if a.is_f64() || e.is_f64() {
                match (a.as_f64(), e.as_f64()) {
                    (Some(a), Some(e)) => floats_match(a, e, tol),
                    _ => false,
                }
            } else {
                a == e
            };
            if !same {
                out.push(format!("{path}: {actual} != {expected}"));
            }
        }
        (Value::Array(a), Value::Array(e)) => {
            if a.len() != e.len() {
                out.push(format!("{path}: length {} != {}", a.len(), e.len()));
                return;
            }
            for (i, (a, e)) in a.iter().zip(e).enumerate() {
                diff_at(&format!("{path}[{i}]"), a, e, tol, out);
            }
        }
        (Value::Object(a), Value::Object(e)) => {
            for (key, a_val) in a {
                match e.get(key) {
                    Some(e_val) => diff_at(&format!("{path}.{key}"), a_val, e_val, tol, out),
                    None => out.push(format!("{path}.{key}: unexpected key")),
                }
            }
            for key in e.keys().filter(|key| !a.contains_key(*key)) {
                out.push(format!("{path}.{key}: missing key"));
            }
        }
        _ if actual == expected => {}
        _ => out.push(format!("{path}: {actual} != {expected}")),
    }
}

fn floats_match(a: f64, e: f64, tol: Tolerance) -> bool {
    match tol {
        Tolerance::Exact => a == e,
        Tolerance::Relative(r) => (a - e).abs() <= r * a.abs().max(e.abs()) || (a.abs() < 1e-12 && e.abs() < 1e-12),
    }
}
