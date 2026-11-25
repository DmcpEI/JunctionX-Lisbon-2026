"""Banca as a Mac app: the local server in a background thread and the interface in a native window.

    sensei/.venv/bin/python sensei/banca/app.py
"""
import socket
import sys
import threading
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent)]
import server  # noqa: E402


def main():
    import webview
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    httpd = server.serve(port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    webview.create_window("Banca", f"http://127.0.0.1:{port}/", width=1500, height=940, min_size=(1000, 660))
    webview.start()
    httpd.shutdown()


if __name__ == "__main__":
    main()
