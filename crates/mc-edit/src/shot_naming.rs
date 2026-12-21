use std::sync::OnceLock;

use regex::Regex;

fn name_re() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^(.*?)(\d+)$").unwrap())
}

pub fn parse_numbered_name(name: &str) -> (String, i64, usize) {
    let text = name.trim();
    if let Some(caps) = name_re().captures(text) {
        let prefix = caps[1].to_string();
        let digits = &caps[2];
        let num = digits.parse::<i64>().unwrap_or(0);
        (prefix, num, digits.len())
    } else {
        (text.to_string(), 0, 0)
    }
}

/// Build `count` sequential shot names from two examples, e.g. `sh0010`, `sh0020`, 10 -> `sh0010..sh0100`.
pub fn resolve_shot_names(
    first_name: &str,
    second_name: &str,
    count: usize,
    use_prefix: bool,
) -> Vec<String> {
    let count = count.max(1);
    let first = if first_name.trim().is_empty() {
        "shot_001"
    } else {
        first_name.trim()
    };
    let second = if second_name.trim().is_empty() {
        first
    } else {
        second_name.trim()
    };

    let (prefix1, num1, pad1) = parse_numbered_name(first);
    let (_prefix2, num2, pad2) = parse_numbered_name(second);
    let prefix = if use_prefix { prefix1 } else { String::new() };
    let pad = pad1
        .max(pad2)
        .max(num1.abs().to_string().len())
        .max(num2.abs().to_string().len());

    if count == 1 {
        return vec![first.to_string()];
    }

    if num1 == 0 && num2 == 0 {
        let width = pad.max(3);
        return (1..=count)
            .map(|i| format!("{prefix}{i:0width$}"))
            .collect();
    }

    let mut step = num2 - num1;
    if step == 0 {
        step = 1;
    }

    (0..count)
        .map(|idx| {
            let number = num1 + (idx as i64) * step;
            if pad > 0 && number >= 0 {
                format!("{prefix}{number:0pad$}")
            } else {
                format!("{prefix}{number}")
            }
        })
        .collect()
}

pub fn preview_shot_names(
    first_name: &str,
    second_name: &str,
    count: usize,
    use_prefix: bool,
    max_show: usize,
) -> String {
    let names = resolve_shot_names(first_name, second_name, count, use_prefix);
    if names.len() <= max_show {
        names.join(", ")
    } else {
        format!("{} … {}", names[..max_show].join(", "), names.last().unwrap())
    }
}
