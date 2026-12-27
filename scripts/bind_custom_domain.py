#!/usr/bin/env python3
"""Check domain availability, DNS delegation, and HTTPS endpoint readiness for Access Lag Atlas.

Pure read-only diagnostic helper. Never bypasses payment or registrar checkouts.

Usage:
  python3 scripts/bind_custom_domain.py --domain accesslagatlas.org
"""
from __future__ import annotations

import argparse
import json
import socket
import ssl
import urllib.error
import urllib.request

NETLIFY_TARGET = "access-lag-atlas.netlify.app"
NETLIFY_SITE_ID = "1387c704-dcbb-4dc2-a553-e0849459cca5"


def check_rdap_org(domain: str) -> tuple[str, str]:
    url = f"https://rdap.publicinterestregistry.org/rdap/domain/{domain}"
    req = urllib.request.Request(url, headers={"Accept": "application/rdap+json", "User-Agent": "AccessLagAtlas/1.2.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            status = ", ".join(data.get("status", []))
            return "REGISTERED", f"HTTP {resp.status} ({status or 'active'})"
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return "AVAILABLE", "HTTP 404 from authoritative PIR RDAP (not registered)"
        return "UNKNOWN", f"HTTP {exc.code}"
    except Exception as exc:
        return "UNKNOWN", str(exc)


def check_dns(host: str) -> tuple[bool, list[str]]:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = sorted({info[4][0] for info in infos})
        return True, ips
    except socket.gaierror:
        return False, []


def check_https_health(host: str) -> tuple[bool, str]:
    url = f"https://{host}/health"
    req = urllib.request.Request(url, headers={"User-Agent": "AccessLagAtlas/1.2.0"})
    try:
        with urllib.request.urlopen(req, timeout=10, context=ssl.create_default_context()) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return True, f"HTTP {resp.status} · dataset_version={body.get('dataset_version')} · status={body.get('status')}"
    except Exception as exc:
        return False, str(exc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify custom domain registration, DNS, and HTTPS health.")
    parser.add_argument("--domain", default="accesslagatlas.org", help="Apex custom domain to inspect.")
    args = parser.parse_args(argv)

    domain = args.domain.strip().lower()
    print(f"Access Lag Atlas — Custom Domain Readiness Check ({domain})")
    print("=" * 64)

    if domain.endswith(".org"):
        rdap_state, rdap_detail = check_rdap_org(domain)
        print(f"1. PIR RDAP Status : {rdap_state} — {rdap_detail}")
    else:
        rdap_state = "CHECK_REGISTRAR"
        print("1. RDAP Status     : Check registrar directly (non-.org TLD)")

    apex_ok, apex_ips = check_dns(domain)
    www_ok, www_ips = check_dns(f"www.{domain}")
    print(f"2. Apex DNS ({domain})     : {'RESOLVED ' + str(apex_ips) if apex_ok else 'NOT RESOLVED YET'}")
    print(f"3. WWW  DNS (www.{domain}) : {'RESOLVED ' + str(www_ips) if www_ok else 'NOT RESOLVED YET'}")

    if apex_ok:
        tls_ok, tls_detail = check_https_health(domain)
        print(f"4. Live HTTPS /health      : {'OK — ' + tls_detail if tls_ok else 'NOT READY — ' + tls_detail}")
    else:
        tls_ok = False
        print("4. Live HTTPS /health      : Waiting on registration + DNS CNAME")

    print("\nTarget Netlify Site:")
    print(f"  Site ID  : {NETLIFY_SITE_ID}")
    print(f"  Origin   : https://{NETLIFY_TARGET}")
    if rdap_state == "AVAILABLE":
        print(
            "\nNext Action:\n"
            f"  1. Register `{domain}` in Cloudflare Registrar (~$10.11/yr at-cost): https://dash.cloudflare.com/\n"
            f"  2. Add CNAME `@` -> `{NETLIFY_TARGET}` (DNS-only / grey cloud) and `www` -> `{NETLIFY_TARGET}`.\n"
            f"  3. Add `{domain}` under Netlify Domain Management (site {NETLIFY_SITE_ID}) for automatic TLS.\n"
            "  4. Re-run this script to verify live HTTPS /health."
        )
    elif apex_ok and tls_ok:
        print(f"\nALL GREEN: https://{domain} is live and serving Access Lag Atlas!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
