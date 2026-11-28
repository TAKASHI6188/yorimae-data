#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""寄り前マップ 候補の画像を作る（v1 2026-11-28）。TradingViewを使わず、MT5のCSVから描く。
使い方: python3 -I yorimae_chart.py 確定.json CSVフォルダ 出力フォルダ
根拠の時間足ごとに1枚（例 AB_4h.webp）。帯・利確・今の価格を描く。"""
import csv, json, os, sys, datetime as dt
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from PIL import Image

TFF = {"daily": ("D1.csv", 90), "4h": ("H4.csv", 120), "1h": ("H1.csv", 150), "15m": ("M15.csv", 160)}
TFN = {"daily": "日足", "4h": "4時間足", "1h": "1時間足", "15m": "15分足"}

def jp_font():
    for f in font_manager.findSystemFonts():
        n = os.path.basename(f).lower()
        if any(k in n for k in ("notosanscjk", "notosansjp", "ipagothic", "ipaexg", "takao", "yugoth", "meiryo", "msgothic")):
            return font_manager.FontProperties(fname=f)
    return None

def load(path, n):
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))[-n:]
    return [(int(r["time"]), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])) for r in rows]

def draw(d, tf, ids, csvdir, out):
    fn, n = TFF[tf]
    bars = load(os.path.join(csvdir, fn), n)
    fp = jp_font()
    fig, ax = plt.subplots(figsize=(9, 5.4), dpi=100)
    fig.patch.set_facecolor("#0f141b"); ax.set_facecolor("#0f141b")
    for i, (t, o, h, l, c) in enumerate(bars):
        col = "#26a69a" if c >= o else "#ef5350"
        ax.plot([i, i], [l, h], color=col, lw=0.8)
        ax.add_patch(plt.Rectangle((i - 0.35, min(o, c)), 0.7, max(abs(c - o), 1e-6), color=col))
    x1 = len(bars) + 12
    lo_all = min(b[3] for b in bars); hi_all = max(b[2] for b in bars)
    def xi(org):  # 起点（日本時間 "YYYY-MM-DD HH:MM"）の足の番号
        try:
            ts = dt.datetime.strptime(org, "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone(dt.timedelta(hours=9))).timestamp()
        except Exception:
            return len(bars) * 0.55
        k = [i for i, b in enumerate(bars) if b[0] <= ts]
        return k[-1] if k else 0
    for c in d["candidates"]:
        if c["id"] not in ids: continue
        x0 = xi(c.get("org", ""))
        sell = c["side"] == "sell"
        col = "#ef5350" if sell else "#26a69a"
        ax.add_patch(plt.Rectangle((x0, c["lo"]), x1 - x0, c["hi"] - c["lo"], color=col, alpha=0.35))
        ax.text(x1, (c["lo"] + c["hi"]) / 2, ("売" if sell else "買") + c["id"], color="white", va="center", fontproperties=fp, fontsize=12)
        names = ["利確①", "利確②"] if len(c["targets"]) == 2 else ["利確"]
        for t, nm in zip(c["targets"], names):
            ax.hlines(t["price"], xi(t.get("org", "")), x1, colors="#f6c344", linestyles="dotted", lw=1)
            ax.text(x1, t["price"], c["id"] + nm, color="#f6c344", va="center", fontproperties=fp, fontsize=9)
        lo_all = min(lo_all, c["lo"], *[t["price"] for t in c["targets"]]); hi_all = max(hi_all, c["hi"], *[t["price"] for t in c["targets"]])
    pad = (hi_all - lo_all) * 0.05
    ax.set_ylim(lo_all - pad, hi_all + pad); ax.set_xlim(-1, x1 + 8)
    ax.tick_params(colors="#9aa5b1", labelsize=8); ax.set_xticks([])
    for s in ax.spines.values(): s.set_color("#2a3441")
    ax.yaxis.tick_right(); ax.grid(color="#1c2430", lw=0.5)
    ax.set_title(f"{d["symbol"]}（{ {"ナスダック":"USTEC","日経":"JP225","ダウ":"US30","DAX":"DE30","ゴールド":"XAUUSD"}.get(d["symbol"],"")}）{TFN[tf]}　{d["date"]}", color="white", fontproperties=fp, fontsize=13, loc="left")
    png = os.path.join(out, f"{''.join(ids)}_{tf}.png")
    fig.tight_layout(); fig.savefig(png, facecolor=fig.get_facecolor()); plt.close(fig)
    im = Image.open(png); im.thumbnail((900, 900)); im.save(png[:-4] + ".webp", "WEBP", quality=85); os.remove(png)
    return png[:-4] + ".webp"

def main():
    d = json.load(open(sys.argv[1], encoding="utf-8")); csvdir, out = sys.argv[2], sys.argv[3]
    os.makedirs(out, exist_ok=True)
    groups = {}
    for c in d["candidates"]: groups.setdefault(c["tf"], []).append(c["id"])
    for tf, ids in groups.items(): print(draw(d, tf, ids, csvdir, out))

if __name__ == "__main__":
    main()
