import ipaddress
from urllib.parse import unquote, urlsplit, urlunsplit


def normalize_base_url(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 512:
        raise ValueError("请填写有效的 Base URL")
    value = value.strip()
    if any(ord(c) <= 32 for c in value) or "\\" in value:
        raise ValueError("Base URL 不能包含空白、控制字符或反斜杠")
    try:
        url = urlsplit(value)
        host = (url.hostname or "").lower().rstrip(".")
        port = url.port
    except ValueError:
        raise ValueError("Base URL 格式或端口不正确") from None
    if url.scheme not in {"http", "https"} or not host or url.username or url.password or url.query or url.fragment:
        raise ValueError("Base URL 只允许 HTTP(S)，不能包含账号、密码、查询参数或片段")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("Base URL 端口超出范围")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if host in {"metadata.google.internal", "metadata.azure.internal"} or (ip and (ip.is_link_local or ip.is_multicast or ip.is_unspecified)):
        raise ValueError("不允许使用元数据、链路本地或未指定地址")
    local_name = host == "localhost" or host == "host.docker.internal" or "." not in host or host.endswith((".local", ".localhost", ".internal"))
    if url.scheme == "http" and not ((ip and (ip.is_private or ip.is_loopback)) or (not ip and local_name)):
        raise ValueError("公网模型服务必须使用 HTTPS；HTTP 仅用于本机、私网 IP 或内部主机名")
    path = url.path.rstrip("/")
    decoded = unquote(path)
    if any(part in {".", ".."} for part in decoded.split("/")) or "\\" in decoded or any(ord(c) < 32 for c in decoded):
        raise ValueError("Base URL 路径不合法")
    if path.endswith("/v1"):
        path = path[:-3]
    netloc = f"[{host}]" if ":" in host else host.encode("idna").decode("ascii")
    if port is not None:
        netloc += f":{port}"
    return urlunsplit((url.scheme, netloc, path, "", ""))
