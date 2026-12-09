"""Look up approximate network location via GeoJS."""

from ipaddress import IPv6Address, ip_address

import httpx
from langchain_core.tools import BaseTool, ToolException, tool


GEOJS_URL = "https://get.geojs.io/v1/ip/geo"


def create_location_tool(client_ip: str | None = None, *, allow_egress_lookup: bool = True) -> BaseTool:
    address = None
    if client_ip:
        try:
            address = ip_address(client_ip)
        except ValueError:
            pass
    if isinstance(address, IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    public_ip = str(address) if address and address.is_global and not address.is_multicast and "%" not in str(address) else None

    @tool
    def get_approximate_location_by_ip() -> dict[str, str]:
        """用户询问当前位置或要求按当前位置提供服务时，查询本次访问的 IP 粗略位置。

        返回可用的省市、国家和时区。VPN 或代理可能影响结果。无法定位时，请询问用户所在城市。
        """
        if public_ip:
            url, source = f"{GEOJS_URL}/{public_ip}.json", "client_ip"
        elif allow_egress_lookup:
            url, source = f"{GEOJS_URL}.json", "network_egress_ip"
        else:
            raise ToolException("无法从当前连接获取可定位的公网 IP，请提供所在城市")

        try:
            response = httpx.get(url, timeout=5.0, follow_redirects=False)
        except httpx.RequestError:
            raise ToolException("暂时无法连接 IP 定位服务，请提供所在城市") from None
        if response.status_code == 429:
            raise ToolException("IP 定位服务请求过于频繁，请提供所在城市")
        if response.status_code != 200:
            raise ToolException("IP 定位服务暂时不可用，请提供所在城市")

        try:
            data = response.json()
        except ValueError:
            data = None
        location = {}
        if isinstance(data, dict):
            for field in ("country", "region", "city", "timezone"):
                value = data.get(field)
                if isinstance(value, str) and value.strip():
                    location[field] = value.strip()
        if not any(field in location for field in ("country", "region", "city")):
            raise ToolException("IP 定位服务未返回地区信息，请提供所在城市")
        return {"provider": "GeoJS", "source": source, "precision": "approximate", **location}

    return get_approximate_location_by_ip
