//! HoverAim pen logs (`.haim`, version 1; layout in `docs/log-format.md`), read as `analysis/hoveraim/haimlog.py` does.

use std::fs;
use std::path::{Path, PathBuf};

use serde::Deserialize;

/// Flag bit of records written by the filter (its output), as opposed to the raw tablet reports.
pub const FILTERED: u8 = 128;
/// .NET ticks (100 ns since 0001-01-01) at 1970-01-01 UTC.
pub const UNIX_EPOCH_TICKS: i64 = 621_355_968_000_000_000;
/// Longest break, in seconds, that still joins two session files into one track.
pub const JOIN_GAP_S: f64 = 600.0;

const MAGIC: &[u8; 4] = b"HAIM";
const PREAMBLE_LEN: usize = 10;
const RECORD_LEN: usize = 20;
const TICKS_PER_S: f64 = 10_000_000.0;

/// The JSON header of a log; the Logger always writes every field but `FilterParamsJson`.
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(rename_all = "PascalCase")]
pub struct LogHeader {
    /// Header schema version.
    pub version: i32,
    /// Name of the tablet that was reporting when the file started.
    pub tablet_name: String,
    /// Digitizer width in millimetres.
    pub digitizer_width_mm: f64,
    /// Digitizer height in millimetres.
    pub digitizer_height_mm: f64,
    /// Largest x the digitizer reports, in tablet units.
    pub digitizer_max_x: f64,
    /// Largest y the digitizer reports, in tablet units.
    pub digitizer_max_y: f64,
    /// When the file started, in .NET ticks (UTC).
    pub start_utc_ticks: i64,
    /// OpenTabletDriver's settings at the start, as JSON text.
    pub otd_settings_json: String,
    /// The filter's settings as JSON text; `None` when the filter was off.
    #[serde(default)]
    pub filter_params_json: Option<String>,
}

/// Pen records as columns; every vector has the same length.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct PenRecords {
    /// UTC seconds since the Unix epoch.
    pub t: Vec<f64>,
    /// Tablet units.
    pub x: Vec<f32>,
    /// Tablet units.
    pub y: Vec<f32>,
    /// Pen pressure.
    pub pressure: Vec<u16>,
    /// Bit flags (1 near proximity, 2 tip, 4 button 1, 8 button 2, 128 filtered output).
    pub flags: Vec<u8>,
    /// Hover distance; 255 when unknown.
    pub hover: Vec<u8>,
}

impl PenRecords {
    fn push(&mut self, record: &[u8; RECORD_LEN]) {
        let ticks = i64::from_le_bytes(array_at(record, 0));
        // Wraps like numpy's int64 subtraction, so a corrupt timestamp cannot panic.
        self.t.push(ticks.wrapping_sub(UNIX_EPOCH_TICKS) as f64 / TICKS_PER_S);
        self.x.push(f32::from_le_bytes(array_at(record, 8)));
        self.y.push(f32::from_le_bytes(array_at(record, 12)));
        self.pressure.push(u16::from_le_bytes(array_at(record, 16)));
        self.flags.push(record[18]);
        self.hover.push(record[19]);
    }

    fn append(&mut self, mut other: PenRecords) {
        self.t.append(&mut other.t);
        self.x.append(&mut other.x);
        self.y.append(&mut other.y);
        self.pressure.append(&mut other.pressure);
        self.flags.append(&mut other.flags);
        self.hover.append(&mut other.hover);
    }
}

/// A parsed log, or several session files joined into one track.
#[derive(Debug, Clone, PartialEq)]
pub struct HaimLog {
    /// The first file of the track.
    pub path: PathBuf,
    /// Every file joined into this track.
    pub paths: Vec<PathBuf>,
    /// Header of the first file.
    pub header: LogHeader,
    /// Records the Logger wrote before any filter.
    pub raw: PenRecords,
    /// Records the filter wrote (flag 128).
    pub filtered: PenRecords,
}

impl HaimLog {
    /// First and last raw timestamp; `(0.0, 0.0)` when there are no raw records.
    pub fn span(&self) -> (f64, f64) {
        match (self.raw.t.first(), self.raw.t.last()) {
            (Some(&first), Some(&last)) => (first, last),
            _ => (0.0, 0.0),
        }
    }

    /// Whether `next` carries on this track: same tablet and OTD settings, starting within `max_gap_s` after the end.
    fn continues_with(&self, next: &HaimLog, max_gap_s: f64) -> bool {
        let gap = next.span().0 - self.span().1;
        self.header.otd_settings_json == next.header.otd_settings_json
            && self.header.tablet_name == next.header.tablet_name
            && (0.0..=max_gap_s).contains(&gap)
    }
}

/// Why a `.haim` file could not be read.
#[derive(Debug, thiserror::Error)]
pub enum HaimError {
    /// The file could not be read.
    #[error("{}: {source}", path.display())]
    Io {
        /// File that failed.
        path: PathBuf,
        /// Underlying error.
        source: std::io::Error,
    },
    /// The file does not start with `HAIM`.
    #[error("{}: not a HoverAim log", path.display())]
    NotALog {
        /// File that failed.
        path: PathBuf,
    },
    /// The file ends before the header does.
    #[error("{}: truncated header", path.display())]
    TruncatedHeader {
        /// File that failed.
        path: PathBuf,
    },
    /// Only version 1 is known.
    #[error("{}: unsupported log version {version}", path.display())]
    UnsupportedVersion {
        /// File that failed.
        path: PathBuf,
        /// Version the file declares.
        version: u16,
    },
    /// The header is not the JSON the Logger writes.
    #[error("{}: bad header: {source}", path.display())]
    BadHeader {
        /// File that failed.
        path: PathBuf,
        /// Underlying error.
        source: serde_json::Error,
    },
}

/// Read a log from disk. Works on a log the Logger is still writing: Rust opens files with shared access on Windows.
pub fn read_haim(path: &Path) -> Result<HaimLog, HaimError> {
    let bytes = fs::read(path).map_err(|source| HaimError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    parse_haim(path, &bytes)
}

/// Parse the bytes of a log; `path` only labels the result and errors. A partial last record is ignored.
pub fn parse_haim(path: &Path, bytes: &[u8]) -> Result<HaimLog, HaimError> {
    let fail = |build: fn(PathBuf) -> HaimError| build(path.to_path_buf());
    // Same order of checks as haimlog.py, so the same file gives the same error.
    if !bytes.starts_with(MAGIC) {
        return Err(fail(|path| HaimError::NotALog { path }));
    }
    if bytes.len() < PREAMBLE_LEN {
        return Err(fail(|path| HaimError::TruncatedHeader { path }));
    }
    let version = u16::from_le_bytes(array_at(bytes, 4));
    let header_len = u32::from_le_bytes(array_at(bytes, 6)) as usize;
    let body_start = PREAMBLE_LEN.saturating_add(header_len);
    if bytes.len() < body_start {
        return Err(fail(|path| HaimError::TruncatedHeader { path }));
    }
    if version != 1 {
        return Err(HaimError::UnsupportedVersion {
            path: path.to_path_buf(),
            version,
        });
    }
    let header: LogHeader =
        serde_json::from_slice(&bytes[PREAMBLE_LEN..body_start]).map_err(|source| HaimError::BadHeader {
            path: path.to_path_buf(),
            source,
        })?;

    let mut raw = PenRecords::default();
    let mut filtered = PenRecords::default();
    let (records, _partial) = bytes[body_start..].as_chunks::<RECORD_LEN>();
    for record in records {
        if record[18] & FILTERED != 0 {
            filtered.push(record);
        } else {
            raw.push(record);
        }
    }
    Ok(HaimLog {
        path: path.to_path_buf(),
        paths: vec![path.to_path_buf()],
        header,
        raw,
        filtered,
    })
}

/// Join consecutive session files (a long pen-out-of-range break splits a session) into tracks, as `haimlog.join_tracks`.
///
/// Logs without raw records are dropped; the rest are ordered by start time.
pub fn join_tracks(logs: Vec<HaimLog>, max_gap_s: f64) -> Vec<HaimLog> {
    let mut logs: Vec<HaimLog> = logs.into_iter().filter(|log| !log.raw.t.is_empty()).collect();
    logs.sort_by(|a, b| a.span().0.total_cmp(&b.span().0));
    let mut tracks: Vec<HaimLog> = Vec::new();
    for log in logs {
        match tracks.last_mut() {
            Some(track) if track.continues_with(&log, max_gap_s) => {
                track.paths.extend(log.paths);
                track.raw.append(log.raw);
                track.filtered.append(log.filtered);
            }
            _ => tracks.push(log),
        }
    }
    tracks
}

/// `N` bytes of `bytes` from `at`; callers have checked the length.
fn array_at<const N: usize>(bytes: &[u8], at: usize) -> [u8; N] {
    let mut out = [0; N];
    out.copy_from_slice(&bytes[at..at + N]);
    out
}
