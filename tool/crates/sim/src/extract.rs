//! Writes the embedded simulator to `<sim_root>/<version>/HoverAim.Sim[.exe]`.

use std::ffi::OsStr;
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, SystemTime};

use thiserror::Error;

/// The simulator's file name on this operating system.
pub const SIM_EXE_NAME: &str = if cfg!(windows) {
    "HoverAim.Sim.exe"
} else {
    "HoverAim.Sim"
};

/// The version folder the simulator is extracted to: this crate's version.
pub const SIM_VERSION: &str = env!("CARGO_PKG_VERSION");

/// A temp file this old was left by a crashed run, not by one in progress.
const STALE_AFTER: Duration = Duration::from_secs(10 * 60);

/// How many temp names to try before giving up on finding a free one.
const TEMP_TRIES: u32 = 100;

/// Numbers the temp files of this process, so two threads never write the same one.
static TEMP_COUNTER: AtomicU32 = AtomicU32::new(0);

/// Why the simulator could not be extracted.
#[derive(Debug, Error)]
pub enum ExtractError {
    /// The version is not a single folder name, so it can't name the version folder.
    #[error("{version:?} is not a folder name to extract HoverAim.Sim into")]
    BadVersion {
        /// The version that was refused.
        version: String,
    },
    /// A file or folder operation failed.
    #[error("couldn't extract HoverAim.Sim at {}: {source}", path.display())]
    Io {
        /// The file or folder that failed.
        path: PathBuf,
        /// The operating system's reason.
        source: io::Error,
    },
}

/// Puts `bytes` at `<sim_root>/<version>/HoverAim.Sim[.exe]` and returns that path.
///
/// A file already holding the same bytes is left untouched. Otherwise the bytes are
/// written to a temp file and renamed over the target, so a crash never leaves half a
/// simulator under its real name. Afterwards the other version folders are removed.
///
/// `version` must be one plain folder name (no `..`, no separators), checked before
/// anything is touched.
pub fn extract(bytes: &[u8], sim_root: &Path, version: &str) -> Result<PathBuf, ExtractError> {
    if !is_single_name(version) {
        return Err(ExtractError::BadVersion {
            version: version.to_owned(),
        });
    }
    let dir = sim_root.join(version);
    fs::create_dir_all(&dir).map_err(|source| io_error(&dir, source))?;
    remove_stale_temp_files(&dir);

    let target = dir.join(SIM_EXE_NAME);
    if !holds(&target, bytes) {
        install(bytes, &dir, &target)?;
    }
    remove_other_versions(sim_root, version);
    Ok(target)
}

fn io_error(path: &Path, source: io::Error) -> ExtractError {
    ExtractError::Io {
        path: path.to_owned(),
        source,
    }
}

/// Whether `path` is a file with exactly these bytes. Compared byte by byte rather than
/// by hash: one read of a few MB, and no hash collisions to think about.
fn holds(path: &Path, bytes: &[u8]) -> bool {
    let same_length = fs::metadata(path).is_ok_and(|meta| meta.len() == bytes.len() as u64);
    same_length && fs::read(path).is_ok_and(|found| found == bytes)
}

/// Whether `name` is exactly one normal path component: not empty, `.`, `..` or a path.
fn is_single_name(name: &str) -> bool {
    let mut parts = Path::new(name).components();
    matches!(
        (parts.next(), parts.next()),
        (Some(Component::Normal(only)), None) if only == name
    )
}

fn install(bytes: &[u8], dir: &Path, target: &Path) -> Result<(), ExtractError> {
    let (temp, file) = create_temp(dir)?;
    write_executable(file, bytes).map_err(|source| {
        // Best effort: a leftover would only wait to be called stale.
        let _ = fs::remove_file(&temp);
        io_error(&temp, source)
    })?;
    match fs::rename(&temp, target) {
        Ok(()) => Ok(()),
        // Another hoveraim won the race (on Windows a running exe can't be replaced):
        // the file is there and correct, which is all we wanted.
        Err(_) if holds(target, bytes) => {
            let _ = fs::remove_file(&temp);
            Ok(())
        }
        Err(source) => {
            let _ = fs::remove_file(&temp);
            Err(io_error(target, source))
        }
    }
}

/// Creates a new temp file in `dir`. A name taken by a crashed run that had this pid
/// (pids get reused) or by another thread is skipped for the next number.
fn create_temp(dir: &Path) -> Result<(PathBuf, File), ExtractError> {
    let mut last = dir.to_owned();
    for _ in 0..TEMP_TRIES {
        let temp = dir.join(format!(
            "{SIM_EXE_NAME}.{}.{}.tmp",
            std::process::id(),
            TEMP_COUNTER.fetch_add(1, Ordering::Relaxed)
        ));
        match File::options().write(true).create_new(true).open(&temp) {
            Ok(file) => return Ok((temp, file)),
            Err(source) if source.kind() == io::ErrorKind::AlreadyExists => last = temp,
            Err(source) => return Err(io_error(&temp, source)),
        }
    }
    Err(io_error(
        &last,
        io::Error::new(io::ErrorKind::AlreadyExists, "no free temp file name"),
    ))
}

fn write_executable(mut file: File, bytes: &[u8]) -> io::Result<()> {
    // The mode goes on before the sync so it is as durable as the data.
    make_executable(&file)?;
    file.write_all(bytes)?;
    file.sync_all()
}

#[cfg(unix)]
fn make_executable(file: &File) -> io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    file.set_permissions(fs::Permissions::from_mode(0o755))
}

#[cfg(not(unix))]
fn make_executable(_file: &File) -> io::Result<()> {
    // Windows decides by the `.exe` extension.
    Ok(())
}

/// Removes `*.tmp` files left by a crashed extraction. Best effort.
fn remove_stale_temp_files(dir: &Path) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let is_temp = path.extension().is_some_and(|ext| ext == "tmp");
        let age = entry
            .metadata()
            .and_then(|meta| meta.modified())
            .ok()
            .and_then(|modified| SystemTime::now().duration_since(modified).ok());
        if is_temp && age.is_some_and(|age| age >= STALE_AFTER) {
            let _ = fs::remove_file(&path);
        }
    }
}

/// Removes every version folder in `sim_root` except `keep`. Best effort: an older
/// hoveraim may still be running its copy. Anything not named like a version (a wrong
/// `sim_root` full of other folders), files and symlinks are left alone.
fn remove_other_versions(sim_root: &Path, keep: &str) {
    let Ok(entries) = fs::read_dir(sim_root) else {
        return;
    };
    for entry in entries.flatten() {
        let is_dir = entry.file_type().is_ok_and(|kind| kind.is_dir());
        if is_dir && entry.file_name() != keep && looks_like_version(&entry.file_name()) {
            let _ = fs::remove_dir_all(entry.path());
        }
    }
}

/// Whether a folder name is a version: digits and dots (`0.2.5`), optionally followed
/// by `-` and letters, digits and dots (`0.3.0-dev`).
fn looks_like_version(name: &OsStr) -> bool {
    let Some(name) = name.to_str() else {
        return false;
    };
    let (number, suffix) = match name.split_once('-') {
        Some((number, suffix)) => (number, Some(suffix)),
        None => (name, None),
    };
    number.starts_with(|c: char| c.is_ascii_digit())
        && number.chars().all(|c| c.is_ascii_digit() || c == '.')
        && suffix
            .is_none_or(|suffix| !suffix.is_empty() && suffix.chars().all(|c| c.is_ascii_alphanumeric() || c == '.'))
}
