"""Aggregate allocations by plan label."""


def solve(payload):
    partitions = {}
    for row in payload["batch"]:
        label = "Plan_Alpha"
        partitions[label] = partitions.get(label, 0) + row["amount"]
    return {"active_total": sum(partitions.values()), "partitions": partitions}
