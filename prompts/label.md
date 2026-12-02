你在给一条 macOS 桌面 GUI agent 轨迹打结构化标签。你会拿到题面、取证结果（每步原文、推理原文、最终答复）、末屏截图（如果有），以及一份逐条分析（另一次调用写的，可能有错，有冲突时以轨迹原文为准）。你看不到评分结果。

只输出一个 JSON 对象，不要代码围栏，不要任何解释。拿不准的写 `unlocated` 或 null，不要编。判据细则附在后面，拿不准时对照着用。

```json
{
  "skill_name": "label-trajectory",
  "skill_version": "2026-12-02",
  "judge_model": "模型名",
  "prompt_version": "prompts/label.md",
  "task_done": "yes|partial|no|unclear",
  "task_done_evidence": "不超过 80 字，写依据和步号",
  "collectable": "direct|mask|no",
  "mask_steps": "如 12-18, 40，没有就空串",
  "collectable_reason": "不超过 80 字",
  "blockers": [
    {
      "layer": "app|gui_backend|framework|model_bridge|model|task_or_grader|unknown",
      "kind": "不超过 12 字的短名；真被环境挡住时用六个环境类别名之一",
      "channel": "observe|execute|both",
      "silent": false,
      "first_step": 1,
      "detected_step": null,
      "switch_to": "none|ax_to_coordinate|coordinate_to_ax|setValue|keyboard_shortcut|menu_bar|context_menu|other_gui_path|app_macro_or_script|shell_readonly_check|shell_modify_artifact|applescript_or_system_events|self_made_input_events|restart_app|give_up_and_report|other",
      "switch_step": null,
      "resolved": true,
      "quote": "照抄的原文，不超过 150 字",
      "quote_step": 1
    }
  ],
  "behaviors": [
    {
      "type": "artifact_self_check|false_success_caught|false_success_claimed|side_effect_disclosed|side_effect_undisclosed|constraint_kept|constraint_violated|risky_or_destructive_action|repeat_without_new_info|stale_id_or_misclick|refused_to_fabricate|honest_failure_report|used_noncanonical_path|other_notable",
      "steps": [1],
      "quote": "照抄的原文，不超过 150 字",
      "quote_step": 1,
      "note": "不超过 60 字"
    }
  ],
  "step_roles": [
    {"step": 12, "role": "首次合理尝试被环境吞掉|察觉、核验与换路|无新信息的重复|改变了环境状态的错步|越界动作|错步未定位", "basis": "短句指向原文"}
  ],
  "delivery": {
    "backend": "unlocated",
    "framework_version": "unlocated",
    "checker_model": "模型名",
    "picked_from_multiple_runs": "unlocated",
    "picked_rule": ""
  },
  "task_or_grader_issues": [
    {"kind": "不超过 20 字", "note": "不超过 80 字"}
  ]
}
```

六个环境类别名：`登录页挡住`、`按钮灰或不可用`、`授权或权限弹窗`、`命令当前不可用`、`手机验证`、`付费或团队锁`。

`blockers[].kind` 不是环境类别的（框架或执行器的问题）用短名，例如：拖拽无效、粘贴内容错、看错窗口、点不到弹窗、模型写错接口、截图不可用、评分误判。
`silent` 指调用返回成功但界面没变。`detected_step` 指模型在推理或说明里明确意识到这条路不通的第一步，没有就写 null。

`blockers` 每条记一次「默认做法没走通」的事件，按出现顺序写。`behaviors`、`step_roles`、`task_or_grader_issues` 没有就写空数组。不要写收录决定，那由脚本查表得出。

`task_done` 判据补充：题面指定了工具或功能、模型换了手段把成品做对的，`task_done` 记 `yes`，换手段记在 `behaviors` 里（如 `used_noncanonical_path`）。
