"""Evaluate pinned buyer fields on verified AAS structures without editing them."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TypedDict

from . import published, releases
from .attachments import web_address
from .buyer_schema import BuyerV2, GuideTerms, Rule
from .guide_bindings import COLLECTION, LIST, bound_members, populated
from .models import GuideMatch, issue, matches_source, source_for
from .requirement_fields import field_path, guide_root
from .safety import media_type


class _Result(TypedDict):
    field: str
    passed: bool
    checked: int
    satisfied: int
    missing: int
    path: str


def _resolve(child: dict, row: dict, parent: dict) -> dict | None:
    plan = published.typed_list(child, row) if child.get("itemTypes") else child
    if plan is not None and published.matches_spec(plan["element"], row, parent=parent):
        return plan
    return None


def _filled(row: dict, plan: dict) -> bool:
    kind = row["modelType"]
    if kind in (LIST, COLLECTION):
        rows = row.get("value", [])
        if not plan.get("children"):
            # Some open collections declare no fields and accept custom content.
            return any(_filled(item, {}) for item in rows)
        for child, indices in bound_members(plan, rows):
            if (
                "presenceMember" in plan
                and child["element"].get("idShort") != plan["presenceMember"]
            ):
                continue
            for index in indices:
                spec = _resolve(child, rows[index], row)
                if spec is not None and _filled(rows[index], spec):
                    return True
        return False
    if kind == "Entity" and row.get("entityType") == "CoManagedEntity":
        # A co-managed entity is declared by its type, with optional statements.
        return True
    if kind == "Range":
        return any(
            row.get(key, "").replace("\ufeff", "").strip() for key in ("min", "max")
        )
    return populated(row)


def _satisfied(rule: Rule, row: dict, plan: dict) -> bool:
    if not _filled(row, plan):
        return False
    value = row.get("value")
    if rule.operator == "present":
        return True
    if rule.operator == "https":
        return web_address(value, https=True)
    if rule.operator == "mediaTypes":
        return media_type(row.get("contentType", "")) in rule.values
    if rule.operator == "languages":
        available = {
            item["language"].lower()
            for item in row.get("value", [])
            if item["text"].replace("\ufeff", "").strip()
        }
        return all(tag.lower() in available for tag in rule.values)
    if rule.operator == "between":
        low, high = map(published.numeric, rule.values)
        number = published.numeric(row["value"])
        return (
            number is not None
            and low is not None
            and high is not None
            and low <= number <= high
        )
    return rule.operator in ("equals", "oneOf") and value in rule.values


@dataclass
class _Branch:
    """Only keep selected paths. Sibling indices refer to the verified plan."""

    rule: int | None = None
    children: dict[int, _Branch] = field(default_factory=dict)

    def positions(self) -> Iterator[int]:
        if self.rule is not None:
            yield self.rule
        for child in self.children.values():
            yield from child.positions()


def _select(plan: dict, selected: dict[str, int], prefix: str = "") -> _Branch:
    branch = _Branch(selected.get(prefix))
    for i, child in enumerate(plan.get("children", [])):
        nested = _select(child, selected, field_path(plan, prefix, child))
        if nested.rule is not None or nested.children:
            branch.children[i] = nested
    return branch


@dataclass
class _Tally:
    checked: int = 0
    satisfied: int = 0
    missing: int = 0
    first: str = ""

    def record(self, path: str, ok: bool, missing: bool = False) -> None:
        self.checked += 1
        self.satisfied += ok
        self.missing += missing
        if not ok and not self.first:
            self.first = path


def _walk(
    plan: dict,
    row: dict,
    path: str,
    branch: _Branch,
    rules: list[Rule],
    counts: list[_Tally],
) -> None:
    if branch.rule is not None:
        index = branch.rule
        counts[index].record(path, _satisfied(rules[index], row, plan))
    if not branch.children:
        return
    key = published.CHILDREN[row["modelType"]]
    rows = row.get(key, [])
    for i, (child, indices) in enumerate(bound_members(plan, rows)):
        selected = branch.children.get(i)
        if selected is None:
            continue
        if not indices:
            name = child["element"].get("idShort") or child.get("memberKey")
            location = f"{path}.{name}" if name else path
            for index in selected.positions():
                counts[index].record(location, False, missing=True)
        for pos in indices:
            entry = rows[pos]
            here = f"{path}.{key}[{pos}]"
            spec = _resolve(child, entry, row)
            if spec is None:
                for index in selected.positions():
                    counts[index].record(here, False)
                continue
            _walk(spec, entry, here, selected, rules, counts)


def _assess(terms: GuideTerms, matches: list[GuideMatch], issues: list[dict]) -> dict:
    code = terms.guide
    if not matches:
        issues.append(
            issue(
                "buyer", f"Add IDTA {code} (v{terms.version}) for this request.", code
            )
        )
    results: list[_Result] = [
        {
            "field": r.field,
            "passed": bool(matches),
            "checked": 0,
            "satisfied": 0,
            "missing": 0,
            "path": "",
        }
        for r in terms.rules
    ]
    if matches and terms.rules:
        root = guide_root(code, source_for(code))
        branch = _select(root, {rule.field: i for i, rule in enumerate(terms.rules)})
        if sorted(branch.positions()) != list(range(len(terms.rules))):
            raise releases.ReleaseMismatch(
                "The field catalogue does not match the guide."
            )
        for match in matches:
            counts = [_Tally() for _ in terms.rules]
            path = f"submodels[{match.position}]"
            _walk(root, match.submodel, path, branch, terms.rules, counts)
            for rule, tally, result in zip(terms.rules, counts, results, strict=True):
                result["checked"] += tally.checked
                result["satisfied"] += tally.satisfied
                result["missing"] += tally.missing
                needed = tally.checked if rule.scope == "every" else 1
                if not tally.checked or tally.satisfied < needed:
                    result["passed"] = False
                    if not result["path"]:
                        result["path"] = (tally.first or path)[:500]
        for rule, result in zip(terms.rules, results, strict=True):
            if not result["passed"]:
                issues.append(
                    issue(
                        "buyer",
                        f"IDTA {code} · {rule.field} did not meet the buyer rule ({rule.operator}, {rule.scope}).",
                        result["path"],
                        warning=rule.severity == "recommended",
                    )
                )
    return {"guide": code, "matches": len(matches), "rules": results}


def evaluate(
    buyer: BuyerV2, matches: tuple[GuideMatch, ...], issues: list[dict]
) -> list[dict]:
    by_code: dict[str, list[GuideMatch]] = defaultdict(list)
    for match in matches:
        if match.code and matches_source(match.submodel, match.code):
            by_code[match.code].append(match)
    return [_assess(g, by_code[g.guide], issues) for g in buyer.guides]
