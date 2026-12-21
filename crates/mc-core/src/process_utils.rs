use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Configure a `Command` so it does not flash a console window on Windows.
pub fn configure_command(cmd: &mut Command) -> &mut Command {
    #[cfg(windows)]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd
}

pub fn resolve_ffprobe_path(ffmpeg_path: &str, explicit_ffprobe: &str) -> String {
    let explicit = explicit_ffprobe.trim().trim_matches(|c| c == '"' || c == '\'');
    if !explicit.is_empty() {
        return explicit.to_string();
    }
    let ff = ffmpeg_path.trim().trim_matches(|c| c == '"' || c == '\'');
    if !ff.is_empty() && ff != "ffmpeg" && ff != "ffmpeg.exe" {
        let p = Path::new(ff);
        let sibling_name = if p
            .file_name()
            .and_then(|n| n.to_str())
            .map(|n| n.to_ascii_lowercase().ends_with(".exe"))
            .unwrap_or(false)
        {
            "ffprobe.exe"
        } else {
            "ffprobe"
        };
        let sibling = p.with_file_name(sibling_name);
        if sibling.is_file() {
            return sibling.to_string_lossy().to_string();
        }
    }
    "ffprobe".to_string()
}

pub fn check_tool_version(bin: &str) -> Result<String, String> {
    let mut cmd = Command::new(bin);
    cmd.arg("-version")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    configure_command(&mut cmd);
    let output = cmd.output().map_err(|e| format!("Not found ({e})"))?;
    if !output.status.success() {
        return Err(format!("Exit code {:?}", output.status.code()));
    }
    let first_line = String::from_utf8_lossy(&output.stdout)
        .lines()
        .next()
        .unwrap_or("Available")
        .trim()
        .to_string();
    Ok(first_line)
}

pub fn resolve_file_collision(
    output_path: &Path,
    policy: crate::settings::CollisionPolicy,
) -> (Option<PathBuf>, bool) {
    if !output_path.exists() {
        return (Some(output_path.to_path_buf()), false);
    }
    match policy {
        crate::settings::CollisionPolicy::Overwrite => (Some(output_path.to_path_buf()), false),
        crate::settings::CollisionPolicy::SkipExisting => (None, true),
        crate::settings::CollisionPolicy::IncrementFilename => {
            let stem = output_path
                .file_stem()
                .and_then(|s| s.to_str())
                .unwrap_or("output");
            let ext = output_path
                .extension()
                .and_then(|s| s.to_str())
                .unwrap_or("");
            let parent = output_path.parent().unwrap_or_else(|| Path::new("."));
            let mut counter = 1u32;
            loop {
                let name = if ext.is_empty() {
                    format!("{stem}_{counter:03}")
                } else {
                    format!("{stem}_{counter:03}.{ext}")
                };
                let candidate = parent.join(name);
                if !candidate.exists() {
                    return (Some(candidate), false);
                }
                counter += 1;
            }
        }
    }
}

pub fn format_elapsed(seconds: f64) -> String {
    if seconds < 0.0 || !seconds.is_finite() {
        return "--:--".to_string();
    }
    let total_secs = seconds as u64;
    let hours = total_secs / 3600;
    let minutes = (total_secs % 3600) / 60;
    let secs = total_secs % 60;
    let millis = ((seconds - seconds.floor()) * 1000.0) as u64;
    if hours > 0 {
        format!("{hours}h {minutes}m {secs}s")
    } else if minutes > 0 {
        format!("{minutes}m {secs}s")
    } else if secs > 0 {
        format!("{secs}.{millis:03}s")
    } else {
        format!("{millis}ms")
    }
}
