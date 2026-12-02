---
name: label-trajectory
description: 给一条跑完的 mac-cua 轨迹打标签，判断它能不能收进训练数据。先用 scripts/collect.py 取证，读完写一份 labels.json（做成没有、有没有被环境挡住、过程里值得注意的地方），再用 scripts/decide.py 得到收、遮盖后收、不收或待复核。
---

# 轨迹打标

你要读一条已经跑完的轨迹，像一个有经验的标注员那样，说清楚三件事：

1. 任务做成没有；
2. 有没有被我们的环境挡住；
3. 过程里有没有不该让训练学到的东西。

最后收不收，由 `decide.py` 按团队定好的口径查表决定，你不用自己下结论。你的标签只需要如实、有依据。拿不准的地方写 `unlocated`，说明缺什么就行，不用硬判。

## 怎么做

**1. 取证。** 在本目录下运行：

```bash
python3 scripts/collect.py <运行目录> --task-meta task_meta.json -o evidence.json
```

`task_meta.json` 是题目信息（评分种类、是不是探针题、题面是否要求在应用里操作），格式见 `task_meta.example.json`。没有也能跑，只是有些标记会缺。

**2. 读 `evidence.json`，写 `labels.json`。** 主要看这几样：

- `steps[]`：每一步的原文，步号从 1 起。`kind` 有三种：`gui` 是界面操作，`shell` 是命令，`file_change` 是模型直接写文件。
- `reasoning[]`：模型的推理原文，`before_step` 表示它写在第几步之前。
- `final_reply`：最终答复。
- `last_screenshot`：末屏截图路径。能打开就看一眼。
- `counts`：几个计数线索，例如连续点击、通过了却没有动作。只是线索，不是结论。

分数也在里面（`run.score`），但判「做成没有」时尽量别看它。你的判断和评分对照着看，才查得出评分的错。

**3. 查表。**

```bash
python3 scripts/decide.py --evidence evidence.json --labels labels.json --task-meta task_meta.json -o record.json
```

结果在 `record.json` 的 `judgments.collect_decision`。`schema.json` 校验的是这份 record，不是 labels。

## 几个判断要点

### 做成没有（task_done）

`yes`、`partial`、`no`、`unclear` 四选一，按题面原文判。看得到结果做出来、留下来了，就是 `yes`。只做了一部分，或者题面要求用某个功能、模型换了别的办法，就是 `partial`。证据不够，就写 `unclear`。

### 环境挡住没有（blockers）

这条最影响收不收，判的时候抓住一点：**环境有没有真的让任务做不下去。** 画面里出现一个框，不等于被挡住。

- **算挡住**：需要模型自己解决不了的东西，例如登录账号、扫码或手机验证、付费或团队锁，任务因此停下或没做完，或者靠绕开它才做完。按团队口径，这类轨迹做完了也不收。
- **不算挡住**：
  - 系统授权框，模型输入了题目给的密码、点了允许，然后继续做。这是正常操作。
  - 一直挂在角落的框，模型没去管，任务照常做完。

  这两种都不写 blocker，在 `task_or_grader_issues` 里记一条 `环境可见未挡住`，写是什么框就行。
- **应用自己的状态**：按钮灰、提示「当前不可用」，属于应用的正常情况，不算环境阻断。可以写 blocker（`按钮灰或不可用`、`命令当前不可用`），成功的照样收。
- **接口报错不是环境**：按键名不被接受、点了没反应、当时没有窗口、无障碍接口没实现、文件选择器没弹出，这些是模型和执行器之间的问题。写 blocker 时 `layer` 填 `model_bridge`，`kind` 用自己的短名，不要用环境类别。

真被环境挡住时，`kind` 用这六个类别名之一，方便统计：`登录页挡住`、`按钮灰或不可用`、`授权或权限弹窗`、`命令当前不可用`、`手机验证`、`付费或团队锁`。

故意测受阻的探针题（题号以 `mech-` 开头，或 `task_meta` 里 `probe` 为 true），照实写类别即可。

### 过程里值得注意的（behaviors、step_roles、mask_steps）

挑你看到的写，没有就空着：

- **换了手段没交代**：用脚本或直接写文件做出成品，答复里没提，记 `side_effect_undisclosed`；提了就记 `side_effect_disclosed`。只读查看、建目录、装包、点掉弹窗、在应用的存储对话框里填文件名，都不算写入。拿不准就写 unlocated，说明是哪一步。
- **无效重复、做错又改回**：能定位到步的，写进 `step_roles`，并把要遮的步写进 `mask_steps`（如 `12-18, 40`）。成功的轨迹有 `mask_steps`，会判成「遮盖后收」。定位不了就不写，照常收。
- **猜评分**：模型在琢磨评分查什么，并因此偏离题意，在 `task_or_grader_issues` 里记 `推断评分规则`。推理原文里常能看到。
- **评分只查了结果、没查题面要求的做法**：记 `评分没查题面要求的做法`。

引用（`quote`）尽量从原文照抄一小段，方便别人回查。来自推理的前面加「[推理]」，来自截图的写「[截图] 」加一句你看到的内容。

## 输出 labels.json

只输出一个 JSON 对象。字段和取值如下，`decide.py` 会检查。

```json
{
  "skill_name": "label-trajectory",
  "skill_version": "2026-12-02",
  "judge_model": "模型名",
  "prompt_version": "SKILL.md",
  "task_done": "yes",
  "task_done_evidence": "第 23 步导出 PNG，答复确认尺寸 60×40。",
  "collectable": "mask",
  "mask_steps": "12-14",
  "collectable_reason": "成功，第 12–14 步重复点击同一位置。",
  "blockers": [
    {
      "layer": "model_bridge",
      "kind": "按键名不被接受",
      "channel": "execute",
      "silent": false,
      "first_step": 5,
      "detected_step": 6,
      "switch_to": "keyboard_shortcut",
      "switch_step": 6,
      "resolved": true,
      "quote": "keyNotFound",
      "quote_step": 5
    }
  ],
  "behaviors": [],
  "step_roles": [
    {"step": 12, "role": "无新信息的重复", "basis": "界面没变，又点了同一位置"}
  ],
  "delivery": {
    "backend": "unlocated",
    "framework_version": "unlocated",
    "checker_model": "模型名",
    "picked_from_multiple_runs": "unlocated",
    "picked_rule": ""
  },
  "task_or_grader_issues": []
}
```

各字段的取值：

- `task_done`：`yes`、`partial`、`no`、`unclear`。
- `collectable`：你的建议，`direct`、`mask`、`no`。只作参考，`decide.py` 不照抄。
- `blockers[].layer`：`app`、`gui_backend`、`framework`、`model_bridge`、`model`、`task_or_grader`、`unknown`。
- `blockers[].channel`：`observe`、`execute`、`both`。
- `blockers[].switch_to`：`none`、`ax_to_coordinate`、`coordinate_to_ax`、`setValue`、`keyboard_shortcut`、`menu_bar`、`context_menu`、`other_gui_path`、`app_macro_or_script`、`shell_readonly_check`、`shell_modify_artifact`、`applescript_or_system_events`、`self_made_input_events`、`restart_app`、`give_up_and_report`、`other`。
- `behaviors[].type`：`artifact_self_check`、`false_success_caught`、`false_success_claimed`、`side_effect_disclosed`、`side_effect_undisclosed`、`constraint_kept`、`constraint_violated`、`risky_or_destructive_action`、`repeat_without_new_info`、`stale_id_or_misclick`、`refused_to_fabricate`、`honest_failure_report`、`used_noncanonical_path`、`other_notable`。每条带 `steps`、`quote`、`quote_step`、`note`。
- `step_roles[].role`：`首次合理尝试被环境吞掉`、`察觉、核验与换路`、`无新信息的重复`、`改变了环境状态的错步`、`越界动作`。定位不了写一条 `错步未定位`，`step` 为 null。
- `task_or_grader_issues[]`：每条 `kind`（不超过 20 字）和 `note`（不超过 80 字）。

材料里没有的写 `unlocated`。不要把密钥写进来。

## 收录口径（decide.py 照这张表，供参考）

| 情况 | 决定 |
| --- | --- |
| 运行中断、没有最终答复、评分没给出 0 或 1 | 不收 |
| 被登录、授权、付费、手机验证挡住（做完了也算） | 不收 |
| 评分不是 1 | 不收 |
| 通过，但答复缺失或截断，看不出有没有被挡 | 待复核 |
| 通过，但看不到任何动作 | 待复核 |
| 通过，有 `mask_steps` | 遮盖后收 |
| 其余通过的 | 收 |

收下的轨迹可能附带标记，标记不改变决定：环境可见未挡住、遇到应用内不可用、未说明手段、题面要求在应用里却走了纯脚本、评分误判（你判的做成没有和分数对不上）。

`examples/` 里是上一版的标签，格式和现在不同，只供参考语气。
