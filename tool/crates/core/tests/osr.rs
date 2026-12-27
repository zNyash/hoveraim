//! `.osr` reader, checked against the fixtures `make_fixtures.py` wrote from osr.py.

use std::error::Error;
use std::fs;
use std::io::Cursor;
use std::path::Path;

use chrono::SecondsFormat;
use hoveraim_core::formats::osr::{OsrError, Replay, filetime_from_name, parse_osr, read_osr};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use lzma_rs::compress::{Options, UnpackedSize};
use serde_json::{Value, json};

type TestResult = Result<(), Box<dyn Error>>;

/// Python's `datetime.isoformat()`: microseconds only when there are some.
fn isoformat(time: &chrono::DateTime<chrono::Utc>) -> String {
    let format = if time.timestamp_subsec_micros() == 0 {
        SecondsFormat::Secs
    } else {
        SecondsFormat::Micros
    };
    time.to_rfc3339_opts(format, false)
}

fn replay_json(replay: &Replay) -> Value {
    let frames: Vec<_> = replay
        .frames
        .iter()
        .map(|f| json!([f.song_ms, f.x, f.y, f.keys]))
        .collect();
    json!({
        "mode": replay.mode,
        "version": replay.version,
        "beatmap_md5": replay.beatmap_md5,
        "player": replay.player,
        "mods": replay.mods,
        "end_utc": isoformat(&replay.end_utc),
        "end_unix": replay.end_unix_s(),
        "frames": frames,
        "counts": replay.counts,
        "max_combo": replay.max_combo,
        "accuracy": replay.accuracy(),
        "song_length_ms": replay.song_length_ms(),
    })
}

fn assert_matches_python(name: &str) -> TestResult {
    let case = load_case("osr", name)?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let replay = read_osr(&input)?;
    assert_oracle(&replay_json(&replay), &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn read_osr_should_match_python_on_synth() -> TestResult {
    assert_matches_python("synth")
}

#[test]
fn read_osr_should_match_python_on_no_hits() -> TestResult {
    assert_matches_python("no_hits")
}

#[test]
fn read_osr_should_match_python_on_empty_data() -> TestResult {
    assert_matches_python("empty_data")
}

#[test]
fn read_osr_should_match_python_on_non_ascii_player() -> TestResult {
    assert_matches_python("non_ascii_player")
}

#[test]
fn read_osr_should_match_python_on_long_player() -> TestResult {
    assert_matches_python("long_player")
}

#[test]
fn read_osr_should_match_python_on_absent_md5() -> TestResult {
    assert_matches_python("absent_md5")
}

#[test]
fn read_osr_should_fail_truncated_when_cut_short() -> TestResult {
    let case = load_case("osr", "truncated")?;
    let input = case.input.ok_or("case has no input")?;
    assert_eq!(case.expected_error.as_deref(), Some("truncated"));
    let error = read_osr(&input).err().ok_or("Rust read the file")?;
    assert!(matches!(error, OsrError::Truncated { .. }), "{error}");
    Ok(())
}

#[test]
fn read_osr_should_report_the_path_when_the_file_is_missing() {
    let error = read_osr(Path::new("no/such/file.osr")).err();
    assert!(matches!(error, Some(OsrError::Io { .. })));
}

#[test]
fn filetime_from_name_should_match_python() -> TestResult {
    let case = load_case("osr", "filetimes")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let names: Vec<String> = serde_json::from_value(case.args["names"].clone())?;
    let mut actual = serde_json::Map::new();
    for name in names {
        let value = match filetime_from_name(Path::new(&name)) {
            Ok(time) => isoformat(&time),
            Err(OsrError::BadFileName { .. }) => "bad_file_name".to_owned(),
            Err(other) => return Err(other.into()),
        };
        actual.insert(name, Value::String(value));
    }
    assert_oracle(&Value::Object(actual), &expected, Tolerance::Exact);
    Ok(())
}

/// Offset of the data length in the `synth` fixture: mode, version, three strings (md5, "NYASH", replay md5),
/// six counts, score, max combo, perfect, mods, the empty life bar string, end ticks.
const SYNTH_DATA_LEN_AT: usize = 1 + 4 + 34 + 7 + 34 + 12 + 4 + 2 + 1 + 4 + 2 + 8;

#[test]
fn read_osr_should_decode_lzma_with_a_known_size_header() -> TestResult {
    // Python's writer always leaves the size unknown; real stable replays may state it.
    let case = load_case("osr", "synth")?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let original = fs::read(&input)?;

    let data_at = SYNTH_DATA_LEN_AT + 4;
    let old_len = i32::from_le_bytes(original[SYNTH_DATA_LEN_AT..data_at].try_into()?) as usize;
    let mut text = Vec::new();
    lzma_rs::lzma_decompress(&mut Cursor::new(&original[data_at..data_at + old_len]), &mut text)?;

    let mut data = Vec::new();
    let options = Options {
        unpacked_size: UnpackedSize::WriteToHeader(Some(text.len() as u64)),
    };
    lzma_rs::lzma_compress_with_options(&mut Cursor::new(&text), &mut data, &options)?;

    // Bytes 5..13 of the LZMA header are the unpacked size: the real one, not the "unknown" 0xFF..FF.
    assert_eq!(data[5..13], (text.len() as u64).to_le_bytes());

    let mut spliced = original[..SYNTH_DATA_LEN_AT].to_vec();
    spliced.extend((data.len() as i32).to_le_bytes());
    spliced.extend(&data);
    spliced.extend(&original[data_at + old_len..]);

    let replay = parse_osr(&spliced)?;
    assert_oracle(&replay_json(&replay), &expected, Tolerance::Exact);
    Ok(())
}
