//! The tune history in `fits/`, checked against `history.py` through the fixtures `make_fixtures.py` wrote.

use std::collections::BTreeMap;
use std::error::Error;
use std::fs;
use std::path::Path;

use chrono::NaiveDateTime;
use hoveraim_core::formats::history::{
    Fit, FitPlay, NewFit, PRESET_NAMES, SavedPreset, latest_presets, load_fits, save_fit,
};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use indexmap::IndexMap;
use serde_json::{Map, Value, json};

type TestResult = Result<(), Box<dyn Error>>;

/// A fit the way the `load` case lists it.
fn fit_value(fit: &Fit) -> Value {
    let presets: Map<String, Value> = fit
        .presets
        .iter()
        .map(|(name, preset)| {
            let value = preset.as_ref().map_or(
                Value::Null,
                |preset| json!({"params": preset.params, "metrics": preset.metrics, "notes": preset.notes}),
            );
            (name.clone(), value)
        })
        .collect();
    let plays: Vec<Value> = fit
        .plays
        .iter()
        .map(|play| json!({"key": play.key, "logs": play.logs}))
        .collect();
    json!({
        "file": fit.path.file_name().and_then(|name| name.to_str()),
        "when": fit.when.format("%Y-%m-%dT%H:%M:%S").to_string(),
        "version": fit.version,
        "plays": plays,
        "presets": presets,
        "input_key": fit.input_key,
        "timings": fit.timings,
    })
}

/// The inputs of the `save` case, owned so a `NewFit` can borrow them.
struct SaveInputs {
    when: NaiveDateTime,
    plays: Vec<FitPlay>,
    presets: IndexMap<String, Option<SavedPreset>>,
    input_key: Option<String>,
    timings: Option<Vec<Value>>,
}

impl SaveInputs {
    fn from_args(args: &Value) -> Result<Self, Box<dyn Error>> {
        let strings = |value: &Value| -> Vec<String> {
            value
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|item| item.as_str().map(str::to_owned))
                .collect()
        };
        let plays = args["plays"]
            .as_array()
            .ok_or("plays is no list")?
            .iter()
            .map(|play| FitPlay {
                key: play["key"].as_str().unwrap_or_default().to_owned(),
                logs: strings(&play["logs"]),
            })
            .collect();
        let mut presets = IndexMap::new();
        for (name, preset) in args["presets"].as_object().ok_or("presets is no object")? {
            let saved = match preset {
                Value::Null => None,
                _ => Some(SavedPreset {
                    params: preset["params"].as_object().cloned().ok_or("params is no object")?,
                    // a null metric is a NaN one
                    metrics: preset["metrics"]
                        .as_object()
                        .ok_or("metrics is no object")?
                        .iter()
                        .map(|(key, value)| (key.clone(), value.as_f64().unwrap_or(f64::NAN)))
                        .collect(),
                    notes: strings(&preset["notes"]),
                }),
            };
            presets.insert(name.clone(), saved);
        }
        Ok(Self {
            when: NaiveDateTime::parse_from_str(args["when"].as_str().ok_or("no when")?, "%Y-%m-%dT%H:%M:%S")?,
            plays,
            presets,
            input_key: args["input_key"].as_str().map(str::to_owned),
            timings: args["timings"].as_array().cloned(),
        })
    }

    fn new_fit(&self) -> NewFit<'_> {
        NewFit {
            when: self.when,
            version: "0.2.5",
            plays: &self.plays,
            presets: &self.presets,
            input_key: self.input_key.as_deref(),
            timings: self.timings.as_deref(),
        }
    }
}

fn file_name(path: &Path) -> Option<&str> {
    path.file_name()?.to_str()
}

/// The `save` case's args as a fit, and the case folder's `report.html`.
fn full_fit() -> Result<(SaveInputs, std::path::PathBuf, Value), Box<dyn Error>> {
    let case = load_case("history", "save")?;
    let inputs = SaveInputs::from_args(&case.args)?;
    let report = case.input.ok_or("case has no input")?;
    Ok((inputs, report, case.expected.ok_or("Python raised on this case")?))
}

/// A fits folder holding one file.
fn folder_with(name: &str, content: &str) -> Result<tempfile::TempDir, Box<dyn Error>> {
    let dir = tempfile::tempdir()?;
    fs::write(dir.path().join(name), content)?;
    Ok(dir)
}

#[test]
fn load_fits_should_match_python() -> TestResult {
    let case = load_case("history", "load")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let fits = load_fits(&case.input.ok_or("case has no input")?);
    let latest: BTreeMap<_, _> = latest_presets(&fits)
        .into_iter()
        .map(|(name, (_, fit))| (name, file_name(&fit.path)))
        .collect();
    let actual = json!({
        "fits": fits.iter().map(fit_value).collect::<Vec<_>>(),
        "latest": latest,
        "labels": fits.iter().map(Fit::when_label).collect::<Vec<_>>(),
    });
    assert_oracle(&actual, &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn load_fits_should_be_empty_when_the_folder_is_missing() -> TestResult {
    let dir = tempfile::tempdir()?;
    assert!(load_fits(&dir.path().join("fits")).is_empty());
    Ok(())
}

#[test]
fn latest_presets_should_pick_the_newest_fit_per_preset() -> TestResult {
    let case = load_case("history", "load")?;
    let fits = load_fits(&case.input.ok_or("case has no input")?);
    let latest = latest_presets(&fits);
    let from = |name: &str| latest.get(name).and_then(|(_, fit)| file_name(&fit.path));
    // `partial` fitted balanced and left responsive out, so responsive comes from the older `full`. Of the two fits
    // of the same second, `-2` sorts before `.json` (`-` is below `.`), so the plain name counts as the later one.
    assert_eq!(from("balanced"), Some("2026-12-25_103000.json"));
    assert_eq!(from("responsive"), Some("2026-12-24_090000.json"));
    assert_eq!(from("stable"), Some("2026-12-24_090000.json"));
    assert!(latest.keys().copied().eq(PRESET_NAMES));
    Ok(())
}

#[test]
fn load_fits_should_skip_a_when_with_an_offset() -> TestResult {
    // Python reads it; the tool never writes one
    let dir = folder_with("a.json", r#"{"when": "2026-12-24T09:00:00+02:00", "presets": {}}"#)?;
    assert!(load_fits(dir.path()).is_empty());
    Ok(())
}

#[test]
fn load_fits_should_read_when_with_a_space_or_only_a_date() -> TestResult {
    let dir = folder_with("a.json", r#"{"when": "2026-12-24 09:00:00.5", "presets": {}}"#)?;
    fs::write(dir.path().join("b.json"), r#"{"when": "2026-12-23", "presets": {}}"#)?;
    let labels: Vec<String> = load_fits(dir.path()).iter().map(Fit::when_label).collect();
    assert_eq!(labels, ["2026-12-23 00:00", "2026-12-24 09:00"]);
    Ok(())
}

#[test]
fn load_fits_should_skip_a_fit_python_would_crash_on() -> TestResult {
    // Python lists these and then fails in as_presets; Rust leaves them out
    for presets in [
        r#"{"balanced": 5}"#,
        r#"{"balanced": [1]}"#,
        r#"{"balanced": {"params": [1]}}"#,
        r#"{"balanced": {"params": {}, "metrics": [1]}}"#,
    ] {
        let dir = folder_with(
            "a.json",
            &format!(r#"{{"when": "2026-12-24T09:00:00", "presets": {presets}}}"#),
        )?;
        assert!(load_fits(dir.path()).is_empty(), "{presets}");
    }
    Ok(())
}

#[test]
fn load_fits_should_read_a_preset_without_params_as_not_fitted() -> TestResult {
    let dir = folder_with(
        "a.json",
        r#"{"when": "2026-12-24T09:00:00", "presets": {"balanced": {"metrics": {}}}}"#,
    )?;
    let fits = load_fits(dir.path());
    assert_eq!(fits.first().map(|fit| fit.presets.get("balanced")), Some(Some(&None)));
    Ok(())
}

#[test]
fn save_fit_should_write_what_python_writes() -> TestResult {
    let (inputs, report, expected) = full_fit()?;
    let dir = tempfile::tempdir()?;
    let path = save_fit(dir.path(), &inputs.new_fit(), Some(&report))?;
    let actual = json!({
        "file_name": file_name(&path),
        "doc": serde_json::from_slice::<Value>(&fs::read(&path)?)?,
        "text": fs::read_to_string(&path)?,
        "html": fs::read_to_string(path.with_extension("html"))?,
    });
    assert_oracle(&actual, &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn save_fit_should_create_the_folder_and_skip_the_copy_without_a_report() -> TestResult {
    let (inputs, _, _) = full_fit()?;
    let dir = tempfile::tempdir()?;
    let fits = dir.path().join("deep").join("fits");
    let path = save_fit(&fits, &inputs.new_fit(), Some(&dir.path().join("missing.html")))?;
    assert_eq!(file_name(&path), Some("2026-12-24_090000.json"));
    assert!(!path.with_extension("html").exists());
    Ok(())
}

#[test]
fn save_fit_should_not_overwrite_a_fit_from_the_same_second() -> TestResult {
    let (inputs, _, _) = full_fit()?;
    let dir = tempfile::tempdir()?;
    let first = save_fit(dir.path(), &inputs.new_fit(), None)?;
    let before = fs::read(&first)?;
    let second = save_fit(dir.path(), &inputs.new_fit(), None)?;
    let third = save_fit(dir.path(), &inputs.new_fit(), None)?;
    let names = [&first, &second, &third].map(|path| file_name(path).map(str::to_owned));
    assert_eq!(
        names,
        [
            Some("2026-12-24_090000.json".to_owned()),
            Some("2026-12-24_090000-2.json".to_owned()),
            Some("2026-12-24_090000-3.json".to_owned())
        ]
    );
    assert_eq!(fs::read(&first)?, before);
    Ok(())
}

#[test]
fn save_fit_should_write_null_for_a_nan_metric() -> TestResult {
    let (mut inputs, _, _) = full_fit()?;
    for preset in inputs.presets.values_mut().flatten() {
        preset.metrics.insert("lag_fast_ms".into(), f64::NAN);
        preset.metrics.insert("lag_slow_ms".into(), f64::INFINITY);
    }
    let dir = tempfile::tempdir()?;
    let path = save_fit(dir.path(), &inputs.new_fit(), None)?;
    let doc: Value = serde_json::from_slice(&fs::read(&path)?)?;
    assert_eq!(doc["presets"]["balanced"]["metrics"]["lag_fast_ms"], Value::Null);
    assert_eq!(doc["presets"]["balanced"]["metrics"]["lag_slow_ms"], Value::Null);
    Ok(())
}

#[test]
fn save_fit_should_load_back_what_it_wrote() -> TestResult {
    let (inputs, _, _) = full_fit()?;
    let dir = tempfile::tempdir()?;
    save_fit(dir.path(), &inputs.new_fit(), None)?;
    let fits = load_fits(dir.path());
    let fit = fits.first().ok_or("the fit did not load")?;
    assert_eq!(fit.plays, inputs.plays);
    assert_eq!(fit.input_key, inputs.input_key);
    assert_eq!(fit.timings, inputs.timings);
    assert_eq!(fit.version, "0.2.5");
    Ok(())
}
