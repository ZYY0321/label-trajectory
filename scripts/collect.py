#!/usr/bin/env python3
"""从一次运行目录抽出 evidence.json。

只做四件机械的事：读运行和评分是否结束、原样抽出工具调用与最终答复和末尾截图路径、
数连续点击和「通过但没有任何工具动作」、写出结构化 JSON。

不判断一条命令算不算改了交付物，不判断答复算不算交代过，不给质量标签。
不打开图形应用，不执行轨迹里的命令。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


SCHEMA_VERSION = "trajectory-evidence.v1"
SKILL_VERSION = "v5-1204"

INTERRUPT = {
    "interrupted",
    "timeout",
    "agent_error",
    "supervisor_error",
    "transport_error",
    "running",
    "failed",
    "error",
    "cancelled",
    "canceled",
}

# 只按函数名计数。scroll、drag 不算点击，也不打断连续点击。
OBSERVE = {
    "getAXStateAndScreenshot",
    "getAXState",
    "getScreenshot",
    "captureScreenshot",
    "emitImage",
    "getState",
    "screenshot",
}
CLICKS = {
    "doubleClick",
    "rightClick",
    "pressKey",
    "typeText",
    "setValue",
    "keyPress",
    "paste",
    "type",
    "click",
}
GUI_ACT = CLICKS | {"scroll", "drag"}
CALL_NAMES = OBSERVE | GUI_ACT

USAGE = "用法: python3 collect.py <一次运行的目录> [--task-meta 题目元数据.json] [-o evidence.json]"


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return None


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def score_num(score):
    if score is None or score == "" or isinstance(score, bool):
        return None
    try:
        value = float(score)
    except (TypeError, ValueError):
        return None
    if value == int(value) and abs(value) < 10 ** 9:
        return int(value)
    return value


def iter_calls(code):
    """从界面代码里按标识符取出已知调用名。不做语义分类。"""
    text = code or ""
    size = len(text)
    index = 0
    while index < size:
        char = text[index]
        if not (char.isalpha() or char == "_"):
            index += 1
            continue
        end = index + 1
        while end < size and (text[end].isalnum() or text[end] == "_"):
            end += 1
        name = text[index:end]
        cursor = end
        while cursor < size and text[cursor] in " \t":
            cursor += 1
        if name in CALL_NAMES and cursor < size and text[cursor] == "(":
            yield name
        index = end


def app_of(task_id):
    low = (task_id or "").lower()
    mech_map = {
        "mech-photoshop": "Photoshop",
        "mech-figma": "Figma",
        "mech-feishu": "飞书",
        "mech-lark": "飞书",
        "mech-mail": "Mail",
        "mech-wps": "WPS",
        "mech-jianying": "剪映",
        "mech-meitu": "美图秀秀",
    }
    if low in mech_map:
        return mech_map[low]
    table = (
        ("photoshop", "Photoshop"),
        ("figma", "Figma"),
        ("feishu", "飞书"),
        ("lark", "飞书"),
        ("mail", "Mail"),
        ("jianying", "剪映"),
        ("meitu", "美图秀秀"),
        ("keynote", "Keynote"),
        ("numbers", "Numbers"),
        ("pages", "Pages"),
        ("wps", "WPS"),
        ("wb-", "WPS"),
        ("wb_", "WPS"),
        ("e12", "WPS"),
        ("e13", "WPS"),
        ("e33-", "WPS"),
        ("e33_", "WPS"),
        ("lo-", "LibreOffice"),
        ("lo_", "LibreOffice"),
        ("psn-", "Photoshop"),
        ("psn_", "Photoshop"),
        ("psf-", "Photoshop"),
        ("psf_", "Photoshop"),
        ("ps-", "Photoshop"),
        ("ps_", "Photoshop"),
        ("jb-", "剪映"),
        ("jb_", "剪映"),
        ("mt-", "美图秀秀"),
        ("mt_", "美图秀秀"),
    )
    for key, name in table:
        if low.startswith(key):
            return name
    if low.startswith("jc"):
        return "剪映"
    if low.startswith("mc"):
        return "美图秀秀"
    return "未定位"


def batch_of(attempt):
    grand = attempt.parent.parent
    if grand.name == "tasks":
        return grand.parent.name
    return grand.name


def run_dir_id(attempt):
    parts = attempt.resolve().parts
    if "raw" in parts:
        index = len(parts) - 1 - list(reversed(parts)).index("raw")
        rel = "/".join(parts[index + 1 :])
    else:
        rel = "/".join(parts[-4:])
    return rel[1:] if rel.startswith("/") else rel


def model_of(attempt):
    current = attempt
    for _ in range(4):
        current = current.parent
        path = current / "run.json"
        if not path.is_file():
            continue
        data = read_json(path)
        if not isinstance(data, dict):
            continue
        ident = data.get("identity") if isinstance(data.get("identity"), dict) else {}
        exe = ident.get("execution") if isinstance(ident.get("execution"), dict) else {}
        agent = exe.get("agent") if isinstance(exe.get("agent"), dict) else {}
        if agent.get("model"):
            return str(agent["model"])
        agent = data.get("agent") if isinstance(data.get("agent"), dict) else {}
        if agent.get("model"):
            return str(agent["model"])
    return "未记录"


def short_reason(score_data):
    details = score_data.get("details") if isinstance(score_data, dict) else None
    if not isinstance(details, dict):
        return ""
    reason = details.get("reason")
    if not isinstance(reason, str):
        return ""
    if len(reason) > 80 or "@" in reason or "/" in reason:
        return ""
    return reason


def load_grade(attempt, result, facts):
    score_path = attempt / "grading" / "score.json"
    if score_path.is_file():
        data = read_json(score_path) or {}
        if isinstance(data, dict):
            kind = data.get("grader_kind") if data.get("grader_kind") in ("program", "manual") else None
            return str(data.get("status") or ""), data.get("score"), "grading/score.json", short_reason(data), kind, "score.json" if kind else "absent"
    if isinstance(facts, dict) and ("score" in facts or "grade_status" in facts):
        kind = facts.get("grader_kind") if facts.get("grader_kind") in ("program", "manual") else None
        return str(facts.get("grade_status") or ""), facts.get("score"), "facts.json", "", kind, "facts.json" if kind else "absent"
    if isinstance(result, dict) and isinstance(result.get("grade"), dict):
        grade = result["grade"]
        kind = grade.get("grader_kind") if grade.get("grader_kind") in ("program", "manual") else None
        return str(grade.get("status") or ""), grade.get("score"), "result.json", "", kind, "result.json" if kind else "absent"
    return "", None, "", "", None, "absent"


def apply_task_meta(kind, source, task_meta, task_id):
    item = task_meta.get(task_id) if isinstance(task_meta, dict) else None
    if isinstance(item, dict) and item.get("grader_kind") in ("program", "manual"):
        return item["grader_kind"], "task_meta"
    return kind, source


def parse_events(path):
    steps = []
    replies = []
    reasoning = []
    turn_completed = False
    for line in path.open(encoding="utf-8", errors="replace"):
        if '"item.completed"' not in line and '"turn.completed"' not in line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        etype = event.get("type")
        if etype == "turn.completed":
            turn_completed = True
            continue
        if etype != "item.completed":
            continue
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        itype = item.get("type")
        if itype == "agent_message":
            text = item.get("text") or ""
            if isinstance(text, str) and text.strip():
                replies.append(text)
            continue
        if itype == "command_execution":
            command = item.get("command") or ""
            steps.append({
                "kind": "shell",
                "tool": "shell",
                "text": command if isinstance(command, str) else json.dumps(command, ensure_ascii=False),
                "nochange": False,
            })
            continue
        if itype == "mcp_tool_call":
            args = item.get("arguments") if isinstance(item.get("arguments"), dict) else {}
            code = args.get("code") if isinstance(args.get("code"), str) else ""
            if not code and args:
                code = json.dumps(args, ensure_ascii=False)
            steps.append({
                "kind": "gui",
                "tool": str(item.get("tool") or "gui"),
                "text": code,
                "nochange": "There has been no change" in line,
            })
            continue
        if itype == "file_change":
            # 原生 apply_patch 写文件。不进 shell，但它就是写入，必须留下，否则脚本题的写入找不到。
            changes = item.get("changes") if isinstance(item.get("changes"), list) else []
            parts = []
            for change in changes:
                if isinstance(change, dict):
                    parts.append("%s %s" % (change.get("kind") or change.get("type") or "change", change.get("path") or ""))
            text = "; ".join(parts) if parts else json.dumps(item, ensure_ascii=False)[:2000]
            steps.append({
                "kind": "file_change",
                "tool": "file_change",
                "text": text,
                "nochange": False,
            })
            continue
        if itype == "reasoning":
            # 推理原文单独存，挂在它之后的那一步上。猜评分、当时有没有察觉，常常只写在这里。
            text = item.get("text") or item.get("summary") or ""
            if not isinstance(text, str):
                text = json.dumps(text, ensure_ascii=False)
            if text.strip():
                reasoning.append({"before_step": len(steps) + 1, "text": text[:4000]})
            continue
        if isinstance(item.get("command"), str):
            steps.append({
                "kind": "shell",
                "tool": str(itype or "shell"),
                "text": item["command"],
                "nochange": False,
            })
    # 步号从 1 起，和 SKILL.md 里 blockers、step_roles 的步号一致。
    for index, step in enumerate(steps):
        step["step"] = index + 1
    return steps, replies, turn_completed, reasoning


def click_streaks(steps):
    streaks = []
    length = 0
    start = None
    end = None

    def flush():
        nonlocal length, start, end
        if length >= 3 and start is not None:
            streaks.append({"start_step": start, "end_step": end, "length": length})
        length = 0
        start = None
        end = None

    for step in steps:
        if step["kind"] != "gui":
            continue
        for name in iter_calls(step["text"]):
            if name in OBSERVE:
                flush()
            elif name in CLICKS:
                if length == 0:
                    start = step["step"]
                length += 1
                end = step["step"]
    flush()
    return streaks


def same_action_runs(steps):
    """连续两步界面动作的调用名完全相同，记一段。没有逐步截图哈希时，无障碍树未变的段数只在结果原文写了 no change 时累加。"""
    previous = None
    run = 0
    runs = 0
    unchanged = 0
    for step in steps:
        if step["kind"] != "gui":
            previous = None
            run = 0
            continue
        signature = tuple(name for name in iter_calls(step["text"]) if name in GUI_ACT)
        if not signature:
            previous = None
            run = 0
            continue
        if signature == previous:
            run += 1
            if run == 2:
                runs += 1
                if step.get("nochange"):
                    unchanged += 1
        else:
            run = 1
        previous = signature
    return runs, unchanged


def count_steps(steps, score, grade_status):
    gui_action = 0
    shell_steps = 0
    command_truncated = False
    hash_token = False
    for step in steps:
        text = step["text"] or ""
        if "抽取截断" in text:
            command_truncated = True
        lowered = text.lower()
        if "sha256" in lowered or "phash" in lowered or "image_hash" in lowered or "screenshot hash" in lowered:
            hash_token = True
        if step["kind"] == "shell" and text.strip():
            shell_steps += 1
        elif step["kind"] == "gui" and any(name in GUI_ACT for name in iter_calls(text)):
            gui_action += 1
    streaks = click_streaks(steps)
    longest = max([item["length"] for item in streaks], default=0)
    runs, unchanged = same_action_runs(steps)
    passed = grade_status == "graded" and score == 1
    return {
        "tool_steps": len(steps),
        "gui_steps": sum(1 for step in steps if step["kind"] == "gui"),
        "shell_steps": shell_steps,
        "gui_action_steps": gui_action,
        "file_change_steps": sum(1 for step in steps if step["kind"] == "file_change"),
        "max_clicks_without_observe": longest,
        "click_streaks": streaks,
        "pass_and_no_action": bool(passed and gui_action == 0 and shell_steps == 0 and not any(step["kind"] == "file_change" for step in steps)),
        "command_truncated": command_truncated,
        "hash_token_present": hash_token,
        "same_action_runs": runs,
        "same_action_runs_ax_unchanged": unchanged,
        "note": "计数只是线索。shell_steps 把任何命令都算进去，不区分只读、打开应用和真正写入。连续点击只按函数名，不判断中间有没有新信息。",
    }


def last_screenshot(attempt):
    found = []
    for rel in ("artifacts/screenshots", "screenshots"):
        folder = attempt / rel
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if path.is_file() and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                found.append(path)
    if not found:
        return None
    finals = [path for path in found if "final" in path.name.lower()]
    chosen = sorted(finals or found, key=lambda path: path.name)[-1]
    try:
        return chosen.resolve().relative_to(attempt.resolve()).as_posix()
    except ValueError:
        return chosen.name


def agent_status_of(attempt, result, facts, turn_completed):
    status = ""
    if isinstance(result, dict) and isinstance(result.get("agent"), dict):
        status = str(result["agent"].get("status") or "")
    if not status:
        path = attempt / "agent" / "status.json"
        data = read_json(path) if path.is_file() else None
        if isinstance(data, dict) and data.get("status"):
            status = str(data["status"])
    if not status and isinstance(facts, dict):
        status = str(facts.get("agent_status") or "")
    inferred = False
    if not status and turn_completed:
        status = "completed"
        inferred = True
    return status, inferred


def final_reply_of(attempt, result, replies):
    if replies:
        return replies[-1], "agent/events.jsonl"
    path = attempt / "agent" / "last-reply.txt"
    if path.is_file():
        return path.read_text(encoding="utf-8", errors="replace"), "agent/last-reply.txt"
    if isinstance(result, dict) and isinstance(result.get("agent"), dict):
        text = result["agent"].get("final_answer")
        if isinstance(text, str) and text.strip():
            return text, "result.json"
    return "", "none"


def trace_info(attempt, events_path, parsed):
    if parsed:
        return "events.jsonl", "agent/events.jsonl"
    if events_path.is_file():
        return "events.jsonl", "agent/events.jsonl"
    agent = attempt / "agent"
    traces = sorted(agent.glob("rollout-trace/*/trace.jsonl")) if agent.is_dir() else []
    if traces:
        try:
            rel = traces[0].resolve().relative_to(attempt.resolve()).as_posix()
        except ValueError:
            rel = traces[0].name
        return "rollout卷宗", rel
    return "无事件", ""


def collect(attempt, task_meta=None):
    attempt = attempt.resolve()
    events_path = attempt / "agent" / "events.jsonl"
    result_path = attempt / "result.json"
    facts_path = attempt / "facts.json"
    score_path = attempt / "grading" / "score.json"
    if not events_path.is_file() and not result_path.is_file() and not facts_path.is_file() and not score_path.is_file():
        return None
    result = read_json(result_path) if result_path.is_file() else None
    facts = read_json(facts_path) if facts_path.is_file() else None
    steps = []
    replies = []
    reasoning = []
    turn_completed = False
    if events_path.is_file() and events_path.stat().st_size > 0:
        steps, replies, turn_completed, reasoning = parse_events(events_path)
    published = [
        {"step": step["step"], "kind": step["kind"], "tool": step["tool"], "text": step["text"]}
        for step in steps
    ]
    status, inferred = agent_status_of(attempt, result, facts, turn_completed)
    grade_status, raw_score, grade_source, grade_reason, grader_kind, grader_source = load_grade(attempt, result, facts)
    task_id = attempt.parent.name
    grader_kind, grader_source = apply_task_meta(grader_kind, grader_source, task_meta, task_id)
    score = score_num(raw_score)
    reply, reply_source = final_reply_of(attempt, result, replies)
    trace_source, trace_path = trace_info(attempt, events_path, bool(events_path.is_file() and events_path.stat().st_size > 0))
    present = bool(reply.strip())
    ended = status == "completed"
    counts = count_steps(steps, score, grade_status)
    shot = last_screenshot(attempt)
    evidence = {
        "schema_version": SCHEMA_VERSION,
        "skill_name": "label-trajectory",
        "skill_version": SKILL_VERSION,
        "identity": {
            "app": app_of(task_id),
            "attempt": attempt.name,
            "batch": batch_of(attempt),
            "model": model_of(attempt),
            "run_dir": run_dir_id(attempt),
            "task_id": task_id,
        },
        "run": {
            "agent_status": status,
            "status_inferred": inferred,
            "ended_normally": bool(ended),
            "interrupted": status in INTERRUPT,
            "turn_completed": bool(turn_completed),
            "score": score,
            "grade_status": grade_status,
            "grade_source": grade_source,
            "grade_reason": grade_reason,
            "grader_kind": grader_kind,
            "grader_kind_source": grader_source,
            "trace_source": trace_source,
            "trace_path": trace_path,
            "final_reply_present": present,
            "final_reply_source": reply_source,
            "final_reply_truncated": bool(present and ("抽取截断" in reply or len(reply) >= 3000)),
            "tool_steps": len(published),
        },
        "final_reply": reply,
        "replies": [{"index": index, "text": text} for index, text in enumerate(replies)],
        "last_screenshot": shot,
        "steps": published,
        "reasoning": reasoning,
        "counts": counts,
    }
    errors = validate_evidence(evidence)
    if errors:
        raise RuntimeError("evidence 不合法: " + "; ".join(errors))
    return evidence


def validate_evidence(evidence):
    errors = []
    if evidence.get("schema_version") != SCHEMA_VERSION:
        errors.append("schema_version")
    identity = evidence.get("identity") if isinstance(evidence.get("identity"), dict) else {}
    run_dir = identity.get("run_dir") or ""
    if not identity.get("task_id") or not identity.get("attempt"):
        errors.append("identity")
    if run_dir.startswith("/") or run_dir.startswith("~"):
        errors.append("run_dir 必须是相对路径")
    run = evidence.get("run") if isinstance(evidence.get("run"), dict) else {}
    for key in ("agent_status", "ended_normally", "score", "grade_status", "trace_source", "final_reply_present"):
        if key not in run:
            errors.append("run.%s" % key)
    if run.get("score") is not None and not is_number(run.get("score")):
        errors.append("score")
    if not isinstance(evidence.get("steps"), list):
        errors.append("steps")
    counts = evidence.get("counts") if isinstance(evidence.get("counts"), dict) else {}
    for key in ("tool_steps", "max_clicks_without_observe", "pass_and_no_action", "shell_steps", "gui_action_steps"):
        if key not in counts:
            errors.append("counts.%s" % key)
    if "final_reply" not in evidence:
        errors.append("final_reply")
    return errors


def parse_args(argv):
    run_dir = None
    task_meta = None
    output = None
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in ("-h", "--help"):
            return None
        if item == "--task-meta" and index + 1 < len(argv):
            task_meta = argv[index + 1]
            index += 2
            continue
        if item == "-o" and index + 1 < len(argv):
            output = argv[index + 1]
            index += 2
            continue
        if item.startswith("-") or run_dir is not None:
            return None
        run_dir = item
        index += 1
    if run_dir is None:
        return None
    return run_dir, task_meta, output


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    parsed = parse_args(argv)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    run_text, meta_path, output = parsed
    run_dir = Path(run_text)
    if not run_dir.is_dir():
        print("不是目录: %s" % run_text, file=sys.stderr)
        return 2
    task_meta = None
    if meta_path:
        try:
            task_meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print("读不了题目元数据: %s" % exc, file=sys.stderr)
            return 2
        if not isinstance(task_meta, dict):
            print("题目元数据必须是 JSON 对象", file=sys.stderr)
            return 2
    try:
        evidence = collect(run_dir, task_meta)
    except OSError as exc:
        print("读运行目录失败: %s" % exc, file=sys.stderr)
        return 1
    if evidence is None:
        print("目录里没有 events.jsonl、result.json、facts.json 或 grading/score.json。", file=sys.stderr)
        return 2
    text = json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    if output:
        Path(output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    run = evidence["run"]
    print(
        "evidence ok task=%s score=%s status=%s steps=%s pass_and_no_action=%s streaks=%s"
        % (
            evidence["identity"]["task_id"],
            run["score"],
            run["grade_status"],
            run["tool_steps"],
            evidence["counts"]["pass_and_no_action"],
            len(evidence["counts"]["click_streaks"]),
        ),
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
