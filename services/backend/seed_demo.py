"""Explicit local maintenance command. No HTTP endpoint and no automatic seeding."""
import os
from pathlib import Path
import secrets
import sys
from uuid import uuid4

from psycopg.types.json import Jsonb

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from documents import extract, split
from library import DEMO_KB, Library, backup, check_path, hash_of, write_blob

NAME = "地灾观测 · 随机测试库"
COUNT = 50
OPTIONS = dict(size=512, overlap=64, parent=0)
TYPES = {
    "滑坡": ("坡体位移", "毫米", 180),
    "崩塌": ("岩体裂隙宽度", "毫米", 65),
    "泥石流": ("沟道水深", "厘米", 230),
    "地面沉降": ("累计沉降", "毫米", 95),
    "地面塌陷": ("塌陷坑深度", "厘米", 350),
    "地裂缝": ("地表裂缝宽度", "毫米", 120),
}


def samples():
    rng = secrets.SystemRandom()
    kinds = (list(TYPES)*9)[:COUNT]
    rng.shuffle(kinds)
    for n, kind in enumerate(kinds, 1):
        code = f"GEO{n:03d}"
        metric, unit, bound = TYPES[kind]
        terrain = rng.choice(["山麓缓坡","河谷阶地","盆地边缘","丘陵过渡带","峡谷地段"])
        rain = rng.randint(1, 1500)/10
        value = rng.randint(1, bound*10)/10
        text = (f"模拟测试资料 {code}，仅供检索教学，不是真实监测记录。\n"
                f"虚构观测站 {code}，灾种为{kind}，教学场景为{terrain}。\n"
                f"{code} 的24小时累计降雨量为 {rain:.1f} 毫米。"
                f"该站记录的{metric}为 {value:.1f} {unit}。\n"
                "所有数值由程序随机生成，不用于科研结论、预警或处置。")
        yield f"模拟-{code}-{kind}.txt", text.encode("utf8")


def seed(root):
    if (root/"postgres17/data/postmaster.pid").exists():
        raise ValueError("知识库正在使用，请先返回环境设置或退出程序")
    service = Library()
    try:
        service.command(root,"listNames",{})
        with service.cluster.connect() as db:
            existing = db.execute("SELECT deleted FROM libraries WHERE id=%s",(DEMO_KB,)).fetchone()
            if existing:
                count = db.execute("SELECT count(*) AS n FROM links WHERE kb=%s AND NOT deleted",
                                   (DEMO_KB,)).fetchone()["n"]
                return dict(created=0, active=0 if existing["deleted"] else count)
            if db.execute("SELECT 1 FROM libraries WHERE name=%s", (NAME,)).fetchone():
                raise ValueError("已有同名库，未写入")
            before = backup(db, root)
            db.execute("INSERT INTO libraries(id,name,note) VALUES(%s,%s,%s)",
                       (DEMO_KB,NAME,"50 条独立随机样本，编号 GEO001 至 GEO050。仅供教学检索。"))
            for title, raw in samples():
                pages = extract(title, raw)
                chunks = split(pages,OPTIONS)
                doc, version = uuid4(), uuid4()
                digest = hash_of(raw)
                write_blob(root,digest,raw)
                db.execute("""INSERT INTO versions(id,doc,rev,digest,title,pages)
                              VALUES(%s,%s,1,%s,%s,%s)""",
                           (version,doc,digest,title,Jsonb(pages)))
                db.execute("""INSERT INTO links(kb,doc,active,options,chunks)
                              VALUES(%s,%s,%s,%s,%s)""",
                           (DEMO_KB,doc,version,Jsonb(OPTIONS),Jsonb(chunks)))
            count = db.execute("""SELECT count(DISTINCT doc) AS n FROM links
                WHERE kb=%s AND NOT deleted AND jsonb_array_length(chunks)>0""",
                (DEMO_KB,)).fetchone()["n"]
            if count != COUNT:
                raise ValueError("资料数量不符，取消数据库写入")
            return dict(created=count, active=count, backup=before)
    finally:
        service.close()


if __name__ == "__main__":
    config = Path(os.environ["LOCALAPPDATA"])/"org.georag.desktop"/"data.path"
    root = Path(config.read_text("utf8"))
    if not root.is_absolute() or root.drive.startswith("\\\\") or not (root/"postgres17/data/PG_VERSION").is_file():
        raise ValueError("请先初始化本机数据库")
    for path in [root, *root.parents]:
        check_path(path)
    print(seed(root))
