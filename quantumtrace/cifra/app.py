"""Cifra as a Mac app: the local server in a background thread and the interface in a native window.

    python cifra/app.py          # or the packaged Cifra.app (see build_mac.sh)
"""
import base64
import socket
import sys
import threading
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import server  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Api:
    """Called from the page (window.pywebview.api): native folder picker and "Save as"."""

    def pick_folder(self):
        import webview
        dialog = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        chosen = webview.windows[0].create_file_dialog(dialog)
        return (chosen[0] if isinstance(chosen, (list, tuple)) else chosen) if chosen else None

    def save(self, name, data):
        import webview
        dialog = webview.FileDialog.SAVE if hasattr(webview, "FileDialog") else webview.SAVE_DIALOG
        path = webview.windows[0].create_file_dialog(dialog, directory=str(Path.home() / "Downloads"), save_filename=name)
        if not path:
            return None
        path = Path(path if isinstance(path, str) else path[0])
        path.write_bytes(base64.b64decode(data))
        return str(path)


def main():
    import webview
    port = free_port()
    httpd = server.serve(port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    webview.create_window("Cifra", f"http://127.0.0.1:{port}/", width=1360, height=900, min_size=(980, 640), js_api=Api())
    webview.start()
    httpd.shutdown()


if __name__ == "__main__":
    main()
