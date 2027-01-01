import os, json, argparse, urllib.request, urllib.error, subprocess, shutil

API_BASE = "https://api.predicted.gg"
CURL_BIN = "curl"
MAX_GET_ATTEMPTS = 4
PRICE_WINDOW = "7d"

def env(name, default=None):
    v = os.environ.get(name, default)
    return v

def _to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default

def _to_price(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None

def _unwrap_positions(positions):
    if isinstance(positions, dict):
        positions = positions.get("items", positions.get("positions", []))
    if not isinstance(positions, list):
        return []
    return [p for p in positions if isinstance(p, dict)]

def _curl_available():
    return shutil.which(CURL_BIN) is not None

def _curl_request(method, url, key, body=None):
    args = [CURL_BIN, "-sS", "-X", method, "-H", "Authorization: Bearer " + key]
    if body is not None:
        args += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
    args += ["-w", "\n%{http_code}", url]
    proc = subprocess.run(
        args,
        input=body.encode() if body is not None else None,
        capture_output=True,
    )
    if proc.returncode != 0:
        return 0, None
    out = (proc.stdout or b"").decode(errors="replace")
    sep = out.rfind("\n")
    if sep < 0:
        return 0, None
    raw_body, raw_status = out[:sep], out[sep + 1:].strip()
    try:
        status = int(raw_status)
    except ValueError:
        return 0, None
    payload = None
    if raw_body:
        try:
            payload = json.loads(raw_body)
        except ValueError:
            payload = None
    return status, payload

def _urllib_request(method, url, key, body=None):
    req = urllib.request.Request(url, method=method)
    req.add_header("Authorization", "Bearer " + key)
    if body is not None:
        req.add_header("Content-Type", "application/json")
        req.data = body.encode()
    try:
        with urllib.request.urlopen(req) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:
        return 0, None

def _http(method, url, key, body=None):
    if _curl_available():
        try:
            return _curl_request(method, url, key, body)
        except Exception:
            pass
    return _urllib_request(method, url, key, body)

def api(method, path, key, data=None):
    url = API_BASE + path
    method = method.upper()
    body = json.dumps(data) if data is not None else None
    attempts = MAX_GET_ATTEMPTS if method == "GET" else 1
    status, payload = 0, None
    for _ in range(attempts):
        try:
            status, payload = _http(method, url, key, body)
        except Exception:
            status, payload = 0, None
        if 200 <= status < 300:
            return status, payload
    if method == "GET":
        return 0, None
    return status, payload

def price_path(slug):
    return f"/v1/assets/crypto/{slug}/prices?window={PRICE_WINDOW}"

def _parse_equity(acct, st):
    acct = acct if isinstance(acct, dict) else {}
    equity = _to_float(acct.get("equity", 0))
    if "equity" not in acct:
        equity = _to_float(st.get("day_open_equity", 0))
    if "day_open_equity" in st:
        day_open = _to_float(st.get("day_open_equity"), equity)
    else:
        day_open = equity
    return equity, day_open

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
    status, positions = api("GET", "/v1/positions", key)
    positions = _unwrap_positions(positions)

    equity, day_open = _parse_equity(acct, st)
    if "day_open_equity" not in st:
        st["day_open_equity"] = day_open

    from strategy import should_flatten, flatten_orders, target_notionals, momentum, rebalance_orders, slug_of_symbol

    # fetch prices per slug
    slugs = ["btc","eth","sol","xrp","doge","ada","near","sui","uni","hype","zec"]
    momenta = {}
    for slug in slugs:
        stc, data = api("GET", price_path(slug), key)
        pts = data if isinstance(data, list) else (data or {}).get("points", []) if data else []
        # normalize to list of numbers if points are objects
        prices = []
        for p in pts:
            if isinstance(p, dict):
                raw = p.get("price", p.get("close", p.get("value")))
            else:
                raw = p
            val = _to_price(raw)
            if val is not None:
                prices.append(val)
        momenta[slug] = momentum(prices)

    # current signed notionals
    current = {}
    for p in positions:
        slug = p.get("slug") or slug_of_symbol(p.get("symbol"))
        if not slug:
            continue
        qty = _to_float(p.get("qty", 0))
        mv = abs(_to_float(p.get("market_value", 0)))
        current[slug] = (1 if qty >= 0 else -1) * mv

    if should_flatten(equity, day_open):
        orders = flatten_orders(positions)
    elif args.flatten:
        orders = flatten_orders(positions)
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
