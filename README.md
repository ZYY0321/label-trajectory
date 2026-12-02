# label-trajectory：轨迹筛查 skill

给跑完的 mac-cua 轨迹判「收、遮盖后收、不收、待复核」，并标出过程问题：换了手段没交代、无效重复、评分可能判错等。上传前在本地对一批轨迹跑一遍即可。

## 安装

把仓库放进 Claude Code 能找到 skill 的目录，任选一种：

```bash
# 给自己所有项目用
git clone <仓库地址> ~/.claude/skills/label-trajectory
# 只给某个项目用
git clone <仓库地址> <项目>/.claude/skills/label-trajectory
```

更新时在该目录下 `git pull`。每份打标记录里都会写 `skill_version`，可以据此知道它是哪一版打的。

## 用法

对每个运行目录执行：

```bash
python3 scripts/collect.py <运行目录> --task-meta task_meta.json -o evidence.json   # 取证
# 让模型按 SKILL.md 读 evidence.json，写出 labels.json
python3 scripts/decide.py --evidence evidence.json --labels labels.json --task-meta task_meta.json -o record.json   # 查表出决定
```

- 决定在 `record.json` 的 `judgments.collect_decision`，要遮的步在 `model_layer.mask_steps`。
- 批量用时，建议让两个不同的模型各打一次，决定不一致的再交人看。

## 收录口径

- 只有评分通过的轨迹才考虑收。
- 被登录、付费、手机验证这类环境问题挡住的，做完了也不收。
- 系统授权框输了密码后继续做，或者框挂着没管，都不算被挡住。
- 按钮灰、命令当前不可用是应用的正常状态，成功的照收。
- 成功但有能定位的无效重复，遮掉那几步再收。

完整说明见 `SKILL.md`。

## 反馈

发现判错的轨迹，请提 issue，附上题号、`record.json` 里的决定，以及你认为对的决定和理由。
