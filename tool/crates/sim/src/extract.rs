//! Writes the embedded simulator to `<sim_root>/<version>/HoverAim.Sim[.exe]`.

use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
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

/// Numbers the temp files of this process, so two threads never write the same one.
static TEMP_COUNTER: AtomicU32 = AtomicU32::new(0);

/// Why the simulator could not be extracted.
#[derive(Debug, Error)]
pub enum ExtractError {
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
pub fn extract(bytes: &[u8], sim_root: &Path, version: &str) -> Result<PathBuf, ExtractError> {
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

fn install(bytes: &[u8], dir: &Path, target: &Path) -> Result<(), ExtractError> {
    let temp = dir.join(format!(
        "{SIM_EXE_NAME}.{}.{}.tmp",
        std::process::id(),
        TEMP_COUNTER.fetch_add(1, Ordering::Relaxed)
    ));
    write_executable(&temp, bytes).map_err(|source| {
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

fn write_executable(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let mut file = File::options().write(true).create_new(true).open(path)?;
    file.write_all(bytes)?;
    file.sync_all()?;
    make_executable(&file)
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

/// Removes every folder in `sim_root` except `keep`. Best effort: an older hoveraim may
/// still be running its copy. Files and symlinks are left alone.
fn remove_other_versions(sim_root: &Path, keep: &str) {
    let Ok(entries) = fs::read_dir(sim_root) else {
        return;
    };
    for entry in entries.flatten() {
        let is_dir = entry.file_type().is_ok_and(|kind| kind.is_dir());
        if is_dir && entry.file_name() != keep {
            let _ = fs::remove_dir_all(entry.path());
        }
    }
}
