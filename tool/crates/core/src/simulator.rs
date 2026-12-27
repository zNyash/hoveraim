//! The simulator port: core asks for filtered samples, an implementation (the sim
//! crate) produces them.

use std::path::{Path, PathBuf};

use thiserror::Error;

use crate::filter::FilterParams;

/// A span of time, in UTC unix seconds, both ends inclusive.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TimeWindow {
    /// First instant in the window.
    pub from: f64,
    /// Last instant in the window.
    pub to: f64,
}

impl TimeWindow {
    /// Every instant.
    pub const ALL: TimeWindow = TimeWindow {
        from: f64::NEG_INFINITY,
        to: f64::INFINITY,
    };
}

/// What the simulator produced: one filtered pen position per sample.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct SimSamples {
    /// Sample times, UTC unix seconds.
    pub t: Vec<f64>,
    /// Horizontal position, tablet units (widened from the simulator's `f32`).
    pub x: Vec<f64>,
    /// Vertical position, tablet units (widened from the simulator's `f32`).
    pub y: Vec<f64>,
}

impl SimSamples {
    /// How many samples there are.
    pub fn len(&self) -> usize {
        self.t.len()
    }

    /// Whether there are no samples.
    pub fn is_empty(&self) -> bool {
        self.t.is_empty()
    }
}

/// Runs the filter over a recorded log.
///
/// Takes `&mut self` because an implementation owns a process and its request counter;
/// each worker thread has its own.
pub trait Simulator {
    /// Filters the pen samples of `log` that fall inside `window` with `params`.
    fn run(&mut self, log: &Path, params: &FilterParams, window: TimeWindow) -> Result<SimSamples, SimError>;
}

/// Why a simulator run failed.
#[derive(Debug, Error)]
pub enum SimError {
    /// The simulator process could not be started.
    #[error("couldn't start HoverAim.Sim ({}): {source}", exe.display())]
    Start {
        /// The executable that was tried.
        exe: PathBuf,
        /// The operating system's reason.
        source: std::io::Error,
    },
    /// The simulator answered with an error for this log.
    #[error("HoverAim.Sim could not run {}: {message}", log.display())]
    Rejected {
        /// The log that was being run.
        log: PathBuf,
        /// What the simulator said.
        message: String,
    },
    /// The simulator did not answer in time and was stopped.
    #[error("HoverAim.Sim gave no answer in {secs} s on {}; stopped it", log.display())]
    TimedOut {
        /// The log that was being run.
        log: PathBuf,
        /// How long it was given.
        secs: u64,
    },
    /// The simulator is older than its `--serve` mode.
    #[error("HoverAim.Sim does not know --serve (built before it?)")]
    NoServeMode,
    /// The simulator exited while a request was open.
    #[error("HoverAim.Sim exited with code {} while running {}{}", exit_code(*code), log.display(), stderr_tail(stderr))]
    Exited {
        /// The log that was being run.
        log: PathBuf,
        /// The exit code, or `None` when a signal ended it.
        code: Option<i32>,
        /// The last lines the simulator wrote to stderr; empty if none.
        stderr: String,
    },
    /// The simulator's output file could not be read.
    #[error("HoverAim.Sim's output {} is unreadable: {reason}", path.display())]
    Output {
        /// The output file.
        path: PathBuf,
        /// What was wrong with it.
        reason: String,
    },
    /// A path cannot go into the simulator's JSON text protocol.
    #[error("{} is not valid Unicode, so it can't be sent to HoverAim.Sim", path.display())]
    PathNotUnicode {
        /// The offending path.
        path: PathBuf,
    },
}

fn exit_code(code: Option<i32>) -> String {
    code.map_or_else(|| "none".to_owned(), |c| c.to_string())
}

fn stderr_tail(stderr: &str) -> String {
    if stderr.is_empty() {
        String::new()
    } else {
        format!(":\n{stderr}")
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exited_should_show_the_stderr_tail_when_there_is_one() {
        let error = SimError::Exited {
            log: "a.haim".into(),
            code: Some(139),
            stderr: "boom".into(),
        };
        assert_eq!(
            error.to_string(),
            "HoverAim.Sim exited with code 139 while running a.haim:\nboom"
        );
    }

    #[test]
    fn exited_should_end_after_the_log_when_stderr_is_empty() {
        let error = SimError::Exited {
            log: "a.haim".into(),
            code: None,
            stderr: String::new(),
        };
        assert_eq!(
            error.to_string(),
            "HoverAim.Sim exited with code none while running a.haim"
        );
    }
}
