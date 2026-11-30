#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""寄り前マップ 結果のまとめ（v2 2026-11-28 5銘柄）
MT5（YorimaeTrader）の記録 orders_YYYYMMDD.csv と、その日の計画 plan_YYYYMMDD.txt から、
サイトの成績（challenge/data.json）と司令塔（hq/data.json）を作り直す。標準ライブラリだけ。

使い方:
  python3 -I yorimae_results.py --rec 記録フォルダ --hq hq_data.json --ch challenge_data.json
記録フォルダの中に銘柄キーのフォルダ（nq・nikkei・dow・dax・gold）を作り、それぞれに
orders_*.csv・plans/plan_*.txt・trader_status.txt を入れておく（MT5の yorimae/<キー>/ と同じ形）。
"""
import argparse, csv, glob, json, os, re, datetime as dt

J = dt.timezone(dt.timedelta(hours=9))
# キー：(司令塔の呼び名, 成績ページの呼び名, 開場, 監視開始)
KEYS = {"nikkei": ("日経", "日経", "08:45", "08:20"), "dax": ("DAX", "DAX", "17:00", "16:20"),
        "gold": ("金", "ゴールド", "23:30", "21:00"), "dow": ("ダウ", "ダウ", "23:30", "21:00"),
        "nq": ("ナス", "ナスダック", "23:30", "21:00")}
ORDER = ["日経", "DAX", "金", "ダウ", "ナス"]
START = 1000000
ACC = "C"

def read_plan(path):
    d = {"cands": [], "date": "", "expires": ""}
    for ln in open(path, encoding="utf-8-sig"):
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln: continue
        k, v = ln.split("=", 1)
        if k in ("date", "expires", "cond_from"): d[k] = v
        elif k == "cand":
            p = v.split(",")
            d["cands"].append({"id": p[0], "side": "買い" if p[1] == "buy" else "売り",
                               "lo": p[2], "hi": p[3], "tf": p[6] if len(p) > 6 else ""})
    return d

def read_orders(path):
    # EAはWindowsの文字コード（cp932）で書くことがある
    raw = open(path, "rb").read()
    try: txt = raw.decode("utf-8-sig")
    except UnicodeDecodeError: txt = raw.decode("cp932", errors="replace")
    return list(csv.DictReader(txt.splitlines()))

def hm(s):
    m = re.search(r"(\d{2}):(\d{2})", s.split(" ")[-1] if " " in s else s)
    return f"{m.group(1)}:{m.group(2)}" if m else ""

def why_of(memo, ev):
    if "損切り" in memo: return "損切り"
    if "利確" in memo: return "利確"
    return "決済"

def build_day(key, plan, rows, sk):
    SYM, SYM_CH, OPEN, START_T = KEYS[sk]
    cands, items, trades = [], [], []
    for c in plan["cands"]:
        ev = [r for r in rows if r["id"] == c["id"]]
        reach = next((hm(r["time_jst"]) for r in ev if r["event"] == "REACH"), "")
        entries, cur = [], None
        for r in ev:
            if r["event"] == "FILL":
                cur = {"in": hm(r["time_jst"]), "out": "", "done": False, "why": "", "pnl": {ACC: 0}, "why_acct": {}}
                entries.append(cur)
            elif r["event"] in ("CLOSE",) and cur is not None:
                cur["pnl"][ACC] += int(round(float(r["pnl_yen"] or 0)))
                cur["out"] = hm(r["time_jst"]); cur["why"] = why_of(r["memo"], r["event"])
            elif r["event"] == "TP1" and cur is not None:
                cur["tp1"] = True
        for e in entries:
            e["done"] = e["out"] != ""
            if e.get("tp1"): e["why"] = "利確②" if e["why"] == "利確" else "利確①→建値"
            e.pop("tp1", None)
            e["why_acct"] = {ACC: e["why"]}
        if entries: result, reason = "entry", ""
        else:
            sk = [r["memo"] for r in ev if r["event"] in ("SKIP", "CANCEL")]
            if not reach: result, reason = "miss", ("中止：" + sk[-1] if sk else "未到達")
            else: result, reason = "skip", (sk[-1] if sk else "入る形が出ず")
        name = c["side"] + c["id"]
        cands.append({"kind": "通常", "name": name, "band": f'{c["lo"]}〜{c["hi"]}', "reach": reach,
                      "result": result, "reason": reason, "entries": entries})
        if entries:
            for i, e in enumerate(entries, 1):
                pnl = e["pnl"][ACC]
                items.append({"sym": SYM_CH, "kind": "通常", "label": c["id"], "side": c["side"], "status": "trade", "reason": "",
                              "nth": i, "acct": {ACC: {"result": "win" if pnl > 0 else ("lose" if pnl < 0 else "even"),
                                                     "yen": pnl, "why": e["why"]}}})
                trades.append({"date": dt.datetime.strptime(key, "%Y%m%d").strftime("%Y-%m-%d"), "sym": SYM, "kind": "通常",
                               "name": name, "in": e["in"], "done": e["done"], "pnl": {ACC: pnl}})
        else:
            items.append({"sym": SYM_CH, "kind": "通常", "label": c["id"], "side": c["side"],
                          "status": "miss" if result == "miss" else "skip", "reason": reason, "acct": {}})
    plan_t = hm(plan.get("cond_from", "")) if plan.get("cond_from") else ""
    hq_day = {"date": dt.datetime.strptime(key, "%Y%m%d").strftime("%Y-%m-%d"),
              "syms": {SYM: {"open": OPEN, "exp": hm(plan.get("expires", "")) or "01:00", "start": START_T,
                             "plan": [plan_t] if plan_t else [], "scalp_plan": [], "scalp_note": "", "publish": [], "cands": cands}}}
    ch_day = {"date": hq_day["date"], "market": SYM_CH, "note": "", "items": items}
    return hq_day, ch_day, trades

def market_open():
    """米国株CFDが動いている時間か（日本時間）。土曜7時〜月曜7時は休み"""
    n = dt.datetime.now(J); wd, h = n.weekday(), n.hour
    if wd == 5 and h >= 7: return False
    if wd == 6: return False
    if wd == 0 and h < 7: return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rec", required=True); ap.add_argument("--hq", required=True); ap.add_argument("--ch", required=True)
    a = ap.parse_args()
    now = dt.datetime.now(J).strftime("%Y-%m-%d %H:%M")
    hq_by, ch_by, trades, sts = {}, {}, [], {}
    for sk in KEYS:
        base = os.path.join(a.rec, sk)
        if not os.path.isdir(base): continue
        for p in glob.glob(os.path.join(base, "plans", "plan_*.txt")):
            key = re.search(r"plan_(\d{8})", p).group(1)
            op = os.path.join(base, f"orders_{key}.csv")
            rows = read_orders(op) if os.path.exists(op) else []
            h, c, t = build_day(key, read_plan(p), rows, sk)
            hd = hq_by.setdefault(h["date"], {"date": h["date"], "syms": {}}); hd["syms"].update(h["syms"])
            cd = ch_by.setdefault(c["date"], {"date": c["date"], "market": "", "note": "", "items": []}); cd["items"] += c["items"]
            trades += t
        sp = os.path.join(base, "trader_status.txt")
        if os.path.exists(sp):
            st = {}
            for ln in open(sp, encoding="utf-8-sig"):
                if "=" in ln: k, v = ln.strip().split("=", 1); st[k] = v
            sts[KEYS[sk][0]] = st
    hq_days = [hq_by[k] for k in sorted(hq_by)]; ch_days = [ch_by[k] for k in sorted(ch_by)]
    trades.sort(key=lambda t: (t["date"], t["in"]))
    hq = {"updated": now, "checked": now, "start": START, "order": ORDER, "accounts": {ACC: "デモ口座"},
          "challenge": ACC, "site": {"日経": "nikkei", "DAX": "dax", "金": "gold", "ダウ": "dow", "ナス": "nq"},
          "days": hq_days[-14:], "trades": trades,
          "health": {"built": dt.datetime.now(J).timestamp(), "market": market_open(), "traders": sts}}
    ch = {"start": START, "updated": now, "challenge_account": ACC, "accounts": {ACC: "デモ口座（100万円）"}, "days": ch_days}
    json.dump(hq, open(a.hq, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(ch, open(a.ch, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tot = sum(t["pnl"][ACC] for t in trades)
    print(f"OK 日数{len(ch_days)} 取引{len(trades)} 合計{tot:+,}円")

if __name__ == "__main__":
    main()
