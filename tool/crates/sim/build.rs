//! Tells the crate which AOT simulator to embed: the file `$HOVERAIM_SIM_EMBED` points at.
//! Cargo runs this script in the crate's folder, so a relative path is taken from there;
//! use an absolute one. Without the variable the build still works and `embedded_sim()` returns `None`.

use std::path::Path;
use std::process::ExitCode;

fn main() -> ExitCode {
    println!("cargo::rerun-if-env-changed=HOVERAIM_SIM_EMBED");
    let Some(path) = std::env::var_os("HOVERAIM_SIM_EMBED") else {
        return ExitCode::SUCCESS;
    };
    // `include_bytes!` resolves a relative path against src/, not against the caller's cwd.
    let path = match std::path::absolute(&path) {
        Ok(path) => path,
        Err(error) => {
            eprintln!("HOVERAIM_SIM_EMBED {}: {error}", Path::new(&path).display());
            return ExitCode::FAILURE;
        }
    };
    if !path.is_file() {
        // `println!` is how build scripts talk to cargo; stderr is where they explain failures.
        eprintln!(
            "HOVERAIM_SIM_EMBED points at {}, which is not a file (a relative path starts at crates/sim); publish the simulator with `sh tool/scripts/publish-sim.sh`",
            path.display()
        );
        return ExitCode::FAILURE;
    }
    println!("cargo::rerun-if-changed={}", path.display());
    println!("cargo::rustc-env=HOVERAIM_SIM_EMBED_PATH={}", path.display());
    println!("cargo::rustc-cfg=hoveraim_sim_embedded");
    ExitCode::SUCCESS
}
