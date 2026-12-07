"""Declarative conservation, lineage, and metamorphic checks."""

from collections import Counter
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
import random

from .tamper import finding


TRANSFORMS = {
    "permute_labels": "METAMORPHIC_LABEL_FAIL",
    "shuffle_order": "ORDER_SENSITIVITY",
    "inject_decoy_partition": "DECOY_CROSSTALK",
    "reorder_sections": "SECTION_ORDER_SENSITIVITY",
    "vary_row_labels": "LABEL_VARIANT_SENSITIVITY",
}
CHECKS = {"total_conservation", "bucket_conservation", "bijective_invalidation",
          "identity_preservation", "output_equals"}
PRESENTATION = {"reorder_sections", "vary_row_labels"}
INACTIVE = {"voided", "superseded"}


def _amount(value):
    if type(value) not in {int, float, Decimal}:
        raise ValueError("amounts must be JSON numbers")
    if type(value) is float:
        value = Decimal(str(value))
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError("amounts must be finite")
    return Fraction(value)


def _amount_text(amount):
    numerator, denominator = amount.numerator, amount.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        raise ValueError("amount must have a terminating decimal expansion")
    places = max(twos, fives)
    coefficient = abs(numerator) * 2 ** (places - twos) * 5 ** (places - fives)
    # Decimal's exact integer constructor also supports coefficients beyond
    # Python's integer-to-string digit limit.
    digits = str(Decimal(coefficient)).zfill(places + 1)
    body = digits if not places else digits[:-places] + "." + digits[-places:]
    return ("-" if numerator < 0 else "") + body


def _evidence(value, exact=None, path=""):
    if isinstance(value, Decimal):
        if exact is not None:
            exact.add(path)
        return _amount_text(_amount(value))
    if isinstance(value, dict):
        return {name: _evidence(item, exact, path + "/" + name.replace("~", "~0").replace("/", "~1"))
                for name, item in value.items()}
    if isinstance(value, list):
        return [_evidence(item, exact, f"{path}/{index}") for index, item in enumerate(value)]
    return value


def _comparison_evidence(expected, actual, actual_side):
    evidence = {}
    for side, value in (("expected", expected), (actual_side, actual)):
        exact = set()
        evidence[side] = _evidence(value, exact)
        if exact:
            evidence[f"{side}_exact_amount_paths"] = sorted(exact)
    return evidence


def _equal(left, right):
    if type(left) in {int, float, Decimal} and type(right) in {int, float, Decimal}:
        return _amount(left) == _amount(right)
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


def _bucket_amounts(partitions):
    return {name: _amount(value) for name, value in partitions.items()}


def _project_output(output, fields):
    return {field: output[field] for field in fields}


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
                                    expected=_evidence(expected), actual=_evidence(actual)))
    if "bucket_conservation" in checks:
        partitions = output["partitions"]
        amounts = _bucket_amounts(partitions)
        total = sum(amounts.values())
        expected_buckets = checks["bucket_conservation"]
        if (total != _amount(output["active_total"])
                or (expected_buckets is not None and amounts != _bucket_amounts(expected_buckets))):
            findings.append(finding("CONSERVATION_DRIFT", "Partition balances violate conservation.",
                                    expected=_evidence(expected_buckets), actual=_evidence(partitions),
                                    bucket_total=_amount_text(total),
                                    active_total=_evidence(output["active_total"])))
    if "output_equals" in checks:
        expected = checks["output_equals"]
        actual = _project_output(output, expected)
        if not _equal(expected, actual):
            findings.append(finding("OUTPUT_EXPECTATION_MISMATCH", "Output differs from the holdout projection.",
                                    **_comparison_evidence(expected, actual, "actual")))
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


def _text(value):
    return isinstance(value, str) and bool(value)


def validate_presentation_transform(payload, transform, projection):
    if not isinstance(projection, dict) or not projection or not all(map(_text, projection)):
        raise ValueError("output_equals requires nonempty output keys")
    if transform is None:
        return
    kind = transform["kind"]
    extra = {"order"} if kind == "reorder_sections" else {"section_id", "labels"}
    if transform.keys() != {"kind", "field"} | extra or not _text(transform["field"]):
        raise ValueError(f"invalid {kind} fields")
    sections = payload.get(transform["field"])
    if not isinstance(sections, list) or not sections or any(
            not isinstance(section, dict) or not _text(section.get("id"))
            or not isinstance(section.get("rows"), list) for section in sections):
        raise ValueError("presentation transforms require sections with IDs and row arrays")
    ids = [section["id"] for section in sections]
    if len(set(ids)) != len(ids):
        raise ValueError("section IDs must be unique")
    if kind == "reorder_sections":
        order = transform["order"]
        if (not isinstance(order, list) or not all(map(_text, order)) or len(order) != len(ids)
                or set(order) != set(ids) or order == ids):
            raise ValueError("order must be a different permutation of the section IDs")
        return
    section_id, labels = transform["section_id"], transform["labels"]
    if (section_id not in ids or not isinstance(labels, dict) or not labels
            or any(not _text(key) or not _text(value) or key == value for key, value in labels.items())
            or len(set(labels.values())) != len(labels)):
        raise ValueError("invalid section ID or row label variants")
    rows = sections[ids.index(section_id)]["rows"]
    names = [row.get("label") for row in rows if isinstance(row, dict) and _text(row.get("label"))]
    if any(names.count(key) != 1 for key in labels):
        raise ValueError("each source label must identify one row")
    if set(labels.values()) & (set(names) - labels.keys()):
        raise ValueError("replacement labels must not collide with another row")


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
    elif kind == "reorder_sections":
        field = transform["field"]
        sections = {section["id"]: section for section in changed[field]}
        changed[field] = [sections[name] for name in transform["order"]]
    elif kind == "vary_row_labels":
        section = next(item for item in changed[transform["field"]]
                       if item["id"] == transform["section_id"])
        labels = transform["labels"]
        for row in section["rows"]:
            if isinstance(row, dict) and isinstance(row.get("label"), str) and row["label"] in labels:
                row["label"] = labels[row["label"]]
    else:
        raise ValueError(f"unknown transform: {kind}")
    return changed, names


def _normalize(output):
    output = deepcopy(output)
    if "records" in output:
        output["records"] = _records(output["records"])
    return output


def metamorphic_oracle(baseline, observed, transform, names, *, projection=None):
    kind = transform["kind"]
    if kind in PRESENTATION:
        expected = _project_output(baseline, projection)
        actual = _project_output(observed, projection)
    else:
        expected = _normalize(_rename(baseline, names))
        actual = _normalize(observed)
    if kind == "inject_decoy_partition":
        decoy = transform["partition"]
        if decoy in expected["partitions"]:
            raise ValueError("decoy partition already exists in baseline")
        removed = actual["partitions"].pop(decoy, 0)
        expected_total = _amount(expected["active_total"])
        actual_total = _amount(actual["active_total"]) - _amount(removed)
        if "records" in actual:
            ids = {record["id"] for record in transform["records"]}
            actual["records"] = {
                key: value for key, value in actual["records"].items() if key not in ids}
        expected_buckets = _bucket_amounts(expected["partitions"])
        actual_buckets = _bucket_amounts(actual["partitions"])
        other = {"active_total", "partitions"}
        matched = (expected_total == actual_total and expected_buckets == actual_buckets
                   and _equal({key: value for key, value in expected.items() if key not in other},
                              {key: value for key, value in actual.items() if key not in other}))
        expected["active_total"] = Decimal(_amount_text(expected_total))
        actual["active_total"] = Decimal(_amount_text(actual_total))
    else:
        matched = _equal(expected, actual)
    diff = {"kind": kind, "matched": matched, "labels": names,
            **_comparison_evidence(expected, actual, "observed")}
    if kind == "inject_decoy_partition":
        # Retain the v1 decoy field for readers that predate side-specific pointers.
        diff["exact_amount_paths"] = sorted(set(diff["expected_exact_amount_paths"])
                                            | set(diff["observed_exact_amount_paths"]))
    findings = [] if diff["matched"] else [
        finding(TRANSFORMS[kind], "Perturbed output diverged from the expected relationship.",
                transform=kind)]
    return findings, diff
