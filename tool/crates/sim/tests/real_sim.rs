//! The real simulator through `SimProcess`, against what Python's client got from the same
//! simulator on the same log (fixtures `sim_run/*`, written by `make_fixtures.py`).
//!
//! Runs only when a simulator is available: `HOVERAIM_SIM_AOT` names one (CI points it at
//! the Native AOT build), else the embedded copy or the repo's Release build is used.
//! Otherwise each test says so and passes, except when `CI` is set: there a missing simulator fails.

use std::error::Error;
use std::path::PathBuf;

use hoveraim_core::{FilterParams, Simulator, TimeWindow};
use hoveraim_oracle::{Tolerance, assert_oracle, load_case};
use hoveraim_sim::{LocateError, SIM_TIMEOUT, SimProcess, defaults, locate};
use serde_json::json;
use tempfile::TempDir;

type TestResult = Result<(), Box<dyn Error>>;

/// A simulator found for this test run.
struct Found {
    exe: PathBuf,
    /// Keeps the extraction folder alive for the test.
    _dir: TempDir,
}

/// The simulator to test, or `None` (after saying so) when there is none.
fn find_sim() -> Result<Option<Found>, Box<dyn Error>> {
    let dir = TempDir::new()?;
    let aot = std::env::var_os("HOVERAIM_SIM_AOT").map(PathBuf::from);
    match locate(dir.path(), aot.as_deref()) {
        Ok(source) => Ok(Some(Found {
            exe: source.path().to_owned(),
            _dir: dir,
        })),
        Err(LocateError::NotFound { .. }) => {
            // CI must run this test: a missing simulator there is a regression, not a skip.
            if std::env::var_os("CI").is_some() {
                return Err("no simulator found, and CI is set".into());
            }
            skipped();
            Ok(None)
        }
        Err(error) => Err(error.into()),
    }
}

#[expect(clippy::print_stderr, reason = "a test says out loud that it checked nothing")]
fn skipped() {
    eprintln!("no simulator built: skipped");
}

fn matches_python(name: &str) -> TestResult {
    let Some(sim) = find_sim()? else {
        return Ok(());
    };
    let case = load_case("sim_run", name)?;
    let log = case.input.ok_or("case has no input")?;
    let expected = case.expected.ok_or("Python raised on this case")?;
    let params: FilterParams = serde_json::from_value(case.args["params"].clone())?;
    let window = TimeWindow {
        from: case.args["from"].as_f64().ok_or("no `from`")?,
        to: case.args["to"].as_f64().ok_or("no `to`")?,
    };

    let out = TempDir::new()?;
    let samples = SimProcess::new(&sim.exe, out.path(), SIM_TIMEOUT).run(&log, &params, window)?;
    let actual = json!({"t": samples.t, "x": samples.x, "y": samples.y});
    assert_oracle(&actual, &expected, Tolerance::Exact);
    Ok(())
}

#[test]
fn sim_process_should_match_python_on_defaults_window() -> TestResult {
    matches_python("defaults_window")
}

#[test]
fn sim_process_should_match_python_on_streamy_window() -> TestResult {
    matches_python("streamy_window")
}

#[test]
fn defaults_should_equal_filter_params_default() -> TestResult {
    let Some(sim) = find_sim()? else {
        return Ok(());
    };
    assert_eq!(defaults(&sim.exe)?, FilterParams::default());
    Ok(())
}
