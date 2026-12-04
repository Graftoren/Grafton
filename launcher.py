"""
Grafton Farmhouse Walkthrough - launcher

Starts a tiny local web server for the 3D files, then opens the
walkthrough in its own window (Edge WebView2) instead of a browser tab.

- Frozen exe (PyInstaller): serves the bundled app/ folder.
- Source run (python launcher.py): serves this folder.
"""

import os
import sys
import shutil
import subprocess
import threading
import socket
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

PORT_START = 8642
PORT_END = 8652


class QuietHandler(SimpleHTTPRequestHandler):
    """Same as SimpleHTTPRequestHandler but doesn't spam the console with requests."""
    def log_message(self, *args):
        pass


class GraftonServer(ThreadingHTTPServer):
    # Windows treats SO_REUSEADDR as "allow duplicate binds", which would let a
    # second Grafton instance silently share port 8642 with the first. Turning
    # it off makes the second instance move on to the next free port instead.
    allow_reuse_address = False
    daemon_threads = True


def find_app_dir():
    """Locate the folder containing index.html."""
    if getattr(sys, 'frozen', False):
        # PyInstaller onefile: data files were extracted to sys._MEIPASS/app
        return os.path.join(sys._MEIPASS, 'app')
    here = os.path.dirname(os.path.abspath(__file__))
    candidate = os.path.join(here, 'app')
    if os.path.exists(os.path.join(candidate, 'index.html')):
        return candidate
    return here


def start_server(app_dir):
    """Bind the first free port in range. Returns (server_or_None, port)."""
    handler = partial(QuietHandler, directory=app_dir)
    for port in range(PORT_START, PORT_END):
        try:
            server = GraftonServer(('127.0.0.1', port), handler)
        except OSError:
            continue
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, port
    # Nothing bound - maybe a previous Grafton server is still running.
    return None, PORT_START


def port_is_open(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=0.5):
            return True
    except OSError:
        return False


def desktop_dir():
    """Real Desktop path - handles OneDrive-redirected desktops."""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders',
        )
        val, _ = winreg.QueryValueEx(key, 'Desktop')
        winreg.CloseKey(key)
        return os.path.expandvars(val)
    except Exception:
        return os.path.join(os.path.expanduser('~'), 'Desktop')


def install_desktop_shortcut():
    """First-run self-install: copy the exe to a per-user Programs folder and
    create a desktop shortcut, so recipients get a normal installed app.
    Best-effort - the walkthrough runs fine even if this fails."""
    if not getattr(sys, 'frozen', False):
        return
    local_appdata = os.environ.get('LOCALAPPDATA')
    if not local_appdata:
        return
    dest_dir = os.path.join(local_appdata, 'Programs', 'Grafton Farmhouse')
    dest = os.path.join(dest_dir, 'GraftonFarmhouse.exe')
    src = os.path.abspath(sys.executable)
    try:
        if os.path.abspath(dest) == src:
            return  # already running the installed copy
        os.makedirs(dest_dir, exist_ok=True)
        if not os.path.exists(dest) or os.path.getsize(dest) != os.path.getsize(src):
            shutil.copy2(src, dest)
        lnk = os.path.join(desktop_dir(), 'Grafton Farmhouse.lnk')
        ps = (
            "$ws = New-Object -ComObject WScript.Shell;"
            f"$s = $ws.CreateShortcut('{lnk}');"
            f"$s.TargetPath = '{dest}';"
            f"$s.WorkingDirectory = '{dest_dir}';"
            "$s.Description = 'Grafton Farmhouse walkthrough';"
            "$s.Save()"
        )
        subprocess.run(
            ['powershell', '-NoProfile', '-WindowStyle', 'Hidden', '-Command', ps],
            check=False, capture_output=True, timeout=15,
        )
    except Exception:
        pass


def main():
    install_desktop_shortcut()
    app_dir = find_app_dir()
    index = os.path.join(app_dir, 'index.html')
    if not os.path.exists(index):
        raise FileNotFoundError(f'App files not found at {app_dir}')

    server, port = start_server(app_dir)
    if server is None and not port_is_open(port):
        raise RuntimeError(f'Could not start local server on ports {PORT_START}-{PORT_END}')

    url = f'http://localhost:{port}'

    import webview
    webview.create_window(
        'Grafton Farmhouse',
        url,
        width=1600,
        height=900,
        min_size=(1024, 600),
        text_select=False,
    )
    webview.start()

    if server is not None:
        server.shutdown()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Windowed exe has no console - surface fatal errors in a dialog.
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0,
                f'Grafton Farmhouse failed to start:\n\n{exc}',
                'Grafton Farmhouse',
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass
        sys.exit(1)
