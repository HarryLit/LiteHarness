"""Conservative native-UI eligibility; forwarded headers can only restrict access."""

import ipaddress
from urllib.parse import urlsplit

from fastapi import Request, HTTPException


LOCAL_HOSTS = {"localhost", "127.0.0.1"}
# An in-process capability, never deserialized from an HTTP header or request.
DESKTOP_IDENTITY = object()


def is_desktop_request(request: Request):
    return request.scope.get("liteharness.desktop_identity") is DESKTOP_IDENTITY


def is_loopback_peer(value):
    try:
        address = ipaddress.ip_address(value.strip())
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return address.is_loopback
    except ValueError:
        return False


def is_local_request(request: Request):
    if is_desktop_request(request):
        return True
    if not request.client or not is_loopback_peer(request.client.host) or not request.headers.get("host"):
        return False
    if request.headers.get("sec-fetch-site") == "cross-site":
        return False
    # Check browser-facing host as well as the peer. This avoids calling a reverse
    # proxy's loopback connection a local browser merely because of its socket IP.
    for header in ("host", "x-forwarded-host", "origin", "referer"):
        for item in request.headers.get(header, "").split(","):
            if not item.strip():
                continue
            try:
                host = urlsplit(item.strip() if "://" in item else "//" + item.strip()).hostname
            except ValueError:
                return False
            if host not in LOCAL_HOSTS:
                return False
    for value in request.headers.get("x-forwarded-for", "").split(","):
        if value.strip() and not is_loopback_peer(value):
            return False
    forwarded = request.headers.get("forwarded", "")
    for entry in forwarded.split(","):
        for part in entry.split(";"):
            key, _, value = part.strip().partition("=")
            if key.lower() == "for":
                value = value.strip('"')
                if value.startswith("["):
                    value = value.split("]", 1)[0][1:]
                elif value.count(":") == 1:
                    value = value.split(":", 1)[0]
                if not is_loopback_peer(value):
                    return False
            elif key.lower() == "host":
                try:
                    host = urlsplit("//" + value.strip('"')).hostname
                except ValueError:
                    return False
                if host not in LOCAL_HOSTS:
                    return False
    return True


def require_local(request: Request):
    if not is_local_request(request):
        raise HTTPException(403, "当前为远程或无法确认来源的访问，请使用网页文件目录。")
