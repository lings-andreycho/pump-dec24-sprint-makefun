# SPDX-License-Identifier: MIT
"""Paper-trading sprinter for the six-hour Pump.fun replay window.

The desk rule is patience first: a mint earns attention only after real
reserve has arrived, several distinct wallets have bought, buy flow is
clearly ahead of sell flow, and the curve price has lifted off its first
mark without turning parabolic. Each mint gets a single attempt, sized
as a modest fixed clip, and every open paper position carries four ways
out -- a profit target, a loss floor, a trailing give-back, and a clock.
Nothing here touches a network or a dice roll, so replaying the same
batch stream always reproduces the same order stream byte for byte.
"""

import json
import sys

ONE_SOL = 1_000_000_000
CLIP = 350_000_000                 # fixed paper clip: 0.35 SOL a shot
RESERVE_FLOOR = 2 * ONE_SOL        # real reserve that must pre-exist
BUYER_FLOOR = 5                    # distinct buyers before we look
LIFT_MIN = 1.25                    # smallest rise worth chasing
LIFT_MAX = 4.0                     # beyond this the door is crowded
TARGET = 1.60                      # bank the win at +60 percent
FLOOR = 0.75                       # cut the loss at -25 percent
GIVE_BACK = 0.80                   # leave 20 percent under the peak
HOLD_LIMIT = 6000                  # slots a position may sit open
AGE_LIMIT = 20000                  # slots after birth we stop caring
POSITION_CAP = 8
SLIPPAGE = 800                     # basis points tolerated per order
SMALLEST_CLIP = 50_000_000         # dust below 0.05 SOL is not a trade


def whole(value, fallback=0):
    """Coerce replay numbers to int, forgiving strings and gaps."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


class MintWatch:
    """Everything the replay has told us about one mint so far."""

    __slots__ = (
        "opening", "latest", "reserve", "bought", "sold",
        "buyers", "born", "graduated",
    )

    def __init__(self, slot):
        self.opening = None        # first curve price ever marked
        self.latest = None         # most recent curve price marked
        self.reserve = 0           # real SOL sitting on the curve
        self.bought = 0            # cumulative buy volume, lamports
        self.sold = 0              # cumulative sell volume, lamports
        self.buyers = set()        # distinct wallets seen buying
        self.born = slot           # slot this mint first appeared
        self.graduated = False     # curve completed and moved on

    def observe(self, event):
        # Two generations of field names circulate in this feed: raw
        # events speak of sol reserves and sol amounts, while marks
        # speak of quote reserves and quote amounts. Reading both
        # spellings keeps a marks-only update from going invisible.
        virtual_sol = whole(
            event.get("virtual_sol_reserves")
            or event.get("virtual_quote_reserves"))
        virtual_tok = whole(event.get("virtual_token_reserves"))
        if virtual_sol > 0 and virtual_tok > 0:
            self.latest = virtual_sol / virtual_tok
            if self.opening is None:
                self.opening = self.latest
        self.reserve = whole(
            event.get("real_sol_reserves")
            or event.get("real_quote_reserves"),
            self.reserve)
        kind = event.get("event")
        if kind == "TradeEvent":
            size = whole(
                event.get("sol_amount") or event.get("quote_amount"))
            if event.get("is_buy"):
                self.bought += size
                if event.get("user"):
                    self.buyers.add(event["user"])
            else:
                self.sold += size
        elif kind == "CompleteEvent":
            self.graduated = True

    def lift(self):
        """How far the price has climbed from its opening mark."""
        if self.latest is None or self.opening is None:
            return None
        return self.latest / self.opening


class Sprinter:
    """The strategy brain: watches mints, holds paper, emits orders."""

    def __init__(self, hello):
        caps = hello.get("caps") or {}
        self.position_cap = min(
            POSITION_CAP,
            whole(caps.get("max_open_positions"), POSITION_CAP)
            or POSITION_CAP)
        self.order_cap = whole(caps.get("max_orders_per_batch"), 4) or 4
        self.reserve_bps = whole(
            caps.get("max_order_bps_of_real_reserve"), 10000)
        self.cash = whole(
            (hello.get("capital") or {}).get("lamports"), 10 * ONE_SOL)
        self.watches = {}          # mint -> MintWatch
        self.holdings = {}         # mint -> entry/peak/slot/tokens
        self.in_flight = set()     # buys sent, fill not yet seen
        self.done_with = set()     # exited mints, never chased again
        self.serial = 0            # client order id counter

    def watch(self, mint, slot):
        found = self.watches.get(mint)
        if found is None:
            found = self.watches[mint] = MintWatch(slot)
        return found

    def sync_account(self, account):
        """Trust the venue's cash and token counts over our guesses."""
        if not isinstance(account, dict):
            return
        if "cash_lamports" in account:
            self.cash = whole(account.get("cash_lamports"), self.cash)
        for held in account.get("positions") or []:
            if not isinstance(held, dict):
                continue
            mint = held.get("mint")
            tokens = whole(
                held.get("token_amount") or held.get("qty")
                or held.get("amount"))
            if mint and tokens > 0 and mint in self.holdings:
                self.holdings[mint]["tokens"] = tokens

    def sync_fills(self, fills):
        """Fold execution reports back into holdings and in-flight."""
        for fill in fills or []:
            if not isinstance(fill, dict):
                continue
            mint = fill.get("mint")
            if not mint:
                continue
            self.in_flight.discard(mint)
            tokens = whole(
                fill.get("token_amount") or fill.get("qty")
                or fill.get("amount"))
            if fill.get("side") == "buy" and tokens > 0 \
                    and mint in self.holdings:
                self.holdings[mint]["tokens"] = tokens
            if fill.get("side") == "sell" \
                    and fill.get("status") == "filled":
                self.holdings.pop(mint, None)

    def exit_orders(self, slot):
        """Close any holding whose target, floor, trail, or clock hit."""
        orders = []
        for mint, held in list(self.holdings.items()):
            watch = self.watches.get(mint)
            if watch is None or watch.latest is None \
                    or not held.get("tokens"):
                continue
            held["peak"] = max(held["peak"], watch.latest)
            versus_entry = watch.latest / held["entry"]
            versus_peak = watch.latest / held["peak"]
            stale = slot - held["slot"] > HOLD_LIMIT
            # A graduated curve will not mark a better price later,
            # so completion alone is reason enough to walk away.
            if watch.graduated or versus_entry >= TARGET \
                    or versus_entry <= FLOOR \
                    or versus_peak <= GIVE_BACK or stale:
                self.serial += 1
                orders.append({
                    "side": "sell",
                    "client_id": f"s{self.serial}",
                    "mint": mint,
                    "token_amount": str(held["tokens"]),
                    "max_slippage_bps": SLIPPAGE,
                })
                del self.holdings[mint]
                self.done_with.add(mint)
        return orders

    def candidate_score(self, mint, watch, slot):
        """Rank score for a mint, or None when it fails any gate."""
        if mint in self.holdings or mint in self.in_flight \
                or mint in self.done_with or watch.graduated:
            return None
        climb = watch.lift()
        if climb is None:
            return None
        if watch.reserve < RESERVE_FLOOR \
                or len(watch.buyers) < BUYER_FLOOR:
            return None
        if watch.bought < 1.5 * max(1, watch.sold):
            return None
        if climb < LIFT_MIN or climb > LIFT_MAX \
                or slot - watch.born > AGE_LIMIT:
            return None
        # Breadth tempers raw climb: many wallets lifting a coin
        # together outrank one wallet spiking it on its own.
        breadth = min(len(watch.buyers), 20) / 20.0
        return climb * (0.7 + 0.3 * breadth)

    def clip_for(self, watch):
        """Size one shot: fixed clip, reserve share, and cash quarter.

        The venue caps an order at a share of the curve's real
        reserve, and we never stake more than a quarter of the
        paper cash left, so eight positions cannot drain the book
        on the first busy batch.
        """
        ceiling = watch.reserve * self.reserve_bps // 10000 \
            if self.reserve_bps else CLIP
        return min(CLIP, ceiling, self.cash // 4)

    def entry_orders(self, slot, budget):
        """Spend the leftover order budget on the best-ranked mints."""
        ranked = []
        for mint, watch in self.watches.items():
            score = self.candidate_score(mint, watch, slot)
            if score is not None:
                ranked.append((score, mint))
        ranked.sort(reverse=True)
        orders = []
        for _score, mint in ranked:
            if len(orders) >= budget:
                break
            if len(self.holdings) + len(self.in_flight) \
                    >= self.position_cap:
                break
            watch = self.watches[mint]
            spend = self.clip_for(watch)
            if spend < SMALLEST_CLIP:
                continue
            self.serial += 1
            orders.append({
                "side": "buy",
                "client_id": f"b{self.serial}",
                "mint": mint,
                "quote_lamports": str(spend),
                "max_slippage_bps": SLIPPAGE,
            })
            self.in_flight.add(mint)
            self.holdings[mint] = {
                "entry": watch.latest,
                "peak": watch.latest,
                "slot": slot,
                "tokens": int(spend / watch.latest)
                if watch.latest else 0,
            }
            self.cash -= spend
        return orders

    def on_batch(self, batch):
        slot = whole(batch.get("slot"))
        for event in batch.get("events") or []:
            if isinstance(event, dict) and event.get("mint"):
                self.watch(event["mint"], slot).observe(event)
        for mark in batch.get("marks") or []:
            if isinstance(mark, dict) and mark.get("mint"):
                self.watch(mark["mint"], slot).observe(mark)
        self.sync_fills(batch.get("fills"))
        self.sync_account(batch.get("account"))
        # Exits go first so a closing slot never starves behind buys.
        orders = self.exit_orders(slot)
        if len(orders) < self.order_cap:
            orders += self.entry_orders(
                slot, self.order_cap - len(orders))
        return orders[:self.order_cap]


def serve(stream_in, stream_out):
    """Speak the replay protocol: hello, then batches, then done."""
    bot = None
    for raw in stream_in:
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            # A stray JSON scalar is not a protocol frame; skipping
            # it keeps one malformed line from ending the session.
            continue
        kind = message.get("type")
        if kind == "hello":
            bot = Sprinter(message)
        elif kind == "batch":
            if bot is None:
                bot = Sprinter({})
            try:
                orders = bot.on_batch(message)
            except Exception:
                orders = []
            stream_out.write(json.dumps({
                "type": "reply",
                "seq": message.get("seq", 0),
                "orders": orders,
            }) + "\n")
            stream_out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    serve(sys.stdin, sys.stdout)
