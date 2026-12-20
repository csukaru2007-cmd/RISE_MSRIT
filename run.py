"""Start RISE on this computer and open it in the browser.

    python run.py              (or double-click RISE.exe on Windows)

Keep this window open while you use RISE. Close it to stop RISE.
"""
import os
import socket
import sys
import threading
import webbrowser

from rise import config, create_app

HOST = "127.0.0.1"


def free_port(preferred=5050):
    for port in [preferred] + list(range(5051, 5100)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return port
            except OSError:
                continue
    return 0


def main():
    port = int(os.environ.get("RISE_PORT", 0)) or free_port()
    url = f"http://{HOST}:{port}/"
    app = create_app()
    print("=" * 60)
    print("  RISE · Remedial Classes · Ramaiah Institute of Technology")
    print(f"  Open in your browser:  {url}")
    print(f"  Your data is saved in: {config.data_dir()}")
    print("  Keep this window open while you use RISE. Close it to stop.")
    print("=" * 60)
    if "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        from waitress import serve
        serve(app, host=HOST, port=port, threads=4)
    except ImportError:
        app.run(host=HOST, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
