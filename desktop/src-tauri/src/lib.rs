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
                let config_dir = app.path().app_config_dir()?.join("backend");
                fs::create_dir_all(&config_dir)?;

                // Diagnostics must never prevent the desktop UI from launching.
                let log_path = app.path().app_log_dir().ok().map(|dir| {
                    let _ = fs::create_dir_all(&dir);
                    dir.join("backend.log")
                });
                let mut log_file = log_path.as_ref().and_then(|path| {
                    OpenOptions::new().create(true).append(true).open(path).ok()
                });

                if let Some(log) = log_file.as_mut() {
                    let _ = writeln!(log, "\n--- Backend launch: {:?} ---", std::time::SystemTime::now());
                    let _ = writeln!(log, "Executable: {}", backend_path.display());
                    let _ = writeln!(log, "Executable exists: {}", backend_path.exists());
                    let _ = writeln!(log, "Config directory: {}", config_dir.display());
                    let _ = log.flush();
                }

                if backend_path.exists() {
                    let mut command = Command::new(&backend_path);
                    command
                        .env("THE_OTHER_SIDE_CONFIG_DIR", &config_dir)
                        .stdin(Stdio::null());

                    if let Some(log) = log_file {
                        let stderr = log.try_clone()?;
                        command.stdout(Stdio::from(log)).stderr(Stdio::from(stderr));
                    } else {
                        command.stdout(Stdio::null()).stderr(Stdio::null());
                    }

                    match command.spawn() {
                        Ok(child) => {
                            if let Some(path) = log_path.as_ref() {
                                if let Ok(mut log) = OpenOptions::new().append(true).open(path) {
                                    let _ = writeln!(log, "Backend process started; PID={}.", child.id());
                                }
                            }
                            app.manage(BackendProcess(Mutex::new(Some(child))));
                        }
                        Err(error) => {
                            if let Some(path) = log_path.as_ref() {
                                if let Ok(mut log) = OpenOptions::new().create(true).append(true).open(path) {
                                    let _ = writeln!(log, "Backend spawn failed: {error}");
                                }
                            }
                        }
                    }
                } else if let Some(path) = log_path.as_ref() {
                    if let Ok(mut log) = OpenOptions::new().create(true).append(true).open(path) {
                        let _ = writeln!(log, "ERROR: bundled backend executable is missing.");
                    }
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
