import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.scoring import UnsafeSVG, render_svg_png, sanitize_svg, score_case

SAFE = '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200"><rect x="10" y="10" width="100" height="80" rx="8" style="fill:#427bd6;stroke:#172033;stroke-width:2"/><text x="20" y="140" font-size="20">Hello</text></svg>'


class ScoringTests(unittest.TestCase):
    def grade(self, text, expected, scorer="json", **response):
        return score_case({"expected": expected, "scorer": scorer}, {"text": text, **response})

    def test_json_exact_structure_and_numbers(self):
        self.assertEqual(self.grade('{"n":2.0,"ok":true}', {"n": 2, "ok": True})["status"], "passed")
        for text in ('{"n":2,"ok":1}', '{"n":2,"ok":true,"extra":0}', 'correct answer: {"n":2,"ok":true}',
                     '{"n":2,"n":99,"ok":true}', '{"n":2,"ok":true', '{"n":NaN,"ok":true}'):
            with self.subTest(text=text):
                self.assertEqual(self.grade(text, {"n": 2, "ok": True})["status"], "failed")
        self.assertEqual(self.grade('```json\n{"n":2}\n```', {"n": 2})["status"], "passed")
        self.assertEqual(self.grade('```json\n{"n":2}\n```\n```json\n{}\n```', {"n": 2})["status"], "failed")

    def test_numbers_and_sets_not_substring_matching(self):
        self.assertEqual(self.grade("7.140e1", 71.4, "number")["status"], "passed")
        for text in ("71.4 or 90", "The answer is 71.4", "171.4", "NaN", "Infinity"):
            self.assertEqual(self.grade(text, 71.4, "number")["status"], "failed")
        self.assertEqual(self.grade("[3,1,2]", [1, 2, 3], "json_set")["status"], "passed")
        for text in ("[1,1,3]", "[1,2,3,4]", "[true,2,3]"):
            self.assertEqual(self.grade(text, [1, 2, 3], "json_set")["status"], "failed")
        self.assertEqual(self.grade("[[2,3],[1,2]]", [[1, 2], [2, 3]], "json_set")["status"], "passed")
        self.assertEqual(self.grade("A but perhaps B", "A", "text_exact")["status"], "failed")

    def test_truncation_and_unfinished_tools_never_pass(self):
        for reason in ("length", "max_tokens", "max_output_tokens", "content_filter"):
            result = self.grade("42", 42, "number", finish_reason=reason)
            self.assertEqual(result["status"], "failed" if reason == "content_filter" else "truncated")
            if reason != "content_filter":
                self.assertIsNone(result["score"])
        self.assertEqual(self.grade("42", 42, "number", tool_calls=[{"name": "calculate_total"}])["status"], "failed")

    def test_safe_svg_is_artifact_but_not_visual_pass(self):
        result = self.grade(SAFE, None, "svg")
        self.assertEqual(result["status"], "review")
        self.assertIsNone(result["score"])
        self.assertIn('fill="#427bd6"', result["artifact_svg"])
        self.assertNotIn("style=", result["artifact_svg"])
        self.assertEqual(sanitize_svg(result["artifact_svg"]), result["artifact_svg"])
        self.assertEqual(self.grade("```svg\n" + SAFE + "\n```", None, "svg")["status"], "review")

    def test_unsafe_svg_vectors_rejected(self):
        vectors = [
            '<svg><script>alert(1)</script></svg>',
            '<svg onload="alert(1)"><rect/></svg>',
            '<svg><foreignObject><p>HTML</p></foreignObject></svg>',
            '<svg><image href="https://evil.test/a.png"/></svg>',
            '<svg><use href="#x"/></svg>',
            '<svg><rect fill="url(https://evil.test)"/></svg>',
            '<svg><rect style="fill:url(https://evil.test)"/></svg>',
            '<svg><style>@import "https://evil.test";</style></svg>',
            '<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///secret">]><svg><text>&x;</text></svg>',
            '<svg xmlns:x="http://www.w3.org/1999/xlink"><rect x:href="file:///secret"/></svg>',
            '<svg><animate attributeName="href" values="https://evil.test"/></svg>',
            '<svg width="10000000"><rect/></svg>',
            '<svg width="1e999"><rect/></svg>',
            '<svg><rect style="fill:red;behavior:evil"/></svg>',
            '<svg><rect style="fill:expression(alert(1))"/></svg>',
            '<svg><rect width="10"></svg>',
            '<svg>' + '<g>' * 40 + '</g>' * 40 + '</svg>',
            '<svg>' + '<rect/>' * 1001 + '</svg>',
        ]
        for svg in vectors:
            with self.subTest(svg=svg[:100]):
                result = self.grade(svg, None, "svg")
                self.assertEqual(result["status"], "failed")
                self.assertIsNone(result["artifact_svg"])

    def test_invalid_empty_and_oversize_svg(self):
        self.assertEqual(self.grade("not SVG", None, "svg")["status"], "failed")
        self.assertEqual(self.grade("<svg/>", None, "svg")["status"], "failed")
        self.assertEqual(self.grade("<svg><text>" + "a" * (256 * 1024) + "</text></svg>", None, "svg")["status"], "failed")

    def test_manual_cases_and_contract(self):
        result = self.grade("hello", None, "speed")
        self.assertEqual(set(result), {"status", "score", "max_score", "reason", "artifact_svg"})
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["max_score"], 100)

    def test_render_uses_source_string_after_sanitizing(self):
        calls = []
        fake = types.SimpleNamespace(svg_to_bytes=lambda **kwargs: calls.append(kwargs) or b"PNG-mock")
        with patch.dict(sys.modules, {"resvg_py": fake}):
            self.assertEqual(render_svg_png(SAFE), b"PNG-mock")
            self.assertEqual(set(calls[0]), {"svg_string"})
            with self.assertRaises(UnsafeSVG):
                render_svg_png('<svg><image href="https://evil.test"/></svg>')
            self.assertEqual(len(calls), 1)

    @unittest.skipUnless(importlib.util.find_spec("resvg_py"), "resvg-py is not installed; no dependencies installed by these tests")
    def test_real_resvg_optional(self):
        self.assertTrue(render_svg_png(SAFE).startswith(b"\x89PNG\r\n\x1a\n"))


class ArtworkTests(unittest.TestCase):
    QIN = {"scorer": "svg_art", "expected": {"number": 21}}

    def test_svg_art_keeps_gradients_strips_scripts_and_checks_number(self):
        text = ('思路如下。\n```svg\n<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 800 500">'
                '<defs><linearGradient id="g"><stop offset="0" stop-color="red"/></linearGradient></defs>'
                '<script>alert(1)</script><rect width="800" height="500" fill="url(#g)" onclick="x()"/>'
                '<image href="https://evil.test/a.png"/><text x="5" y="20">答案 21！</text></svg>\n```\n所以答案是 21。')
        result = score_case(self.QIN, {"text": text})
        self.assertEqual(result["status"], "review")
        art = result["artifact_svg"]
        self.assertIn("linearGradient", art)
        self.assertNotIn("script", art)
        self.assertNotIn("onclick", art)
        self.assertNotIn("evil.test", art)
        self.assertIn('width="800', art)
        self.assertIn("画中文字含 21 ✓", result["reason"])
        self.assertIn("说明里答案 21 ✓", result["reason"])
        render = render_svg_png(art, True) if importlib.util.find_spec("resvg_py") else b"\x89PNG"
        self.assertTrue(render.startswith(b"\x89PNG"))

    def test_svg_art_missing_number_and_missing_svg(self):
        result = score_case(self.QIN, {"text": '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text>27</text></svg>'})
        self.assertIn("画中文字未出现 21", result["reason"])
        self.assertEqual(score_case(self.QIN, {"text": "我画不了"})["status"], "failed")
        self.assertEqual(score_case(self.QIN, {"text": '<svg width="99999" height="10"></svg>'})["status"], "failed")

    def test_svg_art_negative_number_is_not_the_expected_number(self):
        # 期望 21 时，画中/说明里的 -21（含数学减号 −21）不能误报为含 21。
        for drawn in ("-21", "−21"):
            result = score_case(self.QIN, {"text": f'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text>{drawn}</text></svg>\n答案 {drawn}'})
            self.assertIn("画中文字未出现 21", result["reason"])
            self.assertIn("说明里未给出 21", result["reason"])
        # 减法/区间里的 21 是正数，不能被负号规则误伤。
        result = score_case(self.QIN, {"text": '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text>42-21</text></svg>\n区间 10-21'})
        self.assertIn("画中文字含 21 ✓", result["reason"])
        self.assertIn("说明里答案 21 ✓", result["reason"])

    def test_html_anim(self):
        case = {"scorer": "html_anim"}
        html = '```html\n<!DOCTYPE html><html><style>@keyframes s{to{transform:rotate(1turn)}}</style><svg><circle r="5"/></svg></html>\n```'
        result = score_case(case, {"text": html})
        self.assertEqual(result["status"], "review")
        self.assertTrue(result["artifact_html"].startswith("<!DOCTYPE html>"))
        self.assertIn("检测到动画 ✓", result["reason"])
        bare = score_case(case, {"text": '说明\n<!DOCTYPE html><html><body><svg><animate/></svg></body></html>\n完'})
        self.assertEqual(bare["status"], "review")
        self.assertTrue(bare["artifact_html"].endswith("</html>"))
        wrapped = score_case(case, {"text": '<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>'})
        self.assertIn("包装成网页", wrapped["reason"])
        self.assertIn("未检测到动画", wrapped["reason"])
        self.assertEqual(score_case(case, {"text": "<html><body>no drawing</body></html>"})["status"], "failed")


if __name__ == "__main__":
    unittest.main()
