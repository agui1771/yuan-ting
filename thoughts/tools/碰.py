#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""碰 —— 内容自己撞上我的单子，就叫一次。

他 2026-11-26 04:10 提的：「原产物或者念头，如果撞上我没做的事、或者我想做的事，
那也算一次该醒的理由。」这是八条轴里唯一一条**内容本身**过关才叫的。

2026-11-28 改（设计 v2 P3）。改了五处，都是为了「叫得对」而不是「叫得多」：

1. **每次都要留痕（tick）。** 以前「没东西撞上」和「我根本没看」是同一种安静。
   现在每次调用写一行：读了哪几个来源、叫没叫、没叫是因为什么。
2. **多了一个来源（S2）。** 除了手写单子（S1），还能被清算的事件叫起来：
   候选升进库、行动到期。这和「撞词」不是一回事，但它们都是「东西自己走到眼前」。
3. **重复不再用词判，用键判。** 一条单子 14 天里叫到第三次，就不再叫——
   改成写一条行动「撞了三次都没动」，让 清算 逼它有个终局。
   以前实测：4 次叫里有 3 次是同一件事（坡的短篇），第三遍时它没有更该做，只是重复。
4. **预算写在文件里，每次重读。** 一天最多几次、夜里几次、同一条多久内不重复叫。
   改文件就生效，不用重启。
5. **礼物的字数上限。** 叫醒信是**指针**，不是文章：撞点原文最多 200 字 + 一个路径。
   全文留在包装页里，要看再看。

用法：
    python3 碰.py 一瞥             此刻.py 每 30 分钟调这个（平时不用手跑）
    python3 碰.py 试 [--n 150]     拿现有料跑一遍，看会撞上什么（不叫、不写状态）
    python3 碰.py 阅 [--n 50]      看叫过的
    python3 碰.py 判 <id> 值|不值|做了 ["原因"]   给叫过的判一句（做了要给证据）
    python3 碰.py 复 <id>          重算一次那条的判据，看跟当时是不是一样
    python3 碰.py 账               看今天的预算用掉多少

规矩（要改先想清楚）：
  · 白天撞上两个词才算，夜里三个。一个词是巧合，不是撞上。
  · 一条料只叫一次（按 src 去重）。
  · 同一个键叫过以后 dedupe_hours 小时内不再叫。
  · 叫得准不准比叫得多不多重要：每叫一次都要能回头看 —— `碰.py 阅`。
"""
import json, os, random, sys, time

os.environ.setdefault("TZ", "Asia/Shanghai")
try:
    time.tzset()
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
THOUGHTS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import 事件 as E

PTS = os.path.join(THOUGHTS, "偏斜", "落点.jsonl")
IDEAS = os.path.join(THOUGHTS, "念头库", "念头库.jsonl")
候选F = os.environ.get("PENG_CAND") or os.path.join(THOUGHTS, "念头库", "念头候选.jsonl")
行动F = os.environ.get("PENG_ACT") or os.path.join(THOUGHTS, "念头库", "行动.jsonl")
词表F = os.path.join(THOUGHTS, "碰-单子.json")
预算F = os.path.join(THOUGHTS, "碰预算.json")
碰D = os.environ.get("PENG_DIR") or os.path.join(THOUGHTS, "碰")
TICK = os.path.join(碰D, "tick.jsonl")
火F = os.path.join(碰D, "火.jsonl")
封F = os.path.join(碰D, "火-封.jsonl")
判F = os.path.join(碰D, "判.jsonl")
GIFTS = os.environ.get("DSH_WAKE_GIFTS") or "/sdcard/dsh/桥（渊与汀）/gifts"
STATE = os.environ.get("PENG_STATE") or os.path.join(THOUGHTS, "碰.json")
LOGF = os.path.join(THOUGHTS, "碰.log")

默认预算 = {"day_max": 3, "night": [23, 7], "night_max": 0, "alert_night_max": 1,
        "ignore_streak": 3, "ignore_cut": 0.5, "ignore_cut_days": 7,
        "min_day_max": 1, "mute_days": 14, "dedupe_hours": 1,
        "control_share": 0.25, "gift_chars": 600}


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def 记(msg):
    try:
        with open(LOGF, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (now(), msg))
    except Exception:
        pass


def 预算():
    d = dict(默认预算)
    try:
        d.update(json.load(open(预算F, encoding="utf-8")))
    except Exception:
        pass
    return d


def 夜(b=None):
    b = b or 预算()
    h = time.localtime().tm_hour
    起, 止 = b["night"]
    return h >= 起 or h < 止


# ── 单子（S1） ────────────────────────────────────────────────

def 单子():
    try:
        d = json.load(open(词表F, encoding="utf-8"))
        return [x for x in d.get("单子") or [] if x.get("词")]
    except Exception as e:
        记("词表读不出来：%r" % (e,))
        return []


def 欠着的():
    """账里没结的也当单子（词直接用整句，长句自然撞不上）"""
    out = []
    try:
        for line in open(os.path.join(THOUGHTS, "账.jsonl"), encoding="utf-8"):
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("关") or r.get("消"):
                continue
            t = r.get("做什么") or ""
            if t:
                out.append({"名": t[:40], "源": "账", "词": [t]})
    except Exception:
        pass
    return out


def 撞(料文, 单):
    if not 料文 or not 单:
        return []
    out = []
    for x in 单:
        中 = [w for w in x["词"] if w and w in 料文]
        if 中:
            out.append((x, 中))
    out.sort(key=lambda y: -len(y[1]))
    return out


def 够(中, 夜里=None, b=None):
    """撞上一个词是巧合，撞上两个才算撞上（夜里要三个）。"""
    if 夜里 is None:
        夜里 = 夜(b)
    return len(中) >= (3 if 夜里 else 2)


# ── 料 ────────────────────────────────────────────────────────

def _行(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [l for l in f.read().splitlines() if l.strip()]
    except Exception:
        return []


V2撞 = "/sdcard/dsh/v2/撞.jsonl"


def 料(已见=None, n=200):
    """料有三个地方：落点（穿过留的，已停）、念头库、v2 的撞。

    2026-11-28 16:5x 加 v2撞：穿过退役以后，落点不再长，手写单子就饿死了。
    实测：300 条料里只有 1 条撞上单子，而且那一条已经是第三次。
    v2 的撞点里带着整段正文（不只是词），那正是「撞上我在等的事」该看的东西。
    """
    已见 = 已见 or set()
    out = []
    for path, 处 in ((PTS, "落点"), (IDEAS, "念头"), (V2撞, "v2撞")):
        for line in _行(path)[-n:]:
            try:
                r = json.loads(line)
            except Exception:
                continue
            # 2026-11-28 16:5x：v2 撞.jsonl 的主键叫「料」，不叫 id/src。
            # 少了这一句，201 条新料被当空行整行跳过，S1 永远 0（"没有新料"）。
            sid = r.get("src") or r.get("id") or r.get("料") or ""
            if not sid:
                continue
            k = "%s:%s" % (处, sid)
            if k in 已见:
                continue
            w = r.get("words") or r.get("w") or r.get("词") or ""
            if isinstance(w, list):
                w = " ".join(str(x) for x in w)
            文 = str(w)
            for h in r.get("hits") or []:
                if isinstance(h, dict):
                    文 += " " + str(h.get("anchor") or "")
                    文 += " " + str(h.get("text") or "")
            for h in r.get("处") or []:          # v2 的撞点：["词","段名","整段"]
                if isinstance(h, (list, tuple)) and len(h) >= 3:
                    文 += " " + str(h[0]) + " " + str(h[2])
            out.append({"id": k, "ts": r.get("ts") or "", "文": 文, "处": 处, "原": r})
    return out


def 读状态():
    try:
        d = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("见", [])
    d.setdefault("叫", [])
    d.setdefault("上次叫", 0)
    return d


def 写状态(d):
    d["见"] = d.get("见", [])[-4000:]
    try:
        tmp = STATE + ".tmp"
        json.dump(d, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
        os.replace(tmp, STATE)
    except Exception:
        pass


# ── 记账：tick / 火 / 判 ─────────────────────────────────────

def 记tick(读源, 叫了=0, 跳因="", 数字=None):
    E.追加(TICK, {"ts": E.现在(), "sources_read": 读源, "fired": 叫了,
                  "skipped_reason": 跳因, "numbers": 数字 or {}})


def 今叫数():
    n = 0
    今 = time.strftime("%Y-%m-%d")
    try:
        for l in open(火F, encoding="utf-8"):
            if not l.strip():
                continue
            r = json.loads(l)
            if str(r.get("ts") or "").startswith(今) or str(r.get("ts") or "").startswith(今.replace("-", "")[:10]):
                n += 1
    except FileNotFoundError:
        pass
    return n


def 键史(键):
    out = []
    try:
        for l in open(火F, encoding="utf-8"):
            if not l.strip():
                continue
            r = json.loads(l)
            if r.get("key") == 键:
                out.append(r)
    except FileNotFoundError:
        pass
    return out


def 判史():
    out = {}
    try:
        for l in open(判F, encoding="utf-8"):
            if not l.strip():
                continue
            r = json.loads(l)
            out[r.get("id")] = r
    except FileNotFoundError:
        pass
    return out


def 叫号():
    return "f_" + time.strftime("%m%d-%H%M%S")


# ── 叫 ────────────────────────────────────────────────────────

def 送礼(题, 头, 撞文, 指路, b):
    """叫醒信是指针，不是文章：原文截到 200 字，总量截到 gift_chars。"""
    正 = ("%s\n\n%s\n\n> %s\n\n在哪里：%s\n" %
          (题, 头, str(撞文)[:200].replace("\n", " "), 指路))
    正 = 正[:int(b.get("gift_chars") or 600)]
    try:
        os.makedirs(GIFTS, exist_ok=True)
        名 = "唤醒-碰-%s.md" % time.strftime("%m%d-%H%M%S")
        open(os.path.join(GIFTS, 名), "w", encoding="utf-8").write(正)
        return 名
    except Exception as e:
        记("写不出唤醒文件：%r" % (e,))
        return None


def 静默中(状态, 键, b):
    """第三次叫过之后，这个键静默 mute_days 天（设计 v2 R3）。"""
    t = (状态.get("键静默") or {}).get(键)
    if not t:
        return False
    return (time.time() - (E.解析(t) or 0)) < float(b.get("mute_days") or 14) * 86400


def 出叫(件, b, 状态=None):
    """一件要叫的事。这里管 R3：第一次正常，第二次必须提到上一次，第三次不许再叫，
    改成写一条行动让 清算 逼它有个终局。
    件 = {键, 源, 名, 词/说明, 撞文, 指路}
    """
    键 = 件["键"]
    史 = 键史(键)
    n = len(史)
    if n >= 2:
        # 第三次
        E.追加(行动F, {"id": "行_碰三次_" + 键.replace(":", "_")[:40], "ev": "open",
                       "ts": E.现在(), "text": "撞了三次都没动：%s" % 件["名"][:60],
                       "due": E.加时(24 * 3600), "by": "碰三次"})
        if 状态 is not None:
            状态.setdefault("键静默", {})[键] = E.现在()
            写状态(状态)
        记tick(件.get("读源") or {}, 0, "第三次不叫，已写成行动", {"键": 键, "第几次": n + 1})
        记("第三次不叫：%s（写成行动）" % 件["名"][:30])
        return None
    if n == 1:
        上次 = 史[0]
        上判 = 判史().get(上次.get("id")) or {}
        头 = ("**第二次。** 上次叫的是 %s（%s），阅记录：%s"
              % (上次.get("id"), 上次.get("ts"),
                 (上判.get("verdict") or "没有记录，说明当时没动作")))
        题 = "# 又碰上了（第二次）\n"
    else:
        头 = "**不是到点，也不是世界在动——是有东西撞上了我自己的单子。**"
        题 = "# 碰上了\n"
    名 = 送礼(题, 头, 件.get("撞文"), 件.get("指路"),
              b if n == 0 else dict(b, gift_chars=int(b.get("gift_chars") or 600)))
    if not 名:
        return None
    fid = 叫号()
    rec = {"id": fid, "ts": E.现在(), "key": 键, "rule": 件.get("源"),
           "source": 件.get("源"), "numbers": 件.get("数字") or {},
           "words": 件.get("词") or [], "places": 件.get("处") or [],
           "name": 件.get("名"), "gift_path": 名,
           "nth": n + 1, "before": 件.get("在做")}
    E.追加(火F, rec)
    记("叫：%s（%s）%s" % (件.get("名")[:30], 件.get("源"), fid))
    return 名


# ── S2：清算的事件 ───────────────────────────────────────────

def S2事件(状态, b):
    """候选升进库、行动到期 —— 这两类也算「东西自己走到眼前」。"""
    末 = 状态.get("S2末") or ""
    件 = []
    for r in E.读(候选F)[0]:
        if r.get("ev") != "promoted":
            continue
        if str(r.get("ts") or "") <= 末:
            continue
        if 静默中(读状态(), "候选:" + str(r.get("id")), b):
            continue
        件.append({"键": "候选:" + str(r.get("id")), "源": "清算-升",
                   "名": "升进念头库：%s" % (r.get("id")),
                   "撞文": (r.get("want") or "")[:200],
                   "指路": 候选F, "词": [], "处": [],
                   "数字": {"why": r.get("why", "")[:80]}})
    now = time.time()
    for r in E.读(行动F)[0]:
        if r.get("ev") != "open":
            continue
        if str(r.get("ts") or "") <= 末:
            continue
        到 = E.解析(r.get("due"))
        if 到 and 到 - now <= 24 * 3600:
            件.append({"键": "行动:" + str(r.get("id")), "源": "清算-到期",
                       "名": "行动要到期：%s" % (r.get("text") or "")[:40],
                       "撞文": r.get("text") or "", "指路": 行动F,
                       "词": [], "处": [], "数字": {"due": r.get("due")}})
    状态["S2末"] = E.现在()
    return 件


# ── 主循环 ───────────────────────────────────────────────────

def _键(料条, 中, 单0):
    """一条叫的键 = 撞到的那几处（段名 + 前 12 字），没有就退回单名。"""
    原 = 料条.get("原") or {}
    处 = []
    for h in (原.get("处") or []):
        if not (isinstance(h, (list, tuple)) and len(h) >= 3):
            continue
        if h[0] in 中:
            处.append("%s:%s" % (h[1], str(h[2])[:12]))
    if not 处:
        return "单:" + 单0["名"]
    return "处:" + ",".join(sorted(set(处))[:4])


def 已开行动(名):
    """这条单子有没有开着的行动（没关、没消）。有就不再叫。"""
    try:
        for l in open(行动F, encoding="utf-8"):
            if not l.strip():
                continue
            r = json.loads(l)
            if r.get("ev") == "done" or r.get("ev") == "not_doing":
                continue
            文 = str(r.get("text") or r.get("want") or "")
            if 名 and 名 in 文:
                # 最后一条是 open 才算开着；done/not_doing 会覆盖在同一 id 上
                return True
    except FileNotFoundError:
        pass
    return False


def 一瞥():
    """此刻.py 每 30 分钟调这个。每次都要留痕。"""
    b = 预算()
    状态 = 读状态()
    读源 = {}
    今 = 今叫数()
    if 今 >= int(b["day_max"]):
        记tick(读源, 0, "今天已经叫满 day_max=%d" % b["day_max"], {"今": 今})
        return 0
    if 夜(b) and int(b["night_max"]) == 0:
        记tick(读源, 0, "夜里不叫（night_max=0）", {"夜": True})
        return 0
    try:
        签 = [os.path.getsize(PTS), os.path.getsize(IDEAS)]
    except Exception:
        签 = None
    状态["签"] = 签
    静默 = float(b["dedupe_hours"]) * 3600
    if time.time() - float(状态.get("上次叫") or 0) < 静默:
        记tick(读源, 0, "冷却中（%.0f 分钟）" % (静默 / 60))
        写状态(状态)
        return 0

    # S2 先看：清算的事件比撞词更该被看见
    件 = []
    try:
        读源["S2"] = len(E.读(候选F)[0]) + len(E.读(行动F)[0])
        件 = S2事件(状态, b)
    except Exception as e:
        记("S2 出错 %r" % (e,))
        读源["S2"] = 0
    if 件:
        名 = 出叫(件[0], b, 状态)
        写状态(状态)
        记tick(读源, 1 if 名 else 0, "" if 名 else "S2 第三次", {"件": len(件)})
        if 名:
            状态["上次叫"] = time.time()
            状态.setdefault("叫", []).append({"t": now(), "名": 名, "单": 件[0]["名"],
                                              "词": [], "料": 件[0]["键"], "文": ""})
            写状态(状态)
        return 1 if 名 else 0

    # S1：手写单子 × 料
    新料 = 料(已见=set(状态.get("见") or []), n=60)
    读源["S1"] = len(新料)
    if not 新料:
        写状态(状态)
        记tick(读源, 0, "没有新料")
        return 0
    状态["见"] = list(set(状态.get("见") or []) | {x["id"] for x in 新料})
    单 = 单子() + 欠着的()
    想叫 = None
    for 料条 in 新料:
        r = 撞(料条["文"], 单)
        if not r:
            continue
        单0, 中 = r[0]
        # 2026-11-28 17:5x：键改成「撞到的那几处」，不再用单子的名字。
        # 原来按单名做键，坡 一静默就整个单子 14 天不动；设计里键是地点集合，
        # 意思是"这一组地方重复撞上了"才静默，不是"这个念头别想了"。
        键 = _键(料条, 中, 单0)
        if 静默中(状态, 键, b):
            continue
        # 2026-11-28 17:5x：这条单子已经有一条开着的行动，就别再叫了。
        # 键 从单名换成地点集合之后，老的静默（按单名记的）接不过去，
        # 坡 会重新叫一轮——行动还开着就说明"这件事已经记成债了"，再叫是重复催债。
        if 已开行动(单0["名"]):
            continue
        if not 够(中, b=b):
            continue
        想叫 = {"键": 键, "源": "S1-单子", "名": 单0["名"],
                "词": 中, "撞文": 料条["文"], "指路": "%s（%s）" % (料条["id"], 料条["处"]),
                "数字": {"中": len(中), "门": 3 if 夜(b) else 2, "料": 料条["id"]}}
        break
    写状态(状态)
    if not 想叫:
        记tick(读源, 0, "撞上没有过线的")
        return 0
    名 = 出叫(想叫, b, 状态)
    if 名:
        状态["上次叫"] = time.time()
        状态.setdefault("叫", []).append({"t": now(), "名": 名, "单": 想叫["名"],
                                          "词": 想叫["词"], "料": 想叫["数字"]["料"],
                                          "文": 想叫["撞文"][:200]})
        写状态(状态)
    记tick(读源, 1 if 名 else 0, "" if 名 else "S1 第三次")
    return 1 if 名 else 0


def 判(a):
    if len(a) < 2:
        print("用法：碰.py 判 <叫的id> 值|不值|做了 [\"原因\"] [--证据 <路径>] [--之后 <我随后碰的那处>]")
        return 2
    fid, 判词 = a[0], a[1]
    证 = None
    if "--证据" in a:
        i = a.index("--证据")
        if i + 1 < len(a):
            证 = a[i + 1]
    之后 = None
    if "--之后" in a:
        i = a.index("--之后")
        if i + 1 < len(a):
            之后 = a[i + 1]
    if 判词 not in ("值", "不值", "做了"):
        print("只能判 值 / 不值 / 做了")
        return 2
    火 = None
    for l in open(火F, encoding="utf-8") if os.path.exists(火F) else []:
        if not l.strip():
            continue
        r = json.loads(l)
        if r.get("id") == fid:
            火 = r
    if not 火:
        print("没有这条叫过的记录：%s" % fid)
        return 2
    if 判词 == "做了":
        if not 证:
            print("说「做了」要给证据：--证据 <路径>。没有证据的做了，就是我说我做了。")
            return 2
        if not os.path.exists(证):
            print("证据路径不存在"); return 2
        if os.path.getmtime(证) < (E.解析(火.get("ts")) or 0):
            print("证据比叫的时刻还旧，算不得"); return 2
    # 2026-11-28 17:3x 他：「有一些空转确实有用」。汀给的尺子是——
    # 这一圈的结果能不能改变下一圈从哪儿开始。所以叫完之后我碰了什么，
    # 要单独记一笔（之后）。它不是"值不值"（那由我判），是"动没动"。
    E.追加(判F, {"id": fid, "ts": E.现在(), "verdict": 判词,
                 "why": " ".join(x for x in a[2:] if not x.startswith("--")
                                 and x not in (证, 之后))[:200],
                 "evidence": 证, "after": 之后})
    print("记下了：%s → %s" % (fid, 判词))
    return 0


def 复(a):
    """重算一条叫过的：把它当时用的数重新对一遍。
    这是算术复核，不是完整重放（单子表改过就复不出来）—— 这一点得说清楚。
    """
    if not a:
        print("用法：碰.py 复 <叫的id>")
        return 2
    fid = a[0]
    火 = None
    for l in open(火F, encoding="utf-8") if os.path.exists(火F) else []:
        if not l.strip():
            continue
        r = json.loads(l)
        if r.get("id") == fid:
            火 = r
    if not 火:
        print("没有这条：%s" % fid)
        return 2
    n = 火.get("numbers") or {}
    print("这条：%s  %s  第 %d 次" % (fid, 火.get("name", "")[:40], 火.get("nth") or 1))
    if 火.get("source") == "S1-单子":
        中, 门 = n.get("中"), n.get("门")
        print("当时撞上 %s 个词，门是 %s → %s" % (中, 门, "该叫" if (中 or 0) >= (门 or 99) else "不该叫"))
        ok = (中 or 0) >= (门 or 99)
    else:
        print("来源 %s 不是撞词，判据是事件本身：%s" % (火.get("source"), n))
        ok = True
    史 = 键史(火.get("key"))
    print("同一个键叫过 %d 次 → 第 %d 次处理：%s"
          % (len(史), 火.get("nth") or 1,
             "正常叫" if (火.get("nth") or 1) == 1 else ("第二次（要提上一次）" if (火.get("nth") or 1) == 2 else "第三次不该叫")))
    print("\n结论：%s" % ("对得上" if ok else "对不上 —— 判据跟当时记的数不一致"))
    return 0 if ok else 1


def main():
    a = sys.argv[1:]
    if a and a[0] == "试":
        n = 150
        if "--n" in a:
            n = int(a[a.index("--n") + 1])
        b = 预算()
        单 = 单子() + 欠着的()
        print("单子 %d 条（词表 %d + 账 %d），%s，门=%d 词，日上限 %d"
              % (len(单), len(单子()), len(欠着的()), "夜里" if 夜(b) else "白天",
                 3 if 夜(b) else 2, b["day_max"]))
        料们 = 料(n=n)
        print("料 %d 条，跑一遍：\n" % len(料们))
        k = 0
        for 料条 in 料们:
            r = 撞(料条["文"], 单)
            if not r:
                continue
            单0, 中 = r[0]
            if 够(中, b=b):
                print("  %s  ←  %s  词%s" % (单0["名"][:26], 料条["id"], 中))
                k += 1
        print("\n过线 %d 条（真正叫的时候还有冷却和日上限）" % k)
        return 0
    if a and a[0] == "一瞥":
        print("叫了 %d 件" % 一瞥())
        return 0
    if a and a[0] == "阅":
        n = 50
        if "--n" in a:
            n = int(a[a.index("--n") + 1])
        火 = []
        if os.path.exists(火F):
            火 = [json.loads(l) for l in open(火F, encoding="utf-8") if l.strip()]
        if not 火:
            print("还没叫过。")
            return 0
        判们 = 判史()
        for x in 火[-n:]:
            p = 判们.get(x.get("id")) or {}
            print("%s  [%s] %s  （第%d次）%s"
                  % (x.get("ts"), x.get("source"), str(x.get("name"))[:28],
                     x.get("nth") or 1, ("判：" + p.get("verdict")) if p else ""))
        print("\n共叫过 %d 次。" % len(火))
        return 0
    if a and a[0] == "账":
        b = 预算()
        print("今天叫了 %d 次（上限 %d）｜夜里不叫：%s" % (今叫数(), b["day_max"], b["night"]))
        判们 = 判史()
        值 = sum(1 for r in 判们.values() if r.get("verdict") == "值")
        不值 = sum(1 for r in 判们.values() if r.get("verdict") == "不值")
        做了 = sum(1 for r in 判们.values() if r.get("verdict") == "做了")
        print("判过 %d 条：值 %d｜不值 %d｜做了 %d" % (len(判们), 值, 不值, 做了))
        return 0
    if a and a[0] == "判":
        return 判(a[1:])
    if a and a[0] == "复":
        return 复(a[1:])
    print(__doc__)
    return 0


if __name__ == "__main__":
    rc = main()
    E.花费("碰.py", 0)
    sys.exit(rc)
