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


def carried(first_usd: float, reader_usd: float, second_usd: float, second_rate: float, tokens: float,
            inert_tokens: float, turns: int, read_usd_per_token: float, accuracy: float) -> dict:
    """The same request when its delivery stays in the agent's context for `turns` more turns, read from the cache
    each time. A second request brings the inert text, which is then carried as well."""
    carry = turns * tokens * read_usd_per_token
    second = second_rate * (second_usd + turns * inert_tokens * read_usd_per_token)
    expected = first_usd + reader_usd + carry + second
    return {"turns": turns, "usd_per_request": round(expected, 6),
            "usd_per_correct": round(expected / accuracy, 6) if accuracy > 0 else None}


def break_even_carried(first_usd: float, reader_usd: float, tokens: float, inert_usd: float, inert_tokens: float,
                       turns: int, read_usd_per_token: float) -> dict:
    """The second-request rate at which a minimal delivery costs what inert text costs, over `turns` carried turns:
    s* = 1 - (cL + T*tL*r) / (c1 + T*t1*r)."""
    inert = inert_usd + turns * inert_tokens * read_usd_per_token
    if inert <= 0:
        return {"turns": turns, "rate": None}
    rate = 1 - (first_usd + reader_usd + turns * tokens * read_usd_per_token) / inert
    return {"turns": turns, "rate": round(rate, 4), "never_cheaper": rate <= 0}


def break_even(first_usd: float, reader_usd: float, inert_usd: float) -> dict:
    """How high the second-request rate can go before a minimal delivery stops being cheaper than inert text.

    With rate s the minimal level costs first + reader + s * inert per request, against inert per request for R1.
    They are equal at s = 1 - (first + reader) / inert. This is cost only; accuracy is reported beside it.
    """
    if inert_usd <= 0:
        return {"rate": None}
    rate = 1 - (first_usd + reader_usd) / inert_usd
    return {"rate": round(rate, 4), "cheaper_at_any_rate": rate >= 1, "never_cheaper": rate <= 0}
