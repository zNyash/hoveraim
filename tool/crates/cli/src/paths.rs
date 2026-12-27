//! Where HoverAim's data and OpenTabletDriver's config live on each OS: the same rules as `analysis/hoveraim/paths.py`
//! (and the plugin's `HoverAimPaths`), so plugin and tool agree.
//!
//! Hand-written rather than the `dirs` crate: `dirs` asks Windows' known-folder API and ignores `LOCALAPPDATA`,
//! which the installers and CI's temp profiles set.

use std::collections::HashMap;
use std::path::PathBuf;

use anyhow::{Context, Result};

/// The environment variables the folder rules read, passed in so tests never see the real environment.
pub struct Env {
    vars: HashMap<String, String>,
}

impl Env {
    /// The variables of this process. Names or values that are not valid Unicode are left out.
    pub fn from_process() -> Env {
        let vars = std::env::vars_os()
            .filter_map(|(key, value)| Some((key.into_string().ok()?, value.into_string().ok()?)))
            .collect();
        Env { vars }
    }

    /// An environment of exactly these `(name, value)` pairs.
    pub fn from_pairs(pairs: &[(&str, &str)]) -> Env {
        let vars = pairs
            .iter()
            .map(|&(key, value)| (key.to_owned(), value.to_owned()))
            .collect();
        Env { vars }
    }

    /// The value of `key`; an empty value counts as unset, as in `paths.py`.
    fn get(&self, key: &str) -> Option<&str> {
        self.vars.get(key).map(String::as_str).filter(|value| !value.is_empty())
    }
}

/// The user's home: `USERPROFILE` on Windows, `HOME` elsewhere, else what the OS says.
fn home(env: &Env) -> Result<PathBuf> {
    let key = if cfg!(windows) { "USERPROFILE" } else { "HOME" };
    match env.get(key) {
        Some(home) => Ok(PathBuf::from(home)),
        None => std::env::home_dir().context("cannot find the home folder"),
    }
}

/// `%LOCALAPPDATA%`, else `<home>\AppData\Local`.
fn local_appdata(env: &Env) -> Result<PathBuf> {
    match env.get("LOCALAPPDATA") {
        Some(folder) => Ok(PathBuf::from(folder)),
        None => Ok(home(env)?.join("AppData").join("Local")),
    }
}

/// The XDG folder `name`, else `<home>/<default>`. Per the XDG spec only an absolute value counts.
fn xdg(env: &Env, name: &str, default: &str) -> Result<PathBuf> {
    match env.get(name) {
        Some(folder) if folder.starts_with('/') => Ok(PathBuf::from(folder)),
        _ => Ok(home(env)?.join(default)),
    }
}

/// HoverAim's folder: logs, plays, fits, reports.
pub fn data_dir(env: &Env) -> Result<PathBuf> {
    if cfg!(windows) {
        Ok(local_appdata(env)?.join("HoverAim"))
    } else {
        Ok(xdg(env, "XDG_DATA_HOME", ".local/share")?.join("hoveraim"))
    }
}

/// OpenTabletDriver's folder: `settings.json` and `Plugins/`.
pub fn otd_config_dir(env: &Env) -> Result<PathBuf> {
    if cfg!(windows) {
        Ok(local_appdata(env)?.join("OpenTabletDriver"))
    } else {
        Ok(xdg(env, "XDG_CONFIG_HOME", ".config")?.join("OpenTabletDriver"))
    }
}

/// OpenTabletDriver's `settings.json`.
pub fn otd_settings(env: &Env) -> Result<PathBuf> {
    Ok(otd_config_dir(env)?.join("settings.json"))
}

/// The folder the HoverAim plugin is installed in.
pub fn otd_plugin_dir(env: &Env) -> Result<PathBuf> {
    Ok(otd_config_dir(env)?.join("Plugins").join("HoverAim"))
}

/// HoverAim's own `settings.json`, in the data folder.
pub fn tool_settings_path(env: &Env) -> Result<PathBuf> {
    Ok(data_dir(env)?.join("settings.json"))
}

/// The folder the simulator is extracted into.
pub fn sim_root(env: &Env) -> Result<PathBuf> {
    Ok(data_dir(env)?.join("sim"))
}
