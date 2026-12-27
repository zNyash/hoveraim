//! JSON text the way Python's `json.dumps` writes it by default: every character outside printable ASCII as `\uXXXX`.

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
