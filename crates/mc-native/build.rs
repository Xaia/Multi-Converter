use std::env;
use std::fs;
use std::path::{Path, PathBuf};

fn find_sdk_dir() -> PathBuf {
    if let Ok(dir) = env::var("MC_NATIVE_SDK_DIR") {
        let p = PathBuf::from(dir);
        if p.exists() {
            return p;
        }
    }
    let manifest_dir = PathBuf::from(env::var("CARGO_MANIFEST_DIR").unwrap());
    let workspace_root = manifest_dir
        .parent()
        .and_then(|p| p.parent())
        .expect("mc-native must live under crates/mc-native");
    workspace_root.join("vendor").join("sdk")
}

fn find_lib_by_prefix(lib_dir: &Path, prefixes: &[&str]) -> Option<String> {
    let entries = fs::read_dir(lib_dir).ok()?;
    let mut matches: Vec<String> = Vec::new();
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().to_string();
        #[cfg(target_os = "windows")]
        let Some(stem) = name.strip_suffix(".lib") else {
            continue;
        };
        #[cfg(not(target_os = "windows"))]
        let Some(stem) = name
            .strip_prefix("lib")
            .and_then(|s| s.strip_suffix(".so").or_else(|| s.strip_suffix(".a")).or_else(|| s.strip_suffix(".dylib")))
        else {
            continue;
        };

        for prefix in prefixes {
            if stem == *prefix || stem.starts_with(&format!("{prefix}-")) || stem.starts_with(&format!("{prefix}_")) {
                // Avoid debug suffix libraries when release exists
                if !stem.ends_with("_d") {
                    matches.push(stem.to_string());
                }
            }
        }
    }
    matches.sort_by_key(|s| s.len());
    matches.into_iter().next()
}

fn copy_runtime_dlls(sdk_dir: &Path) {
    #[cfg(target_os = "windows")]
    {
        let bin_dir = sdk_dir.join("bin");
        if !bin_dir.exists() {
            return;
        }
        let out_dir = PathBuf::from(env::var("OUT_DIR").unwrap());
        // OUT_DIR is target/<profile>/build/mc-native-.../out
        let profile_dir = out_dir
            .ancestors()
            .nth(3)
            .map(Path::to_path_buf);
        let Some(profile_dir) = profile_dir else {
            return;
        };
        let deps_dir = profile_dir.join("deps");
        for dst_dir in [&profile_dir, &deps_dir] {
            if !dst_dir.exists() {
                let _ = fs::create_dir_all(dst_dir);
            }
            if let Ok(entries) = fs::read_dir(&bin_dir) {
                for entry in entries.flatten() {
                    let path = entry.path();
                    if path.extension().and_then(|e| e.to_str()).map(|e| e.eq_ignore_ascii_case("dll")).unwrap_or(false) {
                        let target = dst_dir.join(entry.file_name());
                        let needs_copy = match (fs::metadata(&path), fs::metadata(&target)) {
                            (Ok(src_m), Ok(dst_m)) => src_m.len() != dst_m.len(),
                            _ => true,
                        };
                        if needs_copy {
                            let _ = fs::copy(&path, &target);
                        }
                    }
                }
            }
        }
    }
    #[cfg(not(target_os = "windows"))]
    {
        let _ = sdk_dir;
    }
}

fn main() {
    println!("cargo:rerun-if-env-changed=MC_NATIVE_SDK_DIR");
    println!("cargo:rerun-if-changed=src/ffi.rs");
    println!("cargo:rerun-if-changed=cpp/native_bridge.h");
    println!("cargo:rerun-if-changed=cpp/native_bridge.cpp");

    let sdk_dir = find_sdk_dir();
    let include_dir = sdk_dir.join("include");
    let lib_dir = sdk_dir.join("lib");

    if !include_dir.join("OpenColorIO").join("OpenColorIO.h").exists()
        || !include_dir.join("OpenEXR").join("ImfInputFile.h").exists()
    {
        panic!(
            "Native OpenColorIO / OpenEXR SDK not found at {}.\n\
             Run `scripts/build_native_deps.ps1` (Windows) or `scripts/build_native_deps.sh` (Linux), \
             or set MC_NATIVE_SDK_DIR to an existing install prefix.",
            sdk_dir.display()
        );
    }

    let mut build = cxx_build::bridge("src/ffi.rs");
    build
        .file("cpp/native_bridge.cpp")
        .include("cpp")
        .include(&include_dir)
        .include(include_dir.join("OpenEXR"))
        .include(include_dir.join("Imath"))
        .include(include_dir.join("OpenColorIO"));

    let target_env = env::var("CARGO_CFG_TARGET_ENV").unwrap_or_default();
    if target_env == "msvc" {
        build
            .flag("/std:c++17")
            .flag("/EHsc")
            .define("NOMINMAX", None)
            .define("WIN32_LEAN_AND_MEAN", None);
    } else {
        build.flag_if_supported("-std=c++17");
    }

    build.compile("mc_native_bridge");

    let search_lib_dir = if lib_dir.exists() {
        lib_dir.clone()
    } else {
        sdk_dir.join("lib64")
    };

    println!("cargo:rustc-link-search=native={}", search_lib_dir.display());
    #[cfg(not(target_os = "windows"))]
    {
        let lib64 = sdk_dir.join("lib64");
        if lib64.exists() && lib64 != search_lib_dir {
            println!("cargo:rustc-link-search=native={}", lib64.display());
        }
        println!("cargo:rustc-link-arg=-Wl,-rpath,$ORIGIN");
        println!("cargo:rustc-link-arg=-Wl,-rpath,$ORIGIN/lib");
        println!("cargo:rustc-link-arg=-Wl,-rpath,{}", search_lib_dir.display());
    }

    for (label, prefixes) in [
        ("OpenColorIO", &["OpenColorIO"][..]),
        ("OpenEXR", &["OpenEXR"][..]),
        ("OpenEXRCore", &["OpenEXRCore"][..]),
        ("Imath", &["Imath"][..]),
        ("Iex", &["Iex"][..]),
        ("IlmThread", &["IlmThread"][..]),
    ] {
        if let Some(lib_name) = find_lib_by_prefix(&search_lib_dir, prefixes) {
            println!("cargo:rustc-link-lib=dylib={lib_name}");
        } else {
            panic!("Could not find {label} library in {}", search_lib_dir.display());
        }
    }

    copy_runtime_dlls(&sdk_dir);
}
