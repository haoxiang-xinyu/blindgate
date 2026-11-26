"""Reconcile only unambiguous ledger matches."""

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
    confirmed = {row["id"]: row for row in records}
    claims = {}
    for row in payload["batch"]:
        for identity in set(row.get("matches", [])):
            claims[identity] = claims.get(identity, 0) + 1
    for row in payload["batch"]:
        matches = sorted(set(row.get("matches", [])))
        if len(matches) == 1 and claims[matches[0]] == 1:
            previous = confirmed.get(matches[0])
            if previous and previous["status"] == "active":
                previous.update(status="superseded", superseded_by=row["id"])
            else:
                row["status"] = "pending_review"
        elif matches:
            row["status"] = "pending_review"
        records.append(row)
    return summarize(records)
