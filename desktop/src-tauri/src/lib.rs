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
                if backend_path.exists() {
                    let config_dir = app.path().app_config_dir()?.join("backend");
                    std::fs::create_dir_all(&config_dir)?;
                    let child = Command::new(backend_path)
                        .env("THE_OTHER_SIDE_CONFIG_DIR", config_dir)
                        .stdin(Stdio::null())
                        .stdout(Stdio::null())
                        .stderr(Stdio::null())
                        .spawn()?;
                    app.manage(BackendProcess(Mutex::new(Some(child))));
                } else {
                    eprintln!("Bundled Python backend was not found: {}", backend_path.display());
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
