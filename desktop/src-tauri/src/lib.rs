use std::fs::{self, OpenOptions};
use std::io::Write;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use tauri::{Manager, RunEvent};

struct BackendProcess(Mutex<Option<Child>>);

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .setup(|app| {
            #[cfg(target_os = "windows")]
            {
                let resource_dir = app.path().resource_dir()?;
                let backend_path = resource_dir.join("backend").join("the-other-side-backend.exe");
                let log_dir = app.path().app_log_dir()?;
                fs::create_dir_all(&log_dir)?;
                let log_path = log_dir.join("backend.log");

                let mut log = OpenOptions::new()
                    .create(true)
                    .append(true)
                    .open(&log_path)?;

                writeln!(log, "\n--- Backend launch: {:?} ---", std::time::SystemTime::now())?;
                writeln!(log, "Backend executable: {}", backend_path.display())?;
                writeln!(log, "Executable exists: {}", backend_path.exists())?;
                log.flush()?;

                if backend_path.exists() {
                    let config_dir = app.path().app_config_dir()?.join("backend");
                    fs::create_dir_all(&config_dir)?;
                    let stderr_log = log.try_clone()?;
                    match Command::new(&backend_path)
                        .env("THE_OTHER_SIDE_CONFIG_DIR", config_dir)
                        .stdin(Stdio::null())
                        .stdout(Stdio::from(log))
                        .stderr(Stdio::from(stderr_log))
                        .spawn()
                    {
                        Ok(child) => {
                            writeln!(OpenOptions::new().append(true).open(&log_path)?, "Backend process started with PID {}.", child.id())?;
                            app.manage(BackendProcess(Mutex::new(Some(child))));
                        }
                        Err(error) => {
                            writeln!(OpenOptions::new().append(true).open(&log_path)?, "Backend spawn failed: {error}")?;
                        }
                    }
                } else {
                    writeln!(OpenOptions::new().append(true).open(&log_path)?, "ERROR: bundled backend executable is missing.")?;
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building THE OTHER SIDE AI DEVELOPER");

    app.run(|handle, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(state) = handle.try_state::<BackendProcess>() {
                if let Ok(mut child) = state.0.lock() {
                    if let Some(process) = child.as_mut() {
                        let _ = process.kill();
                        let _ = process.wait();
                    }
                }
            }
        }
    });
}
