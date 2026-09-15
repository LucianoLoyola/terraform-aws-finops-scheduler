# Feature: aws-finops-scheduler, Property 18: History TTL computation
"""Task 2.2 — property test for history TTL computation.

Property 18: History TTL computation.
Validates: Requirements 6.1, 6.2.

For any record creation epoch and any ``history_ttl_days`` in 1–365, the TTL
equals the creation epoch (seconds) plus ``history_ttl_days × 86400``.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from domain.history import SECONDS_PER_DAY, compute_ttl


@settings(max_examples=100)
@given(
    created_at_epoch=st.integers(min_value=0, max_value=4_102_444_800),  # up to year ~2100
    history_ttl_days=st.integers(min_value=1, max_value=365),
)
def test_compute_ttl_is_creation_epoch_plus_days_times_86400(
    created_at_epoch: int, history_ttl_days: int
) -> None:
    ttl = compute_ttl(created_at_epoch, history_ttl_days)

    assert ttl == created_at_epoch + history_ttl_days * SECONDS_PER_DAY
    # TTL is strictly in the future relative to creation (retention >= 1 day).
    assert ttl > created_at_epoch
