//! Tests for the oracle compare helper itself.
mod common;

use common::{Tolerance, assert_oracle, json_diff, load_case_from};
use serde_json::json;

#[test]
fn json_diff_should_be_empty_when_values_are_equal() {
    let value = json!({"a": [1, 2.5, null], "b": {"c": "x"}});
    assert!(json_diff(&value, &value.clone(), Tolerance::Exact).is_empty());
}

#[test]
fn json_diff_should_name_the_path_when_a_float_differs() {
    let diff = json_diff(&json!({"a": [1.0, 2.0]}), &json!({"a": [1.0, 2.5]}), Tolerance::Exact);
    assert_eq!(diff, ["$.a[1]: 2.0 != 2.5"]);
}

#[test]
fn json_diff_should_accept_a_float_within_relative_tolerance() {
    let diff = json_diff(&json!(1.0), &json!(1.000_000_5), Tolerance::Relative(1e-6));
    assert!(diff.is_empty());
}

#[test]
fn json_diff_should_reject_an_integer_off_by_one_even_with_tolerance() {
    let diff = json_diff(&json!(1_000_000), &json!(1_000_001), Tolerance::Relative(1e-6));
    assert_eq!(diff.len(), 1);
}

#[test]
fn json_diff_should_report_a_missing_key() {
    let diff = json_diff(&json!({"a": 1}), &json!({"a": 1, "b": 2}), Tolerance::Exact);
    assert_eq!(diff.len(), 1);
    assert!(diff[0].contains("$.b"), "{diff:?}");
}

#[test]
fn json_diff_should_report_different_array_lengths() {
    let diff = json_diff(&json!([1, 2]), &json!([1, 2, 3]), Tolerance::Exact);
    assert_eq!(diff.len(), 1);
    assert!(diff[0].contains("length"), "{diff:?}");
}

#[test]
fn json_diff_should_treat_null_as_only_equal_to_null() {
    assert!(json_diff(&json!(null), &json!(null), Tolerance::Exact).is_empty());
    assert_eq!(json_diff(&json!(null), &json!(0.0), Tolerance::Exact).len(), 1);
}

#[test]
fn load_case_should_fail_when_the_case_file_is_missing() {
    assert!(common::load_case("no_such_module", "no_such_case").is_err());
}

#[test]
fn load_case_should_read_input_args_and_expected_when_the_case_has_a_result() -> Result<(), Box<dyn std::error::Error>>
{
    let dir = tempfile::tempdir()?;
    let case = r#"{"reader":"haim","input":"a.haim","args":{"n":3},"expected":{"k":[1,2.5]}}"#;
    std::fs::write(dir.path().join("a.json"), case)?;
    let loaded = load_case_from(dir.path().to_path_buf(), "a")?;
    assert_eq!(loaded.input, Some(dir.path().join("a.haim")));
    assert_eq!(loaded.args, json!({"n": 3}));
    assert_eq!(loaded.expected, Some(json!({"k": [1, 2.5]})));
    assert_eq!(loaded.expected_error, None);
    Ok(())
}

#[test]
fn load_case_should_read_the_error_kind_when_python_raised() -> Result<(), Box<dyn std::error::Error>> {
    let dir = tempfile::tempdir()?;
    let case = r#"{"reader":"haim","input":null,"args":{},"expected_error":"truncated_header"}"#;
    std::fs::write(dir.path().join("b.json"), case)?;
    let loaded = load_case_from(dir.path().to_path_buf(), "b")?;
    assert_eq!(loaded.input, None);
    assert_eq!(loaded.expected, None);
    assert_eq!(loaded.expected_error.as_deref(), Some("truncated_header"));
    assert_eq!(loaded.dir, dir.path());
    Ok(())
}

#[test]
fn assert_oracle_should_pass_when_values_match() {
    assert_oracle(&json!([1, 2.0]), &json!([1, 2.0]), Tolerance::Exact);
}

#[test]
#[should_panic(expected = "$[0]: 1 != 2")]
fn assert_oracle_should_panic_with_the_path_when_values_differ() {
    assert_oracle(&json!([1]), &json!([2]), Tolerance::Exact);
}
