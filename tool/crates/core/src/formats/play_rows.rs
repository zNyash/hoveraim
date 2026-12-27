//! tosu play records, `plays/tosu-YYYY-MM-DD.jsonl`: written as `PlayWriter` in `analysis/hoveraim/recorder.py` does,
//! read as `analysis/hoveraim/tosu.py` does.

use std::fs::{self, File, OpenOptions};
use std::io::{self, BufWriter, Write};
use std::path::{Path, PathBuf};

use chrono::DateTime;
use serde::{Deserialize, Deserializer, Serialize};
use serde_json::Serializer;
use serde_json::ser::Formatter;

/// tosu's state number while a play is running.
pub const STATE_PLAYING: i64 = 2;

/// One recorded tosu message; the field order is the key order Python writes.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PlayRow {
    /// Wall clock when the message arrived, in Unix seconds.
    pub t: f64,
    /// tosu's state number (2 is playing).
    pub state: i64,
    /// MD5 of the beatmap; empty when tosu sends none.
    pub md5: String,
    /// Position in the song, in milliseconds.
    pub live: f64,
    /// Mod bits of the play.
    pub mods: i64,
    /// Playback rate the mods give.
    #[serde(default = "one", deserialize_with = "rate_or_one")]
    pub rate: f64,
    /// Whether the play has failed.
    pub failed: bool,
    /// Whether the game is paused.
    pub paused: bool,
    /// Game mode number.
    pub mode: i64,
    /// Name of the player; empty when tosu sends none.
    #[serde(default)]
    pub player: String,
    /// Counts of 300, 100, 50 and misses, when tosu sends them.
    #[serde(skip_serializing_if = "Option::is_none", default)]
    pub hits: Option<[i64; 4]>,
    /// Accuracy in percent, when tosu sends it.
    #[serde(skip_serializing_if = "Option::is_none", default)]
    pub acc: Option<f64>,
    /// Unstable rate, when tosu sends it.
    #[serde(skip_serializing_if = "Option::is_none", default)]
    pub ur: Option<f64>,
    /// Highest combo, when tosu sends it.
    #[serde(skip_serializing_if = "Option::is_none", default)]
    pub combo: Option<i64>,
}

/// Serde default for `rate`.
fn one() -> f64 {
    1.0
}

/// Python reads the rate as `row.get("rate") or 1.0`, so `null` and `0` mean 1.
fn rate_or_one<'de, D: Deserializer<'de>>(deserializer: D) -> Result<f64, D::Error> {
    let rate = Option::<f64>::deserialize(deserializer)?;
    Ok(rate.filter(|rate| *rate != 0.0).unwrap_or(1.0))
}

/// Writes strings as `json.dumps` does by default: every non-ASCII character as `\uXXXX` (a surrogate pair above
/// the BMP), so Python's `splitlines()` never meets U+0085, U+2028 or U+2029 inside a row.
struct AsciiFormatter;

impl Formatter for AsciiFormatter {
    fn write_string_fragment<W: ?Sized + Write>(&mut self, writer: &mut W, fragment: &str) -> io::Result<()> {
        let mut start = 0;
        for (index, c) in fragment.char_indices().filter(|(_, c)| !c.is_ascii()) {
            writer.write_all(&fragment.as_bytes()[start..index])?;
            for unit in c.encode_utf16(&mut [0; 2]) {
                write!(writer, "\\u{unit:04x}")?;
            }
            start = index + c.len_utf8();
        }
        writer.write_all(&fragment.as_bytes()[start..])
    }
}

/// Read a day file; bytes that are not UTF-8 become U+FFFD.
///
/// Lines that are not JSON are skipped, and so are rows without every field `tosu.py` needs (`t`, `state`, `md5`,
/// `live`, `mods`, `mode`, `failed`, `paused`), where Python would crash on them later.
pub fn read_play_rows(path: &Path) -> io::Result<Vec<PlayRow>> {
    let bytes = fs::read(path)?;
    Ok(String::from_utf8_lossy(&bytes)
        .lines()
        .filter_map(|line| serde_json::from_str(line).ok())
        .collect())
}

/// The name of the day file a row at `t` (Unix seconds) goes to, by its UTC day; `None` when `t` is no date.
pub fn day_file_name(t: f64) -> Option<String> {
    // Python rounds to whole microseconds before taking the day.
    let micros = (t * 1e6).round_ties_even();
    // `as` saturates and turns NaN into 0, so check the range first.
    if !micros.is_finite() || micros.abs() > i64::MAX as f64 {
        return None;
    }
    let day = DateTime::from_timestamp_micros(micros as i64)?.format("%Y-%m-%d");
    Some(format!("tosu-{day}.jsonl"))
}

/// The day file being appended to.
struct OpenDay {
    name: String,
    out: BufWriter<File>,
}

/// Appends rows to the day files in a folder: rows while playing, plus every change of state.
///
/// Dropping it flushes what is buffered (errors are lost, as `BufWriter` does).
pub struct PlayWriter {
    dir: PathBuf,
    open: Option<OpenDay>,
    last_state: Option<i64>,
}

impl PlayWriter {
    /// A writer for `dir`; the folder is created with the first row written.
    pub fn new(dir: &Path) -> Self {
        Self {
            dir: dir.to_path_buf(),
            open: None,
            last_state: None,
        }
    }

    /// Write `row` to the file of its UTC day, unless it is neither a play row nor a change of state.
    ///
    /// A change of state is flushed at once; play rows wait in the buffer.
    pub fn write(&mut self, row: &PlayRow) -> io::Result<()> {
        let changed = self.last_state != Some(row.state);
        self.last_state = Some(row.state);
        if row.state != STATE_PLAYING && !changed {
            return Ok(());
        }
        let name =
            day_file_name(row.t).ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "time is not a date"))?;
        if self.open.as_ref().map(|open| &open.name) != Some(&name) {
            self.close()?;
            fs::create_dir_all(&self.dir)?;
            let file = OpenOptions::new()
                .append(true)
                .create(true)
                .open(self.dir.join(&name))?;
            self.open = Some(OpenDay {
                name,
                out: BufWriter::new(file),
            });
        }
        if let Some(open) = &mut self.open {
            row.serialize(&mut Serializer::with_formatter(&mut open.out, AsciiFormatter))?;
            open.out.write_all(b"\n")?;
            if changed {
                open.out.flush()?;
            }
        }
        Ok(())
    }

    /// Close the open file and forget the last state, as after tosu reconnects: the next row counts as a change.
    pub fn reset(&mut self) {
        self.open = None;
        self.last_state = None;
    }

    /// Flush and close the open file.
    fn close(&mut self) -> io::Result<()> {
        match self.open.take() {
            Some(mut open) => open.out.flush(),
            None => Ok(()),
        }
    }
}
