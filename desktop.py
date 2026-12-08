import os
import time
import threading
import urllib.request
import uvicorn
import webview
from app import app, APP_DATA_DIR

HOST = "127.0.0.1"
PORT = 18765


def run_server():
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")


def wait_for_server(timeout: float = 10.0):
    deadline = time.time() + timeout
    url = f"http://{HOST}:{PORT}/api/integrations"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5):
                return
        except Exception:
            time.sleep(0.15)


if __name__ == "__main__":
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    wait_for_server()

    storage_dir = os.path.join(APP_DATA_DIR, "storage")
    os.makedirs(storage_dir, exist_ok=True)

    webview.create_window(
        title="Dusk",
        url=f"http://{HOST}:{PORT}",
        width=1320,
        height=840,
        min_size=(920, 620),
        background_color="#090a0f",
    )
    webview.start(private_mode=False, storage_path=storage_dir)