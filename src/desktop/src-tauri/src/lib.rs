//! Gemini Bridge Desktop — Tauri 2 + WebView2 Rust 核心层。
//!
//! 负责：配置读写、本机 Gemini Bridge Native Host 协议通信、剪贴板与 Gemini 贴 @ 快捷键、
//! 系统托盘、全局热键、通知、单实例、窗口几何持久化与文件夹选择。

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicIsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, WindowEvent};
use tauri_plugin_dialog::DialogExt;
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
use tauri_plugin_notification::NotificationExt;

const HOTKEY_STRING: &str = "Alt+Shift+G";
const HOTKEY_FALLBACK: &str = "Alt+Shift+F9";
const APP_VERSION: &str = env!("CARGO_PKG_VERSION");

fn env_hotkey() -> Option<String> {
    std::env::var("GB_HOTKEY")
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty())
}

fn effective_hotkey(cfg: &AppConfig) -> String {
    if let Some(env_key) = env_hotkey() {
        return env_key;
    }
    let configured = cfg.hotkey.trim();
    if configured.is_empty() {
        HOTKEY_STRING.to_string()
    } else {
        configured.to_string()
    }
}

// ---------------------------------------------------------------------------
// 配置
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default, rename_all = "camelCase")]
struct AppConfig {
    connector_name: String,
    theme: String,
    sound_enabled: bool,
    task_done_sound: bool,
    auto_check_updates: bool,
    sound_volume: i32,
    hotkey_enabled: bool,
    hotkey: String,
    paste_directly_into_gemini: bool,
    goal_mode_enabled: bool,
    auto_approve_all: bool,
    context_limit_tokens: i64,
    bridge_state_dir: String,
    current_project: String,
    window_geometry: String,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            connector_name: "Gemini Bridge".into(),
            theme: "auto".into(),
            sound_enabled: true,
            task_done_sound: true,
            auto_check_updates: true,
            sound_volume: 80,
            hotkey_enabled: false,
            hotkey: HOTKEY_STRING.into(),
            paste_directly_into_gemini: true,
            goal_mode_enabled: false,
            auto_approve_all: false,
            context_limit_tokens: 256000,
            bridge_state_dir: String::new(),
            current_project: String::new(),
            window_geometry: String::new(),
        }
    }
}

impl AppConfig {
    fn sanitized(mut self) -> Self {
        let name = self.connector_name.trim().to_string();
        self.connector_name = if name.is_empty() {
            "Gemini Bridge".into()
        } else {
            name.chars().take(64).collect()
        };
        let theme = self.theme.trim().to_lowercase();
        self.theme = match theme.as_str() {
            "light" | "dark" | "auto" => theme,
            _ => "auto".into(),
        };
        self.sound_volume = self.sound_volume.clamp(0, 100);
        let hk = self.hotkey.trim().to_string();
        self.hotkey = if hk.is_empty() || hk.chars().count() > 64 || hk.chars().any(|c| c.is_control()) {
            HOTKEY_STRING.into()
        } else {
            hk
        };
        if !matches!(self.context_limit_tokens, 128000 | 256000 | 1000000) {
            self.context_limit_tokens = 256000;
        }
        let dir = self.bridge_state_dir.trim().to_string();
        self.bridge_state_dir = if is_safe_state_dir(&dir) { dir } else { String::new() };
        self.current_project = self.current_project.trim().chars().take(64).collect();
        let geom = self.window_geometry.trim().to_string();
        self.window_geometry = if parse_geometry(&geom).is_some() { geom } else { String::new() };
        self
    }
}

fn local_app_data() -> PathBuf {
    std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            PathBuf::from(std::env::var("USERPROFILE").unwrap_or_default()).join("AppData\\Local")
        })
}

fn desktop_config_dir() -> PathBuf {
    if let Ok(v) = std::env::var("GEMINI_BRIDGE_DESKTOP_DIR") {
        let t = v.trim();
        if !t.is_empty() {
            return PathBuf::from(t);
        }
    }
    local_app_data().join("GeminiBridgeDesktop")
}

fn config_file_path() -> PathBuf {
    desktop_config_dir().join("config.json")
}

fn state_dir_for(cfg: &AppConfig) -> PathBuf {
    if let Ok(v) = std::env::var("GEMINI_BRIDGE_STATE_DIR") {
        let t = v.trim();
        if !t.is_empty() {
            return PathBuf::from(t);
        }
    }
    if !cfg.bridge_state_dir.trim().is_empty() {
        return PathBuf::from(cfg.bridge_state_dir.trim());
    }
    let dir = local_app_data().join("GeminiBridge");
    if dir.is_dir() {
        return dir;
    }
    PathBuf::from(std::env::var("USERPROFILE").unwrap_or_default())
        .join(".gemini")
        .join("bridge")
}

fn load_config_from_disk() -> AppConfig {
    let path = config_file_path();
    match fs::read_to_string(&path) {
        Ok(txt) => serde_json::from_str::<AppConfig>(&txt)
            .unwrap_or_default()
            .sanitized(),
        Err(_) => AppConfig::default(),
    }
}

fn persist_config(cfg: &AppConfig) -> Result<AppConfig, String> {
    let clean = cfg.clone().sanitized();
    let dir = desktop_config_dir();
    fs::create_dir_all(&dir).map_err(|e| format!("创建配置目录失败：{e}"))?;
    let text = serde_json::to_string_pretty(&clean).map_err(|e| e.to_string())?;
    let path = dir.join("config.json");
    let tmp = dir.join("config.json.tmp");
    fs::write(&tmp, format!("{text}\n")).map_err(|e| format!("写入配置失败：{e}"))?;
    if fs::rename(&tmp, &path).is_err() {
        let _ = fs::remove_file(&path);
        fs::rename(&tmp, &path).map_err(|e| format!("替换配置失败：{e}"))?;
    }
    Ok(clean)
}

fn parse_geometry(geom: &str) -> Option<(u32, u32, i32, i32)> {
    // 形如 1200x800+100-60（内部单位为物理像素）
    let s = geom.trim();
    let x_idx = s.find('x')?;
    let w: u32 = s[..x_idx].parse().ok()?;
    let rest = &s[x_idx + 1..];
    let sign_idx = rest.find(['+', '-'])?;
    let h: u32 = rest[..sign_idx].parse().ok()?;
    if w < 400 || h < 300 {
        return None;
    }
    let coords = &rest[sign_idx..];
    let second = coords[1..].find(['+', '-'])? + 1;
    let x: i32 = coords[..second].parse().ok()?;
    let y: i32 = coords[second..].parse().ok()?;
    Some((w, h, x, y))
}

// ---------------------------------------------------------------------------
// 运行时状态与 Native Host 桥接
// ---------------------------------------------------------------------------

struct RuntimeState {
    config: Mutex<AppConfig>,
    bridge: Mutex<Option<Child>>,
    hotkey: Mutex<String>,
    hotkey_registered: AtomicBool,
    hotkey_fallback: AtomicBool,
    tray_hint_shown: AtomicBool,
}

impl RuntimeState {
    fn new(cfg: AppConfig) -> Self {
        let initial_hotkey = effective_hotkey(&cfg);
        Self {
            config: Mutex::new(cfg),
            bridge: Mutex::new(None),
            hotkey: Mutex::new(initial_hotkey),
            hotkey_registered: AtomicBool::new(false),
            hotkey_fallback: AtomicBool::new(false),
            tray_hint_shown: AtomicBool::new(false),
        }
    }

    fn cfg(&self) -> AppConfig {
        self.config.lock().map(|g| g.clone()).unwrap_or_default()
    }

    fn kill_bridge(&self) {
        if let Ok(mut guard) = self.bridge.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

fn is_safe_state_dir(raw: &str) -> bool {
    if raw.is_empty() {
        return true;
    }
    if raw.chars().any(|c| c.is_control() || matches!(c, '&' | '|' | '^' | '%' | '!' | '<' | '>' | '"')) {
        return false;
    }
    if raw.starts_with("\\\\") || raw.starts_with("//") {
        return false;
    }
    let p = Path::new(raw);
    p.is_absolute()
}

fn spawn_native_host(state_dir: &Path) -> Result<Child, String> {
    let dir_str = state_dir.to_string_lossy();
    if !is_safe_state_dir(&dir_str) {
        return Err("状态目录路径不合法或包含不支持的字符。".to_string());
    }
    let host = state_dir.join("native-host.cmd");
    if !host.is_file() {
        return Err(format!("未找到本机 Native Host 入口：{}", host.display()));
    }
    let mut cmd = Command::new("cmd.exe");
    cmd.args(["/D", "/C", "call"]).arg(&host);
    cmd.current_dir(state_dir);
    cmd.env("GEMINI_BRIDGE_STATE_DIR", state_dir);
    cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    cmd.spawn().map_err(|e| format!("启动 Native Host 失败：{e}"))
}

fn exchange(child: &mut Child, request: &Value) -> Result<Value, String> {
    let encoded = serde_json::to_vec(request).map_err(|e| e.to_string())?;
    {
        let stdin = child.stdin.as_mut().ok_or_else(|| "Native Host stdin 不可用".to_string())?;
        stdin
            .write_all(&(encoded.len() as u32).to_le_bytes())
            .map_err(|e| format!("写入 Native Host 失败：{e}"))?;
        stdin
            .write_all(&encoded)
            .map_err(|e| format!("写入 Native Host 失败：{e}"))?;
        stdin.flush().map_err(|e| format!("刷新 Native Host 失败：{e}"))?;
    }
    let stdout = child.stdout.as_mut().ok_or_else(|| "Native Host stdout 不可用".to_string())?;
    let mut header = [0u8; 4];
    stdout
        .read_exact(&mut header)
        .map_err(|e| format!("读取 Native Host 响应失败：{e}"))?;
    let len = u32::from_le_bytes(header) as usize;
    if len == 0 || len > 8 * 1024 * 1024 {
        return Err(format!("无效的 Native Host 响应长度：{len}"));
    }
    let mut body = vec![0u8; len];
    stdout
        .read_exact(&mut body)
        .map_err(|e| format!("读取 Native Host 响应正文失败：{e}"))?;
    let resp: Value = serde_json::from_slice(&body).map_err(|e| format!("解析 Native Host 响应失败：{e}"))?;
    if resp.get("ok") == Some(&Value::Bool(true)) {
        Ok(resp.get("data").cloned().unwrap_or(Value::Null))
    } else {
        let msg = resp
            .pointer("/error/message")
            .and_then(|v| v.as_str())
            .unwrap_or("本机 Bridge 操作失败");
        Err(msg.to_string())
    }
}

fn call_bridge(state: &RuntimeState, request: &Value) -> Result<Value, String> {
    let cfg = state.cfg();
    let state_dir = state_dir_for(&cfg);
    let mut guard = state
        .bridge
        .lock()
        .map_err(|_| "Bridge 状态锁异常".to_string())?;
    let mut last_err = String::new();
    for attempt in 0..3 {
        if guard.is_none() {
            match spawn_native_host(&state_dir) {
                Ok(child) => *guard = Some(child),
                Err(e) => {
                    last_err = e;
                    std::thread::sleep(Duration::from_millis(120 * (attempt + 1)));
                    continue;
                }
            }
        }
        let child = guard.as_mut().expect("child exists");
        match exchange(child, request) {
            Ok(data) => return Ok(data),
            Err(e) => {
                last_err = e;
                if let Some(mut c) = guard.take() {
                    let _ = c.kill();
                    let _ = c.wait();
                }
                if attempt < 2 {
                    std::thread::sleep(Duration::from_millis(150 * (attempt + 1)));
                }
            }
        }
    }
    Err(last_err)
}

// ---------------------------------------------------------------------------
// Windows 原生能力：剪贴板 / 快捷键 / Gemini 窗口 / 单实例
// ---------------------------------------------------------------------------

#[cfg(windows)]
mod win32 {
    use std::ffi::c_void;

    pub type HWND = *mut c_void;
    pub type HANDLE = *mut c_void;
    pub type BOOL = i32;
    pub type LPARAM = isize;

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct POINT {
        pub x: i32,
        pub y: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct RECT {
        pub left: i32,
        pub top: i32,
        pub right: i32,
        pub bottom: i32,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct KEYBDINPUT {
        pub w_vk: u16,
        pub w_scan: u16,
        pub dw_flags: u32,
        pub time: u32,
        pub dw_extra_info: usize,
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub union INPUT_UNION {
        pub ki: KEYBDINPUT,
        pub _pad: [u8; 32],
    }

    #[repr(C)]
    #[derive(Clone, Copy)]
    pub struct INPUT {
        pub r#type: u32,
        pub u: INPUT_UNION,
    }

    const _: [(); 40] = [(); std::mem::size_of::<INPUT>()];

    pub type EnumWindowsProc = Option<unsafe extern "system" fn(HWND, LPARAM) -> BOOL>;

    #[link(name = "user32")]
    extern "system" {
        pub fn EnumWindows(lp_enum_func: EnumWindowsProc, l_param: LPARAM) -> BOOL;
        pub fn IsWindowVisible(hwnd: HWND) -> BOOL;
        pub fn IsIconic(hwnd: HWND) -> BOOL;
        pub fn GetWindowTextW(hwnd: HWND, buf: *mut u16, max_count: i32) -> i32;
        pub fn GetWindowTextLengthW(hwnd: HWND) -> i32;
        pub fn GetWindowRect(hwnd: HWND, rect: *mut RECT) -> BOOL;
        pub fn GetForegroundWindow() -> HWND;
        pub fn SetForegroundWindow(hwnd: HWND) -> BOOL;
        pub fn ShowWindow(hwnd: HWND, cmd_show: i32) -> BOOL;
        pub fn GetWindowThreadProcessId(hwnd: HWND, pid: *mut u32) -> u32;
        pub fn FindWindowW(class_name: *const u16, window_name: *const u16) -> HWND;
        pub fn OpenClipboard(hwnd: HWND) -> BOOL;
        pub fn EmptyClipboard() -> BOOL;
        pub fn SetClipboardData(format: u32, mem: HANDLE) -> HANDLE;
        pub fn CloseClipboard() -> BOOL;
        pub fn SendInput(count: u32, inputs: *const INPUT, size: i32) -> u32;
        pub fn GetAsyncKeyState(vk: i32) -> i16;
        pub fn AllowSetForegroundWindow(pid: u32) -> BOOL;
        pub fn ReleaseCapture() -> BOOL;
        pub fn GetCursorPos(point: *mut POINT) -> BOOL;
        pub fn PostMessageW(hwnd: HWND, msg: u32, wparam: usize, lparam: LPARAM) -> BOOL;
    }

    #[link(name = "kernel32")]
    extern "system" {
        pub fn OpenProcess(access: u32, inherit: BOOL, pid: u32) -> HANDLE;
        pub fn QueryFullProcessImageNameW(hwnd: HANDLE, flags: u32, buf: *mut u16, size: *mut u32) -> BOOL;
        pub fn CloseHandle(handle: HANDLE) -> BOOL;
        pub fn GlobalAlloc(flags: u32, bytes: usize) -> HANDLE;
        pub fn GlobalLock(mem: HANDLE) -> *mut c_void;
        pub fn GlobalUnlock(mem: HANDLE) -> BOOL;
        pub fn GlobalFree(mem: HANDLE) -> HANDLE;
        pub fn CreateMutexW(attrs: *mut c_void, initial_owner: BOOL, name: *const u16) -> HANDLE;
        pub fn CreateEventW(attrs: *mut c_void, manual_reset: BOOL, initial_state: BOOL, name: *const u16) -> HANDLE;
        pub fn SetEvent(event: HANDLE) -> BOOL;
        pub fn WaitForSingleObject(handle: HANDLE, milliseconds: u32) -> u32;
        pub fn GetCurrentThreadId() -> u32;
        pub fn GetLastError() -> u32;
    }

    pub const SW_SHOW: i32 = 5;
    pub const SW_RESTORE: i32 = 9;
    pub const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
    pub const CF_UNICODETEXT: u32 = 13;
    pub const GMEM_MOVEABLE: u32 = 2;
    pub const INPUT_KEYBOARD: u32 = 1;
    pub const KEYEVENTF_KEYUP: u32 = 0x0002;
    pub const VK_CONTROL: u16 = 0x11;
    pub const VK_SHIFT: u16 = 0x10;
    pub const VK_MENU: u16 = 0x12;
    pub const VK_ESCAPE: u16 = 0x1B;
    pub const VK_O: u16 = 0x4F;
    pub const VK_V: u16 = 0x56;
    pub const ERROR_ALREADY_EXISTS: u32 = 183;
    pub const INFINITE: u32 = 0xFFFF_FFFF;
    pub const WM_NCLBUTTONDOWN: u32 = 0x00A1;
    pub const HTCAPTION: usize = 2;
}

fn to_wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

#[cfg(windows)]
fn set_clipboard_text(text: &str) -> bool {
    use win32::*;
    let data: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
    let bytes = data.len() * 2;
    unsafe {
        let mut opened = false;
        for _ in 0..5 {
            if OpenClipboard(std::ptr::null_mut()) != 0 {
                opened = true;
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        if !opened {
            return false;
        }
        EmptyClipboard();
        let hmem = GlobalAlloc(GMEM_MOVEABLE, bytes);
        if hmem.is_null() {
            CloseClipboard();
            return false;
        }
        let ptr = GlobalLock(hmem) as *mut u16;
        if ptr.is_null() {
            GlobalFree(hmem);
            CloseClipboard();
            return false;
        }
        std::ptr::copy_nonoverlapping(data.as_ptr(), ptr, data.len());
        GlobalUnlock(hmem);
        let ok = !SetClipboardData(CF_UNICODETEXT, hmem).is_null();
        if !ok {
            GlobalFree(hmem);
        }
        CloseClipboard();
        ok
    }
}

#[cfg(windows)]
fn get_window_title(hwnd: win32::HWND) -> String {
    unsafe {
        let len = win32::GetWindowTextLengthW(hwnd);
        if len <= 0 {
            return String::new();
        }
        let mut buf = vec![0u16; (len + 1) as usize];
        let n = win32::GetWindowTextW(hwnd, buf.as_mut_ptr(), len + 1);
        String::from_utf16_lossy(&buf[..n.max(0) as usize])
    }
}

#[cfg(windows)]
fn process_basename(pid: u32) -> String {
    use win32::*;
    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
        if handle.is_null() {
            return String::new();
        }
        let mut buf = vec![0u16; 512];
        let mut size = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(handle, 0, buf.as_mut_ptr(), &mut size) != 0;
        CloseHandle(handle);
        if !ok {
            return String::new();
        }
        let full = String::from_utf16_lossy(&buf[..size as usize]);
        full.rsplit(['\\', '/']).next().unwrap_or("").to_lowercase()
    }
}

#[cfg(windows)]
struct GeminiCandidate {
    score: i64,
    hwnd: usize,
}

#[cfg(windows)]
unsafe extern "system" fn enum_windows_cb(hwnd: win32::HWND, lparam: win32::LPARAM) -> win32::BOOL {
    use win32::*;
    let list = &mut *(lparam as *mut Vec<GeminiCandidate>);
    if IsWindowVisible(hwnd) == 0 {
        return 1;
    }
    let mut pid: u32 = 0;
    GetWindowThreadProcessId(hwnd, &mut pid);
    if pid == std::process::id() {
        return 1;
    }
    if process_basename(pid) != "gemini.exe" {
        return 1;
    }
    let minimized = IsIconic(hwnd) != 0;
    let mut rect = RECT { left: 0, top: 0, right: 0, bottom: 0 };
    GetWindowRect(hwnd, &mut rect);
    let w = rect.right - rect.left;
    let h = rect.bottom - rect.top;
    if !minimized && (w < 320 || h < 220) {
        return 1;
    }
    let title = get_window_title(hwnd).to_lowercase();
    let mut score: i64 = if !minimized { (w as i64) * (h as i64) } else { 0 };
    if title.contains("gemini") {
        score += 5_000_000;
    }
    if hwnd == GetForegroundWindow() {
        score += 10_000_000;
    }
    list.push(GeminiCandidate { score, hwnd: hwnd as usize });
    1
}

#[cfg(windows)]
fn find_gemini_window() -> Option<win32::HWND> {
    use win32::*;
    let mut list: Vec<GeminiCandidate> = Vec::new();
    unsafe {
        EnumWindows(Some(enum_windows_cb), &mut list as *mut _ as LPARAM);
    }
    list.sort_by_key(|c| -c.score);
    list.first().map(|c| c.hwnd as HWND)
}

#[cfg(windows)]
fn wait_modifiers_released(timeout_ms: u64) {
    use win32::*;
    let start = Instant::now();
    while start.elapsed() < Duration::from_millis(timeout_ms) {
        unsafe {
            let alt = (GetAsyncKeyState(VK_MENU as i32) as u16 & 0x8000) != 0;
            let shift = (GetAsyncKeyState(VK_SHIFT as i32) as u16 & 0x8000) != 0;
            let ctrl = (GetAsyncKeyState(VK_CONTROL as i32) as u16 & 0x8000) != 0;
            if !alt && !shift && !ctrl {
                return;
            }
        }
        std::thread::sleep(Duration::from_millis(15));
    }
}

#[cfg(windows)]
fn send_key_chord(vks: &[u16]) -> bool {
    use win32::*;
    if vks.is_empty() {
        return false;
    }
    let mut events: Vec<INPUT> = Vec::with_capacity(vks.len() * 2);
    for vk in vks {
        events.push(INPUT {
            r#type: INPUT_KEYBOARD,
            u: INPUT_UNION {
                ki: KEYBDINPUT { w_vk: *vk, w_scan: 0, dw_flags: 0, time: 0, dw_extra_info: 0 },
            },
        });
    }
    for vk in vks.iter().rev() {
        events.push(INPUT {
            r#type: INPUT_KEYBOARD,
            u: INPUT_UNION {
                ki: KEYBDINPUT { w_vk: *vk, w_scan: 0, dw_flags: KEYEVENTF_KEYUP, time: 0, dw_extra_info: 0 },
            },
        });
    }
    let sent = unsafe { SendInput(events.len() as u32, events.as_ptr(), std::mem::size_of::<INPUT>() as i32) };
    sent == events.len() as u32
}

#[cfg(windows)]
fn paste_impl(text: &str, new_chat: bool, paste: bool) -> Result<String, String> {
    use win32::*;
    if !set_clipboard_text(text) {
        return Err("写入系统剪贴板失败".into());
    }
    if !paste {
        return Ok("已复制到剪贴板".into());
    }
    let Some(hwnd) = find_gemini_window() else {
        return Ok("已复制到剪贴板（未检测到 Gemini 桌面端窗口）".into());
    };
    unsafe {
        if IsIconic(hwnd) != 0 {
            ShowWindow(hwnd, SW_RESTORE);
        }
        if GetForegroundWindow() != hwnd {
            SetForegroundWindow(hwnd);
            std::thread::sleep(Duration::from_millis(80));
        } else {
            std::thread::sleep(Duration::from_millis(30));
        }
    }
    wait_modifiers_released(250);
    if new_chat {
        send_key_chord(&[VK_CONTROL, VK_SHIFT, VK_O]);
        std::thread::sleep(Duration::from_millis(450));
    }
    send_key_chord(&[VK_SHIFT, VK_ESCAPE]);
    std::thread::sleep(Duration::from_millis(70));
    if send_key_chord(&[VK_CONTROL, VK_V]) {
        Ok(if new_chat {
            "已新开对话并粘贴到 Gemini".into()
        } else {
            "已自动聚焦输入框并粘贴到 Gemini".into()
        })
    } else {
        Ok("已复制到剪贴板，请直接按 Ctrl+V".into())
    }
}

#[cfg(not(windows))]
fn paste_impl(_text: &str, _new_chat: bool, _paste: bool) -> Result<String, String> {
    Err("当前平台不支持粘贴到 Gemini".into())
}

#[cfg(windows)]
static WAKE_EVENT_HANDLE: AtomicIsize = AtomicIsize::new(0);

#[cfg(windows)]
fn acquire_single_instance() -> bool {
    use win32::*;
    unsafe {
        // 命名事件：第二个实例只负责唤醒第一个实例（由第一个实例用 Tauri API 显示窗口，避免窗口状态不同步）
        let wake_name = to_wide("Local\\GeminiBridgeDesktopWakeEvent");
        let wake = CreateEventW(std::ptr::null_mut(), 0, 0, wake_name.as_ptr());
        let name = to_wide("Local\\GeminiBridgeDesktopTauriMutex");
        let handle = CreateMutexW(std::ptr::null_mut(), 0, name.as_ptr());
        if handle.is_null() {
            if !wake.is_null() {
                CloseHandle(wake);
            }
            return true;
        }
        if GetLastError() == ERROR_ALREADY_EXISTS {
            CloseHandle(handle);
            if !wake.is_null() {
                // 仅允许已运行的 Gemini Bridge 主窗口进程将自身切到前台
                let title = to_wide("Gemini Bridge");
                let hwnd = FindWindowW(std::ptr::null(), title.as_ptr());
                if !hwnd.is_null() {
                    let mut target_pid: u32 = 0;
                    GetWindowThreadProcessId(hwnd, &mut target_pid);
                    if target_pid != 0 {
                        let _ = AllowSetForegroundWindow(target_pid);
                    }
                }
                SetEvent(wake);
                CloseHandle(wake);
            } else {
                let title = to_wide("Gemini Bridge");
                let hwnd = FindWindowW(std::ptr::null(), title.as_ptr());
                if !hwnd.is_null() {
                    if IsIconic(hwnd) != 0 {
                        ShowWindow(hwnd, SW_RESTORE);
                    } else {
                        ShowWindow(hwnd, SW_SHOW);
                    }
                    SetForegroundWindow(hwnd);
                }
            }
            return false;
        }
        // 句柄保持打开状态，让互斥锁与唤醒事件随进程存续
        WAKE_EVENT_HANDLE.store(wake as isize, Ordering::SeqCst);
        let _ = handle;
        true
    }
}

#[cfg(not(windows))]
fn acquire_single_instance() -> bool {
    true
}

fn mention_prefix(connector_name: &str) -> String {
    let clean = connector_name.trim().trim_start_matches('@').trim();
    let name = if clean.is_empty() { "Gemini Bridge" } else { clean };
    format!("@{name} ")
}

fn trigger_paste_mention(app: &AppHandle) {
    let state = app.state::<Arc<RuntimeState>>();
    let cfg = state.cfg();
    let text = mention_prefix(&cfg.connector_name);
    let paste = cfg.paste_directly_into_gemini;
    std::thread::spawn(move || {
        let _ = paste_impl(&text, false, paste);
    });
}

// ---------------------------------------------------------------------------
// 窗口 / 托盘 / 通知辅助
// ---------------------------------------------------------------------------

fn notify(app: &AppHandle, title: &str, body: &str) {
    let _ = app
        .notification()
        .builder()
        .title(title)
        .body(body)
        .show();
}

fn show_main(app: &AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        // 仅在真正最小化时调用 unminimize（最大化状态下调用会把窗口还原成普通大小）
        let mut minimized = win.is_minimized().unwrap_or(false);
        #[cfg(windows)]
        if let Ok(hwnd) = win.hwnd() {
            minimized = minimized || unsafe { win32::IsIconic(hwnd.0) != 0 };
        }
        if minimized {
            let _ = win.unminimize();
        }
        let _ = win.show();
        let _ = win.set_focus();
        #[cfg(windows)]
        if let Ok(hwnd) = win.hwnd() {
            unsafe {
                win32::SetForegroundWindow(hwnd.0);
            }
        }
    }
}

fn show_main_page(app: &AppHandle, page: &str) {
    show_main(app);
    let _ = app.emit("navigate", page);
}

fn hide_tray_menu(app: &AppHandle) {
    if let Some(menu) = app.get_webview_window("tray-menu") {
        let _ = menu.hide();
    }
}

fn monitor_work_area(app: &AppHandle, x: i32, y: i32) -> (i32, i32, i32, i32) {
    if let Ok(monitors) = app.available_monitors() {
        for m in &monitors {
            let p = m.position();
            let s = m.size();
            if x >= p.x && x < p.x + s.width as i32 && y >= p.y && y < p.y + s.height as i32 {
                let a = m.work_area();
                return (a.position.x, a.position.y, a.size.width as i32, a.size.height as i32);
            }
        }
    }
    if let Ok(Some(m)) = app.primary_monitor() {
        let a = m.work_area();
        return (a.position.x, a.position.y, a.size.width as i32, a.size.height as i32);
    }
    (0, 0, 1280, 720)
}

fn show_tray_menu(app: &AppHandle, rect: tauri::Rect, cursor_x: f64, cursor_y: f64) {
    let Some(menu) = app.get_webview_window("tray-menu") else {
        return;
    };
    let (win_w, win_h) = menu
        .outer_size()
        .map(|s| (s.width as i32, s.height as i32))
        .unwrap_or((172, 203));
    let scale = menu.scale_factor().unwrap_or(1.0);
    let pad = (14.0 * scale).round() as i32;
    let icon_pos = rect.position.to_physical::<i32>(scale);
    let icon_size = rect.size.to_physical::<u32>(scale);
    // 托盘图标矩形缺失时退回到光标附近
    let (ix, iy, iw, ih) = if icon_size.width > 1 && icon_size.height > 1 {
        (
            icon_pos.x as f64,
            icon_pos.y as f64,
            icon_size.width as f64,
            icon_size.height as f64,
        )
    } else {
        (cursor_x - 12.0, cursor_y - 24.0, 24.0, 24.0)
    };
    let center_y = iy + ih / 2.0;
    let (wa_x, wa_y, wa_w, wa_h) = monitor_work_area(app, (ix + iw) as i32, center_y as i32);
    let margin = 4;
    let card_h = win_h - pad * 2;
    // 以图标为锚点：菜单左下角紧贴托盘图标右上角（补偿 Windows 11 悬停底框留白）
    let above = center_y > wa_y as f64 + wa_h as f64 / 2.0;
    let nudge_x = (10.0 * scale).round() as i32;
    let nudge_y = (4.0 * scale).round() as i32;
    let card_x = (ix + iw) as i32 - nudge_x;
    let card_y = if above {
        (iy as i32 + nudge_y - card_h).max(wa_y + margin)
    } else {
        ((iy + ih) as i32 - nudge_y).min(wa_y + wa_h - card_h - margin)
    };
    let mut x = card_x - pad;
    let mut y = card_y - pad;
    x = x
        .max(wa_x + margin)
        .min((wa_x + wa_w - win_w - margin).max(wa_x + margin));
    y = y
        .max(wa_y + margin)
        .min((wa_y + wa_h - win_h - margin).max(wa_y + margin));
    let _ = menu.set_position(tauri::PhysicalPosition::new(x, y));
    let _ = menu.show();
    let _ = menu.set_focus();
}

fn save_window_geometry(app: &AppHandle) {
    let Some(win) = app.get_webview_window("main") else {
        return;
    };
    if !win.is_visible().unwrap_or(false) || win.is_minimized().unwrap_or(false) {
        return;
    }
    let (Ok(size), Ok(pos)) = (win.inner_size(), win.outer_position()) else {
        return;
    };
    let geom = format!("{}x{}+{}+{}", size.width, size.height, pos.x, pos.y);
    if parse_geometry(&geom).is_none() {
        return;
    }
    let state = app.state::<Arc<RuntimeState>>();
    let mut cfg = match state.config.lock() {
        Ok(g) => g.clone(),
        Err(_) => return,
    };
    if cfg.window_geometry != geom {
        cfg.window_geometry = geom;
        let _ = persist_config(&cfg);
        if let Ok(mut guard) = state.config.lock() {
            *guard = cfg;
        }
    }
}

fn restore_window_geometry(app: &AppHandle) {
    let Some(win) = app.get_webview_window("main") else {
        return;
    };
    let state = app.state::<Arc<RuntimeState>>();
    let geom = state.cfg().window_geometry;
    let Some((w, h, x, y)) = parse_geometry(&geom) else {
        let _ = win.center();
        return;
    };
    let scale = win.scale_factor().unwrap_or(1.0);
    let min_w = (760.0 * scale).round() as u32;
    let min_h = (540.0 * scale).round() as u32;
    let w = w.max(min_w);
    let h = h.max(min_h);
    let mut max_w = 3840i64;
    let mut max_h = 2160i64;
    if let Ok(Some(monitor)) = win.primary_monitor() {
        max_w = monitor.size().width as i64;
        max_h = monitor.size().height as i64;
    }
    if (w as i64) > max_w || (h as i64) > max_h {
        let _ = win.center();
        return;
    }
    let cx = x.clamp(0, (max_w - w as i64).max(0) as i32);
    let cy = y.clamp(0, (max_h - h as i64).max(0) as i32);
    let _ = win.set_size(tauri::PhysicalSize::new(w, h));
    let _ = win.set_position(tauri::PhysicalPosition::new(cx, cy));
}

fn register_hotkey_with_fallback(app: &AppHandle, state: &RuntimeState) -> bool {
    let gs = app.global_shortcut();
    let primary = state
        .hotkey
        .lock()
        .map(|g| g.clone())
        .unwrap_or_else(|_| HOTKEY_STRING.to_string());
    let attempt = |key: &str| -> bool {
        match gs.register(key) {
            Ok(_) => true,
            Err(_) => gs.is_registered(key),
        }
    };
    if attempt(&primary) {
        state.hotkey_registered.store(true, Ordering::SeqCst);
        return true;
    }
    if primary == HOTKEY_STRING {
        let fallback = HOTKEY_FALLBACK;
        if attempt(fallback) {
            if let Ok(mut g) = state.hotkey.lock() {
                *g = fallback.to_string();
            }
            state.hotkey_fallback.store(true, Ordering::SeqCst);
            state.hotkey_registered.store(true, Ordering::SeqCst);
            return true;
        }
    }
    state.hotkey_registered.store(false, Ordering::SeqCst);
    false
}

// ---------------------------------------------------------------------------
// Tauri 命令
// ---------------------------------------------------------------------------

#[tauri::command]
fn get_config(state: State<Arc<RuntimeState>>) -> AppConfig {
    state.cfg()
}

#[tauri::command]
fn save_config(app: AppHandle, state: State<Arc<RuntimeState>>, config: AppConfig) -> Result<AppConfig, String> {
    let prev_theme = state.cfg().theme;
    let clean = persist_config(&config)?;
    // 仅在主题真正变化时同步原生标题栏，避免每次保存设置都触发 WebView2 主题刷新与重绘
    if prev_theme != clean.theme {
        apply_window_theme(&app, &clean);
    }
    if let Ok(mut guard) = state.config.lock() {
        *guard = clean.clone();
    }
    Ok(clean)
}

#[cfg(windows)]
fn set_caption_colors(hwnd: isize, dark: bool) {
    #[link(name = "dwmapi")]
    extern "system" {
        fn DwmSetWindowAttribute(hwnd: isize, attr: u32, pv: *const core::ffi::c_void, size: u32) -> i32;
    }
    const DWMWA_USE_IMMERSIVE_DARK_MODE: u32 = 20;
    const DWMWA_WINDOW_CORNER_PREFERENCE: u32 = 33;
    const DWMWA_BORDER_COLOR: u32 = 34;
    const DWMWA_CAPTION_COLOR: u32 = 35;
    const DWMWA_TEXT_COLOR: u32 = 36;
    // COLORREF = 0x00BBGGRR，与侧栏（tab 区）颜色保持一致
    let (caption, text, border): (u32, u32, u32) = if dark {
        (0x0017_1515, 0x00F7_F5F5, 0x003D_3A3A) // sidebar #151517, text #f5f5f7, border #3a3a3d
    } else {
        (0x00EE_E9E9, 0x001E_1C1C, 0x00CE_CBCB) // sidebar #e9e9ee, text #1c1c1e, border #cbcbce
    };
    let use_dark: i32 = if dark { 1 } else { 0 };
    // DWMWCP_ROUND = 2：无边框自绘标题栏下保留 Windows 11 窗口圆角与系统阴影
    let corner: i32 = 2;
    unsafe {
        let _ = DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, &corner as *const i32 as *const core::ffi::c_void, std::mem::size_of::<i32>() as u32);
        let _ = DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, &use_dark as *const i32 as *const core::ffi::c_void, std::mem::size_of::<i32>() as u32);
        let _ = DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR, &border as *const u32 as *const core::ffi::c_void, std::mem::size_of::<u32>() as u32);
        let _ = DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, &caption as *const u32 as *const core::ffi::c_void, std::mem::size_of::<u32>() as u32);
        let _ = DwmSetWindowAttribute(hwnd, DWMWA_TEXT_COLOR, &text as *const u32 as *const core::ffi::c_void, std::mem::size_of::<u32>() as u32);
    }
}

fn apply_window_theme(app: &AppHandle, cfg: &AppConfig) {
    let theme = match cfg.theme.as_str() {
        "light" => Some(tauri::Theme::Light),
        "dark" => Some(tauri::Theme::Dark),
        _ => None,
    };
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.set_theme(theme);
        #[cfg(windows)]
        {
            let dark = match theme {
                Some(tauri::Theme::Dark) => true,
                Some(tauri::Theme::Light) => false,
                _ => matches!(win.theme(), Ok(tauri::Theme::Dark)),
            };
            if let Ok(hwnd) = win.hwnd() {
                set_caption_colors(hwnd.0 as isize, dark);
            }
        }
    }
}

#[tauri::command]
async fn bridge_request(
    state: State<'_, Arc<RuntimeState>>,
    op: String,
    fields: Option<Value>,
) -> Result<Value, String> {
    let mut obj = serde_json::Map::new();
    obj.insert("v".into(), json!(1));
    obj.insert("op".into(), json!(op));
    if let Some(Value::Object(map)) = fields {
        for (k, v) in map {
            obj.insert(k, v);
        }
    }
    let st = Arc::clone(state.inner());
    let req = Value::Object(obj);
    tauri::async_runtime::spawn_blocking(move || call_bridge(&st, &req))
        .await
        .map_err(|e| format!("后台桥接任务异常：{e}"))?
}

#[tauri::command]
async fn paste_to_gemini(text: String, new_chat: bool, paste: bool) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || paste_impl(&text, new_chat, paste))
        .await
        .map_err(|e| format!("粘贴任务异常：{e}"))?
}

#[tauri::command]
fn copy_clipboard(text: String) -> Result<(), String> {
    #[cfg(windows)]
    {
        if set_clipboard_text(&text) {
            Ok(())
        } else {
            Err("写入系统剪贴板失败".into())
        }
    }
    #[cfg(not(windows))]
    {
        let _ = text;
        Err("当前平台不支持剪贴板".into())
    }
}

#[tauri::command]
fn open_external(target: String) -> Result<(), String> {
    let t = target.trim();
    if t.is_empty() || t.chars().any(|c| c.is_control()) {
        return Err("路径或地址无效".into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let mut cmd = if t.starts_with("http://") || t.starts_with("https://") {
            if t.chars().any(|c| c.is_whitespace() || matches!(c, '"' | '\'' | '<' | '>' | '`')) {
                return Err("网址包含非法字符".into());
            }
            let mut c = Command::new("rundll32.exe");
            c.args(["url.dll,FileProtocolHandler", t]);
            c
        } else {
            if t.starts_with("\\\\") || t.starts_with("//") {
                return Err("不支持打开网络路径".into());
            }
            let p = Path::new(t);
            if !p.is_dir() {
                return Err("仅支持打开已存在的本地目录".into());
            }
            let mut c = Command::new("explorer.exe");
            c.arg(p);
            c
        };
        cmd.creation_flags(0x08000000);
        cmd.spawn().map_err(|e| format!("打开失败：{e}"))?;
        Ok(())
    }
    #[cfg(not(windows))]
    {
        Err("当前平台不支持".into())
    }
}

#[tauri::command]
async fn pick_folder(app: AppHandle, default_path: Option<String>) -> Result<Option<String>, String> {
    tauri::async_runtime::spawn_blocking(move || -> Result<Option<String>, String> {
        let mut dialog = app.dialog().file();
        if let Some(p) = default_path {
            let p = p.trim();
            if !p.is_empty() {
                dialog = dialog.set_directory(p);
            }
        }
        match dialog.blocking_pick_folder() {
            Some(picked) => match picked.into_path() {
                Ok(path) => Ok(Some(path.to_string_lossy().to_string())),
                Err(e) => Err(format!("无效的文件夹路径：{e}")),
            },
            None => Ok(None),
        }
    })
    .await
    .map_err(|e| format!("文件夹选择失败：{e}"))?
}

#[tauri::command]
fn get_system_status(state: State<Arc<RuntimeState>>) -> Value {
    let hk = state.hotkey.lock().map(|g| g.clone()).unwrap_or_else(|_| HOTKEY_STRING.to_string());
    json!({
        "version": APP_VERSION,
        "hotkeyRegistered": state.hotkey_registered.load(Ordering::SeqCst),
        "hotkey": hk,
        "hotkeyFallback": state.hotkey_fallback.load(Ordering::SeqCst),
        "transport": "native_stdio"
    })
}

#[tauri::command]
fn set_hotkey_enabled(app: AppHandle, state: State<Arc<RuntimeState>>, enabled: bool) -> Value {
    let gs = app.global_shortcut();
    let ok = if enabled {
        let configured = effective_hotkey(&state.cfg());
        if let Ok(mut g) = state.hotkey.lock() {
            *g = configured;
        }
        state.hotkey_fallback.store(false, Ordering::SeqCst);
        register_hotkey_with_fallback(&app, &state)
    } else {
        if let Ok(g) = state.hotkey.lock() {
            let _ = gs.unregister(g.as_str());
        }
        let _ = gs.unregister(HOTKEY_FALLBACK);
        state.hotkey_registered.store(false, Ordering::SeqCst);
        false
    };
    let hk = state.hotkey.lock().map(|g| g.clone()).unwrap_or_else(|_| HOTKEY_STRING.to_string());
    json!({
        "hotkeyRegistered": ok,
        "hotkey": hk,
        "hotkeyFallback": state.hotkey_fallback.load(Ordering::SeqCst)
    })
}

#[tauri::command]
fn set_hotkey(app: AppHandle, state: State<Arc<RuntimeState>>, hotkey: String) -> Result<Value, String> {
    let key = hotkey.trim().to_string();
    if key.is_empty() {
        return Err("请填写热键组合，例如 Alt+Shift+G。".into());
    }
    if key.chars().count() > 64 || key.chars().any(|c| c.is_control()) {
        return Err("热键格式无效。".into());
    }
    if env_hotkey().is_some() {
        return Err("当前已通过环境变量 GB_HOTKEY 固定热键，请先移除该环境变量。".into());
    }
    let cfg = state.cfg();
    let enabled = cfg.hotkey_enabled;
    if enabled {
        let gs = app.global_shortcut();
        let old = state.hotkey.lock().map(|g| g.clone()).unwrap_or_else(|_| HOTKEY_STRING.to_string());
        let _ = gs.unregister(old.as_str());
        let _ = gs.unregister(HOTKEY_FALLBACK);
        state.hotkey_registered.store(false, Ordering::SeqCst);
        if gs.register(key.as_str()).is_err() {
            // 恢复原热键
            let restored = register_hotkey_with_fallback(&app, &state);
            state.hotkey_registered.store(restored, Ordering::SeqCst);
            return Err(format!("热键 {key} 无法使用，可能格式无效或已被其他程序占用。"));
        }
        state.hotkey_registered.store(true, Ordering::SeqCst);
        state.hotkey_fallback.store(false, Ordering::SeqCst);
    }
    if let Ok(mut g) = state.hotkey.lock() {
        *g = key.clone();
    }
    state.hotkey_fallback.store(false, Ordering::SeqCst);
    {
        let mut cfg_guard = state.config.lock().map_err(|_| "配置状态锁异常".to_string())?;
        cfg_guard.hotkey = key.clone();
        let updated = cfg_guard.clone();
        drop(cfg_guard);
        persist_config(&updated)?;
    }
    Ok(json!({
        "hotkeyRegistered": state.hotkey_registered.load(Ordering::SeqCst),
        "hotkey": key,
        "hotkeyFallback": false
    }))
}

#[tauri::command]
fn notify_if_hidden(app: AppHandle, title: String, body: String) -> bool {
    let hidden = app
        .get_webview_window("main")
        .map(|w| !w.is_visible().unwrap_or(false))
        .unwrap_or(true);
    if hidden {
        notify(&app, &title, &body);
    }
    hidden
}

#[tauri::command]
fn notify_now(app: AppHandle, title: String, body: String) {
    notify(&app, &title, &body);
}

#[tauri::command]
fn quit_app(app: AppHandle) {
    app.exit(0);
}

#[tauri::command]
fn tray_menu_action(app: AppHandle, action: String) {
    hide_tray_menu(&app);
    match action.as_str() {
        "show" => show_main(&app),
        "memory" => show_main_page(&app, "memory"),
        "settings" => show_main_page(&app, "settings"),
        "quit" => app.exit(0),
        _ => {}
    }
}

#[cfg(windows)]
fn perform_window_drag(hwnd_value: isize) {
    use win32::*;
    unsafe {
        let hwnd = hwnd_value as HWND;
        let mut pt = POINT { x: 0, y: 0 };
        let _ = GetCursorPos(&mut pt);
        let lparam = (((pt.y as u16) as isize) << 16) | ((pt.x as u16) as isize);
        let _ = ReleaseCapture();
        let _ = PostMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, lparam);
    }
}

/// 标题栏原生拖动：直接向主窗口发送带光标坐标的 WM_NCLBUTTONDOWN(HTCAPTION)，
/// 不依赖 tao 的 dragging 标记，窗口随鼠标实时移动。
#[tauri::command]
fn start_window_drag(window: tauri::WebviewWindow) -> Result<(), String> {
    #[cfg(windows)]
    {
        use win32::*;
        let hwnd = window.hwnd().map_err(|e| e.to_string())?.0;
        let hwnd_value = hwnd as isize;
        let target_thread = unsafe { GetWindowThreadProcessId(hwnd, std::ptr::null_mut()) };
        let current_thread = unsafe { GetCurrentThreadId() };
        if target_thread == current_thread {
            perform_window_drag(hwnd_value);
        } else {
            let app = window.app_handle().clone();
            app.run_on_main_thread(move || perform_window_drag(hwnd_value))
                .map_err(|e| e.to_string())?;
        }
    }
    Ok(())
}

// ---------------------------------------------------------------------------
// 应用入口
// ---------------------------------------------------------------------------

pub fn run() {
    if !acquire_single_instance() {
        std::process::exit(0);
    }
    let cfg = load_config_from_disk();
    let initial = cfg.clone();

    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_notification::init())
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _shortcut, event| {
                    if event.state() == ShortcutState::Pressed {
                        let handle = app.clone();
                        std::thread::spawn(move || trigger_paste_mention(&handle));
                    }
                })
                .build(),
        )
        .manage(Arc::new(RuntimeState::new(cfg)))
        .invoke_handler(tauri::generate_handler![
            get_config,
            save_config,
            bridge_request,
            paste_to_gemini,
            copy_clipboard,
            open_external,
            pick_folder,
            get_system_status,
            set_hotkey_enabled,
            set_hotkey,
            notify_if_hidden,
            notify_now,
            quit_app,
            start_window_drag,
            tray_menu_action
        ])
        .setup(move |app| {
            let handle = app.handle().clone();

            // 恢复窗口几何并显示
            restore_window_geometry(&handle);
            apply_window_theme(&handle, &initial);
            let minimized = std::env::args().any(|a| a == "--minimized");
            if let Some(win) = app.get_webview_window("main") {
                if minimized {
                    let _ = win.hide();
                } else {
                    let _ = win.show();
                    let _ = win.set_focus();
                }

                // 关闭窗口 → 保存几何并最小化到托盘
                let handle_ev = handle.clone();
                win.on_window_event(move |event| {
                    if let WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        save_window_geometry(&handle_ev);
                        if let Some(w) = handle_ev.get_webview_window("main") {
                            let _ = w.hide();
                        }
                        let state = handle_ev.state::<Arc<RuntimeState>>();
                        if !state.tray_hint_shown.swap(true, Ordering::SeqCst) {
                            notify(
                                &handle_ev,
                                "Gemini Bridge 仍在后台运行",
                                "点击托盘图标可重新打开，或使用全局热键粘贴到 Gemini。",
                            );
                        }
                    }
                });
            }

            // 自定义托盘菜单窗口：失焦或 Esc 隐藏
            if let Some(tray_win) = app.get_webview_window("tray-menu") {
                let tray_handle = tray_win.clone();
                tray_win.on_window_event(move |event| match event {
                    WindowEvent::Focused(false) => {
                        let _ = tray_handle.hide();
                    }
                    WindowEvent::CloseRequested { api, .. } => {
                        api.prevent_close();
                        let _ = tray_handle.hide();
                    }
                    _ => {}
                });
            }

            // 全局热键：按配置注册（默认 Alt+Shift+G 被占用时自动回退到 Alt+Shift+F9）
            if initial.hotkey_enabled {
                let st = handle.state::<Arc<RuntimeState>>();
                register_hotkey_with_fallback(&handle, &st);
            }
            // 系统托盘：左键切换主窗口；右键显示自定义 iOS 风格菜单（显示主页面 / 记忆管理 / 设置 / 退出）
            let mut tray_builder = TrayIconBuilder::with_id("main-tray")
                .tooltip(format!("Gemini Bridge v{APP_VERSION}"))
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|tray, event| match event {
                    TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } => {
                        let app = tray.app_handle();
                        hide_tray_menu(app);
                        if let Some(win) = app.get_webview_window("main") {
                            if win.is_visible().unwrap_or(false) {
                                save_window_geometry(app);
                                let _ = win.hide();
                            } else {
                                show_main(app);
                            }
                        }
                    }
                    TrayIconEvent::Click {
                        button: MouseButton::Right,
                        button_state: MouseButtonState::Up,
                        position,
                        rect,
                        ..
                    } => {
                        show_tray_menu(tray.app_handle(), rect, position.x, position.y);
                    }
                    _ => {}
                });
            if let Some(icon) = app.default_window_icon().cloned() {
                tray_builder = tray_builder.icon(icon);
            }
            let _tray = tray_builder.build(app)?;

            // 监听第二个实例的唤醒信号：在主线程通过 Tauri API 恢复/显示窗口
            #[cfg(windows)]
            {
                let wake_raw = WAKE_EVENT_HANDLE.load(Ordering::SeqCst);
                if wake_raw != 0 {
                    let wake_app = handle.clone();
                    std::thread::spawn(move || {
                        let event = wake_raw as win32::HANDLE;
                        loop {
                            let waited = unsafe { win32::WaitForSingleObject(event, win32::INFINITE) };
                            if waited != 0 {
                                break;
                            }
                            let app_for_main = wake_app.clone();
                            let _ = wake_app.run_on_main_thread(move || {
                                show_main(&app_for_main);
                            });
                        }
                    });
                }
            }
            Ok(())
        });

    let app = builder
        .build(tauri::generate_context!())
        .expect("failed to build Gemini Bridge Desktop");
    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            if let Some(state) = app_handle.try_state::<Arc<RuntimeState>>() {
                state.kill_bridge();
            }
        }
    });
}
