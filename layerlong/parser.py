"""markdown/CSV → LayerDoc 解析器。

支持的 markdown schema：
  ``# 标题``            → title 图层（第一个 id 为 ``title``，后续 ``title-1``…）
  ``## 分段``           → section（text 图层，role=section）
  普通行               → body（text 图层）
  ``stat: 标签 | 值 | 单位``  → stat 图层
  ``---``              → divider 图层
  ``> 标注``            → annotation 图层

图层 id 按种类顺序稳定编号（stat-0/stat-1…），故改一个值不改变结构时
id 保持稳定——这是 diff 能精确配对的前提。折行只是渲染期投影，不写进
图层 data（见 models.wrap_for_width）。
"""

from __future__ import annotations

import csv
import io

from .models import (
    BBox,
    BODY_H_PAD,
    BODY_LINE_H,
    CANVAS_FOOTER_PAD,
    CHART_H_PAD,
    CHART_ROW_H,
    Canvas,
    DataSource,
    Layer,
    LayerDoc,
    MIN_CANVAS_H,
    Meta,
    PLATFORM_PRESETS,
    Platform,
    chars_per_line,
    layer_gap,
    wrap_text,
)

# 每类图层的高度（像素）。图表高度不在此表——它随条目数增长，
# 见 parse_markdown 内 chart 分支；见 models 中的共享排版常量。
_HEIGHTS = {
    "title": 96.0,
    "section": 54.0,
    "body_line": BODY_LINE_H,
    "stat": 58.0,
    "divider": 22.0,
    "annotation": 46.0,
}


def _strip_bom(text: str) -> str:
    """只剥离文本开头的一个 UTF-8 BOM，其余内容不变。"""
    return text[1:] if text.startswith("\ufeff") else text


def _make_layer(
    lid: str, kind: str, data: dict, bbox: BBox, render: str = "svg"
) -> Layer:
    return Layer(id=lid, kind=kind, bbox=bbox, data=data, render=render)


def parse_markdown(text: str, platform: Platform = "gzh", title: str | None = None) -> LayerDoc:
    """把 markdown 文本解析为 LayerDoc，按平台画布做垂直排版。"""
    text = _strip_bom(text)
    preset = PLATFORM_PRESETS[platform]
    cw = preset["canvas_w"]
    margin = preset["margin"]
    content_w = cw - 2 * margin
    max_chars = chars_per_line(content_w)

    layers: list[Layer] = []
    counters: dict[str, int] = {}
    y = 40.0
    doc_title = title

    def next_id(kind_name: str) -> str:
        n = counters.get(kind_name, 0)
        counters[kind_name] = n + 1
        return f"{kind_name}-{n}"

    def next_title_id() -> str:
        # 主标题 id 历史上固定为 "title"（已有 saved JSON / 测试依赖它）；
        # 同一文档里后续的 `# ` 标题按 title-1、title-2… 编号，保证 id 唯一。
        n = counters.get("title", 0)
        counters["title"] = n + 1
        return "title" if n == 0 else f"title-{n}"

    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue

        if stripped.startswith("# ") and not stripped.startswith("## "):
            t = stripped[2:].strip()
            if doc_title is None:
                doc_title = t
            h = _HEIGHTS["title"]
            layers.append(
                _make_layer(next_title_id(), "title", {"text": t}, BBox(x=margin, y=y, w=content_w, h=h))
            )
            y += h + layer_gap("title")
        elif stripped.startswith("## "):
            t = stripped[3:].strip()
            h = _HEIGHTS["section"]
            layers.append(
                _make_layer(
                    next_id("section"), "text",
                    {"text": t, "role": "section"}, BBox(x=margin, y=y, w=content_w, h=h),
                )
            )
            y += h + layer_gap("text", {"role": "section"})
        elif stripped == "---":
            h = _HEIGHTS["divider"]
            layers.append(
                _make_layer(next_id("divider"), "divider", {}, BBox(x=margin, y=y, w=content_w, h=h))
            )
            y += h + layer_gap("divider")
        elif stripped.startswith("> "):
            t = stripped[2:].strip()
            h = _HEIGHTS["annotation"]
            layers.append(
                _make_layer(
                    next_id("annotation"), "annotation", {"text": t},
                    BBox(x=margin, y=y, w=content_w, h=h),
                )
            )
            y += h + layer_gap("annotation")
        elif stripped.lower().startswith("stat:"):
            data = _parse_stat(stripped[5:].strip())
            h = _HEIGHTS["stat"]
            layers.append(
                _make_layer(next_id("stat"), "stat", data, BBox(x=margin, y=y, w=content_w, h=h))
            )
            y += h + layer_gap("stat")
        elif stripped.lower().startswith("chart:"):
            data = _parse_chart(stripped[6:].strip())
            bars = data.get("values", [])
            # 高度 = 顶部 10 + 每条 30 + 底部 10，与模板的绘制节奏（y+10+30*i、
            # 条高 16）一致；空图表按正文行高占位。
            h = (CHART_H_PAD + CHART_ROW_H * len(bars)) if bars else _HEIGHTS["body_line"]
            layers.append(
                _make_layer(next_id("chart"), "chart", data, BBox(x=margin, y=y, w=content_w, h=h))
            )
            y += h + layer_gap("chart")
        else:
            lines = wrap_text(stripped, max_chars)
            h = BODY_LINE_H * len(lines) + BODY_H_PAD
            layers.append(
                _make_layer(
                    next_id("text"), "text", {"text": stripped},
                    BBox(x=margin, y=y, w=content_w, h=h),
                )
            )
            y += h + layer_gap("text")

    total_h = max(y + CANVAS_FOOTER_PAD, MIN_CANVAS_H)
    meta = Meta(
        title=doc_title or "Untitled",
        platform=platform,
        canvas=Canvas(w=cw, h=total_h),
        safe_zones=[preset["title_safe"]],
    )
    return LayerDoc(
        meta=meta,
        layers=layers,
        sources=[DataSource(kind="markdown", path="", mapping={})],
    )


def _parse_stat(rest: str) -> dict:
    """解析 ``标签 | 值 | 单位``（单位可省）。"""
    parts = [p.strip() for p in rest.split("|")]
    label = parts[0] if parts else ""
    value = parts[1] if len(parts) > 1 else ""
    unit = parts[2] if len(parts) > 2 else ""
    return {"label": label, "value": value, "unit": unit}


def _parse_chart(rest: str) -> dict:
    """解析 ``标签,值; 标签,值; ...`` 为柱状图数据。"""
    bars = []
    for item in rest.split(";"):
        item = item.strip()
        if not item:
            continue
        if "," in item:
            lab, val = item.split(",", 1)
            bars.append({"label": lab.strip(), "value": val.strip()})
        else:
            bars.append({"label": str(len(bars)), "value": item})
    return {"values": bars}


def parse_csv(text: str, platform: Platform = "gzh", title: str | None = None) -> LayerDoc:
    """把 CSV 解析为 LayerDoc：首行为表头，后续每行一个 stat 图层。"""
    text = _strip_bom(text)
    preset = PLATFORM_PRESETS[platform]
    cw = preset["canvas_w"]
    margin = preset["margin"]
    content_w = cw - 2 * margin

    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return parse_markdown("# 空文档\n", platform=platform, title=title)

    header = [c.strip() for c in rows[0]]
    # 期望列: label, value, unit（按表头名匹配，缺失则按位置）。
    def col(name: str, fallback: int) -> int:
        if name in header:
            return header.index(name)
        return fallback if fallback < len(header) else fallback

    li, vi, ui = col("label", 0), col("value", 1), col("unit", 2)
    # CSV 无内嵌标题：不拿首列列头名（如 "label"）当文档标题。
    doc_title = title or "Untitled"

    layers: list[Layer] = []
    y = 40.0
    for i, row in enumerate(rows[1:]):
        label = row[li].strip() if li < len(row) else ""
        value = row[vi].strip() if vi < len(row) else ""
        unit = row[ui].strip() if ui < len(row) else ""
        # 标题行（首列空、值非空）当 section。
        if not label and value:
            layers.append(
                _make_layer(
                    f"section-{i}", "text", {"text": value, "role": "section"},
                    BBox(x=margin, y=y, w=content_w, h=_HEIGHTS["section"]),
                )
            )
            y += _HEIGHTS["section"] + layer_gap("text", {"role": "section"})
            continue
        layers.append(
            _make_layer(
                f"stat-{i}", "stat", {"label": label, "value": value, "unit": unit},
                BBox(x=margin, y=y, w=content_w, h=_HEIGHTS["stat"]),
            )
        )
        y += _HEIGHTS["stat"] + layer_gap("stat")

    total_h = max(y + CANVAS_FOOTER_PAD, MIN_CANVAS_H)
    meta = Meta(
        title=doc_title or "Untitled",
        platform=platform,
        canvas=Canvas(w=cw, h=total_h),
        safe_zones=[preset["title_safe"]],
    )
    return LayerDoc(
        meta=meta,
        layers=layers,
        sources=[DataSource(kind="csv", path="", mapping={})],
    )
