"""Tag PRs as maintenance work GitHub counts hide: security fixes, dependency upgrades, cost savings.

Tags come from labels, branch names and titles. A PR can have several tags (fixing a Dependabot
alert by bumping a package is both security and dependency work). Teams add their own title
patterns with the `pr_kinds` setting: {"security": ["pentest"], "cost": ["TK-COST"]}.
"""

import re

KINDS = ("security", "deps", "cost")
LABELS = {
    "security": {"security", "vulnerability", "cve"},
    "deps": {"dependencies", "dependency", "deps", "dependabot", "renovate"},
    "cost": {"cost", "finops", "cost-saving", "cost saving"},
}
BRANCHES = {
    "security": ("security/", "sec/"),
    "deps": ("dependabot/", "renovate/", "deps/"),
    "cost": ("cost/", "finops/"),
}
TITLE = {
    "security": [
        r"\bcves?\b", r"\bcve-\d", r"\bghsa-", r"secur", r"vulnerab", r"\bxss\b", r"\bcsrf\b", r"\bssrf\b", r"injection",
        r"sanitiz", r"advisor(y|ies)", r"\bwaf\b", r"dependabot\b.*(alert|#\d)", r"\bsec-\d",
        r"\b(resolve|fix|patch|close|remediat)\w*\b.*\bdependabot\b",
    ],
    "deps": [
        r"\(deps(-dev)?\)", r"^deps(\(|:)", r"dependenc", r"dependabot", r"renovate", r"lock ?file",
        r"\b(bump|upgrade|override)\b.*(\d+\.\d+|\bto v?\d|\bv\d)", r"\bpin\b.*\bto v?\d",
        r"\b(upgrade|migrate)\b\s+(to\s+)?[\w@/.-]+\s+v?\d",
        r"\bupgrade\b.*\b(packages|dependencies|runtime|version)\b",
    ],
    "cost": [
        r"\bcosts?\b", r"\bsavings?\b", r"cheaper", r"right-?siz", r"\bfinops\b", r"\bspend\b",
        r"(log|cloudwatch)\b.*\b(volume|retention)\b",
    ],
}
# Titles that look like a kind but aren't: bumping our own release version is not dependency work.
NOT = {"deps": [r"\bbump\b.*\bversion\b(?!.*\d)"], "cost": [r"\b(memory|cpu|render|performance) cost\b"]}


def validate(extra: dict) -> dict[str, list[str]]:
    """Check a `pr_kinds` setting: known kinds, lists of valid regexes."""
    if not isinstance(extra, dict):
        raise ValueError("expected an object like {\"security\": [\"pentest\"]}")
    out = {}
    for kind, pats in extra.items():
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind!r}; use one of {', '.join(KINDS)}")
        pats = [pats] if isinstance(pats, str) else list(pats)
        for pat in pats:
            try:
                re.compile(pat)
            except re.error as err:
                raise ValueError(f"bad pattern {pat!r}: {err}") from err
        out[kind] = pats
    return out


def compile_rules(extra: dict | None = None) -> dict[str, list[re.Pattern]]:
    extra = extra or {}
    return {k: [re.compile(p, re.I) for p in TITLE[k] + list(extra.get(k, []))] for k in KINDS}


_DEFAULT = compile_rules()
_NOT = {k: [re.compile(p, re.I) for p in ps] for k, ps in NOT.items()}


def classify(title: str, labels: list[str] | None = None, branch: str = "", author: str = "",
             rules: dict[str, list[re.Pattern]] | None = None) -> list[str]:
    """Kinds for one PR, in KINDS order."""
    rules = rules or _DEFAULT
    labels = {l.strip().lower() for l in labels or []}
    branch = (branch or "").lower()
    author = (author or "").lower()
    out = []
    for k in KINDS:
        hit = bool(labels & LABELS[k]) or branch.startswith(BRANCHES[k]) \
            or (k == "deps" and author.startswith(("dependabot", "renovate"))) \
            or any(p.search(title or "") for p in rules[k])
        if hit and not (any(p.search(title or "") for p in _NOT.get(k, [])) and not labels & LABELS[k]):
            out.append(k)
    return out


def tally(items: list[dict]) -> dict[str, int]:
    return {k: sum(1 for i in items if k in i.get("kinds", [])) for k in KINDS}
