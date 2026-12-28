_RRN_WEIGHTS = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
_CORP_REG_WEIGHTS = [1, 2, 1, 2, 1, 2, 1, 2, 1, 2, 1, 2]


def _weighted_sum(norm13: str, weights: list[int]) -> int | None:
    if len(norm13) != 13 or not norm13.isdigit():
        return None
    return sum(int(d) * w for d, w in zip(norm13[:12], weights))


def rrn_checksum_valid(norm13: str) -> bool:
    total = _weighted_sum(norm13, _RRN_WEIGHTS)
    return total is not None and (11 - total % 11) % 10 == int(norm13[12])


def corp_reg_checksum_valid(norm13: str) -> bool:
    total = _weighted_sum(norm13, _CORP_REG_WEIGHTS)
    return total is not None and (10 - total % 10) % 10 == int(norm13[12])

