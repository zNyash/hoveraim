//! Runs the embedded .NET simulator as a child process.
#![deny(clippy::print_stdout, clippy::print_stderr)]

mod embed;
mod extract;
mod process;
mod protocol;

pub use embed::embedded_sim;
pub use extract::{ExtractError, SIM_EXE_NAME, SIM_VERSION, extract};
pub use process::{SIM_TIMEOUT, SimProcess, defaults};
