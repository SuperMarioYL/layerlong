"""LayerDoc 数据模型 — 可编辑、可 diff 的分层长图文档。

每个视觉元素（标题块、数据行、标注、图表、分割线）是一个具名、可寻址的图层；
改一个数据点只影响映射到它的图层，diff 在图层粒度可见。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

LayerKind = Literal["title", "text", "stat", "chart", "annotation", "divider"]
RenderKind = Literal["svg", "html"]
Platform = Literal["gzh", "xhs"]
SourceKind = Literal["markdown", "csv", "text-extract"]


class BBox(BaseModel):
    """长图坐标空间内的一个矩形区域。"""

    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0


class Canvas(BaseModel):
    """画布尺寸（像素）。宽度由平台预设固定，高度随内容增长。"""

    w: float
    h: float


class Meta(BaseModel):
    """文档元信息：标题、目标平台、画布、标题安全区。"""

    title: str = "Untitled"
    platform: Platform = "gzh"
    canvas: Canvas
    safe_zones: list[BBox] = Field(default_factory=list)


class Layer(BaseModel):
    """一个具名、可寻址的图层。

    id 在文档内稳定唯一，diff 按 id 配对。改一个数据点只改变其映射图层的 data。
    """

    id: str
    kind: LayerKind = "text"
    bbox: BBox = Field(default_factory=BBox)
    data: dict = Field(default_factory=dict)
    render: RenderKind = "svg"


class DataSource(BaseModel):
    """数据来源记录：抽取是一次性的，产出作者拥有的已保存源。"""

    kind: SourceKind = "markdown"
    path: str = ""
    mapping: dict = Field(default_factory=dict)


class LayerDoc(BaseModel):
    """分层长图文档——layerlong 的核心原语。

    渲染器把 LayerDoc 投影成 (1) 合成 SVG（每图层一个 ``<g id>``）或
    (2) HTML 长图（每图层一个 ``<section id>``）。diff 作用于两个 LayerDoc，
    输出 per-layer 变化集，渲染器只重渲变化图层。

    layer id 是 diff 的配对键，必须唯一；加载作者手改的 saved JSON 时同样强制，
    否则 diff 会把重复 id 的图层互相覆盖、静默给出错误的配对结果。
    """

    meta: Meta
    layers: list[Layer] = Field(default_factory=list)
    sources: list[DataSource] = Field(default_factory=list)

    @model_validator(mode="after")
    def _layer_ids_are_unique(self) -> "LayerDoc":
        seen: set[str] = set()
        duplicates: list[str] = []
        for layer in self.layers:
            if layer.id in seen and layer.id not in duplicates:
                duplicates.append(layer.id)
            seen.add(layer.id)
        if duplicates:
            raise ValueError(f"图层 id 必须唯一，重复：{', '.join(duplicates)}")
        # 加载的 saved LayerDoc 可能被手改过 text/chart 数据；按语义内容重排
        # 垂直布局，避免旧的 bbox/canvas 让 SVG 裁剪或重叠（HTML 早已重排）。
        relayout_layers(self.layers, self.meta.canvas)
        return self


# 平台画布预设：公众号宽 750、小红书宽 1080（竖屏长宽比）。
# safe_zones 编码标题安全区——这是中文平台 surface 适配，非全球工具的汉化。
PLATFORM_PRESETS: dict[Platform, dict] = {
    "gzh": {
        "canvas_w": 750.0,
        "margin": 40.0,
        "title_safe": BBox(x=0, y=0, w=750, h=80),
    },
    "xhs": {
        "canvas_w": 1080.0,
        "margin": 56.0,
        "title_safe": BBox(x=0, y=0, w=1080, h=120),
    },
}


def canvas_for(platform: Platform) -> Canvas:
    """返回平台默认画布（高度占位，渲染时会按内容重算）。"""
    return Canvas(w=PLATFORM_PRESETS[platform]["canvas_w"], h=2000.0)


def wrap_text(text: str, max_chars: int) -> list[str]:
    """把文本按字符宽度折行，返回行列表。

    中文按字符计宽（无词边界），故按 max_chars 硬折；已有换行保留。
    renderer 与 parser 共用此函数，保证 bbox 高度与实际渲染行数一致。
    """
    if not text:
        return [""]
    lines: list[str] = []
    for raw in str(text).split("\n"):
        if len(raw) <= max_chars:
            lines.append(raw)
            continue
        buf = ""
        for ch in raw:
            buf += ch
            if len(buf) >= max_chars:
                lines.append(buf)
                buf = ""
        if buf:
            lines.append(buf)
    return lines or [""]


def chars_per_line(content_w: float) -> int:
    """一段内容宽度可容纳的字符数：中文按 ~15px/字计，最低 10 字/行。"""
    return max(10, int(content_w / 15))


def wrap_for_width(text: str, content_w: float) -> list[str]:
    """按图层可用的内容宽度折行。

    折行是 (文本, 宽度) 的渲染期投影：parser 用它算图层高度，SVG 渲染用它
    画 tspan——同一个规则只在这里定义一次，不写进 Layer.data。
    """
    return wrap_text(text, chars_per_line(content_w))


# 垂直排版规则：parser（新解析）与 relayout_layers（加载 saved JSON）共用，
# 避免两处各写一份高度/间距规则而分叉。
BODY_LINE_H = 26.0
BODY_H_PAD = 8.0
CHART_H_PAD = 20.0
CHART_ROW_H = 30.0
CANVAS_FOOTER_PAD = 40.0
MIN_CANVAS_H = 800.0

LAYER_GAPS: dict[str, float] = {
    "title": 18.0,
    "section": 16.0,
    "body": 14.0,
    "stat": 10.0,
    "divider": 14.0,
    "annotation": 14.0,
    "chart": 16.0,
}


def layer_gap(kind: str, data: dict | None = None) -> float:
    """某类图层之后到下一图层起点的间距。"""
    if kind == "text":
        role = (data or {}).get("role")
        return LAYER_GAPS["section"] if role == "section" else LAYER_GAPS["body"]
    return LAYER_GAPS.get(kind, LAYER_GAPS["body"])


def derived_layer_height(layer: Layer) -> float | None:
    """从语义内容推导图层高度；无推导规则的种类返回 None（保留存储高度）。"""
    if layer.kind == "text" and layer.data.get("role") != "section":
        lines = wrap_for_width(str(layer.data.get("text", "")), layer.bbox.w)
        return BODY_LINE_H * len(lines) + BODY_H_PAD
    if layer.kind == "chart":
        bars = layer.data.get("values") or []
        if bars:
            return CHART_H_PAD + CHART_ROW_H * len(bars)
    return None


def relayout_layers(layers: list[Layer], canvas: Canvas) -> None:
    """按语义内容重排垂直布局：当前层改高，后续图层与画布顺延。

    saved LayerDoc 被手改 text/chart 数据后，存储的 bbox.h 与后续 y 已过期；
    这里用与 parse_markdown 相同的规则重算一份，使 SVG 与 HTML 一致。
    """
    shift = 0.0
    for layer in layers:
        layer.bbox.y += shift
        new_h = derived_layer_height(layer)
        if new_h is not None:
            shift += new_h - layer.bbox.h
            layer.bbox.h = new_h
    if layers:
        last = layers[-1]
        canvas.h = max(
            last.bbox.y
            + last.bbox.h
            + layer_gap(last.kind, last.data)
            + CANVAS_FOOTER_PAD,
            MIN_CANVAS_H,
        )
