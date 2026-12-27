//! `install.json`, which the installers (`hoveraim-setup.sh` and `.ps1`) write; the tool only reads it.

use std::fs;
use std::path::Path;

use serde::Deserialize;

/// What the installer recorded; a key it did not write stays at its default.
#[derive(Debug, Clone, Default, PartialEq, Eq, Deserialize)]
#[serde(default)]
pub struct InstallState {
    /// Folder holding OpenTabletDriver's plugins.
    pub plugins: String,
    /// Whether the tool was installed.
    pub tool: bool,
    /// Version that was installed.
    pub version: String,
}

/// Read `install.json`; `None` when it is missing or unreadable (a UTF-8 BOM is fine).
///
/// The shell installer prints one key per line and PowerShell 5.1 pads the colons, so this parses the JSON instead of
/// matching lines.
pub fn load_install_state(path: &Path) -> Option<InstallState> {
    let bytes = fs::read(path).ok()?;
    let json = bytes.strip_prefix(b"\xEF\xBB\xBF").unwrap_or(&bytes);
    serde_json::from_slice(json).ok()
}
