//! Runs the embedded .NET simulator as a child process.
#![deny(clippy::print_stdout, clippy::print_stderr)]

#[expect(dead_code, reason = "process.rs uses it from the next task on")]
mod protocol;
