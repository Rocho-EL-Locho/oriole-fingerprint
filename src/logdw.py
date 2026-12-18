#!/usr/bin/python3 -I
"""logdw.py <socket>: print the messages of the Android programs (liblog, socket logdw) as text.

Like logdw.py of the modem in the main project, but text messages only: the service manager sends a binary security entry
with every request, which only gets in the way here. LEVEL (environment, 2=V ... 6=E) hides the unimportant.
"""
import os, socket, struct, sys, time

TEXT = (0, 1, 3, 4)             # main, radio, system, crash
level = int(os.environ.get("LEVEL", "2"))
path = sys.argv[1]
try:
    os.unlink(path)
except FileNotFoundError:
    pass
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
s.bind(path)
os.chmod(path, 0o666)
while True:
    d = s.recv(65536)
    if len(d) < 13 or d[0] not in TEXT or d[11] < level:
        continue
    _, tid, sec, ns = struct.unpack_from("<BHII", d)
    parts = d[12:].split(b"\0")
    if parts[0] == b"linker":
        continue
    text = parts[1].decode("utf-8", "replace").rstrip() if len(parts) > 1 else ""
    print("%s.%03d %s %s: %s" % (time.strftime("%H:%M:%S", time.localtime(sec)), ns // 1000000,
          "??VDIWEF"[d[11]] if d[11] < 8 else "?", parts[0].decode("utf-8", "replace"), text), flush=True)
