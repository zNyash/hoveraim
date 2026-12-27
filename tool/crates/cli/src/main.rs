//! The `hoveraim` binary.
use clap::Parser;

/// HoverAim analysis tool.
#[derive(Parser)]
#[command(name = "hoveraim", version)]
struct Cli {}

fn main() {
    Cli::parse();
}
