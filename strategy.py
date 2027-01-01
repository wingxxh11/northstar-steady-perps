import re

SYMBOLS = ["BTC-PERP.HYPERLIQUID","ETH-PERP.HYPERLIQUID","SOL-PERP.HYPERLIQUID","XRP-PERP.HYPERLIQUID","DOGE-PERP.HYPERLIQUID","ADA-PERP.HYPERLIQUID","NEAR-PERP.HYPERLIQUID","SUI-PERP.HYPERLIQUID","UNI-PERP.HYPERLIQUID","HYPE-PERP.HYPERLIQUID","ZEC-PERP.HYPERLIQUID"]
SLUGS = ["btc","eth","sol","xrp","doge","ada","near","sui","uni","hype","zec"]
SLUG_BY_SYMBOL = dict(zip(SYMBOLS, SLUGS))

def mppm(daily_returns, gamma=10, periods=365):
    if not daily_returns:
        return 0.0
    n = len(daily_returns)
    avg = sum((1 + r) ** gamma for r in daily_returns) / n
    if avg <= 0:
        return 0.0
    return (avg ** (1.0 / gamma) - 1.0) * periods

def order_tag(commit8, n):
    if not isinstance(commit8, str) or not re.fullmatch(r"[0-9a-f]{8}", commit8):
        raise ValueError("invalid commit8")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ValueError("invalid n")
    return f"mf1.{commit8}.{n}"

def momentum(prices):
    if not prices or len(prices) < 2:
        return 0.0
    last = prices[-1]
    def ret(k):
        if len(prices) <= k:
            return 0.0
        base = prices[-1 - k]
        if base == 0:
            return 0.0
        return (last - base) / base
    return 0.6 * ret(24) + 0.4 * ret(72)

def target_notionals(equity, momenta):
    gross = 0.80 * equity
    abs_m = {k: abs(v) for k, v in momenta.items()}
    total = sum(abs_m.values())
    if total == 0:
        return {}
    out = {}
    for k, m in momenta.items():
        t = gross * (abs_m[k] / total) * (1 if m >= 0 else -1)
        cap = 0.20 * equity
        if abs(t) > cap:
            t = cap * (1 if t >= 0 else -1)
        if abs(t) < 250:
            continue
        out[k] = t
    return out

def should_flatten(equity, day_open_equity):
    return equity <= day_open_equity * (1 - 0.012)

def slug_of_symbol(symbol):
    if not isinstance(symbol, str):
        return None
    if symbol in SLUG_BY_SYMBOL:
        return SLUG_BY_SYMBOL[symbol]
    head = symbol.split("-")[0].lower()
    return head if head in SLUGS else None

def symbol_of_slug(slug):
    for sym, sl in SLUG_BY_SYMBOL.items():
        if sl == slug:
            return sym
    return None

def flatten_orders(positions):
    orders = []
    for p in positions:
        qty = p.get("qty", 0)
        try:
            qty = float(qty)
        except (TypeError, ValueError):
            continue
        if qty == 0:
            continue
        symbol = p.get("symbol") or symbol_of_slug(p.get("slug"))
        if not symbol:
            continue
        orders.append({"symbol": symbol, "side": "sell" if qty > 0 else "buy",
                       "type": "market", "qty": abs(qty)})
    return orders

def rebalance_orders(current_notionals, target_notionals_map):
    orders = []
    for slug, tgt in target_notionals_map.items():
        cur = current_notionals.get(slug, 0)
        diff = tgt - cur
        if abs(diff) < 250:
            continue
        symbol = symbol_of_slug(slug)
        if not symbol:
            continue
        orders.append({"symbol": symbol, "side": "buy" if diff > 0 else "sell",
                       "type": "market", "notional": f"{abs(diff):.2f}"})
    for slug, cur in current_notionals.items():
        if slug not in target_notionals_map and abs(cur) > 0:
            symbol = symbol_of_slug(slug)
            if not symbol:
                continue
            orders.append({"symbol": symbol, "side": "sell" if cur > 0 else "buy",
                           "type": "market", "notional": f"{abs(cur):.2f}"})
    return orders
