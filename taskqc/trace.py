"""Agent trajectory provenance, pairing and anti-inflation auditor.

Pure core `audit_traces(traces, config)` operates on normalized trace dicts
`{"id": str, "events": [...]}` so JS and Python produce identical metrics.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any

AUTO_PROMPT_RE = re.compile(
    r"^\s*(please\s+)?(continue|proceed|go\s+on|keep\s+going)(\.|\s|$)|^\s*(请)?继续(吧|执行|推进)?[。.!！]?\s*$|you are running in an automated",
    re.IGNORECASE,
)
B64_RE = re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")
ERROR_RE = re.compile(r"\b(error|traceback|command not found|permission denied|failed|exception|exit code [1-9])\b", re.IGNORECASE)
GENERIC_PATH_RE = re.compile(r"(/app/|/workspace/|/home/user/|/tmp/test|example\.com|example\.org)")
PLACEHOLDER_SIG = {"", "...", "redacted", "placeholder", "signature", "n/a", "null", "none"}


def normalize_messages(messages: list[Any]) -> list[dict[str, Any]]:
    """Convert OpenAI chat-completions or Anthropic messages into canonical events."""
    events: list[dict[str, Any]] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role", "unknown"))
        content = m.get("content", "")
        blocks = content if isinstance(content, list) else []
        call_ids: list[str] = []
        call_names: list[str] = []
        result_ids: list[str] = []
        texts: list[str] = []
        thinking_count = 0
        sig_valid_count = 0

        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            for b in blocks:
                if not isinstance(b, dict):
                    continue
                t = b.get("type")
                if t == "tool_use":
                    cid = str(b.get("id", ""))
                    call_ids.append(cid)
                    call_names.append(str(b.get("name", "unknown")))
                    texts.append(json.dumps(b.get("input", {}), ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                elif t == "tool_result":
                    result_ids.append(str(b.get("tool_use_id", b.get("tool_call_id", ""))))
                    c = b.get("content", "")
                    if isinstance(c, str):
                        texts.append(c)
                    elif isinstance(c, list):
                        for cb in c:
                            if isinstance(cb, dict) and isinstance(cb.get("text"), str):
                                texts.append(cb["text"])
                elif t == "thinking":
                    thinking_count += 1
                    sig = str(b.get("signature", "") or "")
                    if sig.strip().lower() not in PLACEHOLDER_SIG and len(sig) >= 20:
                        sig_valid_count += 1
                    texts.append(str(b.get("thinking", "")))
                elif t == "redacted_thinking":
                    thinking_count += 1
                    if len(str(b.get("data", ""))) >= 20:
                        sig_valid_count += 1
                elif isinstance(b.get("text"), str):
                    texts.append(b["text"])

        # OpenAI style tool_calls array
        if isinstance(m.get("tool_calls"), list):
            for tc in m["tool_calls"]:
                if isinstance(tc, dict):
                    cid = str(tc.get("id", ""))
                    fn = tc.get("function", {}) if isinstance(tc.get("function"), dict) else {}
                    call_ids.append(cid)
                    call_names.append(str(fn.get("name", tc.get("name", "unknown"))))
                    args = fn.get("arguments", tc.get("arguments", ""))
                    texts.append(args if isinstance(args, str) else json.dumps(args, ensure_ascii=False, sort_keys=True, separators=(",", ":")))

        # tool role with tool_call_id
        if role == "tool":
            result_ids.append(str(m.get("tool_call_id", "")))
        if m.get("signature") and role == "assistant":
            thinking_count += 1
            sig = str(m["signature"])
            if sig.strip().lower() not in PLACEHOLDER_SIG and len(sig) >= 20:
                sig_valid_count += 1

        joined = "\n".join(x for x in texts if x)
        events.append({
            "role": role,
            "call_ids": call_ids,
            "call_names": call_names,
            "result_ids": result_ids,
            "text": joined,
            "thinking": thinking_count,
            "sig_ok": sig_valid_count,
        })
    return events


def parse_jsonl(text: str) -> list[dict[str, Any]]:
    traces = []
    for idx, line in enumerate(text.splitlines()):
        s = line.strip()
        if not s:
            continue
        obj = json.loads(s)
        if isinstance(obj, dict) and "messages" in obj:
            tid = str(obj.get("id", obj.get("trace_id", obj.get("task_id", f"trace-{idx+1}"))))
            traces.append({"id": tid, "events": normalize_messages(obj["messages"])})
        elif isinstance(obj, dict) and "events" in obj:
            traces.append({"id": str(obj.get("id", f"trace-{idx+1}")), "events": obj["events"]})
        else:
            raise ValueError(f"Line {idx+1}: expected a JSON object with 'messages' or 'events'")
    return traces


DEFAULT_CONFIG = {
    "turn_metric": "tool_rounds",  # or "user_turns"
    "min_turns": 10,
    "min_unique_tools": 5,
    "min_pairing_rate": 1.0,
    "max_machine_ratio": 0.25,
    "require_signatures_if_present": True,
    "clean_error_threshold": 15,  # flag suspiciously clean only when >= N tool calls have zero errors
    "dedup_jaccard": 0.85,
}


def _shingles(text: str, k: int = 5) -> set[str]:
    words = re.findall(r"[A-Za-z0-9_]+", text.lower())
    if len(words) < k:
        return set(words)
    return {" ".join(words[i:i+k]) for i in range(len(words) - k + 1)}


def audit_trace(trace: dict[str, Any], config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    events = trace["events"]
    tool_names: set[str] = set()
    total_calls = 0
    tool_rounds = 0
    tool_results = 0
    non_tool_user_msgs: list[str] = []
    auto_msgs = 0
    orphan_results = 0
    call_id_set: set[str] = set()
    res_id_set: set[str] = set()
    thinking = 0
    sig_ok = 0
    error_results = 0
    base64_chars = 0
    generic_hits = 0
    total_chars = 0
    all_text_parts: list[str] = []

    for ev in events:
        role = ev.get("role", "")
        t = ev.get("text", "") or ""
        total_chars += len(t)
        base64_chars += sum(len(m.group(0)) for m in B64_RE.finditer(t))
        if t.strip():
            all_text_parts.append(t)
            if GENERIC_PATH_RE.search(t):
                generic_hits += 1

        calls = ev.get("call_names") or []
        cids = ev.get("call_ids") or []
        rids = ev.get("result_ids") or []
        if role == "assistant" and calls:
            tool_rounds += 1
        for i, name in enumerate(calls):
            tool_names.add(name)
            total_calls += 1
            if i < len(cids) and cids[i]:
                call_id_set.add(cids[i])
        for rid in rids:
            tool_results += 1
            if rid and rid in res_id_set:
                orphan_results += 1
            if rid:
                res_id_set.add(rid)
            if ERROR_RE.search(t):
                error_results += 1
        if role == "user" and not rids and not calls:
            non_tool_user_msgs.append(t)
            if AUTO_PROMPT_RE.search(t):
                auto_msgs += 1
        elif role == "user" and rids and t.strip():
            # user messages that only carry tool_result text are tool outputs, not human turns
            pass
        thinking += int(ev.get("thinking", 0))
        sig_ok += int(ev.get("sig_ok", 0))

    # Pairing: non-empty IDs match 1:1 by ID; empty-ID calls/results pair positionally
    non_empty_res = {r for r in res_id_set if r}
    matched_ids = sum(1 for c in call_id_set if c in non_empty_res)
    empty_calls = 0
    empty_results = 0
    for ev in events:
        for cid in ev.get("call_ids") or []:
            if not cid:
                empty_calls += 1
        for rid in ev.get("result_ids") or []:
            if not rid:
                empty_results += 1
    pos_matched = min(empty_calls, empty_results)
    matched_total = min(total_calls, matched_ids + pos_matched)
    pairing_rate = (matched_total / total_calls) if total_calls else 1.0
    orphan = max(0, total_calls - matched_total)

    user_turns = len(non_tool_user_msgs)
    machine_ratio = (auto_msgs / user_turns) if user_turns else (1.0 if auto_msgs > 0 else 0.0)
    turn_metric = cfg["turn_metric"]
    turns_used = tool_rounds if turn_metric == "tool_rounds" else user_turns

    joined_text = "\n".join(all_text_parts)
    raw_tokens = math.ceil(total_chars / 4)
    clean_chars = max(0, total_chars - base64_chars)
    clean_tokens = math.ceil(clean_chars / 4)

    flags: list[dict[str, str]] = []
    if turns_used < cfg["min_turns"]:
        flags.append({"code": "TR001", "severity": "error", "msg": f"{turn_metric}={turns_used} < required {cfg['min_turns']}"})
    if len(tool_names) < cfg["min_unique_tools"]:
        flags.append({"code": "TR002", "severity": "error", "msg": f"unique tools={len(tool_names)} < required {cfg['min_unique_tools']}"})
    if pairing_rate < cfg["min_pairing_rate"] - 1e-9:
        flags.append({"code": "TR003", "severity": "error", "msg": f"tool call/result pairing={pairing_rate*100:.1f}% < required {cfg['min_pairing_rate']*100:.0f}% ({orphan} unmatched)"})
    if machine_ratio >= cfg["max_machine_ratio"] and auto_msgs > 0:
        flags.append({"code": "TR004", "severity": "error", "msg": f"auto-continue user turns {auto_msgs}/{user_turns} ({machine_ratio*100:.1f}%) >= {cfg['max_machine_ratio']*100:.0f}%"})
    if thinking > 0 and sig_ok < thinking:
        sev = "error" if cfg["require_signatures_if_present"] else "warning"
        flags.append({"code": "TR005", "severity": sev, "msg": f"{thinking - sig_ok}/{thinking} thinking blocks missing intact cryptographic signature (possible tampering/forwarding loss)"})
    elif thinking == 0:
        flags.append({"code": "TR006", "severity": "info", "msg": "no thinking/reasoning blocks present (non-reasoning model or stripped)"})
    if total_calls >= cfg["clean_error_threshold"] and error_results == 0:
        flags.append({"code": "TR007", "severity": "warning", "msg": f"0 tool errors across {total_calls} tool calls — suspiciously clean trajectory, verify raw capture"})
    if base64_chars >= 4000 and base64_chars > 0.15 * max(1, total_chars):
        flags.append({"code": "TR008", "severity": "warning", "msg": f"base64 blobs account for {base64_chars*100//max(1,total_chars)}% of payload chars — strip base64 before token-based billing"})

    return {
        "id": trace["id"],
        "events": len(events),
        "user_turns": user_turns,
        "tool_rounds": tool_rounds,
        "turns_used": turns_used,
        "unique_tools": len(tool_names),
        "total_calls": total_calls,
        "pairing_rate": round(pairing_rate, 4),
        "unmatched": orphan,
        "machine_ratio": round(machine_ratio, 4),
        "auto_msgs": auto_msgs,
        "thinking": thinking,
        "sig_ok": sig_ok,
        "error_results": error_results,
        "base64_chars": base64_chars,
        "raw_tokens_est": raw_tokens,
        "clean_tokens_est": clean_tokens,
        "generic_ratio": round(generic_hits / max(1, len(all_text_parts)), 3),
        "dup_of": None,
        "flags": flags,
        "passed": not any(f["severity"] == "error" for f in flags),
    }


def audit_traces(traces: list[dict[str, Any]], config: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    results = [audit_trace(t, cfg) for t in traces]
    shingle_sets = [_shingles("\n".join(ev.get("text", "") for ev in t["events"])) for t in traces]
    exact_hashes: dict[str, str] = {}
    for i, t in enumerate(traces):
        h = hashlib.sha256("\n".join(f"{ev.get('role')}:{ev.get('text')}" for ev in t["events"]).encode("utf-8")).hexdigest()
        if h in exact_hashes:
            results[i]["dup_of"] = exact_hashes[h]
            results[i]["flags"].append({"code": "TR009", "severity": "error", "msg": f"exact duplicate of earlier trace '{results[i]['dup_of']}' — do not double-bill"})
            results[i]["passed"] = False
        else:
            exact_hashes[h] = results[i]["id"]
    # fuzzy dedup on non-identical traces
    for i in range(len(traces)):
        if results[i]["dup_of"]:
            continue
        si = shingle_sets[i]
        for j in range(i):
            if results[j]["dup_of"]:
                continue
            sj = shingle_sets[j]
            uni = len(si | sj)
            sim = (len(si & sj) / uni) if uni else 0.0
            if sim >= cfg["dedup_jaccard"]:
                results[i]["dup_of"] = results[j]["id"]
                results[i]["flags"].append({"code": "TR009", "severity": "error", "msg": f"near-duplicate trajectory of '{results[j]['id']}' (shingle Jaccard >= {cfg['dedup_jaccard']}) — do not double-bill"})
                results[i]["passed"] = False
                break

    n = len(results)
    passed = sum(1 for r in results if r["passed"])
    dup_count = sum(1 for r in results if r["dup_of"])
    raw_sum = sum(r["raw_tokens_est"] for r in results)
    clean_sum = sum(0 if r["dup_of"] else r["clean_tokens_est"] for r in results)
    flag_counts: dict[str, int] = {}
    for r in results:
        for f in r["flags"]:
            flag_counts[f["code"]] = flag_counts.get(f["code"], 0) + 1

    return {
        "summary": {
            "total": n,
            "passed": passed,
            "pass_rate": round(100.0 * passed / n, 1) if n else 0.0,
            "duplicates": dup_count,
            "avg_user_turns": round(sum(r["user_turns"] for r in results) / n, 1) if n else 0,
            "avg_tool_rounds": round(sum(r["tool_rounds"] for r in results) / n, 1) if n else 0,
            "avg_unique_tools": round(sum(r["unique_tools"] for r in results) / n, 1) if n else 0,
            "signature_issues": sum(1 for r in results if any(f["code"] == "TR005" for f in r["flags"])),
            "auto_prompt_issues": sum(1 for r in results if any(f["code"] == "TR004" for f in r["flags"])),
            "base64_inflation_issues": sum(1 for r in results if any(f["code"] == "TR008" for f in r["flags"])),
            "raw_tokens_est": raw_sum,
            "clean_tokens_est": clean_sum,
            "saved_tokens_pct": round(100.0 * (1 - clean_sum / raw_sum), 1) if raw_sum else 0.0,
            "flag_counts": flag_counts,
        },
        "traces": results,
    }
