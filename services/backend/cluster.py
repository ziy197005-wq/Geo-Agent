"""Private PostgreSQL cluster, started only when the library is opened."""
import ctypes as ct
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row


class Blob(ct.Structure):
    _fields_ = [("length", ct.c_uint32), ("data", ct.c_void_p)]


def protect(data, decrypt=False):
    raw = ct.create_string_buffer(data)
    source = Blob(len(data), ct.addressof(raw))
    result = Blob()
    crypt = ct.windll.crypt32
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not transform(ct.byref(source), None, None, None, None, 1, ct.byref(result)):
        raise ValueError("无法使用当前 Windows 账户解锁数据库")
    try:
        return ct.string_at(result.data, result.length)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(result.data))


def binaries():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "postgres" / "bin"
    return (Path(__file__).resolve().parents[2] /
            "apps/desktop/node_modules/@embedded-postgres/windows-x64/native/bin")


def edu_root():
    config = Path(os.environ.get("LOCALAPPDATA", ".")) / "org.georag.desktop/data.path"
    if config.is_file():
        root = Path(config.read_text("utf8").strip())
        if root.is_absolute() and not root.drive.startswith("\\\\") and (root / "edu.pg").is_file():
            return root
    return None


class Cluster:
    def __init__(self, root, *, simulation=False):
        self.root = root
        self.simulation = simulation
        self.edu = None
        self.home = root / "postgres17"
        self.started = False

    def run(self, exe, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
        subprocess.run([binaries() / (exe + ".exe"), *args], check=True, timeout=50,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL if exe == "pg_ctl" else subprocess.PIPE,
                       env=env, creationflags=subprocess.CREATE_NO_WINDOW)

    def start(self):
        workspace = self.root.parent if self.simulation else self.root
        marker = workspace / "edu.pg"
        if marker.exists():
            if workspace != edu_root() or marker.is_symlink():
                raise ValueError("请使用已迁移的本机工作区")
            try:
                credentials = json.loads(protect(marker.read_bytes(), True))
                self.password = credentials["georag"]
                self.port = 15433
                self.edu = credentials
                return
            except (KeyError, TypeError, OSError, ValueError) as exc:
                raise ValueError("无法读取 edu_rag 本机凭据，请检查 Windows 账户及工作区") from exc
        if not self.home.exists():
            temp = self.root / ("tmp/cluster-" + uuid4().hex)
            temp.mkdir()
            password = secrets.token_hex(32).encode()
            (temp / "credential").write_bytes(protect(password))
            with tempfile.NamedTemporaryFile(delete_on_close=False) as pw:
                pw.write(password + b"\n")
                pw.close()
                self.run("initdb", "-D", temp / "data", "-U", "georag", "-E", "UTF8",
                         "--locale=C", "--auth=scram-sha-256", "--pwfile=" + pw.name)
            temp.rename(self.home)
        secret = protect((self.home / "credential").read_bytes(), True).decode()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.run("pg_ctl", "-D", self.home / "data", "-l", self.home / "startup.log",
                 "-w", "-t", "30", "-o",
                 f"-h 127.0.0.1 -p {self.port} -B 4096 -N 10 -c work_mem=2MB "
                 "-c maintenance_work_mem=16MB -c max_parallel_workers=0 "
                 "-c jit=off -c log_min_error_statement=panic", "start")
        self.started = True
        self.password = secret

    def connect(self, dbname="postgres", user="georag", password=None):
        if self.edu is not None:
            if self.simulation:
                if dbname != "georag_sim" or user not in ("sim_reader", "sim_writer"):
                    raise ValueError("模拟库仅允许专用角色访问")
            elif dbname == "postgres" and user == "georag":
                dbname = "georag"
            else:
                raise ValueError("知识库仅允许专用角色访问")
            password = self.edu[user]
        return psycopg.connect(host="127.0.0.1", hostaddr="127.0.0.1", port=self.port,
                               user=user, password=password or self.password, dbname=dbname,
                               sslmode="disable", connect_timeout=4, row_factory=dict_row,
                               options="-c statement_timeout=15000 -c lock_timeout=3000")

    def close(self):
        if self.started:
            self.run("pg_ctl", "-D", self.home / "data", "-w", "-t", "15", "-m", "fast", "stop")
            self.started = False
