# label-trajectory：轨迹筛查

这个工具给跑完的 mac-cua 轨迹做三件事：

- 写一份逐条分析；
- 打结构化标签；
- 按团队口径判出「收、遮盖后收、不收、待复核」。

同时会标出过程中的问题，例如换了手段没交代、无效重复、评分可能判错。

## 工作方式

每条轨迹都走同样四步：

```
collect.py 取证 → 逐条分析（prompts/narrate.md）→ 标签（prompts/label.md + reference/判据细则.md）→ decide.py 查表
```

先写分析、再打标签，是有意这么设计的。直接填字段，模型容易照着字段去凑；先把结局、过程、卡点、副作用用自然语言写清楚，标签会稳得多。

收不收由脚本查表决定，不由模型决定。

## 两种用法

### 1. 当 Claude Code skill 用，适合逐条细看、少量轨迹

```bash
git clone https://github.com/ZYY0321/label-trajectory ~/.claude/skills/label-trajectory
```

然后对 agent 说「用 label-trajectory 给 <运行目录> 打标」。它会按 `SKILL.md` 依次做四步，每条轨迹留下 `analysis.md`、`labels.json`、`record.json`。

### 2. 用 API 批量跑，适合几十到几百条

```bash
export LLM_BASE_URL=https://<你的模型网关>
export LLM_API_KEY=<密钥>
python3 api/run_api.py --runs <结果目录> --task-meta task_meta.json --out out/ --model <模型A>,<模型B>
```

脚本对每条轨迹做以下几件事：

1. 调两次模型：第一次写逐条分析，第二次打标签。
2. 检查标签里的引用是不是从原文照抄的，不是的话让模型改一次。
3. 跑 `decide.py` 得到收录决定。

给两个模型时，各跑一遍。`out/summary.json` 里会写出两者的一致数，以及决定不一致的清单。**不一致的那些交人看。** 单个模型跑一次的结果不能直接当金标。

接口是 OpenAI 兼容的 `/v1/chat/completions`。地址和密钥只从环境变量读，不要写进文件。

## 文件

| 文件 | 内容 |
| --- | --- |
| `SKILL.md` | agent 用法的说明 |
| `prompts/narrate.md` | 逐条分析的 8 节写法 |
| `prompts/label.md` | 标签的格式和取值 |
| `reference/判据细则.md` | 过去出过错、后来定下来的细则，拿不准时查 |
| `scripts/collect.py` | 取证：每步原文、推理、直接写文件的步骤、最终答复、末屏截图路径 |
| `scripts/decide.py` | 按收录口径查表 |
| `api/run_api.py` | API 批量版 |
| `task_meta.example.json` | 题目信息格式：评分种类、是否探针题、是否要求在应用里操作 |
| `schema.json` | `decide.py` 输出记录的校验 |

## 收录口径

- 只有评分通过的轨迹才考虑收。
- 被登录、付费、手机验证这类环境问题挡住的，做完了也不收。
- 系统授权框，模型输入密码后继续做，或者框挂着没管，都不算挡住。
- 按钮灰、命令当前不可用是应用的正常状态，成功的照收。
- 成功但中间有能定位的无效重复或错步的，遮掉那几步再收。遮掉是指这几步不计入训练损失，不是删掉。

## 版本与反馈

- 每份记录都带 `skill_version`。更新时运行 `git pull`，改动见 `CHANGELOG.md`。
- 发现判错的轨迹请提 issue，附上题号、`record.json` 里的决定，以及你认为对的决定和理由。
