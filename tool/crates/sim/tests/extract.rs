//! Extraction of the simulator, with fake bytes in temp folders.

use std::error::Error;
use std::fs::{self, File};
use std::io;
use std::path::Path;
use std::thread;
use std::time::{Duration, SystemTime};

use hoveraim_sim::{ExtractError, SIM_EXE_NAME, extract};
use tempfile::TempDir;

type TestResult = Result<(), Box<dyn Error>>;

const FAKE: &[u8] = b"#!/bin/sh\nexit 0\n";
const VERSION: &str = "1.2.3";

fn years_ago() -> SystemTime {
    SystemTime::UNIX_EPOCH + Duration::from_secs(1_577_836_800) // 2020-01-01
}

fn set_mtime(path: &Path, time: SystemTime) -> io::Result<()> {
    File::options().write(true).open(path)?.set_modified(time)
}

fn mtime(path: &Path) -> io::Result<SystemTime> {
    fs::metadata(path)?.modified()
}

#[test]
fn extract_should_write_the_file_under_the_version_folder() -> TestResult {
    let root = TempDir::new()?;
    let path = extract(FAKE, root.path(), VERSION)?;
    assert_eq!(path, root.path().join(VERSION).join(SIM_EXE_NAME));
    assert_eq!(fs::read(&path)?, FAKE);
    Ok(())
}

#[cfg(unix)]
#[test]
fn extract_should_make_the_file_executable() -> TestResult {
    use std::os::unix::fs::PermissionsExt;
    let root = TempDir::new()?;
    let path = extract(FAKE, root.path(), VERSION)?;
    assert_eq!(fs::metadata(path)?.permissions().mode() & 0o777, 0o755);
    Ok(())
}

#[test]
fn extract_should_not_rewrite_an_identical_file() -> TestResult {
    let root = TempDir::new()?;
    let path = extract(FAKE, root.path(), VERSION)?;
    set_mtime(&path, years_ago())?;
    extract(FAKE, root.path(), VERSION)?;
    assert_eq!(mtime(&path)?, years_ago());
    Ok(())
}

#[test]
fn extract_should_replace_a_different_file() -> TestResult {
    let root = TempDir::new()?;
    let path = extract(b"old", root.path(), VERSION)?;
    extract(FAKE, root.path(), VERSION)?;
    assert_eq!(fs::read(path)?, FAKE);
    Ok(())
}

#[test]
fn extract_should_replace_a_file_of_the_same_length() -> TestResult {
    let root = TempDir::new()?;
    let path = extract(b"abc", root.path(), VERSION)?;
    extract(b"abd", root.path(), VERSION)?;
    assert_eq!(fs::read(path)?, b"abd");
    Ok(())
}

#[test]
fn extract_should_leave_no_temp_file_behind() -> TestResult {
    let root = TempDir::new()?;
    extract(FAKE, root.path(), VERSION)?;
    let mut names = Vec::new();
    for entry in fs::read_dir(root.path().join(VERSION))? {
        names.push(entry?.file_name());
    }
    assert_eq!(names, [SIM_EXE_NAME]);
    Ok(())
}

#[test]
fn extract_should_remove_other_version_folders() -> TestResult {
    let root = TempDir::new()?;
    fs::create_dir_all(root.path().join("0.0.1"))?;
    fs::write(root.path().join("0.0.1").join(SIM_EXE_NAME), b"old")?;
    extract(FAKE, root.path(), VERSION)?;
    assert!(!root.path().join("0.0.1").exists());
    Ok(())
}

#[test]
fn extract_should_keep_plain_files_in_the_sim_root() -> TestResult {
    let root = TempDir::new()?;
    fs::write(root.path().join("notes.txt"), b"mine")?;
    extract(FAKE, root.path(), VERSION)?;
    assert!(root.path().join("notes.txt").is_file());
    Ok(())
}

#[test]
fn extract_should_keep_the_current_version_folder() -> TestResult {
    let root = TempDir::new()?;
    extract(FAKE, root.path(), VERSION)?;
    extract(FAKE, root.path(), VERSION)?;
    assert!(root.path().join(VERSION).join(SIM_EXE_NAME).is_file());
    Ok(())
}

#[test]
fn extract_should_not_delete_anything_outside_the_sim_root() -> TestResult {
    let data = TempDir::new()?;
    let sibling = data.path().join("fits");
    fs::create_dir_all(&sibling)?;
    fs::write(sibling.join("tune.json"), b"{}")?;
    extract(FAKE, &data.path().join("sim"), VERSION)?;
    assert!(sibling.join("tune.json").is_file());
    Ok(())
}

#[cfg(unix)]
#[test]
fn extract_should_not_follow_a_symlink_out_of_the_sim_root() -> TestResult {
    let data = TempDir::new()?;
    let outside = data.path().join("outside");
    fs::create_dir_all(&outside)?;
    fs::write(outside.join("keep.txt"), b"x")?;
    let root = data.path().join("sim");
    fs::create_dir_all(&root)?;
    std::os::unix::fs::symlink(&outside, root.join("0.0.1"))?;
    extract(FAKE, &root, VERSION)?;
    assert!(outside.join("keep.txt").is_file());
    Ok(())
}

#[test]
fn extract_should_refuse_an_empty_or_dotted_version() -> TestResult {
    let data = TempDir::new()?;
    let sim_root = data.path().join("sim");
    fs::create_dir_all(sim_root.join("0.0.1"))?;
    fs::create_dir_all(data.path().join("fits"))?;
    for version in ["", ".", "..", "a/b", "/abs"] {
        let result = extract(FAKE, &sim_root, version);
        assert!(
            matches!(result, Err(ExtractError::BadVersion { .. })),
            "{version:?}: {result:?}"
        );
    }
    let mut names = Vec::new();
    for entry in fs::read_dir(&sim_root)? {
        names.push(entry?.file_name());
    }
    assert_eq!(names, ["0.0.1"]);
    assert!(data.path().join("fits").is_dir());
    assert!(!data.path().join(SIM_EXE_NAME).exists());
    Ok(())
}

#[test]
fn extract_should_not_delete_folders_that_are_not_versions() -> TestResult {
    let data = TempDir::new()?;
    fs::create_dir_all(data.path().join("fits"))?;
    fs::create_dir_all(data.path().join("logs"))?;
    fs::create_dir_all(data.path().join("0.3.0-dev"))?;
    extract(FAKE, data.path(), VERSION)?;
    assert!(data.path().join("fits").is_dir());
    assert!(data.path().join("logs").is_dir());
    assert!(!data.path().join("0.3.0-dev").exists());
    Ok(())
}

#[test]
fn extract_should_skip_a_temp_name_a_crashed_run_left_behind() -> TestResult {
    let root = TempDir::new()?;
    let dir = root.path().join(VERSION);
    fs::create_dir_all(&dir)?;
    for n in 0..60 {
        let name = format!("{SIM_EXE_NAME}.{}.{n}.tmp", std::process::id());
        fs::write(dir.join(name), b"half")?;
    }
    let path = extract(FAKE, root.path(), VERSION)?;
    assert_eq!(fs::read(path)?, FAKE);
    Ok(())
}

#[test]
fn extract_should_remove_a_stale_temp_file() -> TestResult {
    let root = TempDir::new()?;
    let dir = root.path().join(VERSION);
    fs::create_dir_all(&dir)?;
    let stale = dir.join(format!("{SIM_EXE_NAME}.999.tmp"));
    fs::write(&stale, b"half")?;
    set_mtime(&stale, years_ago())?;
    extract(FAKE, root.path(), VERSION)?;
    assert!(!stale.exists());
    Ok(())
}

#[test]
fn extract_should_keep_a_fresh_temp_file() -> TestResult {
    let root = TempDir::new()?;
    let dir = root.path().join(VERSION);
    fs::create_dir_all(&dir)?;
    let fresh = dir.join(format!("{SIM_EXE_NAME}.999.tmp"));
    fs::write(&fresh, b"being written")?;
    extract(FAKE, root.path(), VERSION)?;
    assert!(fresh.exists());
    Ok(())
}

#[test]
fn extract_should_work_when_the_folder_has_spaces_and_non_ascii() -> TestResult {
    let root = TempDir::new()?;
    let sim_root = root.path().join("Jöhn Smïth").join("sim");
    let path = extract(FAKE, &sim_root, VERSION)?;
    assert_eq!(fs::read(path)?, FAKE);
    Ok(())
}

#[test]
fn extract_should_leave_a_correct_executable_when_two_threads_race() -> TestResult {
    let root = TempDir::new()?;
    let (first, second) = thread::scope(|scope| {
        let first = scope.spawn(|| extract(FAKE, root.path(), VERSION));
        let second = scope.spawn(|| extract(FAKE, root.path(), VERSION));
        (first.join(), second.join())
    });
    first.map_err(|_| "the first thread panicked")??;
    second.map_err(|_| "the second thread panicked")??;
    let path = root.path().join(VERSION).join(SIM_EXE_NAME);
    assert_eq!(fs::read(&path)?, FAKE);
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(fs::metadata(&path)?.permissions().mode() & 0o777, 0o755);
    }
    Ok(())
}

#[cfg(not(hoveraim_sim_embedded))]
#[test]
fn embedded_sim_should_be_none_without_the_build_variable() {
    assert!(hoveraim_sim::embedded_sim().is_none());
}
