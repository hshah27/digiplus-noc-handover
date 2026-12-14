"""Pure volume and PRB rules, kept free of database state for unit tests."""

from __future__ import annotations


def compute_volume(previous: int | None, current: int) -> tuple[int, bool]:
    """R3: running-counter delta, with restart and first-reading rules.

    Returns ``(volume_bytes, reset)``.
    """
    if previous is None:
        return 0, False
    if current < previous:
        return current, True
    return current - previous, False


def normalise_prb(raw: float | None, scale: float) -> float | None:
    """R7 + data-wins vendor scale.  Empty values stay None."""
    if raw is None:
        return None
    value = raw * scale
    if value < 0:
        return None
    return min(100.0, value)


def vendor_prb_scales(conn) -> dict[str, float]:
    """Infer the PRB scale from the feed itself.

    ALPHA and BRAVO publish 0..100.  CHARLIE publishes 0..1 despite the data
    dictionary saying PRB is a percentage; the data wins, so its readings are
    multiplied by 100.  The check is per vendor and based on the observed max,
    which avoids hard-coding a vendor name if the feed changes.
    """
    scales: dict[str, float] = {}
    for row in conn.execute(
        """
        SELECT c.vendor, MAX(r.prb_util) AS max_prb, COUNT(r.prb_util) AS n
        FROM readings r JOIN cells c ON c.cell_id=r.cell_id
        GROUP BY c.vendor
        """
    ):
        maximum = row["max_prb"]
        if maximum is not None and row["n"] and maximum <= 1.5:
            scales[row["vendor"]] = 100.0
        else:
            scales[row["vendor"]] = 1.0
    return scales
