//! `SimProcess` against the fake simulator (tests/support/fake_sim.rs).
//!
//! Every run has a timeout, so a broken client fails instead of hanging, and a failing
//! test drops its `SimProcess`, which stops the child.

use std::error::Error;
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use hoveraim_core::{FilterParams, SimError, SimSamples, Simulator, TimeWindow};
use hoveraim_sim::{SimProcess, defaults};
use tempfile::TempDir;

type TestResult = Result<(), Box<dyn Error>>;

/// Long enough for a loaded CI machine, short enough that a hang fails the test quickly.
const TIMEOUT: Duration = Duration::from_secs(20);

fn fake() -> &'static Path {
    Path::new(env!("CARGO_BIN_EXE_fake-sim"))
}

fn sim(dir: &TempDir) -> SimProcess {
    SimProcess::new(fake(), dir.path(), TIMEOUT)
}

/// A log path; the fake only looks at its name and never opens it.
fn log(dir: &TempDir, name: &str) -> PathBuf {
    dir.path().join(name)
}

fn run(sim: &mut SimProcess, log: &Path) -> Result<SimSamples, SimError> {
    sim.run(log, &FilterParams::default(), TimeWindow::ALL)
}

fn three_samples() -> SimSamples {
    SimSamples {
        t: vec![1.0, 2.0, 3.0],
        x: vec![10.0, 20.0, 30.0],
        y: vec![-1.0, -2.0, -3.0],
    }
}

#[test]
fn run_should_return_the_samples_the_sim_wrote() -> TestResult {
    let dir = TempDir::new()?;
    let samples = run(&mut sim(&dir), &log(&dir, "ok.haim"))?;
    assert_eq!(samples, three_samples());
    Ok(())
}

#[test]
fn run_should_delete_the_out_file_after_reading() -> TestResult {
    let dir = TempDir::new()?;
    run(&mut sim(&dir), &log(&dir, "ok.haim"))?;
    let left: Vec<_> = fs::read_dir(dir.path())?.collect::<Result<_, _>>()?;
    assert!(left.is_empty(), "{left:?}");
    Ok(())
}

#[test]
fn run_should_report_the_sims_error_message() -> TestResult {
    let dir = TempDir::new()?;
    let error = run(&mut sim(&dir), &log(&dir, "reject.haim")).unwrap_err();
    assert!(
        matches!(&error, SimError::Rejected { message, .. } if message == "bad request"),
        "{error:?}"
    );
    Ok(())
}

#[test]
fn run_should_delete_the_out_file_after_a_rejected_request() -> TestResult {
    let dir = TempDir::new()?;
    run(&mut sim(&dir), &log(&dir, "reject.haim")).unwrap_err();
    let left: Vec<_> = fs::read_dir(dir.path())?.collect::<Result<_, _>>()?;
    assert!(left.is_empty(), "{left:?}");
    Ok(())
}

#[test]
fn run_should_keep_the_process_after_a_rejected_request() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = sim(&dir);
    run(&mut sim, &log(&dir, "reject.haim")).unwrap_err();
    let before = sim.pid();
    run(&mut sim, &log(&dir, "ok.haim"))?;
    assert_eq!(sim.pid(), before);
    Ok(())
}

#[test]
fn run_should_time_out_and_stop_a_hung_sim() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = SimProcess::new(fake(), dir.path(), Duration::from_secs(1));
    let started = Instant::now();
    let error = run(&mut sim, &log(&dir, "hang.haim")).unwrap_err();
    assert!(matches!(error, SimError::TimedOut { secs: 1, .. }), "{error:?}");
    assert!(started.elapsed() < Duration::from_secs(5), "{:?}", started.elapsed());
    assert_eq!(sim.pid(), None);
    Ok(())
}

#[test]
fn run_should_round_a_sub_second_timeout_up_in_the_error() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = SimProcess::new(fake(), dir.path(), Duration::from_millis(300));
    let error = run(&mut sim, &log(&dir, "hang.haim")).unwrap_err();
    assert!(matches!(error, SimError::TimedOut { secs: 1, .. }), "{error:?}");
    Ok(())
}

#[test]
fn run_should_work_again_after_a_timeout() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = SimProcess::new(fake(), dir.path(), Duration::from_secs(1));
    run(&mut sim, &log(&dir, "hang.haim")).unwrap_err();
    assert_eq!(run(&mut sim, &log(&dir, "ok.haim"))?, three_samples());
    Ok(())
}

#[test]
fn run_should_report_no_serve_mode_on_exit_code_2() -> TestResult {
    let dir = TempDir::new()?;
    let error = run(&mut sim(&dir), &log(&dir, "usage.haim")).unwrap_err();
    assert!(matches!(error, SimError::NoServeMode), "{error:?}");
    Ok(())
}

#[test]
fn run_should_report_the_exit_code_and_stderr_on_a_crash() -> TestResult {
    let dir = TempDir::new()?;
    let error = run(&mut sim(&dir), &log(&dir, "crash.haim")).unwrap_err();
    assert!(
        matches!(&error, SimError::Exited { code: Some(3), stderr, .. } if stderr.contains("boom")),
        "{error:?}"
    );
    Ok(())
}

#[test]
fn run_should_start_a_fresh_process_after_a_crash() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = sim(&dir);
    run(&mut sim, &log(&dir, "crash.haim")).unwrap_err();
    assert_eq!(run(&mut sim, &log(&dir, "ok.haim"))?, three_samples());
    Ok(())
}

#[test]
fn run_should_fail_to_start_when_the_exe_is_missing() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = SimProcess::new(&dir.path().join("gone"), dir.path(), TIMEOUT);
    let error = run(&mut sim, &log(&dir, "ok.haim")).unwrap_err();
    assert!(matches!(error, SimError::Start { .. }), "{error:?}");
    Ok(())
}

#[test]
fn defaults_should_read_the_params_the_sim_prints() -> TestResult {
    let expected = FilterParams {
        shake_smoothing_hz: 7.5,
        output_hz: 500.0,
        ..FilterParams::default()
    };
    assert_eq!(defaults(fake())?, expected);
    Ok(())
}

/// Field 19 of `/proc/<pid>/stat`: the niceness. Fields count from 1, and the name in
/// field 2 may hold spaces, so counting starts after its closing `)`.
#[cfg(target_os = "linux")]
fn niceness(pid: &str) -> Result<i32, Box<dyn Error>> {
    let stat = fs::read_to_string(format!("/proc/{pid}/stat"))?;
    let after_name = &stat[stat.rfind(')').ok_or("no ) in stat")? + 1..];
    Ok(after_name.split_whitespace().nth(16).ok_or("short stat")?.parse()?)
}

#[cfg(target_os = "linux")]
#[test]
fn run_should_start_the_sim_at_niceness_10_or_the_callers_if_higher() -> TestResult {
    let dir = TempDir::new()?;
    let mut sim = sim(&dir);
    run(&mut sim, &log(&dir, "ok.haim"))?;
    // `nice` execs the sim, so this pid is the sim's.
    let pid = sim.pid().ok_or("no sim running")?;
    assert_eq!(niceness(&pid.to_string())?, niceness("self")?.max(10));
    Ok(())
}
