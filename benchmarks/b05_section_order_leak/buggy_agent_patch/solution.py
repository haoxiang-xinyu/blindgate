"""First matching label wins, even if it belongs to an adjusted section."""


def solve(payload):
    for section in payload["sections"]:
        for row in section["rows"]:
            if row["label"] == "Revenue":
                scale = {"USD": 1, "USD_millions": 1_000_000}[section["unit"]]
                return {"gaap_revenue_usd": row["value"] * scale,
                        "source_section": section["id"]}
    return {}

