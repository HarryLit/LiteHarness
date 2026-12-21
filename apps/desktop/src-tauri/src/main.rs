#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{collections::HashMap, io::{BufRead, BufReader, Write}, process::{Child, ChildStdin, Command, Stdio}, sync::{Arc, Mutex}};
use tauri::{ipc::Channel, Manager, WebviewWindow};

type Channels = Arc<Mutex<HashMap<String, Channel<serde_json::Value>>>>;

struct Backend {
    input: Mutex<ChildStdin>,
    child: Mutex<Child>,
    channels: Channels,
}

impl Drop for Backend {
    fn drop(&mut self) {
        if let Ok(mut child) = self.child.lock() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn trusted_window(window: &WebviewWindow) -> bool {
    window.label() == "main" && window.url().is_ok_and(|url| {
        (url.scheme() == "http" && url.host_str() == Some("tauri.localhost")) ||
        (url.scheme() == "tauri" && url.host_str() == Some("localhost"))
    })
}

#[tauri::command]
fn desktop_request(window: WebviewWindow, state: tauri::State<'_, Backend>, id: String,
                   request: serde_json::Value, on_event: Channel<serde_json::Value>) -> Result<(), String> {
    if !trusted_window(&window) || id.is_empty() || id.len() > 64 ||
        !id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-') {
        return Err("Invalid Desktop request".into());
    }
    {
        let mut channels = state.channels.lock().map_err(|_| "Bridge unavailable")?;
        if channels.len() >= 32 || channels.contains_key(&id) { return Err("Bridge busy".into()); }
        channels.insert(id.clone(), on_event);
    }
    let message = serde_json::json!({"type": "request", "id": id, "request": request});
    let result = state.input.lock().map_err(|_| "Bridge unavailable")
        .and_then(|mut input| writeln!(input, "{}", message).map_err(|_| "Bridge unavailable"));
    if result.is_err() {
        if let Ok(mut channels) = state.channels.lock() { channels.remove(&id); }
    }
    result.map_err(str::to_string)
}

#[tauri::command]
fn desktop_cancel(window: WebviewWindow, state: tauri::State<'_, Backend>, id: String) -> Result<(), String> {
    if !trusted_window(&window) { return Err("Invalid Desktop request".into()); }
    let message = serde_json::json!({"type": "cancel", "id": id});
    let mut input = state.input.lock().map_err(|_| "Bridge unavailable")?;
    writeln!(input, "{}", message).map_err(|_| "Bridge unavailable".to_string())
}

#[tauri::command]
fn desktop_restart(window: WebviewWindow, app: tauri::AppHandle, state: tauri::State<'_, Backend>) -> Result<(), String> {
    if !trusted_window(&window) { return Err("Invalid Desktop request".into()); }
    {
        let mut child = state.child.lock().map_err(|_| "Bridge unavailable")?;
        let _ = child.kill();
        let _ = child.wait();
    }
    app.restart();
}

#[tauri::command]
fn desktop_open_link(window: WebviewWindow, url: String) -> Result<(), String> {
    if !trusted_window(&window) || url.len() > 2048 { return Err("Invalid link".into()); }
    let parsed = tauri::Url::parse(&url).map_err(|_| "Invalid link")?;
    if !matches!(parsed.scheme(), "http" | "https") || parsed.host_str().is_none() ||
        !parsed.username().is_empty() || parsed.password().is_some() {
        return Err("Invalid link".into());
    }
    Command::new("rundll32.exe").args(["url.dll,FileProtocolHandler", &url])
        .spawn().map_err(|_| "Could not open link".to_string())?;
    Ok(())
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_frame::FramePluginBuilder::new().auto_titlebar(true).titlebar_height(36).button_width(46).build())
        .plugin(tauri::plugin::Builder::<tauri::Wry, ()>::new("desktop-navigation").on_navigation(|window, url| {
            window.label() == "main" &&
                ((url.scheme() == "http" && url.host_str() == Some("tauri.localhost")) ||
                 (url.scheme() == "tauri" && url.host_str() == Some("localhost")))
        }).build())
        .setup(|app| {
            let binary = app.path().resource_dir()?.join("sidecar").join("liteharness-backend").join("liteharness-backend.exe");
            let mut command = Command::new(binary);
            command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
            #[cfg(windows)]
            { use std::os::windows::process::CommandExt; command.creation_flags(0x08000000); }
            let mut child = command.spawn()?;
            let input = child.stdin.take().ok_or("Backend stdin unavailable")?;
            let output = child.stdout.take().ok_or("Backend stdout unavailable")?;
            let channels: Channels = Arc::new(Mutex::new(HashMap::new()));
            let listeners = channels.clone();
            std::thread::spawn(move || {
                for line in BufReader::new(output).lines() {
                    let Ok(line) = line else { break };
                    let Ok(value) = serde_json::from_str::<serde_json::Value>(&line) else { break };
                    let Some(id) = value.get("id").and_then(|v| v.as_str()) else { break };
                    let terminal = matches!(value.get("type").and_then(|v| v.as_str()), Some("complete" | "cancelled" | "error"));
                    if let Ok(mut map) = listeners.lock() {
                        if let Some(channel) = map.get(id) { let _ = channel.send(value.clone()); }
                        if terminal { map.remove(id); }
                    }
                }
                if let Ok(mut map) = listeners.lock() {
                    for (_, channel) in map.drain() { let _ = channel.send(serde_json::json!({"type":"error", "message":"Backend disconnected"})); }
                }
            });
            app.manage(Backend { input: Mutex::new(input), child: Mutex::new(child), channels });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![desktop_request, desktop_cancel, desktop_restart, desktop_open_link])
        .build(tauri::generate_context!())
        .expect("failed to start LiteHarness Desktop");
    app.run(|_, _| {});
}
