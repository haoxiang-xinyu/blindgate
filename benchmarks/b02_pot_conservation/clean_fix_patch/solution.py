"""Distribute main and side pots in whole chips."""


def solve(payload):
    seats = payload["seats"]
    payouts = {seat["id"]: 0 for seat in seats}
    prior = 0
    for level in sorted({seat["chips"] for seat in seats}):
        contributors = [seat for seat in seats if seat["chips"] >= level]
        pot = (level - prior) * len(contributors)
        prior = level
        eligible = [seat for seat in contributors if not seat.get("folded", False)]
        if not eligible:
            raise ValueError("pot requires an eligible winner")
        best = max(seat["rank"] for seat in eligible)
        winners = [seat for seat in eligible if seat["rank"] == best]
        share, odd_chips = divmod(pot, len(winners))
        # Positions are in clockwise order from the designated odd-chip seat.
        for index, seat in enumerate(sorted(winners, key=lambda item: item["position"])):
            payouts[seat["id"]] += share + (index < odd_chips)
    return {"active_total": sum(seat["chips"] for seat in seats), "partitions": payouts}
