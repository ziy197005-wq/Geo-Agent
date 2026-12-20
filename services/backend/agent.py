"""Local planner. Only fixed read tools are reachable from the graph."""
import json
import os
import secrets
from time import monotonic
from typing import TypedDict

import local_models
from library import Library
from simulation import KINDS, MARK, Simulation

TOOLS = ("search", "count", "cases")
PRESETS = {"overview": ["count", "cases"], **{name: [name] for name in TOOLS}}


class State(TypedDict):
    plan: list[str]
    steps: list[dict]
    reason: str


def plan(query, kb, deadline):
    local_models.model_id(local_models.CHAT)
    allowed = list(TOOLS if kb else TOOLS[1:])
    schema = {"type": "object", "required": ["tools"], "additionalProperties": False,
              "properties": {"tools": {"type": "array", "maxItems": 4,
                                        "items": {"type": "string", "enum": allowed}}}}
    left = deadline - monotonic()
    if left <= 0:
        return []
    reply = local_models.request(11434, "/api/chat", {
        "model": local_models.CHAT, "format": schema, "think": False,
        "stream": False, "keep_alive": 0,
        "options": {"num_ctx": 2048, "num_predict": 100, "temperature": 0},
        "messages": [{"role": "system", "content":
            "只返回 tools 数组。按用户要求依次选择工具，每种最多一次。"
            "search 检索知识库，count 统计模拟案例数量，cases 列出模拟案例。"
            '例如用户问“有多少条教学案例？给我看看具体记录”，输出 {"tools":["count","cases"]}。'
            '仅查看记录时输出 {"tools":["cases"]}。'
            "只允许 " + ",".join(allowed) + "。无法完成或要求修改时返回空数组。"},
            {"role": "user", "content": query}]
    }, timeout=min(60, left))
    try:
        result = json.loads(reply["message"]["content"])
        if (not isinstance(result, dict) or set(result) != {"tools"} or
                not isinstance(result["tools"], list) or len(result["tools"]) > 4 or
                any(tool not in allowed for tool in result["tools"])):
            raise TypeError
        return result["tools"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("模型计划无效，请改用指定工具") from exc


def graph_run(planner, execute, limit, deadline):
    for key in ("LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING"):
        os.environ[key] = "false"
    from langgraph.graph import END, START, StateGraph
    from langsmith import tracing_context

    def decide(state):
        steps = state["steps"]
        if monotonic() >= deadline:
            return {"reason": "timeout"}
        tools = state["plan"]
        if not tools:
            return {"reason": "done" if steps else "unsupported"}
        if len(steps) >= limit:
            return {"reason": "limit"}
        if any(step["tool"] == tools[0] for step in steps):
            return {"reason": "repeat"}
        return {"reason": ""}

    def call(state):
        name, *rest = state["plan"]
        rows = execute(name)
        return {"plan": rest, "steps": [*state["steps"], {"tool": name, "rows": rows}]}

    graph = StateGraph(State)
    graph.add_node("planner", lambda _: {"plan": planner()})
    graph.add_node("decide", decide)
    graph.add_node("call", call)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "decide")
    graph.add_conditional_edges("decide", lambda s: END if s["reason"] else "call")
    graph.add_edge("call", "decide")
    with tracing_context(enabled=False):
        result = graph.compile().invoke({"plan": [], "steps": [], "reason": ""})
    return {"steps": result["steps"], "reason": result["reason"]}


def read_cases(sim, tool, kind):
    with sim.cluster.connect("georag_sim", "sim_reader", sim.reader_password) as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout='3s'")
        if tool == "count":
            return db.execute("""SELECT kind, count(*) AS total FROM agent_cases
                WHERE %s='' OR kind=%s GROUP BY kind ORDER BY kind""", (kind, kind)).fetchall()
        return db.execute("""SELECT * FROM agent_cases WHERE %s='' OR kind=%s
            ORDER BY created DESC, id LIMIT 10""", (kind, kind)).fetchall()


class LocalAgent:
    def __init__(self, free_mib):
        self.free_mib = free_mib
        self.catalogue = Library()
        self.pending = None
        self.visible = {}

    def close(self):
        self.visible.clear()
        self.pending = None
        self.catalogue.close()

    def guard(self):
        if self.free_mib() < 3072:
            raise ValueError("可用内存不足 3 GiB，已暂停助手")

    def command(self, root, action, args):
        if action in ("agentClose", "agentList", "agentRun"):
            self.visible = {}
            self.pending = None
        if action == "agentClose":
            self.close()
            return {}
        if not (root / ".georag-root").is_file():
            raise ValueError("请先初始化工作区")
        if action == "agentPropose":
            self.pending = None
            row = self.visible.get((root, args.get("id")))
            note = args.get("note")
            if not row or not isinstance(note, str) or len(note) > 500 or note == row["note"]:
                raise ValueError("请选择本轮案例并修改备注，最多 500 字")
            token = secrets.token_urlsafe(32)
            self.pending = (root, token, monotonic()+120, row, note)
            return dict(token=token, title=row["title"], before=row["note"], after=note)
        sim = Simulation()
        library = self.catalogue
        try:
            if action == "agentConfirm":
                pending, self.pending = self.pending, None
                if (not pending or pending[0] != root or args.get("token") != pending[1]
                        or monotonic() >= pending[2]):
                    raise ValueError("确认已失效，请重新预览")
                if args.get("approve") is not True:
                    return {"saved": False}
                self.guard()
                library.close()
                sim.open(root)
                row, note = pending[3:]
                with sim.connect() as db:
                    if monotonic() >= pending[2] or not db.execute(
                            """UPDATE cases SET note=%s WHERE id=%s AND xmin::text=%s
                               AND simulated AND NOT archived RETURNING id""",
                            (note, row["id"], row["revision"])).fetchone():
                        raise ValueError("记录已变化或确认过期，请重新查询")
                self.visible.clear()
                return {"saved": True}

            self.guard()
            if action == "agentList":
                return {**library.command(root, "agentSources", {}), "kinds": KINDS}
            if action != "agentRun" or set(args) - {"mode", "query", "kb", "kind", "limit", "timeout", "retrieval"}:
                raise ValueError("不支持该操作或参数")
            retrieval = args.get("retrieval", "bm25")
            if retrieval not in ("bm25", "dense", "hybrid"):
                raise ValueError("请选择关键词、语义或混合检索")
            mode, query = args.get("mode", "auto"), args.get("query", "").strip()
            kb, kind = args.get("kb"), args.get("kind", "")
            limit, timeout = args.get("limit", 3), args.get("timeout", 60)
            if (type(limit) is not int or not 1 <= limit <= 3 or type(timeout) is not int
                    or not 10 <= timeout <= 90 or kind not in ("", *KINDS)
                    or mode not in ("auto", *PRESETS) or len(query) > 300
                    or (mode in ("auto", "search") and not query)):
                raise ValueError("请检查任务、筛选条件、调用次数和超时设置")
            deadline = monotonic() + timeout

            def execute(name):
                self.guard()
                if name == "search":
                    if not kb:
                        raise ValueError("请先选择知识库")
                    sim.close()
                    return library.command(root, "search", dict(kb=kb, mode=retrieval,
                                           query=query, limit=3))["hits"]
                library.close()
                sim.open(root)
                return read_cases(sim, name, kind)

            def planner():
                return plan(query, kb, deadline) if mode == "auto" else PRESETS[mode]

            result = graph_run(planner, execute, limit, deadline)
            for step in result["steps"]:
                if step["tool"] != "search":
                    step["label"] = MARK
                if step["tool"] == "cases":
                    self.visible = {(root, str(r["id"])): r for r in step["rows"]}
            return result
        finally:
            sim.close()
