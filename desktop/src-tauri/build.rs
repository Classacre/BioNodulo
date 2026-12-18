include!("src/command_list.rs");

fn main() {
    // tauri-build names the files it watches itself, so Cargo no longer
    // reruns this script for any other change.
    println!("cargo:rerun-if-changed=src/command_list.rs");
    // With an application manifest every command needs a capability, also
    // from the bundled pages; without one, commands answer any bundled page.
    let attributes = tauri_build::Attributes::new()
        .app_manifest(tauri_build::AppManifest::new().commands(APP_COMMANDS));
    tauri_build::try_build(attributes).expect("failed to run tauri-build");
}
