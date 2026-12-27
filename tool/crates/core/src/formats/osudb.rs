//! osu! stable's `osu!.db`, read as `analysis/hoveraim/osudb.py` does: beatmap MD5 to `.osu` path.

use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

use super::bytes::{ByteReader, Truncated};

/// Entries start with their byte size before this version.
const ENTRY_SIZE_UNTIL: i32 = 20_191_106;
/// Before this version AR/CS/HP/OD are single bytes, there are no star ratings and an extra `u16` ends the entry.
const FLOAT_DIFFICULTY_FROM: i32 = 20_140_609;
/// From this version star ratings are 4-byte floats instead of 8-byte doubles.
const FLOAT_STARS_FROM: i32 = 20_250_107;

/// Why `osu!.db` could not be read.
#[derive(Debug, thiserror::Error)]
pub enum OsuDbError {
    /// The file could not be read.
    #[error("{}: {source}", path.display())]
    Io {
        /// File that failed.
        path: PathBuf,
        /// Underlying error.
        source: std::io::Error,
    },
    /// The data ends before a field does.
    #[error("osu!.db ends unexpectedly at byte {at}")]
    Truncated {
        /// Offset where the failed read started.
        at: usize,
    },
}

impl From<Truncated> for OsuDbError {
    fn from(error: Truncated) -> Self {
        Self::Truncated { at: error.at }
    }
}

/// Read `osu!.db`; the maps live in `Songs` next to it.
pub fn load_osudb(path: &Path) -> Result<HashMap<String, PathBuf>, OsuDbError> {
    let bytes = fs::read(path).map_err(|source| OsuDbError::Io {
        path: path.to_path_buf(),
        source,
    })?;
    let songs_dir = path.parent().unwrap_or(Path::new("")).join("Songs");
    parse_osudb(&songs_dir, &bytes)
}

/// Parse the bytes of `osu!.db`: MD5 to `<songs_dir>/<folder>/<osu file>`.
///
/// Entries without an MD5 or a file name are left out; a repeated MD5 keeps the last entry.
pub fn parse_osudb(songs_dir: &Path, bytes: &[u8]) -> Result<HashMap<String, PathBuf>, OsuDbError> {
    let mut reader = ByteReader::new(bytes);
    let version = reader.i32()?;
    // folder count (i32), account unlocked (bool), unlock date (i64)
    reader.skip(4 + 1 + 8)?;
    reader.osu_string()?; // player
    let count = reader.i32()?;

    let mut maps = HashMap::new();
    for _ in 0..count {
        if version < ENTRY_SIZE_UNTIL {
            reader.skip(4)?; // entry size
        }
        // artist, artist unicode, title, title unicode, creator, difficulty, audio file
        for _ in 0..7 {
            reader.osu_string()?;
        }
        let md5 = reader.osu_string()?.unwrap_or_default();
        let osu_file = reader.osu_string()?.unwrap_or_default();
        // ranked status (u8), circles, sliders, spinners (3 x u16), last modified (i64)
        reader.skip(1 + 3 * 2 + 8)?;
        let difficulty_len = if version < FLOAT_DIFFICULTY_FROM { 4 } else { 4 * 4 }; // AR, CS, HP, OD
        reader.skip(difficulty_len + 8)?; // slider velocity (f64)
        if version >= FLOAT_DIFFICULTY_FROM {
            let rating_len = 1 + 4 + 1 + if version >= FLOAT_STARS_FROM { 4 } else { 8 };
            for _ in 0..4 {
                // star ratings per mode
                let ratings = reader.i32()?;
                reader.skip(usize::try_from(ratings).unwrap_or(0) * rating_len)?;
            }
        }
        reader.skip(3 * 4)?; // drain, total and preview time
        let timing_points = reader.i32()?;
        reader.skip(usize::try_from(timing_points).unwrap_or(0) * 17)?;
        reader.skip(3 * 4 + 4 + 2 + 4 + 1)?; // beatmap, set and thread ids; grades; local offset; stack leniency; mode
        reader.osu_string()?; // source
        reader.osu_string()?; // tags
        reader.skip(2)?; // online offset
        reader.osu_string()?; // title font
        reader.skip(1 + 8 + 1)?; // unplayed, last played, osz2
        let folder = reader.osu_string()?.unwrap_or_default();
        // last checked (i64), five flags (ignore sound and skin, disable storyboard and video, visual override)
        reader.skip(8 + 5)?;
        if version < FLOAT_DIFFICULTY_FROM {
            reader.skip(2)?;
        }
        reader.skip(4 + 1)?; // last modification time, mania scroll speed
        if !md5.is_empty() && !osu_file.is_empty() {
            maps.insert(md5, songs_dir.join(folder).join(osu_file));
        }
    }
    Ok(maps)
}
