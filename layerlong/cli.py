"""layerlong CLI — render | extract | diff | serve 薄入口。

  layerlong render input.md -o out/ [--platform gzh|xhs] [--prev prev.json]
  layerlong extract text.txt -o out/ [--model mock|deepseek|qwen|glm]
  layerlong diff prev.json curr.json
  layerlong serve [--host 127.0.0.1] [--port 8000]
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import click
from pydantic import ValidationError

from .diff import diff_docs
from .extract import extract
from .models import LayerDoc
from .parser import parse_csv, parse_markdown
from .renderer import render_diff_html, render_html, render_svg

SAMPLE_HINT = "可参考 examples/sample.md"


def _read_text(path: Path) -> str:
    """读 UTF-8 文本（剥离开头 BOM）；解码失败报单行友好错误而非 traceback。"""
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise click.ClickException(f"无法读取 {path}：文件不是 UTF-8 文本") from exc


def _load_json_doc(path: Path) -> LayerDoc:
    """加载 LayerDoc JSON；坏输入报单行错误并退出码 1，不抛原始 traceback。"""
    try:
        return LayerDoc.model_validate_json(_read_text(path))
    except ValidationError as exc:
        errors = exc.errors()
        detail = errors[0].get("msg", "invalid LayerDoc") if errors else "invalid LayerDoc"
        raise click.ClickException(f"无法加载 {path}：LayerDoc JSON 无效（{detail}）") from exc


def _load_doc(path: Path, platform: str) -> LayerDoc:
    """按扩展名加载输入为 LayerDoc。"""
    if path.suffix == ".json":
        return _load_json_doc(path)
    text = _read_text(path)
    if path.suffix == ".csv":
        # CSV 没有内嵌标题：用文件名作文档标题（parse_csv 不再拿列头名当标题）。
        return parse_csv(text, platform=platform, title=path.stem)  # type: ignore[arg-type]
    return parse_markdown(text, platform=platform)  # type: ignore[arg-type]


def _write_output_set(out: Path, outputs: dict[str, str]) -> None:
    """把一组输出文件作为一致集合写入：先全部写临时文件，再逐个 replace。"""
    out.mkdir(parents=True, exist_ok=True)
    staged: list[tuple[Path, Path]] = []
    try:
        for name, content in outputs.items():
            fd, tmp_name = tempfile.mkstemp(prefix=f".{name}.", dir=str(out))
            tmp_path = Path(tmp_name)
            staged.append((tmp_path, out / name))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
        for tmp_path, target in staged:
            os.replace(tmp_path, target)
    finally:
        for tmp_path, _ in staged:
            if tmp_path.exists():
                tmp_path.unlink()


@click.group(help="layerlong — 分层 SVG/HTML 信息长图工具。改一处数据，只重渲一层。")
@click.version_option(package_name="layerlong")
def cli() -> None:
    """layerlong 命令行入口。"""


@cli.command(help="渲染 markdown/CSV/JSON → 分层 SVG/HTML 长图。")
@click.argument("input", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("-o", "--out", "out", default="out", type=click.Path(path_type=Path), help="输出目录")
@click.option("--platform", type=click.Choice(["gzh", "xhs"]), default="gzh", help="画布预设")
@click.option("--prev", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=None, help="前一版 LayerDoc JSON，用于生成 diff")
def render(input: Path, out: Path, platform: str, prev: Path | None) -> None:
    """渲染输入为分层 SVG/HTML 长图，可选生成 per-layer diff。"""
    # 先完成全部解析、校验与内存内渲染，再触碰输出目录——坏输入或坏的
    # --prev 不会覆盖既有输出；--prev 指向 out/long.json 时也读到旧版基线。
    doc = _load_doc(input, platform)
    prev_doc = _load_json_doc(prev) if prev is not None else None
    outputs = {
        "long.json": doc.model_dump_json(indent=2),
        "long.svg": render_svg(doc),
        "long.html": render_html(doc),
    }
    report = None
    if prev_doc is not None:
        report = diff_docs(prev_doc, doc)
        outputs["long.diff.html"] = render_diff_html(doc, report)

    _write_output_set(out, outputs)

    if report is None:
        # 没有 --prev 时移除旧 diff，输出目录只描述本次渲染。
        stale = out / "long.diff.html"
        if stale.exists():
            stale.unlink()
    else:
        click.echo(
            f"diff: {report.n_changed} / {report.n_total} 图层变化，"
            f"变化图层 → {report.changed_ids or '（无）'}"
        )

    click.echo(f"已渲染 → {out}/long.svg + long.html" + (" + long.diff.html" if prev else ""))


@cli.command(help="从自由文本一次性抽取结构化草稿（默认 mock，零 API key）。")
@click.argument("input", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("-o", "--out", "out", default="out", type=click.Path(path_type=Path), help="输出目录")
@click.option("--platform", type=click.Choice(["gzh", "xhs"]), default="gzh", help="画布预设")
@click.option("--model", type=click.Choice(["mock", "deepseek", "qwen", "glm"]), default="mock", help="抽取后端")
def extract_cmd(input: Path, out: Path, platform: str, model: str) -> None:
    """把自由文本一次性抽取为 LayerDoc JSON（作者拥有的已保存源）。"""
    text = _read_text(input)
    try:
        doc = extract(text, platform=platform, model=model)  # type: ignore[arg-type]
    except RuntimeError as exc:
        # 缺 LAYERLONG_API_KEY / openai 包缺席等——单行中文报错，不抛栈。
        raise click.ClickException(f"抽取失败：{exc}") from exc
    out.mkdir(parents=True, exist_ok=True)
    (out / "long.json").write_text(doc.model_dump_json(indent=2), encoding="utf-8")
    click.echo(f"已抽取（{model}）→ {out}/long.json，用 `layerlong render` 渲染")


@cli.command(name="diff", help="比较两个 LayerDoc JSON，输出 per-layer 变化集。")
@click.argument("prev", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("curr", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def diff_cmd(prev: Path, curr: Path) -> None:
    """输出 per-layer 变化集（added/removed/changed/unchanged）。"""
    p = _load_json_doc(prev)
    c = _load_json_doc(curr)
    report = diff_docs(p, c)
    if not report.changes:
        click.echo("无图层。")
        return
    for ch in report.changes:
        click.echo(f"{ch.kind:10s}\t{ch.id}")
    click.echo(f"— {report.n_changed} / {report.n_total} 图层变化")


@cli.command(help="启动 Web 预览页（粘贴 markdown → 分层长图 → diff 高亮 → PNG 导出）。")
@click.option("--host", default="127.0.0.1", show_default=True, help="监听地址")
@click.option("--port", default=8000, show_default=True, type=int, help="监听端口")
def serve(host: str, port: int) -> None:
    """本地跑 FastAPI 预览页（uvicorn，浏览器打开 http://host:port）。"""
    import uvicorn

    uvicorn.run("layerlong.web:app", host=host, port=port, reload=False)


# 让 `layerlong extract` 而非 `layerlong extract-cmd`。
cli.add_command(extract_cmd, name="extract")


if __name__ == "__main__":  # pragma: no cover
    cli()
