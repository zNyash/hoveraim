//! The AOT simulator compiled into this binary.

/// The published `HoverAim.Sim` executable, or `None` in a build made without
/// `HOVERAIM_SIM_EMBED` (a development build; tests don't need the real simulator).
pub fn embedded_sim() -> Option<&'static [u8]> {
    #[cfg(hoveraim_sim_embedded)]
    {
        static SIM: &[u8] = include_bytes!(env!("HOVERAIM_SIM_EMBED_PATH"));
        Some(SIM)
    }
    #[cfg(not(hoveraim_sim_embedded))]
    {
        None
    }
}
