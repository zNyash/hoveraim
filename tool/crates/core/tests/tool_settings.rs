//! HoverAim's `settings.json`, checked against `paths.py` and `logclean.py` through the fixtures `make_fixtures.py` wrote.

use std::error::Error;
use std::fs;

use hoveraim_core::formats::tool_settings::{DEFAULT_MAX_LOGS, LastApply, ToolSettings};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use serde_json::{Value, json};

type TestResult = Result<(), Box<dyn Error>>;

/// Load the case's input and compare the whole dict and the three values read from it with Python's.
fn assert_matches_python(name: &str) -> TestResult {
    let case = load_case("tool_settings", name)?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let settings = ToolSettings::load(&input);
    let actual = json!({
        "settings": settings.as_map(),
        "max_logs": settings.max_logs(),
        "osu_dir": settings.osu_dir(),
        "auto_update_off": !settings.auto_update(),
    });
    assert_oracle(&actual, &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn load_should_match_python_on_good() -> TestResult {
    assert_matches_python("good")
}

#[test]
fn load_should_match_python_on_bom() -> TestResult {
    assert_matches_python("bom")
}

#[test]
fn load_should_match_python_on_list() -> TestResult {
    assert_matches_python("list")
}

#[test]
fn load_should_match_python_on_broken() -> TestResult {
    assert_matches_python("broken")
}

#[test]
fn load_should_match_python_on_float_max() -> TestResult {
    assert_matches_python("float_max")
}

#[test]
fn load_should_match_python_on_bool_max() -> TestResult {
    assert_matches_python("bool_max")
}

#[test]
fn load_should_match_python_on_blank_osu() -> TestResult {
    assert_matches_python("blank_osu")
}

#[test]
fn load_should_be_empty_when_the_file_is_missing() -> TestResult {
    let dir = tempfile::tempdir()?;
    let settings = ToolSettings::load(&dir.path().join("settings.json"));
    assert_eq!(settings, ToolSettings::default());
    assert_eq!(settings.max_logs(), DEFAULT_MAX_LOGS);
    Ok(())
}

#[test]
fn set_and_save_should_write_what_update_settings_writes() -> TestResult {
    let case = load_case("tool_settings", "update")?;
    let input = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let mut settings = ToolSettings::load(&input);
    settings.set("last_apply", None);
    settings.set("osu_dir", Some(json!("/games/osu!")));

    let dir = tempfile::tempdir()?;
    // The folder does not exist yet: save creates it.
    let path = dir.path().join("hoveraim").join("settings.json");
    settings.save(&path)?;
    assert_eq!(
        fs::read(&path)?,
        expected.as_str().ok_or("expected is no text")?.as_bytes()
    );
    Ok(())
}

#[test]
fn save_should_leave_no_temp_file() -> TestResult {
    let dir = tempfile::tempdir()?;
    ToolSettings::default().save(&dir.path().join("settings.json"))?;
    let names: Vec<_> = fs::read_dir(dir.path())?
        .map(|entry| entry.map(|e| e.file_name()))
        .collect::<Result<_, _>>()?;
    assert_eq!(names, ["settings.json"]);
    Ok(())
}

#[test]
fn save_should_keep_unknown_keys_and_integer_max_logs() -> TestResult {
    let case = load_case("tool_settings", "good")?;
    let input = case.input.ok_or("case has no input")?;
    let before: Value = serde_json::from_slice(&fs::read(&input)?)?;
    let mut settings = ToolSettings::load(&input);
    settings.set("osu_dir", Some(json!("/elsewhere")));

    let dir = tempfile::tempdir()?;
    let path = dir.path().join("settings.json");
    settings.save(&path)?;
    let text = fs::read_to_string(&path)?;
    assert!(text.contains("\"max_logs\": 5,"), "{text}");
    let after: Value = serde_json::from_str(&text)?;
    let keys = |value: &Value| value.as_object().map(|map| map.keys().cloned().collect::<Vec<_>>());
    assert_eq!(keys(&after), keys(&before));
    assert_eq!(after["other"], before["other"]);
    Ok(())
}

#[test]
fn last_apply_should_read_the_three_fields() -> TestResult {
    let case = load_case("tool_settings", "good")?;
    let settings = ToolSettings::load(&case.input.ok_or("case has no input")?);
    let expected = LastApply {
        preset: "balanced".into(),
        when: "2026-12-27T09:00:00".into(),
        fit: "fits/fit-1.json".into(),
    };
    assert_eq!(settings.last_apply(), Some(expected));
    Ok(())
}

#[test]
fn last_apply_should_be_none_when_absent_or_without_a_preset() {
    let mut settings = ToolSettings::default();
    assert_eq!(settings.last_apply(), None);
    settings.set("last_apply", Some(json!({"preset": "", "when": "x", "fit": "y"})));
    assert_eq!(settings.last_apply(), None);
}

#[test]
fn save_should_refuse_to_overwrite_a_broken_file() -> TestResult {
    let case = load_case("tool_settings", "broken")?;
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("settings.json");
    fs::copy(case.input.ok_or("case has no input")?, &path)?;
    let before = fs::read(&path)?;
    let mut settings = ToolSettings::load(&path);
    settings.set("osu_dir", Some(json!("/games/osu!")));
    assert!(settings.save(&path).is_err());
    assert_eq!(fs::read(&path)?, before);
    Ok(())
}

#[test]
fn save_should_create_the_file_when_missing() -> TestResult {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("settings.json");
    let mut settings = ToolSettings::load(&path);
    settings.set("osu_dir", Some(json!("/games/osu!")));
    settings.save(&path)?;
    assert_eq!(fs::read_to_string(&path)?, "{\n  \"osu_dir\": \"/games/osu!\"\n}");
    Ok(())
}

#[test]
fn max_logs_should_be_the_default_above_i32_max() {
    let mut settings = ToolSettings::default();
    settings.set("max_logs", Some(json!(i32::MAX)));
    assert_eq!(settings.max_logs(), i32::MAX as u64);
    settings.set("max_logs", Some(json!(i64::from(i32::MAX) + 1)));
    assert_eq!(settings.max_logs(), DEFAULT_MAX_LOGS);
}
