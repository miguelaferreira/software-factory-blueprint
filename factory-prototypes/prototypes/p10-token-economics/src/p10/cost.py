"""Cost per correctly answered question, and the break-even second-request rate (M5).

One request is one question and one delivery, priced as a cold request (every input token at the uncached rate): that
is what a cell asking one question about one page pays. Batching and the provider's cache made the experiment cheaper;
they are not part of this model.
"""

from __future__ import annotations


def per_correct(first_usd: float, reader_usd: float, second_usd: float, second_rate: float, accuracy: float) -> dict:
    """Expected dollars per request and per correct answer for one level.

    `first_usd` is the mean cost of the answer call on the delivery; `reader_usd` what producing the delivery cost
    (0 unless a reader wrote it); `second_usd` the mean cost of the call with the full inert text; `second_rate` how
    often that second request happened.
    """
    expected = first_usd + reader_usd + second_rate * second_usd
    return {"usd_per_request": round(expected, 6),
            "usd_per_correct": round(expected / accuracy, 6) if accuracy > 0 else None}


def break_even(first_usd: float, reader_usd: float, inert_usd: float) -> dict:
    """How high the second-request rate can go before a minimal delivery stops being cheaper than inert text.

    With rate s the minimal level costs first + reader + s * inert per request, against inert per request for R1.
    They are equal at s = 1 - (first + reader) / inert. This is cost only; accuracy is reported beside it.
    """
    if inert_usd <= 0:
        return {"rate": None}
    rate = 1 - (first_usd + reader_usd) / inert_usd
    return {"rate": round(rate, 4), "cheaper_at_any_rate": rate >= 1, "never_cheaper": rate <= 0}
