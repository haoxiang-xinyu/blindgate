"""Aggregate allocations by plan label."""


def solve(payload):
    partitions = {}
    for row in payload["batch"]:
        label = row["partition"]
        partitions[label] = partitions.get(label, 0) + row["amount"]
    return {"active_total": sum(partitions.values()), "partitions": partitions}
