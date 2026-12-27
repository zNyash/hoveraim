//! Little-endian reader over a byte slice, shared by the binary formats (`.osr`, osu!.db).

use std::fmt;

/// The data ended before a field did.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Truncated {
    /// Offset where the failed read started.
    pub at: usize,
}

impl fmt::Display for Truncated {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "ended unexpectedly at byte {}", self.at)
    }
}

impl std::error::Error for Truncated {}

/// A cursor over `data`; every read moves it forward or fails with [`Truncated`].
pub(crate) struct ByteReader<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> ByteReader<'a> {
    pub(crate) fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }

    /// The next `n` bytes.
    pub(crate) fn bytes(&mut self, n: usize) -> Result<&'a [u8], Truncated> {
        let truncated = Truncated { at: self.pos };
        let end = self.pos.checked_add(n).ok_or(truncated)?;
        let slice = self.data.get(self.pos..end).ok_or(truncated)?;
        self.pos = end;
        Ok(slice)
    }

    /// Move past `n` bytes.
    pub(crate) fn skip(&mut self, n: usize) -> Result<(), Truncated> {
        self.bytes(n).map(|_| ())
    }

    fn array<const N: usize>(&mut self) -> Result<[u8; N], Truncated> {
        let mut out = [0; N];
        out.copy_from_slice(self.bytes(N)?);
        Ok(out)
    }

    pub(crate) fn u8(&mut self) -> Result<u8, Truncated> {
        Ok(self.array::<1>()?[0])
    }

    pub(crate) fn u16(&mut self) -> Result<u16, Truncated> {
        self.array().map(u16::from_le_bytes)
    }

    pub(crate) fn i32(&mut self) -> Result<i32, Truncated> {
        self.array().map(i32::from_le_bytes)
    }

    pub(crate) fn i64(&mut self) -> Result<i64, Truncated> {
        self.array().map(i64::from_le_bytes)
    }

    /// Unsigned LEB128; bits past the 64th are dropped.
    pub(crate) fn uleb128(&mut self) -> Result<u64, Truncated> {
        let mut value = 0u64;
        let mut shift = 0u32;
        loop {
            let byte = self.u8()?;
            if let Some(bits) = u64::from(byte & 0x7F).checked_shl(shift) {
                value |= bits;
            }
            shift = shift.saturating_add(7);
            if byte & 0x80 == 0 {
                return Ok(value);
            }
        }
    }

    /// An osu! string: `0x0b`, a ULEB128 length and that many UTF-8 bytes (invalid ones replaced).
    /// Any other first byte means the string is absent.
    pub(crate) fn osu_string(&mut self) -> Result<Option<String>, Truncated> {
        if self.u8()? != 0x0B {
            return Ok(None);
        }
        let len = usize::try_from(self.uleb128()?).map_err(|_| Truncated { at: self.pos })?;
        let text = self.bytes(len)?;
        Ok(Some(String::from_utf8_lossy(text).into_owned()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uleb128_should_read_two_bytes_when_the_length_passes_127() {
        // 200 = 0b1100_1000: low 7 bits 0x48 with the continuation bit, then 1.
        assert_eq!(ByteReader::new(&[0xC8, 0x01]).uleb128(), Ok(200));
    }

    #[test]
    fn osu_string_should_be_absent_when_the_flag_is_zero() {
        assert_eq!(ByteReader::new(&[0x00]).osu_string(), Ok(None));
    }

    #[test]
    fn osu_string_should_read_a_two_byte_length() {
        let mut data = vec![0x0B, 0xC8, 0x01];
        data.extend([b'x'; 200]);
        assert_eq!(ByteReader::new(&data).osu_string(), Ok(Some("x".repeat(200))));
    }
}
