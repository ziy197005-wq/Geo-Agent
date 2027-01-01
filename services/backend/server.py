"""Loopback-only bootstrap diagnostics. Never launch third-party services."""
import ctypes
import hmac
import http.client
import json
import socket
import sys
import threading
import winreg
from pathlib import Path
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Header, HTTPException

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from library import Library
from simulation import Simulation
from agent import LocalAgent
from cluster import Cluster, edu_root
import psycopg
import local_models


class Memory(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
        (name, ctypes.c_uint64) for name in
        ("total", "available", "page", "free_page", "virtual", "free_virtual", "ext")
    ]


def free_mib():
    state = Memory()
    state.size = ctypes.sizeof(state)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(state)):
        return 0
    return state.available // 2**20


def local_json(port, route):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=0.7)
    try:
        client.request("GET", route)
        response = client.getresponse()
        if response.status != 200:
            return None
        return json.loads(response.read(262144))
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        client.close()


def postgres():
    root = edu_root()
    if root:
        try:
            cluster = Cluster(root)
            cluster.start()
            with cluster.connect() as db:
                return bool(db.execute("SELECT 1 FROM libraries LIMIT 1").description)
        except (ValueError, OSError, psycopg.Error):
            return False
    # Our private cluster uses an ephemeral port. Check the bundled executables before setup.
    from cluster import binaries
    folder = binaries()
    return all((folder / exe).is_file() for exe in ("initdb.exe", "pg_ctl.exe", "postgres.exe"))


def has_wsl2():
    # Registry metadata only. Do not start a distro.
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Lxss") as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                with winreg.OpenKey(root, winreg.EnumKey(root, i)) as distro:
                    try:
                        if winreg.QueryValueEx(distro, "Version")[0] == 2:
                            return True
                    except FileNotFoundError:
                        continue
    except OSError:
        return False
    return False


def diagnose():
    memory = free_mib()
    tags = local_json(11434, "/api/tags")
    models = tags.get("models") if isinstance(tags, dict) else None
    names = {m["name"] for m in models if isinstance(m, dict)
             and isinstance(m.get("name"), str)} if isinstance(models, list) else set()
    milvus = milvus_ready()
    docker = ct_docker_ready()
    return dict(memory=memory, heavyAllowed=memory >= 3072, docker=bool(docker), wsl=has_wsl2(),
                ollama=isinstance(models, list), qwen="qwen3.5:2b" in names,
                bge="bge-m3:latest" in names, postgres=postgres(), milvus=milvus, edu=bool(edu_root()))


def milvus_ready():
    try:
        if not ct_docker_ready():
            return False
        local_models.milvus("collections/list")
        return True
    except ValueError:
        return False


def ct_docker_ready():
    return bool(ctypes.windll.kernel32.WaitNamedPipeW(r"\\.\pipe\dockerDesktopLinuxEngine", 1))


def create_app(secret):
    library = Library()
    simulation = Simulation()
    agent = LocalAgent(free_mib)

    @asynccontextmanager
    async def lifespan(app):
        yield
        agent.close()
        simulation.close()
        library.close()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.post("/library")
    def manage(body: dict, authorization: str = Header(default="")):
        if not hmac.compare_digest(authorization.encode(), ("Bearer " + secret).encode()):
            raise HTTPException(status_code=401)
        try:
            action = body["action"]
            if action == "resources":
                return {"memory": free_mib()}
            if action == "serviceStatus":
                edu = Path(body["root"]) == edu_root()
                services = local_models.edu_snapshot() if edu else {}
                return dict(edu=edu, services=services, memory=free_mib(), docker=ct_docker_ready())
            if action in ("startDatabase", "serviceControl"):
                args = body["args"] if action == "serviceControl" else dict(service="postgres", start=True)
                start = args.get("start")
                if Path(body["root"]) != edu_root() or type(start) is not bool:
                    raise ValueError("请确认 edu_rag 工作区及操作")
                if not start and args.get("confirmed") is not True:
                    raise ValueError("请先确认停止共享服务")
                with library.lock:
                    if start and free_mib() < 3072:
                        raise ValueError("可用内存不足 3 GiB，已暂停启动")
                    if not start and (library.cluster or simulation.cluster or agent.catalogue.cluster):
                        raise ValueError("请先关闭正在使用的工作区会话")
                    return local_models.edu_service(args.get("service"), start)
            if action.startswith("agent"):
                with library.lock:
                    if library.cluster or simulation.cluster:
                        raise ValueError("请先退出知识库和模拟案例")
                    return agent.command(Path(body["root"]), action, body["args"])
            if agent.catalogue.cluster:
                with library.lock:
                    agent.close()
            if action.startswith("sim"):
                with library.lock:
                    if action != "simClose" and (not simulation.cluster or action == "simPreview") and free_mib() < 3072:
                        return {"error":"内存不足 3 GiB，请释放资源后重试"}
                    if library.cluster:
                        return {"error":"请先退出知识库"}
                    return simulation.command(Path(body["root"]), action, body["args"])
            if simulation.cluster:
                return {"error":"请先退出模拟案例"}
            if action.startswith("research"):
                heavy = action == "researchCheck" or (
                    action == "researchCreate" and body["args"].get("level") != "notes")
                if free_mib() < (3072 if heavy or not library.cluster else 1536):
                    return {"error":"可用内存不足，请稍后再试。模型检查与生成需要 3 GiB。"}
            if action.startswith("eval"):
                reading = action in ("evalLibraries", "evalList", "evalQuestions", "evalDetail")
                minimum = 1536 if reading and library.cluster else 3072
                if free_mib() < minimum:
                    return {"error":f"评估已暂停，请释放内存至 {minimum / 1024:g} GiB 后继续"}
            if action == "close":
                library.close()
                return {}
            if action in ("startVectors", "stopVectors"):
                if action == "stopVectors" and body["args"].get("confirmed") is not True:
                    return {"error": "请先确认停止向量服务"}
                if action == "startVectors" and free_mib() < 3072:
                    return {"error": "启动向量服务需至少 3 GiB 可用内存"}
                with library.lock:
                    return local_models.vectors_service(action == "startVectors")
            if action in ("search", "indexBatch"):
                args = body["args"]
                heavy = action == "indexBatch" or args.get("mode") != "bm25" or args.get("rerank")
                if free_mib() < (3072 if heavy else 1536):
                    return {"error": "可用内存不足，已暂停。模型操作需要 3 GiB，可尝试关闭重排使用关键词检索。"}
            if (not library.cluster or action in ("preview","restore","backup","commit","resplit","version")) and free_mib() < 3072:
                return {"error": "可用内存低于 3 GiB，已暂停，请释放资源后重试"}
            return library.command(Path(body["root"]), action, body["args"], body.get("selected"))
        except ValueError as error:
            return {"error": str(error) if type(error) is ValueError else "文件格式或编码异常"}
        except Exception:
            if body.get("action","").startswith("sim"):
                return {"error":"模拟案例操作未完成，请检查本地模型、磁盘与独立数据库状态"}
            return {"error": "操作未完成，请检查文件格式、可用空间、目录权限或数据库状态"}

    @app.get("/status")
    def status(authorization: str = Header(default="")):
        if not hmac.compare_digest(authorization.encode(), ("Bearer " + secret).encode()):
            raise HTTPException(status_code=401)
        return diagnose()

    return app


def main():
    secret = sys.stdin.readline().strip()
    if len(secret) < 32:
        return 1
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        config = uvicorn.Config(create_app(secret), log_level="error", access_log=False,
                                proxy_headers=False, ws="none", timeout_graceful_shutdown=2)
        server = uvicorn.Server(config)

        def watch_parent():
            sys.stdin.read(1)
            server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True).start()
        sock.listen(16)
        print(sock.getsockname()[1], flush=True)
        server.run(sockets=[sock])


if __name__ == "__main__":
    sys.exit(main())
