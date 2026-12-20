"""只检查作品中的静态文字，不执行脚本，不把文本匹配当作画面可见性的证明。"""
import re
from dataclasses import dataclass
from html.parser import HTMLParser


_VOID = set("area base br col embed hr img input link meta param source track wbr".split())
_SKIP = set("head script style title desc metadata defs symbol clippath mask pattern marker "
            "template noscript iframe canvas audio video".split())
_INLINE = set("span b i em strong small code tspan textpath".split())
# HTML 允许省略结束标签：同组开始标签会隐式闭合前一个元素（<p hidden>x<p>...）。
# 闭合只在 HTML 规范的作用域内生效（例如 button 里的 <p> 不会闭掉 button 外的 <p>）。
_IMPLIED = {
    "li": frozenset({"li"}),
    "dt": frozenset({"dt", "dd"}), "dd": frozenset({"dt", "dd"}),
    "tr": frozenset({"tr"}), "td": frozenset({"td", "th"}), "th": frozenset({"td", "th"}),
    "option": frozenset({"option"}), "optgroup": frozenset({"optgroup", "option"}),
}
_P_CLOSERS = frozenset(
    "address article aside blockquote center details dialog dir div dl fieldset figcaption figure footer form "
    "h1 h2 h3 h4 h5 h6 header hgroup hr listing main menu nav ol p plaintext pre search section summary table ul xmp".split())
# HTML 规范的“作用域”边界：向上找目标元素时碰到这些标签就停止。
_SCOPE_STOP = frozenset("applet caption html table td th marquee object template".split())
_BUTTON_SCOPE_STOP = _SCOPE_STOP | {"button"}
_LIST_SCOPE_STOP = _SCOPE_STOP | {"ol", "ul"}
_TABLE_SCOPE_STOP = frozenset({"html", "table", "template"})
# SVG/MathML 里的 HTML 集成点：其内部标签按 HTML 解析，不算外来内容边界。
_INTEGRATION_POINTS = frozenset({"foreignobject", "mtext"})
# SVG 里的这些 HTML 起始标签会让浏览器结束外来内容、按 HTML 渲染（Chrome 实测可见文字）。
_HTML_BREAKOUT = frozenset(
    "b big blockquote body br center code dd div dl dt em embed h1 h2 h3 h4 h5 h6 head hr i img li listing menu meta "
    "nobr ol p pre ruby s small span strong strike sub sup table tt u ul var".split())
_ZERO = re.compile(
    r"(?:0+(?:[.]0*)?|[.]0+)(?:%|px|pt|pc|in|cm|mm|q|em|rem|ex|rex|ch|rch|cap|rcap|ic|ric|lh|rlh|"
    r"vw|vh|vi|vb|vmin|vmax|svw|svh|svi|svb|svmin|svmax|lvw|lvh|lvi|lvb|lvmin|lvmax|"
    r"dvw|dvh|dvi|dvb|dvmin|dvmax)?"
)
_IMPORTANT = re.compile(r"!\s*important\s*$")
_DEFAULTS = {
    "visibility": "visible", "font-size": "medium", "color": "black",
    "fill": "black", "stroke": "none", "fill-opacity": "1",
    "stroke-opacity": "1", "stroke-width": "1",
    "display": "inline", "opacity": "1", "content-visibility": "visible",
}
_NON_INHERITED = {"display", "opacity", "content-visibility"}
# 行内样式里算作“作者显式设了可见 display”的关键字；其它值（bogus、注释、非 display 属性）不算。
_DISPLAY_VALUES = frozenset(
    "block inline inline-block flex inline-flex grid inline-grid flow-root list-item table inline-table "
    "table-row table-cell table-caption table-column table-column-group table-footer-group "
    "table-header-group table-row-group contents ruby ruby-base ruby-text none "
    "-webkit-box -webkit-inline-box".split())
# CSS-wide 与 multi-keyword：initial/unset/inherit 对未打开 dialog 也是可见，作者写了就算显式。
_DISPLAY_WIDE = frozenset("initial unset inherit".split())
_DISPLAY_REVERT = frozenset("revert revert-layer".split())


def _author_display(style: str) -> bool:
    """未打开的 dialog 是否被行内 style 显式设为可见。

    浏览器会丢弃非法的 display 声明，因此这里只保留“最后一条合法声明”作为生效值；
    CSS-wide 关键字里只有 initial/unset/inherit 能让对话框显示，revert/revert-layer
    会回退到 UA 的 dialog:not([open]){display:none}，仍算隐藏。
    """
    value = ""
    style = re.sub(r"/\*.*?\*/", "", style)
    for declaration in style.split(";"):
        name, sep, raw = declaration.partition(":")
        if not sep or name.strip().lower() != "display":
            continue
        tokens = _IMPORTANT.sub("", raw).strip().lower().split()
        if tokens and all(token in _DISPLAY_VALUES or token in _DISPLAY_WIDE or token in _DISPLAY_REVERT
                           for token in tokens):
            value = " ".join(tokens)
    tokens = value.split()
    if not tokens or "none" in tokens or "revert" in tokens or "revert-layer" in tokens:
        return False
    return True


def _style_display(style: str) -> str:
    """只从 style 属性里取最后一条 display 声明的值（去掉 !important 与注释）。"""
    value = ""
    for declaration in style.split(";"):
        name, sep, raw = declaration.partition(":")
        if not sep or name.strip().lower() != "display":
            continue
        raw = _IMPORTANT.sub("", raw).strip().lower()
        raw = re.sub(r"/\*.*?\*/", "", raw).strip()
        value = raw
    return value


def _box_size(props: dict, name: str) -> float | None:
    """从属性或行内样式取正的 length 值；缺省、零、负值与非长度关键字都返回 None。"""
    raw = props.get(name, "").strip().lower()
    if not raw:
        return None
    match = re.fullmatch(r"([0-9]*[.]?[0-9]+(?:[eE][-+]?[0-9]+)?)(px|pt|pc|in|cm|mm|q|em|rem|ex|ch|vw|vh|%)?", raw)
    if match is None:
        return None
    value = float(match.group(1))
    return value if value > 0 else None


def _properties(attributes):
    # 只识别展示属性和行内样式。样式表、遮挡、位置和动态绘制仍需看预览。
    attrs = {k: (v or "").strip().lower() for k, v in attributes}
    priorities = {}
    for declaration in re.sub(r"/\*.*?\*/", "", attrs.get("style", "")).split(";"):
        name, sep, value = declaration.partition(":")
        name, value = name.strip(), value.strip()
        if not sep or (name not in _DEFAULTS and name not in {"width", "height"}):
            continue
        important = _IMPORTANT.search(value)
        value = value[:important.start()].strip() if important else value
        if value and (important or not priorities.get(name)):
            attrs[name] = value
            priorities[name] = bool(important)
    return attrs


def _computed_properties(props, parent):
    values = {}
    for name, initial in _DEFAULTS.items():
        inherited = name not in _NON_INHERITED
        value = props.get(name, parent[name] if inherited else initial)
        if value == "inherit" or (value == "unset" and inherited):
            value = parent[name]
        elif value in {"initial", "unset"}:
            value = initial
        # color:currentColor 表示继承颜色；fill/stroke 的 currentColor 在文字节点解析。
        if name == "color" and value == "currentcolor":
            value = parent[name]
        values[name] = value
    return values


@dataclass
class _Frame:
    tag: str
    mode: str
    hidden: bool
    properties: dict[str, str]
    integration: bool = False
    size: tuple[str, str] = ("", "")



class _ArtworkText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = [_Frame("", "html", False, dict(_DEFAULTS))]
        self.parts = []

    def _has_in_scope(self, name, stop):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == name:
                return True
            if self.stack[index].tag in stop:
                return False
        return False

    def _close_in_scope(self, names, stop):
        """弹出最近的目标元素及其上方元素；先遇到作用域边界则不改动。"""
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag in names:
                del self.stack[index:]
                return True
            if self.stack[index].tag in stop:
                return False
        return False

    def _close_before_foreign(self, names, stop):
        """关闭表格作用域内的元素；不跨出无集成点的 SVG/MathML 边界。"""
        # 浏览器里 `<svg><foreignObject>` 内是 HTML 内容，其中的 <tr> 会关闭外层 caption；
        # 而裸 `<svg><tr>` 里的 tr 是 SVG 元素，不触发任何表格规则。
        integration = False
        for index in range(len(self.stack) - 1, 0, -1):
            frame = self.stack[index]
            if frame.tag in names:
                del self.stack[index:]
                return True
            if frame.tag in stop:
                return False
            if frame.integration:
                integration = True
                continue
            if frame.mode != "html" or frame.tag in {"svg", "math"}:
                if not integration:
                    return False
        return False

    def _clear_to_table(self):
        """表格分组开始标签会把栈清回最近的 table 上下文；不跨出 HTML/SVG 外来内容边界。"""
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == "table":
                del self.stack[index + 1:]
                return
            if self.stack[index].mode != "html" or self.stack[index].tag in {"svg", "foreignobject"}:
                return

    def _close_implied(self, tag):
        """处理可省略结束标签的 HTML 元素（p、li、dt/dd、tr/td 等），并按作用域限制闭合。"""
        if tag in {"tr", "td", "th", "tbody", "tfoot", "thead", "colgroup"}:
            # 表格行/分组开始标签会先结束仍在表格作用域内的 caption 与单元格。
            self._close_before_foreign({"caption"}, _TABLE_SCOPE_STOP)
            self._close_before_foreign({"td", "th"}, _TABLE_SCOPE_STOP)
        closures = _IMPLIED.get(tag)
        if closures:
            stop = _LIST_SCOPE_STOP if tag == "li" else _TABLE_SCOPE_STOP if tag in {"tr", "td", "th"} else _SCOPE_STOP
            self._close_in_scope(closures, stop)
        if tag in {"tbody", "tfoot", "thead", "caption", "colgroup"}:
            self._clear_to_table()
        if tag in _P_CLOSERS or tag in {"li", "dt", "dd"}:
            self._close_in_scope({"p"}, _BUTTON_SCOPE_STOP)

    def handle_starttag(self, tag, attrs):
        # HTML 规范：已有 form 未闭合时，嵌套的 <form> 开始标签被忽略（不插入、不触发隐式闭合）。
        if tag == "form" and any(frame.tag == "form" for frame in self.stack):
            return
        # HTML 规范：button 作用域内已有 button 时，先当作看到了 </button> 再继续处理新的 <button>。
        if tag == "button" and self._has_in_scope("button", _SCOPE_STOP):
            self._close_in_scope({"button"}, _SCOPE_STOP)
        # 元数据和脚本本身不绘制，也不能在两段相邻文字之间插入空格。
        if tag not in _INLINE and tag not in _SKIP:
            self.parts.append(" ")
        self._close_implied(tag)
        if tag in _VOID and self.stack[-1].mode == "html":
            return
        if len(self.stack) > 256:
            raise ValueError("作品嵌套过深")
        if tag == "body" and self.stack[-1].tag == "head":
            self.stack.pop()  # HTML 允许省略 </head>
        parent = self.stack[-1]
        props = _properties(attrs)
        values = _computed_properties(props, parent.properties)
        # 这些状态使整棵子树不可绘制，子级不能靠自己的样式恢复。
        # 未带 open 的 <dialog> 由浏览器默认样式设为 display:none，不绘制。
        closed_dialog = (tag == "dialog" and "open" not in props
                         and not _author_display(props.get("style") or ""))
        hidden = (parent.hidden or tag in _SKIP or "hidden" in props or closed_dialog
                  or values["display"] == "none" or values["content-visibility"] == "hidden"
                  or bool(_ZERO.fullmatch(values["opacity"])))
        mode = parent.mode
        if tag == "svg":
            mode = "svg"
        elif mode in {"svg", "text"} and tag in _HTML_BREAKOUT:
            mode = "html"  # 浏览器在这里结束外来内容，回到 HTML 解析
        elif mode in {"svg", "text"} and tag == "font" and ({"size", "color", "face"} & set(props)):
            mode = "html"  # 带 size/color/face 的 <font> 才会结束外来内容
        elif tag == "math" and mode == "html":
            mode = "math"
        elif tag == "foreignobject" and mode in {"svg", "text"}:
            mode = "html"
        elif tag == "text" and mode == "svg":
            mode = "text"
        # MathML <annotation-xml> 的内容不会被浏览器绘制（与其 encoding 无关），因此不算集成点。
        integration = tag in _INTEGRATION_POINTS
        if integration:
            mode = "html"  # 集成点内部按 HTML 解析
        if tag == "foreignobject":
            # 只有 foreignObject 自己写了非零 width/height 才有盒子；Chrome 实测：
            # 缺省尺寸时即使父级 <svg> 有尺寸也整片空白（dark=0）。
            if _box_size(props, "width") is None or _box_size(props, "height") is None:
                hidden = True
        if tag == "annotation-xml" and "encoding" in props:
            hidden = True  # 带 encoding 的 annotation-xml 子树不绘制（Chrome 实测 dark=0）
        self.stack.append(_Frame(tag, mode, hidden, values, integration,
                                      (props.get("width", "").strip(), props.get("height", "").strip())))

    def handle_startendtag(self, tag, attrs):
        # HTML 非空标签的斜杠不代表闭合；不按 XML 猜测其后文字属于哪里。
        if self.stack[-1].mode == "html" and tag not in _VOID and tag != "svg":
            raise ValueError("HTML 非空标签使用了自闭合写法")
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                if tag not in _INLINE and tag not in _SKIP:
                    self.parts.append(" ")
                break

    def unknown_decl(self, data):
        # CDATA 只在 SVG 中是文字；HTML 中的同样写法按非文本处理。
        if data.startswith("CDATA[") and self.stack[-1].mode in {"svg", "text"}:
            self.handle_data(data[6:])

    def handle_data(self, data):
        frame = self.stack[-1]
        props = frame.properties
        if frame.hidden or frame.mode not in {"html", "text", "math"}:
            return
        # visibility、font-size、color 可被子级覆盖，必须在实际文字节点判断。
        if props["visibility"] in {"hidden", "collapse"} or _ZERO.fullmatch(props["font-size"]):
            return
        if frame.mode in {"html", "math"}:
            # MathML 文字和 HTML 一样由 color 决定是否绘制，fill/stroke 只管 SVG。
            if props["color"] == "transparent":
                return
        else:
            def painted(name):
                color = props["color"] if props[name] == "currentcolor" else props[name]
                return color not in {"transparent", "none"} and not _ZERO.fullmatch(props[name + "-opacity"])

            fill = painted("fill")
            stroke = painted("stroke") and not _ZERO.fullmatch(props["stroke-width"])
            if not (fill or stroke):
                return
        self.parts.append(data)


def watermark_in_text(html: str, code: str) -> bool | None:
    parser = _ArtworkText()
    try:
        parser.feed(html)
        parser.close()
    except (ValueError, AssertionError):
        # 异常标记不应导致可预览的作品丢失，也不能当作检测成功。
        return None
    pattern = r"(?<![A-Za-z0-9])" + re.escape(code) + r"(?![A-Za-z0-9])"
    return re.search(pattern, "".join(parser.parts)) is not None
