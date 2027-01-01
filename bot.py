import os, json, argparse, urllib.request, urllib.error

API_BASE = "https://api.predicted.gg"

def env(name, default=None):
    v = os.environ.get(name, default)
    return v

def api(method, path, key, data=None):
    url = API_BASE + path
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", "Bearer " + key)
    if data is not None:
        b = json.dumps(data).encode()
        req.add_header("Content-Type", "application/json")
        req.data = b
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, None

def load_state(path):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {"counter": 0}

def save_state(path, st):
    with open(path, "w") as f:
        json.dump(st, f)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--flatten", action="store_true")
    args = ap.parse_args()
    key = os.environ["PREDICTED_API_KEY"]
    commit8 = os.environ["COMMIT8"]
    state_file = os.environ.get("STATE_FILE", "bot-state.json")
    st = load_state(state_file)

    status, acct = api("GET", "/v1/account", key)
    equity = acct.get("equity", 0) if acct else 0
    status, positions = api("GET", "/v1/positions", key)
    positions = positions or []

    # day open equity from state
    day_open = st.get("day_open_equity", equity)
    if "day_open_equity" not in st:
        st["day_open_equity"] = equity

    from strategy import should_flatten, flatten_orders, target_notionals, momentum, rebalance_orders

    # fetch prices per slug
    slugs = ["btc","eth","sol","xrp","doge","ada","near","sui","uni","hype","zec"]
    momenta = {}
    for slug in slugs:
        stc, data = api("GET", f"/v1/assets/crypto/{slug}/prices", key)
        pts = data if isinstance(data, list) else (data or {}).get("points", []) if data else []
        # normalize to list of numbers if points are objects
        prices = []
        for p in pts:
            if isinstance(p, dict):
                prices.append(p.get("price", p.get("close", p.get("value"))))
            else:
                prices.append(p)
        momenta[slug] = momentum(prices)

    # current signed notionals
    current = {}
    for p in positions:
        slug = p.get("slug")
        qty = p.get("qty", 0)
        mv = abs(p.get("market_value", 0))
        current[slug] = (1 if qty >= 0 else -1) * mv

    if should_flatten(equity, day_open):
        orders = flatten_orders([{"slug": p.get("slug"), "qty": p.get("qty",0)} for p in positions])
    elif args.flatten:
        orders = flatten_orders([{"slug": p.get("slug"), "qty": p.get("qty",0)} for p in positions])
    else:
        targets = target_notionals(equity, momenta)
        orders = rebalance_orders(current, targets)

    # execute
    accepted = 0
    for o in orders:
        st["counter"] = st.get("counter", 0) + 1
        n = st["counter"]
        tag = None
        from strategy import order_tag
        tag = order_tag(commit8, n)
        payload = {"client_order_id": tag, "asset_class": "crypto",
                   "time_in_force": "day", **o}
        if args.dry_run:
            print(payload)
            # revert counter
            st["counter"] -= 1
            continue
        code, resp = api("POST", "/v1/orders", key, payload)
        print(code, resp if resp is not None else "")
        if 200 <= code < 300:
            accepted += 1
        else:
            st["counter"] -= 1
    if not args.dry_run:
        save_state(state_file, st)
    print("accepted", accepted)

if __name__ == "__main__":
    main()
