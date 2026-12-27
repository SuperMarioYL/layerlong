"""Web 预览 per-layer diff 的回归测试（v0.2.0 fix-web-preview-per-layer-diff）。

修复前：/render 只接受 markdown+platform，预览页无法展示 diff（m3 的
"改一数 → 看到 diff" 闭环只能在 CLI 完成）；且 starlette 表单解析需要的
python-multipart 未声明，全新安装下 POST /render 直接 AssertionError。
"""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from click.testing import CliRunner

try:
    from fastapi.testclient import TestClient
except ImportError:  # 防御：HTTP 客户端缺席时跳过路由级测试
    TestClient = None

from layerlong.cli import cli
from layerlong.web import app, build_render_response

SAMPLE = """# 2024 增长复盘
## 关键指标
stat: 月活用户 | 1280 | 万
stat: 增长率 | 23.5 | %
stat: 留存率 | 68 | %
---
> 数据来源：内部统计
"""
SAMPLE_CHANGED = SAMPLE.replace("23.5", "31.2")


class TestBuildRenderResponse(unittest.TestCase):
    def test_no_prev_renders_clean(self):
        r = build_render_response(SAMPLE)
        self.assertEqual(r["changed_ids"], [])
        self.assertNotIn("svg_diff", r)
        self.assertNotIn("diff-highlight", r["svg"])
        self.assertEqual(r["layer_count"], 7)
        self.assertEqual(r["title"], "2024 增长复盘")

    def test_prev_highlights_exactly_changed_layers(self):
        r = build_render_response(SAMPLE_CHANGED, platform="gzh", prev_markdown=SAMPLE)
        self.assertEqual(r["changed_ids"], ["stat-1"])
        self.assertEqual(r["n_changed"], 1)
        # 干净 SVG 永远不带高亮（PNG 导出用）；高亮只在 svg_diff。
        self.assertEqual(r["svg"].count("diff-highlight"), 0)
        self.assertEqual(r["svg_diff"].count("diff-highlight"), 1)
        self.assertIn("1 /", r["html"])  # diff 横幅
        self.assertIn('id="stat-1"', r["svg_diff"])

    def test_identical_prev_reports_no_change(self):
        r = build_render_response(SAMPLE, prev_markdown=SAMPLE)
        self.assertEqual(r["changed_ids"], [])
        self.assertEqual(r["svg_diff"].count("diff-highlight"), 0)

    def test_unknown_platform_falls_back_to_gzh(self):
        r = build_render_response(SAMPLE, platform="bogus")
        self.assertEqual(r["canvas"]["w"], 750.0)  # gzh 预设宽

    def test_removal_reports_union_denominator(self):
        # v0.5.0 m3 回归：响应曾只带 layer_count，删除图层时预览状态显示 "3 / 1"。
        prev = "# T\n\nstat: a | 1 | x\n\nstat: b | 2 | y\n\nstat: c | 3 | z\n"
        r = build_render_response("# T\n", prev_markdown=prev)
        self.assertEqual(r["layer_count"], 1)
        self.assertEqual(r["changed_ids"], ["stat-0", "stat-1", "stat-2"])
        self.assertEqual(r["n_changed"], 3)
        self.assertEqual(r["n_total"], 4)
        self.assertIn("3 / 4 图层变化", r["html"])


@unittest.skipUnless(TestClient is not None, "fastapi TestClient HTTP stack unavailable")
class TestRenderRoute(unittest.TestCase):
    """路由级验证（含 python-multipart 表单解析——修复前在此断言失败）。"""

    def test_route_full_diff_flow(self):
        client = TestClient(app)
        r1 = client.post("/render", data={"markdown": SAMPLE, "platform": "gzh"})
        self.assertEqual(r1.status_code, 200, r1.text)
        d1 = r1.json()
        self.assertEqual(d1["changed_ids"], [])
        self.assertNotIn("svg_diff", d1)

        r2 = client.post(
            "/render",
            data={"markdown": SAMPLE_CHANGED, "platform": "gzh", "prev_markdown": SAMPLE},
        )
        self.assertEqual(r2.status_code, 200, r2.text)
        d2 = r2.json()
        self.assertEqual(d2["changed_ids"], ["stat-1"])
        self.assertIn("diff-highlight", d2["svg_diff"])
        self.assertNotIn("diff-highlight", d2["svg"])

    def test_health(self):
        client = TestClient(app)
        self.assertEqual(client.get("/health").json(), {"status": "ok"})


class TestServeCommand(unittest.TestCase):
    def test_serve_is_listed_and_documented(self):
        runner = CliRunner()
        help_text = runner.invoke(cli, ["--help"]).output
        self.assertIn("serve", help_text)
        # 不真正起服务器，只验证选项解析。
        serve_help = runner.invoke(cli, ["serve", "--help"]).output
        self.assertIn("--host", serve_help)
        self.assertIn("--port", serve_help)


_PREVIEW_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
const responses = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const els = {};
function el(id) {
  if (!els[id]) {
    els[id] = {
      id, value: '', textContent: '', innerHTML: '', style: {}, listeners: {},
      addEventListener(ev, fn) { this.listeners[ev] = fn; },
    };
  }
  return els[id];
}
el('markdown').value = '# T\nstat: a | 1 | x\n';
el('platform').value = 'gzh';
const calls = [];
let i = 0;
function fetch(url, opts) {
  calls.push(opts.body.toString());
  const data = responses[Math.min(i, responses.length - 1)];
  i += 1;
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(data) });
}
const ctx = {
  document: { getElementById: el },
  fetch,
  URLSearchParams,
  Blob: class {},
  URL: { createObjectURL() { return 'blob:x'; }, revokeObjectURL() {} },
  Image: class {},
  console,
};
vm.runInNewContext(src, ctx);
function tick() { return new Promise((r) => setTimeout(r, 10)); }
(async () => {
  await tick();
  el('markdown').value = '# T\n';
  el('render-btn').listeners['click']();
  await tick();
  console.log(JSON.stringify({
    status: el('status').textContent,
    meta: el('meta').textContent,
    calls,
  }));
})();
"""

_NODE = shutil.which("node")
_PREVIEW_JS = Path(__file__).resolve().parent.parent / "layerlong" / "static" / "preview.js"
_FIRST_RENDER = {
    "svg": "<svg/>",
    "html": "",
    "title": "old",
    "canvas": {"w": 750, "h": 800},
    "layer_count": 4,
    "changed_ids": [],
}


@unittest.skipUnless(_NODE, "node is required to drive the real preview.js")
class TestPreviewScript(unittest.TestCase):
    """v0.5.0 m3 回归：真正驱动 preview.js，验证分母来自 n_total 且回落正确。"""

    def _drive(self, second_response):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            harness = tmp / "harness.js"
            harness.write_text(_PREVIEW_HARNESS, encoding="utf-8")
            responses = tmp / "responses.json"
            responses.write_text(
                json.dumps([_FIRST_RENDER, second_response], ensure_ascii=False),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [_NODE, str(harness), str(_PREVIEW_JS), str(responses)],
                capture_output=True,
                text=True,
                check=True,
            )
        return json.loads(proc.stdout)

    def test_status_denominator_uses_n_total(self):
        resp = build_render_response(
            "# T\n",
            prev_markdown="# T\n\nstat: a | 1 | x\n\nstat: b | 2 | y\n\nstat: c | 3 | z\n",
        )
        out = self._drive(resp)
        self.assertEqual(out["status"], "已渲染 · 3 / 4 图层变化 → stat-0, stat-1, stat-2")
        self.assertEqual(out["meta"], "T · 1 图层 · 750×800")
        self.assertIn("prev_markdown=", out["calls"][1])

    def test_falls_back_to_layer_count_without_n_total(self):
        resp = {
            "svg": "<svg/>",
            "svg_diff": "<svg/>",
            "html": "",
            "title": "T",
            "canvas": {"w": 750, "h": 800},
            "layer_count": 3,
            "changed_ids": ["stat-0"],
            "n_changed": 1,
        }
        out = self._drive(resp)
        self.assertEqual(out["status"], "已渲染 · 1 / 3 图层变化 → stat-0")

    def test_no_change_and_no_removal_keep_expected_text(self):
        no_change = {
            "svg": "<svg/>",
            "svg_diff": "<svg/>",
            "html": "",
            "title": "T",
            "canvas": {"w": 750, "h": 800},
            "layer_count": 4,
            "changed_ids": [],
            "n_changed": 0,
            "n_total": 4,
        }
        out = self._drive(no_change)
        self.assertEqual(out["status"], "已渲染 · 0 / 4 图层变化 · 无变化")
        self.assertEqual(out["meta"], "T · 4 图层 · 750×800")

        one_of_five = dict(no_change, layer_count=5, changed_ids=["stat-1"], n_changed=1, n_total=5)
        out = self._drive(one_of_five)
        self.assertEqual(out["status"], "已渲染 · 1 / 5 图层变化 → stat-1")


if __name__ == "__main__":
    unittest.main()
