use std::path::PathBuf;

fn main() {
    #[cfg(target_os = "windows")]
    {
        let manifest_dir = PathBuf::from(std::env::var("CARGO_MANIFEST_DIR").unwrap());
        let icon_path = manifest_dir
            .parent()
            .and_then(|p| p.parent())
            .map(|root| root.join("icon.ico"));

        if let Some(icon) = icon_path.filter(|p| p.is_file()) {
            println!("cargo:rerun-if-changed={}", icon.display());
            let mut res = winresource::WindowsResource::new();
            res.set_icon(icon.to_string_lossy().as_ref())
                .set("ProductName", "Multi-Converter")
                .set(
                    "FileDescription",
                    "Fast native video, image sequence, EXR/ACES & quick-edit tool",
                )
                .set("OriginalFilename", "Multi-Converter.exe");
            res.compile().expect("Failed to embed Windows icon resource");
        } else {
            println!("cargo:warning=icon.ico not found at workspace root; exe icon not embedded");
        }
    }
}
