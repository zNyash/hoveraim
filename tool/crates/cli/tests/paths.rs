//! Data and OTD folder rules, checked against `paths.py` through the fixture `make_fixtures.py` wrote.
//! Every test builds its own `Env`: none reads the real environment.

use std::error::Error;

use hoveraim_cli::paths::{Env, data_dir, otd_config_dir, otd_plugin_dir, otd_settings, sim_root, tool_settings_path};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use serde_json::{Map, Value, json};

type TestResult = Result<(), Box<dyn Error>>;

/// The platform name `paths.py` uses for the OS these tests run on.
fn this_platform() -> &'static str {
    if cfg!(windows) { "win32" } else { "linux" }
}

/// The fixture's env object as an `Env`.
fn env_of(vars: &Map<String, Value>) -> Result<Env, Box<dyn Error>> {
    let pairs = vars
        .iter()
        .map(|(key, value)| Ok((key.as_str(), value.as_str().ok_or("env value is not a string")?)))
        .collect::<Result<Vec<_>, Box<dyn Error>>>()?;
    Ok(Env::from_pairs(&pairs))
}

/// The five folders for one case, in the shape the fixture stores them.
fn folders(case: &Value) -> Result<Value, Box<dyn Error>> {
    let env = env_of(case["env"].as_object().ok_or("env is not an object")?)?;
    let text = |path: std::path::PathBuf| path.to_string_lossy().into_owned();
    Ok(json!({
        "name": case["name"],
        "platform": case["platform"],
        "env": case["env"],
        "data_dir": text(data_dir(&env)?),
        "otd_config_dir": text(otd_config_dir(&env)?),
        "otd_settings": text(otd_settings(&env)?),
        "otd_plugin_dir": text(otd_plugin_dir(&env)?),
        "settings_path": text(tool_settings_path(&env)?),
    }))
}

#[test]
fn paths_should_match_python_for_this_os() -> TestResult {
    let expected = load_case("paths", "cases")?.expected.ok_or("Python raised")?;
    let here: Vec<Value> = expected
        .as_array()
        .ok_or("expected is not a list")?
        .iter()
        .filter(|case| case["platform"] == this_platform())
        .cloned()
        .collect();
    assert!(!here.is_empty(), "no fixture case for {}", this_platform());
    let actual = here.iter().map(folders).collect::<Result<Vec<_>, _>>()?;
    assert_oracle(&Value::Array(actual), &Value::Array(here), Tolerance::Exact);
    Ok(())
}

#[cfg(unix)]
#[test]
fn data_dir_should_ignore_a_relative_xdg_data_home() -> TestResult {
    let env = Env::from_pairs(&[("HOME", "/home/ann"), ("XDG_DATA_HOME", "data")]);
    assert_eq!(data_dir(&env)?, std::path::Path::new("/home/ann/.local/share/hoveraim"));
    Ok(())
}

#[cfg(unix)]
#[test]
fn data_dir_should_keep_spaces_and_non_ascii_when_unix() -> TestResult {
    let env = Env::from_pairs(&[("HOME", "/home/Jöhn Smïth")]);
    assert_eq!(
        data_dir(&env)?,
        std::path::Path::new("/home/Jöhn Smïth/.local/share/hoveraim")
    );
    Ok(())
}

#[cfg(windows)]
#[test]
fn data_dir_should_keep_spaces_and_non_ascii_when_windows() -> TestResult {
    let env = Env::from_pairs(&[("LOCALAPPDATA", r"C:\Users\Jöhn Smïth\AppData\Local")]);
    assert_eq!(
        data_dir(&env)?,
        std::path::Path::new(r"C:\Users\Jöhn Smïth\AppData\Local\HoverAim")
    );
    Ok(())
}

#[test]
fn sim_root_should_be_the_sim_folder_of_the_data_dir() -> TestResult {
    let env = if cfg!(windows) {
        Env::from_pairs(&[("LOCALAPPDATA", r"C:\Data")])
    } else {
        Env::from_pairs(&[("HOME", "/home/ann")])
    };
    assert_eq!(sim_root(&env)?, data_dir(&env)?.join("sim"));
    Ok(())
}
