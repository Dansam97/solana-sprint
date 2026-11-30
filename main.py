"""Solana memecoin paper-trading bot for make.fun bounty
u-eager-stork-76-8871-2-sprint-6-hour-solana-437fa3e7.

Strategy (chosen by a 7-round local tournament over the kit's 24h calibration
window, split into four 6h windows): a launch sniper with a rug filter and
fast exits. Every coin is watched from its CreateEvent. In its first 3 slots
the bot buys only launches that pass the filter — real SOL on the curve between
0.5 and 30, the creator's own create-slot buy at most 2.5 SOL, at most 2
distinct non-creator buyers yet, the creator has not sold, and no heavy
selling. It stakes 0.10 SOL per coin, takes profit at +25%, cuts at -20%,
never holds past 25 slots, and exits at once when the creator sells. One
entry per coin, 150-slot cooldown after an exit.

Why this shape: the calibration market is adverse-selection heavy — momentum
chasing and dip buying both bleed, and letting winners run gives the gains
back (trailing stops tested much worse). The edge, such as it is, is in
filtering out the worst launches and banking quick +25% pops while capping
each loss at -20% over at most ~10 seconds of exposure. On the calibration
data it is the only family that posts a positive 6h window (+0.038 SOL) while
clearing the 20-coin guardrail in every window (23-36 qualifying coins) with
max drawdown under 1.5%. It still loses a little on average (-0.097 SOL per
24h) — the final window is unseen and memecoin replay PnL is high-variance,
so this is a variance play on a fresh 6h draw, not a guaranteed profit.

Deterministic: a pure function of the batches fed in. No clock, no randomness,
no I/O, no imports beyond the standard library. Iteration is over dicts and
lists in insertion order only; sets are used for membership/size only.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot

LAMPORTS_PER_SOL = 1_000_000_000
BPS = 10_000
# Protocol 95 bps + creator 30 bps, taken on the sell side.
CURVE_FEE_BPS = 125

# --- entry filter ---
MIN_AGE = 0
MAX_AGE = 3
STAKE_LAMPORTS = 100_000_000          # 0.10 SOL per coin
MIN_BUY_LAMPORTS = 20_000_000         # 0.02 SOL: smallest buy worth a tx fee
MIN_REAL_SOL_LAMPORTS = 500_000_000   # 0.5 SOL on the curve
MAX_REAL_SOL_LAMPORTS = 30_000_000_000
MAX_DEV_BUY_LAMPORTS = 2_500_000_000  # 2.5 SOL: creator's create-slot buy
MAX_BUYERS = 2                        # distinct non-creator buyers at entry
BUY_SLIPPAGE_BPS = 10_000
MAX_ENTRIES_PER_COIN = 1
COOLDOWN_SLOTS = 150

# --- exits ---
TAKE_PROFIT_BPS = 2_500               # +25%
STOP_LOSS_BPS = 2_000                 # -20%
MAX_HOLD_SLOTS = 25
EXIT_ON_DEV_SELL = True
SELL_SLIPPAGE_BPS = 10_000


def sell_value_lamports(tokens, vq, vt, tx_fee):
    """What selling `tokens` against (vq, vt) pays after curve fees, minus one tx fee."""
    if tokens <= 0 or vt <= 0:
        return 0
    quote = tokens * vq // (vt + tokens)
    quote -= (quote * CURVE_FEE_BPS + BPS - 1) // BPS
    return quote - tx_fee


class Coin:
    """Per-mint launch tape, kept from its CreateEvent."""

    __slots__ = (
        "created_slot", "creator", "dev_buy", "trades", "buyers", "bought",
        "sold_by_others", "big_sell_bps", "dev_sold", "entries", "last_exit_slot",
    )

    def __init__(self, created_slot, creator):
        self.created_slot = created_slot
        self.creator = creator
        self.dev_buy = 0
        self.trades = 0
        self.buyers = set()
        self.bought = 0
        self.sold_by_others = 0
        self.big_sell_bps = 0
        self.dev_sold = False
        self.entries = 0
        self.last_exit_slot = -10 ** 12


class Held:
    """A position the bot opened (or is trying to open)."""

    __slots__ = ("opened_slot", "exiting", "filled")

    def __init__(self, opened_slot):
        self.opened_slot = opened_slot
        self.exiting = False
        self.filled = False


_coins = {}
_held = {}


def _coin(mint):
    coin = _coins.get(mint)
    if coin is None:
        coin = Coin(None, None)
        _coins[mint] = coin
    return coin


def _entry_ok(coin, slot, real_quote_lamports):
    """The rug filter: true only for a launch young enough and clean enough to buy."""
    if coin.created_slot is None:
        return False
    age = slot - coin.created_slot
    if age < MIN_AGE or age > MAX_AGE:
        return False
    if real_quote_lamports < MIN_REAL_SOL_LAMPORTS or real_quote_lamports > MAX_REAL_SOL_LAMPORTS:
        return False
    if coin.dev_buy > MAX_DEV_BUY_LAMPORTS:
        return False
    if coin.dev_sold:
        return False
    if len(coin.buyers) > MAX_BUYERS:
        return False
    if coin.bought > 0 and coin.sold_by_others > coin.bought:
        return False
    if coin.big_sell_bps > BPS:
        return False
    return True


def on_batch(state, batch):
    slot = batch["slot"]
    traded = []
    for event in batch["events"]:
        kind = event.get("event")
        mint = event.get("mint")
        if not isinstance(mint, str):
            continue
        if kind == "CreateEvent":
            # A create without a slot cannot be aged, so it cannot be traded.
            if not isinstance(event.get("slot"), int):
                continue
            coin = _coin(mint)
            coin.created_slot = event["slot"]
            coin.creator = event.get("creator")
        elif kind == "TradeEvent":
            # Malformed trade fields are skipped, never fatal: a crash here
            # would fail the whole run, and one bad event is not worth that.
            if not isinstance(event.get("slot"), int):
                continue
            sol_raw = event.get("sol_amount")
            if not isinstance(sol_raw, (int, str)):
                continue
            try:
                sol = int(sol_raw)
            except ValueError:
                continue
            user = event.get("user")
            coin = _coin(mint)
            coin.trades += 1
            is_dev = user == coin.creator
            if event.get("is_buy"):
                coin.bought += sol
                if is_dev and event["slot"] == coin.created_slot:
                    coin.dev_buy += sol
                elif not is_dev and isinstance(user, str):
                    coin.buyers.add(user)
            else:
                if is_dev:
                    coin.dev_sold = True
                else:
                    coin.sold_by_others += sol
                    rq_raw = event.get("real_quote_reserves")
                    if isinstance(rq_raw, (int, str)):
                        rq_before = int(rq_raw) + sol
                        if rq_before > 0:
                            bps = sol * BPS // rq_before
                            if bps > coin.big_sell_bps:
                                coin.big_sell_bps = bps
            traded.append(mint)
        elif kind == "CompleteEvent":
            coin = _coins.get(mint)
            if coin is not None:
                coin.entries = MAX_ENTRIES_PER_COIN

    cap = state.hello["caps"]["max_orders_per_batch"]
    tx_fee = state.tx_fee_lamports()
    orders = []
    pending_mints = set()
    for pending in state.pending.values():
        pending_mints.add(pending.order["mint"])

    # --- exits first: take profit, cut losses, age out, flee the creator ---
    for mint in list(_held.keys()):
        held = _held[mint]
        position = state.positions.get(mint)
        curve = state.curves.get(mint)
        if position is None:
            if mint not in pending_mints:
                coin = _coin(mint)
                if held.filled:
                    coin.last_exit_slot = slot
                else:
                    coin.entries -= 1
                del _held[mint]
            continue
        held.filled = True
        if curve is None or curve.complete:
            continue
        value = sell_value_lamports(
            position.token_amount,
            curve.virtual_quote_reserves,
            curve.virtual_token_reserves,
            tx_fee,
        )
        cost = position.cost_lamports
        do_exit = held.exiting
        if not do_exit and cost > 0:
            if value * BPS >= cost * (BPS + TAKE_PROFIT_BPS):
                do_exit = True
            elif value * BPS <= cost * (BPS - STOP_LOSS_BPS):
                do_exit = True
        if not do_exit and slot - held.opened_slot > MAX_HOLD_SLOTS:
            do_exit = True
        if not do_exit and EXIT_ON_DEV_SELL:
            coin = _coins.get(mint)
            if coin is not None and coin.dev_sold:
                do_exit = True
        if not do_exit:
            continue
        held.exiting = True
        if mint in pending_mints:
            continue
        if len(orders) >= cap:
            break
        orders.append({
            "side": "sell",
            "mint": mint,
            "token_amount": position.token_amount,
            "max_slippage_bps": SELL_SLIPPAGE_BPS,
        })

    # --- entries: only fresh, filtered launches, one per coin ---
    free = state.free_cash_lamports()
    slots_left = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
    for mint in traded:
        if len(orders) >= cap:
            break
        if slots_left <= 0:
            break
        if mint in pending_mints or mint in _held:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        coin = _coins.get(mint)
        if coin is None:
            continue
        if coin.entries >= MAX_ENTRIES_PER_COIN:
            continue
        if slot - coin.last_exit_slot < COOLDOWN_SLOTS:
            continue
        if not _entry_ok(coin, slot, curve.real_quote_reserves):
            continue
        amount = min(state.max_buy_lamports(mint), STAKE_LAMPORTS)
        if amount > free - tx_fee:
            amount = free - tx_fee
        if amount < MIN_BUY_LAMPORTS:
            continue
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": amount,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        free -= amount + tx_fee
        _held[mint] = Held(slot)
        coin.entries += 1
        slots_left -= 1
    return orders


makefun_bot.run(on_batch)
