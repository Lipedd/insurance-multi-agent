"""MinerU SDK 下载适配：本机代理的 Fake-IP DNS 会导致 CDN TLS 握手失败。"""
import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

import httpx
from mineru import MinerU
from mineru._zip import parse_zip


class InsuranceMinerU(MinerU):
    def _download_and_parse(self, result):
        try:
            return super()._download_and_parse(result)
        except httpx.ConnectError:
            parts = urlsplit(result.zip_url)
            # 只针对已确认的官方 CDN + Fake-IP 故障，其他错误仍然抛出。
            if (parts.scheme != "https" or parts.hostname != "cdn-mineru.openxlab.org.cn"
                    or ipaddress.ip_address(socket.gethostbyname(parts.hostname))
                    not in ipaddress.ip_network("198.18.0.0/15")):
                raise
            with httpx.Client(trust_env=False, timeout=httpx.Timeout(30, read=300)) as client:
                dns = client.get("https://dns.alidns.com/resolve", params={"name": parts.hostname, "type": "A"})
                dns.raise_for_status()
                addresses = [entry["data"] for entry in dns.json().get("Answer", [])
                             if entry.get("type") == 1 and ipaddress.ip_address(entry["data"]).is_global]
                if not addresses:
                    raise RuntimeError("MinerU CDN 真实 DNS 解析失败")
                # 保留 Host、TLS SNI 和证书校验，仅替换连接目标 IP，不修改系统代理/DNS。
                response = client.get(
                    urlunsplit(("https", addresses[0], parts.path, parts.query, "")),
                    headers={"Host": parts.hostname},
                    extensions={"sni_hostname": parts.hostname.encode()},
                )
                response.raise_for_status()
            parsed = parse_zip(response.content, task_id=result.task_id, filename=result.filename)
            parsed.zip_url = result.zip_url
            return parsed
