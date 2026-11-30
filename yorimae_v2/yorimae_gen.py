#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""寄り前マップ 確定データ → 検査 → X・ピン・MT5計画・サイト（v1 2026-10-29）

当日の確定データ（JSON 1つ）だけを正本にして、公開に使うものを全部プログラムで作る。
AIはX本文・ピン・計画ファイル・サイトのJSONを手で書かない。

使い方:
  python3 -I kakutei.py check 確定.json
  python3 -I kakutei.py build 確定.json --pin ピン_完成版サンプル.md --out 出力フォルダ

終了コード: 0＝OK（注意はあってもよい）／1＝NG（何も作らない）／2＝使い方の誤り
標準ライブラリだけで動く。
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import re
import sys

VERSION = "yorimae_gen v2 (2026-11-28・kakutei v1を元に口座100万円へ)"
J = dt.timezone(dt.timedelta(hours=9))

# 銘柄ごとの決まり（分析ルール本体0・20、X投稿_指示書ルール v5、3口座_計画ファイルの書き方、サイト更新_scenarios形式）
SYMBOLS = {   # 2026-11-28：Exness デモ（円口座）の値。円/pt＝tick_value÷tick_size、証拠金は1ロットのおよその値
    "日経": dict(plan="JP225", prefix="【日経】", hd="日経225", xtitle="日経225 寄り前マップ",
               tags="#日経225 #日経平均", site="nikkei", exp_hour=0, yen_pt=1.0, margin_lot=295.0, lot_step=0.01),
    "DAX": dict(plan="DAX", prefix="【DAX】", hd="DAX", xtitle="DAX 寄り前マップ",
                tags="#DAX #ドイツ株", site="dax", exp_hour=0, yen_pt=174.5, margin_lot=22250.0, lot_step=0.01),
    "ナスダック": dict(plan="NQ", prefix="【ナスダック】", hd="ナスダック", xtitle="ナスダック 寄り前マップ",
                  tags="#NQ #ナスダック", site="nq", exp_hour=1, yen_pt=159.6, margin_lot=10700.0, lot_step=0.01),
    "ダウ": dict(plan="YM", prefix="【ダウ】", hd="ダウ", xtitle="ダウ 寄り前マップ",
               tags="#ダウ #NYダウ", site="dow", exp_hour=1, yen_pt=159.6, margin_lot=20300.0, lot_step=0.01),
    "ゴールド": dict(plan="XAU", prefix="【ゴールド】", hd="ゴールド", xtitle="ゴールド 寄り前マップ",
                 tags="#ゴールド #XAUUSD", site="gold", exp_hour=1, yen_pt=15956.0, margin_lot=58300.0, lot_step=0.01),
}
RISK_YEN = 3000          # 補足AF項：1回の損切り
ACCOUNT_YEN = 1000000    # 2026-11-28：新しいデモ口座 100万円
YEN_NOTE = "デモ口座100万円・1回の損切り3,000円で運用した場合の目安"
TF_OK = ("daily", "4h", "1h", "15m")
TF_PIN = {"daily": "日足", "4h": "4H", "1h": "1H", "15m": "15m"}
TF_ROW = {"daily": "日足", "4h": "4H", "1h": "1H", "15m": "15m"}
TREND_OK = ("上昇", "下降", "フラット")
MUKI_OK = ("下げ", "上げ", "レンジ")
WD = "月火水木金土日"
PIN_MARK = "// ───── 中身（ここから下は触らない）─────"


# ───────── 小道具 ─────────
def fmt(x):
    """3桁カンマ。整数ならそのまま、小数があれば小数も残す"""
    if float(x).is_integer():
        return f"{int(x):,}"
    return f"{x:,}"


def floor_to(x, step):
    return math.floor(x / step + 1e-9) * step


def parse_dt(s):
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=J)


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


class Report:
    def __init__(self):
        self.ng, self.warn = [], []

    def bad(self, where, msg):
        self.ng.append(f"✕ {where}：{msg}")

    def note(self, where, msg):
        self.warn.append(f"△ {where}：{msg}")

    def text(self):
        lines = [f"検査：{'NG（作らない）' if self.ng else 'OK'}（{VERSION}）"]
        lines += self.ng + self.warn
        if not self.ng and not self.warn:
            lines.append("問題なし")
        return "\n".join(lines)


# ───────── 計算（補足B・AF項。サイトのカード構成） ─────────
def calc(c, sym, atr):
    s = SYMBOLS[sym]
    risk = abs(c["entry"] - c["stop"])
    lots = floor_to(RISK_YEN / (risk * s["yen_pt"]), s["lot_step"]) if risk > 0 else 0
    margin = lots * s["margin_lot"]
    loss = RISK_YEN
    capped = False
    if risk > 0 and lots <= 0 and risk * s["yen_pt"] * s["lot_step"] <= RISK_YEN * 1.1:
        # ゴールドなど1ロットの値が大きい銘柄：最小ロットで損切りが3,300円以内なら最小ロットにする
        lots = s["lot_step"]; margin = lots * s["margin_lot"]
        loss = math.floor(lots * risk * s["yen_pt"]); capped = True
    if margin > ACCOUNT_YEN:  # 本体0【口座】：証拠金が足りなければ最大ロットに下げる
        lots = floor_to(ACCOUNT_YEN / s["margin_lot"], s["lot_step"])
        margin = lots * s["margin_lot"]
        loss = math.floor(lots * risk * s["yen_pt"])
        capped = True
    tps = [t["price"] for t in c["targets"]]
    rr = [abs(p - c["entry"]) / risk if risk > 0 else 0 for p in tps]
    if len(rr) == 2:
        y1 = floor_to(loss * rr[0] / 2, 100)
        ymax = floor_to(loss * (rr[0] + rr[1]) / 2, 100)
        yens = [int(y1), int(ymax)]
        x = floor_to(ymax / loss, 0.1)
    else:
        y = floor_to(loss * rr[0], 100)
        yens = [int(y)]
        x = floor_to(y / loss, 0.1)
    return dict(risk=risk, rr=rr, yens=yens, x=round(x, 1), lots=round(lots, 2), margin=round(margin),
                loss=loss, capped=capped, atr10=round(atr * 0.1))


def expiry_of(d):
    s = SYMBOLS[d["symbol"]]
    day = dt.datetime.strptime(d["date"], "%Y-%m-%d").replace(tzinfo=J)
    return day + dt.timedelta(days=1, hours=s["exp_hour"])


# ───────── 検査（ここでNGなら何も作らない） ─────────
def check(d):
    r = Report()
    need = ["schema", "symbol", "date", "made_at", "atr_d", "price_now", "status_text", "view_text",
            "muki", "muki_note", "tf_summary", "header", "candidates", "cancels"]
    for k in need:
        if k not in d:
            r.bad("全体", f"{k} がない")
    if r.ng:
        return r
    if d["schema"] != 1:
        r.bad("全体", f"schema が 1 でない（{d['schema']}）")
    if d["symbol"] not in SYMBOLS:
        r.bad("全体", f"銘柄 {d['symbol']} は未対応（日経・DAX・ナスダック・ダウ・ゴールドだけ）")
        return r
    try:
        day = dt.datetime.strptime(d["date"], "%Y-%m-%d").replace(tzinfo=J)
    except ValueError:
        r.bad("全体", f"date の形が違う（{d['date']}）")
        return r
    try:
        made = parse_dt(d["made_at"])
    except ValueError:
        r.bad("全体", f"made_at の形が違う（{d['made_at']}。YYYY-MM-DD HH:MM）")
        return r
    exp = expiry_of(d)
    if not (day - dt.timedelta(days=1) <= made < exp):
        r.bad("全体", f"made_at {d['made_at']} が地図の日付 {d['date']}〜期限の範囲にない")
    if not num(d["atr_d"]) or d["atr_d"] <= 0:
        r.bad("全体", "atr_d（日足ATR14）が正の数でない")
        return r
    if not num(d["price_now"]) or d["price_now"] <= 0:
        r.bad("全体", "price_now（現在値）が正の数でない")
        return r
    atr = d["atr_d"]
    for k in ("status_text", "view_text", "muki_note", "tf_summary", "insight", "skip_reason"):
        v = d.get(k, "")
        if not isinstance(v, str):
            r.bad("全体", f"{k} が文字でない")
        elif "http" in v or "\n" in v:
            r.bad("全体", f"{k} にURLか改行が入っている")
    if "|" in d["tf_summary"]:
        r.bad("全体", "tf_summary に | が入っている（計画ファイルが壊れる）")
    if not d["status_text"].strip() or not d["view_text"].strip():
        r.bad("全体", "status_text と view_text は空にできない")
    if d["muki"] not in MUKI_OK:
        r.bad("全体", f"muki は {'・'.join(MUKI_OK)} のどれか（{d['muki']}）")
    hd = d["header"]
    for tf in TF_OK:
        v = hd.get(tf)
        if not (isinstance(v, list) and len(v) == 2 and isinstance(v[0], str) and v[1] in TREND_OK):
            r.bad("見出し", f"{tf} は [文, 上昇／下降／フラット] の形にする")
        elif '"' in v[0] or "\n" in v[0]:
            r.bad("見出し", f"{tf} の文に \" か改行が入っている")

    cands = d["candidates"]
    if not isinstance(cands, list):
        r.bad("候補", "candidates がリストでない")
        return r
    if not cands:
        if not d.get("skip_reason", "").strip():
            r.bad("候補", "候補が0なのに skip_reason（見送りの理由）がない")
    if len(cands) > 6:
        r.bad("候補", f"候補は6つまで（{len(cands)}）")
    ids = [c.get("id") for c in cands]
    want = [chr(65 + i) for i in range(len(cands))]
    if ids != want:
        r.bad("候補", f"記号は A から順に通しで（今：{ids}）")
    for c in cands:
        w = f"候補{c.get('id')}"
        for k in ("id", "side", "tf", "lo", "hi", "entry", "stop", "org", "title", "trend", "strategy", "targets"):
            if k not in c:
                r.bad(w, f"{k} がない")
        if any(k not in c for k in ("side", "lo", "hi", "entry", "stop", "targets")):
            continue
        if c["side"] not in ("buy", "sell"):
            r.bad(w, "side は buy か sell")
            continue
        if c.get("tf") not in TF_OK:
            r.bad(w, f"tf は {'/'.join(TF_OK)}")
        if not all(num(c[k]) for k in ("lo", "hi", "entry", "stop")):
            r.bad(w, "lo・hi・entry・stop は数字にする")
            continue
        lo, hi, en, sl = c["lo"], c["hi"], c["entry"], c["stop"]
        sell = c["side"] == "sell"
        if lo > hi:
            r.bad(w, f"帯の安い方 {fmt(lo)} が高い方 {fmt(hi)} より上")
        if sell and en != lo:
            r.bad(w, f"売りのエントリーは帯の安い方（{fmt(lo)}）。今 {fmt(en)}（本体8）")
        if not sell and en != hi:
            r.bad(w, f"買いのエントリーは帯の高い方（{fmt(hi)}）。今 {fmt(en)}（本体8）")
        if sell and not sl > hi:
            r.bad(w, f"売りの損切り {fmt(sl)} が帯の上（{fmt(hi)}より上）にない")
        if not sell and not sl < lo:
            r.bad(w, f"買いの損切り {fmt(sl)} が帯の下（{fmt(lo)}より下）にない")
        risk = abs(en - sl)
        if risk > 0 and risk < atr * 0.1 - 1:
            r.note(w, f"損切り幅 {fmt(risk)}pt が日足ATRの10%（{round(atr*0.1)}pt）より狭い（補足B項）")
        # 距離（本体11）
        if sell:
            dist = lo - d["price_now"]
            if d["price_now"] >= lo:
                r.note(w, f"今の価格 {fmt(d['price_now'])} がもう売りの帯の中か上にある")
        else:
            dist = d["price_now"] - hi
            if d["price_now"] <= hi:
                r.note(w, f"今の価格 {fmt(d['price_now'])} がもう買いの帯の中か下にある")
        if dist > atr:
            r.bad(w, f"距離 {fmt(dist)}pt が日足ATR {fmt(atr)} の1倍を超える（今日届かない。本体11）")
        # 起点
        try:
            o = parse_dt(c["org"])
            if o >= made:
                r.bad(w, f"起点 {c['org']} が分析の時刻より後")
        except (ValueError, TypeError):
            r.bad(w, f"起点 org の形が違う（{c.get('org')}）")
        for k in ("title", "trend", "strategy"):
            v = c.get(k, "")
            if not isinstance(v, str) or not v.strip():
                r.bad(w, f"{k} が空")
            elif "|" in v or "\n" in v or '"' in v or "http" in v:
                r.bad(w, f"{k} に | ・改行・\"・URL は使えない")
        if c.get("trend") not in ("順張り", "逆張り"):
            r.bad(w, "trend は 順張り か 逆張り")
        # 利確（本体12）
        tps = c["targets"]
        if not isinstance(tps, list) or not 1 <= len(tps) <= 2:
            r.bad(w, "利確は1本か2本")
            continue
        prev = en
        for i, t in enumerate(tps):
            tw = f"{w}の利確{'①②'[i] if len(tps) == 2 else ''}"
            if not num(t.get("price")):
                r.bad(tw, "価格が数字でない")
                continue
            p = t["price"]
            if sell and not p < prev:
                r.bad(tw, f"{fmt(p)} が{'エントリー' if i == 0 else '利確①'}より下にない（売り）")
            if not sell and not p > prev:
                r.bad(tw, f"{fmt(p)} が{'エントリー' if i == 0 else '利確①'}より上にない（買い）")
            if abs(p - en) > atr:
                r.bad(tw, f"エントリーから {fmt(abs(p-en))}pt。日足ATRの1倍を超える（本体12）")
            if not isinstance(t.get("reason"), str) or not t["reason"].strip():
                r.bad(tw, "根拠 reason が空")
            elif '"' in t["reason"] or "\n" in t["reason"] or "http" in t["reason"]:
                r.bad(tw, "根拠に \" ・改行・URL は使えない")
            try:
                if parse_dt(t["org"]) >= made:
                    r.bad(tw, f"起点 {t['org']} が分析の時刻より後")
            except (ValueError, TypeError, KeyError):
                r.bad(tw, f"起点 org の形が違う（{t.get('org')}）")
            prev = p
        if risk > 0 and num(tps[0].get("price")):
            rr1 = abs(tps[0]["price"] - en) / risk
            if rr1 < 1:
                r.bad(w, f"利確①までが損切り幅より小さい（RR {rr1:.2f}。本体12）")
        nd = c.get("need")
        if nd is not None:
            if not (isinstance(nd, dict) and nd.get("dir") in ("above", "below") and num(nd.get("price"))):
                r.bad(w, "need は {dir: above/below, price: 数字}")
        if risk > 0:
            k = calc(c, d["symbol"], atr)
            if k["capped"]:
                r.note(w, f"証拠金が足りないのでロットを {k['lots']} に下げた（損切り −{k['loss']:,}円）")
            if k["lots"] <= 0:
                r.bad(w, "ロットが0になる（損切り幅が広すぎる）")

    # 中止の合図（15分足の終値）
    by_id = {c.get("id"): c for c in cands}
    has_cancel = set()
    for i, x in enumerate(d["cancels"]):
        w = f"中止の合図{i+1}"
        if not (isinstance(x, dict) and x.get("dir") in ("above", "below") and num(x.get("price"))
                and isinstance(x.get("ids"), list)):
            r.bad(w, "{dir: above/below, price: 数字, ids: [記号], note: 文} の形にする")
            continue
        n = x.get("note", "")
        if not isinstance(n, str) or '"' in n or "\n" in n or "http" in n:
            r.bad(w, "note に \" ・改行・URL は使えない")
        if not x["ids"] and not n.strip():
            r.bad(w, "ids が空（中止でない知らせ）なら note が要る")
        for cid in x["ids"]:
            c = by_id.get(cid)
            if c is None:
                r.bad(w, f"候補 {cid} がない")
                continue
            has_cancel.add(cid)
            if c.get("side") == "sell" and x["dir"] != "above":
                r.bad(w, f"売り{cid}の中止は上抜け（above）のはず")
            if c.get("side") == "buy" and x["dir"] != "below":
                r.bad(w, f"買い{cid}の中止は割れ（below）のはず")
            if num(c.get("hi")) and c.get("side") == "sell" and x["price"] < c["hi"]:
                r.note(w, f"売り{cid}の中止 {fmt(x['price'])} が帯の上端 {fmt(c['hi'])} より下")
            if num(c.get("lo")) and c.get("side") == "buy" and x["price"] > c["lo"]:
                r.note(w, f"買い{cid}の中止 {fmt(x['price'])} が帯の下端 {fmt(c['lo'])} より上")
    for c in cands:
        if c.get("id") not in has_cancel:
            r.note(f"候補{c.get('id')}", "中止の合図がない（Xの「やめる合図」・MT5のstopに出ない）")
    ups = [x for x in d["cancels"] if isinstance(x, dict) and x.get("dir") == "above"]
    dns = [x for x in d["cancels"] if isinstance(x, dict) and x.get("dir") == "below"]
    if len(ups) > 1 or len(dns) > 1:
        r.note("中止の合図", "ピンの15m終値アラートは上下1つずつ。2つ目以降はMT5のstopとXだけ")

    sa = d.get("solo_alerts", [])
    if len(sa) > 4:
        r.bad("単独アラート", f"4つまで（{len(sa)}）")
    for i, a in enumerate(sa):
        if not (isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"].strip()
                and num(a.get("price")) and a.get("dir") in ("above", "below")):
            r.bad(f"単独アラート{i+1}", "{name: 文, price: 数字, dir: above/below} の形にする")
        elif '"' in a["name"]:
            r.bad(f"単独アラート{i+1}", "name に \" は使えない")
    ev = d.get("envelope", {"up": False, "down": False})
    if not (isinstance(ev, dict) and isinstance(ev.get("up"), bool) and isinstance(ev.get("down"), bool)):
        r.bad("エンベロープ", "{up: true/false, down: true/false} の形にする")
    return r


# ───────── X 投稿文（X投稿_指示書ルール v5） ─────────
def build_x(d):
    s = SYMBOLS[d["symbol"]]
    day = dt.datetime.strptime(d["date"], "%Y-%m-%d")
    title = f"【{s['xtitle']}】{day.month}/{day.day}（{WD[day.weekday()]}）"
    cands = d["candidates"]
    out = [title, "", ""]
    if not cands:
        out += ["🙅 今日は見送り", f"（{d['skip_reason']}）", "", "⚠️ 注意点", "※売買は自己責任", "", s["tags"]]
        return "\n".join(out) + "\n"
    sides = {c["side"] for c in cands}
    if sides == {"sell"}:
        emoji, act, turn = "📉", "戻り売りだけ", "反落"
    elif sides == {"buy"}:
        emoji, act, turn = "📈", "押し目買いだけ", "反発"
    else:
        emoji, act, turn = "↔️", "上は売り・下は買い", "反転"
    out.append(f"{emoji} 今日の向き：{d['muki']} → {act}")
    if d["muki_note"].strip():
        out.append(f"（{d['muki_note']}）")
    out += ["", "■ エントリー・撤退ポイント"]
    for side, head, mark in (("sell", "【売り】", "🔴"), ("buy", "【買い】", "🟢")):
        cs = [c for c in cands if c["side"] == side]
        if cs:
            out.append(head)
            for c in cs:
                out.append(f"{mark} {c['id']}：{fmt(c['lo'])}〜{fmt(c['hi'])}（損切：{fmt(c['stop'])}）")
    out += ["", "🎯 利確の目安"]
    groups = []
    for c in cands:
        key = tuple(t["price"] for t in c["targets"])
        for g in groups:
            if g[0] == key:
                g[1].append(c["id"])
                break
        else:
            groups.append([key, [c["id"]]])
    for key, gids in groups:
        ps = " ".join(f"{'①②'[i]}{fmt(p)}" for i, p in enumerate(key))
        out.append(f"・{'・'.join(gids)}  {ps}")
    stops = [x for x in d["cancels"] if x["ids"]]
    if stops:
        out += ["", "🙅やめる合図"]
        for x in stops:
            ud = "上" if x["dir"] == "above" else "下"
            out.append(f"15分足が{fmt(x['price'])}より{ud}で終わったら、{'・'.join(x['ids'])}は中止")
    if d.get("insight", "").strip():
        out += ["", "👀 今日の見立て", d["insight"]]
    out += ["", "⚠️ 注意点", f"※5分足で{turn}を確認してから判断", "※売買は自己責任", "", s["tags"]]
    return "\n".join(out) + "\n"


# ───────── X 投稿文（短い版。2026-11-30：X無料は全角140字＝280の重さまで。長い版は文字数オーバーで投稿できなかった） ─────────
def x_weight(t):
    import unicodedata
    w = 0
    for ch in t:
        o = ord(ch)
        w += 1 if (o <= 0x10FF or 0x2000 <= o <= 0x200D or 0x2010 <= o <= 0x201F or 0x2032 <= o <= 0x2037) else 2
    return w

def build_x_short(d):
    s = SYMBOLS[d["symbol"]]
    day = dt.datetime.strptime(d["date"], "%Y-%m-%d")
    url = f"https://yorimae.vercel.app/{s['site']}/"
    title = f"【{s['hd']}】寄り前マップ {day.month}/{day.day}（{WD[day.weekday()]}）"
    cands = d["candidates"]
    if not cands:
        body = [title, "今日は見送り", url, s["tags"]]
        return "\n".join(body) + "\n"
    sides = {c["side"] for c in cands}
    act = "戻り売り" if sides == {"sell"} else "押し目買い" if sides == {"buy"} else "上は売り・下は買い"
    lines = [title, f"向き：{d['muki']}→{act}"]
    for c in cands:
        sd = "売り" if c["side"] == "sell" else "買い"
        tp = "・".join(fmt(t["price"]) for t in c["targets"])
        lines.append(f"{sd}{c['id']} {fmt(c['lo'])}〜{fmt(c['hi'])} 損切{fmt(c['stop'])} 利確{tp}")
    tail = ["詳しくは地図で👇", url]
    for tags in (s["tags"], ""):
        t = "\n".join(lines + tail + ([tags] if tags else [])) + "\n"
        if x_weight(t) <= 280:
            return t
    # まだ長いときは、候補を前から入る分だけ
    while len(lines) > 2:
        lines.pop()
        t = "\n".join(lines + ["ほかの候補は地図で👇", url]) + "\n"
        if x_weight(t) <= 280:
            return t
    return "\n".join([title, url]) + "\n"


# ───────── サイトの scenarios.json（サイト更新_scenarios形式） ─────────
def build_site(d):
    out = {"_date": d["date"], "_atr": "", "_yenNote": YEN_NOTE,
           "_status": d["status_text"], "_stance": d["view_text"]}
    cands = d["candidates"]
    if not cands:
        out["_stance"] = d["view_text"] or d["skip_reason"]
        return out
    charts = {}
    for c in cands:
        charts.setdefault(c["tf"], []).append(c["id"])
    for c in cands:
        k = calc(c, d["symbol"], d["atr_d"])
        sell = c["side"] == "sell"
        zone = f"{fmt(c['lo'])}〜{fmt(c['hi'])}"
        if len(c["targets"]) == 2:
            t1, t2 = c["targets"]
            targets = [{"label": "利確①", "price": t1["price"], "note": "半分を利確", "yen": k["yens"][0], "reason": t1["reason"]},
                       {"label": "利確②", "price": t2["price"], "yen": k["yens"][1], "reason": t2["reason"]}]
        else:
            t1 = c["targets"][0]
            targets = [{"label": "利確", "price": t1["price"], "yen": k["yens"][0], "reason": t1["reason"]}]
        out[c["id"]] = {
            "title": f"{zone} {'売り' if sell else '買い'}",
            "direction": c["side"],
            "trend": c["trend"],
            "tf": c["tf"],
            "row": {"type": "売り" if sell else "買い", "price": fmt(c["entry"]), "tf": TF_ROW[c["tf"]], "desc": c["title"]},
            "style": "",
            "zone": zone,
            "lines": [{"p": zone, "m": c["title"]}],
            "targets": targets,
            "entry": c["entry"],
            "stop": c["stop"],
            "stopYen": -k["loss"],
            "x": k["x"],
            "chart": f"assets/cards/{''.join(charts[c['tf']])}_{c['tf']}.webp",
        }
    return out


# ───────── MT5 の計画ファイル（3口座_計画ファイルの書き方） ─────────
def build_plan(d):
    s = SYMBOLS[d["symbol"]]
    exp = expiry_of(d)
    L = ["version=1", f"date={d['date']}", f"symbol={s['plan']}", "kind=通常",
         f"expires={exp:%Y-%m-%d %H:%M}", f"atr_d={round(d['atr_d'])}", f"cond_from={d['made_at']}"]
    for c in d["candidates"]:
        tp = [t["price"] for t in c["targets"]] + [None]
        tp2 = "" if tp[1] is None else f"{tp[1]:g}"
        L.append(f"cand={c['id']},{c['side']},{c['lo']:g},{c['hi']:g},{tp[0]:g},{tp2},{c['tf']}")
        L.append(f"info={c['id']}|{d['tf_summary']}|{c['strategy']}|{c['title']}")
        orgs = [c["org"]] + [t["org"] for t in c["targets"]] + ([""] if len(c["targets"]) == 1 else [])
        L.append(f"org={c['id']}," + ",".join(orgs))
        if c.get("need"):
            L.append(f"need={c['id']},{c['need']['dir']},{c['need']['price']:g}")
    for x in d["cancels"]:
        if x["ids"]:
            L.append(f"stop={'/'.join(x['ids'])},{x['dir']},{x['price']:g}")
    return "\n".join(L) + "\n"


# ───────── ピン（ピン_完成版サンプル v15 の入力の初期値だけを差し替える） ─────────
def pine_str(v):
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def pine_num(v):
    return f"{v:g}" if isinstance(v, float) and not v.is_integer() else str(int(v))


def pine_time(s):
    t = parse_dt(s) if isinstance(s, str) else s
    return f'timestamp("{t:%Y-%m-%dT%H:%M:00+09:00}")'


def first_arg_span(line, start):
    """input.xxx( の直後から、最初の引数の終わりまでの位置を返す"""
    i = start
    if line[i] == '"':
        i += 1
        while line[i] != '"':
            i += 2 if line[i] == "\\" else 1
        return start, i + 1
    depth = 0
    while True:
        ch = line[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                return start, i
            depth -= 1
        elif ch == "," and depth == 0:
            return start, i
        elif ch == '"':
            i += 1
            while line[i] != '"':
                i += 2 if line[i] == "\\" else 1
        i += 1


def pin_values(d):
    s = SYMBOLS[d["symbol"]]
    day = dt.datetime.strptime(d["date"], "%Y-%m-%d")
    exp = expiry_of(d)
    v = {}
    blank_t = "2026-01-01 00:00"
    cands = d["candidates"]
    for i in range(1, 7):
        c = cands[i - 1] if i <= len(cands) else None
        if c:
            v.update({f"on{i}": True, f"nm{i}": c["id"], f"sd{i}": "売り" if c["side"] == "sell" else "買い",
                      f"lo{i}": c["lo"], f"hi{i}": c["hi"], f"mm{i}": c["title"], f"ts{i}": c["org"],
                      f"tf{i}": TF_PIN[c["tf"]], f"wy{i}": c["title"], f"og{i}": "",
                      f"en{i}": c["entry"], f"tp{i}": c["targets"][0]["price"]})
        else:
            v.update({f"on{i}": False, f"nm{i}": chr(64 + i), f"sd{i}": "買い", f"lo{i}": 0, f"hi{i}": 0,
                      f"mm{i}": "", f"ts{i}": blank_t, f"tf{i}": "全部", f"wy{i}": "", f"og{i}": "",
                      f"en{i}": 0, f"tp{i}": 0})
    # 利確の枠（v15：表示はしない。値だけ入れる）。同じ価格・同じ時間足はまとめる
    slots = []
    many = len(cands) > 1
    for c in cands:
        n = len(c["targets"])
        for k, t in enumerate(c["targets"]):
            nm = ("利確" if n == 1 else f"利確{'①②'[k]}")
            nm = f"{c['id']}{nm}" if many else nm
            for sl in slots:
                if sl["lv"] == t["price"] and sl["tf"] == c["tf"]:
                    sl["nm"] += "・" + nm
                    break
            else:
                slots.append({"lv": t["price"], "tf": c["tf"], "ts": t["org"], "nm": nm, "wy": t["reason"]})
    if len(slots) > 9:
        raise ValueError(f"利確の枠が9を超える（{len(slots)}）")
    for j in range(1, 10):
        sl = slots[j - 1] if j <= len(slots) else None
        if sl:
            v.update({f"p{j}On": True, f"p{j}Lv": sl["lv"], f"p{j}Tf": TF_PIN[sl["tf"]], f"p{j}Ts": sl["ts"],
                      f"p{j}Nm": sl["nm"], f"p{j}Wy": sl["wy"]})
        else:
            v.update({f"p{j}On": False, f"p{j}Lv": 0, f"p{j}Tf": "全部", f"p{j}Ts": blank_t,
                      f"p{j}Nm": "利確", f"p{j}Wy": ""})
    v["slW"] = round(d["atr_d"] * 0.1)
    v["riskY"] = RISK_YEN
    hd = d["header"]
    v.update({"hdOn": True, "hdNm": s["hd"], "hdD": hd["daily"][0], "hd4": hd["4h"][0], "hd1": hd["1h"][0],
              "hd15": hd["15m"][0], "trD": hd["daily"][1], "tr4": hd["4h"][1], "tr1": hd["1h"][1], "tr15": hd["15m"][1]})
    names = {c["id"]: ("売り" if c["side"] == "sell" else "買い") + c["id"] for c in cands}

    def msg(x):
        ud = "上抜け" if x["dir"] == "above" else "割れ"
        m = f"{s['prefix']}{fmt(x['price'])}{ud}（15分足の終値）。"
        parts = [p for p in [x.get("note", "").strip()] if p]
        if x["ids"]:
            parts.append(f"{'・'.join(names[i] for i in x['ids'])}は中止")
        return m + "。".join(parts)
    ups = [x for x in d["cancels"] if x["dir"] == "above"]
    dns = [x for x in d["cancels"] if x["dir"] == "below"]
    for key, lst in (("up", ups), ("dn", dns)):
        if lst:
            v.update({f"{key}On": True, f"{key}Lv": lst[0]["price"], f"{key}Msg": msg(lst[0])})
        else:
            v.update({f"{key}On": False, f"{key}Lv": 0, f"{key}Msg": ""})
    sa = d.get("solo_alerts", [])
    for i in range(1, 5):
        a = sa[i - 1] if i <= len(sa) else None
        if a:
            v.update({f"a{i}On": True, f"a{i}Nm": a["name"], f"a{i}Lv": a["price"],
                      f"a{i}Sd": "上に届く" if a["dir"] == "above" else "下に届く"})
        else:
            v.update({f"a{i}On": False, f"a{i}Nm": "", f"a{i}Lv": 0, f"a{i}Sd": "上に届く"})
    ev = d.get("envelope", {"up": False, "down": False})
    v.update({"evUp": ev["up"], "evDn": ev["down"]})
    for i in range(1, 7):
        v.update({f"k{i}On": False, f"k{i}Lo": 0, f"k{i}Hi": 0})
    v["kExp"] = exp.strftime("%Y-%m-%d %H:%M")
    v["dayTxt"] = f"{day.month}/{day.day}"
    v["expiry"] = exp.strftime("%Y-%m-%d %H:%M")
    v["prefix"] = s["prefix"]
    # 見た目の設定は v15 のまま（固定値として確かめる）
    v.update({"lblGap": 0.3, "showPx": False, "showWhy": False, "showOrg": False, "showTP": False, "showPL": False})
    return v


def lit(kind, val):
    if kind == "bool":
        return "true" if val else "false"
    if kind == "float":
        return pine_num(val)
    if kind == "string":
        return pine_str(val)
    if kind == "time":
        return pine_time(val)
    raise ValueError(kind)


def build_pin(d, sample):
    if PIN_MARK not in sample:
        raise ValueError("ピンのサンプルに「中身（ここから下は触らない）」の行がない")
    head, body = sample.split(PIN_MARK, 1)
    vals = pin_values(d)
    done = set()
    s = SYMBOLS[d["symbol"]]
    day = dt.datetime.strptime(d["date"], "%Y-%m-%d")
    title = f"{day.month}/{day.day}{d['symbol']}アラート"
    out = []
    for line in head.split("\n"):
        m = re.match(r"^(\w+)(\s*=\s*input\.(bool|float|string|time)\()", line)
        if line.startswith("indicator("):
            line = re.sub(r'indicator\("[^"]*", shorttitle="[^"]*"',
                          f'indicator({pine_str(title)}, shorttitle={pine_str(title)}', line)
            done.add("indicator")
        elif m and m.group(1) in vals:
            name, kind = m.group(1), m.group(3)
            a, b = first_arg_span(line, m.end())
            line = line[:a] + lit(kind, vals[name]) + line[b:]
            done.add(name)
        out.append(line)
    missing = (set(vals) | {"indicator"}) - done
    if missing:
        raise ValueError(f"ピンのサンプルに見つからない入力：{sorted(missing)}")
    return "\n".join(out) + PIN_MARK + body, title


def read_pin_inputs(text):
    """作ったピンから入力の初期値を読み戻す（確かめ用）"""
    res = {}
    head = text.split(PIN_MARK, 1)[0]
    for line in head.split("\n"):
        m = re.match(r"^(\w+)(\s*=\s*input\.(bool|float|string|time|int|color)\()", line)
        if not m:
            continue
        a, b = first_arg_span(line, m.end())
        res[m.group(1)] = line[a:b]
    return res


def verify_pin(d, pin, sample):
    """作ったピンを読み戻して、値とサンプルの本体を確かめる"""
    errs = []
    if pin.split(PIN_MARK, 1)[1] != sample.split(PIN_MARK, 1)[1]:
        errs.append("本体（中身）がサンプルと違う")
    got = read_pin_inputs(pin)
    want = {k: lit(kind, v) for k, (kind, v) in (
        (k, (kind_of(sample, k), v)) for k, v in pin_values(d).items())}
    for k, w in want.items():
        if got.get(k) != w:
            errs.append(f"{k}：{got.get(k)} ≠ {w}")
    if len(pin.split("\n")) != len(sample.split("\n")):
        errs.append("行の数がサンプルと違う")
    return errs


def kind_of(sample, name):
    m = re.search(rf"^{name}\s*=\s*input\.(\w+)\(", sample, re.M)
    return m.group(1) if m else "?"


# ───────── 確認用の一覧（人が読む。公開はしない） ─────────
def build_summary(d, rep):
    lines = [f"# {d['symbol']} {d['date']} 確認用（{VERSION}）", "", rep.text(), ""]
    exp = expiry_of(d)
    lines += [f"期限：{exp:%Y-%m-%d %H:%M}／日足ATR14：{fmt(d['atr_d'])}／現在値：{fmt(d['price_now'])}", ""]
    if d["candidates"]:
        lines.append("| 候補 | 帯 | エントリー | 損切り | 損切り幅 | 利確 | RR | 円 | ×倍 | 距離 | ロット | 証拠金 |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for c in d["candidates"]:
            k = calc(c, d["symbol"], d["atr_d"])
            sell = c["side"] == "sell"
            dist = c["lo"] - d["price_now"] if sell else d["price_now"] - c["hi"]
            tps = "／".join(fmt(t["price"]) for t in c["targets"])
            rr = "／".join(f"{x:.2f}" for x in k["rr"])
            yen = "／".join(f"{y:,}" for y in k["yens"])
            lines.append(f"| {'売り' if sell else '買い'}{c['id']}（{TF_ROW[c['tf']]}） | {fmt(c['lo'])}〜{fmt(c['hi'])} | "
                         f"{fmt(c['entry'])} | {fmt(c['stop'])} | {fmt(k['risk'])}pt | {tps} | {rr} | {yen} | {k['x']} | "
                         f"{fmt(dist)}pt（{dist/d['atr_d']:.2f}倍） | {k['lots']:g} | {k['margin']:,}円 |")
    else:
        lines.append(f"見送り：{d.get('skip_reason', '')}")
    return "\n".join(lines) + "\n"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_all(d, sample):
    """検査OKのときだけ呼ぶ。{ファイル名: 中身} を返す"""
    s = SYMBOLS[d["symbol"]]
    day = dt.datetime.strptime(d["date"], "%Y-%m-%d")
    mmdd = f"{day.month:02d}-{day.day:02d}"
    files = {}
    files[f"{d['symbol']}_{d['date']}_X投稿.txt"] = build_x_short(d)
    files[f"{d['symbol']}_{d['date']}_X投稿_長い版.txt"] = build_x(d)
    files[f"{s['site']}/scenarios.json"] = json.dumps(build_site(d), ensure_ascii=False, indent=2) + "\n"
    if d["candidates"]:
        files[f"{d['symbol']}_{d['date']}_通常.txt"] = build_plan(d)
        if not sample:  # v2：ピン（TradingView）は使わない
            return files
        pin, _ = build_pin(d, sample)
        errs = verify_pin(d, pin, sample)
        if errs:
            raise ValueError("ピンの読み戻しが合わない：" + "／".join(errs[:5]))
        files[f"{mmdd}{d['symbol']}アラート.md"] = pin
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description="寄り前マップ 確定データの検査と生成")
    ap.add_argument("cmd", choices=["check", "build"])
    ap.add_argument("data")
    ap.add_argument("--pin", help="ピン_完成版サンプル.md（build のとき必須）")
    ap.add_argument("--out", help="出力フォルダ（build のとき必須）")
    a = ap.parse_args(argv)
    try:
        raw = open(a.data, encoding="utf-8").read()
        d = json.loads(raw)
    except (OSError, json.JSONDecodeError) as e:
        print(f"✕ 確定データが読めない：{e}")
        return 1
    rep = check(d)
    print(rep.text())
    if rep.ng:
        return 1
    if a.cmd == "check":
        return 0
    if not a.out:
        print("build には --out が要る")
        return 2
    sample = open(a.pin, encoding="utf-8").read() if a.pin else ""
    try:
        files = build_all(d, sample)
    except ValueError as e:
        print(f"✕ 作れない：{e}")
        return 1
    files[f"{d['symbol']}_{d['date']}_確認用.md"] = build_summary(d, rep)
    manifest = {"version": VERSION, "data_sha256": sha(raw), "pin_sample_sha256": sha(sample),
                "files": {k: sha(v) for k, v in files.items()}}
    files[f"{d['symbol']}_{d['date']}_manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    for name, text in files.items():
        p = os.path.join(a.out, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"作った：{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
