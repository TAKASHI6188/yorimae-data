# MT5のCSV（W1/D1/H4/H1/M15/M5.csv・time＝UNIX秒UTC）を、山谷計算ツールが読む名前と形に変える
# 使い方：python3 -I mt5_to_tv.py <MT5のCSVフォルダ> <出力フォルダ>
# 出力：「USTEC, 1W.csv」など。time は日本時間（+09:00）。最後の行（形成中の足）はそのまま残す（ツールが外す）
import csv, os, sys, datetime as dt
JST = dt.timezone(dt.timedelta(hours=9))
MAP = {"W1": "1W", "D1": "1D", "H4": "240", "H1": "60", "M15": "15", "M5": "5"}
src, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
for k, v in MAP.items():
    p = os.path.join(src, k + ".csv")
    if not os.path.exists(p):
        print("なし", p); continue
    rows = list(csv.DictReader(open(p, encoding="utf-8-sig")))
    with open(os.path.join(out, f"USTEC, {v}.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["time", "open", "high", "low", "close"])
        for r in rows:
            t = dt.datetime.fromtimestamp(int(r["time"]), JST).strftime("%Y-%m-%dT%H:%M:%S+09:00")
            w.writerow([t, r["open"], r["high"], r["low"], r["close"]])
    print(k, "→", v, len(rows), "本 最終", dt.datetime.fromtimestamp(int(rows[-1]["time"]), JST).strftime("%m/%d %H:%M"))
