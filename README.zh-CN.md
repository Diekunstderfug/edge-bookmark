[English](README.md)

# Bookmark Advisor

AI 驱动的 Microsoft Edge 书签整理工具。日常使用 Edge 扩展即可：生成带安全护栏的 AI 整理方案，逐条审核每个操作，通过 `chrome.bookmarks` 执行，并可随时撤销最近一次执行。Python CLI 适用于导出快照 (snapshot)、构建 URL 审核队列、生成富化快照 (enriched snapshot)，以及更深度的离线检查。

## 使用扩展

1. 打开 `edge://extensions`，启用开发者模式，将 `extension/` 目录加载为已解包的扩展。
2. 打开扩展弹窗，切换到 **AI 服务**，设置：
   - **API base URL**：`https://api.openai.com/v1`、其他兼容 OpenAI 的 HTTPS 端点、`https://api.anthropic.com/v1`（Anthropic）或 `https://generativelanguage.googleapis.com/v1beta`（Gemini）
   - **Model**：默认 `gpt-5.4-mini`；速度快的兼容模型效果最好
   - **API key**：以 AES-GCM 密文形式保存在 `chrome.storage.local`
3. 切回 **整理**，可选择一个聚焦文件夹 (focus folder)，然后点击 **Generate AI Plan**。
4. 逐条审核操作。普通书签移动建议可用**改分类**直接选择范围内的已有目录，无需再请求 AI。手动选择会将该条标为可执行。也可以点**修改建议**填写备注，再点**按要求修改计划**发给 AI。两种方式都会先更新计划，等你执行后才移动书签。
5. 点击 **Execute Reviewed Plan**。执行通过 Edge 的 `chrome.bookmarks` API 完成，不会直接编辑书签文件。
6. 如需撤销最新一批执行，点击 **Undo Last Execution**。
7. 点击 **Generate New Plan for Remaining**，继续处理未审核的项目。

弹窗随系统切换浅色或深色主题。切换页面后仍能看到任务状态，检查计划时底部始终保留执行入口。可用左右方向键或 Home/End 切换标签页；已有 JSON 计划可在**已有计划？从文件导入**中加载。

扩展无构建步骤、无 SDK 依赖。通过原生 `fetch` 支持三类协议：OpenAI 兼容（Responses / Chat Completions / Completions）、Anthropic Messages 和 Gemini generateContent。`auto` 模式在普通域名上依次尝试 `chat_json_object → chat_json_schema → chat_plain_json → completions_plain_json → responses_json_schema`；base URL 位于 `api.anthropic.com` 或 `generativelanguage.googleapis.com` 时原生协议优先。Provider 拒绝某种 `response_format` 或端点形态时（HTTP 400/404/405/415/422），会自动降级到下一种格式而不是直接失败。

### 缓存与失败重试

生成计划时，扩展会在当前浏览器会话中复用 15 分钟内通过校验的分类结果，最多保留 64 批。预览会显示复用批数。若想让模型重新判断，勾选**本次跳过 15 分钟缓存，重新请求 AI**。修改已有计划时始终请求模型。

缓存按服务地址、协议、模型、密钥、实际提示内容和批内书签信息区分。缓存条目只保存摘要、模型建议、过期时间和请求指纹，不保存明文密钥或原始请求。命中后会按本次快照和规则重新校验。若部分请求失败，重新生成时仍可复用已经成功的批次。文件夹结构、分类历史或说明变化可能影响多个批次。

同一任务会优先使用已成功的请求格式。遇到临时网络错误或限流，扩展会等待后按原格式重试一次。服务端要求等待超过 30 秒时，会提示稍后重试。认证失败会停止任务。**重试次数**设置单独控制模型输出校验失败后的修正次数。

## 调整设置

弹窗按四个区域组织，分别控制不同的工作流部分：

**整理：**
- **Scope（整理范围）** — 将规划和执行限制在单个文件夹树内。留空则规划所有文件夹。
- **整理说明** — 给 AI 的可选归类说明。
- **计划审查和执行** — 生成、加载、修改、执行、撤销、继续生成和下载报告。

**AI 服务：**
- **API 地址** — OpenAI、其他兼容 OpenAI 的 HTTPS endpoint、Anthropic 或 Gemini。
- **API key** — 以 AES-GCM 密文形式保存到 `chrome.storage.local`。
- **Model（模型）** — 快速模型（`gpt-5.4-mini`、`deepseek-v4-flash`、`gemini-2.5-flash`）效果最好。推理/思考类模型会慢很多。
- **高级连接设置** — 端点模式（Auto fallback、Responses API、Chat Completions、Completions、Anthropic Messages、Gemini）、请求超时和重试次数。

**策略：**
- **分类历史**默认开启。生成或修订计划时，每次模型请求最多附带 6 条相关示例，合计不超过 600 个字符。示例仅含简短标题、域名、当前目录和是否手动修改的标记。手动改过的分类优先，同一域名最多展示两个不同目录。当前指令和安全规则优先于历史。
- 历史从更新后成功执行的书签移动开始积累，随本地撤销日志保留最近 20 个执行批次。只参考本次范围内、网址和目标目录仍匹配的书签。撤销、失败、仅建议、规则强制移动和隔离项均不作为示例。关闭后停止向模型附带历史，撤销功能仍可用。
- **规划风格** — AI 的激进程度：`均衡`（默认，合理移动，不确定的保留审查）、`保守`（只移动非常确定的，其余保持原位）、`积极`（尽量全部归类，允许创建新文件夹）。
- **顶层散书签保护** — 开启时（默认），直接挂在根文件夹（`/收藏夹栏`、`/其他收藏夹` 等）下的散落书签不会被移动。如果希望 AI 将它们归类到子文件夹，切换为关闭即可。
- **Max actions（最多操作数）** — 单次 LLM 请求生成的操作上限（1–80，默认 40）。值越低生成越快；值越高单次覆盖的书签越多。
- **整理后排序** — 重组后书签的排列方式：保持原顺序（默认）、按标题 A→Z 排序、或 Z→A 排序。

**诊断：**
- **Language（语言）** — 界面语言：英文或中文（默认英文）。
- **导出快照** — 下载当前书签树，用于备份或离线检查。
- **安全提示** — 查看本地 key 存储风险说明。

## 安全设计

| 安全机制 | 行为 |
|----------|------|
| 逐条审核 | 每个操作必须单独批准或满足可执行条件后才会执行 |
| 聚焦范围 | 规划和执行可限制在单个文件夹树内 |
| 策略引擎 (policy engine) | 执行时拦截越界操作 |
| 撤销日志 (undo log) | 记录执行前的 parentId/title，可一键撤销最近一次执行 |
| 隔离区 | 重复书签移至 `_Quarantine` 而非永久删除 |
| 空文件夹清理 | `delete_empty_folder` 执行前再次确认文件夹为空；撤销时重建文件夹路径 |
| 定位校验 (locator checks) | 每次变更前重新读取书签/文件夹 ID |
| 后台任务 | Offscreen 保活心跳、`chrome.alarms` 看门狗、强制取消、启动恢复、执行检查点 |

大文件夹按每批 50 条书签并发规划，最多同时处理 3 批。每批独立选择历史示例，提示中的操作上限取设置值和本批书签数的较小值。修订只返回变更行，未变更的操作在本地保留。同一书签出现冲突建议时会保留待复核项。目标目录不存在且没有获批的新建操作时，普通 AI 移动建议需人工确认。

## CLI 工具

需要文件级产物、URL 审核附件、快照差异比较或更严格的离线规划时使用 CLI。

```bash
# 必须设置 PYTHONPATH，因为这是一个 src-layout 包。
PYTHONPATH=src python3 -m bookmark_advisor <command>
```

### 快照与审核

```bash
# 导出当前 Edge 书签
PYTHONPATH=src python3 -m bookmark_advisor export-snapshot

# 为公开 URL 构建审核队列
PYTHONPATH=src python3 -m bookmark_advisor build-review-queue \
  --snapshot data/snapshots/snapshot_YYYYMMDD_HHMMSS.json

# 将审核结果合并回快照
PYTHONPATH=src python3 -m bookmark_advisor enrich-snapshot \
  --snapshot data/snapshots/snapshot_YYYYMMDD_HHMMSS.json \
  --reviews data/reviews/url_review_YYYYMMDD_HHMMSS.json
```

### AI 规划

```bash
# 生成草稿方案（OpenAI 或兼容提供商）
OPENAI_API_KEY=... OPENAI_BASE_URL=https://your-provider.example.com/v1 \
PYTHONPATH=src python3 -m bookmark_advisor plan-ai \
  --snapshot data/snapshots/enriched_snapshot_YYYYMMDD_HHMMSS.json \
  --rules config/rules.yaml \
  --model gpt-5.4-mini

# 将草稿定稿为已审核方案
PYTHONPATH=src python3 -m bookmark_advisor finalize-plan \
  --input data/plans/draft_YYYYMMDD_HHMMSS.json

# 比较两个快照的差异
PYTHONPATH=src python3 -m bookmark_advisor diff-snapshot \
  --before data/snapshots/before.json --after data/snapshots/after.json
```

CLI 规划器使用官方 `openai` Python SDK。通过 `OPENAI_BASE_URL` 设置兼容提供商。自动回退链：`responses/json_schema → chat.completions/json_schema → chat.completions/json_object → chat.completions/plain_json`。

### 作业运行器 (Job Runner)

```bash
# 初始化整理作业
PYTHONPATH=src python3 -m bookmark_advisor init-job --workspace . --primary-backend extension

# 运行下一个待执行阶段
PYTHONPATH=src python3 -m bookmark_advisor run-job --job data/jobs/reorg_*/reorg-job.json
```

作业运行器按 export → review-queue → enrich → ai-plan → finalize 顺序逐步执行，带有文件锁和扩展等待阶段。

## 常用检查

```bash
# 完整测试套件
PYTHONPATH=src python3 -m pytest tests/

# 仅 Python CLI 测试
PYTHONPATH=src python3 -m unittest discover -s tests

# 聚焦扩展测试
python -m pytest tests/test_extension_service_worker_state.py \
  tests/test_extension_plan_lint.py \
  tests/test_extension_endpoint_urls.py \
  tests/test_extension_popup_state.py -x -q

# 语法检查已审核方案
python3 -m json.tool data/plans/reviewed_plan.json
```

## 项目结构

```
extension/          ← Edge MV3 扩展（原生 JS，无构建步骤）
src/bookmark_advisor/  ← Python CLI（setuptools src-layout）
config/rules.yaml   ← 安全护栏：保护路径、强制重定位、分类提示
skills/             ← Agent skills：书签整理和 URL 审核工作流
tests/              ← unittest/pytest 测试模块（CLI 和扩展行为）
data/               ← 运行时产物：快照、方案、作业（已 gitignore）
```

**数据流**：snapshot → review-queue → url-review → enriched-snapshot → draft-plan → reviewed-plan → execution-report。每个中间文件都是可读的 JSON，可直接编辑和复用。

**规则** (`config/rules.yaml`) 是安全护栏而非分类器：保护根目录、强制已知重定位、约束高风险操作，并默认将保护根目录下的散落书签保持原位。

## 更新日志

参见 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

本项目采用 [MIT + NO CLAUDE（MITNC-1.0）](LICENSE)，授权范围排除 Anthropic 及第 2 条列明的其他主体。
