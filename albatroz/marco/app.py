"""Marco as a Mac app: the local server in a background thread and the interface in a native window.

    albatroz/.venv/bin/python albatroz/marco/app.py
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
    """Called from the page (window.pywebview.api): native "Save as" for exports."""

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
    if sys.argv[1:2] == ["--tools"]:  # the Claude agent's toolbox, run by the agent through this same binary
        import geo
        import tools
        geo.CACHE = server.geo.CACHE
        return tools.main(sys.argv[2:])
    import webview
    port = free_port()
    httpd = server.serve(port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    webview.create_window("Marco", f"http://127.0.0.1:{port}/", width=1440, height=920, min_size=(1000, 660), js_api=Api())
    webview.start()
    httpd.shutdown()


if __name__ == "__main__":
    main()
