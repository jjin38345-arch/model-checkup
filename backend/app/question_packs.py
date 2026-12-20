import base64
import copy
import hashlib
import io
import json
import math
import re

from PIL import Image

from .catalog import estimate_tokens, get_case, load_catalog, public_catalog

EXAMPLE = {"schema": "model-bench-pack-v1", "id": "my-pack", "name": "我的本地题包", "version": "1.0", "source": "用户原创", "license": "用户授权本地使用", "cases": [{"id": "multiply", "title": "乘法校验", "module": "ability", "prompt": "只输出数字：6 乘以 7 等于多少？", "scorer": "number", "expected": 42, "max_output_tokens": 128}]}


def bounded_text(value, maximum, name):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"题包 {name} 为空或超过长度限制")
    return value.strip()


def validate_value(value, depth=0):
    if depth > 6:
        raise ValueError("参考答案嵌套过深")
    if isinstance(value, dict):
        if len(value) > 100 or any(not isinstance(k, str) or len(k) > 100 for k in value):
            raise ValueError("参考答案对象过大")
        for item in value.values():
            validate_value(item, depth + 1)
    elif isinstance(value, list):
        if len(value) > 100:
            raise ValueError("参考答案数组过大")
        for item in value:
            validate_value(item, depth + 1)
    elif isinstance(value, str):
        if len(value) > 2000:
            raise ValueError("参考答案过长")
    elif type(value) in (int, float):
        if not math.isfinite(value) or abs(value) > 1e15:
            raise ValueError("参考答案数值超出范围")
    elif value is not None and not isinstance(value, bool):
        raise ValueError("参考答案类型不受支持")


EDITABLE_SCORERS = {"json", "json_set", "number", "text_exact", "final_number", "effort_probe"}
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}\Z")
_EFFORT_VALUE_RE = re.compile(r"[a-z][a-z_]{0,15}\Z")
EDITABLE_MODULES = {"ability", "coding", "vision", "compatibility"}


def _prompt_of(case):
    """The text of the last user message (the part a question edit replaces)."""
    for message in reversed(case.get("messages") or []):
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return next((part.get("text", "") for part in content if part.get("type") == "text"), "")
    return ""


def editable(case):
    return (case.get("scorer") in EDITABLE_SCORERS and case.get("module") in EDITABLE_MODULES
            and not case.get("tools") and not case.get("context_position") and bool(_prompt_of(case)))


def check_expected(scorer, value):
    validate_value(value)
    if scorer in {"number", "final_number"}:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("这道题按数字判分，参考答案必须是数字")
    elif scorer == "text_exact":
        if not isinstance(value, str) or not value.strip():
            raise ValueError("这道题按文本完全匹配判分，参考答案必须是非空文本")
    elif scorer == "json_set":
        if not isinstance(value, list) or not value:
            raise ValueError("这道题按集合判分，参考答案必须是非空 JSON 数组")
    elif scorer == "effort_probe":
        # 专用检测：只改「适用型号」和「发送的思考强度值」，匹配规则由型号名生成，不接受任意正则
        if not isinstance(value, dict):
            raise ValueError("检测参数格式不正确")
        label, effort = str(value.get("label", "")).strip(), str(value.get("effort", "")).strip()
        if not _MODEL_RE.match(label):
            raise ValueError("适用型号只能包含字母、数字和 . _ : / -，最长 100 个字符")
        if not _EFFORT_VALUE_RE.match(effort):
            raise ValueError("思考强度值只能是小写字母和下划线，最长 16 个字符，例如 disabled")
        return {"effort": effort, "models": "^(?:.*/)?" + re.escape(label) + "$", "label": label}
    elif value is None:
        raise ValueError("参考答案不能为空")
    return value


class QuestionPacks:
    def __init__(self, storage):
        self.storage = storage

    def records(self):
        return self.storage.meta("question_packs") or []

    def summaries(self):
        return [{"id": record["id"], "name": record["name"], "version": record["version"], "hash": record["hash"], "cases_count": len(record["cases"])} for record in self.records()]

    def delete(self, digest):
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("题包标识不合法")
        records = self.records()
        remaining = [record for record in records if record["hash"] != digest]
        if len(records) == len(remaining):
            raise ValueError("自定义题包不存在")
        self.storage.set_meta("question_packs", remaining)

    # ----- local edits of objective questions (prompt + reference answer)
    def overrides(self):
        return self.storage.meta("case_overrides") or {}

    # ----- per-question wait time (slow artwork questions)
    def timeouts(self):
        return self.storage.meta("case_timeouts") or {}

    def set_timeout(self, case_id, minutes):
        try:
            base = self._base_case(case_id)
        except (KeyError, ValueError):
            raise ValueError("题目不存在") from None
        if not base.get("timeout_seconds"):
            raise ValueError("这道题使用默认等待时间，不能单独设置")
        timeouts = self.timeouts()
        if minutes is None or minutes * 60 == base["timeout_seconds"]:
            timeouts.pop(case_id, None)
        else:
            if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 120:
                raise ValueError("最长等待时间须为 1 至 120 分钟的整数")
            timeouts[case_id] = minutes * 60
        self.storage.set_meta("case_timeouts", timeouts)
        case = self._apply(copy.deepcopy(base))
        return {"id": case_id, "timeout_seconds": case["timeout_seconds"], "default_seconds": base["timeout_seconds"],
                "timeout_edited": bool(case.get("timeout_edited"))}

    def _apply(self, case, overrides=None):
        if case.get("timeout_seconds") and case["id"] in (seconds := self.timeouts()):
            case = copy.deepcopy(case)
            case.update(default_timeout_seconds=case["timeout_seconds"], timeout_seconds=seconds[case["id"]], timeout_edited=True)
        edit = (self.overrides() if overrides is None else overrides).get(case["id"])
        case["editable"] = editable(case)
        if not edit or not case["editable"]:
            return case
        case = copy.deepcopy(case)
        for message in reversed(case["messages"]):
            if message.get("role") != "user":
                continue
            if isinstance(message["content"], str):
                message["content"] = edit["prompt"]
            else:
                for part in message["content"]:
                    if part.get("type") == "text":
                        part["text"] = edit["prompt"]
                        break
            break
        if edit.get("title"):
            case["title"], case["title_edited"] = edit["title"], True
        if case.get("scorer") == "effort_probe":
            rule = edit["expected"]
            case["description"] = f"向 {rule['label']} 发一次 effort={rule['effort']} 请求，被拒绝即疑似降智；只适用于该型号。"
        case.update(expected=edit["expected"], edited=True, edited_at=edit["updated_at"],
                    estimated_input_tokens=estimate_tokens(edit["prompt"]),
                    pack_version=f"{case.get('pack_version', 'builtin')}+edit-{edit['sha'][:8]}")
        return case

    def _base_case(self, case_id, context_size=4096):
        if not case_id.startswith("custom."):
            return get_case(case_id, context_size)
        for record in self.records():
            for case in record["cases"]:
                if case["id"] == case_id:
                    return copy.deepcopy(case)
        raise ValueError("题包中不存在所选题目")

    def editor(self, case_id):
        try:
            base = self._base_case(case_id)
        except (KeyError, ValueError):
            raise ValueError("题目不存在") from None
        if not editable(base):
            raise ValueError("这道题不支持编辑：只能编辑按规则自动判分的客观题（不含工具调用和长上下文题）")
        current = self._apply(copy.deepcopy(base))
        return {"id": case_id, "title": current["title"], "scorer": base["scorer"], "edited": bool(current.get("edited")),
                "prompt": _prompt_of(current), "expected": current["expected"], "original_title": base["title"],
                "original_prompt": _prompt_of(base), "original_expected": base["expected"]}

    def save_override(self, case_id, prompt, expected, title=None):
        info = self.editor(case_id)
        prompt = bounded_text(prompt, 32000, "题面")
        title = bounded_text(title, 100, "标题") if title is not None else info["original_title"]
        expected = check_expected(info["scorer"], expected)
        overrides = self.overrides()
        same_rule = (expected == info["original_expected"] if info["scorer"] != "effort_probe" else
                     {k: expected[k] for k in ("effort", "label")} == {k: info["original_expected"].get(k) for k in ("effort", "label")})
        if prompt == info["original_prompt"] and same_rule and title == info["original_title"]:
            overrides.pop(case_id, None)
        else:
            if case_id not in overrides and len(overrides) >= 200:
                raise ValueError("最多保存 200 道修改过的题目")
            if same_rule:
                expected = info["original_expected"]
            sha = hashlib.sha256(json.dumps([prompt, expected, title], ensure_ascii=False).encode()).hexdigest()
            from .storage import utcnow
            overrides[case_id] = {"prompt": prompt, "expected": expected, "sha": sha, "updated_at": utcnow(),
                                  "title": title if title != info["original_title"] else None}
        self.storage.set_meta("case_overrides", overrides)
        return self.editor(case_id)

    def reset_override(self, case_id):
        info = self.editor(case_id)
        overrides = self.overrides()
        overrides.pop(case_id, None)
        self.storage.set_meta("case_overrides", overrides)
        return {**info, "edited": False, "title": info["original_title"], "prompt": info["original_prompt"], "expected": info["original_expected"]}

    def catalog(self):
        catalog = load_catalog()
        records = self.records()
        for record in records:
            catalog["cases"].extend(record["cases"])
        if records:
            catalog["version"] += "+" + "+".join(record["hash"][:8] for record in records)
        overrides = self.overrides()
        catalog["cases"] = [self._apply(case, overrides) for case in catalog["cases"]]
        edited = sorted(v["sha"][:8] for k, v in overrides.items() if any(c["id"] == k and c.get("edited") for c in catalog["cases"]))
        if edited:
            catalog["version"] += "+edit-" + hashlib.sha256("".join(edited).encode()).hexdigest()[:8]
        return catalog

    def public(self):
        catalog = self.catalog()
        allowed = {"id", "title", "module", "description", "estimated_input_tokens", "max_output_tokens", "manual", "requires_vision", "timeout_seconds", "editable", "edited", "title_edited", "timeout_edited", "default_timeout_seconds", "watermark"}
        catalog["cases"] = [{k: v for k, v in case.items() if k in allowed} for case in catalog["cases"]]
        return catalog

    def case(self, case_id, context_size=4096):
        return self._apply(self._base_case(case_id, context_size))

    def import_pack(self, payload):
        fields = {"schema", "id", "name", "version", "source", "license", "cases"}
        if not isinstance(payload, dict) or set(payload) != fields or payload["schema"] != "model-bench-pack-v1":
            raise ValueError("只接受 model-bench-pack-v1 JSON 题包，不接受文件路径或可执行脚本")
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("题包不得超过 2 MiB")
        pack_id = bounded_text(payload["id"], 20, "ID")
        if not re.fullmatch(r"[a-z][a-z0-9_-]{1,19}", pack_id):
            raise ValueError("题包 ID 只允许小写字母、数字、短横线与下划线")
        name = bounded_text(payload["name"], 80, "名称")
        version = bounded_text(payload["version"], 40, "版本")
        source = bounded_text(payload["source"], 200, "来源")
        license_text = bounded_text(payload["license"], 100, "许可")
        items = payload["cases"]
        if not isinstance(items, list) or not 1 <= len(items) <= 20:
            raise ValueError("每个导入题包须有 1 至 20 道题")
        digest = hashlib.sha256(raw).hexdigest()
        cases, seen = [], set()
        for item in items:
            required = {"id", "title", "module", "prompt", "scorer", "expected"}
            optional = {"max_output_tokens", "image_base64"}
            if not isinstance(item, dict) or not required <= item.keys() or not item.keys() <= required | optional:
                raise ValueError("题目字段不符合格式")
            cid = bounded_text(item["id"], 24, "题目 ID")
            if not re.fullmatch(r"[a-z][a-z0-9_-]{1,23}", cid) or cid in seen:
                raise ValueError("题目 ID 不合法或重复")
            seen.add(cid)
            module, scorer = item["module"], item["scorer"]
            if module not in {"ability", "coding", "vision", "svg"} or scorer not in {"json", "json_set", "number", "text_exact", "svg"}:
                raise ValueError("导入题包仅支持安全客观题、视觉题和 SVG，不运行自定义评分代码")
            if (module == "svg") != (scorer == "svg"):
                raise ValueError("SVG 题必须使用 SVG 评分器")
            validate_value(item["expected"])
            cap = item.get("max_output_tokens", 1024)
            if type(cap) is not int or not 128 <= cap <= 8192:
                raise ValueError("输出上限须在 128 至 8192 之间")
            prompt = bounded_text(item["prompt"], 32000, "题面")
            content = prompt
            asset_sha = None
            if module == "vision":
                encoded = item.get("image_base64")
                if not isinstance(encoded, str) or len(encoded) > 1500000:
                    raise ValueError("视觉题需要内联 PNG 图片，编码不得超过 1.5 MB")
                try:
                    data = base64.b64decode(encoded, validate=True)
                    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("非 PNG 图片")
                    with Image.open(io.BytesIO(data)) as image:
                        if image.width > 2048 or image.height > 2048:
                            raise ValueError("图片不得超过 2048×2048")
                        image.verify()
                except Exception:
                    raise ValueError("题图不是有效的受限 PNG") from None
                content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}}]
                asset_sha = hashlib.sha256(data).hexdigest()
            elif "image_base64" in item:
                raise ValueError("非视觉题不能附带图片")
            cases.append({"id": f"custom.{pack_id}.{digest[:8]}.{cid}", "title": bounded_text(item["title"], 100, "标题"), "module": module, "description": f"本地导入 · {name} / {version}", "messages": [{"role": "user", "content": content}], "scorer": scorer, "expected": item["expected"], "max_output_tokens": cap, "estimated_input_tokens": estimate_tokens(prompt), "manual": module == "svg", "requires_vision": module == "vision", "asset_sha256": asset_sha, "pack_version": digest, "source": source, "license": license_text})
        records = self.records()
        if any(r["hash"] == digest for r in records):
            raise ValueError("该版本题包已导入")
        if len(records) >= 20:
            raise ValueError("本地最多导入 20 个题包版本")
        record = {"id": pack_id, "name": name, "version": version, "hash": digest, "cases": cases}
        self.storage.set_meta("question_packs", records + [record])
        return {"id": pack_id, "name": name, "version": version, "hash": digest, "cases_count": len(cases)}
