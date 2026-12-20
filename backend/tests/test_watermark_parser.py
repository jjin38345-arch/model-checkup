"""Static watermark parsing regressions. Fixed markup only; no browser or network."""
import pytest

from app.scoring import score_html_anim
from app.watermark import watermark_in_text


@pytest.mark.parametrize(("markup", "expected"), [
    ("<svg><g visibility=\"hidden\"><text visibility=\"visible\">ABC234</text></g></svg>", True),
    ("<svg><g visibility=\"hidden\"><text>ABC234</text></g></svg>", False),
    ("<svg style=\"visibility:hidden!important\"><text style=\"visibility:visible\">ABC234</text></svg>", True),
    ("<svg font-size=\"0\"><text font-size=\"16\">ABC234</text></svg>", True),
    ("<svg font-size=\"0\"><text>ABC234</text></svg>", False),
    ("<svg font-size=\"0pt\"><text>ABC234</text></svg>", False),
    ("<svg font-size=\"0dvh\"><text>ABC234</text></svg>", False),
    ("<svg opacity=\"0%\"><text>ABC234</text></svg>", False),
    ("<svg font-size=\"0\"><text font-size=\"initial\">ABC234</text></svg>", True),
    ("<svg visibility=\"hidden\"><text visibility=\"initial\">ABC234</text></svg>", True),
    ("<svg visibility=\"hidden\"><text visibility=\"unset\">ABC234</text></svg>", False),
    ("<svg font-size=\"0\"><text font-size=\"inherit\">ABC234</text></svg>", False),
    ("<div style=\"visibility:hidden\"><span style=\"visibility:visible\">ABC234</span></div>", True),
    ("<div style=\"font-size:0\"><span style=\"font-size:16px\">ABC234</span></div>", True),
    ("<div style=\"color:transparent\"><span style=\"color:black\">ABC234</span></div>", True),
    ("<div style=\"color:transparent\"><span>ABC234</span></div>", False),
    ("<svg opacity=\"0\"><text opacity=\"1\">ABC234</text></svg>", False),
    ("<svg style=\"display:none\"><text style=\"display:block\">ABC234</text></svg>", False),
    ("<div hidden><span style=\"display:block\">ABC234</span></div>", False),
])
def test_inheritable_styles(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize(("markup", "expected"), [
    ("<svg><text color=\"transparent\" fill=\"black\">ABC234</text></svg>", True),
    ("<svg><text color=\"transparent\">ABC234</text></svg>", True),
    ("<svg><text color=\"transparent\" fill=\"currentColor\">ABC234</text></svg>", False),
    ("<svg color=\"transparent\" fill=\"currentColor\"><text color=\"black\">ABC234</text></svg>", True),
    ("<svg color=\"black\"><text color=\"currentColor\" fill=\"currentColor\">ABC234</text></svg>", True),
    ("<svg fill=\"none\"><text fill=\"inherit\">ABC234</text></svg>", False),
    ("<svg fill=\"none\"><text fill=\"unset\">ABC234</text></svg>", False),
    ("<svg fill=\"none\"><text fill=\"initial\">ABC234</text></svg>", True),
    ("<svg fill=\"none\" stroke=\"black\"><text stroke=\"inherit\">ABC234</text></svg>", True),
    ("<svg fill=\"none\"><text stroke=\"inherit\">ABC234</text></svg>", False),
    ("<svg><text fill=\"none\" stroke=\"black\" stroke-width=\"0\">ABC234</text></svg>", False),
    ("<svg fill=\"none\" stroke=\"black\" stroke-width=\"0\"><text stroke-width=\"inherit\">ABC234</text></svg>", False),
    ("<svg fill=\"none\" stroke=\"black\" stroke-width=\"0\"><text stroke-width=\"1\">ABC234</text></svg>", True),
    ("<svg fill=\"none\" stroke=\"black\" stroke-opacity=\"0\"><text stroke-opacity=\"unset\">ABC234</text></svg>", False),
    ("<svg fill-opacity=\"0\"><text fill-opacity=\"inherit\">ABC234</text></svg>", False),
    ("<svg fill-opacity=\"0\"><text fill-opacity=\"initial\">ABC234</text></svg>", True),
])
def test_svg_paint(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize(("markup", "expected"), [
    ("<svg><text style=\"opacity:0!important;opacity:1\">ABC234</text></svg>", False),
    ("<svg><text style=\"opacity:1!important;opacity:0\">ABC234</text></svg>", True),
    ("<svg><text style=\"opacity:0!important;opacity:1!important\">ABC234</text></svg>", True),
    ("<svg><text style=\"opacity:0 ! IMPORTANT ;opacity:1\">ABC234</text></svg>", False),
    ("<svg><text opacity=\"0\" style=\"opacity:1\">ABC234</text></svg>", True),
    ("<svg><text style=\"fill:none!important;fill:black\">ABC234</text></svg>", False),
    ("<svg style=\"fill:none!important\"><text style=\"fill:black\">ABC234</text></svg>", True),
    ("<svg style=\"fill:none\"><text style=\"fill:inherit!important;fill:black\">ABC234</text></svg>", False),
])
def test_inline_priority(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize(("markup", "expected"), [
    ("<svg><text><![CDATA[ABC234]]></text></svg>", True),
    ("<svg><text>ABC<tspan><![CDATA[234]]></tspan></text></svg>", True),
    ("<svg><text><![CDATA[ABC&#50;34]]></text></svg>", False),
    ("<svg><![CDATA[ABC234]]></svg>", False),
    ("<div><![CDATA[ABC234]]></div>", False),
    ("<svg><foreignObject><![CDATA[ABC234]]></foreignObject></svg>", False),
    ("<svg><title><![CDATA[ABC234]]></title></svg>", False),
    ("<svg><script><![CDATA[ABC234]]></script></svg>", False),
    ("<svg><text>ABC<title>提示</title>234</text></svg>", True),
    ("<svg><text>ABC<desc>说明</desc>234</text></svg>", True),
    ("<svg><text>ABC<title/>234</text></svg>", True),
    ("<svg><text>ABC<script>234</script></text></svg>", False),
    ("<svg><text>ABC&#50;34</text></svg>", True),
    ("<svg><text>XABC2345</text></svg>", False),
    ("<svg><text>abc234</text></svg>", False),
    ("<svg><!-- ABC234 --><text title=\"ABC234\">other</text></svg>", False),
])
def test_svg_text_and_metadata(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize(("markup", "expected"), [
    ("<ul><li hidden>x<ul><li>ABC234</li></ul></li></ul>", False),
    ("<div><p hidden>x<button><p>ABC234</p></button></div>", False),
    ("<form><p hidden>x<form>ABC234</form></form>", False),
    ("<div><p hidden>x<center>ABC234</center></div>", True),
    ("<div><p hidden>x<dialog open>ABC234</dialog></div>", True),
    ("<div><p hidden>x<dialog>ABC234</dialog></div>", False),  # closed dialog is display:none
    ("<button><button>ABC234</button></button>", True),
    ("<button hidden>x<button>ABC234</button></button>", True),
    ("<table><tbody><tr><td>ABC234</td></tr></tbody></table>", True),
    ("<table><td hidden>x<tr>ABC234</table>", True),
    ("<table><thead hidden><tr><td>x<tbody>ABC234</table>", True),
    ("<table><tr hidden><td>x<tr><td>ABC234</table>", True),  # new row closes old hidden row
    ("<table><tr style=\"display:none\"><td>x<tr>ABC234</table>", True),
    ("<table><tr hidden><td>x<td>ABC234</table>", False),  # same hidden row: still hidden
    ("<table><caption hidden>x<tr><td>ABC234</table>", True),
    ("<dialog style=\"display:block\">ABC234</dialog>", True),
    ("<table><svg><tbody></tbody>ABC234</table>", False),  # foreign content is not a table section
    # 隐式闭合不跨 SVG/MathML 外来内容：caption[hidden] 里的文字仍然不可见。
    ("<table><caption hidden>x<svg><tr><td>ABC234", False),
    ("<table><caption hidden>x<math><tr><td>ABC234", False),
    ("<svg width=\"400\" height=\"200\"><foreignObject width=\"400\" height=\"200\"><table><caption hidden>x<tr><td>ABC234</table></foreignObject></svg>", True),  # Chrome: caption 内 tr 关闭 caption，且 foreignObject 有尺寸
    # 只有合法的 display 关键字才算作者显式显示；bogus/非 display 属性仍按未打开 dialog 处理。
    ("<dialog style=\"display:grid\">ABC234</dialog>", True),
    ("<dialog style=\"display:bogus\">ABC234</dialog>", False),
    ("<dialog display=\"block\">ABC234</dialog>", False),
    ("<dialog style=\"display:none /* hide */\">ABC234</dialog>", False),
    # CSS-wide 与多关键字 display 也算作者显式设置（浏览器对关闭 dialog 可见）。
    ("<dialog style=\"display:initial\">ABC234</dialog>", True),
    ("<dialog style=\"display:unset\">ABC234</dialog>", True),
    ("<dialog style=\"display:inline flow-root\">ABC234</dialog>", True),
    # revert/revert-layer 回退到 UA 的 dialog:not([open]){display:none}，仍算隐藏。
    ("<dialog style=\"display:revert\">ABC234</dialog>", False),
    ("<dialog style=\"display:revert-layer\">ABC234</dialog>", False),
    # 非法声明被浏览器丢弃，生效值是最后一条合法声明；含 none 的组合一律无效。
    ("<dialog style=\"display:initial;display:bogus\">ABC234</dialog>", True),
    ("<dialog style=\"display:block;display:none\">ABC234</dialog>", False),
    ("<dialog style=\"display:inline none\">ABC234</dialog>", False),
    # 外来内容里的 HTML 集成点（foreignObject / mtext）内按 HTML 规则处理。
    # 集成点里的文字仍在外层 hidden caption 内，浏览器整段不绘制。
    ("<table><caption hidden>x<svg><foreignObject><tr><td>ABC234", True),  # Chrome: tr/td 被 foster 到 table，可见
    ("<table><caption hidden>x<math><mtext><tr><td>ABC234", True),  # Chrome: mtext 内 tr 关闭 caption
    # 同一写法没有隐藏祖先时可见。
    ("<table><caption>x<svg><foreignObject><tr><td>ABC234", True),
    ("<math><mtext>ABC234</mtext></math>", True),
    # MathML 文字与 HTML 一样由 color 决定；fill/stroke 只管 SVG。
    ("<math><mi fill=\"none\">ABC234</mi></math>", True),
    ("<math><mn fill-opacity=\"0\">ABC234</mn></math>", True),
    ("<math><mi style=\"color:transparent\">ABC234</mi></math>", False),
    ("<svg><text fill=\"none\">ABC234</text></svg>", False),
    # foreignObject 缺省/零尺寸不绘制；显式尺寸或父 svg 有尺寸才绘制。
    ("<svg><foreignObject><p>ABC234</p></foreignObject></svg>", False),
    ("<svg><foreignObject width=\"0\" height=\"20\"><p>ABC234</p></foreignObject></svg>", False),
    ("<svg width=\"200\" height=\"100\"><foreignObject><p>ABC234</p></foreignObject></svg>", False),  # Chrome: fO 无自身尺寸即空白
    ("<svg><foreignObject width=\"200\" height=\"100\"><p>ABC234</p></foreignObject></svg>", True),
    # SVG 里的 HTML 标签会让浏览器结束外来内容、按 HTML 渲染文字。
    # 科学计数法的尺寸合法（Chrome 可见）。
    ("<svg><foreignObject width=\"2e2\" height=\"100\"><p>ABC234</p></foreignObject></svg>", True),
    # 裸 <font> 在 SVG 里不绘制；带 size/color/face 才结束外来内容。
    ("<svg width=\"200\" height=\"100\"><font>ABC234</font></svg>", False),
    ("<svg width=\"200\" height=\"100\"><font size=\"40\">ABC234</font></svg>", True),
    ("<svg><p>ABC234</p></svg>", True),    ("<svg><div>ABC234</div></svg>", True),
    ("<svg><tr>ABC234</tr></svg>", False),    # 表格里再出现 table 会结束外层 caption（HTML in-caption 规则）。
    ("<table><caption hidden>x<table><tr><td>ABC234", False),  # Chrome: 内层 table 仍在 caption 内    # annotation-xml 只有 encoding 为 HTML/XHTML 才是集成点。
    ("<math><annotation-xml encoding=\"text/html\"><tr><td>ABC234", False),  # Chrome 不绘制 annotation-xml
    ("<math><annotation-xml encoding=\"image/png\"><tr><td>ABC234", False),
    ("<math><annotation-xml><tr><td>ABC234", True),  # Chrome: 无 encoding 时按 MathML 正常绘制
    ("<math><mi>ABC234</mi></math>", True),
    ("<math><annotation-xml encoding=\"image/png\"><mi>ABC234</mi></annotation-xml></math>", False),  # Chrome: 带 encoding 的子树不绘制  # Chrome: 注解里的 MathML 文本会绘制
])
def test_implied_end_tags_respect_html_scopes(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize(("markup", "expected"), [
    ("<div><p hidden>x<p>ABC234</div>", True),
    ("<div><li hidden>x<li>ABC234</div>", True),
    ("<div><p hidden>x</p>ABC234</div>", True),
    ("<div><p hidden>x<div>ABC234</div>", True),
    ("<div><p hidden>x</p><p hidden>ABC234</p></div>", False),
])
def test_html_implied_end_tags_follow_browser_closing(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize(("markup", "expected"), [
    ("<html><body><svg></svg><div hidden/>ABC234</body></html>", None),
    ("<html><body><svg></svg><script/>ABC234</script></body></html>", None),
    ("<html><body><svg></svg><style/>ABC234</style></body></html>", None),
    ("<div/>ABC234", None),
    ("<svg><foreignObject><div/>ABC234</foreignObject></svg>", None),
    ("<html><body><svg><g/><text>ABC234</text></svg></body></html>", True),
    ("<svg><foreignObject/><text>ABC234</text></svg>", True),
    ("<div><br/><img src=\"x\"/>ABC234</div>", True),
    ("<svg><text/>ABC234</svg>", False),
])
def test_self_closing_elements(markup, expected):
    assert watermark_in_text(markup, "ABC234") is expected


@pytest.mark.parametrize("markup", [
    "<html><body><svg></svg><script/>ABC234</script></body></html>",
    "<svg>" + "<g>" * 300 + "<text>ABC234</text>" + "</g>" * 300 + "</svg>",
])
def test_inconclusive_parser_keeps_manual_preview(markup):
    result = score_html_anim(markup, "ABC234")
    assert result["watermark_text_found"] is None
    assert result["status"] == "review" and result["score"] is None
    assert markup in result["artifact_html"]


def test_no_watermark_remains_optional():
    result = score_html_anim("<svg><text>ABC234</text></svg>")
    assert "watermark_text_found" not in result
    assert result["status"] == "review" and result["score"] is None
