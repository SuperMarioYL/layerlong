[English](./README.en.md) · [Website](https://layerlong.lei6393.com) · [GitHub](https://github.com/SuperMarioYL/layerlong)

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/hero-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/hero-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/hero-dark.svg">
  <img src="./assets/presentation/hero-light.svg" width="960" alt="Hero diagram">
</picture>

# layerlong

**逐图层检查信息长图的变化。**

layerlong 用结构化 LayerDoc 保存信息长图，并导出可编辑 SVG、HTML 与 JSON 源文件。

<p>
  <a href="https://github.com/SuperMarioYL/layerlong/releases"><img src="https://img.shields.io/github/v/release/SuperMarioYL/layerlong" alt="release"></a>
  <a href="https://github.com/SuperMarioYL/layerlong/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/SuperMarioYL/layerlong/ci.yml?branch=main&label=CI" alt="CI"></a>
  <img src="https://img.shields.io/badge/license-MIT-blue" alt="license">
  <img src="https://img.shields.io/badge/python-3.12%2B-blue" alt="python">
</p>

## 为什么需要它

指标更新时，扁平图片难以指出具体改了哪里。稳定图层 ID 让你比较语义内容，并保留下一次修改所需的源文件。

- **保留可编辑源** — 图片导出后仍保留 LayerDoc JSON。
- **按图层比较** — 变化对应图层 ID 与内容。
- **导出矢量与 HTML** — 同一文档可生成 SVG 与 HTML。

## 架构

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/architecture-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/architecture-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/architecture-dark.svg">
  <img src="./assets/presentation/architecture-light.svg" width="960" alt="Architecture diagram">
</picture>

Markdown 与 CSV 解析器生成 LayerDoc；渲染器为全部图层写出 SVG 和 HTML。diff_docs 按 ID 配对并比较 kind/data，差异视图高亮变化层。当前 CLI 会重新生成完整文件，并未缓存仅有变化的渲染工作。

| 组件 | 职责 |
| --- | --- |
| `Input parser` | layerlong/parser.py |
| `LayerDoc` | layerlong/models.py |
| `Layer diff` | layerlong/diff.py |
| `SVG / HTML` | layerlong/renderer.py |

## 安装与快速上手

使用仓库清单指定的运行时版本构建，并在仓库根目录运行示例。

```bash
git clone https://github.com/SuperMarioYL/layerlong.git
cd layerlong
uv venv .venv
uv pip install --python .venv/bin/python -e .
source .venv/bin/activate
```

把随仓增长率从 23.5 改为 31.2，计算图层差异，并在内存中生成 SVG。

```bash
.venv/bin/python examples/presentation-demo.py
```

## 实际运行示例

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/process-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/process-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/process-dark.svg">
  <img src="./assets/presentation/process-light.svg" width="960" alt="Process diagram">
</picture>

<p align="center">
  <img src="./assets/demo.svg" width="880" alt="演示：扁平 PNG 整张重画 vs 分层 SVG 只重渲一层">
</p>

记录的运行结果标出变化的语义图层，其余图层保持不变。

```text
{
  "layers": 11,
  "changed_ids": [
    "stat-1"
  ],
  "unchanged": 10,
  "svg_produced": true
}
```

完整命令与输出保存在 [docs/demo-results.json](./docs/demo-results.json). 输入和复现代码均随仓提供。

## 用法

CLI 提供以下操作。示例之外的命令需要替换成你的文件路径或标识。

```bash
layerlong render examples/sample.md -o out/
layerlong render data.csv -o out/ --platform xhs
layerlong diff previous.json current.json
layerlong extract text.txt -o out/ --model mock
```

## 配置

render 接受 Markdown、CSV 与 LayerDoc JSON。--platform 选择 gzh 或 xhs，--out 指定输出目录，--prev 添加差异 HTML。extract 默认 mock；在线抽取需要对应提供方配置。

图层 ID 在文档内唯一：第一个 `# ` 标题是 `title`，后续标题为 `title-1`、`title-2`…；加载 ID 重复的 LayerDoc 会直接报错，不会给出错误的 diff。正文折行在渲染时按图层宽度计算，`Layer.data` 只保存语义内容——手改 saved JSON 的文本后重新渲染即生效，SVG 与 HTML 显示一致。变化摘要的分母是两个版本的图层并集，删除图层显示如 `3 / 4 图层变化`。

`render --prev` 先读取并校验前一版再写输出，因此 `--prev out/long.json` 比较的是改写前的旧版；输入或 `--prev` 无效时既有输出保持不变，成功渲染把输出作为一致集合提交，没有 `--prev` 时移除旧的 `long.diff.html`。加载手改过的 saved LayerDoc 时，正文与图表高度按内容重排并顺延后续图层，SVG 与 HTML 保持一致。带 UTF-8 BOM 的 Markdown、CSV 与 JSON 输入与纯 UTF-8 等价。Web 预览的变化摘要同样使用两版图层并集作为分母。mock 抽取按完整数值 token 识别千分位、负号与全角数字，无法识别数值的行保留为正文；在线模型返回空内容或上游报错时以单行中文错误退出（客户端 60 秒超时、最多重试 1 次）。

## 集成与职责分工

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/integrations-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/integrations-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/integrations-dark.svg">
  <img src="./assets/presentation/integrations-light.svg" width="960" alt="Integrations diagram">
</picture>

以下路径已有源码实现。按任务选择输入，并把生成的结果与项目一起保存。

| 路径 | 已实现职责 |
| --- | --- |
| Markdown / CSV | Structured infographic input |
| LayerDoc JSON | Saved editable source |
| SVG / HTML | Layer-addressable exports |
| Diff HTML | Semantic change highlights |

## 限制与后续方向

- 仅坐标变化（含折行）不计为语义变化；diff 比较图层 kind 与 data。
- 当前 CLI 重写完整输出并以一致集合提交。较少的变化图层不代表已实现增量渲染加速。
- 示例使用确定性解析，不验证可选模型抽取。mock 抽取把析不出数值的行留作正文，不会生成空值 stat。

真正的增量渲染与更多导出验证是后续方向。编辑时保留 LayerDoc，便于比较明确的结构化版本。

## 许可与贡献

许可见 [LICENSE](./LICENSE). 反馈问题时请提供最小输入、执行命令和实际输出。

开发：`uv run pytest` 运行测试套件（dev 依赖组已声明，自动进项目 venv）；或 `python -m unittest discover -s tests`。

<p align="center"><sub><a href="./LICENSE">MIT</a> © 2026 SuperMarioYL</sub></p>
