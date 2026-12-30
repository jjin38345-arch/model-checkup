"""Deterministic grading and a deliberately small, non-executable SVG subset."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import math
import re
import unicodedata
import xml.etree.ElementTree as ET

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from .outcomes import is_blocked, is_truncated
from .watermark import watermark_in_text

SCORING_VERSION = "rules-v3"
MAX_SVG_BYTES = 256 * 1024
MAX_ANSWER_BYTES = 1024 * 1024
SVG_NS = "http://www.w3.org/2000/svg"
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_NUM_RE = re.compile(NUMBER + r"\Z")
_ELEMENTS = {"svg", "g", "rect", "circle", "ellipse", "line", "polyline", "polygon", "path", "text", "tspan", "title", "desc"}
_NUMERIC_ATTRS = {"x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r", "rx", "ry", "width", "height",
                  "stroke-width", "stroke-dashoffset", "font-size", "letter-spacing", "word-spacing", "dx", "dy"}
_STYLE_ATTRS = {"fill", "stroke", "stroke-width", "fill-opacity", "stroke-opacity", "opacity", "stroke-linecap",
                "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "fill-rule", "font-family", "font-size",
                "font-weight", "font-style", "text-anchor", "dominant-baseline", "letter-spacing", "word-spacing"}
_ALLOWED_ATTRS = _NUMERIC_ATTRS | _STYLE_ATTRS | {"viewBox", "preserveAspectRatio", "d", "points", "transform", "role", "aria-label", "version"}
_COLOR = re.compile(r"(?:none|transparent|currentColor|[a-zA-Z]{1,24}|#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{1}|[0-9a-fA-F]{3}|[0-9a-fA-F]{5})?|rgba?\([\d.,%\s]+\))\Z")


class UnsafeSVG(ValueError):
    pass


def _number(value: str, *, dimension: bool = False) -> float:
    if not re.fullmatch(NUMBER + r"(?:px)?", value):
        raise UnsafeSVG("SVG 数值属性格式不受支持")
    number = float(value.removesuffix("px"))
    if not math.isfinite(number) or abs(number) > 100000:
        raise UnsafeSVG("SVG 坐标超出安全范围")
    if dimension and not 0 < number <= 4096:
        raise UnsafeSVG("SVG 画布尺寸必须在 1 到 4096 像素以内")
    return number


def _numeric_list(value: str, count: int | None = None) -> list[float]:
    values = [v for v in re.split(r"[\s,]+", value.strip()) if v]
    if not values or len(values) > 8192 or (count is not None and len(values) != count):
        raise UnsafeSVG("SVG 数值列表无效")
    return [_number(v) for v in values]


def _attribute(name: str, value: str, root: bool):
    if name not in _ALLOWED_ATTRS or len(value) > 32768:
        raise UnsafeSVG("SVG 包含不允许的属性")
    if re.search(r"url\s*\(|(?:https?|file|data|javascript):|[\\<>]", value, re.I):
        raise UnsafeSVG("SVG 不允许链接或外部资源")
    if name in _NUMERIC_ATTRS:
        _number(value, dimension=root and name in {"width", "height"})
    elif name in {"fill", "stroke"}:
        if not _COLOR.fullmatch(value):
            raise UnsafeSVG("SVG 颜色值不受支持")
    elif name in {"opacity", "fill-opacity", "stroke-opacity"}:
        if not 0 <= _number(value) <= 1:
            raise UnsafeSVG("SVG 透明度无效")
    elif name == "viewBox":
        values = _numeric_list(value, 4)
        if values[2] <= 0 or values[3] <= 0:
            raise UnsafeSVG("SVG viewBox 尺寸无效")
    elif name == "points":
        if len(_numeric_list(value)) % 2:
            raise UnsafeSVG("SVG 点坐标必须成对")
    elif name == "stroke-dasharray":
        if value != "none" and any(n < 0 for n in _numeric_list(value)):
            raise UnsafeSVG("SVG 虚线长度无效")
    elif name == "d":
        if not re.fullmatch(r"[MmZzLlHhVvCcSsQqTtAa0-9eE+.,\s-]+", value):
            raise UnsafeSVG("SVG 路径语法不受支持")
        for token in re.findall(NUMBER, value):
            _number(token)
    elif name == "transform":
        rest = value
        count = 0
        while rest.strip():
            match = re.match(r"\s*(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^()]*)\)\s*,?", rest)
            if not match:
                raise UnsafeSVG("SVG 变换语法不受支持")
            values = _numeric_list(match[2])
            lengths = {"matrix": {6}, "translate": {1, 2}, "scale": {1, 2}, "rotate": {1, 3}, "skewX": {1}, "skewY": {1}}
            if len(values) not in lengths[match[1]] or count >= 32:
                raise UnsafeSVG("SVG 变换参数无效")
            count += 1
            rest = rest[match.end():]
    else:
        enums = {
            "stroke-linecap": {"butt", "round", "square"}, "stroke-linejoin": {"miter", "round", "bevel"},
            "fill-rule": {"nonzero", "evenodd"}, "text-anchor": {"start", "middle", "end"},
            "font-style": {"normal", "italic", "oblique"},
            "font-weight": {"normal", "bold", *map(str, range(100, 1000, 100))},
            "dominant-baseline": {"auto", "middle", "central", "hanging", "alphabetic", "text-before-edge", "text-after-edge"},
            "role": {"img", "presentation"}, "version": {"1.0", "1.1", "2.0"},
        }
        if name in enums and value not in enums[name]:
            raise UnsafeSVG("SVG 样式值不受支持")
        if name == "font-family" and not re.fullmatch(r"[\w\s,'-]{1,120}", value):
            raise UnsafeSVG("SVG 字体名无效")
        if name == "preserveAspectRatio" and not re.fullmatch(r"(?:none|x(?:Min|Mid|Max)Y(?:Min|Mid|Max)(?:\s+(?:meet|slice))?)", value):
            raise UnsafeSVG("SVG 对齐值无效")


def _unfence(text: str, labels: tuple[str, ...]) -> str:
    text = text.strip()
    if text.startswith("```"):
        match = re.fullmatch(r"```([^\n`]*)\n([\s\S]*?)\n```", text)
        if not match or match[1].strip().lower() not in labels:
            raise ValueError("答案必须只包含一个完整的结果块")
        return match[2].strip()
    return text


def sanitize_svg(svg: str) -> str:
    """Reject unsafe markup rather than rendering an ambiguously altered picture."""
    if not isinstance(svg, str) or len(svg.encode("utf-8")) > MAX_SVG_BYTES:
        raise UnsafeSVG("SVG 超出 256 KiB 限制")
    try:
        svg = _unfence(svg, ("svg", "xml", ""))
    except ValueError as exc:
        raise UnsafeSVG(str(exc)) from None
    if "<!" in svg or "<?" in svg:
        raise UnsafeSVG("SVG 不允许 DTD、实体、注释或处理指令")
    try:
        root = SafeET.fromstring(svg, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ET.ParseError, DefusedXmlException, ValueError):
        raise UnsafeSVG("SVG XML 无效或含有不安全实体") from None
    count = 0

    def clean(node: ET.Element, depth: int = 0) -> ET.Element:
        nonlocal count
        count += 1
        if count > 1000 or depth > 32:
            raise UnsafeSVG("SVG 节点数量或嵌套深度超限")
        tag = node.tag
        if not isinstance(tag, str):
            raise UnsafeSVG("SVG 节点无效")
        if tag.startswith("{" + SVG_NS + "}"):
            tag = tag[len(SVG_NS) + 2:]
        elif "{" in tag or ":" in tag:
            raise UnsafeSVG("SVG 不允许其他命名空间")
        if tag not in _ELEMENTS or (depth == 0 and tag != "svg") or (depth > 0 and tag == "svg"):
            raise UnsafeSVG("SVG 包含不允许的元素")
        attrs = dict(node.attrib)
        style = attrs.pop("style", None)
        if style is not None:
            if len(style) > 4096:
                raise UnsafeSVG("SVG 样式过长")
            for declaration in style.split(";"):
                if not declaration.strip():
                    continue
                name, separator, value = declaration.partition(":")
                name, value = name.strip(), value.strip()
                if not separator or name not in _STYLE_ATTRS:
                    raise UnsafeSVG("SVG 内联样式包含不允许的属性")
                attrs[name] = value
        for name, value in attrs.items():
            _attribute(name, value, depth == 0)
        output = ET.Element(tag, attrs)
        output.text = node.text
        output.tail = node.tail
        for child in node:
            output.append(clean(child, depth + 1))
        return output

    safe = clean(root)
    safe.set("xmlns", SVG_NS)
    # Bound raster allocation even for viewBox-only or unitless SVGs.
    safe.attrib.setdefault("width", "800")
    safe.attrib.setdefault("height", "600")
    return ET.tostring(safe, encoding="unicode", short_empty_elements=True)


# ---------- 复杂作品：宽松 SVG / HTML 动画 ----------
# 这两类作品只在浏览器沙箱中展示（SVG 用 <img>，HTML 用 sandbox iframe + 禁网 CSP），
# 不在服务端执行；这里做的是去掉脚本/外链后的保存，而不是像 sanitize_svg 那样只放行很小的子集。
MAX_ART_BYTES = 512 * 1024
XLINK_NS = "http://www.w3.org/1999/xlink"
_ART_DROP = {"script", "foreignobject", "iframe", "object", "embed", "audio", "video", "handler", "listener"}
_ART_HREF = re.compile(r"#|data:image/(?:png|jpeg|gif|webp);base64,", re.I)
_ART_URL = re.compile(r"url\s*\(\s*(['\"]?)(?!#)[^)]*\)", re.I)
_ANIMATION = re.compile(r"<animate|<animateTransform|<animateMotion|<set\b|@keyframes|animation\s*:|requestAnimationFrame|setInterval|\.animate\s*\(", re.I)


def _find_block(text: str, labels: tuple[str, ...], start: str, end: str) -> tuple[str | None, str]:
    """返回 (作品代码, 其余说明文字)。优先取指定语言的代码块，否则取第一段 start…end。"""
    for match in re.finditer(r"```([^\n`]*)\n([\s\S]*?)\n?```", text):
        if match[1].strip().lower() in labels and re.search(start, match[2], re.I):
            return match[2].strip(), text[:match.start()] + text[match.end():]
    match = re.search("(?:" + start + r")[\s\S]*" + end, text, re.I)
    if match:
        return match[0].strip(), text[:match.start()] + text[match.end():]
    return None, text


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def sanitize_svg_art(svg: str) -> tuple[str, str, int]:
    """宽松清理：保留渐变、滤镜、defs/use(#内部) 等，移除脚本、事件、外链。返回 (svg, 画中文字, 移除数)。"""
    if not isinstance(svg, str) or len(svg.encode("utf-8")) > MAX_ART_BYTES:
        raise UnsafeSVG("SVG 超出 512 KiB 限制")
    svg = re.sub(r"<\?xml[^>]*\?>", "", svg)
    svg = re.sub(r"<!--[\s\S]*?-->", "", svg).strip()
    if "<!" in svg or "<?" in svg:
        raise UnsafeSVG("SVG 不允许 DTD、实体或处理指令")
    try:
        root = SafeET.fromstring(svg, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ET.ParseError, DefusedXmlException, ValueError):
        raise UnsafeSVG("SVG XML 无效或含有不安全实体") from None
    if _local(root.tag) != "svg":
        raise UnsafeSVG("作品的根元素不是 svg")
    removed = 0
    count = 0
    texts: list[str] = []

    def clean(node: ET.Element, depth: int) -> None:
        nonlocal removed, count
        count += 1
        if count > 8000 or depth > 64:
            raise UnsafeSVG("SVG 节点数量或嵌套深度超限")
        for name in list(node.attrib):
            value = node.attrib[name]
            local = _local(name).lower()
            if local.startswith("on") or (local == "href" and not _ART_HREF.match(value.strip())):
                del node.attrib[name]
                removed += 1
            elif _ART_URL.search(value) or re.search(r"javascript:|@import", value, re.I):
                node.attrib[name] = _ART_URL.sub("none", re.sub(r"javascript:|@import", "", value, flags=re.I))
                removed += 1
        if _local(node.tag) == "style" and node.text:
            cleaned = _ART_URL.sub("none", re.sub(r"@import[^;]*;?", "", node.text, flags=re.I))
            removed += cleaned != node.text
            node.text = cleaned
        if _local(node.tag) in {"text", "tspan", "textPath"}:
            texts.append("".join(node.itertext()))
        for child in list(node):
            if _local(child.tag).lower() in _ART_DROP:
                node.remove(child)
                removed += 1
            else:
                clean(child, depth + 1)

    clean(root, 0)
    box = _numeric_list(root.attrib["viewBox"], 4) if "viewBox" in root.attrib else None
    for name, index, default in (("width", 2, "800"), ("height", 3, "600")):
        value = root.attrib.get(name, "")
        if not re.fullmatch(NUMBER + r"(?:px)?", value):
            root.set(name, str(box[index]) if box and box[index] > 0 else default)
        _number(root.attrib[name], dimension=True)
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", XLINK_NS)
    return ET.tostring(root, encoding="unicode", short_empty_elements=True), " ".join(texts), removed


def _has_number(text: str, value) -> bool:
    # 前面带负号的是另一个数：期望 21 时「-21」不能算出现 21；但
    # 「42-21」「10-21」里的减号/区间号前是数字，其后的 21 是正数。
    # U+2212 数学减号 NFKC 不会转成 ASCII，先统一再匹配。
    normalized = unicodedata.normalize("NFKC", text or "").replace("−", "-")
    for match in re.finditer(r"(?<![\d.])" + re.escape(str(value)) + r"(?![\d.])", normalized):
        start = match.start()
        if start and normalized[start - 1] == "-" and not (start >= 2 and normalized[start - 2].isdigit()):
            continue  # 一元负号：这是负数，不是期望的正数
        return True
    return False


def score_svg_art(case: dict, text: str) -> dict:
    code, rest = _find_block(text, ("svg", "xml", ""), r"<svg\b", r"</svg>")
    if code is None:
        raise UnsafeSVG("回答中没有找到完整的 SVG")
    safe, drawn, removed = sanitize_svg_art(code)
    notes = ["SVG 已保存（已移除 %d 处脚本或外链）" % removed if removed else "SVG 已保存"]
    expected = (case.get("expected") or {}).get("number") if isinstance(case.get("expected"), dict) else None
    if expected is not None:
        notes.append(f"画中文字含 {expected} ✓" if _has_number(drawn, expected) else f"画中文字未出现 {expected} ✗")
        notes.append(f"说明里答案 {expected} ✓" if _has_number(rest, expected) else f"说明里未给出 {expected} ✗")
    notes.append("画面质量需人工评审")
    return {"status": "review", "score": None, "max_score": 100, "reason": "；".join(notes), "artifact_svg": safe}


def score_html_anim(text: str, watermark: str | None = None) -> dict:
    code, _ = _find_block(text, ("html", "htm", ""), r"<!DOCTYPE html|<html\b", r"</html>")
    if code is None and re.search(r"<!DOCTYPE html|<html\b", text, re.I):
        raise UnsafeSVG("HTML 结构不完整，无法安全预览")
    wrapped = False
    if code is not None and not re.search(r"</html\s*>", code, re.I):
        raise UnsafeSVG("HTML 结构不完整，无法安全预览")
    if code is None:
        code, _ = _find_block(text, ("svg", "xml", ""), r"<svg\b", r"</svg>")
        if code is None:
            raise UnsafeSVG("回答中没有找到 HTML 或 SVG")
        code, wrapped = f"<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head><body style=\"margin:0\">{code}</body></html>", True
    if len(code.encode("utf-8")) > MAX_ART_BYTES:
        raise UnsafeSVG("HTML 超出 512 KiB 限制")
    if not re.search(r"<svg\b", code, re.I):
        raise UnsafeSVG("HTML 里没有用 SVG 绘制")
    if not re.search(r"</svg\s*>", code, re.I):
        raise UnsafeSVG("SVG 结构不完整，无法预览")
    notes = ["只给了 SVG，已包装成网页预览" if wrapped else "HTML 已保存",
             "检测到动画 ✓" if _ANIMATION.search(code) else "未检测到动画代码 ✗"]
    result = {"status": "review", "score": None, "max_score": 100, "artifact_svg": None, "artifact_html": code}
    if watermark:
        found = watermark_in_text(code, watermark)
        result["watermark_text_found"] = found
        if found is None:
            notes.append(f"无法检查静态文字，请人工核对校验码 {watermark}")
        else:
            match = "找到" if found else "未找到"
            notes.append(f"静态文字中{match}校验码 {watermark}，请在画面右下角核对")
    notes.append("在隔离沙箱中播放（禁止联网），动画效果需人工评审")
    return {**result, "reason": "；".join(notes)}


def final_number(text: str):
    """从带推导过程的回答里取最终答案数字。

    先去掉 LaTeX 包装（行内/行间公式符号、$、text{}）和 Markdown 加粗，并忽略「如果/假设……」开头的假设段落；
    然后依次尝试：最后一行「答案：N」（题目要求的格式）→ 明确的更正/改答 → boxed{} → 「答案是/为 N」→ 「最少/至少…N 个/颗」总数结论（跳过带形状口味的中间量）
    → 结尾一行的最后一个数字。结论句出现在第一段（先给结论再推导）时以第一段为准。
    """
    text = unicodedata.normalize("NFKC", text).replace(",", "")
    plain = re.sub(r"\\text\{([^{}]*)\}", r"\1", text)
    plain = re.sub(r"\\[()\[\]]|\$", " ", plain)
    plain = plain.replace("*", "").replace("`", "")
    whole = plain.strip()
    if _NUM_RE.fullmatch(whole):
        return Decimal(whole)
    lines = [l for l in whole.splitlines() if l.strip()]
    if lines:
        last = re.match(r"\s*(?:最终)?答案\s*[:：]\s*(" + NUMBER + r")", lines[-1])
        if last:
            return Decimal(last.group(1))
    paragraphs = [p for p in re.split(r"\n\s*\n", plain)
                  if p.strip() and not re.match(r"\s*(?:如果|若|假如|假设|倘若)", p)]
    body = "\n\n".join(paragraphs)
    corrections = []
    correction = re.compile(r"(?:更正|改答|纠正)(?:答案)?\s*(?:为|是|成|到|:|：)\s*(" + NUMBER + r")")
    prior_words = re.compile(r"(?:原答案|原结论|原先|先前|之前|刚才|上面|此前|先算出|先给|算错|答错|写错|有误|错误|重新|再算|再核|复核|核对|最终答案|答案是|答案为)")
    for match in correction.finditer(body):
        clause = re.split(r"[。；;\n]", body[:match.start()])[-1]
        tail = re.split(r"[。；;\n]", body[match.end():], maxsplit=1)[0]
        # 只接受明确的改答：假设、否定、条件或“更正为 B 也可能错”的表述不能当最终修正。
        if re.search(r"如果|若|假如|假设|倘若|否则|万一", clause):
            continue
        if re.search(r"(?:不能|不应|无需|不要|不需要|不存在|未必|不一定|也可能|可能仍|可能是错)[^。；;\n]{0,12}$", clause):
            continue
        if re.search(r"(?:错误地|误|错)\s*$", clause) and not re.search(r"错误\s*$", clause):
            continue
        if re.search(r"也可能|可能不对|可能仍|不一定|未必|不成立|也不对|也可能是错|可能出错|可能未必", tail):
            continue
        # 句首直述的“更正为 N”（前一句已经给出旧答案）是明确改答；其余必须回指先前的答案或核算过程。
        if clause.strip() and not prior_words.search(clause):
            continue
        corrections.append(match.group(1))
    if corrections:
        return Decimal(corrections[-1])
    found = re.findall(r"\\boxed\{\s*(" + NUMBER + ")", plain)
    if found:
        return Decimal(found[-1])
    for pattern in (r"(?:最终答案|答案)\s*(?:是|为|应为|:|：)\s*(" + NUMBER + ")", r"答\s*[:：]\s*(" + NUMBER + ")"):
        found = re.findall(pattern, body)
        if found:
            return Decimal(found[-1])
    conclusion = re.compile(r"(?:最少|至少|最小)[^0-9\n。；;]{0,16}?(" + NUMBER + r")\s*(?:个|颗|粒)(?!\s*(?:圆|五角|星|苹果|桃|西瓜))")
    part_words = re.compile(r"圆|五角|星形|苹果|桃|西瓜")

    def totals(chunk):
        # 只要「总数」结论：同一分句里出现形状/口味的（如「圆形至少取 9 颗」）是中间量，跳过
        values = []
        for m in conclusion.finditer(chunk):
            clause = re.split(r"[，,。；;：:\n]", chunk[:m.start()])[-1]
            if not part_words.search(clause + m.group(0)):
                values.append(m.group(1))
        return values

    if paragraphs:
        first = totals(paragraphs[0])
        if first:
            return Decimal(first[0])
    found = totals(body)
    if found:
        return Decimal(found[-1])
    for line in reversed([l for l in body.splitlines() if l.strip()]):
        found = re.findall(NUMBER, line)
        if found:
            return Decimal(found[-1])
    raise ValueError("回答里没有数字")


def render_svg_png(svg: str, relaxed: bool = False) -> bytes:
    safe = sanitize_svg_art(svg)[0] if relaxed else sanitize_svg(svg)
    try:
        import resvg_py
    except ImportError:
        raise RuntimeError("SVG PNG rendering requires the resvg-py package") from None
    # No image/use/href, CSS URLs, fonts URLs, or external entities survive sanitization.
    # API documented by resvg-py: svg_to_bytes(svg_string=...). No file path is passed.
    return resvg_py.svg_to_bytes(svg_string=safe)


def _parse_json(text: str):
    def no_constant(_: str):
        raise ValueError("JSON 不允许 NaN 或 Infinity")

    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("JSON 不允许重复键")
            result[key] = value
        return result

    return json.loads(_unfence(text, ("json", "")), parse_float=Decimal, parse_int=Decimal,
                      parse_constant=no_constant, object_pairs_hook=unique_keys)


def _equivalent(actual, expected) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(expected, (int, float, Decimal)) and isinstance(actual, (int, float, Decimal)):
        try:
            left, right = Decimal(str(actual)), Decimal(str(expected))
            return left.is_finite() and right.is_finite() and left == right
        except InvalidOperation:
            return False
    if isinstance(expected, dict):
        return isinstance(actual, dict) and actual.keys() == expected.keys() and all(_equivalent(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(_equivalent(a, b) for a, b in zip(actual, expected))
    return type(actual) is type(expected) and actual == expected


def score_case(case: dict, response: dict) -> dict:
    def result(status: str, reason: str, artifact: str | None = None) -> dict:
        return {"status": status, "score": None if status == "review" else (100 if status == "passed" else 0),
                "max_score": 100, "reason": reason, "artifact_svg": artifact}

    text = response.get("text", "")
    try:
        valid_text = isinstance(text, str) and len(text.encode("utf-8")) <= MAX_ANSWER_BYTES
    except UnicodeError:
        valid_text = False
    if not valid_text:
        return result("failed", "答案类型无效或超出大小限制")
    if is_truncated(response):
        return {"status": "truncated", "score": None, "max_score": 100,
                "reason": "上游已达到输出上限，未获得完整答案。本项不计分，可调整预算后单独重测。"}
    if is_blocked(response):
        return result("failed", "上游拦截、拒绝或未完成回答，不能用部分内容判定通过")
    if response.get("tool_calls"):
        return result("failed", "工具调用尚未完成，缺少最终答案")
    scorer = case.get("scorer")
    expected = case.get("expected")
    if scorer in {"svg_art", "html_anim"}:
        try:
            return score_svg_art(case, text) if scorer == "svg_art" else score_html_anim(text, case.get("watermark_code"))
        except UnsafeSVG as exc:
            return result("failed", str(exc))
        except RecursionError:
            return result("failed", "作品结构过于复杂")
    if scorer == "svg":
        try:
            safe = sanitize_svg(text)
        except UnsafeSVG as exc:
            return result("failed", str(exc))
        except RecursionError:
            return result("failed", "SVG 结构过于复杂")
        if not any(tag in safe for tag in ("<path", "<rect", "<circle", "<ellipse", "<line", "<polyline", "<polygon", "<text")):
            return result("failed", "SVG 不含可见图形或文字")
        return result("review", "SVG 已通过安全静态检查；视觉质量和题目符合度仍需人工评审", safe)
    if scorer in {"manual", "fingerprint", "speed"} or case.get("manual"):
        return result("review", "该项需要专项指标或人工评审，不自动推断能力分数")
    try:
        if scorer == "json":
            correct = _equivalent(_parse_json(text), expected)
        elif scorer == "json_set":
            actual = _parse_json(text)
            correct = (isinstance(actual, list) and isinstance(expected, list) and len(actual) == len(expected)
                       and all(sum(_equivalent(a, e) for a in actual) == 1 for e in expected)
                       and all(any(_equivalent(a, e) for e in expected) for a in actual))
        elif scorer == "number":
            clean = _unfence(text, ("", "text"))
            correct = bool(_NUM_RE.fullmatch(clean)) and _equivalent(Decimal(clean), expected)
        elif scorer == "final_number":
            answer = final_number(text)
            correct = _equivalent(answer, expected)
            return result("passed" if correct else "failed", f"提取到的最终答案：{answer:f}（标准答案 {expected}）")
        elif scorer == "text_exact":
            clean = unicodedata.normalize("NFKC", _unfence(text, ("", "text"))).strip()
            correct = isinstance(expected, str) and clean == unicodedata.normalize("NFKC", expected).strip()
        else:
            return result("review", "没有可用的客观评分器，需要人工评审")
    except (ValueError, TypeError, InvalidOperation, RecursionError):
        return result("failed", "答案不是要求的完整有效格式")
    return result("passed" if correct else "failed", "完整答案与标准答案等价" if correct else "完整答案与标准答案不匹配")
