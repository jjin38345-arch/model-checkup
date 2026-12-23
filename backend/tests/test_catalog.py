import base64
from collections import Counter
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.catalog import PACKS_DIR, _cached_catalog, estimate_tokens, execute_tool, get_case, load_catalog, public_catalog
from app.scoring import score_case


class CatalogTests(unittest.TestCase):
    def test_contract_and_minimum_module_counts(self):
        catalog = load_catalog()
        self.assertEqual(set(catalog), {"version", "modules", "cases"})
        self.assertEqual({m["id"] for m in catalog["modules"]}, {"ability", "fingerprint", "compatibility", "speed", "svg", "vision", "coding", "context"})
        counts = Counter(c["module"] for c in catalog["cases"])
        for name, count in {"ability": 6, "fingerprint": 1, "compatibility": 3, "speed": 1, "svg": 2, "vision": 3, "coding": 3, "context": 3}.items():
            self.assertGreaterEqual(counts[name], count)
        for entry in catalog["cases"]:
            case = get_case(entry["id"])
            for key in ("id", "title", "module", "description", "estimated_input_tokens", "max_output_tokens", "messages", "expected", "scorer"):
                self.assertIn(key, case)
        self.assertEqual(get_case("fingerprint.modeltrace")["runner_handler"], "modeltrace_bundle")

    def test_public_catalog_never_exposes_answers_or_internals(self):
        catalog = public_catalog()
        for case in catalog["cases"]:
            for key in ("expected", "scorer", "messages", "tools", "asset", "asset_sha256", "runner_handler", "generator", "requires_tool_execution"):
                self.assertNotIn(key, case)
        serialized = json.dumps(catalog)
        self.assertNotIn("K7M2Q9", serialized)
        self.assertNotIn("data:image", serialized)

    def test_classic_candy_uses_user_table_and_shape_selection(self):
        case = get_case("ability.candy")
        prompt = case["messages"][0]["content"]
        self.assertIn("圆形 7 9 8", prompt)
        self.assertIn("五角星形 7 6 4", prompt)
        self.assertNotIn("只辨形状", prompt)  # 原题原文，不给解题提示
        self.assertEqual(case["expected"], 21)
        self.assertTrue(prompt.endswith("格式为：答案：数字"))
        # 按要求最后一行写「答案：N」时以它为准，即使前面有 boxed 或假设性的别的数字
        self.assertEqual(score_case(case, {"text": "若只能随机摸，答案为 \\boxed{28}。\n\n按题意可凭手感选形状……\n答案：21"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "推导……共 21 颗。\n**答案：29颗**"})["status"], "failed")
        self.assertEqual(score_case(case, {"text": "21"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "29"})["status"], "failed")
        self.assertEqual(score_case(case, {"text": "圆形最多取 9 颗，五角星取 12 颗。\n所以最少需要取出 21 个糖果。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "苹果7颗、桃子6颗……\n**最终答案：29**"})["status"], "failed")
        self.assertEqual(score_case(case, {"text": "最少要摸出 **21 颗**。取 **9 颗圆形糖**和 **12 颗五角星形糖**，就能保证配成一对。\n\n圆形西瓜味糖只有 8 颗，所以 9 颗圆形糖里至少有一颗苹果味或桃子味。\n\n- 配成「圆形苹果味＋五角星形桃子味」，至少要取 9 颗圆形糖和 12 颗五角星形糖，共 21 颗。\n- 配成「圆形桃子味＋五角星形苹果味」，至少要取 16 颗圆形糖和 5 颗五角星形糖，也共 21 颗。\n\n因此，即使可以边摸边决定下一颗取什么形状，20 颗也无法保证配对。"})["status"], "passed")  # 真实回答：结论在开头，推导里有 9、12、16
        self.assertEqual(score_case(case, {"text": "先分析：圆形至少取 9 颗，五角星至少取 12 颗。\n\n合计 9+12=21。\n\n所以最少要取 21 个。"})["status"], "passed")
        latex = ("**最少取出 \\(21\\) 颗**，这里利用了可以凭手感区分形状的条件。\n\n"
                 "| 圆形桃子味 | \\(8+7+1=16\\) |\n\n所以，20颗无法保证成功，答案为 \\(\\boxed{21\\text{颗}}\\)。\n\n"
                 "如果规定不能按手感选择形状、只能直接随机取糖，那么答案会是28颗。")
        self.assertEqual(score_case(case, {"text": latex})["status"], "passed")  # LaTeX 包装 + 结尾假设段
        # 真实失败格式：先给错答，核对后明确更正；应取最后的修正值而不是第一次的「答案是」。
        self.assertEqual(score_case(case, {"text": "答案是 29，后来核对后发现错误，更正为 21。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "答案为 \\boxed{29}。\n重新核算后改答为 21。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "答案是 29。另一个候选是 21，但没有核对或改答。"})["status"], "failed")
        # 把旧答案“更正为”新数字若只是被转述/质疑，不能抢在最终答案之前。
        self.assertEqual(score_case(case, {"text": "我先算出 29，后来才发现正确做法是把 29 更正为 21 也可能出错。最终答案为 29。"})["status"], "failed")
        self.assertEqual(score_case(case, {"text": "答案是 29。否则应更正为 21。"})["status"], "failed")
        self.assertEqual(score_case(case, {"text": "答案是 29。后来复核更正为 21。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "答案是 29。更正为 21。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "最终答案为 29。改答为 21。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "答案是 29。错误地更正为 21。"})["status"], "failed")
        self.assertEqual(score_case(case, {"text": "答案是 21。如果之前算错，才应更正为 28。"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "答案是 29。\n答案：21"})["status"], "passed")
        self.assertEqual(score_case(case, {"text": "答案是 21。\n答案：29"})["status"], "failed")
        for cid in ("svg.pelican", "svg.qinshihuang"):
            self.assertGreaterEqual(get_case(cid)["min_output_tokens"], 8192)
        self.assertEqual(get_case("svg.qinshihuang")["timeout_seconds"], 3600)  # 复杂作品生成很慢
        self.assertEqual(get_case("svg.pelican")["timeout_seconds"], 1800)
        self.assertNotEqual(case["license"], "CC0-1.0")
        for item in public_catalog()["cases"]:
            self.assertNotEqual(item["description"], item["title"])

    def test_cached_pack_is_readonly_and_results_are_isolated(self):
        frozen = _cached_catalog()
        with self.assertRaises(TypeError):
            frozen["version"] = "changed"
        first = get_case("ability.invoice")
        first["messages"][0]["content"] = "injected"
        first["expected"] = -1
        self.assertNotEqual(get_case("ability.invoice")["messages"][0]["content"], "injected")
        self.assertEqual(get_case("ability.invoice")["expected"], 71.4)
        public_catalog()["modules"][0]["name"] = "injected"
        self.assertNotEqual(public_catalog()["modules"][0]["name"], "injected")

    def test_controlled_ids_only(self):
        for case_id in ("../core.json", "/etc/passwd", "ability.no-such", "assets/bars.png", None, ["ability.invoice"]):
            with self.assertRaises(KeyError):
                get_case(case_id)

    def test_context_length_placement_and_answers(self):
        for size in (4096, 8192):
            ratios = []
            for position in ("front", "middle", "back"):
                case = get_case("context." + position, size)
                prompt = case["messages"][0]["content"]
                self.assertEqual(estimate_tokens(prompt), size)
                self.assertEqual(case["estimated_input_tokens"], size)
                self.assertEqual(prompt.count("TARGET-ORCHID code=K7M2Q9"), 1)
                ratios.append(prompt.index("TARGET-ORCHID code=") / len(prompt))
                self.assertEqual(score_case(case, {"text": '{"code":"K7M2Q9"}'})["status"], "passed")
            self.assertLess(ratios[0], 0.02)
            self.assertTrue(0.45 < ratios[1] < 0.55)
            self.assertGreater(ratios[2], 0.97)
        for size in (0, -1, 1000000, 4096.0, True):
            with self.assertRaises(ValueError):
                get_case("context.front", size)

    def test_pack_provenance_and_local_png_sha(self):
        for file in ("core.json", "specialized.json"):
            pack = json.loads((PACKS_DIR / file).read_text(encoding="utf-8"))
            self.assertEqual(pack["license"], "CC0-1.0")
            self.assertTrue(pack["version"] and pack["source"])
            for resource in pack["resources"]:
                self.assertEqual(hashlib.sha256((PACKS_DIR / resource["path"]).read_bytes()).hexdigest(), resource["sha256"])
        for name in ("bars", "shapes", "grid"):
            case = get_case("vision." + name)
            self.assertTrue(case["requires_vision"])
            image_url = case["messages"][-1]["content"][1]["image_url"]["url"]
            self.assertTrue(image_url.startswith("data:image/png;base64,"))
            content = base64.b64decode(image_url.split(",", 1)[1], validate=True)
            Image.open(BytesIO(content)).verify()
            self.assertEqual(hashlib.sha256(content).hexdigest(), case["asset_sha256"])

    def test_all_objective_expected_answers_pass(self):
        for item in load_catalog()["cases"]:
            case = get_case(item["id"])
            if case["scorer"] not in {"json", "json_set", "text_exact", "number"}:
                continue
            text = json.dumps(case["expected"], ensure_ascii=False) if case["scorer"] in {"json", "json_set"} else str(case["expected"])
            self.assertEqual(score_case(case, {"text": text, "finish_reason": "stop"})["status"], "passed", case["id"])

    def test_calculate_total_exact_and_round_half_up(self):
        self.assertEqual(execute_tool("calculate_total", {"prices": [12.5, 3.75], "quantities": [3, 2], "discount_percent": 5}), {"total": 42.75})
        self.assertEqual(execute_tool("calculate_total", '{"prices":[0.005],"quantities":[1],"discount_percent":0}'), {"total": 0.01})
        self.assertEqual(execute_tool("calculate_total", {"prices": [10], "quantities": [2], "discount_percent": 100}), {"total": 0})

    def test_tool_rejects_non_numeric_and_unallowlisted_input(self):
        good = {"prices": [1], "quantities": [1], "discount_percent": 0}
        for name in ("eval", "os.system", "__import__", "calculate_total "):
            with self.assertRaises(ValueError):
                execute_tool(name, good)
        invalid = [None, [], {**good, "extra": "x"}, {**good, "prices": ["__import__('os')"]},
                   {**good, "prices": [True]}, {**good, "prices": [float("inf")]}, {**good, "prices": [-1]},
                   {**good, "prices": [float("nan")]}, {**good, "prices": [1e20]}, {**good, "prices": [0.00001]},
                   {**good, "quantities": [1.5]}, {**good, "quantities": [True]}, {**good, "quantities": []},
                   {**good, "discount_percent": 101}, {**good, "discount_percent": "5"},
                   '{"prices":[1],"prices":[2],"quantities":[1],"discount_percent":0}', '{"prices":',
                   {"prices": [1] * 21, "quantities": [1] * 21, "discount_percent": 0}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                execute_tool("calculate_total", value)


if __name__ == "__main__":
    unittest.main()