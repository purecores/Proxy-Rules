#!/usr/bin/env python3
"""Shared high-performance rule optimizers: C-YAML loading, domain subsumption pruning, and CIDR collapsing."""
from __future__ import annotations

import ipaddress
from typing import Iterable, List, Sequence, Tuple

import yaml

try:  # pragma: no cover - depends on local libyaml build
    from yaml import CSafeLoader as FastLoader
    from yaml import CSafeDumper as FastDumper
except ImportError:  # pragma: no cover
    from yaml import SafeLoader as FastLoader  # type: ignore[assignment]
    from yaml import SafeDumper as FastDumper  # type: ignore[assignment]


def fast_yaml_load(content):
    """Load YAML using libyaml CSafeLoader when available (~10x faster than SafeLoader)."""
    return yaml.load(content, Loader=FastLoader)


def _has_parent_suffix(domain: str, suffixes: set[str], include_self: bool = False) -> bool:
    """Return True if any ancestor suffix of `domain` (or `domain` itself when include_self=True) is in `suffixes`."""
    d = domain.lower()
    if include_self and d in suffixes:
        return True
    idx = d.find(".")
    while idx != -1:
        parent = d[idx + 1:]
        if parent in suffixes:
            return True
        idx = d.find(".", idx + 1)
    return False


def prune_mihomo_domains(rules: Sequence[str]) -> List[str]:
    """Remove redundant Mihomo domain rules subsumed by an existing `+.parent` suffix, preserving order."""
    suffixes: set[str] = set()
    for raw in rules:
        s = raw.strip()
        if s.startswith("+.") and "*" not in s:
            dom = s[2:].strip().lower().lstrip(".")
            if dom:
                suffixes.add(dom)

    if not suffixes:
        return list(rules)

    out: List[str] = []
    seen: set[str] = set()
    for raw in rules:
        s = raw.strip()
        if not s:
            continue
        if s.startswith("+.") and "*" not in s:
            dom = s[2:].strip().lower().lstrip(".")
            if not dom or _has_parent_suffix(dom, suffixes, include_self=False):
                continue
            key = "+." + dom
        elif "," not in s and "*" not in s:
            dom = s.lower().lstrip(".")
            if not dom or _has_parent_suffix(dom, suffixes, include_self=True):
                continue
            key = dom
        else:
            key = s
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def prune_dat_domains(domains: Sequence[Tuple[int, str]], domain_type: int = 2, full_type: int = 3) -> List[Tuple[int, str]]:
    """Remove redundant GeoSite (dtype, value) entries subsumed by a parent DOMAIN suffix."""
    suffixes = {
        val.lower()
        for dtype, val in domains
        if dtype == domain_type and "*" not in val
    }
    if not suffixes:
        return list(domains)

    out: List[Tuple[int, str]] = []
    seen: set[Tuple[int, str]] = set()
    for dtype, val in domains:
        if dtype == domain_type and "*" not in val:
            if _has_parent_suffix(val, suffixes, include_self=False):
                continue
        elif dtype == full_type and "*" not in val:
            if _has_parent_suffix(val, suffixes, include_self=True):
                continue
        item = (dtype, val)
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def collapse_dat_cidrs(cidrs: Iterable[Tuple[bytes, int]]) -> List[Tuple[bytes, int]]:
    """Aggregate adjacent and overlapping IPv4/IPv6 (ip_bytes, prefix) CIDRs."""
    v4 = []
    v6 = []
    for ip_b, prefix in cidrs:
        net = ipaddress.ip_network((ip_b, prefix), strict=False)
        if net.version == 4:
            v4.append(net)
        else:
            v6.append(net)
    out: List[Tuple[bytes, int]] = []
    if v4:
        for net in ipaddress.collapse_addresses(v4):
            out.append((net.network_address.packed, net.prefixlen))
    if v6:
        for net in ipaddress.collapse_addresses(v6):
            out.append((net.network_address.packed, net.prefixlen))
    return out


def prune_shadowrocket_rules(rules: Sequence[str]) -> List[str]:
    """Prune redundant DOMAIN/DOMAIN-SUFFIX rules and collapse adjacent IP-CIDR/IP-CIDR6 rules."""
    suffixes: set[str] = set()
    for rule in rules:
        if rule.startswith("DOMAIN-SUFFIX,"):
            dom = rule[14:].split(",", 1)[0].strip().lower()
            if dom and "*" not in dom:
                suffixes.add(dom)

    non_ip: List[str] = []
    seen: set[str] = set()
    v4_bare = []
    v6_bare = []
    ip_with_opts: List[str] = []

    for rule in rules:
        if rule.startswith("DOMAIN-SUFFIX,"):
            body = rule[14:]
            dom = body.split(",", 1)[0].strip().lower()
            if "*" not in dom and _has_parent_suffix(dom, suffixes, include_self=False):
                continue
            key = "DOMAIN-SUFFIX," + dom
            if key not in seen:
                seen.add(key)
                non_ip.append(rule)
        elif rule.startswith("DOMAIN,"):
            body = rule[7:]
            dom = body.split(",", 1)[0].strip().lower()
            if "*" not in dom and _has_parent_suffix(dom, suffixes, include_self=True):
                continue
            key = "DOMAIN," + dom
            if key not in seen:
                seen.add(key)
                non_ip.append(rule)
        elif rule.startswith(("IP-CIDR,", "IP-CIDR6,")):
            kind, body = rule.split(",", 1)
            parts = body.split(",", 1)
            if len(parts) == 1:
                net = ipaddress.ip_network(parts[0].strip(), strict=False)
                if net.version == 4:
                    v4_bare.append(net)
                else:
                    v6_bare.append(net)
            else:
                if rule not in seen:
                    seen.add(rule)
                    ip_with_opts.append(rule)
        else:
            if rule not in seen:
                seen.add(rule)
                non_ip.append(rule)

    out = list(non_ip)
    if v4_bare:
        for net in ipaddress.collapse_addresses(v4_bare):
            out.append(f"IP-CIDR,{net}")
    if v6_bare:
        for net in ipaddress.collapse_addresses(v6_bare):
            out.append(f"IP-CIDR6,{net}")
    out.extend(ip_with_opts)
    return out
