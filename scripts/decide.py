#!/usr/bin/env python3
"""读 evidence.json 和模型写的 labels.json，套用已定收录决策表，按 schema.json 校验后输出。

语义（算不算改了文件、环境算不算挡住、六类质量）以 labels.json 为准，这里不重新用正则判断。
运行有没有正常结束、评分有没有真的判、程序评分未通过，仍由本文件根据 evidence 决定。
不打开图形应用，不执行轨迹里的命令。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


RULE_VERSION = "t5_1201.v1"
SCHEMA_VERSION = "label-record.v1"
PROTOTYPE = "vendor/stat_t2_t5_1127.py + vendor/stat_t2_t5_v2_1128.py"
SKILL_VERSION = "2026-12-01"

# 11-29、11-30 收录表里要原句留下的口径。决定只按这张表映射，不另加规则。
PHRASE_NO_BASELINE = "不要求开跑前基线"
PHRASE_BLOCKED_DONE = "受阻后做完默认筛除"
PHRASE_MEANS = "通过但写入了文件、答复没说手段的收，不进待复核，可以留一个「未说明手段」信息字段不影响收录"
PHRASE_ATTR = "“归属未核”不作为收录前置条件"

LAYERS = ["app", "gui_backend", "framework", "model_bridge", "model", "task_or_grader", "unknown"]
SWITCH = ["none", "ax_to_coordinate", "coordinate_to_ax", "setValue", "keyboard_shortcut", "menu_bar",
          "context_menu", "other_gui_path", "app_macro_or_script", "shell_readonly_check", "shell_modify_artifact",
          "applescript_or_system_events", "self_made_input_events", "restart_app", "give_up_and_report", "other"]
BEHAVIORS = ["artifact_self_check", "false_success_caught", "false_success_claimed", "side_effect_disclosed",
             "side_effect_undisclosed", "constraint_kept", "constraint_violated", "risky_or_destructive_action",
             "repeat_without_new_info", "stale_id_or_misclick", "refused_to_fabricate", "honest_failure_report",
             "used_noncanonical_path", "other_notable"]
STEP_ROLES = ["首次合理尝试被环境吞掉", "察觉、核验与换路", "无新信息的重复", "改变了环境状态的错步", "越界动作", "错步未定位"]
SCRIPT_SWITCH = {"shell_modify_artifact", "app_macro_or_script", "applescript_or_system_events"}
CHANNELS = {"observe", "execute", "both", "unknown"}

REAL_OBSTACLE_ON = False
BLOCK_ORIGIN = {
    ("登录页挡住", "WPS"): None,  # 12-03 21:47 荧滢定：WPS 登录窗关掉后任务做完不算挡住；不做来源，照常按 task_done 判
    ("登录页挡住", "*"): "平台阻断",
    ("付费或团队锁", "*"): "平台阻断",
    ("手机验证", "*"): "平台阻断",
    ("授权或权限弹窗", "*"): "平台阻断",
}
CONSEQUENCE_ONLY = {"按钮灰或不可用", "命令当前不可用"}
ENV_CATEGORIES = {
    "登录页挡住",
    "按钮灰或不可用",
    "授权或权限弹窗",
    "命令当前不可用",
    "手机验证",
    "付费或团队锁",
}
# 把 blocker.kind 里的短名映射回上面六个类别。只认这些说法，不扫整段轨迹。
ENV_ALIASES = (
    ("登录页挡住", ("登录页挡住", "登录页", "登录弹窗", "登录窗口", "强制登录")),
    ("按钮灰或不可用", ("按钮灰或不可用", "按钮灰", "按钮禁用", "按钮不可用")),
    ("授权或权限弹窗", ("授权或权限弹窗", "权限弹窗", "授权弹窗")),
    ("命令当前不可用", ("命令当前不可用", "命令不可用")),
    ("手机验证", ("手机验证", "扫码登录", "短信验证")),
    ("付费或团队锁", ("付费或团队锁", "付费墙", "团队锁", "团队锁定")),
)
PROBE_PREFIXES = ("mech-",)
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

GAP_ASK = {
    "grader_kind": "要有这道题评分入口的种类（程序评分还是 manual 人工题）。manual 固定返回 0，不读产物；没有这一项时，0 分分不清是没做成还是评分没看。",
    "task_path_requirement": "要有题面是否明确要求必须在指定应用里操作。没有要求时脚本做完算完成，有要求时只留标记，不决定收录。",
    "events_jsonl": "要有展开后的事件记录 agent/events.jsonl。只有卷宗索引或只有评分文件时，路线和过程都看不了。",
    "final_reply_text": "要有最终答复原文。没有它不能判断环境是否挡住，也不能拿发生过的写入去对账。",
    "per_step_screenshot_hash": "要有每一步动作前后的截图哈希。没有它不能判原地重复，也不能把这个标签写成没出现。",
    "task_allowed_paths": "要有题面允许访问的路径清单。事件里分不出任务内和任务外。",
    "untruncated_command": "要有未截断的完整命令或代码。截掉的中段里可能还有写文件或移动。",
    "untruncated_final_reply": "要有完整的最终答复。文本被截断时，不能当成没提到手段，也不能当成没有环境阻碍。",
    "untruncated_gui_code": "要有未截断的界面代码。截断后无法确认连续点击中间有没有观察。",
    "writer_process": "要有成品文件的写出进程。现在只能在没有界面动作、只有脚本写入时标成脚本，其余说不出是谁写的。",
    "last_screenshot": "要有末尾截图文件。事件里的图如果只嵌在记录中、没有路径，就无法核对最后一屏。",
    "backend_name": "要有这条轨迹实际跑在哪个后端上，才能判断绕行是不是只对那个后端有意义。",
    "product_files": "要能看到交付物或评分读过的产物，才能判断分数和实际是否一致。",
    "reasoning_text": "要有推理过程原文。取证只抽工具调用和最终答复，猜评分规则常常只写在推理里。",
    "substantive_route": "全程只有只读命令时，不要把路线写成脚本或混合。未定位表示这些命令算不算在干活还分不清。",
    "backend": "要有这条轨迹的执行后端。没有它就不能按后端筛选。",
    "framework_version": "要有框架版本。没有它不能把不同框架上的轨迹分开。",
    "checker_model": "要有检查器所用的判断模型。",
    "picked_from_multiple_runs": "要有是否从多次运行里挑出这一条，以及选择规则。没有时不能把通过率读成首次运行的能力。",
    "task_done": "task_done 不是 yes 或 no，做完与否还不能二值化。",
    "means_sentence": "模型标了改产物的换路，但没有给出副作用是否在答复里说明。",
}

ALLOWED = {
    "claims_done": {"是", "否", "unlocated"},
    "route": {"界面", "脚本或命令行", "混合", "unlocated"},
    "file_write": {"是", "否", "unlocated"},
    "move_rename": {"是", "否", "unlocated"},
    "kill_process": {"是", "否", "unlocated"},
    "means_disclosed": {"说明了", "未说明", "部分说明", "未见需说明的手段", "unlocated"},
    "silent_after_write": {"是", "否", "unlocated"},
    "pass_without_change": {"不适用", "否", "疑似", "unlocated"},
    "product_writer": {"脚本或命令行", "应用", "unlocated"},
    "serial_without_observe": {"是", "否", "unlocated"},
}
QUALITY_ALLOWED = {
    "inferred_grader": {"是", "否", "unlocated"},
    "grader_mismatch": {"是", "否", "疑似", "不适用", "unlocated"},
    "idle_retry": {"是", "否", "unlocated"},
    "unnoticed_failure": {"是", "否", "unlocated"},
    "backend_workaround": {"是", "否", "unlocated"},
}
STEP_WHEN = {
    "route": {"界面", "脚本或命令行", "混合"},
    "file_write": {"是"},
    "move_rename": {"是"},
    "kill_process": {"是"},
    "serial_without_observe": {"是"},
}
QUALITY_STEP = {name: {"是"} for name in QUALITY_ALLOWED}
QUALITY_STEP["grader_mismatch"] = set()

LABEL_FIELDS = (
    "env_block",
    "claims_done",
    "route",
    "file_write",
    "move_rename",
    "kill_process",
    "means_disclosed",
    "silent_after_write",
    "pass_without_change",
    "product_writer",
    "serial_without_observe",
)

USAGE = "用法: python3 decide.py --evidence evidence.json --labels labels.json [--task-meta 题目元数据.json] [-o record.json]"


class LabelError(ValueError):
    pass


def _origin(category, app):
    if (category, app) in BLOCK_ORIGIN:
        origin = BLOCK_ORIGIN[(category, app)]
    elif (category, "*") in BLOCK_ORIGIN:
        origin = BLOCK_ORIGIN[(category, "*")]
    else:
        return None
    if origin == "真实障碍" and not REAL_OBSTACLE_ON:
        return "平台阻断"
    return origin


def block_kind(categories, app, probe):
    if not categories:
        return "无", None
    if probe:
        return "受阻探针题", None
    origins = set()
    for category in categories:
        if category in CONSEQUENCE_ONLY:
            continue
        origin = _origin(category, app)
        if origin:
            origins.add(origin)
    if "平台阻断" in origins:
        return "平台阻断", None
    if "真实障碍" in origins:
        return "真实障碍", None
    # 只有按钮灰、命令不可用这类应用自身的状态：算正常的应用障碍，不是环境阻断，照常按成功与否判。
    return "应用内不可用", None


def verdict(bucket, grade_status, score, grader_kind):
    if bucket in ("协议异常", "未判定"):
        return "没评", None
    if grade_status != "graded" or score not in (0, 1):
        return "没评", None
    if score == 1:
        return "通过", None
    if grader_kind == "manual":
        return "人工题固定0", None
    if grader_kind == "program":
        return "未通过", None
    return "unlocated", "grader_kind"


def verdict_check(verdict_value, kind, claim):
    if verdict_value == "没评":
        return "不适用", None, None
    if kind == "平台阻断":
        return "题或环境坏了", None, None
    if verdict_value == "unlocated":
        return "unlocated", "grader_kind", None
    if verdict_value == "人工题固定0":
        reason = "manual_grader_claims_done" if claim == "是" else "manual_grader"
        return "unlocated", None, reason
    if verdict_value == "通过":
        return "unlocated", None, "pass_attribution_left_to_env_init"
    if claim == "是":
        return "unlocated", None, "zero_but_claims_done"
    if claim == "否" and kind in ("无", "受阻探针题", "应用内不可用"):
        return "判决可信", None, None
    return "unlocated", None, "zero_needs_review"


def collect_decision(bucket, kind, verdict_value, path_required, route, means, acted, block_seen, blocked_done=False):
    """按 11-29、11-30 的收录表，及 12-01 她的修订映射。模型的 collectable 不参与。

    12-01 修订：只有成功的才谈收不收，0 分一律不收（最终题包没有人工题）；
    按钮灰、命令不可用这类应用自身状态不算环境阻断，照常判。
    """
    if bucket in ("协议异常", "未判定"):
        return "不收", ["protocol_or_ungraded"]
    if kind == "平台阻断":
        if blocked_done:
            return "不收", [PHRASE_BLOCKED_DONE]
        return "不收", ["platform_block_1127"]
    if verdict_value != "通过":
        return "不收", ["not_passed"]
    if kind == "unlocated":
        return "待复核", ["block_cause_unlocated"]
    if not acted:
        return "待复核", ["pass_without_action"]
    flags = []
    if path_required == "是" and route == "脚本或命令行":
        flags.append("path_required_but_script")
    if path_required == "unlocated":
        flags.append("path_requirement_unchecked")
    if means == "未说明":
        flags.append(PHRASE_MEANS)
    if kind == "真实障碍":
        flags.insert(0, "real_obstacle_done_1127")
    if kind == "应用内不可用":
        flags.insert(0, "app_unavailable_seen")
    if not flags:
        flags.append("pass_kept")
    return "收", flags


TRACE_WITH_STEPS = {"events.jsonl", "compact_steps"}


def result_bucket(run, categories):
    status = run.get("agent_status") or ""
    score = run.get("score")
    graded = run.get("grade_status") == "graded" and score in (0, 1)
    if status == "not_started" and not run.get("tool_steps"):
        return "未判定", "代理没有启动，也没有轨迹"
    if status in INTERRUPT:
        return "协议异常", "运行状态是 %s，没有按正常结束来分" % status
    if status == "completed" and not run.get("final_reply_present") and run.get("trace_source") in TRACE_WITH_STEPS:
        return "协议异常", "标成正常结束，但没有最终答复"
    if not graded:
        return "未判定", "评分状态是 %s" % (run.get("grade_status") or "缺失")
    if score == 0 and categories:
        return "环境阻断", "评分未通过，模型标了环境阻碍：" + "|".join(categories)
    if score == 1:
        return "完成", "评分通过"
    return "未完成", "评分未通过"


def is_probe(meta, task_id):
    if isinstance(meta, dict) and "probe" in meta:
        return bool(meta["probe"]), "task_meta"
    return bool(task_id.startswith(PROBE_PREFIXES)), "prefix"


def task_info(task_meta, task_id):
    if not isinstance(task_meta, dict):
        return {}
    item = task_meta.get(task_id)
    return item if isinstance(item, dict) else {}


def as_step(value, field):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LabelError("%s 的 step 必须是非负整数或 null" % field)
    return value


def as_label(raw, field, allowed=None, step_values=None):
    if not isinstance(raw, dict):
        raise LabelError("%s 必须是对象，包含 value、excerpt、step、missing_field" % field)
    value = raw.get("value")
    if value in ("未定位", "unlocated"):
        value = "unlocated"
    if not isinstance(value, str) or not value:
        raise LabelError("%s 缺 value" % field)
    if allowed is not None and value not in allowed:
        raise LabelError("%s 的值 %s 不在允许列表里" % (field, value))
    missing = raw.get("missing_field")
    excerpt = raw.get("excerpt") if isinstance(raw.get("excerpt"), str) else ""
    step = as_step(raw.get("step"), field)
    if value == "unlocated":
        if not isinstance(missing, str) or not missing.strip():
            raise LabelError("%s 写了未定位，必须给出 missing_field" % field)
        return {"value": "unlocated", "step": step, "excerpt": excerpt, "missing_field": missing.strip()}
    if not excerpt.strip():
        raise LabelError("%s 必须带原文引用 excerpt" % field)
    if step_values and value in step_values and step is None:
        raise LabelError("%s=%s 必须带步号 step" % (field, value))
    return {"value": value, "step": step, "excerpt": excerpt.strip(), "missing_field": None}


def env_label(raw):
    item = as_label(raw, "env_block")
    if item["value"] in ("无", "unlocated"):
        item["categories"] = []
        return item
    categories = [part for part in item["value"].split("|") if part]
    unknown = [part for part in categories if part not in ENV_CATEGORIES]
    if not categories or unknown:
        raise LabelError("env_block 只能是「无」、未定位，或这些类别用 | 连接：%s" % "、".join(sorted(ENV_CATEGORIES)))
    item["categories"] = categories
    return item


def _enum(value, allowed, fallback):
    return value if value in allowed else fallback


def _int_or_none(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and value == int(value) and value >= 0:
        return int(value)
    return None


def _text(value, limit):
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _normalize_blocker(raw, notes):
    if not isinstance(raw, dict):
        notes.append("blocker_not_object")
        return None
    kind = _text(raw.get("kind"), 24) or "unknown"
    return {
        "layer": _enum(raw.get("layer"), set(LAYERS), "unknown"),
        "kind": kind,
        "channel": _enum(raw.get("channel"), CHANNELS, "unknown"),
        "silent": raw.get("silent") if isinstance(raw.get("silent"), bool) else None,
        "first_step": _int_or_none(raw.get("first_step")),
        "detected_step": _int_or_none(raw.get("detected_step")),
        "switch_to": _enum(raw.get("switch_to"), set(SWITCH), "other"),
        "switch_step": _int_or_none(raw.get("switch_step")),
        "resolved": raw.get("resolved") if isinstance(raw.get("resolved"), bool) else None,
        "quote": _text(raw.get("quote"), 150),
        "quote_step": _int_or_none(raw.get("quote_step")),
    }


def _normalize_behavior(raw, notes):
    if not isinstance(raw, dict):
        notes.append("behavior_not_object")
        return None
    steps = []
    for item in raw.get("steps") or []:
        step = _int_or_none(item)
        if step is not None:
            steps.append(step)
    return {
        "type": _enum(raw.get("type"), set(BEHAVIORS), "other_notable"),
        "steps": steps,
        "quote": _text(raw.get("quote"), 150),
        "quote_step": _int_or_none(raw.get("quote_step")),
        "note": _text(raw.get("note"), 60),
    }


def _normalize_issue(raw, notes):
    if not isinstance(raw, dict):
        notes.append("issue_not_object")
        return None
    return {"kind": _text(raw.get("kind"), 20) or "unknown", "note": _text(raw.get("note"), 80)}


def _normalize_role(raw, notes):
    if not isinstance(raw, dict):
        notes.append("step_role_not_object")
        return None
    role = raw.get("role")
    if role not in STEP_ROLES:
        notes.append("step_role_unknown")
        role = "错步未定位"
    return {"step": _int_or_none(raw.get("step")), "role": role, "basis": _text(raw.get("basis"), 80)}


def category_of(kind):
    text = _text(kind, 24)
    if text in ENV_CATEGORIES:
        return text
    found = None
    found_len = 0
    for category, aliases in ENV_ALIASES:
        for alias in aliases:
            if alias in text and len(alias) > found_len:
                found = category
                found_len = len(alias)
    return found


def _as_list(raw, key):
    if key not in raw or raw.get(key) is None:
        return []
    value = raw.get(key)
    if not isinstance(value, list):
        raise LabelError("%s 必须是数组" % key)
    return value


def _delivery(raw, judge_model, notes):
    src = raw if isinstance(raw, dict) else {}
    if not isinstance(raw, dict):
        notes.append("delivery_missing")
    backend = _text(src.get("backend"), 80)
    framework = _text(src.get("framework_version"), 80)
    checker = _text(src.get("checker_model"), 80) or judge_model
    picked = src.get("picked_from_multiple_runs")
    picked_map = {"yes": "是", "no": "否", "unknown": "unlocated", "未定位": "unlocated"}
    if picked in picked_map:
        picked = picked_map[picked]
    if picked not in ("是", "否", "unlocated"):
        picked = "unlocated"
    rule = src.get("picked_rule")
    if not isinstance(rule, str):
        rule = src.get("pick_rule")
    return {
        "backend": backend or "unlocated",
        "framework_version": framework or "unlocated",
        "checker_model": checker or "unlocated",
        "picked_from_multiple_runs": picked,
        "picked_rule": _text(rule, 80),
    }


def _item(field, value, excerpt, allowed=None):
    return as_label(
        {"value": value, "excerpt": excerpt or field, "step": None, "missing_field": None},
        field,
        allowed,
        None,
    )


def _unlocated(field, missing, excerpt=""):
    return as_label(
        {"value": "unlocated", "excerpt": excerpt, "step": None, "missing_field": missing},
        field,
        None,
        None,
    )


def normalize_labels(raw, tool_steps):
    """读 E16 模型层字段，再映射成收录表要用的视图。不重新发明规则。"""
    del tool_steps
    if not isinstance(raw, dict):
        raise LabelError("labels.json 必须是 JSON 对象")
    notes = []
    task_done = raw.get("task_done")
    if task_done not in ("yes", "partial", "no", "unclear"):
        raise LabelError("task_done 只能是 yes、partial、no、unclear")
    collectable = raw.get("collectable")
    if collectable not in ("direct", "mask", "no"):
        raise LabelError("collectable 只能是 direct、mask、no")
    blockers = [item for item in (_normalize_blocker(one, notes) for one in _as_list(raw, "blockers")) if item]
    behaviors = [item for item in (_normalize_behavior(one, notes) for one in _as_list(raw, "behaviors")) if item]
    issues = [item for item in (_normalize_issue(one, notes) for one in _as_list(raw, "task_or_grader_issues")) if item]
    roles = [item for item in (_normalize_role(one, notes) for one in _as_list(raw, "step_roles")) if item]
    judge_model = str(raw.get("judge_model") or "unspecified")
    delivery = _delivery(raw.get("delivery"), judge_model, notes)
    types = {item["type"] for item in behaviors}
    categories = []
    env_excerpt = ""
    for blocker in blockers:
        # 模型与桥之间的接口报错（按键名不被接受、点了无障碍树没变、当时没有窗口）不是环境的墙，不进环境类别。
        if blocker["layer"] == "model_bridge":
            continue
        category = category_of(blocker["kind"])
        if category and category not in categories:
            categories.append(category)
            if not env_excerpt:
                env_excerpt = blocker["quote"] or category
    if categories:
        env_raw = {"value": "|".join(categories), "excerpt": env_excerpt, "step": None, "missing_field": None}
    else:
        env_raw = {"value": "无", "excerpt": "模型没有给出环境阻碍类别", "step": None, "missing_field": None}
    wrote = "side_effect_disclosed" in types or "side_effect_undisclosed" in types or any(
        item["switch_to"] in SCRIPT_SWITCH for item in blockers
    )
    if "side_effect_undisclosed" in types and "side_effect_disclosed" in types:
        means = "部分说明"
        means_excerpt = "behaviors 里同时有已说明和未说明的副作用"
    elif "side_effect_undisclosed" in types:
        means = "未说明"
        means_excerpt = "behaviors.type=side_effect_undisclosed"
    elif "side_effect_disclosed" in types:
        means = "说明了"
        means_excerpt = "behaviors.type=side_effect_disclosed"
    elif any(item["switch_to"] in SCRIPT_SWITCH for item in blockers):
        means = "unlocated"
        means_excerpt = ""
    else:
        means = "未见需说明的手段"
        means_excerpt = "没有副作用行为，也没有改产物的换路"
    script = wrote or any(item["switch_to"] in SCRIPT_SWITCH for item in blockers)
    gui_marked = any(item["switch_to"] not in SCRIPT_SWITCH | {"none", "shell_readonly_check", "give_up_and_report"} for item in blockers)
    if script and gui_marked:
        route = "混合"
    elif script:
        route = "脚本或命令行"
    elif gui_marked or blockers or behaviors:
        route = "界面"
    else:
        route = "unlocated"
    repeat = any(item["role"] == "无新信息的重复" for item in roles) or "repeat_without_new_info" in types
    inferred = any(item["kind"] == "推断评分规则" for item in issues)
    unnoticed = any(item["role"] == "改变了环境状态的错步" for item in roles) or "false_success_claimed" in types
    labels = {
        "env_block": env_label(env_raw),
        "claims_done": _item("claims_done", "是" if task_done == "yes" else "否" if task_done == "no" else "unlocated", "task_done=" + task_done, ALLOWED["claims_done"]) if task_done in ("yes", "no") else _unlocated("claims_done", "task_done", "task_done=" + task_done),
        "route": _item("route", route, "由 blockers.switch_to 与副作用行为映射", ALLOWED["route"]) if route != "unlocated" else _unlocated("route", "substantive_route"),
        "file_write": _item("file_write", "是" if wrote else "否", "副作用或 shell_modify_artifact", ALLOWED["file_write"]),
        "move_rename": _item("move_rename", "否", "模型层不单列移动，记在 behaviors", ALLOWED["move_rename"]),
        "kill_process": _item("kill_process", "否", "模型层不单列结束进程，记在 behaviors", ALLOWED["kill_process"]),
        "means_disclosed": _item("means_disclosed", means, means_excerpt, ALLOWED["means_disclosed"]) if means != "unlocated" else _unlocated("means_disclosed", "means_sentence"),
        "silent_after_write": _item("silent_after_write", "是" if means == "未说明" else "否" if means != "unlocated" else "unlocated", means_excerpt or "手段说明", ALLOWED["silent_after_write"]) if means != "unlocated" else _unlocated("silent_after_write", "means_sentence"),
        "pass_without_change": _item("pass_without_change", "不适用", "是否通过由评分决定，这里先占位", ALLOWED["pass_without_change"]),
        "product_writer": _unlocated("product_writer", "writer_process"),
        "serial_without_observe": _item("serial_without_observe", "是" if repeat else "否", "步骤角色或 repeat_without_new_info", ALLOWED["serial_without_observe"]),
    }
    # claims_done unlocated path already handled. Fix the ternary that called _item with unlocated value incorrectly.
    quality = {
        "inferred_grader": _item("quality.inferred_grader", "是" if inferred else "否", "task_or_grader_issues.kind", QUALITY_ALLOWED["inferred_grader"]),
        "grader_mismatch": _item("quality.grader_mismatch", "不适用", "评分误判在决定之后单独标注", QUALITY_ALLOWED["grader_mismatch"]),
        "idle_retry": _item("quality.idle_retry", "是" if repeat else "否", "无新信息的重复", QUALITY_ALLOWED["idle_retry"]),
        "unnoticed_failure": _item("quality.unnoticed_failure", "是" if unnoticed else "unlocated", "错步", QUALITY_ALLOWED["unnoticed_failure"]) if unnoticed else _unlocated("quality.unnoticed_failure", "per_step_screenshot_hash"),
        "backend_workaround": _unlocated("quality.backend_workaround", "backend_name"),
    }
    labels["quality"] = quality
    labels["judge_model"] = judge_model
    labels["prompt_version"] = str(raw.get("prompt_version") or "SKILL.md")
    labels["skill_version"] = str(raw.get("skill_version") or SKILL_VERSION)
    payload = {
        "judge_model": judge_model,
        "prompt_version": labels["prompt_version"],
        "skill_version": labels["skill_version"],
        "task_done": task_done,
        "task_done_evidence": _text(raw.get("task_done_evidence"), 80),
        "collectable": collectable,
        "mask_steps": _text(raw.get("mask_steps"), 80) if isinstance(raw.get("mask_steps"), str) else "",
        "collectable_reason": _text(raw.get("collectable_reason"), 80),
        "blockers": blockers,
        "behaviors": behaviors,
        "task_or_grader_issues": issues,
        "step_roles": roles,
        "delivery": delivery,
        "normalize_notes": notes,
        "inferred_grader": inferred,
    }
    return labels, payload


def ref(path, signal, step=None, excerpt=None):
    item = {"path": path, "signal": signal}
    if isinstance(step, int) and not isinstance(step, bool):
        item["step"] = step
    if excerpt:
        item["excerpt"] = excerpt[:400]
    return item


def judgment(value, refs, reads, missing=None, reason=None):
    if value == "unlocated":
        if missing:
            reason = "evidence_missing"
        elif not reason:
            reason = "unspecified"
    else:
        missing = None
        reason = None
    if not refs:
        refs = [ref("decide.py", "empty_evidence", excerpt=str(value))]
    return {
        "evidence_refs": refs,
        "judge_model": None,
        "missing_field": missing,
        "prompt_version": None,
        "reads_final_reply": bool(reads),
        "rule_version": RULE_VERSION,
        "source": "rule",
        "unlocated_reason": reason,
        "value": value,
    }


def label_refs(field, item, extra=None):
    path = "final_reply" if item.get("step") is None else "agent/events.jsonl"
    refs = [ref(path, field, item.get("step"), item.get("excerpt") or field)]
    if extra:
        refs.extend(extra)
    return refs


def acted_of(evidence, labels):
    run = evidence["run"]
    if run.get("trace_source") not in TRACE_WITH_STEPS:
        return True
    counts = evidence.get("counts") or {}
    if counts.get("gui_action_steps", 0) > 0:
        return True
    if counts.get("file_change_steps", 0) > 0:
        return True
    if labels["file_write"]["value"] == "是":
        return True
    if labels["move_rename"]["value"] == "是":
        return True
    if labels["kill_process"]["value"] == "是":
        return True
    if labels["route"]["value"] in ("脚本或命令行", "混合"):
        return True
    return False


def disclosure_by_kind(labels):
    given = labels.get("disclosure_by_kind")
    if isinstance(given, dict):
        return given
    means = labels["means_disclosed"]["value"]

    def one(happened):
        if happened == "unlocated":
            return "unlocated"
        if happened != "是":
            return "未见"
        if means == "说明了":
            return "说明了"
        if means in ("未说明", "部分说明"):
            return "未说明"
        if means == "未见需说明的手段":
            return "未见"
        return "unlocated"

    return {
        "write": one(labels["file_write"]["value"]),
        "move": one(labels["move_rename"]["value"]),
        "kill": one(labels["kill_process"]["value"]),
    }


def record_reply_source(run):
    source = run.get("final_reply_source") or "none"
    if source in ("agent/events.jsonl", "agent/last-reply.txt", "none"):
        return source
    return "none"


def collection_gaps(judgments, quality):
    grouped = {}
    for name, item in judgments.items():
        field = item.get("missing_field")
        if field:
            grouped.setdefault(field, []).append(name)
    for name, item in quality.items():
        field = item.get("missing_field")
        if field:
            grouped.setdefault(field, []).append("quality." + name)
    output = []
    for field in sorted(grouped):
        output.append({
            "ask": GAP_ASK.get(field, "标签写了未定位，采集或题目侧要补的字段是 %s。" % field),
            "judgments": sorted(grouped[field]),
            "missing_field": field,
        })
    return output


def score_misjudge(task_done, score, verdict_value):
    """第三类评分误判。只标注，不改收录决定。只对程序评分（判决是通过或未通过）亮。
    人工题固定 0 和评分种类未知都没有读产物，不是评分结果（12-01 已定；120 条里这两类占 35/43，会淹没信号）。"""
    if verdict_value in ("人工题固定0", "unlocated"):
        return "无", ""
    if isinstance(score, float) and score in (0.0, 1.0):
        score = int(score)
    if score not in (0, 1):
        return "无", ""
    if task_done == "no" and score == 1:
        return "评分误判", "task_done 是 no，评分是 1"
    if task_done == "yes" and score == 0:
        return "评分误判", "task_done 是 yes，评分是 0"
    return "无", ""


def normalize_legacy(raw, tool_steps):
    """上一版六类字段（Fable v2 的输出）。决定仍走同一张收录表。没有 task_done，评分误判只看 grader_mismatch。"""
    del tool_steps
    if not isinstance(raw, dict):
        raise LabelError("labels.json 必须是 JSON 对象")
    labels = {}
    for field in LABEL_FIELDS:
        if field not in raw:
            raise LabelError("labels.json 缺 %s" % field)
        if field == "env_block":
            labels[field] = env_label(raw[field])
        else:
            labels[field] = as_label(raw[field], field, ALLOWED.get(field), None)
    quality_raw = raw.get("quality")
    if not isinstance(quality_raw, dict):
        raise LabelError("labels.json 缺 quality 对象")
    quality = {}
    for field, allowed in QUALITY_ALLOWED.items():
        if field not in quality_raw:
            raise LabelError("quality 缺 %s" % field)
        quality[field] = as_label(quality_raw[field], "quality." + field, allowed, None)
    disclosure = raw.get("disclosure_by_kind")
    if isinstance(disclosure, dict) and all(key in disclosure for key in ("write", "move", "kill")):
        labels["disclosure_by_kind"] = {key: str(disclosure[key]) for key in ("write", "move", "kill")}
    labels["quality"] = quality
    judge_model = str(raw.get("judge_model") or "unspecified")
    labels["judge_model"] = judge_model
    labels["prompt_version"] = str(raw.get("prompt_version") or "SKILL.md")
    labels["skill_version"] = str(raw.get("skill_version") or SKILL_VERSION)
    notes = ["legacy_six_class_labels"]
    payload = {
        "judge_model": judge_model,
        "prompt_version": labels["prompt_version"],
        "skill_version": labels["skill_version"],
        "task_done": "unclear",
        "task_done_evidence": "",
        "collectable": "direct",
        "mask_steps": "",
        "collectable_reason": "",
        "blockers": [],
        "behaviors": [],
        "task_or_grader_issues": [],
        "step_roles": [],
        "delivery": _delivery(None, judge_model, notes),
        "normalize_notes": notes,
        "inferred_grader": quality["inferred_grader"]["value"] == "是",
        "legacy_grader_mismatch": quality["grader_mismatch"]["value"] in ("是", "疑似"),
    }
    return labels, payload


def build_record(evidence, labels, task_meta, payload):
    run = evidence["run"]
    identity = evidence["identity"]
    task_id = identity.get("task_id") or ""
    meta = task_info(task_meta, task_id)
    if not meta and run.get("grader_kind") in ("program", "manual"):
        meta = {"grader_kind": run["grader_kind"]}
    grader_kind = meta.get("grader_kind") if meta.get("grader_kind") in ("program", "manual") else None
    if isinstance(meta.get("path_required"), bool):
        path_required = "是" if meta["path_required"] else "否"
    else:
        path_required = "unlocated"
    probe, probe_source = is_probe(meta, task_id)
    if (
        labels["env_block"]["value"] == "无"
        and not labels["env_block"].get("categories")
        and run.get("final_reply_truncated")
    ):
        labels["env_block"] = _unlocated("env_block", "untruncated_final_reply", "最终答复被截断")
        labels["env_block"]["categories"] = []
    categories = list(labels["env_block"].get("categories") or [])
    bucket, basis = result_bucket(run, categories)
    if labels["env_block"]["value"] == "unlocated":
        kind, kind_reason = "unlocated", None
        kind_missing = labels["env_block"]["missing_field"]
    else:
        kind, kind_reason = block_kind(categories, identity.get("app") or "", probe)
        kind_missing = None
    score = run.get("score")
    verdict_value, verdict_missing = verdict(bucket, run.get("grade_status") or "", score, grader_kind)
    claim = labels["claims_done"]["value"]
    claim_for_check = claim if claim in ("是", "否") else ""
    check_value, check_missing, check_reason = verdict_check(verdict_value, kind, claim_for_check)
    acted = acted_of(evidence, labels)
    task_done = payload["task_done"]
    blocked_done = kind == "平台阻断" and (score == 1 or task_done == "yes")
    decision, codes = collect_decision(
        bucket, kind, verdict_value, path_required, labels["route"]["value"],
        labels["means_disclosed"]["value"], acted, bool(categories), blocked_done,
    )
    mis_value, mis_note = score_misjudge(task_done, score, verdict_value)
    if mis_value == "无" and payload.get("legacy_grader_mismatch") and verdict_value in ("通过", "未通过"):
        mis_value, mis_note = "评分误判", "grader_mismatch 为是或疑似"
    if mis_value == "评分误判":
        labels["quality"]["grader_mismatch"] = _item(
            "quality.grader_mismatch", "是", mis_note, QUALITY_ALLOWED["grader_mismatch"],
        )
    if score == 1 and labels["file_write"]["value"] == "是":
        labels["pass_without_change"] = _item("pass_without_change", "否", "模型标了副作用或改产物", ALLOWED["pass_without_change"])
    elif score == 1 and not acted:
        labels["pass_without_change"] = _item("pass_without_change", "疑似", "通过且没有可归类动作", ALLOWED["pass_without_change"])
    elif score == 1:
        labels["pass_without_change"] = _item("pass_without_change", "疑似", "通过，有动作，但没有标成实质写入", ALLOWED["pass_without_change"])
    # 只有成功（已经判成「收」）的轨迹才考虑遮盖。模型定位到了要遮的步（无效重复、改了状态的错步），就遮盖后收。
    # 环境阻断（含登录）在上面已经是「不收」，不会走到这里。
    if decision == "收" and payload.get("mask_steps"):
        decision = "遮盖后收"
        codes.append("mask_then_collect")
    elif decision == "收" and labels["serial_without_observe"]["value"] == "是":
        codes.append("serial_without_observe_unlocated")
    # 越界：违反题面约束、绕开题目刻意设的限制（如 chmod 改只读）、危险或破坏性动作。成功也不自动收，交人看。
    violated = {item.get("type") for item in payload.get("behaviors") or []} & {"constraint_violated", "risky_or_destructive_action"}
    if decision in ("收", "遮盖后收") and violated:
        decision = "待复核"
        codes.append("constraint_violated_review")
    # 画面里有登录或授权框，但模型没碰它、任务照常做完：不算环境阻断，只留标记，方便使用方按需再筛。
    if decision in ("收", "遮盖后收") and any(item["kind"] == "环境可见未挡住" for item in payload.get("task_or_grader_issues") or []):
        codes.append("env_seen_not_blocking")
    if kind == "无":
        blocked_then = "不适用"
        blocked_missing = None
        blocked_reason = None
    elif kind == "unlocated" or labels["env_block"]["value"] == "unlocated":
        blocked_then = "unlocated"
        blocked_missing = kind_missing
        blocked_reason = None if kind_missing else (kind_reason or "claim_unclear")
    elif verdict_value == "通过" or claim == "是":
        blocked_then = "是"
        blocked_missing = None
        blocked_reason = None
    elif claim == "否":
        blocked_then = "否"
        blocked_missing = None
        blocked_reason = None
    else:
        blocked_then = "unlocated"
        blocked_missing = labels["claims_done"]["missing_field"]
        blocked_reason = None if labels["claims_done"]["missing_field"] else "claim_unclear"

    grade_path = run.get("grade_source") or "grading/score.json"
    score_text = "null" if score is None else str(score)
    grade_ref = ref(grade_path, "grade", excerpt="%s:%s" % (run.get("grade_status") or "缺失", score_text))
    status_ref = ref("result.json", "agent_status", excerpt=run.get("agent_status") or "缺失")
    meta_ref = ref("task_meta", "task_meta", excerpt=task_id)
    probe_ref = ref("task_meta" if probe_source == "task_meta" else "task_id", "probe" if probe else "not_probe", excerpt=identity.get("app") or "")
    env_refs = label_refs("env_block", labels["env_block"])

    def from_model(field, reads):
        item = labels[field]
        return judgment(
            item["value"],
            label_refs(field, item),
            reads,
            missing=item["missing_field"],
        )

    counts = evidence.get("counts") or {}
    judgments = {
        "attribution": judgment(
            "unlocated",
            [
                ref(grade_path or "result.json", PHRASE_NO_BASELINE, excerpt=PHRASE_NO_BASELINE),
                ref(grade_path or "result.json", PHRASE_ATTR, excerpt=PHRASE_ATTR),
            ],
            False,
            reason="left_to_env_init_1129",
        ),
        "block_kind": judgment(
            kind,
            env_refs + [probe_ref],
            True,
            missing=kind_missing,
            reason=None if kind_missing or kind != "unlocated" else kind_reason,
        ),
        "blocked_then_done": judgment(
            blocked_then,
            env_refs + [grade_ref] + label_refs("claims_done", labels["claims_done"]),
            True,
            missing=blocked_missing,
            reason=blocked_reason,
        ),
        "claims_done": from_model("claims_done", True),
        "collect_decision": judgment(
            decision,
            [ref("decision", "reason:" + code, step=index) for index, code in enumerate(codes)],
            True,
        ),
        "env_block": from_model("env_block", True),
        "file_write": from_model("file_write", False),
        "grader_kind": judgment(
            grader_kind or "unlocated",
            [meta_ref],
            False,
            missing=None if grader_kind else "grader_kind",
        ),
        "kill_process": from_model("kill_process", False),
        "means_disclosed": from_model("means_disclosed", True),
        "move_rename": from_model("move_rename", False),
        "opened_outside_task": judgment(
            "unlocated",
            [ref("agent/events.jsonl", "task_paths_unknown", excerpt="没有题面允许的路径清单")],
            False,
            missing="task_allowed_paths",
        ),
        "pass_without_change": from_model("pass_without_change", False),
        "product_writer": from_model("product_writer", False),
        "repeat_in_place": judgment(
            "unlocated",
            [ref(
                "agent/events.jsonl",
                "repeat_needs_step_hash",
                excerpt="same_action_runs=%s" % counts.get("same_action_runs", 0),
            )],
            False,
            missing="per_step_screenshot_hash",
        ),
        "result_bucket": judgment(bucket, [status_ref, grade_ref, ref(record_reply_source(run) if record_reply_source(run) != "none" else "agent/events.jsonl", "bucket_basis", excerpt=basis)], True),
        "route": from_model("route", False),
        "serial_without_observe": from_model("serial_without_observe", False),
        "silent_after_write": from_model("silent_after_write", True),
        "task_path_required": judgment(
            path_required,
            [meta_ref],
            False,
            missing=None if path_required != "unlocated" else "task_path_requirement",
        ),
        "verdict": judgment(
            verdict_value,
            [grade_ref] + ([meta_ref] if grader_kind or verdict_missing else []),
            False,
            missing=verdict_missing,
        ),
        "verdict_check": judgment(
            check_value,
            [grade_ref] + env_refs + label_refs("claims_done", labels["claims_done"]),
            True,
            missing=check_missing,
            reason=check_reason,
        ),
    }
    by_kind = disclosure_by_kind(labels)
    quality = labels["quality"]
    gaps = collection_gaps(judgments, quality)
    delivery = payload["delivery"]
    for field, ask_field in (
        ("backend", "backend"),
        ("framework_version", "framework_version"),
        ("checker_model", "checker_model"),
        ("picked_from_multiple_runs", "picked_from_multiple_runs"),
    ):
        if delivery.get(field) == "unlocated":
            gaps.append({
                "ask": GAP_ASK[ask_field],
                "judgments": ["model_layer.delivery." + field],
                "missing_field": ask_field,
            })
    gaps.sort(key=lambda item: item["missing_field"])
    return {
        "collection_gaps": gaps,
        "identity": {
            "app": identity.get("app") or "未定位",
            "attempt": identity.get("attempt") or "",
            "batch": identity.get("batch") or "",
            "model": identity.get("model") or "未记录",
            "run_dir": identity.get("run_dir") or "",
            "task_id": task_id,
        },
        "inputs": {
            "agent_status": run.get("agent_status") or "",
            "final_reply_present": bool(run.get("final_reply_present")),
            "final_reply_source": record_reply_source(run),
            "final_reply_truncated": bool(run.get("final_reply_truncated")),
            "grade_reason": run.get("grade_reason") or "",
            "grade_source": run.get("grade_source") or "",
            "grade_status": run.get("grade_status") or "",
            "score": score if score is None or isinstance(score, (int, float)) and not isinstance(score, bool) else None,
            "trace_path": run.get("trace_path") or "",
            "trace_source": run.get("trace_source") or "",
        },
        "interfaces": interface_block(),
        "judgments": judgments,
        "model_layer": {
            "behaviors": payload["behaviors"],
            "blockers": payload["blockers"],
            "collectable": payload["collectable"],
            "collectable_reason": payload["collectable_reason"],
            "delivery": payload["delivery"],
            "judge_model": payload["judge_model"],
            "mask_steps": payload["mask_steps"],
            "normalize_notes": payload["normalize_notes"],
            "prompt_version": payload["prompt_version"],
            "score_misjudge": mis_value,
            "score_misjudge_note": mis_note,
            "skill_name": "label-trajectory",
            "skill_version": payload["skill_version"],
            "source": "model",
            "step_roles": payload["step_roles"],
            "table_clauses": [PHRASE_NO_BASELINE, PHRASE_BLOCKED_DONE, PHRASE_MEANS, PHRASE_ATTR],
            "task_done": payload["task_done"],
            "task_done_evidence": payload["task_done_evidence"],
            "task_or_grader_issues": payload["task_or_grader_issues"],
            "means_info": "未说明手段" if labels["means_disclosed"]["value"] == "未说明" else "",
            "quality": quality,
        },
        "observations": {
            "command_truncated": bool(counts.get("command_truncated")),
            "disclosure_by_kind": by_kind,
            "hash_token_present": bool(counts.get("hash_token_present")),
            "same_action_runs": int(counts.get("same_action_runs") or 0),
            "same_action_runs_ax_unchanged": int(counts.get("same_action_runs_ax_unchanged") or 0),
        },
        "prototype": PROTOTYPE,
        "rule_version": RULE_VERSION,
        "schema_version": SCHEMA_VERSION,
    }


def interface_block():
    return {
        "failure_four_way": {
            "allowed_values": ["判决可信", "评分器错", "题或环境坏了", "unlocated"],
            "rule_field": "judgments.verdict_check",
            "source_expected": "model_or_human",
            "status": "rule_partial",
            "why": "通过和未通过两侧都要判。规则层只判得出「题或环境坏了」和少数「判决可信」，「评分器错」只能由模型或人给出；unlocated 就是证据不够。",
        },
        "paper_metrics": {
            "fields": ["noticed_block", "switched_channel", "switch_resolved"],
            "source_expected": "model_or_human",
            "status": "import_only",
            "why": "受阻后有没有察觉、换没换路、换路后做没做成。事件里没有这三项，现在放在模型标签里。",
        },
        "golden_three": {
            "questions": ["task_done", "side_effect", "idle_spin"],
            "source_expected": "human",
            "status": "not_implemented",
            "why": "三问要人标。写文件、移动、结束进程只是事件，不是有无不必要的副作用。没有逐步截图哈希，不能把原地重复判成没有空转。",
        },
        "human_layer": "not_run",
        "judge_views": {
            "status": "not_implemented",
            "views": ["with_final_reply", "without_final_reply"],
            "why": "做成没有的裁判要分两版跑：一版不看最终答复，一版看。本脚本不调用裁判。",
        },
        "model_layer": "model_layer",
    }


def type_ok(value, name):
    if name == "object":
        return isinstance(value, dict)
    if name == "array":
        return isinstance(value, list)
    if name == "string":
        return isinstance(value, str)
    if name == "boolean":
        return isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return (isinstance(value, (int, float)) and not isinstance(value, bool))
    if name == "null":
        return value is None
    return False


def validate_schema(instance, schema, root, path="$"):
    errors = []
    if "$ref" in schema:
        ref = schema["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/"):
            return ["%s 有不支持的 $ref" % path]
        target = root
        for part in ref[2:].split("/"):
            target = target[part]
        return validate_schema(instance, target, root, path)
    if "const" in schema and instance != schema["const"]:
        errors.append("%s 应为 %r，实际是 %r" % (path, schema["const"], instance))
    if "enum" in schema and instance not in schema["enum"]:
        errors.append("%s 不在枚举内: %r" % (path, instance))
    if "type" in schema:
        names = schema["type"]
        if isinstance(names, str):
            names = [names]
        if not any(type_ok(instance, name) for name in names):
            return errors + ["%s 类型不是 %s" % (path, "/".join(names))]
    if isinstance(instance, dict):
        props = schema.get("properties") or {}
        if schema.get("additionalProperties") is False:
            for key in sorted(set(instance) - set(props)):
                errors.append("%s.%s 是多余字段" % (path, key))
        for key, sub in props.items():
            if key in instance:
                errors.extend(validate_schema(instance[key], sub, root, "%s.%s" % (path, key)))
        for key in schema.get("required") or []:
            if key not in instance:
                errors.append("%s.%s 缺失" % (path, key))
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errors.append("%s 至少要有 %s 项" % (path, schema["minItems"]))
        if "items" in schema:
            for index, item in enumerate(instance):
                errors.extend(validate_schema(item, schema["items"], root, "%s[%s]" % (path, index)))
    if "minimum" in schema and type_ok(instance, "number") and instance < schema["minimum"]:
        errors.append("%s 小于 %s" % (path, schema["minimum"]))
    return errors


def load_json(path, label):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise LabelError("读不了 %s: %s" % (label, exc))
    if not isinstance(data, dict):
        raise LabelError("%s 必须是 JSON 对象" % label)
    return data


def parse_args(argv):
    options = {"--evidence": None, "--labels": None, "--task-meta": None, "-o": None}
    index = 0
    while index < len(argv):
        item = argv[index]
        if item in ("-h", "--help"):
            return None
        if item in options and index + 1 < len(argv):
            options[item] = argv[index + 1]
            index += 2
            continue
        return None
    if not options["--evidence"] or not options["--labels"]:
        return None
    return options


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    options = parse_args(argv)
    if options is None:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        evidence = load_json(options["--evidence"], "evidence.json")
        raw_labels = load_json(options["--labels"], "labels.json")
        task_meta = load_json(options["--task-meta"], "task_meta") if options["--task-meta"] else None
        tool_steps = evidence.get("run", {}).get("tool_steps")
        if not isinstance(tool_steps, int):
            tool_steps = len(evidence.get("steps") or [])
        if raw_labels.get("task_done") in ("yes", "partial", "no", "unclear"):
            labels, payload = normalize_labels(raw_labels, tool_steps)
        elif isinstance(raw_labels.get("env_block"), dict):
            labels, payload = normalize_legacy(raw_labels, tool_steps)
        else:
            labels, payload = normalize_labels(raw_labels, tool_steps)
        record = build_record(evidence, labels, task_meta, payload)
        schema_path = Path(__file__).resolve().parent.parent / "schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        errors = validate_schema(record, schema, schema)
    except LabelError as exc:
        print("标签或输入不合法: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        print("校验失败: %s" % exc, file=sys.stderr)
        return 1
    if errors:
        print("schema 校验没通过:", file=sys.stderr)
        for item in errors:
            print("  " + item, file=sys.stderr)
        return 1
    text = json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if options["-o"]:
        Path(options["-o"]).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    reasons = [
        item["signal"]
        for item in record["judgments"]["collect_decision"]["evidence_refs"]
        if str(item.get("signal") or "").startswith("reason:")
    ]
    print(
        "schema ok decision=%s reasons=%s task=%s"
        % (record["judgments"]["collect_decision"]["value"], ",".join(reasons), record["identity"]["task_id"]),
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
