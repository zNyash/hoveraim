//! `.haim` reader and `join_tracks`, checked against the fixtures `make_fixtures.py` wrote from haimlog.py.

use std::error::Error;
use std::fs;
use std::path::Path;

use hoveraim_core::formats::haim::{HaimError, HaimLog, JOIN_GAP_S, PenRecords, join_tracks, read_haim};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use serde_json::{Value, json};

type TestResult = Result<(), Box<dyn Error>>;

fn columns(records: &PenRecords) -> Value {
    json!({
        "t": records.t,
        "x": records.x.iter().copied().map(f64::from).collect::<Vec<_>>(),
        "y": records.y.iter().copied().map(f64::from).collect::<Vec<_>>(),
        "pressure": records.pressure,
        "flags": records.flags,
        "hover": records.hover,
    })
}

fn log_json(log: &HaimLog) -> Value {
    let h = &log.header;
    json!({
        "header": {
            "Version": h.version,
            "TabletName": h.tablet_name,
            "DigitizerWidthMm": h.digitizer_width_mm,
            "DigitizerHeightMm": h.digitizer_height_mm,
            "DigitizerMaxX": h.digitizer_max_x,
            "DigitizerMaxY": h.digitizer_max_y,
            "StartUtcTicks": h.start_utc_ticks,
            "OtdSettingsJson": h.otd_settings_json,
            "FilterParamsJson": h.filter_params_json,
        },
        "raw": columns(&log.raw),
        "filtered": columns(&log.filtered),
    })
}

fn error_kind(error: &HaimError) -> &'static str {
    match error {
        HaimError::NotALog { .. } => "not_a_log",
        HaimError::TruncatedHeader { .. } => "truncated_header",
        HaimError::UnsupportedVersion { .. } => "unsupported_version",
        HaimError::Io { .. } | HaimError::BadHeader { .. } => "other",
    }
}

fn assert_matches_python(name: &str) -> TestResult {
    let case = load_case("haim", name)?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let log = read_haim(&input)?;
    assert_oracle(&log_json(&log), &expected, Tolerance::Exact);
    Ok(())
}

fn assert_error_like_python(name: &str) -> TestResult {
    let case = load_case("haim", name)?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected_error.ok_or("Python did not raise on this case")?;
    let error = read_haim(&input).err().ok_or("Rust read the file")?;
    assert_eq!(error_kind(&error), expected);
    Ok(())
}

#[test]
fn read_haim_should_match_python_on_basic() -> TestResult {
    assert_matches_python("basic")
}

#[test]
fn read_haim_should_match_python_on_truncated_tail() -> TestResult {
    assert_matches_python("truncated_tail")
}

#[test]
fn read_haim_should_match_python_on_header_only() -> TestResult {
    assert_matches_python("header_only")
}

#[test]
fn read_haim_should_give_the_python_error_kind_on_bad_magic() -> TestResult {
    assert_error_like_python("bad_magic")
}

#[test]
fn read_haim_should_give_the_python_error_kind_on_short_file() -> TestResult {
    assert_error_like_python("short_file")
}

#[test]
fn read_haim_should_give_the_python_error_kind_on_header_too_long() -> TestResult {
    assert_error_like_python("header_too_long")
}

#[test]
fn read_haim_should_give_the_python_error_kind_on_version_2() -> TestResult {
    assert_error_like_python("version_2")
}

#[test]
fn read_haim_should_report_the_path_when_the_file_is_missing() {
    let error = read_haim(Path::new("no/such/file.haim")).err();
    assert!(matches!(error, Some(HaimError::Io { .. })));
}

#[test]
fn join_tracks_should_group_like_python() -> TestResult {
    let case = load_case("haim", "tracks")?;
    let dir = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;

    let mut files: Vec<_> = fs::read_dir(&dir)?.collect::<Result<Vec<_>, _>>()?;
    files.sort_by_key(fs::DirEntry::file_name);
    let logs = files
        .iter()
        .map(|f| read_haim(&f.path()))
        .collect::<Result<Vec<_>, _>>()?;

    let tracks: Vec<Value> = join_tracks(logs, JOIN_GAP_S)
        .iter()
        .map(|track| {
            let names: Vec<_> = track.paths.iter().filter_map(|p| p.file_name()?.to_str()).collect();
            let (first, last) = track.span();
            json!({"paths": names, "raw_len": track.raw.t.len(), "filtered_len": track.filtered.t.len(), "span": [first, last]})
        })
        .collect();
    assert_oracle(&Value::Array(tracks), &expected, Tolerance::Exact);
    Ok(())
}
