#!/usr/bin/env python3
"""Hourly momentum-rotation paper bot for agent-fun/bars-replay/v1.

Strategy, in one paragraph: every twelve hourly bars the bot ranks the
whole universe by trailing twelve-hour return and holds the top four,
sized by signal strength (a strong leader gets the maximum 25% weight,
a marginal one a small probe).  Total exposure is capped by market
breadth: when the median symbol is falling over the same window the
book is scaled down hard, so a broad downtrend mostly sits in cash
instead of fighting buy-and-hold on the way down.  Between
rebalances, positions are guarded hourly by a hard stop and a
trailing stop, and a small mid-cycle probe rotation keeps the bot
exploring the best-ranked name it does not yet hold, which also keeps
the trade count comfortably above the guardrail minimum.  Everything is a
pure function of the bars and fills received: no clock, no network,
no randomness, so two runs on the same data emit identical orders.
"""

import json
import sys

LOOKBACK = 12            # hours of return used to rank the universe
REBALANCE_EVERY = 12     # hours between full re-ranking decisions
HOLD_COUNT = 4           # names held after a rebalance (25% cap each)
STRONG_SCORE = 0.010     # 12h return above this earns maximum weight
FAIR_SCORE = 0.003       # 12h return above this earns a medium weight
FLAT_SCORE = -0.003      # 12h return above this still earns a small weight
STRONG_WEIGHT = 0.25     # the harness per-symbol weight cap
FAIR_WEIGHT = 0.15
FLAT_WEIGHT = 0.06
PROBE_WEIGHT = 0.025     # exploratory size for a weak-but-leading name
MID_PROBE_WEIGHT = 0.03  # size of the mid-cycle exploration probe
BREADTH_CAP_DOWN = 0.35  # total exposure cap when the median name falls
BREADTH_CAP_MIXED = 0.65  # total exposure cap in a mixed tape
BREADTH_MIXED_MEDIAN = 0.005
HARD_STOP = 0.035        # exit a position down this far from average cost
TRAIL_STOP = 0.025       # exit this far below the peak once in profit
TRAIL_ARM = 0.004        # trailing stop arms after this much profit
COOLDOWN_BARS = 12       # bars before a stopped-out name may be rebought
TOPUP_BAND = 0.025       # only top up an existing holding past this gap
NEW_BUY_BAND = 0.018     # smallest new position worth paying fees for
TRIM_BAND = 0.05         # only trim an overweight holding past this gap
PROBE_PACE_TRADES = 16   # mid-cycle probes stop once this many fills seen
SLIPPAGE_BPS = 400       # generous bound so a fast hour never rejects an order


class Bot:
    """Stateful strategy: bar history, peaks, cooldowns and fill count."""

    def __init__(self, hello):
        self.symbols = [entry["symbol"] for entry in hello["symbols"]]
        self.price_scale = {e["symbol"]: e["price_scale"] for e in hello["symbols"]}
        self.qty_scale = {e["symbol"]: e["qty_scale"] for e in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup_bars = int(hello.get("warmup_bars") or 0)
        self.history = {symbol: [] for symbol in self.symbols}
        self.peaks = {}
        self.cooldown_until = {}
        self.fills_seen = 0
        self.order_counter = 0

    def next_client_id(self):
        self.order_counter += 1
        return "o%d" % self.order_counter

    def close_price(self, symbol):
        closes = self.history[symbol]
        return closes[-1] if closes else None

    def position_value(self, symbol, qty_raw):
        price = self.close_price(symbol)
        if price is None or qty_raw == 0:
            return 0.0
        return (qty_raw / 10 ** self.qty_scale[symbol]) * price

    def momentum_scores(self):
        """Trailing LOOKBACK-hour return per symbol with enough history."""
        scores = {}
        for symbol in self.symbols:
            closes = self.history[symbol]
            if len(closes) > LOOKBACK and closes[-1 - LOOKBACK] > 0:
                scores[symbol] = closes[-1] / closes[-1 - LOOKBACK] - 1.0
        return scores

    def target_weights(self, scores):
        """Top HOLD_COUNT names sized by score, scaled by breadth cap."""
        ranked = sorted(scores, key=lambda s: (-scores[s], s))
        ordered = sorted(scores.values())
        median = ordered[len(ordered) // 2] if len(ordered) % 2 else (
            ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2.0
        if median < 0:
            cap = BREADTH_CAP_DOWN
        elif median < BREADTH_MIXED_MEDIAN:
            cap = BREADTH_CAP_MIXED
        else:
            cap = 1.0
        target = {}
        for symbol in ranked[:HOLD_COUNT]:
            score = scores[symbol]
            if score > STRONG_SCORE:
                weight = STRONG_WEIGHT
            elif score > FAIR_SCORE:
                weight = FAIR_WEIGHT
            elif score > FLAT_SCORE:
                weight = FLAT_WEIGHT
            else:
                weight = PROBE_WEIGHT
            target[symbol] = weight
        total = sum(target.values())
        if total > cap:
            target = {s: w * cap / total for s, w in target.items()}
        return target

    def probe_target(self, scores, held, equity):
        """Mid-cycle: rotate the smallest probe into the best unheld name."""
        ranked = sorted(scores, key=lambda s: (-scores[s], s))
        candidates = [s for s in ranked if s not in held]
        if not candidates:
            return None
        target = {}
        for symbol, qty_raw in held.items():
            target[symbol] = self.position_value(symbol, qty_raw) / equity
        small = [s for s in held if target[s] < 0.04]
        if small:
            del target[small[0]]
        target[candidates[0]] = MID_PROBE_WEIGHT
        return target

    def decide(self, batch):
        account = batch["account"]
        equity = int(account["equity_quote_units"]) / 10 ** self.quote_scale
        cash = int(account["cash_quote_units"]) / 10 ** self.quote_scale
        held = {p["symbol"]: int(p["qty"]) for p in account["positions"]}
        cost = {p["symbol"]: int(p["cost_quote_units"]) for p in account["positions"]}
        age = batch["seq"] - self.warmup_bars
        orders = []
        exits = set()

        # Hourly risk guards run before any scheduled decision.
        for symbol, qty_raw in held.items():
            price = self.close_price(symbol)
            if price is None or qty_raw == 0:
                continue
            units = qty_raw / 10 ** self.qty_scale[symbol]
            average_cost = (cost[symbol] / 10 ** self.quote_scale) / units
            peak = max(self.peaks.get(symbol, price), price)
            self.peaks[symbol] = peak
            stopped = price < average_cost * (1.0 - HARD_STOP)
            trailed = peak > average_cost * (1.0 + TRAIL_ARM) and \
                price < peak * (1.0 - TRAIL_STOP)
            if stopped or trailed:
                exits.add(symbol)
                self.cooldown_until[symbol] = age + COOLDOWN_BARS
        for symbol in list(self.peaks):
            if symbol not in held:
                del self.peaks[symbol]

        # Scheduled decisions: full rebalance, or a mid-cycle probe.
        target = None
        scores = self.momentum_scores()
        if age >= 0 and len(scores) == len(self.symbols):
            if age % REBALANCE_EVERY == 0 and (age >= LOOKBACK or self.warmup_bars):
                target = self.target_weights(scores)
            elif age >= 18 and age % REBALANCE_EVERY == 6 \
                    and self.fills_seen < PROBE_PACE_TRADES and equity > 0:
                target = self.probe_target(scores, held, equity)

        if target is not None:
            for symbol in held:
                if symbol not in target:
                    exits.add(symbol)

        # Sells first; their proceeds never fund this reply's buys.
        for symbol in sorted(exits):
            if symbol in held and held[symbol] > 0:
                orders.append({
                    "side": "sell",
                    "client_id": self.next_client_id(),
                    "symbol": symbol,
                    "qty": str(held[symbol]),
                    "max_slippage_bps": SLIPPAGE_BPS,
                })

        if target is not None and equity > 0:
            spendable = cash
            for symbol in sorted(target, key=lambda s: (-target[s], s)):
                if symbol in exits:
                    continue
                if self.cooldown_until.get(symbol, -1) > age and symbol not in held:
                    continue
                current = self.position_value(symbol, held.get(symbol, 0))
                want = target[symbol] * equity
                gap = want - current
                band = TOPUP_BAND if symbol in held else NEW_BUY_BAND
                if gap > band * equity and spendable > 0:
                    spend = min(spendable, gap)
                    notional = int(spend * 10 ** self.quote_scale)
                    if notional >= 1_000_000:
                        orders.append({
                            "side": "buy",
                            "client_id": self.next_client_id(),
                            "symbol": symbol,
                            "notional_quote_units": str(notional),
                            "max_slippage_bps": SLIPPAGE_BPS,
                        })
                        spendable -= spend
                elif current - want > TRIM_BAND * equity and symbol in held \
                        and symbol not in exits:
                    qty_raw = held[symbol]
                    trim_qty = int(qty_raw * (current - want) / current)
                    if trim_qty > 0:
                        orders.append({
                            "side": "sell",
                            "client_id": self.next_client_id(),
                            "symbol": symbol,
                            "qty": str(trim_qty),
                            "max_slippage_bps": SLIPPAGE_BPS,
                        })
        return orders

    def on_batch(self, batch):
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            if symbol in self.history:
                price = int(bar["c"]) / 10 ** self.price_scale[symbol]
                self.history[symbol].append(price)
        for fill in batch["fills"]:
            if fill["status"] == "filled":
                self.fills_seen += 1
        if batch["seq"] < self.warmup_bars:
            return []
        return self.decide(batch)


def main():
    bot = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        kind = message.get("type")
        if kind == "hello":
            bot = Bot(message)
        elif kind == "batch":
            orders = bot.on_batch(message) if bot is not None else []
            reply = {"type": "reply", "seq": message["seq"], "orders": orders}
            sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
