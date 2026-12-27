//! The pieces of the `HoverAim.Sim --serve` protocol: the request line, the reply line
//! and the `.bin` samples file. Pure functions; the process lives elsewhere.

use std::path::Path;

use hoveraim_core::{FilterParams, SimError, SimSamples, TimeWindow};
use serde_json::{Map, Value, json};

/// Bytes per sample in the `.bin` file: `f64` t, `f32` x, `f32` y, little-endian.
const RECORD_SIZE: usize = 16;

/// What the simulator said to one request.
#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Reply {
    /// It ran, and wrote this many samples.
    Ok { count: usize },
    /// It refused, with this message.
    Error { message: String },
}

/// The request for one run, as the single line `--serve` reads (no trailing newline).
///
/// `from` is left out when it is −∞ and `to` when it is +∞: JSON has no infinity, and the
/// simulator takes a missing bound as unbounded. Any other bound that is not finite (NaN,
/// `from` = +∞, `to` = −∞) is refused rather than silently run unbounded.
pub(crate) fn request_line(
    log: &Path,
    params: &FilterParams,
    window: TimeWindow,
    out: &Path,
) -> Result<String, SimError> {
    let mut request = Map::new();
    request.insert("log".into(), json!(unicode(log)?));
    request.insert("params".into(), json!(params));
    if window.from != f64::NEG_INFINITY {
        request.insert("from".into(), json!(finite(log, "from", window.from)?));
    }
    if window.to != f64::INFINITY {
        request.insert("to".into(), json!(finite(log, "to", window.to)?));
    }
    request.insert("out".into(), json!(unicode(out)?));
    Ok(Value::Object(request).to_string())
}

fn finite(log: &Path, name: &str, bound: f64) -> Result<f64, SimError> {
    if bound.is_finite() {
        Ok(bound)
    } else {
        Err(SimError::Rejected {
            log: log.to_owned(),
            message: format!("the time window's `{name}` is {bound}, not a time"),
        })
    }
}

fn unicode(path: &Path) -> Result<&str, SimError> {
    path.to_str()
        .ok_or_else(|| SimError::PathNotUnicode { path: path.to_owned() })
}

/// Reads the reply line: `ok <n>` or `error <message>`.
///
/// Like `sim.py`, anything starting with `ok` is a success (a missing or garbled count
/// reads as 0) and anything else is an error, whose message loses its `error ` prefix.
pub(crate) fn parse_reply(line: &str) -> Reply {
    let line = line.trim();
    match line.strip_prefix("ok") {
        Some(rest) => Reply::Ok {
            count: rest.trim().parse().unwrap_or(0),
        },
        None => Reply::Error {
            message: line.strip_prefix("error ").unwrap_or(line).trim().to_owned(),
        },
    }
}

/// The first `N` bytes of `bytes`, which the caller has already sized (a record is 16 bytes).
fn array<const N: usize>(bytes: &[u8]) -> [u8; N] {
    let mut out = [0; N];
    out.copy_from_slice(&bytes[..N]);
    out
}

/// Decodes the `.bin` file at `path` (already read into `bytes`), which must hold exactly
/// `expected` samples.
pub(crate) fn parse_samples(path: &Path, bytes: &[u8], expected: usize) -> Result<SimSamples, SimError> {
    let output = |reason: String| SimError::Output {
        path: path.to_owned(),
        reason,
    };
    if !bytes.len().is_multiple_of(RECORD_SIZE) {
        return Err(output(format!(
            "{} bytes is not a whole number of {RECORD_SIZE}-byte records",
            bytes.len()
        )));
    }
    let count = bytes.len() / RECORD_SIZE;
    if count != expected {
        return Err(output(format!("{count} samples, the simulator said {expected}")));
    }
    let (records, _) = bytes.as_chunks::<RECORD_SIZE>();
    let mut samples = SimSamples::default();
    for record in records {
        let [t, x, y] = [&record[..8], &record[8..12], &record[12..]];
        samples.t.push(f64::from_le_bytes(array(t)));
        samples.x.push(f64::from(f32::from_le_bytes(array(x))));
        samples.y.push(f64::from(f32::from_le_bytes(array(y))));
    }
    Ok(samples)
}

#[cfg(test)]
mod tests {
    use std::error::Error;
    use std::fs;

    use super::*;

    type TestResult = Result<(), Box<dyn Error>>;

    fn golden(name: &str) -> Result<Vec<u8>, std::io::Error> {
        let path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../../tests/HoverAim.Core.Tests/Golden")
            .join(name);
        fs::read(path)
    }

    fn check_golden(name: &str, count: usize) -> TestResult {
        let bytes = golden(name)?;
        let samples = parse_samples(Path::new(name), &bytes, count)?;
        assert_eq!(samples.len(), count);
        assert_eq!(samples.x.len(), count);
        assert_eq!(samples.y.len(), count);
        assert!(samples.t.windows(2).all(|pair| pair[0] <= pair[1]));
        assert_eq!(samples.t[0], f64::from_le_bytes(bytes[..8].try_into()?));
        // The last record, decoded by hand: f64 t, f32 x, f32 y.
        let last = &bytes[bytes.len() - RECORD_SIZE..];
        let x = f32::from_le_bytes(last[8..12].try_into()?);
        let y = f32::from_le_bytes(last[12..].try_into()?);
        assert_eq!(samples.x.last(), Some(&f64::from(x)));
        assert_eq!(samples.y.last(), Some(&f64::from(y)));
        Ok(())
    }

    #[test]
    fn parse_samples_should_read_the_golden_defaults_file() -> TestResult {
        check_golden("defaults.bin", 2260)
    }

    #[test]
    fn parse_samples_should_read_the_golden_streamy_file() -> TestResult {
        check_golden("streamy.bin", 1137)
    }

    #[test]
    fn parse_samples_should_read_the_golden_window_file() -> TestResult {
        check_golden("window.bin", 1362)
    }

    #[test]
    fn parse_samples_should_widen_the_f32_positions() -> TestResult {
        let mut bytes = 1.5_f64.to_le_bytes().to_vec();
        bytes.extend(0.1_f32.to_le_bytes());
        bytes.extend((-2.0_f32).to_le_bytes());
        let samples = parse_samples(Path::new("o.bin"), &bytes, 1)?;
        assert_eq!(samples.t, [1.5]);
        assert_eq!(samples.x, [f64::from(0.1_f32)]);
        assert_eq!(samples.y, [-2.0]);
        Ok(())
    }

    #[test]
    fn parse_samples_should_fail_on_a_partial_record() -> TestResult {
        let bytes = golden("window.bin")?;
        let error = parse_samples(Path::new("o.bin"), &bytes[..bytes.len() - 1], 1362).unwrap_err();
        assert!(matches!(error, SimError::Output { .. }), "{error:?}");
        Ok(())
    }

    #[test]
    fn parse_samples_should_fail_when_the_count_differs() -> TestResult {
        let bytes = golden("window.bin")?;
        let error = parse_samples(Path::new("o.bin"), &bytes, 1361).unwrap_err();
        assert!(matches!(error, SimError::Output { .. }), "{error:?}");
        Ok(())
    }

    #[test]
    fn parse_samples_should_accept_an_empty_file_when_none_were_expected() -> TestResult {
        assert!(parse_samples(Path::new("o.bin"), &[], 0)?.is_empty());
        Ok(())
    }

    #[test]
    fn request_line_should_match_the_serve_format() -> TestResult {
        let window = TimeWindow { from: 1.5, to: 2.5 };
        let line = request_line(
            Path::new("/tmp/a.haim"),
            &FilterParams::default(),
            window,
            Path::new("/tmp/o.bin"),
        )?;
        assert_eq!(
            line,
            r#"{"log":"/tmp/a.haim","params":{"ShakeSmoothingHz":6.0,"SpeedRelease":0.2,"BrakingWeight":0.0,"BrakingRefAccel":20000.0,"StreamSteadiness":0.0,"PredictionEnabled":false,"PredictionMs":0.0,"GapResetMs":25.0,"OutputHz":1000.0},"from":1.5,"to":2.5,"out":"/tmp/o.bin"}"#
        );
        Ok(())
    }

    #[test]
    fn request_line_should_leave_out_an_unbounded_window() -> TestResult {
        let line = request_line(
            Path::new("a"),
            &FilterParams::default(),
            TimeWindow::ALL,
            Path::new("o"),
        )?;
        let request: Value = serde_json::from_str(&line)?;
        let keys: Vec<&str> = request
            .as_object()
            .ok_or("not an object")?
            .keys()
            .map(String::as_str)
            .collect();
        assert_eq!(keys, ["log", "params", "out"]);
        Ok(())
    }

    #[test]
    fn request_line_should_keep_a_finite_bound_when_the_other_is_open() -> TestResult {
        let window = TimeWindow {
            from: 1.5,
            to: f64::INFINITY,
        };
        let line = request_line(Path::new("a"), &FilterParams::default(), window, Path::new("o"))?;
        let request: Value = serde_json::from_str(&line)?;
        assert_eq!(request["from"], json!(1.5));
        assert!(request.get("to").is_none());
        Ok(())
    }

    #[test]
    fn request_line_should_refuse_a_bound_that_is_neither_open_nor_finite() {
        let windows = [
            TimeWindow {
                from: f64::NAN,
                to: 2.0,
            },
            TimeWindow {
                from: f64::INFINITY,
                to: 2.0,
            },
            TimeWindow {
                from: 1.0,
                to: f64::NEG_INFINITY,
            },
            TimeWindow {
                from: 1.0,
                to: f64::NAN,
            },
        ];
        for window in windows {
            let result = request_line(Path::new("a"), &FilterParams::default(), window, Path::new("o"));
            assert!(
                matches!(result, Err(SimError::Rejected { .. })),
                "{window:?}: {result:?}"
            );
        }
    }

    #[test]
    fn request_line_should_escape_quotes_and_non_ascii_in_paths() -> TestResult {
        let log = Path::new("C:\\Users\\Jöhn \"S\"\\a.haim");
        let line = request_line(log, &FilterParams::default(), TimeWindow::ALL, Path::new("o"))?;
        assert!(!line.contains('\n'));
        let request: Value = serde_json::from_str(&line)?;
        assert_eq!(request["log"], json!("C:\\Users\\Jöhn \"S\"\\a.haim"));
        Ok(())
    }

    #[cfg(unix)]
    #[test]
    fn request_line_should_refuse_a_path_that_is_not_unicode() {
        use std::ffi::OsStr;
        use std::os::unix::ffi::OsStrExt;

        let log = Path::new(OsStr::from_bytes(b"/tmp/\xff.haim"));
        let error = request_line(log, &FilterParams::default(), TimeWindow::ALL, Path::new("o")).unwrap_err();
        assert!(matches!(error, SimError::PathNotUnicode { .. }), "{error:?}");
    }

    #[test]
    fn parse_reply_should_read_the_count_after_ok() {
        assert_eq!(parse_reply("ok 2260\n"), Reply::Ok { count: 2260 });
    }

    #[test]
    fn parse_reply_should_count_zero_when_ok_has_no_number() {
        assert_eq!(parse_reply("ok"), Reply::Ok { count: 0 });
        assert_eq!(parse_reply("ok many"), Reply::Ok { count: 0 });
    }

    #[test]
    fn parse_reply_should_strip_the_error_prefix() {
        assert_eq!(
            parse_reply("error no such file \n"),
            Reply::Error {
                message: "no such file".into()
            }
        );
    }

    #[test]
    fn parse_reply_should_keep_an_unexpected_line_as_the_message() {
        assert_eq!(parse_reply("boom"), Reply::Error { message: "boom".into() });
    }
}
