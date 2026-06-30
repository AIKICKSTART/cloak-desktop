use serde::Serialize;
use std::env;
use std::path::PathBuf;
use std::process::Command;

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProviderToolStatus {
    id: &'static str,
    label: &'static str,
    command: &'static str,
    installed: bool,
    authenticated: bool,
    auth_status: String,
    install_hint: &'static str,
    auth_hint: &'static str,
}

#[tauri::command]
pub fn check_provider_tools() -> Vec<ProviderToolStatus> {
    PROVIDER_TOOLS
        .iter()
        .map(|tool| {
            let installed = command_exists(tool.command);
            let authenticated = installed && command_authenticated(tool);
            ProviderToolStatus {
                id: tool.id,
                label: tool.label,
                command: tool.command,
                installed,
                authenticated,
                auth_status: auth_status(installed, authenticated),
                install_hint: tool.install_hint,
                auth_hint: tool.auth_hint,
            }
        })
        .collect()
}

struct ProviderTool {
    id: &'static str,
    label: &'static str,
    command: &'static str,
    install_hint: &'static str,
    auth_hint: &'static str,
}

const PROVIDER_TOOLS: &[ProviderTool] = &[
    ProviderTool {
        id: "pi",
        label: "Pi agent CLI",
        command: "pi",
        install_hint: "npm i -g @mariozechner/pi-coding-agent",
        auth_hint: "pi /login, then run scripts\\pi-proxy.ps1",
    },
    ProviderTool {
        id: "codex",
        label: "Codex CLI",
        command: "codex",
        install_hint: "npm i -g @openai/codex",
        auth_hint: "codex login",
    },
    ProviderTool {
        id: "claude",
        label: "Claude Code CLI",
        command: "claude",
        install_hint: "npm i -g @anthropic-ai/claude-code",
        auth_hint: "claude login",
    },
];

fn command_exists(command: &str) -> bool {
    let lookup = if cfg!(windows) { "where.exe" } else { "which" };
    Command::new(lookup)
        .arg(command)
        .env("PATH", cli_path())
        .output()
        .map(|output| output.status.success())
        .unwrap_or(false)
}

fn command_authenticated(tool: &ProviderTool) -> bool {
    match tool.id {
        "codex" => command_stdout_contains(tool.command, &["login", "status"], "Logged in"),
        "claude" => command_stdout_contains(tool.command, &["auth", "status"], "\"loggedIn\": true"),
        "pi" => command_succeeds(tool.command, &["--version"]),
        _ => false,
    }
}

fn auth_status(installed: bool, authenticated: bool) -> String {
    if !installed {
        "missing".to_string()
    } else if authenticated {
        "auth ok".to_string()
    } else {
        "auth missing".to_string()
    }
}

fn command_stdout_contains(command: &str, args: &[&str], needle: &str) -> bool {
    command_output(command, args)
        .map(|output| {
            let output_text = format!(
                "{}\n{}",
                String::from_utf8_lossy(&output.stdout),
                String::from_utf8_lossy(&output.stderr)
            );
            output.status.success() && output_text.contains(needle)
        })
        .unwrap_or(false)
}

fn command_succeeds(command: &str, args: &[&str]) -> bool {
    command_output(command, args)
        .map(|output| output.status.success())
        .unwrap_or(false)
}

fn command_output(command: &str, args: &[&str]) -> Option<std::process::Output> {
    let mut process = if cfg!(windows) {
        // cmd.exe is required so npm-installed `.cmd`/`.bat` shims (codex.cmd,
        // claude.cmd) resolve. Pass the command and each arg as separate argv
        // entries — never join them into one shell string — so std applies its
        // batch-argument escaping instead of leaving metacharacters unquoted.
        let mut process = Command::new("cmd");
        process.args(["/D", "/S", "/C"]);
        process.arg(command);
        process.args(args);
        process
    } else {
        let mut process = Command::new(command);
        process.args(args);
        process
    };
    process.env("PATH", cli_path()).output().ok()
}

fn cli_path() -> String {
    let mut entries: Vec<PathBuf> = Vec::new();
    if let Ok(profile) = env::var("USERPROFILE") {
        let home = PathBuf::from(profile);
        entries.push(home.join("AppData").join("Roaming").join("npm"));
        entries.push(home.join(".local").join("bin"));
        entries.push(home.join("AppData").join("Local").join("OpenAI").join("Codex").join("bin"));
    }
    if let Ok(existing) = env::var("PATH") {
        entries.extend(env::split_paths(&existing));
    }
    env::join_paths(entries.into_iter().filter(|path| path.exists()))
        .unwrap_or_default()
        .to_string_lossy()
        .to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn provider_status_contains_local_cli_options() {
        let ids: Vec<&str> = check_provider_tools()
            .into_iter()
            .map(|tool| tool.id)
            .collect();
        assert!(ids.contains(&"pi"));
        assert!(ids.contains(&"codex"));
        assert!(ids.contains(&"claude"));
    }
}
