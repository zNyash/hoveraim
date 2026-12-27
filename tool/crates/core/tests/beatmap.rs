//! `.osu` reader and mods, checked against the fixtures `make_fixtures.py` wrote from beatmap.py.
//!
//! Every comparison is exact: the floats come straight from the text, and the derived values (radius, mods)
//! use the same operations in the same order as Python.

use std::error::Error;
use std::path::Path;

use hoveraim_core::formats::beatmap::{
    Beatmap, BeatmapError, HitKind, MOD_EZ, MOD_HR, apply_mods, parse_osu, parse_osu_text, speed_of,
};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use serde_json::{Value, json};

type TestResult = Result<(), Box<dyn Error>>;

/// A map as the oracle writes it: objects, cs and od.
fn map_json(map: &Beatmap) -> Value {
    let objects: Vec<Value> = map
        .objects
        .iter()
        .map(|o| {
            let kind = match o.kind {
                HitKind::Circle => "circle",
                HitKind::Slider => "slider",
            };
            json!({"time_ms": o.time_ms, "x": o.x, "y": o.y, "kind": kind})
        })
        .collect();
    json!({"objects": objects, "cs": map.cs, "od": map.od})
}

fn load(name: &str) -> Result<(Beatmap, Value), Box<dyn Error>> {
    let case = load_case("beatmap", name)?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    Ok((parse_osu(&input)?, expected))
}

fn assert_matches_python(name: &str) -> TestResult {
    let (map, expected) = load(name)?;
    let mut actual = map_json(&map);
    actual["title"] = json!(map.title);
    actual["version"] = json!(map.version);
    actual["radius_osupx"] = json!(map.radius_osupx());
    // The mods and speeds have their own tests below.
    let mut expected = expected;
    if let Some(fields) = expected.as_object_mut() {
        fields.remove("mods");
        fields.remove("speed_of");
    }
    assert_oracle(&actual, &expected, Tolerance::Exact);
    Ok(())
}

fn assert_mods_match_python(name: &str, mods: u32) -> TestResult {
    let (map, expected) = load(name)?;
    let modded = apply_mods(&map, mods);
    assert_oracle(
        &map_json(&modded),
        &expected["mods"][mods.to_string()],
        Tolerance::Exact,
    );
    Ok(())
}

#[test]
fn parse_osu_should_match_python_on_basic() -> TestResult {
    assert_matches_python("basic")
}

#[test]
fn parse_osu_should_match_python_on_crlf() -> TestResult {
    assert_matches_python("crlf")
}

#[test]
fn parse_osu_should_match_python_on_defaults() -> TestResult {
    assert_matches_python("defaults")
}

#[test]
fn parse_osu_should_match_python_when_the_file_is_empty() -> TestResult {
    assert_matches_python("empty")
}

#[test]
fn parse_osu_should_match_python_when_a_bom_hides_the_first_section() -> TestResult {
    // Python keeps the BOM, so "[Metadata]" on the first line is not a section header and the title is lost.
    assert_matches_python("bom")
}

#[test]
fn parse_osu_should_match_python_on_invalid_utf8() -> TestResult {
    assert_matches_python("invalid_utf8")
}

#[test]
fn apply_mods_should_match_python_for_0() -> TestResult {
    assert_mods_match_python("basic", 0)
}

#[test]
fn apply_mods_should_match_python_for_ez() -> TestResult {
    assert_mods_match_python("basic", MOD_EZ)
}

#[test]
fn apply_mods_should_match_python_for_hr() -> TestResult {
    assert_mods_match_python("basic", MOD_HR)
}

#[test]
fn apply_mods_should_match_python_for_hr_ez() -> TestResult {
    assert_mods_match_python("basic", MOD_HR | MOD_EZ)
}

#[test]
fn speed_of_should_match_python() -> TestResult {
    let case = load_case("beatmap", "basic")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let mods: Vec<u32> = serde_json::from_value(case.args["speed_of"].clone())?;
    let speeds: Vec<f64> = mods.into_iter().map(speed_of).collect();
    assert_oracle(&json!(speeds), &expected["speed_of"], Tolerance::Exact);
    Ok(())
}

#[test]
fn parse_osu_should_fail_bad_line_on_a_non_number() -> TestResult {
    let case = load_case("beatmap", "bad_number")?;
    assert_eq!(case.expected_error.as_deref(), Some("bad_line"));
    let input = case.input.ok_or("case has no input")?;
    let error = parse_osu(&input).err().ok_or("Rust read the file")?;
    assert!(matches!(error, BeatmapError::BadLine { line: 2 }), "{error}");
    Ok(())
}

#[test]
fn parse_osu_should_fail_bad_line_on_a_fractional_type() -> TestResult {
    // Python's int("1.5") raises where float("1.5") would not.
    let case = load_case("beatmap", "bad_type")?;
    assert_eq!(case.expected_error.as_deref(), Some("bad_line"));
    let input = case.input.ok_or("case has no input")?;
    let error = parse_osu(&input).err().ok_or("Rust read the file")?;
    assert!(matches!(error, BeatmapError::BadLine { line: 2 }), "{error}");
    Ok(())
}

#[test]
fn parse_osu_should_fail_bad_line_when_a_value_has_no_colon() {
    // Python raises IndexError here, which the oracle has no kind for; the Rust reader reports the line.
    let error = parse_osu_text("[Difficulty]\nCircleSize").err();
    assert!(matches!(error, Some(BeatmapError::BadLine { line: 2 })));
}

#[test]
fn parse_osu_should_reject_a_nan_hit_time() {
    // "nan" parses as a number in Rust and Python, but no order of hit times can include it.
    let error = parse_osu_text("[HitObjects]\n1,2,nan,1").err();
    assert!(matches!(error, Some(BeatmapError::BadLine { line: 2 })));
}

#[test]
fn parse_osu_should_report_the_path_when_the_file_is_missing() {
    let error = parse_osu(Path::new("no/such/map.osu")).err();
    assert!(matches!(error, Some(BeatmapError::Io { .. })));
}
