//! Tells the crate which AOT simulator to embed: the file `$HOVERAIM_SIM_EMBED` points at.
//! Without the variable the build still works and `embedded_sim()` returns `None`.

use std::path::Path;
use std::process::ExitCode;

fn main() -> ExitCode {
    println!("cargo::rerun-if-env-changed=HOVERAIM_SIM_EMBED");
    let Some(path) = std::env::var_os("HOVERAIM_SIM_EMBED") else {
        return ExitCode::SUCCESS;
    };
    let path = Path::new(&path);
    if !path.is_file() {
        // `println!` is how build scripts talk to cargo; stderr is where they explain failures.
        eprintln!(
            "HOVERAIM_SIM_EMBED points at {}, which is not a file; publish the simulator with `sh tool/scripts/publish-sim.sh`",
            path.display()
        );
        return ExitCode::FAILURE;
    }
    println!("cargo::rerun-if-changed={}", path.display());
    println!("cargo::rustc-env=HOVERAIM_SIM_EMBED_PATH={}", path.display());
    println!("cargo::rustc-cfg=hoveraim_sim_embedded");
    ExitCode::SUCCESS
}
