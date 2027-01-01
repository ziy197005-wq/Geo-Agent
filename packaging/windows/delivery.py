"""Build an internal distribution zip from the verified candidate and the offline manual."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[2]


def main():
    setup = Path(sys.argv[1]).resolve(strict=True)
    config = json.loads((PROJECT/"apps/desktop/src-tauri/tauri.conf.json").read_text("utf8"))
    version = config["version"]
    if setup.name != f"GeoRAG Desktop_{version}_x64-setup.exe":
        raise ValueError("unexpected installer name")
    manual = PROJECT/"docs/teacher-guide.html"
    files = {setup.name:setup.read_bytes(), "教师使用手册.html":manual.read_bytes()}
    checks = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name,data in files.items())
    files["SHA256SUMS.txt"] = checks.encode("utf8")
    archive = setup.with_name(f"GeoRAG-Desktop-{version}-Windows-x64.zip")
    with ZipFile(archive, "x") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    with ZipFile(archive) as bundle:
        if set(bundle.namelist()) != set(files) or any(bundle.read(n)!=b for n,b in files.items()):
            raise RuntimeError("delivery archive check failed")
    print(sha256(archive.read_bytes()).hexdigest(),archive.name)


if __name__ == "__main__":
    main()
