"""Run the sim lab:  python -m simlab

Pure standard library — no dependencies to install.
"""
import os
import threading
import webbrowser

from .app import make_server


def _open_browser(url: str):
    # only when asked (ANANKOS_OPEN=1); never on a headless/server box
    if os.environ.get("ANANKOS_OPEN") != "1":
        return

    def go():
        import time
        time.sleep(1.2)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=go, daemon=True).start()


if __name__ == "__main__":
    # Secure by default: loopback only. To expose on your LAN / Tailscale for
    # phone access, set ANANKOS_HOST=0.0.0.0 explicitly (keep it on a trusted net).
    host = os.environ.get("ANANKOS_HOST", "127.0.0.1")
    port = int(os.environ.get("ANANKOS_PORT", "47811"))
    httpd = make_server(host, port)
    _open_browser(f"http://127.0.0.1:{port}")
    print("=" * 56)
    print("  CDCI-ST SIMULATION LAB  (training simulation only)")
    print("=" * 56)
    print(f"  Dashboard:  http://127.0.0.1:{port}")
    print(f"  Builder:    http://127.0.0.1:{port}/builder.html")
    print("  Press Ctrl+C to stop.")
    print("=" * 56, flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[stopped]")
