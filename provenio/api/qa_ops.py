# ruff: noqa: E501
"""本地优先问答（V4）：FTS5 + 神经向量混合检索，C0/C1/C2 通道，逐句经 P2 crosscheck 核查。"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any

from provenio.api import ai_channels, embeddings, profile_ops, rag_crosscheck

STOP_PHRASES = {
    "资料", "里面", "什么", "怎么", "多少", "哪些", "是否", "请问", "如何", "哪一个", "有没有",
    "实验", "数据", "文件", "项目", "检测", "测到", "哪个", "是多", "是什", "么样", "有什", "的是",
    "是哪", "使用", "需要", "一下", "少个", "值是", "更高", "一个",
}
# bge-m3 纯语义阈值（依据见 docs/SEARCH.md）。跨语言（中文问英文）分数整体偏低，单独设阈
SEMANTIC_ONLY_THRESHOLD = 0.60
CROSS_LANGUAGE_THRESHOLD = 0.51
LEXICAL_MIN = 0.22


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _tokens(text: str) -> list[str]:
    low = text.lower()
    out: list[str] = list(re.findall(r"[a-z0-9_]{2,}", low))
    for run in re.findall(r"[\u4e00-\u9fff]+", low):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i : i + 2] for i in range(len(run) - 1))
    return out


def _query_tokens(question: str) -> list[str]:
    cleaned = re.sub(
        r"(是什么|是多少|有哪些|哪个|哪些|什么|多少|如何|怎么|是否|哪一份|哪份|哪一个|哪一|吗|呢|？|\?)",
        " ",
        question,
    )
    return [
        tok
        for tok in _tokens(cleaned)
        if tok not in STOP_PHRASES and not (tok.isdigit() and len(tok) < 3)
    ]


def _fts_hits(conn, question: str) -> dict[int, float]:
    q = question.strip()
    if len(q) < 3:
        return {}
    phrase = '"' + q.replace('"', '""') + '"'
    try:
        rows = conn.execute(
            "SELECT rowid, bm25(knowledge_fts) AS rank FROM knowledge_fts WHERE knowledge_fts MATCH ? ORDER BY rank LIMIT 200",
            (phrase,),
        ).fetchall()
    except Exception:
        return {}
    hits: dict[int, float] = {}
    total = max(1, len(rows))
    for idx, row in enumerate(rows):
        hits[int(row["rowid"])] = 1.0 - idx / total
    return hits


def _is_chinese(text: str) -> bool:
    return len(re.findall(r"[\u4e00-\u9fff]", text)) * 5 > len(text)


def _flat(body: str) -> str:
    """英文为主的正文（PDF 抽取）去掉版面换行；中文笔记保留按行分句。"""
    if _is_chinese(body):
        return body
    return " ".join(body.split())


def _sentences(body: str) -> list[str]:
    pattern = r"(?<=[。！？!?；;\n])|(?<=[a-z0-9\)\]]\.)(?=\s+[A-Z])"
    parts = [s.strip() for s in re.split(pattern, body) if s.strip()]
    return parts or ([body.strip()] if body.strip() else [])


def _windows(body: str, size: int = 360) -> list[str]:
    """相邻整句拼成 ≤size 的原文片段。"""
    spans: list[str] = []
    start = 0
    end = 0
    for sentence in _sentences(body):
        at = body.index(sentence, end)
        if at + len(sentence) - start > size and end > start:
            spans.append(body[start:end].strip())
            start = at
        end = at + len(sentence)
    spans.append(body[start:end].strip())
    return [span[:size] for span in spans if span]


def _best_evidence(body: str, q_set: set[str], q_vec: Any) -> str:
    import numpy as np

    if len(body) <= 360:
        return body.strip()
    spans = _windows(body)
    overlap = [len(q_set & set(_tokens(span))) for span in spans]
    if max(overlap) > 1:
        return spans[overlap.index(max(overlap))]
    # 跨语言提问几乎没有字面重叠：按向量相似度挑片段
    vectors = embeddings.encode_texts(spans)
    scores = [float(np.dot(np.frombuffer(v, dtype="<f4"), q_vec)) for v in vectors]
    return spans[scores.index(max(scores))]


def retrieve(conn, question: str, k: int = 5, kind: str = "") -> list[dict[str, Any]]:
    """混合检索：FTS5 trigram（子串）+ 神经向量（bge-m3）；返回带文件与位置的可核对片段。"""
    import numpy as np

    q = question.strip()
    if not q:
        return []
    q_terms = _query_tokens(q) or _tokens(q)
    q_set = set(q_terms)
    rows = conn.execute(
        "SELECT id, kind, title, body, tags, source_path, location, embedding, embedding_dim, embedding_model FROM knowledge_entries WHERE ? IN ('', kind)",
        (kind,),
    ).fetchall()
    if not rows:
        return []
    q_vec = embeddings.encode_query(q)
    fts = _fts_hits(conn, q)
    candidates: list[dict[str, Any]] = []
    for row in rows:
        semantic = 0.0
        if row["embedding"] and int(row["embedding_dim"] or 0) == embeddings.EMBEDDING_DIM and row["embedding_model"] == embeddings.EMBEDDING_MODEL:
            vec = np.frombuffer(row["embedding"], dtype="<f4")
            if vec.shape[0] == q_vec.shape[0]:
                semantic = float(np.dot(vec, q_vec))
        tokens = set(_tokens(f"{row['title']}\n{row['body']}\n{row['tags']}"))
        lexical = (len(q_set & tokens) / len(q_set)) if q_set else 0.0
        fts_bonus = fts.get(int(row["id"]), 0.0)
        cross = _is_chinese(q) and not _is_chinese(row["body"])
        threshold = CROSS_LANGUAGE_THRESHOLD if cross else SEMANTIC_ONLY_THRESHOLD
        if lexical < LEXICAL_MIN and fts_bonus <= 0 and semantic < threshold:
            continue
        score = 0.55 * max(0.0, semantic) + 0.30 * lexical + 0.15 * fts_bonus
        candidates.append(
            {
                "entry_id": int(row["id"]),
                "title": row["title"],
                "kind": row["kind"],
                "source_path": row["source_path"],
                "location": row["location"] or "正文",
                "body": _flat(row["body"]),
                "score": round(float(score), 4),
                "lexical": round(float(lexical), 4),
                "semantic": round(float(semantic), 4),
                "fts": round(float(fts_bonus), 4),
            }
        )
    candidates.sort(key=lambda item: (item["score"], item["lexical"], item["fts"]), reverse=True)
    top = candidates[: max(1, min(int(k), 20))]
    for item in top:
        item["snippet"] = _best_evidence(item["body"], q_set, q_vec)
    return top


def _citations(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": f"C{idx + 1}",
            "entry_id": h["entry_id"],
            "title": h["title"],
            "kind": h.get("kind", ""),
            "source_path": h["source_path"],
            "location": h["location"],
            "snippet": h["snippet"],
            "score": h["score"],
            "lexical": h.get("lexical", 0),
            "semantic": h.get("semantic", 0),
            "fts": h.get("fts", 0),
        }
        for idx, h in enumerate(hits)
    ]


def _extractive_answer(citations: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for c in citations:
        for sent in _sentences(c["snippet"])[:2]:
            clean = sent.strip().strip("「」")
            if clean:
                lines.append(f"「{clean}」[{c['id']}]")
    return "\n".join(lines)


def _run_crosscheck(question: str, answer: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    chunks = [{"id": f"C{idx + 1}", "text": h["body"]} for idx, h in enumerate(hits)]
    result = rag_crosscheck.verify_rag_answer(question, answer, chunks)
    return {
        "checker": "agent-crosscheck/rag_verify",
        "checker_version": result.get("schema", ""),
        "called": True,
        "passed": result.get("overall", {}).get("action") == "keep",
        "overall": result.get("overall"),
        "summary": result.get("summary"),
        "sentences": result.get("sentences"),
    }


def _channel_call(conn, requested: str, question: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    chunks = [{"id": f"C{idx + 1}", "text": h["body"]} for idx, h in enumerate(hits)]
    if requested == "local_llm":
        return ai_channels.call_c1(conn, question, chunks)
    if requested == "deployer_api":
        return ai_channels.call_c2(conn, question, chunks)
    raise ai_channels.ChannelUnavailable(f"未知通道：{requested}")


MODE_IDS = {"retrieve", "local_llm", "deployer_api"}


def ask(
    conn, question: str, *, mode: str = "retrieve", k: int = 5, values: dict | None = None
) -> dict[str, Any]:
    started = time.monotonic()
    question = question.strip()
    if not question:
        raise ValueError("问题不能为空")
    if mode == "external":
        raise ValueError("外部 Agent / 云端档涉及未发表数据，已永久关闭")
    if mode not in MODE_IDS:
        raise ValueError("mode 只能是 retrieve、local_llm 或 deployer_api")
    values = values or profile_ops.Profile().model_dump()
    if mode != "retrieve":
        profile_ops.require_channel(values, "c1" if mode == "local_llm" else "c2")
    hits = retrieve(conn, question, k=k)
    if mode != "retrieve":  # 受保护目录的内容不送任何模型
        hits = [h for h in hits if not profile_ops.is_protected(values, h["source_path"] or "/")]
    citations = _citations(hits)
    refused = len(hits) == 0
    requested_mode = mode
    fallback_from = ""
    fallback_reason = ""
    used_mode = mode if mode == "retrieve" else "retrieve"
    answer = ""
    crosscheck: dict[str, Any]
    generated = False

    if refused:
        answer = "资料里没有找到可核对的依据。"
        crosscheck = {
            "checker": "agent-crosscheck/rag_verify",
            "called": False,
            "passed": True,
            "overall": {"verdict": "refusal", "action": "none"},
            "summary": {"total": 0, "supported": 0, "unsupported": 0, "contradicted": 0},
            "note": "拒答，无生成陈述；不调用生成通道",
        }
    else:
        if mode != "retrieve":
            try:
                result = _channel_call(conn, mode, question, hits)
                generated_text = str(result.get("text") or "").strip()
                if not generated_text:
                    raise ai_channels.ChannelUnavailable("通道返回空回答")
                report = _run_crosscheck(question, generated_text, hits)
                if report["passed"]:
                    answer = generated_text
                    used_mode = mode
                    generated = True
                    crosscheck = report
                else:
                    fallback_from = mode
                    fallback_reason = f"生成回答未通过 agent-crosscheck 核查（action={report['overall'].get('action')}）"
                    answer = _extractive_answer(citations)
                    used_mode = "retrieve"
                    crosscheck = _run_crosscheck(question, answer, hits)
                    if not crosscheck["passed"]:
                        fallback_reason += "；抽取式答案核查未通过，改回最短引用"
                        answer = "「" + citations[0]["snippet"] + "」[C1]"
                        crosscheck = _run_crosscheck(question, answer, hits)
            except Exception as exc:
                if not isinstance(exc, (ai_channels.ChannelUnavailable, ValueError, RuntimeError)):
                    raise
                fallback_from = mode
                fallback_reason = str(exc)
                answer = _extractive_answer(citations)
                used_mode = "retrieve"
                crosscheck = _run_crosscheck(question, answer, hits)
        else:
            answer = _extractive_answer(citations)
            crosscheck = _run_crosscheck(question, answer, hits)
            if not crosscheck["passed"]:
                fallback_reason = f"抽取式答案未通过核查（action={crosscheck['overall'].get('action')}），退回单句引用"
                answer = "「" + citations[0]["snippet"] + "」[C1]"
                crosscheck = _run_crosscheck(question, answer, hits)

    if fallback_from:
        ai_channels.record_usage(
            conn,
            channel="c0",
            model="retrieve",
            duration_ms=int((time.monotonic() - started) * 1000),
            fallback=fallback_from,
            reason=fallback_reason,
        )
    duration_ms = int((time.monotonic() - started) * 1000)
    conn.execute(
        "INSERT INTO qa_logs (question, mode, answer, citations_json, refused, duration_ms, created_at, profile_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            question,
            used_mode,
            answer,
            json.dumps(citations, ensure_ascii=False),
            int(refused),
            duration_ms,
            _now(),
            profile_ops.snapshot_hash(values),
        ),
    )
    conn.commit()
    return {
        "question": question,
        "mode": used_mode,
        "requested_mode": requested_mode,
        "tier": {"retrieve": "C0", "local_llm": "C1", "deployer_api": "C2"}.get(used_mode, "C0"),
        "available": not bool(fallback_from),
        "reason": fallback_reason,
        "fallback_from": fallback_from,
        "fallback_reason": fallback_reason,
        "answer": answer,
        "citations": citations,
        "refused": refused,
        "generated": generated,
        "crosscheck": crosscheck,
        "duration_ms": duration_ms,
    }
