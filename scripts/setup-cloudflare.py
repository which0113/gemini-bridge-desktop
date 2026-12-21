#!/usr/bin/env python3
"""配置 Gemini Bridge 的 Cloudflare DNS 记录和隧道 ingress 规则。

用法：
  set CF_API_TOKEN=你的token
  python scripts/setup-cloudflare.py --account ACCOUNT_ID --zone ZONE_ID \
      --tunnel TUNNEL_ID --host gemini.example.com --port 47645

API token 需要权限：Zone:DNS:Edit（限定到该域名）+ Cloudflare Tunnel:Edit。
本仓库不存储任何密钥——token 通过 CF_API_TOKEN 环境变量传入。
"""
import argparse
import json
import os
import sys
import urllib.request


API = "https://api.cloudflare.com/client/v4"


def call(method, path, token, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = json.load(resp)
    if not result.get("success"):
        raise RuntimeError(f"{method} {path} 失败：{result.get('errors')}")
    return result.get("result")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--account", required=True, help="Cloudflare 账户 ID")
    p.add_argument("--zone", required=True, help="域名对应的 Zone ID")
    p.add_argument("--tunnel", required=True, help="隧道 ID")
    p.add_argument("--host", required=True, help="完整主机名，如 gemini.example.com")
    p.add_argument("--port", type=int, default=47645)
    args = p.parse_args()

    token = os.environ.get("CF_API_TOKEN")
    if not token:
        sys.exit("错误：请先设置 CF_API_TOKEN 环境变量。")

    label = args.host.split(".", 1)[0] if "." in args.host else args.host

    # 1. 隧道 ingress：域名 -> localhost:端口，末尾加兜底 404。
    cfg = call(
        "PUT",
        f"/accounts/{args.account}/cfd_tunnel/{args.tunnel}/configurations",
        token,
        {
            "config": {
                "ingress": [
                    {"hostname": args.host, "service": f"http://localhost:{args.port}"},
                    {"service": "http_status:404"},
                ],
                "originRequest": {"noTLSVerify": True},
            }
        },
    )
    print(f"ingress 已配置（版本 {cfg.get('version')}）")

    # 2. DNS CNAME -> 隧道的 cfargotunnel.com 地址（可重复执行）。
    existing = call(
        "GET",
        f"/zones/{args.zone}/dns_records?name={args.host}",
        token,
    )
    target = f"{args.tunnel}.cfargotunnel.com"
    if existing:
        rec = existing[0]
        call("PATCH", f"/zones/{args.zone}/dns_records/{rec['id']}", token,
             {"type": "CNAME", "name": args.host, "content": target, "proxied": True})
        print(f"DNS 已更新：{args.host} -> {target}")
    else:
        call("POST", f"/zones/{args.zone}/dns_records", token,
             {"type": "CNAME", "name": label, "content": target, "ttl": 1, "proxied": True})
        print(f"DNS 已创建：{args.host} -> {target}")

    print("完成。运行 scripts/verify.bat 验证。")


if __name__ == "__main__":
    main()
