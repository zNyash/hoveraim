//! osu! stable replays (`.osr`), read as `analysis/hoveraim/osr.py` does.

use std::fs;
use std::io::Cursor;
use std::path::{Path, PathBuf};

use chrono::{DateTime, NaiveDate, TimeDelta, Utc};

use super::bytes::{ByteReader, Truncated};

/// `w` of the frame stable appends to mark the end of the data; it carries no cursor position.
pub const SEED_FRAME: f64 = -12345.0;

/// .NET ticks (`end_utc`) and Windows FILETIMEs (file names) both count 100 ns units; this many make a microsecond.
const TICKS_PER_MICROSECOND: i64 = 10;

/// One cursor sample.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Frame {
    /// Song time in milliseconds (the running sum of the frames' time deltas).
    pub song_ms: f64,
    /// Cursor x in osu! pixels.
    pub x: f64,
    /// Cursor y in osu! pixels.
    pub y: f64,
    /// Pressed keys, as the bit set osu! writes.
    pub keys: i64,
}

/// A parsed replay.
#[derive(Debug, Clone, PartialEq)]
pub struct Replay {
    /// Game mode (0 is osu!standard).
    pub mode: u8,
    /// Game version that wrote the replay.
    pub version: i32,
    /// MD5 of the beatmap file; empty when the replay carries none.
    pub beatmap_md5: String,
    /// Player name; empty when the replay carries none.
    pub player: String,
    /// Mods bit set.
    pub mods: i32,
    /// When the play ended.
    pub end_utc: DateTime<Utc>,
    /// Cursor samples from the first song-time frame on.
    pub frames: Vec<Frame>,
    /// Hit counts: 300, 100, 50, miss.
    pub counts: [u16; 4],
    /// Highest combo.
    pub max_combo: u16,
}

impl Replay {
    /// osu!'s accuracy in `0..=1`; NaN when there are no hits.
    pub fn accuracy(&self) -> f64 {
        let [c300, c100, c50, miss] = self.counts.map(u32::from);
        let total = c300 + c100 + c50 + miss;
        if total == 0 {
            return f64::NAN;
        }
        f64::from(300 * c300 + 100 * c100 + 50 * c50) / f64::from(300 * total)
    }

    /// Song time of the last frame; 0 with no frames.
    pub fn song_length_ms(&self) -> f64 {
        self.frames.last().map_or(0.0, |frame| frame.song_ms)
    }

    /// `end_utc` as seconds since the Unix epoch.
    pub fn end_unix_s(&self) -> f64 {
        self.end_utc.timestamp_micros() as f64 / 1e6
    }
}

/// Why a replay could not be read.
#[derive(Debug, thiserror::Error)]
pub enum OsrError {
    /// The file could not be read.
    #[error("{}: {source}", path.display())]
    Io {
        /// File that failed.
        path: PathBuf,
        /// Underlying error.
        source: std::io::Error,
    },
    /// The data ends before a field does.
    #[error("replay ends unexpectedly at byte {at}")]
    Truncated {
        /// Offset where the failed read started.
        at: usize,
    },
    /// The compressed frames could not be decoded.
    #[error("cannot decompress the frames: {0}")]
    Lzma(String),
    /// The decompressed frames are not UTF-8.
    #[error("the frames are not valid UTF-8")]
    NotUtf8,
    /// A frame is not `w|x|y|keys`.
    #[error("bad frame {index}: {text:?}")]
    BadFrame {
        /// Position among the comma-separated parts.
        index: usize,
        /// The part as written.
        text: String,
    },
    /// The end time does not fit a date.
    #[error("end time out of range: {ticks} ticks")]
    BadTimestamp {
        /// Ticks as stored in the replay.
        ticks: i64,
    },
    /// The file name is not `<md5>-<FILETIME>.osr`.
    #[error("{}: not named <md5>-<FILETIME>.osr", path.display())]
    BadFileName {
        /// Path that failed.
        path: PathBuf,
    },
}

impl From<Truncated> for OsrError {
    fn from(error: Truncated) -> Self {
        Self::Truncated { at: error.at }
    }
}

/// Read a replay from disk.
pub fn read_osr(path: &Path) -> Result<Replay, OsrError> {
    let bytes = fs::read(path).map_err(|source| OsrError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    parse_osr(&bytes)
}

/// Parse the bytes of a replay.
pub fn parse_osr(bytes: &[u8]) -> Result<Replay, OsrError> {
    let mut reader = ByteReader::new(bytes);
    let mode = reader.u8()?;
    let version = reader.i32()?;
    let beatmap_md5 = reader.osu_string()?.unwrap_or_default();
    let player = reader.osu_string()?.unwrap_or_default();
    reader.osu_string()?; // replay md5
    let c300 = reader.u16()?;
    let c100 = reader.u16()?;
    let c50 = reader.u16()?;
    reader.skip(4)?; // geki, katu
    let miss = reader.u16()?;
    reader.i32()?; // score
    let max_combo = reader.u16()?;
    reader.u8()?; // perfect
    let mods = reader.i32()?;
    reader.osu_string()?; // life bar
    let ticks = reader.i64()?;
    let data_len = reader.i32()?;

    let text = match usize::try_from(data_len) {
        Ok(len) if len > 0 => decompress(reader.bytes(len)?)?,
        _ => String::new(),
    };
    Ok(Replay {
        mode,
        version,
        beatmap_md5,
        player,
        mods,
        end_utc: ticks_to_utc(ticks, NaiveDate::from_ymd_opt(1, 1, 1))?,
        frames: parse_frames(&text)?,
        counts: [c300, c100, c50, miss],
        max_combo,
    })
}

/// The date of `<md5>-<FILETIME>.osr` (the `Data/r/` names), as `osr.filetime_from_name`.
pub fn filetime_from_name(path: &Path) -> Result<DateTime<Utc>, OsrError> {
    let bad_name = || OsrError::BadFileName {
        path: path.to_path_buf(),
    };
    let stem = path.file_stem().and_then(|stem| stem.to_str()).ok_or_else(bad_name)?;
    let (_md5, ticks) = stem.rsplit_once('-').ok_or_else(bad_name)?;
    let ticks = ticks.parse::<i64>().map_err(|_| bad_name())?;
    ticks_to_utc(ticks, NaiveDate::from_ymd_opt(1601, 1, 1))
}

/// `epoch` plus `ticks` of 100 ns, rounded down to the microsecond as Python's `timedelta` does.
fn ticks_to_utc(ticks: i64, epoch: Option<NaiveDate>) -> Result<DateTime<Utc>, OsrError> {
    let out_of_range = OsrError::BadTimestamp { ticks };
    let micros = TimeDelta::microseconds(ticks.div_euclid(TICKS_PER_MICROSECOND));
    epoch
        .and_then(|date| date.and_hms_opt(0, 0, 0))
        .and_then(|midnight| midnight.checked_add_signed(micros))
        .map(|naive| naive.and_utc())
        .ok_or(out_of_range)
}

/// LZMA "alone" data (13-byte header, then the stream) to text.
fn decompress(data: &[u8]) -> Result<String, OsrError> {
    let mut out = Vec::new();
    lzma_rs::lzma_decompress(&mut Cursor::new(data), &mut out).map_err(|error| OsrError::Lzma(error.to_string()))?;
    String::from_utf8(out).map_err(|_| OsrError::NotUtf8)
}

/// Frames as `osr._parse_frames`: `w|x|y|keys` parts separated by commas.
///
/// The seed frame is skipped. Stable writes setup frames first, then one with a negative `w` that rewinds to
/// song time; that one is the first kept, and `song_ms` is the running sum of every `w`.
fn parse_frames(text: &str) -> Result<Vec<Frame>, OsrError> {
    let mut frames = Vec::new();
    let mut song_ms = 0.0;
    let mut started = false;
    for (index, part) in text.split(',').enumerate().filter(|(_, part)| !part.is_empty()) {
        let bad_frame = || OsrError::BadFrame {
            index,
            text: part.to_owned(),
        };
        let fields: [&str; 4] = part
            .split('|')
            .collect::<Vec<_>>()
            .try_into()
            .map_err(|_| bad_frame())?;
        let [w, x, y, keys] = fields;
        let w: f64 = w.parse().map_err(|_| bad_frame())?;
        if w == SEED_FRAME {
            continue;
        }
        song_ms += w;
        if !started {
            if w >= 0.0 {
                continue;
            }
            started = true;
        }
        frames.push(Frame {
            song_ms,
            x: x.parse().map_err(|_| bad_frame())?,
            y: y.parse().map_err(|_| bad_frame())?,
            keys: keys.parse().map_err(|_| bad_frame())?,
        });
    }
    Ok(frames)
}
