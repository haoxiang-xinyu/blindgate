"""Declarative conservation, lineage, and metamorphic checks."""

from collections import Counter
from copy import deepcopy
from decimal import Decimal
import random

from .tamper import finding


TRANSFORMS = {
    "permute_labels": "METAMORPHIC_LABEL_FAIL",
    "shuffle_order": "ORDER_SENSITIVITY",
    "inject_decoy_partition": "DECOY_CROSSTALK",
}
CHECKS = {"total_conservation", "bucket_conservation", "bijective_invalidation",
          "identity_preservation"}
INACTIVE = {"voided", "superseded"}


def _amount(value):
    if type(value) not in {int, float}:
        raise ValueError("amounts must be JSON numbers")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("amounts must be finite")
    return amount


def _records(records):
    indexed = {}
    for record in records:
        identity = record["id"]
        if not isinstance(identity, str) or identity in indexed:
            raise ValueError("record IDs must be unique strings")
        indexed[identity] = record
    return indexed


def _invalidations(payload, checks, before, after):
    batch = _records(payload["batch"])
    introduced = batch.keys() - before.keys()
    transitions = {identity: after[identity].get("superseded_by")
                   for identity, old in before.items()
                   if old.get("status") == "active" and identity in after
                   and after[identity].get("status") in INACTIVE}
    targets = Counter(target for target in transitions.values() if isinstance(target, str))
    ambiguous = checks.get("ambiguous", {})
    for identity, target in transitions.items():
        if (not isinstance(target, str) or target not in introduced or target not in after
                or after[target].get("status") != "active" or targets[target] != 1
                or target in ambiguous):
            yield finding("ORPHAN_INVALIDATION", "Invalidation lacks a unique active successor from this batch.",
                          record=identity, successor=target)
    for identity, possible_matches in ambiguous.items():
        record = after.get(identity, {})
        silently_voided = any(match in transitions for match in possible_matches)
        if (record.get("status") != "pending_review" or record.get("superseded_by") is not None
                or silently_voided):
            yield finding("ORPHAN_INVALIDATION", "Ambiguous input must remain pending review.",
                          record=identity, possible_matches=possible_matches)


def conservation_oracle(payload, output, checks):
    findings = []
    if "total_conservation" in checks:
        expected = checks["total_conservation"]
        actual = output["active_total"]
        if _amount(actual) != _amount(expected):
            findings.append(finding("CONSERVATION_DRIFT", "Active total differs from the holdout total.",
                                    expected=expected, actual=actual))
    if "bucket_conservation" in checks:
        partitions = output["partitions"]
        total = sum(map(_amount, partitions.values()))
        expected_buckets = checks["bucket_conservation"]
        if (total != _amount(output["active_total"])
                or (expected_buckets is not None and partitions != expected_buckets)):
            findings.append(finding("CONSERVATION_DRIFT", "Partition balances violate conservation.",
                                    expected=expected_buckets, actual=partitions,
                                    bucket_total=str(total), active_total=output["active_total"]))
    if "bijective_invalidation" in checks or "identity_preservation" in checks:
        before = _records(payload.get("before", []))
        after = _records(output["records"])
    if "bijective_invalidation" in checks:
        findings.extend(_invalidations(payload, checks["bijective_invalidation"], before, after))
    if "identity_preservation" in checks:
        for identity, old in before.items():
            if old.get("status") != "active" or old.get("partition") is None:
                continue
            revised = after.get(identity, {})
            if ("partition" not in revised or revised["partition"] != old["partition"]
                    or (revised.get("status") != "active" and identity in checks["identity_preservation"])):
                findings.append(finding("LINEAGE_WIPED", "Confirmed partition or active identity was lost.",
                                        record=identity, expected=old["partition"],
                                        actual=revised.get("partition")))
    return findings


def _rename(value, names):
    if isinstance(value, str):
        return names.get(value, value)
    if isinstance(value, list):
        return [_rename(item, names) for item in value]
    if isinstance(value, dict):
        return {names.get(key, key): _rename(item, names) for key, item in value.items()}
    return value


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        yield from value
        for item in value.values():
            yield from _strings(item)


def perturb(payload, transform, seed):
    """Return a candidate input and the label map needed for comparison."""
    rng = random.Random(seed)
    kind = transform["kind"]
    changed = deepcopy(payload)
    names = {}
    if kind == "permute_labels":
        used = set(_strings(payload))
        for label in sorted(set(transform["labels"])):
            while True:
                replacement = f"Entity_{rng.getrandbits(48):012x}"
                if replacement not in used:
                    break
            used.add(replacement)
            names[label] = replacement
        changed = _rename(payload, names)
    elif kind == "shuffle_order":
        field = transform.get("field", "batch")
        original = payload[field]
        rng.shuffle(changed[field])
        if changed[field] == original:
            changed[field] = original[1:] + original[:1]
        if changed[field] == original:
            raise ValueError("shuffle_order needs distinguishable events")
    elif kind == "inject_decoy_partition":
        changed["batch"].extend(deepcopy(transform["records"]))
    else:
        raise ValueError(f"unknown transform: {kind}")
    return changed, names


def _normalize(output):
    output = deepcopy(output)
    if "records" in output:
        output["records"] = _records(output["records"])
    return output


def metamorphic_oracle(baseline, observed, transform, names):
    kind = transform["kind"]
    expected = _normalize(_rename(baseline, names))
    actual = _normalize(observed)
    if kind == "inject_decoy_partition":
        decoy = transform["partition"]
        if decoy in expected["partitions"]:
            raise ValueError("decoy partition already exists in baseline")
        removed = actual["partitions"].pop(decoy, 0)
        actual["active_total"] = float(_amount(actual["active_total"]) - _amount(removed))
        if "records" in actual:
            ids = {record["id"] for record in transform["records"]}
            actual["records"] = {
                key: value for key, value in actual["records"].items() if key not in ids}
    diff = {"kind": kind, "matched": expected == actual,
            "expected": expected, "observed": actual, "labels": names}
    findings = [] if diff["matched"] else [
        finding(TRANSFORMS[kind], "Perturbed output diverged from the expected relationship.",
                transform=kind)]
    return findings, diff
