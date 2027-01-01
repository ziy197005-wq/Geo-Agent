"""Check extracted NSIS payloads and exercise upgrade + rollback on disposable synthetic data."""
import argparse
from contextlib import contextmanager
import hashlib
import http.client
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time

PROJECT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT/"services/backend"))
from test_library import workspace
from server import free_mib


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def unpack(archiver, installer, dest):
    subprocess.run([archiver, "t", installer], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([archiver, "x", installer, "-o"+str(dest)], check=True, stdout=subprocess.DEVNULL)
    for name in ("georag.exe","georag-api.exe","postgres/bin/postgres.exe",
                 "postgres/bin/pg_ctl.exe","postgres/bin/initdb.exe"):
        path = dest/name
        require(path.is_file() and path.stat().st_size, "missing "+name)
    return dest/"georag-api.exe"


@contextmanager
def session(executable, root):
    require(free_mib() >= 3072, "low memory")
    token = secrets.token_hex(32)
    proc = subprocess.Popen([executable], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        proc.stdin.write(token+"\n")
        proc.stdin.flush()
        port = int(proc.stdout.readline())

        def request(action, selected=None, **args):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=90)
            try:
                data = dict(action=action, root=str(root), args=args,
                            selected=str(selected) if selected else None)
                conn.request("POST","/library",json.dumps(data),
                             {"Authorization":"Bearer "+token,"Content-Type":"application/json"})
                reply = conn.getresponse()
                result = json.loads(reply.read())
                require(reply.status==200 and "error" not in result, (action,result.get("error")))
                return result
            finally:
                conn.close()

        try:
            yield request
        finally:
            request("close")
    finally:
        proc.stdin.close()
        proc.stdout.close()
        require(proc.wait(timeout=25)==0, "backend failed to shut down")


def verify(request, kb):
    hit = request("search",kb=kb,query="沉降量",mode="bm25")["hits"][0]
    require(hit["page"]==1 and "17 毫米" in hit["text"], "citation mismatch")


def exercise(old, new, temp, seconds):
    root = workspace(temp/"旧版资料")
    file = temp/"教学样本.txt"
    file.write_text("合成观测样本中，甲站沉降量为 17 毫米。",encoding="utf8")
    options = dict(size=128,overlap=16,parent=0)
    with session(old,root) as request:
        kb = request("create",name="验收库",note="")["current"]
        key = request("preview",file,kb=kb,options=options)["key"]
        request("commit",kb=kb,key=key,options=options)
        verify(request,kb)
        old_backup = root/"backups"/request("backup")["filename"]
    with session(new,root) as request:
        verify(request,kb)
        item = request("researchCreate",kb=kb,topic="沉降量",level="notes")
        current_backup = root/"backups"/request("backup")["filename"]
        request("close")
        choice, = request("agentList")["libraries"]
        require(choice["id"]==kb and choice["name"]=="验收库","agent context")
        response = request("agentRun",mode="search",query="沉降量",kb=kb)
        require("17 毫米" in response["steps"][0]["rows"][0]["text"],"agent result")
        request("agentClose")
        start = time.monotonic()
        count = 0
        low = free_mib()
        while count < 10 or time.monotonic()-start < seconds:
            low = min(low,free_mib())
            require(low >= 3072, "memory guard")
            verify(request,kb)
            count += 1
            if count%60 == 0:
                request("close")
                print("checks",count,"min free MiB",low,flush=True)
            time.sleep(1)
        print("checks",count,"seconds",round(time.monotonic()-start),"min free MiB",low,flush=True)
    for index,(binary,archive) in enumerate(((new,old_backup),(new,current_backup),(old,old_backup))):
        recovered = workspace(temp/("恢复"+str(index)))
        with session(binary,recovered) as request:
            request("restore",archive)
            verify(request,kb)
            rows = request("researchList",kb=kb)["records"]
            require([r["id"] for r in rows]==([item["id"]] if index==1 else []),"snapshot mismatch")
    print("upgrade, new backup, old backup and rollback OK")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--archiver", default="7z")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        old = unpack(args.archiver,args.old,temp/"old")
        new = unpack(args.archiver,args.new,temp/"new")
        for name in ("georag.exe","georag-api.exe"):
            original = args.new.parents[2]/name
            expected = original.read_bytes()
            if name == "georag.exe":
                # Tauri marks just the installer copy with BundleType::Nsis.
                marker = b"__TAURI_BUNDLE_TYPE_VAR_UNK"
                require(expected.count(marker)==1,"unexpected Tauri bundle marker")
                expected = expected.replace(marker,b"__TAURI_BUNDLE_TYPE_VAR_NSS")
            require(hashlib.sha256((new.parent/name).read_bytes()).digest()==
                    hashlib.sha256(expected).digest(),name+" differs")
        print("NSIS payload hashes OK",flush=True)
        exercise(old,new,temp,args.seconds)


if __name__=="__main__":
    main()
