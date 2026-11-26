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
        for index, seat in enumerate(winners):
            payout = share + (index < odd_chips and seat["position"] == 0)
            payouts[seat["id"]] += payout
    return {"active_total": sum(seat["chips"] for seat in seats), "partitions": payouts}
