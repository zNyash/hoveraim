//! Finding the simulator to run: an override, the embedded copy, or (without one) a development build.

use std::path::{Path, PathBuf};

use thiserror::Error;

use crate::embed::embedded_sim;
use crate::extract::{ExtractError, SIM_VERSION, extract};

/// The environment variable that points at a simulator (`sim.py`'s `SIM_ENV`). This crate
/// never reads the environment; the caller passes the variable's value to [`locate`].
pub const SIM_ENV: &str = "HOVERAIM_SIM";

/// Where the simulator `locate` found comes from.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SimSource {
    /// The file the override named.
    EnvOverride(PathBuf),
    /// The copy embedded in this binary, extracted under the sim folder.
    Embedded(PathBuf),
    /// The repository's Release build. Only in builds made without an embedded copy, so a
    /// shipped binary never carries or checks the build machine's path.
    #[cfg(not(hoveraim_sim_embedded))]
    RepoBuild(PathBuf),
}

impl SimSource {
    /// The simulator executable.
    pub fn path(&self) -> &Path {
        match self {
            SimSource::EnvOverride(path) | SimSource::Embedded(path) => path,
            #[cfg(not(hoveraim_sim_embedded))]
            SimSource::RepoBuild(path) => path,
        }
    }
}

/// Why no simulator could be found.
#[derive(Debug, Error)]
pub enum LocateError {
    /// Nothing was found at any of the places looked at.
    #[error("no simulator found; looked for {}", list(looked))]
    NotFound {
        /// The places that were checked, in order.
        looked: Vec<PathBuf>,
    },
    /// The embedded simulator could not be extracted.
    #[error(transparent)]
    Extract(#[from] ExtractError),
}

fn list(paths: &[PathBuf]) -> String {
    let shown: Vec<String> = paths.iter().map(|path| path.display().to_string()).collect();
    shown.join(", ")
}

/// Finds the simulator: `env_override` when it names a file, else the embedded copy
/// extracted under `sim_root`, else (builds without an embedded copy only) the repository's
/// Release build.
///
/// `sim.py` looks at `$HOVERAIM_SIM` last, as a fallback when nothing else is there. Here it
/// comes first: the Python tool ships its simulator in a bundle that always wins, while the
/// override is how a developer or a test says "run this one", and that must beat the copy
/// inside the binary. An override that is not a file is ignored, as in `sim.py`.
///
/// On Unix a found file that lost its executable bit gets it back, as `sim.py` does.
pub fn locate(sim_root: &Path, env_override: Option<&Path>) -> Result<SimSource, LocateError> {
    let mut looked = Vec::new();
    if let Some(path) = env_override {
        if path.is_file() {
            make_executable(path);
            return Ok(SimSource::EnvOverride(path.to_owned()));
        }
        looked.push(path.to_owned());
    }
    if let Some(bytes) = embedded_sim() {
        return Ok(SimSource::Embedded(extract(bytes, sim_root, SIM_VERSION)?));
    }
    #[cfg(not(hoveraim_sim_embedded))]
    {
        let repo_build = repo_build_path();
        if repo_build.is_file() {
            make_executable(&repo_build);
            return Ok(SimSource::RepoBuild(repo_build));
        }
        looked.push(repo_build);
    }
    Err(LocateError::NotFound { looked })
}

/// `<repo>/src/HoverAim.Sim/bin/Release/net8.0/HoverAim.Sim[.exe]`, found from where this
/// crate was compiled (`sim.py`'s `REPO_SIM`). Left out of builds with an embedded simulator.
#[cfg(not(hoveraim_sim_embedded))]
fn repo_build_path() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../../src/HoverAim.Sim/bin/Release/net8.0")
        .join(crate::extract::SIM_EXE_NAME)
}

/// Gives `path` the executable bit on Unix when it lacks it (an unpacked bundle can lose
/// it). Best effort: if it can't be changed, starting the file will say why.
#[cfg(unix)]
fn make_executable(path: &Path) {
    use std::fs;
    use std::os::unix::fs::PermissionsExt;
    if let Ok(meta) = fs::metadata(path) {
        let mut permissions = meta.permissions();
        if permissions.mode() & 0o111 == 0 {
            permissions.set_mode(permissions.mode() | 0o111);
            let _ = fs::set_permissions(path, permissions);
        }
    }
}

#[cfg(not(unix))]
fn make_executable(_path: &Path) {
    // Windows decides by the `.exe` extension.
}
