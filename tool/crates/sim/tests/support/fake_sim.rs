//! A stand-in for `HoverAim.Sim` that the process tests start. It speaks `--serve` and
//! `--defaults`, and picks what to do from the request's log file name:
//! `ok.haim` writes 3 samples, `reject.haim` leaves an empty out file and answers an error, `hang.haim` sleeps,
//! `crash.haim` writes `boom` to stderr and exits 3, `usage.haim` exits 2.

use std::error::Error;
use std::fs;
use std::io::{self, BufRead, Write};
use std::path::Path;
use std::process::ExitCode;
use std::thread;
use std::time::Duration;

use serde_json::Value;

fn main() -> Result<ExitCode, Box<dyn Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("--defaults") => {
            println!(r#"{{"ShakeSmoothingHz":7.5,"OutputHz":500.0}}"#);
            Ok(ExitCode::SUCCESS)
        }
        Some("--serve") => serve(),
        _ => Ok(ExitCode::from(2)),
    }
}

fn serve() -> Result<ExitCode, Box<dyn Error>> {
    for line in io::stdin().lock().lines() {
        let request: Value = serde_json::from_str(&line?)?;
        let log = request["log"].as_str().ok_or("no log")?;
        let out = request["out"].as_str().ok_or("no out")?;
        let name = Path::new(log).file_name().and_then(|name| name.to_str());
        match name {
            Some("ok.haim") => {
                write_samples(Path::new(out))?;
                println!("ok 3");
            }
            Some("reject.haim") => {
                // As the real sim can when it fails after opening its out file.
                fs::write(out, b"")?;
                println!("error bad request");
            }
            Some("hang.haim") => thread::sleep(Duration::from_secs(60)),
            Some("crash.haim") => {
                eprintln!("boom");
                return Ok(ExitCode::from(3));
            }
            Some("usage.haim") => return Ok(ExitCode::from(2)),
            _ => println!("error unknown fake log {log}"),
        }
        io::stdout().flush()?;
    }
    Ok(ExitCode::SUCCESS)
}

/// t = 1, 2, 3; x = 10, 20, 30; y = -1, -2, -3, in the `.bin` layout.
fn write_samples(out: &Path) -> io::Result<()> {
    let mut bytes = Vec::new();
    for i in 1..=3_u8 {
        bytes.extend(f64::from(i).to_le_bytes());
        bytes.extend((f32::from(i) * 10.0).to_le_bytes());
        bytes.extend((-f32::from(i)).to_le_bytes());
    }
    fs::write(out, bytes)
}
