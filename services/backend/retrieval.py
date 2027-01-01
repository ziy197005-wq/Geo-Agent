"""Local evidence retrieval over the active versions of exactly one library."""
import hashlib
import heapq
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from uuid import UUID, uuid4

import local_models as models

SCHEMA = """
CREATE TABLE IF NOT EXISTS retrieval_index (
 kb uuid PRIMARY KEY REFERENCES libraries(id), collection text UNIQUE NOT NULL,
 signature text NOT NULL, indexed integer NOT NULL CHECK(indexed>=0),
 total integer NOT NULL, model text NOT NULL, updated timestamptz NOT NULL DEFAULT now()
);
"""
SOURCE = """ FROM links l JOIN versions v ON v.id=l.active AND v.doc=l.doc
             JOIN libraries k ON k.id=l.kb
             WHERE l.kb=%s AND NOT l.deleted AND NOT k.deleted """
TOKEN = re.compile(r"[\u3400-\u9fff]+|[a-z0-9]+(?:\.[0-9]+)?")


def tokens(text):
    for word in TOKEN.findall(unicodedata.normalize("NFKC", text).lower()):
        if word[0].isascii():
            yield word
        else:
            for ch in word:
                if ch not in "的和是与了在有为对及中请问呢吗":
                    yield ch
            for pos in range(len(word)-1):
                yield word[pos:pos+2]


def bm25(query, passages, limit=20):
    """Keep only query-term frequencies, not all text or a full dictionary."""
    wanted = set(tokens(query))
    df = Counter()
    lengths = 0
    matched = []
    n = 0
    for key, text in passages:
        counts = Counter(tokens(text))
        length = counts.total()
        n += 1
        lengths += length
        tf = {w: counts[w] for w in wanted.intersection(counts)}
        if tf:
            df.update(tf.keys())
            matched.append((key, length, tf))
    if not matched:
        return []
    avg = lengths / n
    idf = {w: math.log1p((n - f + .5) / (f + .5)) for w, f in df.items()}

    def score(length, tf):
        norm = 1.2 * (.25 + .75 * length / avg)
        return sum(idf[w] * freq * 2.2 / (freq + norm) for w, freq in tf.items())

    return heapq.nsmallest(limit, ((key, score(length, tf)) for key, length, tf in matched),
                           key=lambda pair: (-pair[1], pair[0]))


def fuse(*lists):
    scores = defaultdict(float)
    for ranking in lists:
        for rank, (key, _) in enumerate(ranking, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores.items(), key=lambda x: (-x[1], x[0]))


def manifest(db, kb):
    if not db.execute("SELECT 1 FROM libraries WHERE id=%s AND NOT deleted", (kb,)).fetchone():
        raise ValueError("知识库已移入回收站或不存在")
    rows = db.execute("""SELECT l.doc,l.active,l.options,v.digest,
                         jsonb_array_length(l.chunks) AS n""" + SOURCE + " ORDER BY l.doc", (kb,)).fetchall()
    data = json.dumps(rows, sort_keys=True, default=str).encode()
    return hashlib.sha256(data).hexdigest(), sum(row["n"] for row in rows)


def passages(db, kb, doc=None, page=None, start=0, wanted=None):
    # The ordinal is defined before filtering. Re-check every returned ID against SQL.
    with db.cursor(name="rag_sources") as cur:
        cur.itersize = 1
        cur.execute("SELECT l.doc,l.active,l.chunks,v.pages,v.title,v.rev,v.digest" +
                    SOURCE + " ORDER BY l.doc", (kb,))
        key = 0
        for row in cur:
            if doc and str(row["doc"]) != doc:
                key += len(row["chunks"])
                continue
            for c in row["chunks"]:
                key += 1
                if key <= start or (page and c["page"] != page) or (wanted is not None and key not in wanted):
                    continue
                text = row["pages"][c["page"]-1]
                yield key, row, c, text


def excerpt(row, chunk, page):
    left, right = chunk["parentStart"], chunk["parentEnd"]
    return dict(doc=str(row["doc"]), version=str(row["active"]), title=row["title"],
                rev=row["rev"], digest=row["digest"], page=chunk["page"],
                start=chunk["start"], end=chunk["stop"],
                text=page[chunk["start"]:chunk["stop"]],
                parent=page[left:right] if left is not None else None,
                parentStart=left, parentEnd=right)


def index_state(db, kb):
    return db.execute("SELECT * FROM retrieval_index WHERE kb=%s", (kb,)).fetchone()


def generation_id(signature, model):
    return hashlib.sha256((signature + model).encode()).hexdigest()


def progress(db, kb, verify=False):
    signature, total = manifest(db, kb)
    state = index_state(db, kb)
    valid = state and state["signature"] == signature
    result = {"total": total, "indexed": state["indexed"] if valid else 0,
              "stale": bool(state and not valid)}
    if verify and valid:
        collection = state["collection"]
        result["present"] = models.exists(collection)
        result["actual"] = (models.count(collection, generation_id(signature, state["model"]))
                            if result["present"] else 0)
    return result


def build(db, kb, reset=False):
    fingerprint, total = manifest(db, kb)
    if not total:
        raise ValueError("请先导入文档")
    state = index_state(db, kb)
    collection = state["collection"] if state else "georag_" + uuid4().hex
    present = models.exists(collection)
    model = models.model_id(models.EMBED)
    offset = 0
    if (state and present and not reset and state["signature"] == fingerprint
            and state["model"] == model):
        offset = state["indexed"]
    if not present:
        models.create(collection)
    generation = generation_id(fingerprint, model)
    if offset < total:
        batch = []
        stream = passages(db, kb, start=offset)
        try:
            for key, row, c, page in stream:
                batch.append((key, str(row["doc"]), c["page"], page[c["start"]:c["stop"]]))
                if len(batch) == 2:
                    break
        finally:
            stream.close()
        vectors = models.embed([item[3] for item in batch], last=offset+len(batch) == total)
        models.upsert(collection, [
            dict(id=key, source_id=doc, source_page=page, generation=generation, vector=v)
            for (key, doc, page, _), v in zip(batch, vectors, strict=True)])
        offset += len(batch)
    if offset == total and models.count(collection, generation) != total:
        raise ValueError("向量条数与知识库不一致，请重新构建")
    db.execute("""INSERT INTO retrieval_index(kb,collection,signature,indexed,total,model)
                  VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(kb) DO UPDATE SET
                  signature=excluded.signature, indexed=excluded.indexed, total=excluded.total,
                  model=excluded.model, updated=now()""",
               (kb,collection,fingerprint,offset,total,model))
    return dict(indexed=offset, total=total, stale=False)


def dense(db, kb, query, doc, page):
    fingerprint, total = manifest(db, kb)
    state = index_state(db, kb)
    if not state or state["signature"] != fingerprint or state["indexed"] != total:
        raise ValueError("向量索引尚未完成或资料已变化，请先构建索引")
    generation = generation_id(fingerprint, state["model"])
    collection = state["collection"]
    if not models.exists(collection) or models.count(collection, generation) != total:
        raise ValueError("Milvus 索引缺失或不完整，请重新构建")
    if models.model_id(models.EMBED) != state["model"]:
        raise ValueError("嵌入模型已变化，请重新构建")
    return models.nearest(collection, generation, models.embed([query])[0], doc, page)


def search(db, kb, args):
    query = args.get("query", "").strip()
    mode = args.get("mode", "bm25")
    limit = args.get("limit", 5)
    page = args.get("page") or None
    doc = str(UUID(args["doc"])) if args.get("doc") else None
    if not 1 <= len(query) <= 300 or not set(tokens(query)):
        raise ValueError("请输入有效问题或关键词，最多 300 字")
    if mode not in ("bm25", "dense", "hybrid") or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("检索参数无效")
    if page is not None and (type(page) is not int or not 1 <= page <= 400):
        raise ValueError("页码必须为 1–400 的整数")
    if not manifest(db, kb)[1]:
        return {"hits": [], "quotes": []}

    lexical = semantic = []
    if mode != "dense":
        lexical = bm25(query, ((key, text[c["start"]:c["stop"]])
                               for key, _, c, text in passages(db, kb, doc, page)))
    if mode != "bm25":
        semantic = dense(db, kb, query, doc, page)
    ranking = fuse(lexical, semantic) if mode == "hybrid" else lexical or semantic
    found = {key: excerpt(row, c, text)
             for key, row, c, text in passages(db, kb, doc, page, wanted=dict(ranking))}
    hits = []
    seen = set()
    for key, score in ranking:
        if key not in found:
            continue
        item = found[key]
        identity = (item["doc"], item["page"], item["parentStart"] if item["parent"] else item["start"])
        if identity in seen:
            continue
        seen.add(identity)
        hits.append(dict(**item, score=score, bm25=dict(lexical).get(key), cosine=dict(semantic).get(key)))
        if len(hits) >= max(limit, 5):
            break
    quotes = []
    if args.get("rerank") and hits:
        candidates = [h["text"][:320] for h in hits[:5]]
        chosen = models.select_evidence(query, candidates)
        ranked = [hits[i-1] for i in chosen]
        hits = ranked + [h for h in hits if h not in ranked]
        quotes = [dict(citation=n+1, text=h["text"][:320]) for n,h in enumerate(ranked[:min(3,limit)])]
    return {"hits": hits[:limit], "quotes": quotes}


def handle(db, action, args):
    kb = UUID(str(args["kb"]))
    if action == "indexState":
        return progress(db, kb, verify=args.get("verify") is True)
    if action == "indexBatch":
        return build(db, kb, args.get("reset") is True)
    return search(db, kb, args)
