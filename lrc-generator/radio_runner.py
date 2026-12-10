"""Run the editor headlessly; stop when the owning radio process closes its pipe."""
import os
import sys
import threading


def watch_owner():
    # Do not hold a Windows CRT file lock in a blocking read while numerical
    # libraries initialize their DLLs on Streamlit's script thread.
    if os.name == "nt":
        import ctypes
        import msvcrt
        import time
        from ctypes import wintypes
        peek = ctypes.windll.kernel32.PeekNamedPipe
        peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                         ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        handle = msvcrt.get_osfhandle(sys.stdin.fileno())
        available = wintypes.DWORD()
        while peek(handle, None, 0, None, ctypes.byref(available), None) and not available.value:
            time.sleep(.25)
    else:
        os.read(sys.stdin.fileno(), 1)
    os._exit(0)


if __name__ == "__main__":
    port = int(sys.argv[1])
    threading.Thread(target=watch_owner, daemon=True).start()
    from streamlit.web import cli
    sys.argv = ["streamlit", "run", os.path.join(os.path.dirname(__file__), "app.py"),
                "--server.address", "127.0.0.1", "--server.port", str(port),
                "--server.headless", "true", "--browser.gatherUsageStats", "false"]
    cli.main()
