//! `hoveraim --version` is read by the installers (hoveraim-setup.sh / .ps1 Get-ToolVersion).
#[test]
fn version_flag_should_print_hoveraim_and_the_workspace_version() {
    let out = std::process::Command::new(env!("CARGO_BIN_EXE_hoveraim"))
        .arg("--version")
        .output()
        .unwrap();
    assert_eq!(
        String::from_utf8_lossy(&out.stdout),
        format!("hoveraim {}\n", env!("CARGO_PKG_VERSION"))
    );
}
