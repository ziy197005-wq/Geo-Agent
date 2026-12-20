"""Single-user document catalogue. All commands run under one application lock."""
import hashlib
import json
import os
import stat
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from cluster import Cluster, protect
from documents import LIMIT, extract, split
import retrieval
import evaluation
import research

DEMO_KB = "259e4d23-160f-46d8-9b5b-adbbfdbeaa50"

SCHEMA = """
CREATE TABLE IF NOT EXISTS libraries (
 id uuid PRIMARY KEY, name text NOT NULL CHECK(length(name) BETWEEN 1 AND 80),
 note text NOT NULL CHECK(length(note)<=500), deleted boolean NOT NULL DEFAULT false,
 created timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS live_names ON libraries(lower(name)) WHERE NOT deleted;
CREATE TABLE IF NOT EXISTS versions (
 id uuid PRIMARY KEY, doc uuid NOT NULL, rev int NOT NULL CHECK(rev>0),
 digest text UNIQUE NOT NULL CHECK(digest ~ '^[a-f0-9]{64}$'),
 title text NOT NULL, pages jsonb NOT NULL, created timestamptz NOT NULL DEFAULT now(),
 UNIQUE(doc,rev), UNIQUE(doc,id));
CREATE TABLE IF NOT EXISTS links (
 kb uuid REFERENCES libraries(id), doc uuid NOT NULL, active uuid NOT NULL,
 options jsonb NOT NULL, chunks jsonb NOT NULL, deleted boolean NOT NULL DEFAULT false,
 PRIMARY KEY(kb,doc), FOREIGN KEY(doc,active) REFERENCES versions(doc,id));
"""
TABLES = ("libraries", "versions", "links", "eval_sets", "eval_runs",
          "research_checks", "research_reports")


def one(db, sql, args):
    row = db.execute(sql, args).fetchone()
    if not row:
        raise ValueError("记录不存在或已变更，请刷新后重试")
    return row


def hash_of(data):
    return hashlib.sha256(data).hexdigest()


def check_path(path):
    if path.exists() and path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("不支持链接或同步目录")


def write_blob(root, digest, raw):
    if hash_of(raw) != digest:
        raise ValueError("文件校验失败")
    path = root / "originals" / digest
    check_path(path)
    if path.exists():
        if hash_of(path.read_bytes()) != digest:
            raise ValueError("已有原件校验异常，已停止写入")
        return
    stage = root / "tmp" / uuid4().hex
    with stage.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    stage.rename(path)


def snapshot(db):
    return {
        "libraries": db.execute("SELECT id,name,note,deleted,id=%s AS demo FROM libraries ORDER BY created",
                                (DEMO_KB,)).fetchall(),
        "files": db.execute("""
            SELECT l.kb,l.doc,l.active,l.options,l.deleted,v.title,v.rev,
                   jsonb_array_length(l.chunks) AS count,
                   to_char(v.created,'YYYY-MM-DD HH24:MI') AS stamp
            FROM links l JOIN versions v ON l.active=v.id ORDER BY v.created DESC
        """).fetchall(),
    }


def backup(db, root):
    filename = datetime.now().strftime("GeoRAG-%Y%m%d-%H%M%S-") + uuid4().hex[:6] + ".grb"
    stage = root / "tmp" / filename
    with zipfile.ZipFile(stage, "x") as archive:
        for table in TABLES:
            with db.cursor(name="backup_rows") as cursor:
                cursor.itersize = 1
                cursor.execute(f"SELECT row_to_json(t)::text AS item FROM {table} t")
                for i, row in enumerate(cursor):
                    archive.writestr(f"{table}/{i}", protect(row["item"].encode()))
        for row in db.execute("SELECT digest FROM versions"):
            digest = row["digest"]
            path = root / "originals" / digest
            check_path(path)
            raw = path.read_bytes()
            if hash_of(raw) != digest:
                raise ValueError("原件校验失败，备份未完成")
            archive.writestr("originals/" + digest, protect(raw))
        archive.writestr("manifest", protect(json.dumps([1, archive.namelist()]).encode()))
    stage.rename(root / "backups" / filename)
    return filename


def restore(db, root, path):
    if db.execute("SELECT 1 FROM libraries LIMIT 1").fetchone():
        raise ValueError("仅可恢复到空工作区，现有资料不会被覆盖")
    with zipfile.ZipFile(path) as archive:
        if any(i.file_size > 32*1024*1024 or i.compress_type != 0 for i in archive.infolist()):
            raise ValueError("备份格式不正确")
        version, names = json.loads(protect(archive.read("manifest"), True))
        if version != 1 or names + ["manifest"] != archive.namelist():
            raise ValueError("备份清单校验失败")
        for table in TABLES:
            for name in names:
                if name.startswith(table + "/"):
                    item = protect(archive.read(name), True).decode()
                    db.execute(f"INSERT INTO {table} SELECT * FROM json_populate_record(NULL::{table},%s)", (item,))
        for row in db.execute("SELECT digest FROM versions"):
            digest = row["digest"]
            write_blob(root, digest, protect(archive.read("originals/" + digest), True))


class Library:
    def __init__(self):
        self.lock = threading.Lock()
        self.cluster = None
        self.preview = None

    def close(self):
        with self.lock:
            if self.cluster:
                self.cluster.close()
                self.cluster = None
            self.preview = None

    def command(self, root, action, args, selected=None):
        with self.lock:
            if not (root / ".georag-root").is_file():
                raise ValueError("工作区未初始化")
            for folder in ("originals", "tmp", "backups", "postgres17"):
                check_path(root / folder)
            if not self.cluster:
                cluster = Cluster(root)
                try:
                    cluster.start()
                    with cluster.connect() as db:
                        db.execute(SCHEMA)
                        db.execute(retrieval.SCHEMA)
                        db.execute(evaluation.SCHEMA)
                        db.execute(research.SCHEMA)
                except Exception:
                    cluster.close()
                    raise
                self.cluster = cluster
            if root != self.cluster.root:
                raise ValueError("请重启后切换工作区")
            try:
                with self.cluster.connect() as db:
                    return self.execute(db, root, action, args, selected)
            except psycopg.errors.UniqueViolation:
                raise ValueError("名称或关联已存在，请检查回收站或更换名称") from None

    def execute(self, db, root, action, a, selected):
        if action == "agentSources":
            return {"libraries": db.execute("""
                SELECT b.id,b.name,b.id=%s AS demo,count(l.doc) AS documents
                FROM libraries b LEFT JOIN links l ON l.kb=b.id AND NOT l.deleted
                WHERE NOT b.deleted GROUP BY b.id ORDER BY b.created,b.id""", (DEMO_KB,)).fetchall()}
        if action == "listNames":
            return {"libraries": db.execute(
                "SELECT id,name FROM libraries WHERE NOT deleted AND id<>%s ORDER BY created",
                (DEMO_KB,)).fetchall()}
        demo = a.get("kb") and UUID(str(a["kb"])) == UUID(DEMO_KB)
        if action == "link" and (demo or UUID(str(a["target"])) == UUID(DEMO_KB)):
            raise ValueError("随机测试资料与其他知识库隔离，不能跨库关联")
        if demo and (action.startswith("research") or action in
                ("preview", "resplit", "commit", "version", "edit")):
            raise ValueError("测试库仅供检索和评估，请使用其他知识库管理研究资料")
        if action.startswith("research"):
            return research.command(db, root, action, a)
        if action.startswith("eval"):
            return evaluation.command(db, root, action, a)
        if action in ("search", "indexState", "indexBatch"):
            return retrieval.handle(db, action, a)
        kb, doc = a.get("kb"), a.get("doc")
        if action in ("create", "edit"):
            name, note = a["name"].strip(), a["note"].strip()
            if not 1 <= len(name) <= 80 or len(note) > 500:
                raise ValueError("名称需 1–80 字，说明最多 500 字")
            if action == "create":
                kb = uuid4()
                db.execute("INSERT INTO libraries(id,name,note) VALUES(%s,%s,%s)", (kb,name,note))
            else:
                one(db, "UPDATE libraries SET name=%s,note=%s WHERE id=%s AND NOT deleted RETURNING id",
                    (name,note,kb))
        elif action == "trashLibrary":
            one(db, "UPDATE libraries SET deleted=%s WHERE id=%s RETURNING id", (a["deleted"],kb))
        elif action == "trashFile":
            one(db, "UPDATE links SET deleted=%s WHERE kb=%s AND doc=%s RETURNING doc",
                (a["deleted"],kb,doc))
        elif action == "history":
            return {"history": db.execute("""SELECT id,rev,title,digest,
                     to_char(created,'YYYY-MM-DD HH24:MI') AS stamp
                     FROM versions WHERE doc=%s ORDER BY rev DESC""", (doc,)).fetchall()}
        elif action == "link":
            one(db, """INSERT INTO links(kb,doc,active,options,chunks)
                SELECT b.id,l.doc,l.active,l.options,l.chunks FROM links l JOIN libraries b ON b.id=%s
                WHERE l.kb=%s AND l.doc=%s AND NOT l.deleted AND NOT b.deleted RETURNING kb""",
                (a["target"],kb,doc))
        elif action in ("preview", "resplit", "commit", "version"):
            return self.import_file(db, root, action, a, selected)
        elif action == "backup":
            return {"filename": backup(db,root)}
        elif action == "restore":
            restore(db,root,Path(selected))
        elif action == "cancel":
            self.preview = None
        elif action != "list":
            raise ValueError("不支持的操作")
        return {**snapshot(db), "current": kb}

    def import_file(self, db, root, action, a, selected):
        kb, doc = a["kb"], a.get("doc")
        one(db, "SELECT id FROM libraries WHERE id=%s AND NOT deleted", (kb,))
        if doc:
            one(db, "SELECT active FROM links WHERE kb=%s AND doc=%s AND NOT deleted", (kb,doc))
        if action == "preview":
            self.preview = None
            path = Path(selected)
            with path.open("rb") as handle:
                raw = handle.read(LIMIT + 1)
            digest = hash_of(raw)
            old = db.execute("SELECT doc,id,rev,title FROM versions WHERE digest=%s", (digest,)).fetchone()
            if old and doc and str(old["doc"]) != doc:
                raise ValueError("该内容已属于另一份文档，请直接关联")
            if old:
                doc = str(old["doc"])
                if db.execute("SELECT 1 FROM links WHERE doc=%s AND kb=%s", (doc,DEMO_KB)).fetchone():
                    raise ValueError("测试文档不可导入其他知识库")
                link = db.execute("SELECT deleted FROM links WHERE kb=%s AND doc=%s", (kb,doc)).fetchone()
                if link:
                    raise ValueError("本库已有关联，请从回收站恢复" if link["deleted"] else
                                     "内容重复，请使用版本管理查看或切换")
            pages = extract(path.name, raw)
            self.preview = dict(key=uuid4().hex, kb=kb, doc=doc or str(uuid4()), old=old,
                                raw=raw, digest=digest, title=path.name, pages=pages)
        if action == "version":
            current = one(db, "SELECT pages FROM versions WHERE doc=%s AND id=%s", (doc,a["id"]))
            options = one(db,"SELECT options FROM links WHERE kb=%s AND doc=%s",(kb,doc))["options"]
            chunks = split(current["pages"], options)
            db.execute("UPDATE links SET active=%s,chunks=%s WHERE kb=%s AND doc=%s",
                       (a["id"],Jsonb(chunks),kb,doc))
            return {**snapshot(db), "current": kb}
        p = self.preview
        if not p or kb != p["kb"] or (action != "preview" and p["key"] != a["key"]):
            raise ValueError("预览过期，请重新选取文件")
        if action != "commit":
            chunks = split(p["pages"], a["options"])
            p.update(options=a["options"], chunks=chunks)
            sample = [{**c, "text": p["pages"][c["page"]-1][c["start"]:c["stop"]]} for c in chunks[:5]]
            return dict(key=p["key"], duplicate=bool(p["old"]), sample=sample,
                        title=p["title"], count=len(chunks), digest=p["digest"])
        if a["options"] != p["options"]:
            raise ValueError("参数改变后请重新预览")
        doc = p["doc"]
        write_blob(root, p["digest"], p["raw"])
        if p["old"]:
            active = p["old"]["id"]
        else:
            active = uuid4()
            db.execute("""INSERT INTO versions(id,doc,rev,digest,title,pages)
                SELECT %s,%s,coalesce(max(rev),0)+1,%s,%s,%s FROM versions WHERE doc=%s""",
                (active,doc,p["digest"],p["title"],Jsonb(p["pages"]),doc))
        db.execute("""INSERT INTO links(kb,doc,active,options,chunks) VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(kb,doc) DO UPDATE SET active=excluded.active,
            options=excluded.options,chunks=excluded.chunks""",
            (kb,doc,active,Jsonb(p["options"]),Jsonb(p["chunks"])))
        self.preview = None
        return {**snapshot(db), "current": kb}
