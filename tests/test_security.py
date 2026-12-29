"""Security checks, offline and without the disk cache. Run: python tests/test_security.py"""
import os, sys, time
os.environ["VERCEL"] = "1"; os.environ.pop("CS_OFFLINE", None)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import engine as E, app as A
W = "0x" + "11" * 20; X = "0x" + "22" * 20; BAD = sorted(E.OFAC_ETH)[0]
E.save_labels = lambda: None; real_label = E.blockscout_label; E.blockscout_label = lambda a: None
def tx(f, t, v, kind="native", asset="ETH", ts=1_700_000_000): return dict(hash="h", frm=f, to=t, value=v, asset=asset, ts=ts, kind=kind, hop=1)
def rules(*txs):
    r, _, st = E.run_rules(E.build_graph(W, list(txs), "eth"), "eth"); return {x["id"] for x in r}, st
def fake_tokens_are_not_coin():
    for sym in ("ETH", "BTC", "native"):
        for order in (1, -1):
            _, st = rules(*[tx(X, W, 5), tx(X, W, 1e6, "token", sym), tx(W, X, 1e6, "token", sym)][::order])
            assert st["tin"] == 5 and st["tout"] == 0, (sym, st)
def spoofed_zero_value_transfer_is_not_sanctions_exposure():
    assert "R1" not in rules(tx(W, BAD, 0, "token", "USDT"))[0]
    assert "R1" in rules(tx(W, BAD, 50, "token", "USDT"))[0] and "R1" in rules(tx(W, BAD, 0))[0]
def contract_names_earn_no_trust():
    E.OFFLINE = False; seen = {}
    def lab(name, tags=()):
        a = f"0x{len(seen) + 1:040x}"; seen[a] = 1
        E.http_json = lambda *_a, **_k: dict(name=name, is_contract=True, metadata=dict(tags=list(tags)))
        return real_label(a)
    assert lab("Coinbase Custody Deposit")["cat"] == "unknown" and lab("SanctionedExploit")["cat"] == "unknown"
    assert lab("SwapRouter")["cat"] == "dex" and "(contract name)" in lab("SwapRouter")["name"]
    assert lab("Proxy", [dict(name="Coinbase 10", tagType="name")])["cat"] == "exchange"
def bad_input_does_not_take_a_source_down():
    calls = []
    class R:
        def __init__(s, c): s.status_code = c
    E.time = type("T", (), dict(time=staticmethod(time.time), sleep=staticmethod(lambda s: None)))
    for code, tries, down in ((400, 1, False), (404, 1, False), (429, 3, True), (500, 3, True)):
        E.DOWN.clear(); calls.clear(); E.requests = type("Q", (), dict(get=staticmethod(lambda *a, **k: calls.append(1) or R(code))))
        try: fetch("https://example.test/x"); assert False
        except RuntimeError: pass
        assert len(calls) == tries and bool(E.DOWN) == down, (code, len(calls), E.DOWN)
def hosted_site_has_no_shared_watchlist():
    from fastapi.testclient import TestClient
    c = TestClient(A.app); A.E.analyze = lambda *a, **k: (_ for _ in ()).throw(AssertionError("analysis ran"))
    for m, p in (("get", ""), ("post", ""), ("delete", "/" + W), ("post", "/check"), ("post", "/simulate/" + W), ("post", "/reset/" + W)):
        assert c.request(m, "/api/watchlist" + p, json=dict(address=W) if (m, p) == ("post", "") else None).status_code == 404, (m, p)
    assert c.get("/").status_code == 200 and c.get("/api/sapling/policy").status_code == 200
fetch = E.http_json
for f in (fake_tokens_are_not_coin, spoofed_zero_value_transfer_is_not_sanctions_exposure, contract_names_earn_no_trust, bad_input_does_not_take_a_source_down, hosted_site_has_no_shared_watchlist):
    f(); print("PASS", f.__name__)
