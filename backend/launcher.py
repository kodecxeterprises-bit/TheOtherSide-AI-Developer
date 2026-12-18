from __future__ import annotations

import os
import traceback
from pathlib import Path
from datetime import datetime

config_dir = Path(os.getenv("THE_OTHER_SIDE_CONFIG_DIR", Path.home() / "AppData" / "Roaming" / "com.kodecx.theotherside.aideveloper" / "backend"))
config_dir.mkdir(parents=True, exist_ok=True)
startup_log = config_dir / "backend-startup.log"

def log(message: str) -> None:
    with startup_log.open("a", encoding="utf-8") as stream:
        stream.write(f"[{datetime.now().isoformat()}] {message}\n")
        stream.flush()

try:
    log("Backend executable entered Python launcher.")
    log(f"Python executable: {os.sys.executable}")
    log(f"Working directory: {os.getcwd()}")
    log("Importing FastAPI application module.")
    import server
    log("Application module imported successfully.")
    import uvicorn
    log("Starting Uvicorn on 127.0.0.1:8765.")
    uvicorn.run(server.app, host="127.0.0.1", port=8765, log_level="info")
    log("Uvicorn stopped normally.")
except BaseException:
    log("FATAL BACKEND STARTUP ERROR:")
    log(traceback.format_exc())
    raise
