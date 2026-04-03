#!/usr/bin/env python3
"""mdlinks - Extract, list, and check links from Markdown files.

Usage:
    mdlinks list README.md                # list all links
    mdlinks check README.md               # check links (HEAD requests)
    mdlinks check README.md --external    # only external links
    mdlinks stats README.md               # link statistics
    mdlinks list *.md --format json       # JSON output
"""
import argparse
import glob
import json
import os
import re
import ssl
import sys
import urllib.request
import urllib.error
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed


LINK_RE = re.compile(r'\[([^\]]*)\]\(([^)]+)\)')
REF_RE = re.compile(r'^\[([^\]]+)\]:\s+(\S+)', re.MULTILINE)
AUTOLINK_RE = re.compile(r'<(https?://[^>]+)>')
BARE_URL_RE = re.compile(r'(?<!\()(?<!")(https?://\S+?)(?=[)\s,\]>"]|$)')


def extract_links(filepath: str) -> list[dict]:
    """Extract all links from a markdown file."""
    with open(filepath, 'r', errors='replace') as f:
        content = f.read()

    links = []
    seen = set()

    for m in LINK_RE.finditer(content):
        url = m.group(2).split()[0]  # handle "url title"
        if url not in seen:
            links.append({"text": m.group(1), "url": url, "type": "inline", "file": filepath})
            seen.add(url)

    for m in REF_RE.finditer(content):
        url = m.group(2)
        if url not in seen:
            links.append({"text": m.group(1), "url": url, "type": "reference", "file": filepath})
            seen.add(url)

    for m in AUTOLINK_RE.finditer(content):
        url = m.group(1)
        if url not in seen:
            links.append({"text": "", "url": url, "type": "autolink", "file": filepath})
            seen.add(url)

    return links


def is_external(url: str) -> bool:
    return url.startswith(("http://", "https://"))


def check_url(url: str, timeout: int = 10) -> dict:
    """Check if a URL is reachable."""
    if not is_external(url):
        # Local file check
        path = url.split("#")[0].split("?")[0]
        exists = os.path.exists(path)
        return {"url": url, "status": 200 if exists else 404, "ok": exists, "error": None if exists else "File not found"}

    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, method="HEAD")
    req.add_header("User-Agent", "mdlinks/1.0 (link checker)")
    try:
        resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
        return {"url": url, "status": resp.status, "ok": True, "error": None}
    except urllib.error.HTTPError as e:
        # Some servers reject HEAD, try GET
        if e.code == 405 or e.code == 403:
            try:
                req2 = urllib.request.Request(url, method="GET")
                req2.add_header("User-Agent", "mdlinks/1.0")
                resp = urllib.request.urlopen(req2, timeout=timeout, context=ctx)
                return {"url": url, "status": resp.status, "ok": True, "error": None}
            except Exception:
                pass
        return {"url": url, "status": e.code, "ok": False, "error": str(e.reason)}
    except Exception as e:
        return {"url": url, "status": 0, "ok": False, "error": str(e)[:80]}


def cmd_list(args):
    files = expand_files(args.files)
    all_links = []
    for f in files:
        all_links.extend(extract_links(f))

    if args.external:
        all_links = [l for l in all_links if is_external(l["url"])]

    if args.format == "json":
        print(json.dumps(all_links, indent=2))
        return

    for l in all_links:
        text = l["text"][:40] if l["text"] else "(no text)"
        print(f"  [{l['type']:9s}] {text:40s} → {l['url']}")
    print(f"\n  Total: {len(all_links)} links")


def cmd_check(args):
    files = expand_files(args.files)
    all_links = []
    for f in files:
        all_links.extend(extract_links(f))

    if args.external:
        all_links = [l for l in all_links if is_external(l["url"])]

    urls = list({l["url"] for l in all_links})
    print(f"  Checking {len(urls)} unique URLs...")
    print()

    results = {}
    with ThreadPoolExecutor(max_workers=min(8, len(urls))) as pool:
        futures = {pool.submit(check_url, url, args.timeout): url for url in urls}
        for future in as_completed(futures):
            r = future.result()
            results[r["url"]] = r

    ok = sum(1 for r in results.values() if r["ok"])
    fail = len(results) - ok

    for url, r in sorted(results.items(), key=lambda x: (x[1]["ok"], x[0])):
        icon = "✅" if r["ok"] else "❌"
        status = r["status"] or "ERR"
        err = f" — {r['error']}" if r["error"] else ""
        print(f"  {icon} [{status:>3}] {url}{err}")

    print(f"\n  Results: {ok} OK, {fail} broken ({len(results)} total)")
    if fail:
        sys.exit(1)


def cmd_stats(args):
    files = expand_files(args.files)
    all_links = []
    for f in files:
        all_links.extend(extract_links(f))

    ext = [l for l in all_links if is_external(l["url"])]
    local = [l for l in all_links if not is_external(l["url"])]

    domains = Counter()
    for l in ext:
        try:
            domain = l["url"].split("/")[2]
            domains[domain] += 1
        except IndexError:
            pass

    print(f"  Total links:    {len(all_links)}")
    print(f"  External:       {len(ext)}")
    print(f"  Local/relative: {len(local)}")
    print(f"  Files scanned:  {len(files)}")

    if domains:
        print(f"\n  Top domains:")
        for domain, count in domains.most_common(10):
            print(f"    {count:>3}  {domain}")


def expand_files(patterns: list[str]) -> list[str]:
    files = []
    for p in patterns:
        if "*" in p or "?" in p:
            files.extend(glob.glob(p, recursive=True))
        elif os.path.isdir(p):
            files.extend(glob.glob(os.path.join(p, "**/*.md"), recursive=True))
        else:
            files.append(p)
    return [f for f in files if os.path.isfile(f)]


def main():
    parser = argparse.ArgumentParser(description="Markdown link extractor and checker")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="List links")
    p.add_argument("files", nargs="+")
    p.add_argument("--external", action="store_true")
    p.add_argument("--format", choices=["text", "json"], default="text")

    p = sub.add_parser("check", help="Check links")
    p.add_argument("files", nargs="+")
    p.add_argument("--external", action="store_true")
    p.add_argument("--timeout", type=int, default=10)

    p = sub.add_parser("stats", help="Link statistics")
    p.add_argument("files", nargs="+")

    args = parser.parse_args()
    {"list": cmd_list, "check": cmd_check, "stats": cmd_stats}[args.command](args)


if __name__ == "__main__":
    main()
