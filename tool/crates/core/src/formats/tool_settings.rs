//! HoverAim's own `settings.json`, read and written as `load_settings` and `update_settings` in
//! `analysis/hoveraim/paths.py` do.
//!
//! The plugin (`LogRetention.MaxLogsFrom` reads `max_logs`) and older Python builds share the file, so the whole JSON
//! object is kept: a key this tool does not know survives a save, in its place.

use std::ffi::OsString;
use std::fs;
use std::io;
use std::path::Path;

use serde_json::{Map, Value};

use super::json_ascii::escape_non_ascii;

/// `max_logs` when the file has no usable one.
pub const DEFAULT_MAX_LOGS: u64 = 100;

/// What `apply` recorded about the last preset it wrote.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LastApply {
    /// Name of the preset.
    pub preset: String,
    /// When it was applied, as ISO text.
    pub when: String,
    /// Path of the fit it came from.
    pub fit: String,
}

/// The contents of `settings.json`.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct ToolSettings {
    values: Map<String, Value>,
    /// The file exists but could not be read or parsed; `save` leaves it alone then.
    unreadable: bool,
}

impl ToolSettings {
    /// Read the file; empty when it is missing, unreadable, not JSON or not a JSON object (a UTF-8 BOM is fine).
    ///
    /// Unlike Python, a file that exists but cannot be used is remembered: the getters give defaults, but
    /// [`save`](Self::save) refuses to overwrite it, so a typo in a hand edit does not cost the user their settings.
    pub fn load(path: &Path) -> Self {
        let bytes = match fs::read(path) {
            Ok(bytes) => bytes,
            Err(error) => {
                return Self {
                    unreadable: error.kind() != io::ErrorKind::NotFound,
                    ..Self::default()
                };
            }
        };
        let json = bytes.strip_prefix(b"\xEF\xBB\xBF").unwrap_or(&bytes);
        match serde_json::from_slice(json) {
            Ok(Value::Object(values)) => Self {
                values,
                unreadable: false,
            },
            _ => Self {
                unreadable: true,
                ..Self::default()
            },
        }
    }

    /// Write the file as Python does: folder created, two-space indent, ASCII only, no final newline, and a
    /// `settings.json.tmp` renamed over the old file so a crash never leaves half a file. On Linux the bytes equal
    /// Python's; Python writes CRLF line ends on Windows and this writes LF, which both readers accept.
    ///
    /// Fails without touching the file when [`load`](Self::load) found one it could not use.
    pub fn save(&self, path: &Path) -> io::Result<()> {
        if self.unreadable {
            let message = format!(
                "{} isn't valid JSON, so I left it alone; fix or delete it and try again",
                path.display()
            );
            return Err(io::Error::new(io::ErrorKind::InvalidData, message));
        }
        if let Some(folder) = path.parent() {
            fs::create_dir_all(folder)?;
        }
        let text = escape_non_ascii(&serde_json::to_string_pretty(&self.values)?);
        let mut temp = OsString::from(path);
        temp.push(".tmp");
        fs::write(&temp, text)?;
        fs::rename(&temp, path)
    }

    /// The remembered osu! folder; `None` when it is missing, not a string or blank.
    pub fn osu_dir(&self) -> Option<&str> {
        self.values
            .get("osu_dir")
            .and_then(Value::as_str)
            .filter(|folder| !folder.trim().is_empty())
    }

    /// How many logs to keep: a whole number from 1 to `i32::MAX`, else [`DEFAULT_MAX_LOGS`]. A float such as `5.0`
    /// or a bool does not count, and neither does a larger number, as in the plugin (`TryGetInt32`).
    pub fn max_logs(&self) -> u64 {
        self.values
            .get("max_logs")
            .and_then(Value::as_u64)
            .filter(|count| (1..=i32::MAX as u64).contains(count))
            .unwrap_or(DEFAULT_MAX_LOGS)
    }

    /// Whether to check for updates: only an exact `false` turns it off.
    pub fn auto_update(&self) -> bool {
        self.values.get("auto_update") != Some(&Value::Bool(false))
    }

    /// The last applied preset; `None` when there is none or it has no preset name. A missing or non-text `when` or
    /// `fit` reads as empty.
    pub fn last_apply(&self) -> Option<LastApply> {
        let last = self.values.get("last_apply")?.as_object()?;
        let text = |key: &str| last.get(key).and_then(Value::as_str).unwrap_or_default().to_owned();
        let preset = text("preset");
        (!preset.is_empty()).then(|| LastApply {
            preset,
            when: text("when"),
            fit: text("fit"),
        })
    }

    /// Set a key, which keeps its place if it exists and goes last if new; `None` removes it.
    pub fn set(&mut self, key: &str, value: Option<Value>) {
        match value {
            Some(value) => {
                self.values.insert(key.to_owned(), value);
            }
            None => {
                self.values.shift_remove(key);
            }
        }
    }

    /// Every key, in file order.
    pub fn as_map(&self) -> &Map<String, Value> {
        &self.values
    }
}
