//! `SimProcess`: a long-running `HoverAim.Sim --serve` that reads each log once and runs
//! many parameter sets. Started on the first run; a run that kills or loses the process
//! drops it, so the next run starts a fresh one.

use std::collections::VecDeque;
use std::fs;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{self, Child, ChildStderr, ChildStdout, Command, ExitStatus, Stdio};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{self, Receiver, RecvTimeoutError};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use hoveraim_core::{FilterParams, SimError, SimSamples, Simulator, TimeWindow};

use crate::protocol::{Reply, parse_reply, parse_samples, request_line};

/// How long one request may take before the simulator counts as hung (`sim.py`'s `SIM_TIMEOUT_S`).
pub const SIM_TIMEOUT: Duration = Duration::from_secs(120);

/// Once its stdout has closed, how long the simulator gets to exit before it is killed (as `sim.py`).
const EXIT_WAIT: Duration = Duration::from_secs(10);

/// On close, how long the simulator gets to end by itself once its stdin is closed (as `sim.py`).
const CLOSE_WAIT: Duration = Duration::from_secs(5);

/// How often `wait_up_to` looks whether the process has exited.
const POLL: Duration = Duration::from_millis(10);

/// How many of the simulator's last stderr lines an `Exited` error carries.
const STDERR_LINES: usize = 20;

/// The simulator's usage-error exit code (`Program.cs`): one built before `--serve` exits with it.
const USAGE_EXIT: i32 = 2;

/// The niceness the simulator runs at on Unix: it gets the CPU only when nothing else
/// wants it (`paths.py`'s `LOW_NICE`). Absolute, like Python's `lower_priority`.
const LOW_NICE: i32 = 10;

/// How many of its first stderr lines a failed `--defaults` error carries.
const DEFAULTS_STDERR_LINES: usize = 5;

/// The Windows creation flag for the same (`paths.py`).
#[cfg(windows)]
const BELOW_NORMAL_PRIORITY_CLASS: u32 = 0x4000;

/// Numbers the `SimProcess`es of this process, so their out files never collide.
static INSTANCES: AtomicU64 = AtomicU64::new(0);

/// A client of `HoverAim.Sim --serve`. One per worker thread: runs take `&mut self`.
#[derive(Debug)]
pub struct SimProcess {
    exe: PathBuf,
    out_dir: PathBuf,
    timeout: Duration,
    instance: u64,
    requests: u64,
    running: Option<Running>,
}

impl SimProcess {
    /// A client that will run `exe`, write its out files into `out_dir`, and give each
    /// request `timeout`. Starts nothing yet: the process starts on the first run.
    pub fn new(exe: &Path, out_dir: &Path, timeout: Duration) -> SimProcess {
        SimProcess {
            exe: exe.to_owned(),
            out_dir: out_dir.to_owned(),
            timeout,
            instance: INSTANCES.fetch_add(1, Ordering::Relaxed),
            requests: 0,
            running: None,
        }
    }

    /// The simulator's process id, while one is running.
    pub fn pid(&self) -> Option<u32> {
        self.running.as_ref().map(|running| running.child.id())
    }

    /// Ends the simulator: closes its stdin, waits up to 5 s, then kills it. Dropping does the same.
    pub fn close(self) {}
}

impl Simulator for SimProcess {
    fn run(&mut self, log: &Path, params: &FilterParams, window: TimeWindow) -> Result<SimSamples, SimError> {
        self.requests += 1;
        let name = format!("sim-{}-{}-{}.bin", process::id(), self.instance, self.requests);
        let out = self.out_dir.join(name);
        let line = request_line(log, params, window, &out)?;

        let mut running = match self.running.take() {
            Some(running) => running,
            None => Running::start(&self.exe)?,
        };
        let reply = match running.request(&line, log, self.timeout) {
            Ok(reply) => reply,
            Err(error) => {
                // The process is dead or killed; dropping `running` reaps it.
                remove_out(&out);
                return Err(error);
            }
        };
        // It answered, so it is still in step with us: keep it, even when it refused this log.
        self.running = Some(running);
        match reply {
            Reply::Ok { count } => read_samples(&out, count),
            Reply::Error { message } => {
                remove_out(&out);
                Err(SimError::Rejected {
                    log: log.to_owned(),
                    message,
                })
            }
        }
    }
}

/// The simulator's default filter settings: what `exe --defaults` prints.
pub fn defaults(exe: &Path) -> Result<FilterParams, SimError> {
    let output = Command::new(exe)
        .arg("--defaults")
        .output()
        .map_err(|source| SimError::Start {
            exe: exe.to_owned(),
            source,
        })?;
    let unreadable = |reason: String| SimError::Output {
        path: exe.to_owned(),
        reason,
    };
    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        let head: Vec<&str> = stderr.lines().take(DEFAULTS_STDERR_LINES).collect();
        return Err(unreadable(format!(
            "--defaults ended with {}: {}",
            output.status,
            head.join("\n")
        )));
    }
    serde_json::from_slice(&output.stdout)
        .map_err(|error| unreadable(format!("--defaults printed no settings: {error}")))
}

/// Reads the out file of a run, then deletes it.
fn read_samples(out: &Path, count: usize) -> Result<SimSamples, SimError> {
    let bytes = fs::read(out);
    remove_out(out);
    let bytes = bytes.map_err(|error| SimError::Output {
        path: out.to_owned(),
        reason: error.to_string(),
    })?;
    parse_samples(out, &bytes, count)
}

/// Deletes a run's out file, if the simulator wrote one.
// Best effort: the file is of no use after the run, and failing to delete it must not
// change the run's result.
fn remove_out(out: &Path) {
    let _ = fs::remove_file(out);
}

/// A started simulator and the two threads that drain its stdout and stderr.
#[derive(Debug)]
struct Running {
    child: Child,
    /// Reply lines from the stdout thread; disconnected once stdout is closed.
    replies: Receiver<String>,
    /// The stderr thread, which returns the last lines once stderr is closed. `None` once joined.
    stderr: Option<JoinHandle<String>>,
}

impl Running {
    fn start(exe: &Path) -> Result<Running, SimError> {
        let start_error = |source| SimError::Start {
            exe: exe.to_owned(),
            source,
        };
        // Another hoveraim version may have removed this version's folder since it was
        // extracted. Say so here: through `nice`, a missing file would only show as an exit code.
        if !exe.is_file() {
            return Err(start_error(io::Error::new(io::ErrorKind::NotFound, "the file is gone")));
        }
        let mut child = spawn(exe).map_err(start_error)?;
        let (Some(stdout), Some(stderr)) = (child.stdout.take(), child.stderr.take()) else {
            // Unreachable with piped stdout and stderr, but never leave the child behind.
            let _ = child.kill();
            let _ = child.wait();
            return Err(start_error(io::Error::other("no pipe to read its output from")));
        };
        Ok(Running {
            child,
            replies: read_replies(stdout),
            stderr: Some(keep_stderr_tail(stderr)),
        })
    }

    /// Sends one request line and waits up to `timeout` for the reply line.
    fn request(&mut self, line: &str, log: &Path, timeout: Duration) -> Result<Reply, SimError> {
        if let Some(stdin) = self.child.stdin.as_mut() {
            // A failed write means the simulator has exited: the reply's EOF below says how.
            let _ = stdin.write_all(format!("{line}\n").as_bytes());
        }
        match self.replies.recv_timeout(timeout) {
            Ok(reply) => Ok(parse_reply(&reply)),
            Err(RecvTimeoutError::Timeout) => {
                self.kill();
                Err(SimError::TimedOut {
                    log: log.to_owned(),
                    // Rounded up, so a sub-second timeout doesn't read "0 s".
                    secs: timeout.as_secs() + u64::from(timeout.subsec_nanos() > 0),
                })
            }
            Err(RecvTimeoutError::Disconnected) => Err(self.exited(log)),
        }
    }

    /// Why the simulator closed its stdout: its exit code and last stderr lines.
    fn exited(&mut self, log: &Path) -> SimError {
        let status = wait_up_to(&mut self.child, EXIT_WAIT);
        if status.is_none() {
            // Stdout closed but the process lives on: no use to us any more.
            self.kill();
        }
        let code = status.and_then(|status| status.code());
        if code == Some(USAGE_EXIT) {
            return SimError::NoServeMode;
        }
        // The process is gone, so its stderr is closed and the thread is ending.
        let stderr = self.stderr.take().and_then(|thread| thread.join().ok());
        SimError::Exited {
            log: log.to_owned(),
            code,
            stderr: stderr.unwrap_or_default(),
        }
    }

    fn kill(&mut self) {
        // `kill` fails only when the process has already exited; `wait` then reaps it.
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for Running {
    fn drop(&mut self) {
        // A closed stdin is the simulator's signal to end: it stops at EOF (`Program.cs`).
        drop(self.child.stdin.take());
        if wait_up_to(&mut self.child, CLOSE_WAIT).is_none() {
            self.kill();
        }
    }
}

/// Starts `exe --serve` at low priority, with all three pipes.
///
/// On Unix through `nice -n <increment>`, which brings the simulator to niceness 10 and
/// never lowers a higher one. When our own niceness can't be read (not Linux) the
/// increment is 10. Directly when no increment is needed, or when there is no `nice`.
fn spawn(exe: &Path) -> io::Result<Child> {
    let increment = match own_niceness() {
        Some(current) => nice_increment(current),
        None => Some(LOW_NICE),
    };
    if let (true, Some(increment)) = (cfg!(unix), increment) {
        let mut nice = Command::new("nice");
        nice.arg("-n").arg(increment.to_string()).arg(exe);
        match serve(&mut nice).spawn() {
            Err(error) if error.kind() == io::ErrorKind::NotFound => {}
            result => return result,
        }
    }
    serve(&mut Command::new(exe)).spawn()
}

/// How much `nice` must add to `current` to reach niceness 10; `None` when it is there already.
fn nice_increment(current: i32) -> Option<i32> {
    (current < LOW_NICE).then(|| LOW_NICE - current)
}

/// This process's niceness, read once; `None` where `/proc` doesn't have it.
fn own_niceness() -> Option<i32> {
    static NICENESS: OnceLock<Option<i32>> = OnceLock::new();
    *NICENESS.get_or_init(|| {
        let stat = fs::read_to_string("/proc/self/stat").ok()?;
        // Field 19 counting from 1. Field 2, the name, may hold spaces, so count after its `)`:
        // the next field is the 3rd.
        let after_name = &stat[stat.rfind(')')? + 1..];
        after_name.split_whitespace().nth(16)?.parse().ok()
    })
}

fn serve(command: &mut Command) -> &mut Command {
    command
        .arg("--serve")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(BELOW_NORMAL_PRIORITY_CLASS);
    }
    command
}

/// The stdout thread: sends each line to the returned channel, which disconnects at EOF.
// A thread because std can't read a pipe with a timeout: the caller waits on the channel
// with `recv_timeout` instead (Python used `select`). It ends when the process does.
fn read_replies(stdout: ChildStdout) -> Receiver<String> {
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || each_line(stdout, |line| sender.send(line).is_ok()));
    receiver
}

/// The stderr thread: keeps the last `STDERR_LINES` lines and returns them, joined, at EOF.
// A thread so the simulator never blocks on a full stderr pipe, and its last words are at
// hand when it dies. They never reach the terminal, which the tool's own screens own.
fn keep_stderr_tail(stderr: ChildStderr) -> JoinHandle<String> {
    thread::spawn(move || {
        let mut tail = VecDeque::with_capacity(STDERR_LINES);
        each_line(stderr, |line| {
            if tail.len() == STDERR_LINES {
                tail.pop_front();
            }
            tail.push_back(line.trim_end().to_owned());
            true
        });
        tail.make_contiguous().join("\n")
    })
}

/// Calls `each` with every line of `pipe` until EOF, a read error, or `each` returns false.
///
/// Lossy UTF-8: on Windows .NET may write in the console's code page, and an odd byte in
/// an error message must not end the reader.
fn each_line(pipe: impl Read, mut each: impl FnMut(String) -> bool) {
    let mut reader = BufReader::new(pipe);
    let mut line = Vec::new();
    while reader.read_until(b'\n', &mut line).is_ok_and(|read| read > 0) {
        if !each(String::from_utf8_lossy(&line).into_owned()) {
            return;
        }
        line.clear();
    }
}

/// Waits up to `limit` for `child` to exit; `None` if it is still running (or can't be asked).
// std has no wait with a timeout, so this polls.
fn wait_up_to(child: &mut Child, limit: Duration) -> Option<ExitStatus> {
    let deadline = Instant::now() + limit;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return Some(status),
            Ok(None) if Instant::now() < deadline => thread::sleep(POLL),
            _ => return None,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nice_increment_should_reach_10_from_a_negative_niceness() {
        assert_eq!(nice_increment(-8), Some(18));
    }

    #[test]
    fn nice_increment_should_add_10_from_the_default_niceness() {
        assert_eq!(nice_increment(0), Some(10));
    }

    #[test]
    fn nice_increment_should_be_none_at_10() {
        assert_eq!(nice_increment(10), None);
    }

    #[test]
    fn nice_increment_should_be_none_above_10() {
        assert_eq!(nice_increment(15), None);
    }
}
