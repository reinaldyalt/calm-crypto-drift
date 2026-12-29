"""Calm Crypto Drift: low-gross spot trend bot for predicted-crypto-week-02.

Runs outside the make.fun sandbox, on the entrant's own machine, against
predicted.gg paper spot markets. One cycle per invocation (ONCE=1) or a loop.

Sizing is built for MPPM at gamma 10, which taxes variance hard: spot only
(no leverage, no funding, no liquidation), gross exposure capped at 35% of
equity across BTC/ETH/SOL, each coin held only while its hourly trend points
up, position size scaled down when realised volatility runs hot, entries
tranched, a 2.5% peak drawdown flattens the book for a day, and a 4% loss
from the starting equity halts new risk for the rest of the race. Every race
order is tagged mf1.<commit8>.<n> and carries asset_class "crypto".

Env: CT_API_KEY, RACE_COMMIT8 required. Optional: BOT_STATE_PATH,
POLL_INTERVAL_SEC, DRY_RUN=1 (print orders, send nothing), ONCE=1.
"""

from __future__ import annotations
import http.client

import json
import math
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "calm-crypto-drift/1.0"
# Coin -> share of equity at full trend strength. Sum is the gross cap.
WEIGHTS = {"BTC": 0.16, "ETH": 0.11, "SOL": 0.08}
assert sum(WEIGHTS.values()) <= 0.35
TRANCHE = 0.04          # most equity one order may add in one cycle
DEADBAND = 0.012        # ignore target gaps below this share of equity
DRAWDOWN_STOP = 0.025   # flatten and pause a day past this peak drawdown
HARD_HALT_LOSS = 0.04   # no new risk after losing this share of start equity
STOP_LOSS = 0.06        # sell a coin down this much from its average cost
TARGET_DAILY_VOL = 0.02  # per-coin vol budget the size scale aims at
NO_NEW_BUYS_AFTER = "2027-01-04T09:00:00Z"
DERISK_AFTER = "2027-01-04T00:00:00Z"   # halve targets on the final day
FLATTEN_AFTER = "2027-01-04T19:00:00Z"  # cash before the 21:54Z deadline
# Tiny round-trip probe on a coin outside the trend universe, used only if
# the fill count is behind schedule, so the 10-fill gate is never at risk.
PROBE_SYMBOL = "XRP-USD"
PROBE_NOTIONAL = "700"
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")


def http_json(url, payload=None, key=""):
    headers = {"Accept": "application/json", "User-Agent": UA}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    last = None
    for attempt in range(4):
        req = Request(url, data=data, headers=headers,
                      method="POST" if payload is not None else "GET")
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except (HTTPError, URLError, ConnectionError, TimeoutError,
                http.client.IncompleteRead) as exc:
            last = exc
            if isinstance(exc, HTTPError) and exc.code < 500:
                body = exc.read().decode(errors="replace")[:300]
                raise RuntimeError(f"HTTP {exc.code} {url}: {body}") from exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


def ema(values, span):
    if not values:
        return 0.0
    k = 2.0 / (span + 1.0)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1.0 - k)
    return out


def hourly_closes(coin):
    """Recent hourly closes from Kraken's public OHLC endpoint (no key)."""
    url = (f"https://api.kraken.com/0/public/OHLC?assetVersion=1"
           f"&pair={coin}/USD&interval=60")
    doc = http_json(url)
    result = doc.get("result") or {}
    rows = result.get(f"{coin}/USD") or []
    closes = []
    for row in rows[-240:]:
        try:
            closes.append(float(row[4]))  # close
        except (IndexError, TypeError, ValueError):
            continue
    return closes


def daily_vol(closes):
    """Realised daily volatility from the last 72 hourly log returns."""
    tail = closes[-73:]
    rets = [math.log(b / a) for a, b in zip(tail, tail[1:]) if a > 0 and b > 0]
    if len(rets) < 24:
        return 0.0
    mean = sum(rets) / len(rets)
    hourly = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
    return hourly * math.sqrt(24)


def vol_scale(closes):
    """Scale size down when vol runs hot; never lever up when calm."""
    vol = daily_vol(closes)
    if vol <= TARGET_DAILY_VOL:
        return 1.0
    return max(0.30, TARGET_DAILY_VOL / vol)


def trend_strength(closes):
    """0 when flat/down, else 0.4..1 by EMA gap in units of daily vol.

    Full strength requires fast EMA above slow EMA, price above the slow
    EMA, and a positive 48h return, so one green hour never opens a full
    position. Price above the slow EMA with a positive 24h return but no
    EMA cross yet earns a quarter-strength base allocation, so a recovery
    is not missed while the fast EMA catches up.
    """
    if len(closes) < 120:
        return 0.0
    fast, slow = ema(closes, 24), ema(closes, 96)
    if slow <= 0 or closes[-1] <= slow:
        return 0.0
    if fast <= slow:
        return 0.25 if closes[-1] > closes[-25] else 0.0
    if closes[-1] <= closes[-49]:
        return 0.25
    vol = daily_vol(closes) or TARGET_DAILY_VOL
    gap_in_vols = ((fast - slow) / slow) / vol
    return min(1.0, 0.4 + 0.6 * gap_in_vols)


def probe_needed(now, fills):
    """True when the 10-fill gate needs help from tiny probe round trips."""
    if now >= "2027-01-03T00:00:00Z" and fills < 12:
        return True
    if now >= "2027-01-01T00:00:00Z" and fills < 8:
        return True
    return False


class Bot:
    def __init__(self):
        self.key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        self.dry = os.environ.get("DRY_RUN", "") == "1"
        if not self.key and not self.dry:
            raise RuntimeError("CT_API_KEY is required")
        if not COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars of the submitted commit")
        self.state_path = Path(os.environ.get(
            "BOT_STATE_PATH", str(Path.home() / ".calm-crypto-drift-state.json")))
        self.state = self._load()

    def _load(self):
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {"seq": int(time.time()), "peak_equity": 0.0,
                    "start_equity": 0.0, "paused_until": 0,
                    "halted": False, "fills": 0, "probe_qty": ""}

    def _save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_path)

    def send(self, order):
        self.state["seq"] += 1
        self._save()  # persist seq before sending: never reuse a client_order_id
        order["client_order_id"] = f"mf1.{self.commit8}.{self.state['seq']}"
        order.setdefault("asset_class", "crypto")
        order.setdefault("type", "market")
        order.setdefault("time_in_force", "gtc")
        if self.dry:
            print("DRY", json.dumps(order))
            return {"order": {"status": "dry-run", "filled_qty": "0"}}
        result = http_json(API + "/v1/orders", payload=order, key=self.key)
        placed = result.get("order") or {}
        if float(placed.get("filled_qty") or 0) > 0:
            self.state["fills"] = self.state.get("fills", 0) + 1
            self._save()
        print(f"order {order['client_order_id']} {order['side']} "
              f"{order['symbol']} -> {placed.get('status')} "
              f"filled={placed.get('filled_qty')}", flush=True)
        return result

    def sell_all(self, symbol, held):
        qty = str(held.get("qty") or "0")
        if float(qty) > 0:
            self.send({"symbol": symbol, "side": "sell", "qty": qty})
            return True
        return False

    def cycle(self):
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        if self.dry and not self.key:
            equity, positions = 100000.0, {}
        else:
            account = http_json(API + "/v1/account", key=self.key)
            equity = float(account.get("equity") or 0)
            if equity <= 0:
                raise RuntimeError("equity unavailable")
            positions = {}
            for item in http_json(API + "/v1/positions", key=self.key).get("items", []):
                if float(item.get("qty") or 0) != 0:
                    positions[item["symbol"]] = item
        if not self.state.get("start_equity"):
            self.state["start_equity"] = equity
        peak = max(self.state.get("peak_equity", 0.0), equity)
        self.state["peak_equity"] = peak
        paused = time.time() < self.state.get("paused_until", 0)
        if peak and equity < peak * (1 - DRAWDOWN_STOP) and not paused:
            print(f"drawdown stop: equity {equity:.0f} vs peak {peak:.0f}")
            self.state["paused_until"] = time.time() + 24 * 3600
            paused = True
        if equity < self.state["start_equity"] * (1 - HARD_HALT_LOSS):
            self.state["halted"] = True
        flatten = now >= FLATTEN_AFTER
        no_risk = flatten or paused or self.state.get("halted")
        derisk = 0.5 if now >= DERISK_AFTER else 1.0
        print(f"{now} equity=${equity:.0f} peak=${peak:.0f} "
              f"fills={self.state.get('fills', 0)} paused={paused} "
              f"halted={self.state.get('halted', False)} flatten={flatten}")

        for coin, weight in WEIGHTS.items():
            symbol = f"{coin}-USD"
            held = positions.get(symbol, {})
            held_qty = float(held.get("qty") or 0)
            try:
                closes = hourly_closes(coin)
            except Exception as exc:
                print(f"{symbol}: price fetch failed ({exc}), skipped")
                continue
            if not closes:
                print(f"{symbol}: no prices, skipped")
                continue
            price = closes[-1]
            strength = trend_strength(closes)
            avg_cost = float(held.get("avg_cost") or 0)
            stopped = (held_qty > 0 and avg_cost > 0
                       and price < avg_cost * (1 - STOP_LOSS))
            target = 0.0
            if not no_risk and not stopped and now < NO_NEW_BUYS_AFTER:
                target = (equity * weight * strength
                          * vol_scale(closes) * derisk)
            current = held_qty * price
            gap = target - current
            print(f"{symbol} px={price:.2f} strength={strength:.2f} "
                  f"dvol={daily_vol(closes):.3f} held=${current:.0f} "
                  f"target=${target:.0f}" + (" STOP" if stopped else ""))
            if target == 0.0 and held_qty > 0:
                self.sell_all(symbol, held)
            elif gap > equity * DEADBAND:
                notional = min(gap, equity * TRANCHE)
                self.send({"symbol": symbol, "side": "buy",
                           "notional": f"{notional:.2f}"})
            elif gap < -equity * DEADBAND and held_qty > 0:
                qty = f"{min(held_qty, abs(gap) / price):.6f}"
                if float(qty) > 0:
                    self.send({"symbol": symbol, "side": "sell", "qty": qty})

        # Probe round trips only if the fill gate is behind schedule.
        probe_held = positions.get(PROBE_SYMBOL, {})
        if flatten:
            self.sell_all(PROBE_SYMBOL, probe_held)
            self.state["probe_qty"] = ""
        elif probe_needed(now, self.state.get("fills", 0)):
            if self.state.get("probe_qty"):
                self.send({"symbol": PROBE_SYMBOL, "side": "sell",
                           "qty": self.state["probe_qty"]})
                self.state["probe_qty"] = ""
            elif float(probe_held.get("qty") or 0) > 0:
                self.sell_all(PROBE_SYMBOL, probe_held)
            else:
                result = self.send({"symbol": PROBE_SYMBOL, "side": "buy",
                                    "notional": PROBE_NOTIONAL})
                filled = str((result.get("order") or {}).get("filled_qty") or "")
                if filled and float(filled) > 0:
                    self.state["probe_qty"] = filled
        self._save()


def main():
    bot = Bot()
    poll = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "3600")))
    while True:
        try:
            bot.cycle()
        except Exception as exc:  # keep the loop alive across API hiccups
            print(f"cycle error: {exc}", file=sys.stderr, flush=True)
        if os.environ.get("ONCE", "") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
