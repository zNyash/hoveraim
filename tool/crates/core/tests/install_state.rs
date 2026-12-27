//! `install.json`, as the two installers write it (`hoveraim-setup.sh` and `hoveraim-setup.ps1`).

use std::error::Error;

use hoveraim_core::formats::install_state::{InstallState, load_install_state};
use hoveraim_oracle::load_case;

type TestResult = Result<(), Box<dyn Error>>;

/// Read the case's input and compare it with the three values the installer wrote into it.
fn assert_reads_as_written(name: &str) -> TestResult {
    let case = load_case("install_state", name)?;
    let state = load_install_state(&case.input.ok_or("case has no input")?);
    let value = case.expected.ok_or("case has no expected")?;
    let expected: InstallState = serde_json::from_value(value)?;
    assert_eq!(state, Some(expected));
    Ok(())
}

#[test]
fn load_install_state_should_read_the_sh_form() -> TestResult {
    assert_reads_as_written("sh")
}

#[test]
fn load_install_state_should_read_the_ps_form() -> TestResult {
    assert_reads_as_written("ps")
}

#[test]
fn load_install_state_should_be_none_when_missing() -> TestResult {
    let dir = tempfile::tempdir()?;
    assert_eq!(load_install_state(&dir.path().join("install.json")), None);
    Ok(())
}

#[test]
fn load_install_state_should_tolerate_a_bom() -> TestResult {
    let dir = tempfile::tempdir()?;
    let path = dir.path().join("install.json");
    std::fs::write(&path, b"\xEF\xBB\xBF{\"tool\": true}")?;
    assert_eq!(load_install_state(&path).map(|state| state.tool), Some(true));
    Ok(())
}
