"""Detector checks with made-up transfers, no network. Run: python tests/test_rules.py"""
import os, sys, tempfile
os.environ.pop("VERCEL", None); os.environ.pop("CS_OFFLINE", None)
sys.path.insert(0, os.environ.get("CS_BACKEND") or os.path.join(os.path.dirname(__file__), "..", "backend"))
import engine as E, app as A
E.CACHE = tempfile.mkdtemp(); E.save_labels = lambda: None; E.LABEL_CACHE = {}; E.blockscout_label = lambda a: None
W = "0x" + "a7c1" * 10; X = "0x" + "b8d2" * 10; B = "0x" + "c9e3" * 10; T = 1_700_000_000; HOUR = 3600
def tx(f, t, v, ts=T): return dict(hash="h", frm=f, to=t, value=v, asset="ETH", ts=ts, kind="native", hop=1)
def rules(txs, w=W):
    G = E.build_graph(w, txs, "eth"); G["raw"] = txs
    return {r["id"]: r["detail"] for r in E.run_rules(G, "eth")[0]}
def pass_through_counts_only_what_left_within_a_day():
    assert "R3" not in rules([tx(X, W, 20), tx(W, B, 1, T + HOUR), tx(W, B, 18, T + 365 * 24 * HOUR)])
    assert "100% of 20.00" in rules([tx(X, W, 20), tx(W, B, 20, T + HOUR)])["R3"]
    late = [tx(X, W, 1), tx(W, B, 1, T + 90 * 24 * HOUR), tx(X, W, 50, T + 100 * 24 * HOUR), tx(W, B, 50, T + 100 * 24 * HOUR + HOUR)]
    assert "50.00 ETH (98% of 51.00" in rules(late)["R3"]  # between addresses that had already dealt with each other
def pass_through_never_counts_a_coin_twice():
    assert "100% of 20.00" in rules([tx(X, W, 20), tx(W, B, 20, T + HOUR), tx(W, X, 20, T + 2 * HOUR)])["R3"]
def the_wallets_own_public_tag_is_looked_up():
    asked = []; keep = E.blockscout_label
    def lab(a):
        asked.append(a)
        if a == W: E.LABEL_CACHE[a] = {"name": "Phisher 7", "cat": "exploit", "src": "blockscout tags"}
    E.blockscout_label = lab
    try: assert "R8" in rules([tx(X, W, 1)]) and W in asked
    finally: E.blockscout_label = keep; E.LABEL_CACHE.clear()
def a_sanctioned_btc_sender_is_seen_in_any_input():
    bad = sorted(E.OFAC_XBT)[0]; pay = dict(txid="t", status=dict(block_time=T, block_height=1), vout=[dict(scriptpubkey_address="me", value=10 ** 8)],
                                            vin=[dict(prevout=dict(scriptpubkey_address=a)) for a in ("clean", bad)])
    E.http_json = lambda url, *a, **k: [pay] if url.endswith("/txs/chain") else dict(chain_stats={})
    G = E.build_graph("me", E.fetch_btc("me")["txs"], "btc"); G["raw"] = []
    assert "R1" in {r["id"] for r in E.run_rules(G, "btc")[0]}
def a_real_eth_peel_chain_is_followed():
    a = lambda i: f"0xa7c1b8d2{i:032x}"; pays = {}; bal = 100.0; asked = []
    for i in range(1, 11):  # wallet i pays a small peel to 100+i and the rest to wallet i+1
        bal -= 3; pays[a(i)] = [(a(100 + i), 3.0), (a(i + 1), bal)]
    def bs(action, addr, offset, sort="asc", via=None):
        asked.append((action, addr))
        return [dict(hash="h", isError="0", timeStamp=str(T + int(addr[-4:], 16) * 60), value=str(int(v * 1e18)), to=t, **{"from": addr}) for t, v in pays.get(addr, [])] if action == "txlist" else []
    E._bs = bs; txs = E.fetch_eth(a(1)); G = E.build_graph(a(1), txs, "eth"); G["raw"] = txs
    found = {r["id"]: r["detail"] for r in E.run_rules(G, "eth")[0]}
    assert "R5" in found and "6 consecutive hops" in found["R5"], found
    assert len(asked) <= 3 + 4 + 4, asked  # wallet, its top recipients, then at most 4 more
    # only the peels are kept, and they count for R5 alone: a mixer or bridge down the line is not this wallet's deposit
    late = [t for t in txs if t["hop"] > 2]; assert late and all(t["to"] in {p for p, _ in pays[t["frm"]]} for t in late)
    mixer = next(k for k, n in E.KNOWN.items() if E.categorise(n) == "mixer"); pays[a(5)] = [(mixer, 3.0), pays[a(5)][1]]
    assert "R2" not in rules(E.fetch_eth(a(1), refresh=True), a(1))
    # a source that goes down mid-trace leaves the last good trace in place
    good = len(E.fetch_eth(a(1), refresh=True))
    def flaky(action, addr, offset, sort="asc", via=None):
        if int(addr[-4:], 16) > 2: raise RuntimeError("down")
        return bs(action, addr, offset, sort, via)
    E._bs = flaky; assert len(E.fetch_eth(a(1), refresh=True)) == good; E._bs = bs
    asked.clear(); pays[a(1)] = pays[a(1)] + [(a(200 + i), 5.0) for i in range(3)]; E.fetch_eth(a(1), refresh=True)
    assert len(asked) <= 3 + 4, asked  # not the shape of a peel chain, so nothing extra is fetched
def money_sent_back_is_counted_once():
    c = "0x" + "d4f1" * 10; row = lambda f, t, v, ts: dict(hash=f"{f}{ts}", isError="0", timeStamp=str(ts), value=str(int(v * 1e18)), to=t, **{"from": f})
    own = [row(W, c, 2, T), row(c, W, 50, T + HOUR), row(W, B, 50, T + 2 * HOUR)]
    E._bs = lambda action, addr, offset, sort="asc", via=None: [] if action != "txlist" else own if addr == W else [r for r in own if r["from"] == addr]
    assert "100% of 50.00" in rules(E.fetch_eth(W))["R3"]
def a_failed_batch_is_reused_only_briefly():
    from fastapi.testclient import TestClient
    c = TestClient(A.app); calls = []; ok = dict(verdict="CLEAR"); A.slim = lambda r: r
    def analyze(*a, **k):
        calls.append(1)
        if len(calls) == 1: raise RuntimeError("Sapling endpoint is starting up")
        return ok
    A.E.analyze = analyze
    assert any(i.get("error") for i in c.get("/api/batch").json()["items"])
    assert c.get("/api/batch").json()["reused"] is True and len(calls) == 15  # an outage is not re-run on every visit
    A.BATCH_MEMO["at"] -= 61
    assert c.get("/api/batch").json()["reused"] is False and c.get("/api/batch").json()["reused"] is True
if __name__ == "__main__":
    bad = 0
    for f in (pass_through_counts_only_what_left_within_a_day, pass_through_never_counts_a_coin_twice, the_wallets_own_public_tag_is_looked_up,
              a_sanctioned_btc_sender_is_seen_in_any_input, a_real_eth_peel_chain_is_followed, money_sent_back_is_counted_once, a_failed_batch_is_reused_only_briefly):
        try: f(); print("PASS", f.__name__)
        except Exception as e: bad = 1; print("FAIL", f.__name__, type(e).__name__, str(e)[:300])
    sys.exit(bad)
