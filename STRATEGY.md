# Strategy: calm drift, sized for MPPM gamma=10

Race window 2026-12-28T21:54Z to 2027-01-04T21:54Z, scored on UTC
calendar-day splits by annualised MPPM at gamma 10; paid places need MPPM
above the cash par floor. At gamma 10 the variance penalty is roughly
5 * sigma^2 annualised, so a quiet book that drifts up beats a loud book
that swings. One liquidation scores the floor, so this bot trades spot
only: no leverage, no funding, no liquidation, sell only what it holds.

- Universe: BTC-USD, ETH-USD, SOL-USD spot on predicted.gg, hourly closes
  from Kraken's public OHLC endpoint (predicted.gg serves no quotes).
- Signal: full strength only when EMA24 > EMA96, price > EMA96 and the
  48h return is positive; strength then scales 0.4 to 1.0 by the EMA gap
  measured in units of realised daily volatility. Price above EMA96 with
  a positive 24h return but no EMA cross yet earns a quarter-strength base
  allocation. Price at or below EMA96 means flat.
- Size: full-strength weights 16/11/8% of equity (35% gross cap), scaled
  down when realised daily vol exceeds a 2% budget (floor 0.3x, never
  levered up when calm). Entries are tranched at 4% of equity per hourly
  cycle with a 1.2% deadband, so the book builds over several fills and
  never churns on noise. No single order approaches the 25% venue cap.
- Exits and stops: trend loss sells the coin in full; a coin down 6% from
  average cost is sold; a 2.5% drawdown from peak equity flattens the book
  and pauses new risk for 24h; a 4% loss from starting equity halts new
  risk for the rest of the race. Targets halve on the final day, no new
  buys after 2027-01-04T09:00Z, and the book is flat after
  2027-01-04T19:00Z so the last split is cash.
- Fill gate: tranched entries and trend exits normally clear 10 fills. If
  the count is behind schedule (under 8 fills on 1 Jan, under 12 on 3 Jan),
  tiny $700 XRP-USD probe round trips top it up at negligible risk.
- Gates: fresh agent, prediction of record is the signed PREDICTED.json
  bind receipt, every race order tagged mf1.<commit8>.<n>, at least 10
  window fills in asset_class crypto, no out-of-class fills.
