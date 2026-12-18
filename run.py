"""Starts the shop app.

As the packaged program ("Parts Mall Shop.exe") this is what the desktop icon runs: the engine starts hidden, the app
opens in its own window, and a small icon near the clock stops it. From the source folder, use the Start file instead.

Designed and built by Elvin Varghese (elvinvarghese15@gmail.com), 2026.
"""
import os, socket, subprocess, sys, threading, webbrowser
import core

PORT = 8080
NAME = "Parts Mall Shop"
URL = f"http://localhost:{PORT}"
WIN = os.name == "nt"
HIDDEN = sys.stdout is None or (core.FROZEN and WIN)      # no black window to print into


def tell(msg, ask=False):
    """A message for the person at the PC. With ask=True returns their yes or no."""
    if HIDDEN and WIN:
        import ctypes
        return ctypes.windll.user32.MessageBoxW(0, msg, NAME, (0x24 if ask else 0x40) | 0x40000) == 6
    print(msg)
    return input("Yes or no? ").strip().lower().startswith("y") if ask else False


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def already_running():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1)
    try:
        return s.connect_ex(("127.0.0.1", PORT)) == 0
    finally:
        s.close()


def open_window():
    """Opens the app in a window of its own (no tabs or address bar) when Edge or Chrome is there, else in the browser."""
    if WIN:
        roots = [os.environ.get(k, "") for k in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
        for tail in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            for root in roots:
                exe = os.path.join(root, tail)
                if root and os.path.exists(exe):
                    try:
                        subprocess.Popen([exe, f"--app={URL}", "--window-size=1400,900"], close_fds=True)
                        return
                    except OSError:
                        pass
    webbrowser.open(URL)


# ---------------------------------------------------------------- desktop icon and "start with Windows" (packaged program only)
def _folder(csidl):
    import ctypes
    buf = ctypes.create_unicode_buffer(520)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
    return buf.value


def shortcut_path(kind):
    return os.path.join(_folder(0x10 if kind == "desktop" else 0x07), NAME + ".lnk")      # Desktop / Startup


def has_shortcut(kind):
    return os.path.exists(shortcut_path(kind))


def set_shortcut(kind, on):
    path = shortcut_path(kind)
    try:
        if not on:
            if os.path.exists(path):
                os.remove(path)
            return True
        env = dict(os.environ, SHOP_LNK=path, SHOP_EXE=sys.executable, SHOP_DIR=core.APP_DIR)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SHOP_LNK);$s.TargetPath=$env:SHOP_EXE;"
                        "$s.WorkingDirectory=$env:SHOP_DIR;$s.IconLocation=$env:SHOP_EXE+',0';$s.Description='Parts Mall shop app';$s.Save()"],
                       env=env, creationflags=0x08000000, timeout=40)
        return os.path.exists(path)
    except Exception:
        return False


def first_run_setup():
    """Asked once on each computer: desktop icon, and starting by itself."""
    flag = os.path.join(core.DATA, "icons-asked.txt")
    # After an update the program lives in a new folder. Icons that already exist are pointed at this copy, so the
    # desktop icon and "start with Windows" never keep opening an old version.
    for kind in ("desktop", "startup"):
        if has_shortcut(kind):
            threading.Thread(target=set_shortcut, args=(kind, True), daemon=True).start()
    if os.path.exists(flag):
        return
    if not has_shortcut("desktop") and tell("Put a Parts Mall Shop icon on the desktop?\n\nYou then open the shop app from that icon, like any other program.", ask=True):
        if not set_shortcut("desktop", True):
            tell("The desktop icon could not be made. You can still start the app from this program file.")
    if not has_shortcut("startup") and tell("Start the shop app by itself whenever this computer is switched on?\n\n"
                                            "You can change this later: click the Parts Mall icon next to the clock.", ask=True):
        set_shortcut("startup", True)
    with open(flag, "w") as fh:
        fh.write("The questions about the desktop icon and starting with Windows were asked. Delete this file to be asked again.\n")


def tray(stop):
    """The small icon next to the clock. Returns False when this computer cannot show one."""
    try:
        import pystray
        from PIL import Image
        img = Image.open(os.path.join(core.RES, "static", "app-icon.png"))
    except Exception:
        return False

    def toggle(icon, item):
        set_shortcut("startup", not has_shortcut("startup"))

    menu = pystray.Menu(pystray.MenuItem("Open the shop app", lambda icon, item: open_window(), default=True),
                        pystray.MenuItem("Start by itself when this PC switches on", toggle, checked=lambda item: has_shortcut("startup")),
                        pystray.Menu.SEPARATOR,
                        pystray.MenuItem("Stop the shop app", lambda icon, item: (icon.stop(), stop())))
    pystray.Icon("partsmallshop", img, f"{NAME} is running. Click to open.", menu).run()
    return True


def main():
    if already_running():           # the icon was clicked while the engine is already going: just show the window
        if not HIDDEN:
            print("The app is already running. Opening it...")
        open_window()
        return 0
    os.makedirs(core.DATA, exist_ok=True)
    if HIDDEN:                      # nowhere to print: keep the engine's messages in a file instead
        sys.stdout = sys.stderr = open(os.path.join(core.DATA, "app.log"), "a", buffering=1, encoding="utf-8")
    core.init_db()
    if not core.integrity_ok():
        tell("WARNING: the shop's data file (data/shop.db) looks damaged.\n\nDo not keep working. Copy the newest file from data/backups "
             "over data/shop.db (see 'Restore a backup' in the guide), then start again.")
        return 1
    core.backup_today()
    from app import app
    from waitress import serve
    lan = "--lan" in sys.argv or os.path.exists(os.path.join(core.DATA, "allow-other-devices.txt"))
    host = "0.0.0.0" if lan else "127.0.0.1"
    ip = lan_ip() if lan else None
    print("=" * 62)
    print("  The shop app is running." + ("" if HIDDEN else " KEEP THIS WINDOW OPEN."))
    print(f"  On this computer:       {URL}")
    if ip:
        print(f"  Other devices on Wi-Fi: http://{ip}:{PORT}")
        print("  (Only use this on the shop's own password-protected Wi-Fi.)")
    else:
        print("  Other devices: switched off. Switch on under Settings.")
    print("=" * 62)
    if core.FROZEN and WIN:
        first_run_setup()
    threading.Timer(1.2, open_window).start()
    if HIDDEN:
        threading.Thread(target=lambda: serve(app, host=host, port=PORT, threads=8), daemon=True).start()
        if tray(lambda: os._exit(0)):
            os._exit(0)
        threading.Event().wait()        # no tray on this computer: keep running until the PC is switched off
    serve(app, host=host, port=PORT, threads=8)
    return 0


if __name__ == "__main__":
    sys.exit(main())
