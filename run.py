"""Start RISE.

    python run.py              RISE on this laptop only (or double-click RISE.exe on Windows)
    python run.py --server     RISE on the lab PC for everyone on the college network:
                               coordinator password, teachers' site, daily backup, port 8080
    python run.py --set-password   choose or reset the coordinator password in this window

Keep this window open while you use RISE. Close it to stop RISE.
"""
import os
import socket
import sys
import threading
import webbrowser

SERVER = "--server" in sys.argv or "--set-password" in sys.argv
if SERVER:
    os.environ["RISE_SERVER"] = "1"

from rise import config, create_app  # noqa: E402  (after RISE_SERVER is set)

HOST = "0.0.0.0" if SERVER else "127.0.0.1"


def free_port(preferred=5050):
    for port in [preferred] + list(range(5051, 5100)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return port
            except OSError:
                continue
    return 0


def set_password():
    """python run.py --set-password : choose the coordinator password in this window (server mode)."""
    import getpass
    from werkzeug.security import generate_password_hash
    from rise import db
    create_app()
    while True:
        pw = getpass.getpass("New coordinator password (8+ characters, not shown while typing): ")
        if len(pw) < 8:
            print("Too short. Use at least 8 characters.")
        elif pw != getpass.getpass("Type it again: "):
            print("The two passwords are not the same. Try again.")
        else:
            break
    conn = db.connect()
    db.set_setting("coord_pw", generate_password_hash(pw), conn)
    conn.execute("DELETE FROM signin_locks WHERE who='coord'")
    conn.commit()
    conn.close()
    print(f"Coordinator password saved (data folder: {config.data_dir()}).")


def main():
    if "--set-password" in sys.argv:
        return set_password()
    if SERVER:
        port = int(os.environ.get("RISE_PORT", 0)) or 8080
        from rise.faculty_site import lan_ip
        url = f"http://{lan_ip() or 'this-pc-ip'}:{port}/"
    else:
        port = int(os.environ.get("RISE_PORT", 0)) or free_port()
        url = f"http://{HOST}:{port}/"
    app = create_app()
    print("=" * 64)
    print("  RISE · Remedial Classes · Ramaiah Institute of Technology")
    if SERVER:
        print("  SERVER MODE: everyone on the college network can open RISE.")
        print(f"  Link for teachers and the coordinator:  {url}")
        print(f"  First time: open http://localhost:{port}/ ON THIS PC to set the coordinator password.")
        print(f"  Daily backup (first time RISE is opened each day): {config.backup_dir()}")
    else:
        print(f"  Open in your browser:  {url}")
    print(f"  Your data is saved in: {config.data_dir()}")
    print("  Keep this window open while you use RISE. Close it to stop.")
    print("=" * 64)
    if not SERVER and "--no-browser" not in sys.argv:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    try:
        from waitress import serve
        serve(app, host=HOST, port=port, threads=8 if SERVER else 4)
    except ImportError:
        app.run(host=HOST, port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
