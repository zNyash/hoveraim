//! Where `locate` looks for the simulator, with fake files in temp folders.

use std::error::Error;
use std::fs;

use hoveraim_sim::{LocateError, SimSource, locate};
use tempfile::TempDir;

type TestResult = Result<(), Box<dyn Error>>;

#[test]
fn locate_should_prefer_the_env_override() -> TestResult {
    let dir = TempDir::new()?;
    let sim = dir.path().join("my-sim");
    fs::write(&sim, b"fake")?;
    let found = locate(&dir.path().join("sim"), Some(&sim))?;
    assert_eq!(found, SimSource::EnvOverride(sim));
    Ok(())
}

#[cfg(unix)]
#[test]
fn locate_should_give_the_override_the_executable_bit_when_it_lost_it() -> TestResult {
    use std::os::unix::fs::PermissionsExt;
    let dir = TempDir::new()?;
    let sim = dir.path().join("my-sim");
    fs::write(&sim, b"fake")?;
    fs::set_permissions(&sim, fs::Permissions::from_mode(0o644))?;
    locate(dir.path(), Some(&sim))?;
    assert_eq!(fs::metadata(&sim)?.permissions().mode() & 0o111, 0o111);
    Ok(())
}

#[test]
fn locate_should_ignore_an_env_override_that_is_not_a_file() -> TestResult {
    let dir = TempDir::new()?;
    let missing = dir.path().join("nothing-here");
    let found = locate(&dir.path().join("sim"), Some(&missing));
    assert!(!matches!(found, Ok(SimSource::EnvOverride(_))), "{found:?}");
    if let Err(LocateError::NotFound { looked }) = found {
        assert!(looked.contains(&missing), "{looked:?}");
    }
    Ok(())
}

#[cfg(hoveraim_sim_embedded)]
#[test]
fn locate_should_extract_the_embedded_sim() -> TestResult {
    let dir = TempDir::new()?;
    let found = locate(dir.path(), None)?;
    let SimSource::Embedded(path) = found else {
        return Err(format!("not the embedded copy: {found:?}").into());
    };
    assert!(path.starts_with(dir.path()), "{}", path.display());
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(fs::metadata(&path)?.permissions().mode() & 0o111, 0o111);
    }
    Ok(())
}

#[cfg(not(hoveraim_sim_embedded))]
#[test]
fn locate_should_list_where_it_looked_when_nothing_is_found() -> TestResult {
    let dir = TempDir::new()?;
    let missing = dir.path().join("nothing-here");
    match locate(dir.path(), Some(&missing)) {
        Err(LocateError::NotFound { looked }) => {
            assert_eq!(looked.first().map(|p| p.as_path()), Some(missing.as_path()));
            assert_eq!(looked.len(), 2, "{looked:?}");
        }
        // A developer who built the simulator in the repo finds it: nothing to check.
        Ok(SimSource::RepoBuild(_)) => note("the repo build exists: not-found case skipped"),
        other => return Err(format!("unexpected: {other:?}").into()),
    }
    Ok(())
}

#[cfg(not(hoveraim_sim_embedded))]
#[expect(clippy::print_stderr, reason = "a test says out loud that it checked nothing")]
fn note(message: &str) {
    eprintln!("{message}");
}
