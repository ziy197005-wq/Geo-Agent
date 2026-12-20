"""Synthetic teaching records. No import path into the document catalogue."""
import json
import random
import re
import secrets
from pathlib import Path
from uuid import UUID, uuid4

from psycopg import sql
from psycopg.types.json import Jsonb

import local_models
from cluster import Cluster
from library import check_path

KINDS = ("滑坡", "崩塌", "泥石流", "地面塌陷", "地面沉降", "地裂缝")
DEFAULT = [100, 25, 105, 30]
FIELDS = {"title": 60, "setting": 400, "observations": 600, "question": 240}
MARK = "模拟数据 · 坐标由程序生成 · 仅供教学"
DDL = """
CREATE TABLE IF NOT EXISTS cases (
 id uuid PRIMARY KEY,
 simulated boolean NOT NULL DEFAULT true CHECK (simulated),
 coordinate_source text NOT NULL DEFAULT 'program' CHECK (coordinate_source='program'),
 kind text NOT NULL CHECK(kind IN ('滑坡','崩塌','泥石流','地面塌陷','地面沉降','地裂缝')),
 title text NOT NULL CHECK(length(title) BETWEEN 1 AND 60),
 setting text NOT NULL, observations text NOT NULL, question text NOT NULL,
 lon numeric(9,6) NOT NULL, lat numeric(9,6) NOT NULL,
 bounds jsonb NOT NULL CHECK(jsonb_array_length(bounds)=4 AND jsonb_typeof(bounds)='array'),
 seed bigint NOT NULL CHECK(seed BETWEEN 0 AND 4294967295),
 model text NOT NULL, digest text NOT NULL, note text NOT NULL DEFAULT '',
 archived boolean NOT NULL DEFAULT false, created timestamptz NOT NULL DEFAULT now(),
 CHECK(lon BETWEEN -180 AND 180 AND lat BETWEEN -90 AND 90),
 CHECK(lon BETWEEN (bounds->>0)::numeric AND (bounds->>2)::numeric),
 CHECK(lat BETWEEN (bounds->>1)::numeric AND (bounds->>3)::numeric)
);
REVOKE ALL ON cases FROM PUBLIC;
GRANT SELECT, INSERT ON cases TO sim_writer;
GRANT UPDATE(note, archived) ON cases TO sim_writer;
CREATE OR REPLACE VIEW agent_cases AS
 SELECT id,kind,title,observations,lon,lat,note,xmin::text AS revision,created
 FROM cases WHERE simulated AND coordinate_source='program' AND NOT archived;
GRANT SELECT ON agent_cases TO sim_reader;
"""


def location(bounds, seed):
    if (not isinstance(bounds, list) or len(bounds) != 4 or
            any(type(x) not in (float, int) or not -180 <= x <= 180 or x != round(x, 6)
                for x in bounds)):
        raise ValueError("请输入有效的经纬度，最多保留六位小数")
    west, south, east, north = bounds
    if not west < east or not -90 <= south < north <= 90:
        raise ValueError("西界须小于东界，南界须小于北界，纬度范围为 -90 至 90")
    if type(seed) is not int or not 0 <= seed <= 4294967295:
        raise ValueError("种子须为 0 至 4294967295 的整数")
    rng = random.Random(seed)
    return [rng.randint(round(a*1e6), round(b*1e6))/1e6 for a,b in ((west,east),(south,north))]


def generate(kind, bounds, seed):
    if kind not in KINDS:
        raise ValueError("不支持的灾种")
    lon, lat = location(bounds, seed)
    model = local_models.CHAT
    digest = local_models.model_id(model)
    schema = {"type":"object", "additionalProperties":False, "required":list(FIELDS),
              "properties":{key:{"type":"string", "maxLength":n} for key,n in FIELDS.items()}}
    response = local_models.request(11434, "/api/chat", {
        "model":model, "format":schema, "think":False, "stream":False, "keep_alive":0,
        "options":{"num_ctx":2048, "num_predict":480, "temperature":0.55, "seed":seed},
        "messages":[{"role":"system","content":"只生成虚构的中文地质灾害课堂练习。"
                     "不要出现真实地名、人名、日期、坐标、预警或处置建议。不得引用真实事件。"},
                    {"role":"user","content":f"灾种为{kind}。title 是简短标题，setting 描写地质背景，"
                     "observations 描写可观察的现象，question 是一个课堂讨论问题。每项不超过六十字。"}]
    }, timeout=95)
    try:
        record = json.loads(response["message"]["content"])
        if not isinstance(record, dict) or record.keys() != FIELDS.keys():
            raise TypeError
        for key, limit in FIELDS.items():
            value = record[key].strip()
            if not 1 <= len(value) <= limit or re.search(r"经度|纬度|北纬|东经|南纬|西经|°|\x00", value):
                raise TypeError
            record[key] = value
    except (TypeError, KeyError, ValueError, AttributeError) as exc:
        raise ValueError("生成内容未通过校验，请重新生成。没有写入数据库。") from exc
    return dict(record, id=str(uuid4()), kind=kind, lon=lon, lat=lat, bounds=bounds, seed=seed,
                model=model, digest=digest, simulated=True, coordinate_source="program", label=MARK)


class Simulation:
    def __init__(self):
        self.cluster = None
        self.draft = None

    def close(self):
        self.draft = None
        if self.cluster:
            self.cluster.close()
            self.cluster = None

    def open(self, root):
        folder = root / "simulation"
        for path in (folder, folder/"tmp", folder/"postgres17"):
            check_path(path)
        if self.cluster:
            if self.cluster.root != folder:
                raise ValueError("请重启后切换工作区")
            return
        (folder/"tmp").mkdir(parents=True, exist_ok=True)
        cluster = Cluster(folder, simulation=True)
        try:
            cluster.start()
            if cluster.edu is not None:
                self.password = cluster.edu["sim_writer"]
                self.reader_password = cluster.edu["sim_reader"]
                self.cluster = cluster
                return
            password = secrets.token_hex(32)
            reader = secrets.token_hex(32)
            with cluster.connect() as admin:
                admin.autocommit = True
                if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname='sim_writer'").fetchone():
                    admin.execute("CREATE ROLE sim_writer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
                admin.execute(sql.SQL("ALTER ROLE sim_writer PASSWORD {}").format(sql.Literal(password)))
                if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname='sim_reader'").fetchone():
                    admin.execute("CREATE ROLE sim_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
                admin.execute(sql.SQL("ALTER ROLE sim_reader PASSWORD {}").format(sql.Literal(reader)))
                admin.execute("ALTER ROLE sim_reader SET default_transaction_read_only = on")
                if not admin.execute("SELECT 1 FROM pg_database WHERE datname='georag_sim'").fetchone():
                    admin.execute("CREATE DATABASE georag_sim")
                admin.execute("REVOKE CONNECT ON DATABASE postgres, template1 FROM PUBLIC")
                admin.execute("REVOKE CONNECT ON DATABASE georag_sim FROM PUBLIC")
                admin.execute("GRANT CONNECT ON DATABASE georag_sim TO sim_writer, sim_reader")
            with cluster.connect("georag_sim") as db:
                db.execute(DDL)
            self.password = password
            self.reader_password = reader
            self.cluster = cluster
        except Exception:
            cluster.close()
            raise

    def connect(self):
        return self.cluster.connect("georag_sim", "sim_writer", self.password)

    def command(self, root, action, args):
        if action == "simClose":
            self.close()
            return {}
        if not (root/".georag-root").is_file():
            raise ValueError("请先初始化工作区")
        self.open(root)
        if action == "simPreview":
            self.draft = None
            seed = args.get("seed")
            self.draft = generate(args["kind"], args.get("bounds", DEFAULT),
                                  secrets.randbits(32) if seed is None else seed)
            return {"draft":dict(self.draft)}
        if action == "simDiscard":
            self.draft = None
            return {}
        with self.connect() as db:
            if action == "simSave":
                if not self.draft or args.get("id") != self.draft["id"]:
                    raise ValueError("预览已失效，请重新生成")
                db.execute("""INSERT INTO cases(id,kind,title,setting,observations,question,
                              lon,lat,bounds,seed,model,digest)
                              VALUES(%(id)s,%(kind)s,%(title)s,%(setting)s,%(observations)s,
                              %(question)s,%(lon)s,%(lat)s,%(bounds)s,%(seed)s,%(model)s,%(digest)s)""",
                           {**self.draft, "bounds":Jsonb(self.draft["bounds"])})
            elif action in ("simArchive", "simNote"):
                key = UUID(args["id"])
                if action == "simArchive" and type(args.get("archived")) is bool:
                    db.execute("UPDATE cases SET archived=%s WHERE id=%s", (args["archived"],key))
                elif action == "simNote" and isinstance(args.get("note"),str) and len(args["note"]) <= 500:
                    db.execute("UPDATE cases SET note=%s WHERE id=%s", (args["note"],key))
                else:
                    raise ValueError("无效的修改参数")
            elif action == "simExport":
                record = db.execute("SELECT * FROM cases WHERE id=%s", (UUID(args["id"]),)).fetchone()
                if not record:
                    raise ValueError("案例不存在")
                out = root/"exports"
                check_path(out)
                name = f"模拟案例-{uuid4().hex}.json"
                with (out/name).open("x", encoding="utf8") as f:
                    json.dump({"label":MARK, **record, "lon":float(record["lon"]),
                               "lat":float(record["lat"])}, f, ensure_ascii=False, indent=2, default=str)
                return {"filename":name}
            elif action != "simList":
                raise ValueError("不支持的模拟操作")
            page = args.get("page",1)
            if type(page) is not int or not 1 <= page <= 1000000:
                raise ValueError("页码无效")
            filters = (args.get("showArchived") is True, args.get("filter",""))
            where = " FROM cases WHERE archived=%s AND (%s='' OR kind=%s)"
            params = (*filters, filters[1])
            total = db.execute("SELECT count(*) AS n"+where, params).fetchone()["n"]
            page = min(page,max(1,(total+19)//20))
            rows = db.execute("SELECT *"+where+" ORDER BY created DESC LIMIT 20 OFFSET %s",
                              (*params, (page-1)*20)).fetchall()
        if action == "simSave":
            self.draft = None
        return {"rows":rows, "page":page, "total":total}
