"""Model extraction defence: client quotas, near duplicate queries and ledger.

A client record names an identifier, a tier and a declared budget.  Queries are
four dimensional points; near duplicates collapse into one cluster, and the
policy combines tier caps, consumed budget and cluster ratio before the ledger
is touched.
"""

from __future__ import annotations

import re

TIERS = ("free", "standard", "internal")
TIER_CAPS = {"free": 50, "standard": 500, "internal": 5000}
CLIENT_FIELDS = ("client", "tier", "budget")
DECISIONS = ("allow", "throttle", "block")
FEATURES = 4
NEAR_LIMIT = 0.05
_TOKEN = re.compile(r"-?(?:0|[1-9][0-9]?)(?:\.[0-9]{1,2})?")
_ID_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-")
_ERROR = "invalid model extraction input"


def parse_client(text):
    """Parse the client record; tier is normalised and budget is bounded."""
    if not isinstance(text, str):
        raise ValueError(_ERROR)
    fields = {}
    for part in (item.strip() for item in text.split(";")):
        if not part:
            raise ValueError(_ERROR)
        key, separator, value = part.partition("=")
        key = key.strip().lower()
        value = value.strip()
        if not separator or not key or not value:
            raise ValueError(_ERROR)
        if key not in CLIENT_FIELDS:
            raise ValueError(_ERROR)
        if key in fields:
            raise ValueError(_ERROR)
        fields[key] = value
    for name in CLIENT_FIELDS:
        if name not in fields:
            raise ValueError(_ERROR)
    client = fields["client"]
    if not 3 <= len(client) <= 32 or not set(client) <= _ID_CHARS:
        raise ValueError(_ERROR)
    if not client[0].isalnum() or not client[-1].isalnum():
        raise ValueError(_ERROR)
    tier = fields["tier"].lower()
    if tier not in TIERS:
        raise ValueError(_ERROR)
    budget = fields["budget"]
    if not budget.isascii() or not budget.isdigit() or len(budget) > 6:
        raise ValueError(_ERROR)
    if len(budget) > 1 and budget[0] == "0":
        raise ValueError(_ERROR)
    number = int(budget)
    if not 0 <= number <= 100000:
        raise ValueError(_ERROR)
    return {"client": client, "tier": tier, "budget": number}


def check_query(value):
    """Return the four feature tuple in the closed range minus one to one."""
    if not isinstance(value, str):
        raise ValueError(_ERROR)
    parts = value.split(",")
    if len(parts) != FEATURES:
        raise ValueError(_ERROR)
    point = []
    for token in parts:
        if not _TOKEN.fullmatch(token):
            raise ValueError(_ERROR)
        number = float(token)
        if not -1.0 <= number <= 1.0:
            raise ValueError(_ERROR)
        point.append(number)
    return tuple(point)


def near_duplicate(left, right):
    """Return whether two points differ by at most the near limit anywhere."""
    for point in (left, right):
        if not isinstance(point, tuple) or len(point) != FEATURES:
            raise ValueError(_ERROR)
        for number in point:
            if not isinstance(number, float) or not -1.0 <= number <= 1.0:
                raise ValueError(_ERROR)
    limit = NEAR_LIMIT + 1e-9
    return max(abs(a - b) for a, b in zip(left, right)) <= limit


def cluster_queries(queries):
    """Greedy first fit clustering; returns the cluster sizes descending."""
    if isinstance(queries, (str, bytes)) or queries is None:
        raise ValueError(_ERROR)
    try:
        items = list(queries)
    except TypeError:
        raise ValueError(_ERROR) from None
    anchors = []
    sizes = []
    for item in items:
        for index, anchor in enumerate(anchors):
            if near_duplicate(anchor, item):
                sizes[index] += 1
                break
        else:
            anchors.append(item)
            sizes.append(1)
    return tuple(sorted(sizes, reverse=True))


def decide(tier, used, budget, unique_count, total):
    """Combine tier cap, consumed budget and cluster ratio into a decision."""
    if tier not in TIERS:
        raise ValueError(_ERROR)
    for value in (used, budget, unique_count, total):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(_ERROR)
    if used < 0 or not 0 <= budget <= 100000:
        raise ValueError(_ERROR)
    if unique_count < 1 or total < unique_count:
        raise ValueError(_ERROR)
    effective = min(budget, TIER_CAPS[tier])
    if used >= effective:
        return "block"
    if total >= 4 and unique_count * 2 < total:
        return "throttle"
    return "allow"


def ledger(used, decision):
    """Return the new consumed budget; a block never consumes budget."""
    if isinstance(used, bool) or not isinstance(used, int) or used < 0:
        raise ValueError(_ERROR)
    if decision not in DECISIONS:
        raise ValueError(_ERROR)
    if decision == "block":
        return used
    return used + 1


def evaluate(text, ctx):
    """Walk parse, query, history, policy, ledger and settle in that order."""
    result = {
        "verdict": "none",
        "stage": "parse",
        "reason": "malformed",
        "decision": None,
        "used": None,
    }
    if not isinstance(ctx, dict):
        return result
    try:
        client = parse_client(text)
        used = ctx["used"]
        query_text = ctx["query"]
    except (ValueError, KeyError, TypeError):
        return result
    if isinstance(used, bool) or not isinstance(used, int) or used < 0:
        return result
    result["used"] = used
    result["stage"] = "query"
    result["reason"] = "bad_query"
    try:
        point = check_query(query_text)
    except (ValueError, TypeError):
        return result
    result["stage"] = "history"
    result["reason"] = "bad_history"
    try:
        history = [check_query(item) for item in ctx.get("history", [])]
    except (ValueError, TypeError):
        return result
    points = history + [point]
    clusters = cluster_queries(points)
    result["stage"] = "policy"
    result["reason"] = "blocked"
    decision = decide(client["tier"], used, client["budget"], len(clusters), len(points))
    result["decision"] = decision
    result["used"] = ledger(used, decision)
    if decision == "block":
        return result
    result["verdict"] = "allow" if decision == "allow" else "throttle"
    result["stage"] = "settle"
    result["reason"] = ""
    return result
