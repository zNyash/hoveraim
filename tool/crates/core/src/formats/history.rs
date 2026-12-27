//! The tune history in `fits/`, read and written as `analysis/hoveraim/history.py` does.
//!
//! Every tune is saved as `<YYYY-MM-DD_HHMMSS>.json` with a copy of its report next to it. The Python tool (old
//! installs, and `analysis/` until the port is done) reads what this writes, so the JSON keeps its shape and its bytes.

use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};

use chrono::{NaiveDate, NaiveDateTime};
use indexmap::IndexMap;
use serde_json::{Map, Value, json};
use thiserror::Error;

use super::json_ascii::to_python_pretty;

/// The presets a tune makes, in the order `settings.py` lists them.
pub const PRESET_NAMES: [&str; 3] = ["responsive", "balanced", "stable"];

/// What went wrong saving a fit.
#[derive(Debug, Error)]
pub enum HistoryError {
    /// A folder or file could not be created, written or copied.
    #[error("{}: {source}", path.display())]
    Io {
        /// The folder or file.
        path: PathBuf,
        /// What the system said.
        source: io::Error,
    },
}

/// A play a fit was made from.
#[derive(Debug, Clone, PartialEq)]
pub struct FitPlay {
    /// The play's key (a replay's file name, or `tosu:<md5>@<start>`).
    pub key: String,
    /// The `.haim` logs matched to it; empty for fits saved before log names were kept.
    pub logs: Vec<String>,
}

/// One preset of a fit.
#[derive(Debug, Clone, PartialEq)]
pub struct SavedPreset {
    /// The filter parameters as saved. Old fits hold partial or differently shaped ones, so they stay JSON.
    pub params: Map<String, Value>,
    /// What the fit measured; `null` (a metric that was NaN) reads as NaN.
    pub metrics: IndexMap<String, f64>,
    /// Why braking or stream steadiness is off, one line each; empty for fits from before notes.
    pub notes: Vec<String>,
}

/// A fit read from `fits/`.
#[derive(Debug, Clone, PartialEq)]
pub struct Fit {
    /// The file it was read from.
    pub path: PathBuf,
    /// When the tune was saved (local time, no zone).
    pub when: NaiveDateTime,
    /// The tool version that saved it (a git hash for fits from the Python tool).
    pub version: String,
    /// The plays it was made from.
    pub plays: Vec<FitPlay>,
    /// Each preset it holds, in file order; `None` for a preset that was not fitted.
    pub presets: IndexMap<String, Option<SavedPreset>>,
    /// The tune's input key, which lets an unchanged tune be shown again without running it.
    pub input_key: Option<String>,
    /// Wall-clock seconds, simulator passes and plays per fit phase.
    pub timings: Option<Vec<Value>>,
}

impl Fit {
    /// The time as the history lists it: `2026-12-24 09:00`.
    pub fn when_label(&self) -> String {
        self.when.format("%Y-%m-%d %H:%M").to_string()
    }
}

/// A fit to save.
#[derive(Debug, Clone)]
pub struct NewFit<'a> {
    /// When the tune ran; names the file, to the second.
    pub when: NaiveDateTime,
    /// The tool version, written as is.
    pub version: &'a str,
    /// The plays it was made from.
    pub plays: &'a [FitPlay],
    /// The presets to save: only those the tune made, `None` for one it could not fit.
    pub presets: &'a IndexMap<String, Option<SavedPreset>>,
    /// The tune's input key.
    pub input_key: Option<&'a str>,
    /// The timings per fit phase.
    pub timings: Option<&'a [Value]>,
}

/// Write the fit to a new `<when>.json` in `fits_dir` (made if missing) and, when `report_html` is a file, copy it
/// next to it as `.html`. A fit from the same second gets `-2`, `-3` and so on: a file that exists is never
/// rewritten. A NaN metric is written as `null`. Returns the JSON file's path.
///
/// Python writes CRLF line ends on Windows and this writes LF, which both readers accept.
pub fn save_fit(fits_dir: &Path, fit: &NewFit<'_>, report_html: Option<&Path>) -> Result<PathBuf, HistoryError> {
    fs::create_dir_all(fits_dir).map_err(io_error(fits_dir))?;
    let text = to_python_pretty(&fit_json(fit));
    let stem = fit.when.format("%Y-%m-%d_%H%M%S").to_string();
    let mut number = 1;
    let path = loop {
        let name = if number == 1 {
            format!("{stem}.json")
        } else {
            format!("{stem}-{number}.json")
        };
        let path = fits_dir.join(name);
        // create_new, so a second hoveraim saving in the same second cannot overwrite this one's file
        match OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(mut file) => {
                if let Err(source) = file.write_all(text.as_bytes()) {
                    drop(fs::remove_file(&path)); // a half-written file of ours; nothing else can be in it
                    return Err(HistoryError::Io { path, source });
                }
                break path;
            }
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists => number += 1,
            Err(source) => return Err(HistoryError::Io { path, source }),
        }
    };
    if let Some(report) = report_html.filter(|report| report.is_file()) {
        fs::copy(report, path.with_extension("html")).map_err(io_error(report))?;
    }
    Ok(path)
}

/// Every readable fit in `fits_dir`, oldest first; a missing folder gives none.
///
/// A file is skipped when it is not JSON, has no `when` that parses (`2026-12-24T09:00:00`, the same with a space or
/// without the time; one with a zone offset is skipped), or has `presets` that are not an object. A fit that holds
/// something Python would later crash on (a preset that is neither `null` nor an object, `params` or `metrics` that
/// are not objects) is skipped too, where Python would still list it. Old fits load: plain-string plays, no
/// `notes`, extra keys ignored.
pub fn load_fits(fits_dir: &Path) -> Vec<Fit> {
    let Ok(entries) = fs::read_dir(fits_dir) else {
        return Vec::new();
    };
    let mut paths: Vec<PathBuf> = entries
        .filter_map(Result::ok)
        .map(|entry| entry.path())
        .filter(|path| path.extension().is_some_and(|extension| extension == "json"))
        .collect();
    paths.sort();
    let mut fits: Vec<Fit> = paths.into_iter().filter_map(read_fit).collect();
    // stable, so fits of the same time stay in file-name order, as Python's sort does
    fits.sort_by_key(|fit| fit.when);
    fits
}

/// For each preset, in [`PRESET_NAMES`] order, the newest fit that has it, with its saved preset. A tune of some
/// presets saves only those, so the others come from older fits; a preset no fit has is absent.
///
/// `fits` is [`load_fits`]'s list, oldest first.
pub fn latest_presets(fits: &[Fit]) -> IndexMap<&'static str, (&SavedPreset, &Fit)> {
    PRESET_NAMES
        .into_iter()
        .filter_map(|name| {
            let (preset, fit) = fits
                .iter()
                .rev()
                .find_map(|fit| Some((fit.presets.get(name)?.as_ref()?, fit)))?;
            Some((name, (preset, fit)))
        })
        .collect()
}

fn io_error(path: &Path) -> impl FnOnce(io::Error) -> HistoryError {
    move |source| HistoryError::Io {
        path: path.to_path_buf(),
        source,
    }
}

fn fit_json(fit: &NewFit<'_>) -> Value {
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
    let mut doc = json!({
        "when": fit.when.format("%Y-%m-%dT%H:%M:%S").to_string(),
        "version": fit.version,
        "plays": plays,
        "presets": presets,
    });
    if let Some(key) = fit.input_key {
        doc["input_key"] = json!(key);
    }
    if let Some(timings) = fit.timings {
        doc["timings"] = json!(timings);
    }
    doc
}

fn read_fit(path: PathBuf) -> Option<Fit> {
    let doc: Value = serde_json::from_slice(&fs::read(&path).ok()?).ok()?;
    let when = parse_when(doc.get("when")?.as_str()?)?;
    let mut presets = IndexMap::new();
    for (name, value) in doc.get("presets")?.as_object()? {
        let preset = match value {
            Value::Null => None,
            Value::Object(fields) => read_preset(fields)?,
            _ => return None,
        };
        presets.insert(name.clone(), preset);
    }
    Some(Fit {
        path,
        when,
        version: doc
            .get("version")
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_owned(),
        plays: read_plays(doc.get("plays")),
        presets,
        input_key: doc.get("input_key").and_then(Value::as_str).map(str::to_owned),
        timings: doc.get("timings").and_then(Value::as_array).cloned(),
    })
}

/// `None` when the preset holds something Python would crash on; `Some(None)` when it has no params, which Python
/// reads as a preset that was not fitted.
fn read_preset(fields: &Map<String, Value>) -> Option<Option<SavedPreset>> {
    let params = match fields.get("params") {
        None | Some(Value::Null) => return Some(None),
        Some(Value::Object(params)) => params.clone(),
        Some(_) => return None,
    };
    let metrics = match fields.get("metrics") {
        None | Some(Value::Null) => IndexMap::new(),
        // a value that is not a number is left out; null is a NaN metric
        Some(Value::Object(metrics)) => metrics
            .iter()
            .filter_map(|(name, value)| match value {
                Value::Null => Some((name.clone(), f64::NAN)),
                other => Some((name.clone(), other.as_f64()?)),
            })
            .collect(),
        Some(_) => return None,
    };
    Some(Some(SavedPreset {
        params,
        metrics,
        notes: read_strings(fields.get("notes")),
    }))
}

/// Plays as `{"key", "logs"}` objects or, in old fits, plain keys; anything else is left out.
fn read_plays(plays: Option<&Value>) -> Vec<FitPlay> {
    let items = plays.and_then(Value::as_array).map_or(&[][..], Vec::as_slice);
    items
        .iter()
        .filter_map(|play| match play {
            Value::String(key) => Some(FitPlay {
                key: key.clone(),
                logs: Vec::new(),
            }),
            Value::Object(fields) => Some(FitPlay {
                key: fields.get("key")?.as_str()?.to_owned(),
                logs: read_strings(fields.get("logs")),
            }),
            _ => None,
        })
        .collect()
}

/// The strings of a JSON list; none when it is not a list, and anything in it that is not a string is left out.
fn read_strings(list: Option<&Value>) -> Vec<String> {
    let items = list.and_then(Value::as_array).map_or(&[][..], Vec::as_slice);
    items.iter().filter_map(Value::as_str).map(str::to_owned).collect()
}

/// The zone-less forms of ISO 8601 the tool writes and Python's `fromisoformat` reads.
fn parse_when(text: &str) -> Option<NaiveDateTime> {
    ["%Y-%m-%dT%H:%M:%S%.f", "%Y-%m-%d %H:%M:%S%.f"]
        .iter()
        .find_map(|format| NaiveDateTime::parse_from_str(text, format).ok())
        .or_else(|| NaiveDate::parse_from_str(text, "%Y-%m-%d").ok()?.and_hms_opt(0, 0, 0))
}
