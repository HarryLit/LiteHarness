"""Conservative native-UI eligibility; forwarded headers can only restrict access."""

import ipaddress
import socket
from urllib.parse import urlsplit

import psutil
from fastapi import Request, HTTPException


def local_addresses():
    result = {"127.0.0.1", "::1"}
    for interfaces in psutil.net_if_addrs().values():
        for item in interfaces:
            if item.family in {socket.AF_INET, socket.AF_INET6}:
                result.add(item.address.split("%", 1)[0])
    return result


def local_host(value, addresses):
    value = value.strip().strip('"').strip("[]").split("%", 1)[0].lower()
    try:
        address = ipaddress.ip_address(value)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return address.is_loopback or str(address) in addresses
    except ValueError:
        return value in {"localhost", socket.gethostname().lower()}


def is_local_request(request: Request):
    addresses = local_addresses()
    if not request.client or not local_host(request.client.host, addresses):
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
            if not host or not local_host(host, addresses):
                return False
    for value in request.headers.get("x-forwarded-for", "").split(","):
        if value.strip() and not local_host(value, addresses):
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
                if not local_host(value, addresses):
                    return False
            elif key.lower() == "host":
                try:
                    host = urlsplit("//" + value.strip('"')).hostname
                except ValueError:
                    return False
                if not host or not local_host(host, addresses):
                    return False
    return True


def require_local(request: Request):
    if not is_local_request(request):
        raise HTTPException(403, "当前为远程或无法确认来源的访问，请使用网页文件目录。")
