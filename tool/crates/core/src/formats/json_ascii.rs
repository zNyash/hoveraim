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
    // `{:e}` finds how many digits are enough, but on an exact decimal tie it picks the upper neighbour where `repr`
    // rounds half to even. Spelling the same count in the exact mode (`{:.N e}`) rounds like `repr`. The result is
    // "-1.2345e-5": cut that apart and lay it out again.
    let shortest = format!("{float:e}");
    let mantissa_digits = shortest
        .split('e')
        .next()
        .map_or(0, |m| m.chars().filter(char::is_ascii_digit).count());
    let scientific = format!("{float:.*e}", mantissa_digits.saturating_sub(1));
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

#[cfg(test)]
mod tests {
    use super::python_float;

    /// Expected strings are `repr(float)` from Python 3.13.
    #[test]
    fn python_float_should_match_python_repr() {
        let table: [(f64, &str); 32] = [
            (-1113178120592002.2, "-1113178120592002.2"),
            (1470912692301.1562, "1470912692301.1562"),
            (1e-05, "1e-05"),
            (0.0001, "0.0001"),
            (1e+16, "1e+16"),
            (9999999999999998.0, "9999999999999998.0"),
            (1000000000000000.0, "1000000000000000.0"),
            (1e+22, "1e+22"),
            (1e+23, "1e+23"),
            (-0.0, "-0.0"),
            (0.0, "0.0"),
            (3.0, "3.0"),
            (5e-324, "5e-324"),
            (2.2250738585072014e-308, "2.2250738585072014e-308"),
            (1.7976931348623157e+308, "1.7976931348623157e+308"),
            (9007199254740992.0, "9007199254740992.0"),
            (0.1, "0.1"),
            (0.3333333333333333, "0.3333333333333333"),
            (123456789.12345679, "123456789.12345679"),
            (0.30000000000000004, "0.30000000000000004"),
            (1e-07, "1e-07"),
            (1.23456789e-05, "1.23456789e-05"),
            (4.35, "4.35"),
            (2.5e-05, "2.5e-05"),
            (1234567890123456.8, "1234567890123456.8"),
            (1.0850694444444442e-06, "1.0850694444444442e-06"),
            (2.3058430092136937e+18, "2.3058430092136937e+18"),
            (5e-05, "5e-05"),
            (1e+300, "1e+300"),
            (-2.5, "-2.5"),
            (100.0, "100.0"),
            (1.2345678901234568e+16, "1.2345678901234568e+16"),
        ];
        for (float, expected) in table {
            assert_eq!(python_float(float), expected, "{float:e}");
        }
    }
}
