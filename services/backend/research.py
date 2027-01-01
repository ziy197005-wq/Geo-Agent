"""Extractive research records. Model responses can select indices, never supply report prose."""
import hashlib
import re
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

import evaluation
import local_models as models
import retrieval

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_checks (
 id uuid PRIMARY KEY, model text NOT NULL, policy text NOT NULL,
 passed boolean NOT NULL, created timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS research_reports (
 id uuid PRIMARY KEY, kb uuid NOT NULL REFERENCES libraries(id), signature text NOT NULL,
 topic text NOT NULL, level text NOT NULL, evidence jsonb NOT NULL, reason text NOT NULL,
 policy text NOT NULL, model text, probe uuid REFERENCES research_checks(id),
 experiment uuid REFERENCES eval_runs(id), approved timestamptz,
 created timestamptz NOT NULL DEFAULT now());
"""
POLICY = "0.7.0/bm25-5/extract-320"
LABELS = {"notes":"资料摘录", "summary":"结构化摘要", "report":"研究报告"}
OFFLINE = "模型不可用，仅开放资料摘录"
NEED_TEST = "请先运行本机模型检查"
NEED_EVAL = "完整报告需要同库 BM25、K=5、Qwen 重排实验通过初筛"


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


def probe(db):
    digest = models.model_id(models.CHAT)
    try:
        ids = models.select_evidence("乙站记录的降雨量是多少？", [
            "甲站观测到气温 19 摄氏度。", "乙站记录的降雨量为 28 毫米。", "丙站记录了风向。"])
    except ValueError:
        ids = []
    if models.model_id(models.CHAT) != digest:
        raise ValueError("模型发生变化，请重新检查")
    db.execute("INSERT INTO research_checks(id,model,policy,passed) VALUES(%s,%s,%s,%s)",
               (uuid4(), digest, POLICY, ids == [2]))


def capability(db, kb, signature):
    try:
        digest = models.model_id(models.CHAT)
    except ValueError:
        return dict(level="notes", reason=OFFLINE)
    check = db.execute("""SELECT id,passed FROM research_checks WHERE model=%s AND policy=%s
                          ORDER BY created DESC LIMIT 1""", (digest, POLICY)).fetchone()
    if not check or not check["passed"]:
        return dict(level="notes", model=digest,
                    reason=NEED_TEST if not check else "模型未准确选出证据，仅开放资料摘录")
    result = dict(level="summary", reason=NEED_EVAL, model=digest, probe=check["id"])
    run = db.execute("""SELECT r.id,r.scores,r.results FROM eval_runs r
        JOIN eval_sets s ON s.id=r.dataset WHERE s.kb=%s AND s.signature=%s AND s.kind='rag'
        AND jsonb_array_length(r.results)=jsonb_array_length(s.questions)
        AND r.config=%s ORDER BY r.created DESC LIMIT 1""",
        (kb, signature, Jsonb(dict(engine=evaluation.ENGINE, mode="bm25", k=5, rerank=True,
                                  chat=digest, embed=None)))).fetchone()
    if run:
        scores = run["scores"]
        result["experiment"] = run["id"]
        if (sum("recall" in row["metrics"] for row in run["results"]) >= 5
                and scores.get("recall", 0) >= .9 and scores.get("citation", 0) >= .9
                and scores.get("answer", 0) >= .8 and scores.get("abstain") == 1):
            result.update(level="report", reason="初筛通过。报告仍需多文档证据和人工审核。")
    return result


def extract(hit):
    quote = hit["text"][:320]
    return {**{k:hit[k] for k in ("doc","version","rev","title","digest","page","start")},
            "end":hit["start"]+len(quote), "quote":quote, "hash":fingerprint(quote),
            "clipped":len(hit["text"])>len(quote)}


def highlights(rows, topic):
    """Group complete source sentences by exact wording, keeping one citation per document."""
    grouped = {}
    terms = set(retrieval.tokens(topic))
    for i, row in enumerate(rows, 1):
        for match in re.finditer(r"[^。！？\n]+[。！？]", row["quote"]):
            if match.start() == 0 and row["start"] != 0:
                continue
            sentence = match.group().strip()
            shared = terms.intersection(retrieval.tokens(sentence))
            if len(sentence) >= 4 and any(len(t) > 1 for t in shared):
                grouped.setdefault(sentence, {})[row["doc"]] = i
    return [dict(text=text, refs=list(refs.values())) for text,refs in grouped.items()]


def cross_check(rows, topic):
    return [item for item in highlights(rows, topic)
            if len(item["refs"]) >= 2 and len(item["text"]) >= 8]


def outline(record):
    if record["level"] == "notes":
        return []
    if record["level"] == "report":
        return cross_check(record["evidence"], record["topic"])
    points = highlights(record["evidence"], record["topic"])
    return sorted(points, key=lambda p: -len(p["refs"]))[:3]


def create(db, kb, signature, args):
    topic = args["topic"].strip()
    wanted = args.get("level")
    if wanted not in LABELS or not 1 <= len(topic) <= 300 or any(ord(c)<32 for c in topic):
        raise ValueError("请填写单行研究主题，最多 300 字")
    data = retrieval.search(db, kb, dict(query=topic, mode="bm25", limit=5))
    hits = data["hits"]
    if not hits:
        raise ValueError("未检索到证据，未生成记录")
    cap = {} if wanted == "notes" else capability(db, kb, signature)
    level, reason = "notes", cap.get("reason", "")
    rows = [extract(h) for h in hits]
    if cap.get("level") in ("summary", "report"):
        try:
            ids = models.select_evidence(topic, [r["quote"] for r in rows])
            if models.model_id(models.CHAT) != cap["model"]:
                raise ValueError("模型变化")
        except ValueError:
            reason = "模型调用或引用校验失败，已保留未筛选的关键词摘录"
        else:
            if not ids:
                raise ValueError("模型未选出直接证据，未生成摘要或报告。可改用资料摘录核查。")
            rows = [rows[i-1] for i in ids[:3]]
            level = "summary"
            if not highlights(rows, topic):
                level, reason = "notes", "未找到可完整引用的主题原句，已降级为资料摘录"
            elif wanted == "summary":
                reason = ""
            elif cap["level"] == "report":
                if len({r["doc"] for r in rows}) >= 2 and cross_check(rows, topic):
                    level, reason = "report", ""
                else:
                    reason = "缺少至少两份文档共同支持的完整原句，已降级为摘要"
    key = uuid4()
    db.execute("""INSERT INTO research_reports
        (id,kb,signature,topic,level,evidence,reason,policy,model,probe,experiment)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (key,kb,signature,topic,level,Jsonb(rows),reason,POLICY,cap.get("model"),
         cap.get("probe"),cap.get("experiment")))
    return {"id":str(key), "level":level, "reason":reason}


def verify(db, root, record, signature):
    from library import check_path
    if record["signature"] != signature or record["policy"] != POLICY:
        raise ValueError("语料或处理规则已变化，请重新整理")
    rows = record["evidence"]
    if not rows:
        raise ValueError("缺少来源")
    for item in rows:
        page = db.execute("""SELECT v.pages->>%s AS body,v.digest,v.title,v.rev
            FROM links l JOIN versions v ON v.id=l.active AND v.doc=l.doc
            WHERE l.kb=%s AND l.doc=%s AND l.active=%s AND NOT l.deleted""",
            (item["page"]-1,record["kb"],item["doc"],item["version"])).fetchone()
        if (not page or not page["body"] or not item["quote"].strip()
                or not 0 <= item["start"] < item["end"] <= len(page["body"])
                or page["body"][item["start"]:item["end"]] != item["quote"]
                or any(page[k] != item[k] for k in ("digest","title","rev"))
                or fingerprint(item["quote"]) != item["hash"]):
            raise ValueError("原文与引用不一致，禁止确认或导出")
        path = root/"originals"/page["digest"]
        check_path(path)
        if not path.is_file():
            raise ValueError("原件缺失或已变化，禁止确认或导出")
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if digest != page["digest"]:
            raise ValueError("原件缺失或已变化，禁止确认或导出")
    if record["level"] == "report":
        cap = capability(db, record["kb"], signature)
        if (cap["level"] != "report" or cap["model"] != record["model"]
                or cap["experiment"] != record["experiment"] or not cross_check(rows,record["topic"])):
            raise ValueError("报告能力、评估或证据已变化，请重新检查并生成")


def render(record):
    level, rows = record["level"], record["evidence"]
    lines = [LABELS[level]+" · 人工已核对", "研究主题（用户输入）　"+record["topic"],
             "记录编号　"+str(record["id"]), "审核时间　"+str(record["approved"]),
             "语料指纹　"+record["signature"],
             "范围　当前知识库 BM25 前五个候选块，仅摘录原文，不外推。"]
    if level != "notes":
        lines.extend(["筛选模型　"+models.CHAT+" · "+record["model"],
                      "来源文档数　"+str(len({r["doc"] for r in rows}))])
        if level == "report":
            lines.extend(["评估编号　"+str(record["experiment"]),
                          "核对方法　按文档去重，仅列出至少两份来源逐字一致的主题原句。",
                          "复核范围　逐条核对原文、数字单位和跨文档语义。", "", "多文档共同陈述"])
        else:
            lines.extend(["", "主题要点 · 原句摘录"])
        for claim in outline(record):
            lines.append("".join(f"[{i}]" for i in claim["refs"])+" "+claim["text"])
    lines.extend(["", "原文依据"])
    for i, row in enumerate(rows, 1):
        lines.append(f"[{i}] {row['title']} · v{row['rev']} · 第 {row['page']} 页 · "
                     f"[{row['start']}, {row['end']})")
        lines.extend("│ "+line for line in row["quote"].splitlines())
        lines.append("原件 SHA-256　"+row["digest"])
        lines.append("摘录 SHA-256　"+row["hash"])
    lines.extend(["", "局限　片段可能缺少上下文。相同表述不保证来源独立，不代表已验证其科学真实性。"])
    return "\n".join(lines)+"\n"


def command(db, root, action, args):
    from library import check_path
    kb = UUID(str(args["kb"]))
    signature, _ = retrieval.manifest(db, kb)
    if action == "researchList":
        records = db.execute("""SELECT id,topic,level,approved,created,signature FROM research_reports
            WHERE kb=%s ORDER BY created DESC""", (kb,)).fetchall()
        return dict(records=records, signature=signature)
    if action in ("researchCheck", "researchStatus"):
        if action == "researchCheck":
            probe(db)
        return capability(db,kb,signature)
    if action == "researchCreate":
        return create(db,kb,signature,args)
    record = db.execute("SELECT * FROM research_reports WHERE kb=%s AND id=%s",
                        (kb,args["id"])).fetchone()
    if not record:
        raise ValueError("记录不存在")
    rows = record["evidence"]
    if action == "researchDetail":
        return dict(record=record, claims=outline(record), stale=signature != record["signature"]
                    or record["policy"] != POLICY)
    if action == "researchApprove":
        if (record["approved"] or args.get("confirmed") is not True
                or args.get("reviews") != [r["hash"] for r in rows]
                or (record["level"] == "report" and args.get("agreement") is not True)):
            raise ValueError("请逐条核对原文、数字、单位及上下文，确认跨文档语义一致")
        verify(db,root,record,signature)
        db.execute("UPDATE research_reports SET approved=now() WHERE id=%s", (record["id"],))
        return {"approved":True}
    if action != "researchExport" or not record["approved"] or args.get("confirmed") is not True:
        raise ValueError("请先审核并确认导出")
    verify(db,root,record,signature)
    folder = root/"exports"
    check_path(folder)
    name = "GeoRAG-"+uuid4().hex+".txt"
    with (folder/name).open("x", encoding="utf-8-sig") as output:
        output.write(render(record))
    return {"filename":name}
