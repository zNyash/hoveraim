//! `.osu` beatmaps and mods, read as `analysis/hoveraim/beatmap.py` does: hit object positions and times plus CS and OD.

use std::fs;
use std::path::{Path, PathBuf};
use std::str::FromStr;

/// Easy mod bit.
pub const MOD_EZ: u32 = 2;
/// Hard Rock mod bit.
pub const MOD_HR: u32 = 16;
/// Double Time mod bit.
pub const MOD_DT: u32 = 64;
/// Half Time mod bit.
pub const MOD_HT: u32 = 256;
/// Nightcore mod bit.
pub const MOD_NC: u32 = 512;

/// Circle size and overall difficulty of a map that does not set them.
const DEFAULT_DIFFICULTY: f64 = 5.0;
/// Height of the playfield, in osu!pixels; Hard Rock flips y around it.
const PLAYFIELD_HEIGHT: f64 = 384.0;

/// What a hit object is; spinners and mania holds are not kept.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HitKind {
    /// A circle (type bit 1).
    Circle,
    /// A slider (type bit 2, without bit 1).
    Slider,
}

/// A hit object at its start position.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct HitObject {
    /// When it starts, in milliseconds.
    pub time_ms: f64,
    /// Horizontal position in osu!pixels.
    pub x: f64,
    /// Vertical position in osu!pixels.
    pub y: f64,
    /// Circle or slider.
    pub kind: HitKind,
}

/// A parsed map.
#[derive(Debug, Clone, PartialEq)]
pub struct Beatmap {
    /// Circles and sliders ordered by time (ties keep their order in the file).
    pub objects: Vec<HitObject>,
    /// Circle size.
    pub cs: f64,
    /// Overall difficulty.
    pub od: f64,
    /// `Title:` from `[Metadata]`; empty when absent.
    pub title: String,
    /// `Version:` (the difficulty name) from `[Metadata]`; empty when absent.
    pub version: String,
}

impl Beatmap {
    /// Circle radius in osu!pixels.
    pub fn radius_osupx(&self) -> f64 {
        54.4 - 4.48 * self.cs
    }
}

/// Why a `.osu` file could not be read.
#[derive(Debug, thiserror::Error)]
pub enum BeatmapError {
    /// The file could not be read.
    #[error("{}: {source}", path.display())]
    Io {
        /// File that failed.
        path: PathBuf,
        /// Underlying error.
        source: std::io::Error,
    },
    /// A value that must be a number is not (or has no `:` to split on), or a kept hit object's time is not finite.
    #[error("line {line}: not a number")]
    BadLine {
        /// One-based line number.
        line: usize,
    },
}

/// Read a `.osu` file; bytes that are not UTF-8 become U+FFFD.
pub fn parse_osu(path: &Path) -> Result<Beatmap, BeatmapError> {
    let bytes = fs::read(path).map_err(|source| BeatmapError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    parse_osu_text(&String::from_utf8_lossy(&bytes))
}

/// Parse the text of a `.osu` file.
///
/// A UTF-8 BOM is kept, as Python's reader does: it makes the first line no section header.
pub fn parse_osu_text(text: &str) -> Result<Beatmap, BeatmapError> {
    let mut section = "";
    let mut map = Beatmap {
        objects: Vec::new(),
        cs: DEFAULT_DIFFICULTY,
        od: DEFAULT_DIFFICULTY,
        title: String::new(),
        version: String::new(),
    };
    for (index, line) in text.lines().enumerate() {
        let line = line.trim();
        let number = index + 1;
        if line.is_empty() || line.starts_with("//") {
            continue;
        }
        if let Some(name) = line.strip_prefix('[').and_then(|rest| rest.strip_suffix(']')) {
            section = name;
            continue;
        }
        match section {
            "Difficulty" if line.starts_with("CircleSize") => map.cs = number_after_colon(line, number)?,
            "Difficulty" if line.starts_with("OverallDifficulty") => map.od = number_after_colon(line, number)?,
            "Metadata" => {
                if let Some(title) = line.strip_prefix("Title:") {
                    map.title = title.trim().to_owned();
                } else if let Some(version) = line.strip_prefix("Version:") {
                    map.version = version.trim().to_owned();
                }
            }
            "HitObjects" => map.objects.extend(hit_object(line, number)?),
            _ => {}
        }
    }
    // Stable, like Python's sort; never reorders equal times. Hit times are finite (see `hit_object`), so the
    // comparison always has an answer.
    map.objects
        .sort_by(|a, b| a.time_ms.partial_cmp(&b.time_ms).unwrap_or(std::cmp::Ordering::Equal));
    Ok(map)
}

/// The number after the first `:` of a `Key:value` line.
fn number_after_colon(line: &str, number: usize) -> Result<f64, BeatmapError> {
    let (_, value) = line.split_once(':').ok_or(BeatmapError::BadLine { line: number })?;
    parse_number(value, number)
}

/// `str::parse` with the surrounding whitespace Python's `float()` and `int()` accept.
fn parse_number<T: FromStr>(text: &str, number: usize) -> Result<T, BeatmapError> {
    text.trim().parse().map_err(|_| BeatmapError::BadLine { line: number })
}

/// A `x,y,time,type,...` line as a circle or slider; short lines, spinners and holds give `None`.
fn hit_object(line: &str, number: usize) -> Result<Option<HitObject>, BeatmapError> {
    let parts: Vec<&str> = line.split(',').collect();
    if parts.len() < 4 {
        return Ok(None);
    }
    let x = parse_number(parts[0], number)?;
    let y = parse_number(parts[1], number)?;
    let time_ms: f64 = parse_number(parts[2], number)?;
    let kind = match parse_number::<i64>(parts[3], number)? {
        flags if flags & 1 != 0 => HitKind::Circle,
        flags if flags & 2 != 0 => HitKind::Slider,
        _ => return Ok(None),
    };
    // "nan" and "inf" parse, but a kept object with such a time has no place in the order.
    if !time_ms.is_finite() {
        return Err(BeatmapError::BadLine { line: number });
    }
    Ok(Some(HitObject { time_ms, x, y, kind }))
}

/// The map as the game plays it under `mods`: Hard Rock first (CS x1.3, OD x1.4, both capped at 10, y flipped), then Easy (both halved).
pub fn apply_mods(map: &Beatmap, mods: u32) -> Beatmap {
    let mut modded = map.clone();
    if mods & MOD_HR != 0 {
        modded.cs = (modded.cs * 1.3).min(10.0);
        modded.od = (modded.od * 1.4).min(10.0);
        for object in &mut modded.objects {
            object.y = PLAYFIELD_HEIGHT - object.y;
        }
    }
    if mods & MOD_EZ != 0 {
        modded.cs *= 0.5;
        modded.od *= 0.5;
    }
    modded
}

/// Playback speed the mods give: 1.5 for DT or NC, else 0.75 for HT, else 1.
pub fn speed_of(mods: u32) -> f64 {
    if mods & (MOD_DT | MOD_NC) != 0 {
        1.5
    } else if mods & MOD_HT != 0 {
        0.75
    } else {
        1.0
    }
}
