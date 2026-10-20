"""Tier slot allocation tests.

`community_share` is exposed to residents as a slider, so its meaning must be
exactly "this fraction of the sources", with 0 meaning none at all.
"""

from __future__ import annotations

import pytest

from cite.esindex import allocate_slots


def shares(community: float) -> dict[str, float]:
    return {"official": 1.0 - community, "community": community}


@pytest.mark.parametrize(
    "share,expected",
    [
        (0.0, {"official": 6, "community": 0}),
        (0.35, {"official": 4, "community": 2}),
        (0.5, {"official": 3, "community": 3}),
        (0.55, {"official": 3, "community": 3}),
        (1.0, {"official": 0, "community": 6}),
    ],
)
def test_share_sets_slot_counts_when_both_tiers_are_plentiful(share, expected):
    assert allocate_slots(6, shares(share), {"official": 30, "community": 30}) == expected


def test_half_slots_round_up_like_the_ui():
    assert allocate_slots(5, shares(0.5), {"official": 30, "community": 30})["community"] == 3


def test_zero_share_never_receives_spillover():
    slots = allocate_slots(6, shares(0.0), {"official": 2, "community": 30})
    assert slots == {"official": 2, "community": 0}


def test_full_share_never_receives_spillover():
    slots = allocate_slots(6, shares(1.0), {"official": 30, "community": 1})
    assert slots == {"official": 0, "community": 1}


def test_unused_slots_spill_to_the_other_tier():
    slots = allocate_slots(6, shares(0.5), {"official": 30, "community": 1})
    assert slots == {"official": 5, "community": 1}


def test_spillover_is_limited_by_what_the_other_tier_has():
    slots = allocate_slots(6, shares(0.5), {"official": 2, "community": 1})
    assert slots == {"official": 2, "community": 1}


def test_single_tier_scope_gets_every_slot():
    assert allocate_slots(6, {"community": 1.0}, {"community": 30}) == {"community": 6}
