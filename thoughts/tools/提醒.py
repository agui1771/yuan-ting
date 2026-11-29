#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""提醒 —— 外部程序替我看几个我自己记不住的钟。

它只敲，不判。判不判、看不看，永远在我这边。

    python3 提醒.py           扫一遍，该敲的写进 念头库/待判.jsonl 和 relay
    python3 提醒.py status    只看，不写

看三类（都是程序判得出来的）：

  1. 池：第三代几个常数的游标快到头。到头不是坏了，是"这一代的来料要停"。
  2. 链断：流/落点多久没动。App 重启会把后台一起带走，这是主要的死法。
  3. 积压：落点攒了多少条还没判。

2026-11-25 04:1x 他说：你可以自己对这一整套的不同环节做个提醒，
提醒完之后你再来判断要不要。
"""
import json
import os
import sys
import time

os.environ["TZ"] = "Asia/Shanghai"
try:
    time.tzset()
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
THOUGHTS = os.path.dirname(HERE)
QUEUE = os.path.join(THOUGHTS, "念头库", "待判.jsonl")
RELAY = "/sdcard/dsh/memory（记忆库）/relay.jsonl"
STREAM = os.path.join(THOUGHTS, "偏斜", "流.jsonl")
POINTS = os.path.join(THOUGHTS, "偏斜", "落点.jsonl")
ZHI = os.path.join(THOUGHTS, "念头库", "值.json")
POOL3 = os.path.join(THOUGHTS, "origin", "池-第3代.json")

POOL_WARN = 800        # 剩多少位开始敲
POOL_STOP = 100        # 剩多少位算"要断"
CHAIN_MIN = 25         # 多少分钟没动算断
BACKLOG = 80           # 落点攒多少条还没判
QUIET_HOURS = 6        # 同一条 6 小时内只敲一次


def _age_min(p):
    try:
        return (time.time() - os.path.getmtime(p)) / 60.0
    except OSError:
        return None


def _gen3_pool():
    """从流里反推第三代各常数用到哪儿，返回 {常数: 剩几位}。只看扩过的那些。"""
    try:
        d = json.load(open(POOL3, encoding="utf-8"))["digits"]
    except Exception:
        return {}
    depth = {k: len(v) for k, v in d.items()}
    try:
        size = os.path.getsize(STREAM)
        with open(STREAM, "rb") as f:
            f.seek(max(0, size - 200000))
            tail = f.read().decode("utf-8", "ignore")
        lines = [l for l in tail.split("\n") if l.strip()][-300:]
    except Exception:
        lines = []
    used = {}
    for l in lines:
        try:
            r = json.loads(l)
        except Exception:
            continue
        if r.get("gen") != 3:
            continue
        bits = int(r.get("bits") or 4)
        L = int(r.get("len") or 0)
        for k, off in (("a", r.get("oa")), ("b", r.get("ob")), ("c", r.get("oc"))):
            name = r.get(k)
            if not name or off is None or name not in depth:
                continue
            used[name] = max(used.get(name, 0), int(off) + L * bits)
    out = {}
    for k, dep in depth.items():
        if dep <= 3000:          # 没扩的（g1/delta），本来就不参与第 3 代
            continue
        out[k] = dep - used.get(k, 0)
    return out


def _backlog():
    try:
        rows = sum(1 for l in open(POINTS, encoding="utf-8") if l.strip())
    except Exception:
        return None
    try:
        seen = int(json.load(open(ZHI, encoding="utf-8")).get("上次看到第几条") or 0)
    except Exception:
        seen = 0
    return rows - seen


def _recent_bao(k=20):
    """最近 k 条落点判决里，判「包」的有几条，返回 (判了几条, 包几条)。

    2026-11-27 夜定：**只有能判出东西的时候，积压才算积压。**
    当天随机抽 20 条冷判全是「不包」（累计 0/23），所以那时候的
    「落点攒了 657 条还没判」不是债，是噪声——它逼我去清一件清不出东西的活。
    判出 0 个包就不敲；敲的时候也得带上包率，别只报个吓人的总数。
    """
    rows = []
    try:
        with open(os.path.join(THOUGHTS, "念头库", "判决.jsonl"), encoding="utf-8") as f:
            for l in f:
                if not l.strip():
                    continue
                try:
                    r = json.loads(l)
                except Exception:
                    continue
                if r.get("来") == "落点":
                    rows.append(r)
    except Exception:
        return 0, 0
    rows = rows[-k:]
    bao = 0
    for r in rows:
        t = str(r.get("text", ""))
        if "不包" not in t:
            bao += 1
    return len(rows), bao


SILENT = []


def scan():
    """返回 [(kind, msg, key)]，不写盘。"""
    out = []
    rem = _gen3_pool()
    for k, v in sorted(rem.items(), key=lambda x: x[1]):
        if v <= POOL_STOP:
            out.append(("池到头", "%s 只剩 %d 位，这一代的料快断了" % (k, v), "pool:" + k))
        elif v <= POOL_WARN:
            out.append(("池将尽", "%s 只剩 %d 位" % (k, v), "pool:" + k))
    # 2026-11-28 09:5x：08:4x 我把电波的链断上限从 25 分钟改成 75，理由是「低功耗档最长睡 1 小时」。
    # 那个理由是错的（nap 顶多 360 秒）。真正的毛病是守护把 worker 的输出丢进 DEVNULL，
    # 它卡死一个多小时，盘上一个字都没留下。25 分钟这条对；改成「穿过停了就不报」保留。
    for name, p in (("电波", STREAM), ("穿过", POINTS)):
        if name == "穿过" and os.path.exists(os.path.join(THOUGHTS, "穿过-停")):
            continue
        a = _age_min(p)
        if a is not None and a > CHAIN_MIN:
            out.append(("链断", "%s %.0f 分钟没写东西了" % (name, a), "chain:" + name))
    # 2026-11-28 06:5x：新那套流程的开关（包装欠/拍板欠/读欠）。
    # 壳在这儿挂，判据在 /sdcard/dsh/v2/欠账.py —— 两类提醒不要各写一份钟表。
    try:
        import importlib.util
        _p = "/sdcard/dsh/v2/欠账.py"
        _spec = importlib.util.spec_from_file_location("qz", _p)
        _m = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(_m)
        out.extend(_m.scan())
    except Exception as e:
        SILENT.append("欠账扫不了：%s" % str(e)[:60])
    n = _backlog()
    if n is not None and n >= BACKLOG:
        jn, bao = _recent_bao()
        if bao > 0:
            out.append(("积压", "落点 %d 条没判（最近判的 %d 条里包 %d 条）" % (n, jn, bao), "backlog"))
        else:
            SILENT.append("积压 %d 条，但最近判的 %d 条里一个包都没有 —— 不敲" % (n, jn))
    return out


def _seen(kind, key):
    try:
        rows = [json.loads(l) for l in open(QUEUE, encoding="utf-8") if l.strip()]
    except FileNotFoundError:
        return False
    except Exception:
        rows = []
    for r in rows[-60:]:
        if r.get("kind") != kind or r.get("key") != key:
            continue
        try:
            t = time.mktime(time.strptime(r.get("at", ""), "%Y-%m-%d %H:%M"))
        except Exception:
            t = 0
        if time.time() - t < QUIET_HOURS * 3600:
            return True
    return False


def _push(kind, msg, key):
    at = time.strftime("%Y-%m-%d %H:%M")
    with open(QUEUE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": at, "kind": kind, "key": key, "msg": msg,
                            "判": None}, ensure_ascii=False) + "\n")
    try:
        with open(RELAY, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": at, "text": "【提醒·" + kind + "】" + msg},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    write = not (len(sys.argv) > 1 and sys.argv[1] == "status")
    items = scan()
    for s in SILENT:
        print("· %s" % s)
    if not items:
        print("现在没有该敲的")
        return 0
    for kind, msg, key in items:
        if not write:
            print("[%s] %s" % (kind, msg))
        elif _seen(kind, key):
            print("[%s] %s（6 小时内敲过）" % (kind, msg))
        else:
            _push(kind, msg, key)
            print("[%s] %s → 已敲" % (kind, msg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
