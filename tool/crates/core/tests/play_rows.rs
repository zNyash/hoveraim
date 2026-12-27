//! Play records, checked against the files `make_fixtures.py` got from `recorder.PlayWriter` and `tosu.py`'s reader.
//!
//! Python writes floats as `repr` and serde_json as ryu, so the text can differ; every comparison is of parsed JSON.

use std::error::Error;
use std::fs;

use hoveraim_core::formats::play_rows::{PlayRow, PlayWriter, day_file_name, read_play_rows};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use serde_json::{Value, json};

type TestResult = Result<(), Box<dyn Error>>;

#[test]
fn play_writer_should_write_the_same_files_as_python() -> TestResult {
    let case = load_case("play_rows", "written")?;
    let rows: Vec<PlayRow> = serde_json::from_value(case.args["rows_in"].clone())?;
    let dir = tempfile::tempdir()?;
    let mut writer = PlayWriter::new(dir.path());
    for row in &rows {
        writer.write(row)?;
    }
    drop(writer);

    let mut actual = serde_json::Map::new();
    for entry in fs::read_dir(dir.path())? {
        let entry = entry?;
        let lines = fs::read_to_string(entry.path())?
            .lines()
            .map(serde_json::from_str)
            .collect::<Result<Vec<Value>, _>>()?;
        actual.insert(entry.file_name().to_string_lossy().into_owned(), json!(lines));
    }
    let expected = case.expected.ok_or("Python raised on this case")?;
    assert_oracle(&Value::Object(actual), &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn read_play_rows_should_skip_lines_python_skips() -> TestResult {
    let case = load_case("play_rows", "junk")?;
    let input = case.input.ok_or("case has no input")?;
    let rows = read_play_rows(&input)?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    assert_oracle(&serde_json::to_value(&rows)?, &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn read_play_rows_should_skip_a_row_missing_paused() -> TestResult {
    // Python would read this row and crash on `r["paused"]` later; Rust skips it (plan open decision Q7).
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("tosu-2026-12-23.jsonl");
    let whole = r#"{"t":1.5,"state":2,"md5":"m","live":10.0,"mods":0,"failed":false,"paused":false,"mode":0}"#;
    let no_paused = r#"{"t":2.5,"state":2,"md5":"m","live":20.0,"mods":0,"failed":false,"mode":0}"#;
    fs::write(&path, format!("{no_paused}\n{whole}\n"))?;
    let rows = read_play_rows(&path)?;
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].t, 1.5);
    Ok(())
}

#[test]
fn read_play_rows_should_default_rate_and_player_when_absent() -> TestResult {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("rows.jsonl");
    fs::write(
        &path,
        r#"{"t":1.5,"state":2,"md5":"m","live":10.0,"mods":0,"failed":false,"paused":false,"mode":0}"#,
    )?;
    let rows = read_play_rows(&path)?;
    assert_eq!((rows[0].rate, rows[0].player.as_str()), (1.0, ""));
    Ok(())
}

#[test]
fn read_play_rows_should_replace_invalid_utf8() -> TestResult {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("rows.jsonl");
    let mut bytes =
        br#"{"t":1.5,"state":2,"md5":"m","live":10.0,"mods":0,"failed":false,"paused":false,"mode":0,"player":"A"#
            .to_vec();
    bytes.extend_from_slice(b"\xff\"}\n");
    fs::write(&path, bytes)?;
    assert_eq!(read_play_rows(&path)?[0].player, "A\u{fffd}");
    Ok(())
}

#[test]
fn day_file_name_should_use_the_utc_day() {
    // 2026-12-23 23:59:59.9 UTC and 0.2 s later.
    assert_eq!(day_file_name(1_798_070_399.9).as_deref(), Some("tosu-2026-12-23.jsonl"));
    assert_eq!(day_file_name(1_798_070_400.1).as_deref(), Some("tosu-2026-12-24.jsonl"));
}

#[test]
fn day_file_name_should_be_none_when_the_time_is_not_a_date() {
    assert_eq!(day_file_name(f64::NAN), None);
}

/// A row in the given state, `t` seconds after the epoch.
fn row(t: f64, state: i64) -> PlayRow {
    PlayRow {
        t,
        state,
        md5: String::new(),
        live: 0.0,
        mods: 0,
        rate: 1.0,
        failed: false,
        paused: false,
        mode: 0,
        player: String::new(),
        hits: None,
        acc: None,
        ur: None,
        combo: None,
    }
}

#[test]
fn play_writer_should_write_a_row_again_after_reset() -> TestResult {
    // Two menu rows are one record; after a reconnect the same state counts as a change (recorder.py:116-117).
    let dir = tempfile::tempdir()?;
    let mut writer = PlayWriter::new(dir.path());
    writer.write(&row(1.0, 0))?;
    writer.write(&row(2.0, 0))?;
    writer.reset();
    writer.write(&row(3.0, 0))?;
    drop(writer);
    let rows = read_play_rows(&dir.path().join("tosu-1970-01-01.jsonl"))?;
    assert_eq!(rows.iter().map(|r| r.t).collect::<Vec<_>>(), [1.0, 3.0]);
    Ok(())
}

#[test]
fn play_writer_should_append_to_a_file_from_an_earlier_run() -> TestResult {
    let dir = tempfile::tempdir()?;
    for t in [1.0, 2.0] {
        let mut writer = PlayWriter::new(dir.path());
        writer.write(&row(t, 0))?;
    }
    assert_eq!(read_play_rows(&dir.path().join("tosu-1970-01-01.jsonl"))?.len(), 2);
    Ok(())
}

#[test]
fn play_writer_should_fail_when_the_time_is_not_a_date() -> TestResult {
    let dir = tempfile::tempdir()?;
    let mut writer = PlayWriter::new(dir.path());
    assert!(writer.write(&row(f64::NAN, 2)).is_err());
    Ok(())
}

/// The row of the `ascii_line` case, whose player name has separators and non-BMP characters.
fn ascii_line_case() -> Result<(PlayRow, String), Box<dyn Error>> {
    let case = load_case("play_rows", "ascii_line")?;
    let row = serde_json::from_value(case.args["row"].clone())?;
    let line = case
        .expected
        .and_then(|v| v.as_str().map(str::to_owned))
        .ok_or("no expected line")?;
    Ok((row, line))
}

#[test]
fn play_writer_should_escape_non_ascii_like_json_dumps() -> TestResult {
    let (row, python_line) = ascii_line_case()?;
    let dir = tempfile::tempdir()?;
    let mut writer = PlayWriter::new(dir.path());
    writer.write(&row)?;
    drop(writer);
    let bytes = fs::read(dir.path().join("tosu-2026-12-23.jsonl"))?;
    assert!(bytes.is_ascii());
    assert_eq!(bytes, python_line.as_bytes());
    Ok(())
}

#[test]
fn read_play_rows_should_give_back_the_name_that_was_escaped() -> TestResult {
    let (row, _) = ascii_line_case()?;
    let dir = tempfile::tempdir()?;
    let mut writer = PlayWriter::new(dir.path());
    writer.write(&row)?;
    drop(writer);
    let rows = read_play_rows(&dir.path().join("tosu-2026-12-23.jsonl"))?;
    assert_eq!(rows[0].player, "a\u{2028}\u{85}é😀\"\\\n\u{7f}\u{1}");
    Ok(())
}

#[test]
fn read_play_rows_should_read_a_null_or_zero_rate_as_one() -> TestResult {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("rows.jsonl");
    let rest = r#""state":2,"md5":"m","live":10.0,"mods":0,"failed":false,"paused":false,"mode":0"#;
    fs::write(
        &path,
        format!("{{\"t\":1.5,\"rate\":null,{rest}}}\n{{\"t\":2.5,\"rate\":0,{rest}}}\n"),
    )?;
    let rates: Vec<f64> = read_play_rows(&path)?.iter().map(|r| r.rate).collect();
    assert_eq!(rates, [1.0, 1.0]);
    Ok(())
}
