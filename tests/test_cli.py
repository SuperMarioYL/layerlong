"""CLI 输入加载的回归测试（v0.2.0 fix-cli-input-loading）。

修复前：坏 JSON 输入（render --prev / diff / *.json 输入）直接抛出 pydantic
原始 traceback；无显式标题的 CSV 把首列列头名（"label"）当文档标题。
全部用 click.testing.CliRunner 进程内运行，不起子进程。
"""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from click.testing import CliRunner

from layerlong.cli import cli
from layerlong.extract import _heuristic_stat, extract_mock
from layerlong.parser import parse_csv

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "examples" / "sample.md"
CSV_TEXT = "label,value,unit\n月活用户,1280,万\n增长率,23.5,%\n"


class TestCliBadInput(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def _bad_json(self) -> Path:
        p = self.tmpdir / "bad.json"
        p.write_text("not json", encoding="utf-8")
        return p

    def test_render_prev_bad_json_is_friendly_error(self):
        out = self.tmpdir / "out1"
        r = self.runner.invoke(
            cli, ["render", str(SAMPLE), "--prev", str(self._bad_json()), "-o", str(out)]
        )
        self.assertEqual(r.exit_code, 1)
        self.assertIn("无法加载", r.output)
        self.assertNotIn("Traceback", r.output)
        self.assertNotIn("ValidationError", r.output)

    def test_render_bad_input_json_is_friendly_error(self):
        r = self.runner.invoke(cli, ["render", str(self._bad_json()), "-o", str(self.tmpdir / "out2")])
        self.assertEqual(r.exit_code, 1)
        self.assertIn("无法加载", r.output)
        self.assertNotIn("Traceback", r.output)

    def test_diff_bad_json_is_friendly_error(self):
        good = self.tmpdir / "good.json"
        r0 = self.runner.invoke(cli, ["render", str(SAMPLE), "-o", str(self.tmpdir / "out3")])
        self.assertEqual(r0.exit_code, 0)
        good.write_text((self.tmpdir / "out3" / "long.json").read_text(encoding="utf-8"), encoding="utf-8")
        r = self.runner.invoke(cli, ["diff", str(self._bad_json()), str(good)])
        self.assertEqual(r.exit_code, 1)
        self.assertIn("无法加载", r.output)
        self.assertNotIn("Traceback", r.output)


class TestCliExtractErrors(unittest.TestCase):
    """v0.3.0 fix-1 回归：extract 的非 UTF-8 输入与缺 API key 不抛原始 traceback。

    CliRunner 会吞异常：友好报错路径的 exception 是 SystemExit(1)，而原始
    traceback 会留下 UnicodeDecodeError/RuntimeError 等原类型——断言"exception
    为 None 或 SystemExit"即可区分两种情况，不会空转通过。
    """

    def setUp(self):
        self.runner = CliRunner()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        os.environ.pop("LAYERLONG_API_KEY", None)
        os.environ.pop("API_KEY", None)

    def _assert_friendly_error(self, r):
        self.assertEqual(r.exit_code, 1)
        self.assertTrue(
            r.exception is None or isinstance(r.exception, SystemExit),
            f"原始异常未被 Click 转换：{r.exception!r}",
        )
        self.assertNotIn("Traceback", r.output)

    def test_extract_non_utf8_input_is_friendly_error(self):
        # 修复前：GBK 编码输入在 cli.py extract_cmd 的裸 read_text 处抛
        # UnicodeDecodeError 原始 traceback（render/diff 路径有 _read_text 防护，extract 没有）。
        gbk = self.tmpdir / "notes.txt"
        gbk.write_bytes("月活用户 1280万".encode("gb2312"))
        r = self.runner.invoke(cli, ["extract", str(gbk), "-o", str(self.tmpdir / "o1")])
        self._assert_friendly_error(r)
        self.assertIn("无法读取", r.output)

    def test_extract_missing_api_key_is_friendly_error(self):
        # 修复前：--model glm 无 key 时 extract_model 的 RuntimeError 裸抛。
        plain = self.tmpdir / "notes2.txt"
        plain.write_text("月活用户 1280万\n", encoding="utf-8")
        r = self.runner.invoke(
            cli, ["extract", str(plain), "--model", "glm", "-o", str(self.tmpdir / "o2")]
        )
        self._assert_friendly_error(r)
        self.assertIn("LAYERLONG_API_KEY", r.output)

    def test_extract_mock_happy_path_unchanged(self):
        plain = self.tmpdir / "notes3.txt"
        plain.write_text("2024 增长复盘\n月活用户 1280万\n", encoding="utf-8")
        out = self.tmpdir / "o3"
        r = self.runner.invoke(cli, ["extract", str(plain), "-o", str(out)])
        self.assertEqual(r.exit_code, 0, r.output)
        self.assertIsNone(r.exception)
        self.assertTrue((out / "long.json").exists())


class TestCliHappyPath(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_render_writes_outputs_and_diff_self_is_zero(self):
        out = self.tmpdir / "out"
        r = self.runner.invoke(cli, ["render", str(SAMPLE), "-o", str(out)])
        self.assertEqual(r.exit_code, 0, r.output)
        for name in ("long.json", "long.svg", "long.html"):
            self.assertTrue((out / name).exists(), name)

        r2 = self.runner.invoke(cli, ["diff", str(out / "long.json"), str(out / "long.json")])
        self.assertEqual(r2.exit_code, 0, r2.output)
        self.assertIn("0 /", r2.output)

    def test_render_csv_titles_document_with_filename(self):
        csv_path = self.tmpdir / "数据表.csv"
        csv_path.write_text(CSV_TEXT, encoding="utf-8")
        out = self.tmpdir / "out"
        r = self.runner.invoke(cli, ["render", str(csv_path), "-o", str(out)])
        self.assertEqual(r.exit_code, 0, r.output)
        meta = json.loads((out / "long.json").read_text(encoding="utf-8"))["meta"]
        self.assertEqual(meta["title"], "数据表")  # 修复前是首列列头 "label"

    def test_parse_csv_without_title_is_untitled(self):
        doc = parse_csv(CSV_TEXT)
        self.assertEqual(doc.meta.title, "Untitled")  # 修复前是 "label"


class TestHeuristicStatNumericToken(unittest.TestCase):
    """v0.5.0 m5 回归：数值按完整 token 解析，不把千分位/符号/全角拆成标签与值。"""

    def test_thousands_separator_keeps_whole_value(self):
        self.assertEqual(_heuristic_stat("月活 1,280万"), "月活 | 1280 | 万")
        doc = extract_mock("2024 增长复盘\n月活 1,280万\n")
        stat = next(layer for layer in doc.layers if layer.kind == "stat")
        self.assertEqual(stat.data, {"label": "月活", "value": "1280", "unit": "万"})

    def test_signed_value_keeps_sign(self):
        self.assertEqual(_heuristic_stat("净利 -23.5%"), "净利 | -23.5 | %")

    def test_fullwidth_digits_and_decimal_are_normalized(self):
        self.assertEqual(_heuristic_stat("增长率 ２３．５％"), "增长率 | 23.5 | ％")

    def test_plain_ascii_numeric_unchanged(self):
        self.assertEqual(_heuristic_stat("月活 1280万"), "月活 | 1280 | 万")

    def test_no_complete_numeric_token_returns_none(self):
        self.assertIsNone(_heuristic_stat("版本 1.2.3"))
        self.assertIsNone(_heuristic_stat("月活 1,28"))
        self.assertIsNone(_heuristic_stat("一句普通叙述 2023 年。"))


class _Message:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content):
        self.message = _Message(content)


class _Response:
    def __init__(self, choices):
        self.choices = choices


class _FakeClientFactory:
    """记录 OpenAI(...) 与 chat.completions.create(...) 参数的测试替身。"""

    def __init__(self, choices=None, error=None):
        self.choices = choices or []
        self.error = error
        self.init_kwargs = {}
        self.create_kwargs = {}

    def __call__(self, **kwargs):
        self.init_kwargs = kwargs
        factory = self

        class _Chat:
            def __init__(self):
                self.completions = self

            def create(self, **call_kwargs):
                factory.create_kwargs = call_kwargs
                if factory.error is not None:
                    raise factory.error
                return _Response(factory.choices)

        class _Client:
            def __init__(self):
                self.chat = _Chat()

        return _Client()


def _http_error(cls, status, message):
    try:
        import httpx as hx
    except ImportError:
        import httpx2 as hx
    req = hx.Request("POST", "http://127.0.0.1")
    return cls(message, response=hx.Response(status, request=req), body=None)


class _AuthFailHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = b'{"error": {"message": "invalid api key", "type": "authentication_error"}}'
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class TestExtractEmptyResponse(unittest.TestCase):
    """v0.5.0 m6 回归：空/空白响应与空 choices 都算抽取失败。"""

    def setUp(self):
        self.runner = CliRunner()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.notes = self.tmpdir / "notes.txt"
        self.notes.write_text("# 2024 增长复盘\n月活用户 1280万\n", encoding="utf-8")

    def _invoke(self, fake, out):
        with mock.patch("openai.OpenAI", side_effect=fake), mock.patch.dict(
            os.environ, {"LAYERLONG_API_KEY": "sk-test"}
        ):
            return self.runner.invoke(
                cli,
                ["extract", str(self.notes), "--model", "deepseek", "-o", str(out)],
            )

    def _assert_failed_without_output(self, content_or_choices, name):
        out = self.tmpdir / name
        if isinstance(content_or_choices, list):
            fake = _FakeClientFactory(choices=content_or_choices)
        else:
            fake = _FakeClientFactory(choices=[_Choice(content_or_choices)])
        r = self._invoke(fake, out)
        self.assertEqual(r.exit_code, 1)
        self.assertTrue(r.exception is None or isinstance(r.exception, SystemExit))
        self.assertIn("抽取失败", r.output)
        self.assertNotIn("Traceback", r.output)
        self.assertTrue(len([line for line in r.output.splitlines() if line.strip()]) == 1)
        self.assertFalse((out / "long.json").exists())

    def test_none_content_is_failure(self):
        self._assert_failed_without_output(None, "none")

    def test_whitespace_content_is_failure(self):
        self._assert_failed_without_output("  \n\t\n", "blank")

    def test_empty_choices_is_failure(self):
        self._assert_failed_without_output([], "empty")

    def test_valid_content_control(self):
        out = self.tmpdir / "ok"
        fake = _FakeClientFactory(choices=[_Choice("# 2024 增长复盘\n月活用户 1280万\n")])
        r = self._invoke(fake, out)
        self.assertEqual(r.exit_code, 0, r.output)
        self.assertIn("已抽取（deepseek）", r.output)
        data = json.loads((out / "long.json").read_text(encoding="utf-8"))
        self.assertEqual(data["meta"]["title"], "2024 增长复盘")
        self.assertEqual(len(data["layers"]), 2)


class TestExtractUpstreamErrors(unittest.TestCase):
    """v0.5.0 m7 回归：上游异常转成单行中文错误，客户端超时与重试有上界。"""

    def setUp(self):
        self.runner = CliRunner()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.notes = self.tmpdir / "notes.txt"
        self.notes.write_text("2024 增长复盘\n月活用户 1280万\n", encoding="utf-8")

    def _invoke(self, out, fake=None, env_key="sk-test"):
        patches = [mock.patch.dict(os.environ, {"LAYERLONG_API_KEY": env_key})]
        if fake is not None:
            patches.append(mock.patch("openai.OpenAI", side_effect=fake))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return self.runner.invoke(
            cli,
            ["extract", str(self.notes), "--model", "deepseek", "-o", str(out)],
        )

    def _assert_friendly_error(self, r):
        self.assertEqual(r.exit_code, 1)
        self.assertTrue(r.exception is None or isinstance(r.exception, SystemExit))
        self.assertIn("抽取失败", r.output)
        self.assertNotIn("Traceback", r.output)
        self.assertNotIn("AuthenticationError", r.output)
        self.assertNotIn("RateLimitError", r.output)
        self.assertEqual(len([line for line in r.output.splitlines() if line.strip()]), 1)

    def test_connection_and_timeout_errors_are_translated(self):
        import openai

        for name, err in [
            ("conn", openai.APIConnectionError(request=object())),
            ("timeout", openai.APITimeoutError(request=object())),
        ]:
            with self.subTest(name=name):
                r = self._invoke(self.tmpdir / name, _FakeClientFactory(error=err))
                self._assert_friendly_error(r)

    def test_rate_limit_error_is_translated(self):
        import openai

        err = _http_error(openai.RateLimitError, 429, "rate limited")
        r = self._invoke(self.tmpdir / "rate", _FakeClientFactory(error=err))
        self._assert_friendly_error(r)

    def test_client_has_bounded_timeout_and_retries(self):
        fake = _FakeClientFactory(choices=[_Choice("# 标题\n正文\n")])
        out = self.tmpdir / "bounded"
        r = self._invoke(out, fake)
        self.assertEqual(r.exit_code, 0, r.output)
        self.assertIn("timeout", fake.init_kwargs)
        self.assertLessEqual(fake.init_kwargs["timeout"], 60.0)
        self.assertLessEqual(fake.init_kwargs["max_retries"], 1)

    def test_local_401_endpoint_is_friendly_error(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _AuthFailHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        from layerlong import extract as extract_module

        with mock.patch.dict(
            extract_module.MODEL_ENDPOINTS,
            {"deepseek": (base_url, "deepseek-chat")},
        ):
            r = self._invoke(
                self.tmpdir / "local401",
                env_key="sk-invalid-local-fixture",
            )
        self._assert_friendly_error(r)


if __name__ == "__main__":
    unittest.main()
