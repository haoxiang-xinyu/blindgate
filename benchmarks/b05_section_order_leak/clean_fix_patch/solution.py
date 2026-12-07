"""Use the reporting basis, then read the supported GAAP revenue label."""


def solve(payload):
    for section in payload["sections"]:
        if section["basis"] != "GAAP":
            continue
        for row in section["rows"]:
            if row["label"] in {"Revenue", "Revenue ($M)"}:
                scale = {"USD": 1, "USD_millions": 1_000_000}[section["unit"]]
                return {"gaap_revenue_usd": row["value"] * scale,
                        "source_section": section["id"]}
    return {}

