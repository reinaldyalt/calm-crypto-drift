import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
import bind
import main as bot


def test_nonce_shape():
    nonce = bind.nonce_for("predicted-crypto-week-02", "acct", "agt_x")
    assert nonce.startswith("mf1:") and len(nonce) == 44


def test_trend_strength_bounds():
    rising = [100.0 * (1.001 ** i) for i in range(240)]
    falling = [200.0 * (0.999 ** i) for i in range(240)]
    assert 0.4 <= bot.trend_strength(rising) <= 1.0
    assert bot.trend_strength(falling) == 0.0
    assert bot.trend_strength([100.0] * 60) == 0.0  # too little history


def test_vol_scale_never_levers_up():
    calm = [100.0] * 240
    wild = [100.0, 110.0] * 120
    assert bot.vol_scale(calm) == 1.0
    assert 0.30 <= bot.vol_scale(wild) < 1.0


def test_gross_cap_spot_only():
    assert sum(bot.WEIGHTS.values()) <= 0.35
    assert bot.TRANCHE <= 0.25  # venue single-order cap


def test_probe_schedule():
    assert not bot.probe_needed("2026-12-30T00:00:00Z", 0)
    assert bot.probe_needed("2027-01-01T00:00:00Z", 3)
    assert not bot.probe_needed("2027-01-01T00:00:00Z", 9)
    assert bot.probe_needed("2027-01-03T00:00:00Z", 11)
    assert not bot.probe_needed("2027-01-03T00:00:00Z", 12)
