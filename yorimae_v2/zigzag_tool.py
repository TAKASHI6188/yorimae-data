# 寄り前マップ 山・谷計算ツール（全銘柄共通）v1 2026-10-22 DAXの部屋で作成（プロジェクト「山谷計算ツール.md」の写し）
# v2運用：python3 -I mt5_to_tv.py <MT5のCSV> tv/ のあと python3 -I zigzag_tool.py tv USTEC
# 本体ルール3の幅（4H 1.5倍／1H 2.5倍／15m 3.0倍）で山・谷を出す。ATRは山（谷）の足の値。形成中の足は使わない
# 終値ブレイク・ダマシ（ルール15）・名前付け（ルール3）は、この出力を見てAIが判定する
import sys, glob, os
import pandas as pd, numpy as np

TF = {"1W": None, "1D": None, "240": 1.5, "60": 2.5, "15": 3.0}
NAME = {"1W": "週足", "1D": "日足", "240": "4H", "60": "1H", "15": "15m"}

def files_for(d, sym, tf):
    pat = os.path.join(d, f"{sym}, {tf}*.csv")
    fs = [f for f in glob.glob(pat)
          if os.path.basename(f)[len(sym) + 2:].split(".")[0].split("_")[0].split(" ")[0] == tf]
    return fs

def load(d, sym, tf):
    fs = files_for(d, sym, tf)
    if not fs:
        return None, []
    dfs = [pd.read_csv(f, usecols=["time", "open", "high", "low", "close"]) for f in fs]
    order = sorted(range(len(fs)), key=lambda k: str(dfs[k]["time"].iloc[-1]))
    fs = [fs[k] for k in order]; dfs = [dfs[k] for k in order]
    df = pd.concat(dfs).drop_duplicates("time", keep="last").sort_values("time").reset_index(drop=True)
    df["t"] = pd.to_datetime(df["time"].astype(str).str.slice(0, 19))
    df = df.sort_values("t").drop_duplicates("t", keep="last").reset_index(drop=True)
    return df, fs

def wilder_atr(df, n=14):
    pc = df.close.shift(1)
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1).values
    a = np.full(len(tr), np.nan)
    if len(tr) >= n:
        a[n - 1] = tr[:n].mean()
        for i in range(n, len(tr)):
            a[i] = (a[i - 1] * (n - 1) + tr[i]) / n
    return a

def zigzag(d, mult):
    """d＝確定足だけ。戻り値：[(種類, 足番号, 価格, 確定した足番号)]"""
    piv, last = [], None
    hi_i = lo_i = 0
    for i in range(1, len(d)):
        c = d.close[i]
        if last != "H" and d.high[i] > d.high[hi_i]:
            hi_i = i
        if last != "L" and d.low[i] < d.low[lo_i]:
            lo_i = i
        if last in (None, "L"):
            w = d.atr[hi_i] * mult
            if not np.isnan(w) and c <= d.high[hi_i] - w and hi_i >= (piv[-1][1] if piv else -1):
                piv.append(("H", hi_i, d.high[hi_i], i)); last = "H"
                seg = d.low[hi_i + 1:i + 1]
                lo_i = int(seg.idxmin()) if len(seg) else hi_i
                continue
        if last in (None, "H"):
            w = d.atr[lo_i] * mult
            if not np.isnan(w) and c >= d.low[lo_i] + w and lo_i >= (piv[-1][1] if piv else -1):
                piv.append(("L", lo_i, d.low[lo_i], i)); last = "L"
                seg = d.high[lo_i + 1:i + 1]
                hi_i = int(seg.idxmax()) if len(seg) else lo_i
                continue
    return piv

INTRA = [False]
def fmt(t):
    return t.strftime("%m/%d %H:%M") if INTRA[0] else t.strftime("%Y-%m-%d")

def main():
    d, sym = sys.argv[1], sys.argv[2]
    nshow = int(sys.argv[3]) if len(sys.argv) > 3 else 16
    for tf, mult in TF.items():
        df, fs = load(d, sym, tf)
        INTRA[0] = tf not in ("1W", "1D")
        print(f"\n===== {NAME[tf]}（{tf}） =====")
        if df is None:
            print("CSVなし"); continue
        df["atr"] = wilder_atr(df)
        print("使ったCSV：" + "／".join(os.path.basename(f) for f in fs))
        print(f"本数 {len(df)}｜最初 {fmt(df.t.iloc[0])}｜最終足 {fmt(df.t.iloc[-1])}（形成中の可能性あり）"
              f" O{df.open.iloc[-1]:.0f} H{df.high.iloc[-1]:.0f} L{df.low.iloc[-1]:.0f} C{df.close.iloc[-1]:.0f}")
        conf = df.iloc[:-1].reset_index(drop=True)
        print(f"ATR14（確定足 {fmt(conf.t.iloc[-1])} まで）＝{conf.atr.iloc[-1]:.0f}"
              + (f"｜幅（×{mult}）＝{conf.atr.iloc[-1] * mult:.0f}" if mult else "")
              + (f"｜ATR10%＝{conf.atr.iloc[-1] * 0.1:.0f}" if tf == "1D" else ""))
        if tf in ("1W", "1D"):
            print("直近8本：")
            print(df.tail(8)[["t", "open", "high", "low", "close"]].to_string(index=False))
            continue
        piv = zigzag(conf, mult)
        if not piv:
            print("山・谷なし（本数不足）"); continue
        print(f"山・谷（新しい{nshow}個）：種類 日時 価格 ← 確定した足（終値）｜その時の幅")
        for k, i, p, ci in piv[-nshow:]:
            print(f"  {'山' if k == 'H' else '谷'} {fmt(conf.t[i])} {p:.0f} ← {fmt(conf.t[ci])}（終値{conf.close[ci]:.0f}）｜幅{conf.atr[i] * mult:.0f}")
        k, i0 = piv[-1][0], piv[-1][1]
        seg = conf.iloc[i0 + 1:]
        if len(seg):
            if k == "H":
                j = seg.low.idxmin(); need = conf.low[j] + conf.atr[j] * mult
                print(f"  今の谷の候補：{fmt(conf.t[j])} {conf.low[j]:.0f}（終値{need:.0f}以上で谷になる）")
            else:
                j = seg.high.idxmax(); need = conf.high[j] - conf.atr[j] * mult
                print(f"  今の山の候補：{fmt(conf.t[j])} {conf.high[j]:.0f}（終値{need:.0f}以下で山になる）")

if __name__ == "__main__":
    main()
