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

                // Keep diagnostics beside the backend's persistent configuration.
                let log_path = config_dir.join("backend.log");
                let mut log_file = OpenOptions::new().create(true).append(true).open(&log_path)?;
                writeln!(log_file, "\n--- Backend launch: {:?} ---", std::time::SystemTime::now())?;
                writeln!(log_file, "Executable: {}", backend_path.display())?;
                writeln!(log_file, "Executable exists: {}", backend_path.exists())?;
                writeln!(log_file, "Config directory: {}", config_dir.display())?;
                log_file.flush()?;

                if backend_path.exists() {
                    let stderr = log_file.try_clone()?;
                    let mut command = Command::new(&backend_path);
                    command
                        .env("THE_OTHER_SIDE_CONFIG_DIR", &config_dir)
                        .env("THE_OTHER_SIDE_PLUGIN_SOURCE", resource_dir.join("unreal-plugin"))
                        .stdin(Stdio::null())
                        .stdout(Stdio::from(log_file))
                        .stderr(Stdio::from(stderr));

                    match command.spawn() {
                        Ok(child) => {
                            let mut log = OpenOptions::new().append(true).open(&log_path)?;
                            writeln!(log, "Backend process started; PID={}.", child.id())?;
                            app.manage(BackendProcess(Mutex::new(Some(child))));
                        }
                        Err(error) => {
                            let mut log = OpenOptions::new().append(true).open(&log_path)?;
                            writeln!(log, "Backend spawn failed: {error}")?;
                        }
                    }
                } else {
                    writeln!(log_file, "ERROR: bundled backend executable is missing.")?;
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
