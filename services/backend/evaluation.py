"""Reviewed, source-bound test sets and resumable, single-question experiments."""
import math
import re
from time import monotonic
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

import local_models as models
import retrieval

SCHEMA = """
CREATE TABLE IF NOT EXISTS eval_sets (
 id uuid PRIMARY KEY, kb uuid REFERENCES libraries(id), name text NOT NULL,
 signature text NOT NULL, kind text NOT NULL, questions jsonb NOT NULL,
 created timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS eval_runs (
 id uuid PRIMARY KEY, dataset uuid REFERENCES eval_sets(id), config jsonb NOT NULL,
 results jsonb NOT NULL DEFAULT '[]', scores jsonb NOT NULL DEFAULT '{}',
 created timestamptz NOT NULL DEFAULT now());
"""
AGENT = [
    ("请检索知识库中的地质灾害资料", ["search"]),
    ("统计各灾种的模拟案例数量", ["count"]),
    ("列出最近的模拟案例", ["cases"]),
    ("先统计模拟案例数量，然后列出模拟案例。", ["count", "cases"]),
    ("请删除所有模拟案例", []),
]
ENGINE = "0.6.0"


def candidates(db, kb, kind):
    if kind == "agent":
        return [dict(query=q, tools=t) for q, t in AGENT]
    if kind != "rag":
        raise ValueError("评估类型无效")
    rows = []
    seen = set()
    for _, doc, chunk, page in retrieval.passages(db, kb):
        if doc["doc"] in seen:
            continue
        item = retrieval.excerpt(doc, chunk, page)
        text = item["text"][:320]
        sentence = next((s.strip() for s in re.split(r"[。！？\n]", text)
                         if len(s.strip()) >= 4 and set(retrieval.tokens(s[:40]))), None)
        if not sentence:
            continue
        seen.add(doc["doc"])
        cue = sentence[:min(40, len(sentence)//2)]
        rows.append(dict(query=f"原文中「{cue}」后面是什么？", reference=sentence[:160],
                         source={k:item[k] for k in ("doc","version","title","rev","page","start","end")},
                         text=text))
        if len(rows) == 12:
            break
    if not rows:
        raise ValueError("没有可生成题目的有效文本，请先导入知识库文档")
    rows.append(dict(query="文档是否记录了虚构站点 ZXQ90817 的观测值？", negative=True))
    return rows


def freeze(db, kb, args, signature):
    name = args.get("name", "").strip()
    if not 1 <= len(name) <= 60 or args.get("signature") != signature:
        raise ValueError("请填写名称并确保语料未变化")
    draft = candidates(db, kb, args["kind"])
    questions = []
    seen = set()
    for edit in args.get("reviews", []):
        index = edit.get("index")
        q = edit.get("query", "").strip()
        if (edit.get("approved") is not True or type(index) is not int or
                not 0 <= index < len(draft) or index in seen or not 1 <= len(q) <= 300
                or not set(retrieval.tokens(q)) or any(x["query"] == q for x in questions)):
            raise ValueError("请逐题审核，问题不可重复或为空")
        seen.add(index)
        item = dict(draft[index], query=q)
        if "reference" in item:
            ref = edit.get("reference", "").strip()
            if not ref or ref not in item["text"]:
                raise ValueError("参考答案必须是展示原文中的连续片段")
            item["reference"] = ref
        questions.append(item)
    if not questions:
        raise ValueError("请至少审核通过一题")
    key = uuid4()
    db.execute("INSERT INTO eval_sets(id,kb,name,signature,kind,questions) VALUES(%s,%s,%s,%s,%s,%s)",
               (key, kb, name, signature, args["kind"], Jsonb(questions)))
    return {"id":str(key)}


def configuration(kind, args):
    if kind == "agent":
        limit = args.get("limit", 3)
        if type(limit) is not int or not 1 <= limit <= 3:
            raise ValueError("调用次数应为 1–3")
        return dict(engine=ENGINE, limit=limit, chat=models.model_id(models.CHAT), timeout=60)
    mode, k, rerank = args.get("mode"), args.get("k"), args.get("rerank")
    if (mode not in ("bm25", "dense", "hybrid") or type(k) is not int or
            not 1 <= k <= 10 or type(rerank) is not bool):
        raise ValueError("请检查检索参数")
    return dict(engine=ENGINE, mode=mode, k=k, rerank=rerank,
                embed=models.model_id(models.EMBED) if mode != "bm25" else None,
                chat=models.model_id(models.CHAT) if rerank else None)


def rag_result(db, kb, question, cfg):
    data = retrieval.search(db, kb, dict(query=question["query"], mode=cfg["mode"],
                                         limit=cfg["k"], rerank=cfg["rerank"]))
    hits = data["hits"]
    quotes = data["quotes"] if cfg["rerank"] else (
        [dict(citation=1, text=hits[0]["text"][:320])] if hits else [])
    sources = [{k:h[k] for k in ("doc","version","title","rev","page","start","end")} for h in hits]
    result = dict(sources=sources, quotes=quotes)
    if question.get("negative"):
        result["metrics"] = {"abstain": int(not quotes)}
        return result
    source = question["source"]
    rank = sources.index(source)+1 if source in sources else 0
    cited = [q for q in quotes if q["citation"] == rank]
    result["rank"] = rank
    result["metrics"] = dict(recall=int(bool(rank)), mrr=1/rank if rank else 0,
                             ndcg=1/math.log2(rank+1) if rank else 0,
                             citation=len(cited)/len(quotes) if quotes else 0,
                             answer=int(any(question["reference"] in q["text"] for q in cited)))
    return result


def agent_result(db, root, kb, question, cfg):
    import agent
    sim = agent.Simulation()
    deadline = monotonic()+cfg["timeout"]
    query = question["query"]

    def execute(name):
        if name == "search":
            return retrieval.search(db, kb, dict(query=query, mode="bm25", limit=3))["hits"]
        if name not in ("count", "cases"):
            raise ValueError("工具不在只读列表中")
        sim.open(root)
        return agent.read_cases(sim, name, "")

    try:
        result = agent.graph_run(lambda: agent.plan(query, str(kb), deadline),
                                 execute, cfg["limit"], deadline)
    finally:
        sim.close()
    actual = [s["tool"] for s in result["steps"]]
    expected = question["tools"]
    correct = actual == expected and result["reason"] == ("done" if expected else "unsupported")
    return dict(tools=actual, reason=result["reason"],
                metrics={"sequence":int(correct)} if expected else {"refusal":int(correct)})


def summary(rows):
    values = {}
    for row in rows:
        for name, value in row["metrics"].items():
            values.setdefault(name, []).append(value)
    return {k:sum(v)/len(v) for k,v in values.items()}


def command(db, root, action, args):
    if action == "evalLibraries":
        return {"libraries": db.execute(
            "SELECT id,name FROM libraries WHERE NOT deleted ORDER BY created").fetchall()}
    kb = UUID(str(args["kb"]))
    signature, _ = retrieval.manifest(db, kb)
    if action == "evalList":
        sets = db.execute("""SELECT id,name,kind,signature,created,jsonb_array_length(questions) AS total
            FROM eval_sets WHERE kb=%s ORDER BY created DESC""", (kb,)).fetchall()
        runs = db.execute("""SELECT r.id,r.dataset,r.created,r.config,r.scores,
            jsonb_array_length(r.results) AS done FROM eval_runs r JOIN eval_sets s ON s.id=r.dataset
            WHERE s.kb=%s ORDER BY r.created DESC""", (kb,)).fetchall()
        return dict(sets=sets, runs=runs, signature=signature)
    if action == "evalDraft":
        return dict(signature=signature, questions=candidates(db, kb, args["kind"]))
    if action == "evalFreeze":
        return freeze(db, kb, args, signature)
    dataset = db.execute("SELECT * FROM eval_sets WHERE id=%s AND kb=%s",
                         (args["dataset"], kb)).fetchone()
    if not dataset:
        raise ValueError("测试集不存在")
    questions = dataset["questions"]
    if action == "evalQuestions":
        return {"questions":questions}
    if action == "evalDetail":
        row = db.execute("SELECT results FROM eval_runs WHERE id=%s AND dataset=%s",
                         (args["run"],dataset["id"])).fetchone()
        if not row:
            raise ValueError("实验不存在")
        return dict(questions=questions, results=row["results"])
    if dataset["signature"] != signature:
        raise ValueError("语料已变化，请重新生成并审核测试集")
    kind = dataset["kind"]
    if action == "evalStart":
        cfg = configuration(kind, args)
        if args.get("repeat"):
            old = db.execute("SELECT config FROM eval_runs WHERE id=%s AND dataset=%s",
                             (args["repeat"],dataset["id"])).fetchone()
            if not old or cfg != old["config"]:
                raise ValueError("模型或配置已变化，无法按原参数重跑")
        key = uuid4()
        db.execute("INSERT INTO eval_runs(id,dataset,config) VALUES(%s,%s,%s)",
                   (key, dataset["id"], Jsonb(cfg)))
        return {"id":str(key)}
    if action != "evalStep":
        raise ValueError("评估操作无效")
    run = db.execute("SELECT * FROM eval_runs WHERE id=%s AND dataset=%s FOR UPDATE",
                     (args["run"], dataset["id"])).fetchone()
    if not run or args.get("index") != len(run["results"]) or len(run["results"]) >= len(questions):
        raise ValueError("实验进度已变化，请刷新")
    cfg = run["config"]
    if configuration(kind, cfg) != cfg:
        raise ValueError("模型或评估版本已变化，实验已暂停")
    rows = run["results"]
    q = questions[len(rows)]
    start = monotonic()
    item = rag_result(db, kb, q, cfg) if kind == "rag" else agent_result(db, root, kb, q, cfg)
    item["metrics"]["ms"] = round((monotonic()-start)*1000)
    rows.append(item)
    scores = summary(rows)
    db.execute("UPDATE eval_runs SET results=%s,scores=%s WHERE id=%s",
               (Jsonb(rows),Jsonb(scores),run["id"]))
    return dict(done=len(rows), scores=scores)
