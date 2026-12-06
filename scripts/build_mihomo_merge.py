#!/usr/bin/env python3
"""Fast parallel merger & pruner for Mihomo YAML rule-sets (called by build_mihomo.sh)."""
from __future__ import annotations

import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rule_opt

ROOT = Path(os.environ.get("GITHUB_WORKSPACE") or Path(__file__).resolve().parents[1])


def read_urls(path: Path) -> list[str]:
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def fetch(url: str, retries: int = 3) -> bytes:
    if url.startswith("local://personal/"):
        rel = url.removeprefix("local://personal/")
        local_path = (ROOT / "config" / "personal" / rel).resolve()
        personal_root = (ROOT / "config" / "personal").resolve()
        if personal_root not in local_path.parents:
            raise ValueError(f"invalid local personal source path: {url}")
        return local_path.read_bytes()
    req = urllib.request.Request(url, headers={"User-Agent": "proxy-rules-builder/1.0"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError):
            if attempt + 1 == retries:
                raise
            time.sleep(attempt + 1)
    raise RuntimeError(f"failed to fetch {url}")


def fetch_many(urls: list[str]) -> list[bytes]:
    if not urls:
        return []
    workers = max(1, min(int(os.environ.get("FETCH_WORKERS", "8")), len(urls)))
    if workers == 1:
        return [fetch(u) for u in urls]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(fetch, urls))


def merge_group(name: str, txt_file: Path, out_yaml: Path) -> None:
    urls = read_urls(txt_file)
    if not urls:
        raise ValueError(f"no source URLs configured in {txt_file}")

    seen: set[str] = set()
    merged: list[str] = []
    for url, content in zip(urls, fetch_many(urls)):
        print(f"  - Download: {url}")
        data = rule_opt.fast_yaml_load(content)
        rules = data.get("payload", data.get("rules")) if isinstance(data, dict) else data
        if not isinstance(rules, list) or not rules or any(not isinstance(r, str) for r in rules):
            raise ValueError(f"invalid or empty rules YAML: {url}")
        for raw in rules:
            s = raw.strip()
            if not s or s.startswith("#"):
                continue
            if name == "Direct" and s == "+.micu.hk":
                continue
            if s not in seen:
                seen.add(s)
                merged.append(s)

    before = len(merged)
    pruned = rule_opt.prune_mihomo_domains(merged)
    if not pruned:
        raise ValueError(f"generated {name} payload is empty")

    # Emit compact YAML directly (faster than yaml.dump on 110k strings)
    lines = ["payload:"]
    for item in pruned:
        # Quote strings starting with YAML indicators (+, *, ., !, @, etc.) or containing special chars
        escaped = item.replace("\\", "\\\\").replace('"', '\\"')
        if item[0] in "+*.!@&%`{}[],?:#|>-'" or any(c in item for c in ": #"):
            lines.append(f'  - "{escaped}"')
        else:
            lines.append(f"  - {item}")
    out_yaml.parent.mkdir(parents=True, exist_ok=True)
    out_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"  -> {name}: {before:,} -> {len(pruned):,} rules (pruned {before - len(pruned):,} redundant)")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        print("Usage: build_mihomo_merge.py <name> <txt_file> <out_yaml>", file=sys.stderr)
        raise SystemExit(2)
    merge_group(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
