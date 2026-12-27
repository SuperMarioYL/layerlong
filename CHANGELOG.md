# Changelog

本项目的所有重要变更都记录在此文件。格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.5.0] - 2026-12-27

### Fixed

- **`render --prev` 不再覆盖基线**：此前先写 `out/long.json` 再加载 `--prev`，当 `--prev` 就是 `out/long.json` 时基线已被新版覆盖，diff 拿新版和自己比并报 `0 / 11 图层变化`；坏的 `--prev` 也会在失败前改写旧输出，无 `--prev` 的运行还留下旧 `long.diff.html`。现在先完成输入/`--prev` 校验与全部内存渲染，再把 `long.json`、`long.svg`、`long.html`（有 `--prev` 时加 `long.diff.html`）作为一致集合用临时文件 + `os.replace` 提交；失败不改动既有输出，无 `--prev` 时移除陈旧 diff。
- **手改 saved LayerDoc 后自动重排**：编辑 `long.json` 的正文或图表数据后，旧 `bbox.h` 与 `canvas.h` 会让 SVG 裁剪文本/柱条或与下一层重叠，而 HTML 已重排。现在加载 LayerDoc 时按语义内容重算高度（正文 `26×行数+8`、图表 `20+30×条数`），顺延后续图层并重设画布高度，使 SVG 与 HTML 一致。
- **Web 预览 diff 分母使用两版并集**：`/render` 响应新增 `n_total`，`preview.js` 状态行用它做分母（缺失时回退 `layer_count`）；删除 4 层中的 3 层显示 `3 / 4 图层变化`，不再出现 `3 / 1`。
- **UTF-8 BOM 输入归一化**：带 BOM 的 markdown 标题不再变成正文、BOM CSV 不再读错列、BOM 的 LayerDoc JSON 也能正常加载；CLI 用 `utf-8-sig` 读入，markdown/CSV 解析入口剥离开头 BOM，纯 UTF-8 行为不变。
- **mock 抽取按完整数值 token 解析**：`月活 1,280万` 不再被拆成标签 `月活 1` 与值 `280`，负数与全角数字/小数同样归一化；无法匹配完整数值的行保留为正文。
- **模型空响应视为抽取失败**：模型返回 `None`、纯空白或空 `choices` 时抛出单行中文错误并以退出码 1 结束，不再写出空文档并报成功。
- **模型上游错误友好化与有界请求**：鉴权失败、连接失败、限流与超时转换为单行 `抽取失败` 提示；客户端显式设置 60s 读取超时与 `max_retries=1`，避免挂起端点长时间阻塞。
- **wheel 打包配置**：移除 `[tool.hatch.build.targets.wheel.force-include]` 与 `packages = ["layerlong"]` 重复收录 `templates/`、`static/` 导致的 hatchling 构建失败；`layerlong/templates` 与 `layerlong/static` 现在随包内文件正常进入 wheel。

### Added

- `.github/workflows/release.yml`：打 `v*.*.*` 标签时构建 wheel 与 sdist、生成 sha256 校验和并上传为工作流产物；可选的 PyPI 发布任务默认跳过，仅在仓库变量 `PYPI_PUBLISH=true` 时启用。
- 版本面 lockstep 升到 0.5.0（`VERSION`、`pyproject.toml`、`__version__`、`web/site.json`、版本一致性测试与 FastAPI app 版本）。

## [0.4.0] - 2026-11-23

### Fixed

- **标题图层 id 唯一**：每个 `# ` 行此前都用硬编码 id `title`，含两个 H1 的文档会产出重复图层 id——SVG/HTML 出现重复 `<g id>`、`diff` 把重复 id 互相覆盖，只改第二个标题却把两个标题都报成 changed 并同时高亮。现在第一个标题保持 `title`，后续按 `title-1`、`title-2`… 编号；加载含重复 id 的 LayerDoc JSON 会直接报错（CLI 输出单行"图层 id 必须唯一"），不再静默给出错误配对。
- **diff 摘要分母含删除图层**：变化数统计含 removed，但分母只数当前文档图层，删掉 4 层中的 3 层会显示 `3 / 1 图层变化`（空文档 `5 / 0`）。现在分母是两个版本文档图层 id 的并集，CLI、`layerlong diff` 与 HTML 差异横幅统一显示如 `3 / 4 图层变化`。
- **折行不再写进图层数据**：正文折行结果此前存进 `Layer.data["lines"]` 并被 SVG 优先使用，导致三种错误：改 saved JSON 的 `text` 后 SVG 仍渲染旧折行（HTML 却显示新文本，两种导出不一致）；同一内容切 gzh/xhs 只因行数不同就被 `diff` 判为语义变化（违背"仅坐标变化不计为语义变化"）；缺 `lines` 的图层按硬编码 40 字折行、与解析器的 `max(10, 宽/15)`（gzh 为 44）不一致而压到下一图层。现在折行是渲染期按图层宽度计算的投影（`models.wrap_for_width`），`data` 只保留语义内容。
- **mock 抽取不再产生空值 stat**：任何含数字且 ≤40 字的行此前都被送进 `stat:`，而析不出数值时用 `"{行} |  | "` 占位——一句普通叙述（如"我们在 2023 年完成了三次改版…"）会渲成标签是整句、值为空的 stat 行并从正文流中消失。现在析不出数值的行回退为正文字段。

### Added

- `tests/test_extract.py`：mock 抽取的回归测试（叙述句留正文、数值行仍为 stat、产物仍可渲染）。

## [0.3.0] - 2026-10-20

### Fixed

- **`layerlong extract` 错误路径友好化**：非 UTF-8 输入此前在 extract 命令直接抛出原始 `UnicodeDecodeError` traceback（render/diff 路径的防护没有覆盖到它）；缺 `LAYERLONG_API_KEY` 时 `--model deepseek/qwen/glm` 也直接抛出原始 `RuntimeError`。现在两条路径都改为单行中文错误并以退出码 1 结束，mock 抽取行为不变。
- **图表条宽容错千分位**：`"1,280"` 这类带千分位逗号的图表值此前解析失败、按 2% 最小柱宽渲染——最大数值反而渲成最短柱（实测 `月活,1,280; 付费,982; 留存,456` 时 1,280 柱 10.6px、982 柱满宽）。现在解析前剥离千分位逗号与首尾空白，SVG 与 HTML 两条导出共用同一比例计算。

### Added

- `pyproject.toml` 声明 `[dependency-groups] dev`（pytest），`uv run pytest` 成为可复现的测试入口——此前 pytest 未声明时会落到 PATH 上其他解释器，产生环境相关的假失败。
- 开发测试入口写入 README。

## [0.2.0] - 2026-09-15

### Fixed

- **图表条宽按数据渲染**：SVG 导出此前把所有柱条画成固定 60% 宽（与数值无关，随仓示例的 62/28/10 图表会渲出三条等长柱）；HTML 导出对大于 100 的数值全部饱和为 100%。两种导出现在共用同一"相对本图最大值"的比例计算（`chart_bar_pcts`）。
- **图表层高随条目数增长**：图表图层高度此前固定 160px，超过 5 条数据时柱条会压到下一图层内容；现在高度为 `20 + 30×条数`。
- **CLI 坏输入友好报错**：`render --prev` / `diff` / JSON 输入损坏或非 UTF-8 时不再抛出原始 traceback，改为单行中文错误并以退出码 1 结束。
- **CSV 文档标题**：无显式标题的 CSV 此前把首列列头名（如 `label`）当作文档标题；现在库调用回退为 `Untitled`，CLI 路径使用输入文件名。
- **Web 预览补全 m3 diff 闭环**：预览页记住上一次渲染的 markdown，再次渲染时高亮变化图层并在状态行列出变化图层 ID——"粘贴 → 改一数 → 看到 diff → 导出 PNG"全程无需 CLI；PNG 导出始终使用不带高亮的干净 SVG。
- **Web 预览可在全新安装下运行**：starlette 表单解析需要 `python-multipart`，此前未声明依赖导致 `POST /render` 在全新安装下直接报错；现已加入依赖。
- **新增 `layerlong serve`**：实现 web 模块文档承诺的本地预览入口（`--host` / `--port`），此前文档有、命令无。

### Added

- `CHANGELOG.md`（本文件）。
- 版本一致性测试：`VERSION` / `pyproject.toml` / `__version__` / `web/site.json content_version` / CHANGELOG / FastAPI app 版本保持同步，防止未来 bump 漏改任何一处。

## [0.1.0]

首个发布：LayerDoc 数据模型、markdown/CSV 解析、分层 SVG/HTML 渲染、per-layer diff（只重渲变化图层）、mock 抽取与可选国产模型（DeepSeek/Qwen/GLM）抽取、FastAPI 预览页与浏览器侧 PNG 导出。

[Unreleased]: https://github.com/SuperMarioYL/layerlong/compare/v0.5.0...HEAD
[0.1.0]: https://github.com/SuperMarioYL/layerlong/releases/tag/v0.1.0
[0.2.0]: https://github.com/SuperMarioYL/layerlong/releases/tag/v0.2.0
[0.3.0]: https://github.com/SuperMarioYL/layerlong/releases/tag/v0.3.0
[0.4.0]: https://github.com/SuperMarioYL/layerlong/releases/tag/v0.4.0
[0.5.0]: https://github.com/SuperMarioYL/layerlong/releases/tag/v0.5.0
