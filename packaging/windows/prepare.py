"""Run from the repository root in the isolated Windows build environment."""
import math
import os
from pathlib import Path
import struct
import subprocess
import sys


def icon(n):
    pixels = bytearray()
    for row in range(n):
        for col in range(n):
            x, y = (col + .5) / n, 1 - (row + .5) / n
            radius = math.hypot(max(abs(x - .5) - .29, 0), max(abs(y - .5) - .29, 0))
            rgb = (15, 70, 68)
            if .11 < x < .89 and abs(y - (.26 + abs(x - .48) * .95)) < .045:
                rgb = (241, 251, 244)
            if .22 < x < .78 and abs(y - (.49 + abs(x - .48) * .86)) < .04:
                rgb = (119, 220, 185)
            pixels.extend((*reversed(rgb), 255 if radius < .2 else 0))
    return struct.pack("<IiiHHIIiiII", 40, n, 2*n, 1, 32, 0, len(pixels), 0, 0, 0, 0) + pixels + bytes(n*n//8)


def prepare():
    native = Path(sys.prefix) / "Library/bin"
    os.environ["PATH"] = str(native) + os.pathsep + os.environ["PATH"]
    root = Path("apps/desktop/src-tauri")
    (root/"icons").mkdir(exist_ok=True)
    (root/"binaries").mkdir(exist_ok=True)
    sizes = [16, 32, 48, 64, 128]
    header = struct.pack("<HHH", 0, 1, len(sizes))
    body = bytes()
    for size in sizes:
        image = icon(size)
        header += struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(image),
                              6 + 16*len(sizes) + len(body))
        body += image
    (root/"icons/icon.ico").write_bytes(header + body)
    subprocess.run([sys.executable, "-I", "-m", "PyInstaller", "--onefile", "--noconfirm",
                    "--log-level", "WARN", "--name", "georag-api-x86_64-pc-windows-msvc",
                    "--distpath", str(root/"binaries"), "--hidden-import", "uvicorn.logging",
                    "--paths", "services/backend", "--add-binary", str(native / "libexpat.dll") + ";.",
                    "--add-data", "infra/compose.yaml;infra",
                    "--copy-metadata", "langchain-core", "--copy-metadata", "langgraph",
                    "services/backend/server.py"], check=True)


if __name__ == "__main__":
    prepare()
