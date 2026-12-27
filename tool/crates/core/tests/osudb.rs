//! osu!.db reader, checked against the fixtures `make_fixtures.py` wrote from osudb.py.

use std::collections::HashMap;
use std::error::Error;
use std::fs;
use std::path::{Component, Path, PathBuf};

use hoveraim_core::formats::osudb::{OsuDbError, load_osudb, parse_osudb};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use serde_json::{Value, json};

type TestResult = Result<(), Box<dyn Error>>;

/// The reader's map as the oracle writes it: md5 -> path parts below the db's folder.
fn parts_json(db_dir: &Path, found: &HashMap<String, PathBuf>) -> Result<Value, Box<dyn Error>> {
    let mut out = serde_json::Map::new();
    for (md5, path) in found {
        let parts: Vec<_> = path
            .strip_prefix(db_dir)?
            .components()
            .map(|part| match part {
                Component::Normal(name) => name.to_string_lossy().into_owned(),
                other => format!("{other:?}"),
            })
            .collect();
        out.insert(md5.clone(), json!(parts));
    }
    Ok(Value::Object(out))
}

fn assert_matches_python(name: &str) -> TestResult {
    let case = load_case("osudb", name)?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let found = load_osudb(&input)?;
    let db_dir = input.parent().ok_or("input has no folder")?;
    assert_oracle(&parts_json(db_dir, &found)?, &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn load_osudb_should_match_python_on_v20140608() -> TestResult {
    assert_matches_python("v20140608")
}

#[test]
fn load_osudb_should_match_python_on_v20191105() -> TestResult {
    assert_matches_python("v20191105")
}

#[test]
fn load_osudb_should_match_python_on_v20191106() -> TestResult {
    assert_matches_python("v20191106")
}

#[test]
fn load_osudb_should_match_python_on_v20250106() -> TestResult {
    assert_matches_python("v20250106")
}

#[test]
fn load_osudb_should_match_python_on_v20250107() -> TestResult {
    assert_matches_python("v20250107")
}

#[test]
fn load_osudb_should_match_python_on_v20261118() -> TestResult {
    assert_matches_python("v20261118")
}

#[test]
fn load_osudb_should_match_python_on_long_and_absent_strings() -> TestResult {
    assert_matches_python("long_and_absent")
}

#[test]
fn load_osudb_should_fail_truncated_when_cut_mid_entry() -> TestResult {
    let case = load_case("osudb", "truncated")?;
    let input = case.input.ok_or("case has no input")?;
    assert_eq!(case.expected_error.as_deref(), Some("truncated"));
    let error = load_osudb(&input).err().ok_or("Rust read the file")?;
    assert!(matches!(error, OsuDbError::Truncated { .. }), "{error}");
    Ok(())
}

#[test]
fn load_osudb_should_report_the_path_when_the_file_is_missing() {
    let error = load_osudb(Path::new("no/such/osu!.db")).err();
    assert!(matches!(error, Some(OsuDbError::Io { .. })));
}

#[test]
fn load_osudb_should_read_a_version_newer_than_any_fixture() -> TestResult {
    // Newer clients keep the newest layout: only the version number differs.
    let case = load_case("osudb", "v20261118")?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let mut bytes = fs::read(&input)?;
    bytes[..4].copy_from_slice(&20_270_101_i32.to_le_bytes());
    let db_dir = input.parent().ok_or("input has no folder")?;
    let found = parse_osudb(&db_dir.join("Songs"), &bytes)?;
    assert_oracle(&parts_json(db_dir, &found)?, &expected, Tolerance::Exact);
    Ok(())
}
