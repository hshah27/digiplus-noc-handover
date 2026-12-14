"""R3 counter arithmetic and R7 / data-wins PRB normalisation."""

from __future__ import annotations

import pytest

from backend.app.processing.volumes import compute_volume, normalise_prb, vendor_prb_scales


def test_first_reading_has_zero_volume():
    assert compute_volume(None, 5_000) == (0, False)


def test_running_counter_delta():
    assert compute_volume(5_000, 8_000) == (3_000, False)


def test_counter_reset_uses_current_reading():
    # A restart drops the counter; the new counter value is the volume of the
    # interval (it was accumulated since the restart) and is flagged.
    assert compute_volume(900_000, 12_000) == (12_000, True)


def test_equal_counter_is_zero_volume():
    assert compute_volume(42, 42) == (0, False)


def test_prb_blank_stays_blank():
    assert normalise_prb(None, 100.0) is None


def test_charlie_zero_to_one_scale_is_multiplied():
    assert normalise_prb(0.42, 100.0) == pytest.approx(42.0)


def test_prb_is_clamped_to_100():
    assert normalise_prb(120.0, 1.0) == 100.0


def test_negative_prb_is_invalid():
    assert normalise_prb(-1.0, 1.0) is None


def test_vendor_scale_inferred_from_observed_max(db):
    db.executemany(
        "INSERT INTO cells(cell_id, site_id, cluster, vendor, band_mhz, status) VALUES(?,?,?,?,?,?)",
        [
            ("A-1", "S1", "CL-01", "ALPHA", 1800, "active"),
            ("BR-1", "S2", "CL-01", "BRAVO", 2100, "active"),
            ("C-1", "S3", "CL-01", "CHARLIE", 2300, "active"),
        ],
    )
    db.executemany(
        "INSERT INTO readings(cell_id, ts, ingest_seq, dl_bytes_total, prb_util, avail_sec) VALUES(?,?,?,?,?,?)",
        [
            ("A-1", "2026-12-07T10:00:00Z", 1, 0, 42.0, 300),
            ("A-1", "2026-12-07T10:05:00Z", 2, 0, 87.5, 300),
            ("BR-1", "2026-12-07T10:00:00Z", 3, 0, 55.0, 300),
            ("C-1", "2026-12-07T10:00:00Z", 4, 0, 0.4, 300),
            ("C-1", "2026-12-07T10:05:00Z", 5, 0, 0.995, 300),
        ],
    )
    assert vendor_prb_scales(db) == {"ALPHA": 1.0, "BRAVO": 1.0, "CHARLIE": 100.0}
