use std::fs::File;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::path::BaseDirectory;
use tauri::{Manager, RunEvent};

#[cfg(windows)]
mod win_job {
    use std::mem;
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE, INVALID_HANDLE_VALUE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct JobHandle(HANDLE);

    // Win32 Job Object handles are kernel objects safe to hold across threads and close on exit.
    unsafe impl Send for JobHandle {}
    unsafe impl Sync for JobHandle {}

    impl Drop for JobHandle {
        fn drop(&mut self) {
            unsafe {
                if !self.0.is_null() && self.0 != INVALID_HANDLE_VALUE {
                    CloseHandle(self.0);
                }
            }
        }
    }

    pub fn bind_child_to_job(child: &Child) -> Option<JobHandle> {
        unsafe {
            let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if handle.is_null() || handle == INVALID_HANDLE_VALUE {
                return None;
            }
            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = mem::zeroed();
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let ok_info = SetInformationJobObject(
                handle,
                JobObjectExtendedLimitInformation,
                &mut info as *mut _ as *mut _,
                mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if ok_info == 0 {
                CloseHandle(handle);
                return None;
            }
            let ok_assign = AssignProcessToJobObject(handle, child.as_raw_handle() as HANDLE);
            if ok_assign == 0 {
                CloseHandle(handle);
                return None;
            }
            Some(JobHandle(handle))
        }
    }
}

struct BackendRuntime {
    url: String,
    port: u16,
    ready: bool,
    startup_error: Option<String>,
    log_path: Option<PathBuf>,
    child: Option<Child>,
    #[cfg(windows)]
    _job: Option<win_job::JobHandle>,
}

struct BackendState(Arc<Mutex<BackendRuntime>>);

fn pick_free_port() -> Result<u16, String> {
    let listener = TcpListener::bind("127.0.0.1:0")
        .map_err(|e| format!("Failed to allocate localhost port: {e}"))?;
    listener
        .local_addr()
        .map(|addr| addr.port())
        .map_err(|e| format!("Failed to read allocated port: {e}"))
}

fn is_http_200_health(resp: &str) -> bool {
    let first_line = resp.lines().next().unwrap_or("");
    (first_line.starts_with("HTTP/1.1 200") || first_line.starts_with("HTTP/1.0 200"))
        && resp.contains("\"ok\"")
}

fn check_backend_health(port: u16) -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
    let req = b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
    if stream.write_all(req).is_err() {
        return false;
    }
    let mut resp = Vec::with_capacity(1024);
    let mut buf = [0_u8; 1024];
    loop {
        match stream.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                resp.extend_from_slice(&buf[..n]);
                if is_http_200_health(&String::from_utf8_lossy(&resp)) {
                    return true;
                }
                if resp.len() >= 8192 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    is_http_200_health(&String::from_utf8_lossy(&resp))
}

fn read_log_tail(path: Option<&PathBuf>) -> String {
    let Some(p) = path else {
        return String::new();
    };
    let Ok(text) = std::fs::read_to_string(p) else {
        return String::new();
    };
    let lines: Vec<&str> = text.lines().collect();
    let start = lines.len().saturating_sub(15);
    lines[start..].join("\n")
}

fn clean_path(path: PathBuf) -> PathBuf {
    #[cfg(windows)]
    {
        let raw = path.to_string_lossy();
        if let Some(stripped) = raw.strip_prefix(r"\\?\") {
            return PathBuf::from(stripped);
        }
    }
    path
}

fn resolve_bundled_backend(app: &tauri::App) -> Option<PathBuf> {
    let bin_name = if cfg!(windows) {
        "attendance-backend.exe"
    } else {
        "attendance-backend"
    };
    let rel = format!("resources/backend/{bin_name}");
    if let Ok(path) = app.path().resolve(&rel, BaseDirectory::Resource) {
        let path = clean_path(path);
        if path.is_file() {
            return Some(path);
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let direct = clean_path(dir.join("resources").join("backend").join(bin_name));
            if direct.is_file() {
                return Some(direct);
            }
        }
    }
    None
}

fn resolve_dev_python(backend_dir: &Path) -> Option<PathBuf> {
    let candidates = if cfg!(windows) {
        vec![
            backend_dir.join("venv").join("Scripts").join("python.exe"),
            PathBuf::from("python"),
        ]
    } else {
        vec![
            backend_dir.join("venv").join("bin").join("python"),
            PathBuf::from("python3"),
            PathBuf::from("python"),
        ]
    };
    for cand in candidates {
        if cand.components().count() == 1 || cand.is_file() {
            return Some(cand);
        }
    }
    None
}

fn build_backend_command(app: &tauri::App, port: u16, data_dir: &Path) -> Result<Command, String> {
    if let Some(bin_path) = resolve_bundled_backend(app) {
        let mut cmd = Command::new(&bin_path);
        cmd.args(["--host", "127.0.0.1", "--port", &port.to_string()]);
        if let Some(parent) = bin_path.parent() {
            cmd.current_dir(parent);
        }
        cmd.env("ATTENDANCE_DATA_DIR", data_dir);
        return Ok(cmd);
    }

    if cfg!(debug_assertions) {
        let repo_root = Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .ok_or_else(|| "Missing repository parent directory".to_string())?;
        let backend_dir = repo_root.join("backend");
        let sidecar_py = backend_dir.join("desktop_sidecar.py");
        if sidecar_py.is_file() {
            let py = resolve_dev_python(&backend_dir)
                .ok_or_else(|| "Python interpreter not found for dev sidecar".to_string())?;
            let mut cmd = Command::new(py);
            cmd.arg(&sidecar_py)
                .args(["--host", "127.0.0.1", "--port", &port.to_string()])
                .current_dir(&backend_dir)
                .env("ATTENDANCE_DATA_DIR", data_dir);
            return Ok(cmd);
        }
    }

    Err("Bundled OCR backend binary was not found in resources/backend/.".to_string())
}

fn start_backend(app: &tauri::App) -> BackendRuntime {
    let port = match pick_free_port() {
        Ok(p) => p,
        Err(err) => {
            return BackendRuntime {
                url: String::new(),
                port: 0,
                ready: false,
                startup_error: Some(err),
                log_path: None,
                child: None,
                #[cfg(windows)]
                _job: None,
            };
        }
    };

    let data_dir = match app.path().app_local_data_dir() {
        Ok(dir) => clean_path(dir),
        Err(err) => {
            return BackendRuntime {
                url: String::new(),
                port,
                ready: false,
                startup_error: Some(format!("Failed to resolve local app data directory: {err}")),
                log_path: None,
                child: None,
                #[cfg(windows)]
                _job: None,
            };
        }
    };

    let logs_dir = data_dir.join("logs");
    let _ = std::fs::create_dir_all(&logs_dir);
    let log_path = logs_dir.join("backend.log");

    let mut cmd = match build_backend_command(app, port, &data_dir) {
        Ok(c) => c,
        Err(err) => {
            return BackendRuntime {
                url: String::new(),
                port,
                ready: false,
                startup_error: Some(err),
                log_path: Some(log_path),
                child: None,
                #[cfg(windows)]
                _job: None,
            };
        }
    };

    if let Ok(out_file) = File::create(&log_path) {
        if let Ok(err_file) = out_file.try_clone() {
            cmd.stdout(Stdio::from(out_file));
            cmd.stderr(Stdio::from(err_file));
        } else {
            cmd.stdout(Stdio::null()).stderr(Stdio::null());
        }
    } else {
        cmd.stdout(Stdio::null()).stderr(Stdio::null());
    }

    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    match cmd.spawn() {
        Ok(child) => {
            #[cfg(windows)]
            let job = win_job::bind_child_to_job(&child);
            BackendRuntime {
                url: format!("http://127.0.0.1:{port}"),
                port,
                ready: false,
                startup_error: None,
                log_path: Some(log_path),
                child: Some(child),
                #[cfg(windows)]
                _job: job,
            }
        }
        Err(err) => BackendRuntime {
            url: String::new(),
            port,
            ready: false,
            startup_error: Some(format!("Failed to launch OCR backend process: {err}")),
            log_path: Some(log_path),
            child: None,
            #[cfg(windows)]
            _job: None,
        },
    }
}

#[tauri::command]
async fn wait_for_backend(state: tauri::State<'_, BackendState>) -> Result<String, String> {
    let shared = state.0.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let (port, url) = {
            let guard = shared.lock().map_err(|_| "Backend state lock poisoned".to_string())?;
            if let Some(err) = &guard.startup_error {
                return Err(err.clone());
            }
            if guard.ready {
                return Ok(guard.url.clone());
            }
            (guard.port, guard.url.clone())
        };

        for _ in 0..600 {
            if check_backend_health(port) {
                if let Ok(mut guard) = shared.lock() {
                    guard.ready = true;
                }
                return Ok(url);
            }

            {
                let mut guard = shared
                    .lock()
                    .map_err(|_| "Backend state lock poisoned".to_string())?;
                if let Some(child) = guard.child.as_mut() {
                    if let Ok(Some(status)) = child.try_wait() {
                        let tail = read_log_tail(guard.log_path.as_ref());
                        let msg = if tail.is_empty() {
                            format!("Local OCR backend exited unexpectedly ({status}).")
                        } else {
                            format!("Local OCR backend exited ({status}):\n{tail}")
                        };
                        guard.startup_error = Some(msg.clone());
                        return Err(msg);
                    }
                }
            }

            std::thread::sleep(Duration::from_millis(150));
        }

        let tail = shared
            .lock()
            .ok()
            .map(|g| read_log_tail(g.log_path.as_ref()))
            .unwrap_or_default();
        Err(if tail.is_empty() {
            "Timed out waiting for local OCR backend to start.".to_string()
        } else {
            format!("Timed out waiting for local OCR backend:\n{tail}")
        })
    })
    .await
    .map_err(|e| format!("Backend wait task failed: {e}"))?
}

fn shutdown_backend(state: &BackendState) {
    if let Ok(mut guard) = state.0.lock() {
        if let Some(mut child) = guard.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
        #[cfg(windows)]
        {
            guard._job = None;
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .setup(|app| {
            let runtime = start_backend(app);
            app.manage(BackendState(Arc::new(Mutex::new(runtime))));
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![wait_for_backend])
        .build(tauri::generate_context!())
        .expect("error while building tauri application");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(state) = app_handle.try_state::<BackendState>() {
                shutdown_backend(&state);
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::{check_backend_health, is_http_200_health};
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::thread;
    use std::time::Duration;

    #[test]
    fn health_response_check_accepts_ok_and_rejects_errors() {
        assert!(is_http_200_health(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"ok\"}"
        ));
        assert!(!is_http_200_health("HTTP/1.1 500 Internal Server Error\r\n\r\n"));
        assert!(!is_http_200_health(""));
    }

    #[test]
    fn check_backend_health_handles_split_header_and_body_packets() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let handle = thread::spawn(move || {
            if let Ok((mut conn, _)) = listener.accept() {
                let mut req_buf = [0_u8; 256];
                let _ = conn.read(&mut req_buf);
                let _ = conn.write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 15\r\n\r\n");
                let _ = conn.flush();
                thread::sleep(Duration::from_millis(20));
                let _ = conn.write_all(b"{\"status\":\"ok\"}");
                let _ = conn.flush();
            }
        });
        assert!(check_backend_health(port));
        handle.join().unwrap();
    }
}
