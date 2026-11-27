"""Review checks for the frontend group's backend helpers."""

from __future__ import annotations

import pytest

from app.api.insights import _is_local


@pytest.mark.parametrize("url", [
    "http://192.168.1.5:8765", "http://10.0.0.2", "http://127.0.0.1:8765", "http://[::1]:8765",
    "http://x.localhost", "http://my-pc.local", "http://169.254.1.1", "",
])
def test_home_network_addresses_are_not_reachable_from_the_internet(url: str) -> None:
    assert _is_local(url) is True


@pytest.mark.parametrize("url", ["https://tracking.harvionyx.example", "https://8.8.8.8", "http://testserver"])
def test_public_addresses_are_reachable(url: str) -> None:
    assert _is_local(url) is False
