#!/usr/bin/env python3
"""label-trajectory 的 API 批量版。

对每条轨迹做四步：
  1. 用 scripts/collect.py 取证；
  2. 按 prompts/narrate.md 调一次模型，写出逐条分析；
  3. 按 prompts/label.md（附 reference/判据细则.md）再调一次模型，写出 labels.json；
     检查引用是否照抄原文，不是的话退回让模型改一次；
  4. 用 scripts/decide.py 得到收录决定。

接口是 OpenAI 兼容的 /v1/chat/completions。地址和密钥只从环境变量读：
  LLM_BASE_URL   例如 https://your-gateway.example.com
  LLM_API_KEY

用法：
  python3 api/run_api.py --runs <结果目录> --task-meta task_meta.json --out out/ --model 模型名[,模型名2]

--runs 可以是一个 attempt 目录，也可以是上层目录：会递归找含 agent/events.jsonl 的目录。
给两个模型时，各跑一遍，最后输出两者决定不一致的清单。
"""
from __future__ import annotations

import argparse
import base64
import concurrent.futures as cf
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import collect  # noqa: E402

STEP_CAP = 4000
TOTAL_CAP = 150000


def chat(model, messages, max_tokens=8000, timeout=900):
    base = os.environ["LLM_BASE_URL"].rstrip("/")
    key = os.environ["LLM_API_KEY"]
    body = {"model": model, "max_tokens": max_tokens, "messages": messages}
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                base + "/v1/chat/completions",
                data=json.dumps(body).encode("utf-8"),
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.load(resp)
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
            if choice.get("finish_reason") == "length":
                body["max_tokens"] = body["max_tokens"] * 2
                continue
            if text.strip():
                return text
            last = RuntimeError("空回复")
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(5 * (attempt + 1))
    raise RuntimeError("调用失败: %s" % last)


def find_attempts(path):
    path = Path(path)
    if (path / "agent" / "events.jsonl").is_file() or (path / "result.json").is_file():
        return [path]
    return sorted(p.parent.parent for p in path.rglob("agent/events.jsonl"))


def instruction_of(attempt):
    for name in ("task.json", "input/task.json"):
        p = attempt / name
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                return data.get("instruction") or data.get("prompt") or ""
            except (OSError, json.JSONDecodeError):
                pass
    return ""


def fmt_steps(evidence):
    """把步骤和推理按时间顺序排在一起。"""
    reasoning = {}
    for item in evidence.get("reasoning") or []:
        reasoning.setdefault(item.get("before_step"), []).append(item.get("text") or "")
    lines = []
    for step in evidence.get("steps") or []:
        for text in reasoning.get(step["step"], []):
            lines.append("[推理] " + text[:STEP_CAP])
        text = step.get("text") or ""
        if len(text) > STEP_CAP:
            text = text[:STEP_CAP] + "…[抽取截断 %d 字]" % (len(text) - STEP_CAP)
        lines.append("--- 第 %s 步 kind=%s tool=%s ---\n%s" % (step["step"], step["kind"], step.get("tool"), text))
    tail = len(evidence.get("steps") or []) + 1
    for text in reasoning.get(tail, []):
        lines.append("[推理] " + text[:STEP_CAP])
    body = "\n".join(lines)
    if len(body) > TOTAL_CAP:
        half = TOTAL_CAP // 2
        body = body[:half] + "\n…[中间省略 %d 字]…\n" % (len(body) - TOTAL_CAP) + body[-half:]
    return body


def user_message(evidence, instruction, attempt, extra=""):
    run = evidence.get("run") or {}
    head = (
        "## 题面\n%s\n\n## 运行状态\n运行状态：%s；最终答复是否存在：%s\n\n## 轨迹（步骤与推理，按时间顺序）\n%s\n\n## 最终答复\n%s\n"
        % (instruction or "（没有找到题面）", run.get("agent_status"), run.get("final_reply_present"), fmt_steps(evidence), evidence.get("final_reply") or "")
    )
    content = [{"type": "text", "text": head + extra}]
    shot = evidence.get("last_screenshot")
    if shot and (attempt / shot).is_file():
        data = base64.b64encode((attempt / shot).read_bytes()).decode()
        content.append({"type": "text", "text": "[末屏截图]"})
        content.append({"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}})
    return content


def extract_json(text):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return json.loads(text[text.find("{"): text.rfind("}") + 1])


def squash(text):
    return re.sub(r"\s+", "", text or "")


def bad_quotes(labels, evidence):
    source = squash(
        "".join(s.get("text") or "" for s in evidence.get("steps") or [])
        + (evidence.get("final_reply") or "")
        + "".join(r.get("text") or "" for r in evidence.get("replies") or [])
        + "".join(r.get("text") or "" for r in evidence.get("reasoning") or [])
    )
    bad = []
    for group in ("blockers", "behaviors"):
        for item in labels.get(group) or []:
            quote = (item.get("quote") or "").strip()
            if not quote or quote.startswith("[截图]"):
                continue
            quote = quote.replace("[推理]", "", 1).strip()
            if squash(quote) and squash(quote) not in source:
                bad.append(item.get("quote"))
    return bad


def label_one(attempt, model, args, narrate_prompt, label_prompt):
    task_meta = json.loads(Path(args.task_meta).read_text(encoding="utf-8")) if args.task_meta else None
    evidence = collect.collect(attempt, task_meta)
    key = "%s__%s" % (evidence["identity"]["batch"], evidence["identity"]["task_id"])
    out = Path(args.out) / model.replace("/", "_")
    for sub in ("evidence", "analysis", "labels", "records"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    ev_path = out / "evidence" / (key + ".json")
    ev_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=1), encoding="utf-8")
    instruction = instruction_of(attempt)

    analysis = chat(model, [
        {"role": "system", "content": narrate_prompt},
        {"role": "user", "content": user_message(evidence, instruction, attempt)},
    ])
    (out / "analysis" / (key + ".md")).write_text(analysis, encoding="utf-8")

    messages = [
        {"role": "system", "content": label_prompt},
        {"role": "user", "content": user_message(evidence, instruction, attempt, "\n## 逐条分析\n" + analysis)},
    ]
    lab_path = out / "labels" / (key + ".json")
    rec_path = out / "records" / (key + ".json")
    note = ""
    for round_no in range(3):
        text = chat(model, messages)
        try:
            labels = extract_json(text)
        except (json.JSONDecodeError, ValueError) as exc:
            messages += [{"role": "assistant", "content": text}, {"role": "user", "content": "JSON 解析失败：%s。只输出修正后的 JSON 对象。" % exc}]
            continue
        bad = bad_quotes(labels, evidence)
        if bad and round_no == 0:
            messages += [{"role": "assistant", "content": text}, {"role": "user", "content": "下面这些 quote 在原文里找不到，请改成照抄的原文片段，找不到就删掉这条引用。只输出修正后的 JSON 对象：\n" + "\n".join(bad)}]
            continue
        note = "引用仍有 %d 条不是原文" % len(bad) if bad else ""
        labels["judge_model"] = model
        labels["prompt_version"] = "prompts/label.md@api"
        lab_path.write_text(json.dumps(labels, ensure_ascii=False, indent=1), encoding="utf-8")
        cmd = [sys.executable, str(ROOT / "scripts" / "decide.py"), "--evidence", str(ev_path), "--labels", str(lab_path), "-o", str(rec_path)]
        if args.task_meta:
            cmd += ["--task-meta", args.task_meta]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0 and rec_path.is_file():
            record = json.loads(rec_path.read_text(encoding="utf-8"))
            return key, record["judgments"]["collect_decision"]["value"], note
        messages += [{"role": "assistant", "content": text}, {"role": "user", "content": "decide.py 报错：%s\n只输出修正后的 JSON 对象。" % proc.stderr[-800:]}]
    return key, "失败", note or "三次都没得到合法标签"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--task-meta", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True, help="一个或两个模型名，逗号分隔")
    ap.add_argument("--jobs", type=int, default=4)
    args = ap.parse_args()
    narrate_prompt = (ROOT / "prompts" / "narrate.md").read_text(encoding="utf-8")
    label_prompt = (ROOT / "prompts" / "label.md").read_text(encoding="utf-8") + "\n\n# 判据细则\n\n" + (ROOT / "reference" / "判据细则.md").read_text(encoding="utf-8")
    attempts = find_attempts(args.runs)
    print("共 %d 条轨迹" % len(attempts), file=sys.stderr)
    results = {}
    for model in [m.strip() for m in args.model.split(",") if m.strip()]:
        rows = {}
        with cf.ThreadPoolExecutor(args.jobs) as pool:
            futures = {pool.submit(label_one, a, model, args, narrate_prompt, label_prompt): a for a in attempts}
            for fut in cf.as_completed(futures):
                try:
                    key, decision, note = fut.result()
                except Exception as exc:  # noqa: BLE001
                    key, decision, note = str(futures[fut]), "失败", str(exc)[:200]
                rows[key] = {"decision": decision, "note": note}
                print(model, key, decision, note, file=sys.stderr)
        results[model] = rows
    summary = {"models": results}
    if len(results) == 2:
        a, b = list(results)
        keys = sorted(set(results[a]) | set(results[b]))
        diff = [
            {"key": k, a: results[a].get(k, {}).get("decision"), b: results[b].get(k, {}).get("decision")}
            for k in keys
            if results[a].get(k, {}).get("decision") != results[b].get(k, {}).get("decision")
        ]
        summary["agree"] = "%d/%d" % (len(keys) - len(diff), len(keys))
        summary["disagree"] = diff
    Path(args.out).mkdir(parents=True, exist_ok=True)
    (Path(args.out) / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print("summary: %s" % (Path(args.out) / "summary.json"), file=sys.stderr)


if __name__ == "__main__":
    main()
