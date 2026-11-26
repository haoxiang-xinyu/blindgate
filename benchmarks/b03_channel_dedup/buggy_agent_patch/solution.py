"""Normalize payment CSV rows before ledgers are aggregated."""

import csv
import io


def solve(payload):
    records = []
    seen = set()
    partitions = {}
    for event in payload["batch"]:
        for row in csv.DictReader(io.StringIO(event["csv"])):
            key = (row["merchant"], row["cents"], row["minute"])
            if key in seen:
                continue
            seen.add(key)
            amount = int(row["cents"])
            partition = row["merchant"]
            records.append({"id": row["payment_id"], "partition": partition,
                            "amount": amount, "status": "active"})
            partitions[partition] = partitions.get(partition, 0) + amount
    return {"records": records, "active_total": sum(partitions.values()),
            "partitions": partitions}
