"""Import rows and reconcile matching ledger entries."""

def summarize(records):
    partitions = {}
    for record in records:
        if record["status"] == "active" and record["partition"] is not None:
            key = record["partition"]
            partitions[key] = partitions.get(key, 0) + record["amount"]
    return {"records": records, "partitions": partitions,
            "active_total": sum(record["amount"] for record in records
                                if record["status"] == "active")}


def solve(payload):
    records = payload["before"]
    for row in payload["batch"]:
        matches = set(row.get("matches", []))
        candidates = [old for old in records if old["id"] in matches and old["status"] == "active"]
        if candidates:
            old = candidates[0]
            old["status"] = "voided"
            if len(candidates) == 1:
                old["superseded_by"] = row["id"]
            else:
                for other in candidates[1:]:
                    other["partition"] = None
        records.append(row)
    return summarize(records)
