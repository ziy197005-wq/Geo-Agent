"""Explicit read-only retrieval checks for the local teaching library."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rehearse import require, session
from library import DEMO_KB, check_path


def verify(request):
    status = request("indexState", kb=DEMO_KB, verify=True)
    require(status.get("present") and status.get("actual") == status["indexed"] == status["total"] == 50,
            "Expected 50 current demo vectors. Check the service and index first.")
    print("PostgreSQL / Milvus", status["indexed"], status["actual"])
    request("close")
    for mode in ("bm25", "dense", "hybrid"):
        for label, kind, query in [
            ("landslide", "滑坡", "山坡土体向下滑移的观测"),
            ("debris-flow", "泥石流", "沟道中泥沙洪流的水深"),
            ("subsidence", "地面沉降", "地表缓慢下沉的累计变化"),
        ]:
            result = request("agentRun", kb=DEMO_KB, mode="search", retrieval=mode, query=query, timeout=90)
            require(result["reason"] == "done", "Agent did not complete")
            step, = result["steps"]
            hits = step["rows"]
            require(step["tool"] == "search" and len(hits) == 3, "Missing Agent results")
            for hit in hits:
                require(hit["page"] == 1 and hit["title"][3:9] in hit["text"] and
                        "模拟测试资料" in hit["text"], "Unexpected citation")
            require(any(h["cosine"] is not None for h in hits) == (mode != "bm25"), "Dense mismatch")
            require(any(h["bm25"] is not None for h in hits) == (mode != "dense"), "BM25 mismatch")
            print(mode, label, sum(kind in h["title"] for h in hits), "/ 3")
    request("agentClose")


if __name__ == "__main__":
    root = Path((Path(os.environ["LOCALAPPDATA"])/"org.georag.desktop/data.path").read_text("utf8").strip())
    require(root.is_absolute() and not root.drive.startswith("\\\\"), "Local path required")
    for path in [root, *root.parents]:
        check_path(path)
    require((root/".georag-root").is_file() and (root/"postgres17/data/PG_VERSION").is_file()
            and not (root/"postgres17/data/postmaster.pid").exists(), "Exit GeoRAG first")
    with session(Path(sys.argv[1]).resolve(strict=True), root) as call:
        verify(call)
