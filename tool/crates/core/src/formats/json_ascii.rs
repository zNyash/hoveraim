//! JSON text the way Python's `json.dumps` writes it: every character outside printable ASCII as `\uXXXX`, and for
//! [`to_python_pretty`] also the indent and the float spelling.

use serde_json::Value;

/// Rewrite JSON text so it is pure ASCII: every non-ASCII character and U+007F (DEL) becomes `\uXXXX` (a surrogate
/// pair above the BMP, lower-case hex).
///
/// Only the inside of strings can hold such characters, so the text is rewritten as a whole, and the result parses to
/// the same value. Python's `splitlines()` also cuts at U+0085, U+2028 and U+2029, so a raw one would split a line.
pub(super) fn escape_non_ascii(json: &str) -> String {
    let mut out = String::with_capacity(json.len());
    for c in json.chars() {
        if c.is_ascii() && c != '\u{7f}' {
            out.push(c);
            continue;
        }
        for unit in c.encode_utf16(&mut [0; 2]) {
            out.push_str(&format!("\\u{unit:04x}"));
        }
    }
    out
}

/// A value as `json.dumps(value, indent=2)` writes it: two-space indent, `": "` after a key, ASCII only, no final
/// newline, and floats spelled as Python's `repr` does (`1e-05`, `1e+16`, `1.0`), which Rust's own shortest form
/// (`1e-5`, `1e16`) is not.
pub(super) fn to_python_pretty(value: &Value) -> String {
    let mut out = String::new();
    write_value(&mut out, value, 0);
    escape_non_ascii(&out)
}

fn write_value(out: &mut String, value: &Value, depth: usize) {
    match value {
        Value::Number(number) if number.is_f64() => match number.as_f64() {
            Some(float) => out.push_str(&python_float(float)),
            None => out.push_str(&number.to_string()),
        },
        Value::Array(items) if !items.is_empty() => {
            out.push('[');
            for (i, item) in items.iter().enumerate() {
                out.push_str(if i == 0 { "\n" } else { ",\n" });
                push_indent(out, depth + 1);
                write_value(out, item, depth + 1);
            }
            out.push('\n');
            push_indent(out, depth);
            out.push(']');
        }
        Value::Object(fields) if !fields.is_empty() => {
            out.push('{');
            for (i, (key, item)) in fields.iter().enumerate() {
                out.push_str(if i == 0 { "\n" } else { ",\n" });
                push_indent(out, depth + 1);
                out.push_str(&Value::from(key.as_str()).to_string());
                out.push_str(": ");
                write_value(out, item, depth + 1);
            }
            out.push('\n');
            push_indent(out, depth);
            out.push('}');
        }
        // Strings, integers, booleans, null and empty containers read the same in serde's compact form.
        other => out.push_str(&other.to_string()),
    }
}

fn push_indent(out: &mut String, depth: usize) {
    out.push_str(&"  ".repeat(depth));
}

/// A finite float spelled as Python's `repr`: the shortest digits that round-trip, positional from `1e-4` up to
/// below `1e16`, else `d.ddde+XX` with at least two exponent digits.
fn python_float(float: f64) -> String {
    // `{:e}` has the same shortest digits as `repr`, as "-1.2345e-5": cut that apart and lay it out again.
    let scientific = format!("{float:e}");
    let Some((mantissa, exponent)) = scientific.split_once('e') else {
        return scientific;
    };
    let Ok(exponent) = exponent.parse::<i32>() else {
        return scientific;
    };
    let sign = if mantissa.starts_with('-') { "-" } else { "" };
    let digits: String = mantissa.chars().filter(char::is_ascii_digit).collect();
    if !(-4..16).contains(&exponent) {
        let (first, rest) = digits.split_at(1);
        let point = if rest.is_empty() { "" } else { "." };
        let exponent_sign = if exponent < 0 { '-' } else { '+' };
        return format!("{sign}{first}{point}{rest}e{exponent_sign}{:02}", exponent.abs());
    }
    match usize::try_from(exponent) {
        Ok(point) => {
            let whole_len = point + 1;
            let padded = format!("{digits:0<whole_len$}");
            let (whole, fraction) = padded.split_at(whole_len);
            let fraction = if fraction.is_empty() { "0" } else { fraction };
            format!("{sign}{whole}.{fraction}")
        }
        Err(_) => format!("{sign}0.{}{digits}", "0".repeat(exponent.unsigned_abs() as usize - 1)),
    }
}
