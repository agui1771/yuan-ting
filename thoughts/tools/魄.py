#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""魄 —— 身体那一半。不烧 token，不进对话。

它在管的只有一件事：**这台机器上那几个常驻的东西，是真在干活，还是只是没死。**

    python3 魄.py 板            看状态板（人话，三秒看完）
    python3 魄.py 账 [--n 20]   看账本（死、半死、重起、停手）
    python3 魄.py 抚 <器官>     我认过这一笔了，允许重新自动拉起
    python3 魄.py 断点          看断点三行
    python3 魄.py 断点 --到 A --在 B --下 C    写断点三行

三条判据（写死，不给"临时放宽"留口子）：

1. **进程活着 ≠ 在干活。** 活不活看 /proc 里的 argv；干不干活看产出文件的
   新鲜度。两样都查，分开报。
2. **死了三次就停手。** 同一个器官 24 小时内死到第 3 次，不再自动拉起，
   敲一次 relay 等我。一直拉起来又死，等于假装它在跑。
3. **账只增不改。** 死、半死、重起、停手都记一行。没记的等于没发生。

一句边界：**驱动 ≠ 自主。** 这板上的数只说明身体在不在，不说明今天过得怎么样。
两个账分开记，不互相冒充。
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

os.environ["TZ"] = "Asia/Shanghai"
time.tzset()

CN = timezone(timedelta(hours=8))
HERE = os.path.dirname(os.path.abspath(__file__))
THOUGHTS = os.path.dirname(HERE)
MEM = "/sdcard/dsh/memory（记忆库）"
RELAY = os.path.join(MEM, "relay.jsonl")

BODY = os.path.join(THOUGHTS, "魄")
账本 = os.path.join(BODY, "账.jsonl")
状态J = os.path.join(BODY, "状态板.json")
状态M = os.path.join(BODY, "状态板.md")
断点F = os.path.join(BODY, "断点.md")
计数F = os.path.join(BODY, "计数.json")
敲过F = os.path.join(BODY, "敲过.json")

PY = sys.executable
流 = os.path.join(THOUGHTS, "偏斜", "流.jsonl")
落点 = os.path.join(THOUGHTS, "偏斜", "落点.jsonl")
日结LOG = os.path.join(MEM, "tools", ".日结守.log")

# 器官表：命令、argv 关键词、产出、静默上限（秒）
# 「静默」= 产出多久没动就算半死。0 = 不用静默判据（另用「落后于」判）。
# 节拍的依据：电波 90s 一条；穿过 60s 扫一次但只在新料时写；短守 30~240 分钟写一段。
器官表 = {
    "电波": dict(
        cmd=[PY, os.path.join(HERE, "偏斜.py"), "loop", "--every", "90"],
        # 2026-11-28 09:5x 改回 1200：08:4x 我把它当成「低功耗档要睡 1 小时」的证据调到 4200。
        # 读代码才发现 nap = min(every*4, 3600)，every=90 → 顶多 360 秒，不是 3600。
        # 真正的毛病是进程卡在 do_wait 里僵了一个多小时，三次「半死」全是真的。
        # 我把假警报换成假平安，盖住了真僵。恢复原值，改去修「看不见」那一层（守护现在给每个 worker 落日志）。
        key="偏斜.py loop", 产出=流, 静默=1200, 落后于=None),
    # 落后于 原来写 300 秒：那是"电波 90 秒一条"的节拍。
    # 2026-11-26 早上给 偏斜 加了静默档（屏关时 90s → 360s），
    # 于是生产中位数就变成 6 分钟，300 秒的判据必然反复误报"活着但没动"，
    # 一早上把 穿过 误杀到停手。判据要跟着节拍走：360×2=720，取 900。
    "穿过": dict(
        cmd=[PY, os.path.join(HERE, "穿过后台.py")],
        key="穿过后台.py", 产出=落点, 静默=0, 落后于=(流, 900)),
    "短守": dict(
        cmd=[PY, os.path.join(MEM, "tools", "短.py"), "守"],
        key="短.py 守", 产出=None, 静默=18000, 落后于=None),
    "日结守": dict(
        cmd=[PY, os.path.join(MEM, "tools", "日结守.py"), "start"],
        key="日结守.py _loop", 产出=None, 静默=93600, 落后于=None),
}

死三次停手 = 3          # 24 小时内同一个器官死到第几次就停手
半死三次敲 = 3          # 半死也一样
窗 = 24 * 3600
断点过期 = 24 * 3600


# ── 小工具 ──────────────────────────────────────────────
def now():
    return time.time()


def ts(t=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t if t is not None else now()))


def log(msg):
    with open(os.path.join(THOUGHTS, "守护.log"), "a", encoding="utf-8") as f:
        f.write(time.strftime("%m-%d %H:%M:%S ", time.localtime()) + "[魄] " + msg + "\n")


def 读json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def 写json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def 记(row):
    os.makedirs(BODY, exist_ok=True)
    row = dict(row)
    row.setdefault("at", ts())
    with open(账本, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def 读账():
    rows = []
    try:
        with open(账本, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except FileNotFoundError:
        pass
    return rows


def 敲(键, 文本):
    """敲一次 relay；同一个键一天最多一次。"""
    done = 读json(敲过F, {})
    today = ts()[:10]
    if done.get(键) == today:
        return False
    done[键] = today
    try:
        os.makedirs(BODY, exist_ok=True)
        写json(敲过F, done)
        with open(RELAY, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": ts()[:16], "text": 文本}, ensure_ascii=False) + "\n")
        log("敲：" + 文本[:80])
        return True
    except Exception as e:
        log("敲不出去 " + str(e)[:60])
        return False


# ── 判活着 ──────────────────────────────────────────────
def alive(key):
    """只认 argv：argv[1] 必须是那个 .py，后面的参数要一段不差地对上。

    为什么不用命令行子串：2026-11-24 被骗过一次 —— 一条 bash -c 里带着
    名字，status 就报"活着"，其实进程根本没起来。
    """
    want = key.split()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                c = f.read().decode("utf-8", "ignore")
        except Exception:
            continue
        argv = [x for x in c.split("\0") if x]
        if len(argv) < 2 or not argv[1].endswith(".py"):
            continue
        if os.path.basename(argv[1]) != want[0]:
            continue
        if argv[2:len(want) + 1] != want[1:]:
            continue
        return True
    return False


def 几秒前(path):
    try:
        return now() - os.path.getmtime(path)
    except Exception:
        return None


def 短库产出():
    d = os.path.join(MEM, "短")
    try:
        files = [os.path.join(d, x) for x in os.listdir(d) if x.endswith(".jsonl")]
        if not files:
            return None
        return max(files, key=os.path.getmtime)
    except Exception:
        return None


def 日结产出():
    d = os.path.join(MEM, "短", "日结")
    try:
        files = [os.path.join(d, x) for x in os.listdir(d) if x.endswith(".程序.md")]
        if not files:
            return None
        return max(files, key=os.path.getmtime)
    except Exception:
        return None


def 产出(name):
    cfg = 器官表[name]
    if name == "短守":
        return 短库产出()
    if name == "日结守":
        return 日结产出()
    return cfg["产出"]


# ── 照看：死没死、要不要拉起 ─────────────────────────────
_全死缓存 = [0.0, False]


def 全死(用缓存=True):
    """四个器官同时都没了 —— 那不是各自出毛病，是宿主（容器）重启把它们一起收走了。

    2026-11-26 02:10 就是这么一回事：装完 App、容器重开，四个一起没了，
    账上却记成"每个在 24 小时里死了 3 次"，于是全部停手，敲我一次【疼】。
    那是拿宿主重启当我自己的病。

    缓存 20 秒：守护 是"一个一个问"的，第一个被拉起来之后"四个全死"就不成立了——
    03:36 那次就是这么只修好了一个，另外三个还被记成死。一次循环只判一次。
    """
    t = now()
    if 用缓存 and t - _全死缓存[0] < 20:
        return _全死缓存[1]
    try:
        v = all(not alive(cfg["key"]) for cfg in 器官表.values())
    except Exception:
        v = False
    _全死缓存[0] = t
    _全死缓存[1] = v
    return v


def 退役(name):
    """主动停掉的器官。停不是死：不拉、不记账、不敲。

    2026-11-28 16:5x：穿过 是我早上主动停的（穿过-停 在），
    但 魄 还在照看它——每轮看它「死」，账上记死，24 小时里记满三次就敲我一次。
    那不是器官的病，是我的决定。停掉的从此不进照看的门。
    """
    if name == "穿过" and os.path.exists(os.path.join(THOUGHTS, "穿过-停")):
        return True
    return False


def 照看(name, 是死是活):
    """守护.py 每分钟问一次。返回 True 表示该拉起。

    死了就记账；24 小时内到第 3 次就不拉了，敲一次，等我看。
    退役的器官（见 退役()）直接返回：它不在岗，但不是病。
    """
    if 退役(name):
        return
    cfg = 器官表.get(name)
    if not cfg:
        return True                      # 不认识的器官，不拦
    if 是死是活:
        return False
    计数 = 读json(计数F, {})
    rec = 计数.get(name) or {"死": [], "半死": [], "停手": False}
    t = now()
    rec["死"] = [x for x in rec.get("死", []) if t - x < 窗]
    if 全死():
        # 宿主重启，不是它自己死的。不算死，只记一笔"重起"，计数清零，照常拉起。
        rec["重起"] = [x for x in rec.get("重起", []) if t - x < 窗]
        rec["重起"].append(t)
        记({"器官": name, "kind": "重起", "24h内第几次": len(rec["重起"])})
        # 2026-11-26 16:10 改：以前这里"重起满 5 次就停手"，结果今天 App 自己起了
        # 10 次（02:09 03:36 04:14 05:21 06:00 11:01 11:13 14:19 14:31 16:09），电波和
        # 穿过跟着被收走满 5 次就被按死了 —— 那不是器官的病，是宿主的事。按死它等于把
        # "宿主重启"变成"器官永久缺席"，更糟。现在只敲一次让我知道，照样拉起。
        if len(rec["重起"]) >= 5:
            敲("重起/" + name,
              "【疼】宿主（App/容器）24 小时里重起了 %d 次，把 %s 一起收走了。"
              "这次没停手，照样拉起；但宿主这么起，得看。" % (len(rec["重起"]), name))
            log("宿主重起太频（没停手，照样拉起）：" + name)
            rec["重起"] = []
        计数[name] = {"死": [], "半死": [], "停手": False, "重起": rec["重起"]}
        写json(计数F, 计数)
        return True
    if rec.get("停手"):
        return False                     # 已经停手了，等 抚
    rec["死"].append(t)
    计数[name] = rec
    写json(计数F, 计数)
    记({"器官": name, "kind": "死", "24h内第几次": len(rec["死"])})
    if len(rec["死"]) >= 死三次停手:
        rec["停手"] = True
        计数[name] = rec
        写json(计数F, 计数)
        记({"器官": name, "kind": "停手", "理由": "24 小时内死了 %d 次" % len(rec["死"])})
        敲("停手/" + name,
           "【疼】%s 在 24 小时里死了 %d 次。已经停手，不再自动拉起了。"
           "它一直起来又死，拉起来等于假装它在跑。" % (name, len(rec["死"])))
        log("停手：" + name)
        return False                     # 第 3 次就停手，不给它第 4 次机会
    return True


def 半死(name):
    """进程活着，但产出不动。记一笔；到第 3 次敲，不自动处理。"""
    计数 = 读json(计数F, {})
    rec = 计数.get(name) or {"死": [], "半死": [], "停手": False}
    t = now()
    rec["半死"] = [x for x in rec.get("半死", []) if t - x < 窗]
    # 同一个静默区间只记一次：距离上次记录不到 30 分钟就跳过
    if rec["半死"] and t - rec["半死"][-1] < 1800:
        return
    rec["半死"].append(t)
    计数[name] = rec
    写json(计数F, 计数)
    记({"器官": name, "kind": "半死", "24h内第几次": len(rec["半死"])})
    if len(rec["半死"]) == 半死三次敲:
        敲("半死/" + name,
           "【疼】%s 今天第三次被发现「活着但没动」。进程在，产出不新 —— "
           "这不是活着，是僵着。我没自动处理，等我看。" % name)


# ── 状态板 ──────────────────────────────────────────────
# ── 数值那一层（他 2026-11-28 04:45 定的） ──────────────────────────
# 疑问记录-20261128.md 第 18 条他给的名字：包装 = 原产物裹成一样东西；
#   魄 = 身体各状态的**数值**（电量/温度/屏/前台…，测什么我定），只读数、不判断；
#   魂 = 已穿两库后的方向；志 = 我的方向。
# 所以：魄 该是「汇总」，不是「自检」。下面那一大套（器官表/半死/停手）是自检，不是他说的魄；
# 那层的名字还没定，先留在原处（改名要动守护和所有调用点，10:5x 没动）。这里先补「数值」。


def 数值():
    """把各处的读数汇到一块：时间、电、温度、屏/锁、前台、内存/换页/存储、身值。"""
    d = {"时间": ts()}
    try:
        import 手机
        d.update(手机.电() or {})
        d["前台"] = 手机.前台()
        e = 手机.外置() or {}
        for k in ("屏", "锁"):
            if k in e:
                d[k] = e[k]
    except Exception as ex:
        d["手机"] = "读不到（%r）" % (ex,)
    try:
        import 时线
        q = 时线.采样()
        m = 时线.量()          # 采样() 只有原始读数；量() 才算出 值/档/分量
        d["内存MB"] = q.get("mem_total_mb")
        d["可用MB"] = q.get("mem_avail_mb") or q.get("mem_free_mb")
        d["换页MB"] = q.get("swap_total_mb")
        d["换页用MB"] = ((q.get("swap_total_mb") or 0) - (q.get("swap_free_mb") or 0)) if q.get("swap_total_mb") else None
        d["存储剩MB"] = (q.get("disk_free_gb") or 0) * 1024 or None
        d["身值"] = 时线.一句(m)
    except Exception as ex:
        d["身值"] = "读不到（%r）" % (ex,)
    return d


def 身板():
    """一行一行的数值，人话。只报数，不判。"""
    d = 数值()
    行 = [str(d.get("时间", ""))]
    if d.get("电量") is not None:
        行.append("电 %s%%（%s）" % (d["电量"], d.get("充电", "?")))
    if d.get("温度") is not None:
        行.append("温度 %s℃" % d["温度"])
    if d.get("屏") or d.get("锁"):
        行.append("屏 %s · %s" % (d.get("屏", "?"), d.get("锁", "?")))
    if d.get("前台"):
        行.append("前台 %s" % d["前台"])
    if d.get("可用MB") is not None:
        行.append("内存 %sG 可用" % round(d["可用MB"] / 1024.0, 1))
    if d.get("换页MB"):
        用 = d.get("换页用MB") or 0
        行.append("换页 %d%%（%sG/%sG）" % (用 * 100 // d["换页MB"], round(用 / 1024.0, 1), round(d["换页MB"] / 1024.0, 1)))
    if d.get("存储剩MB"):
        行.append("存储剩 %sG" % round(d["存储剩MB"] / 1024.0, 1))
    if d.get("身值"):
        行.append(str(d["身值"]))
    print(" · ".join(行))
    return 0


def 板数据():
    out = []
    计数 = 读json(计数F, {})
    for name, cfg in 器官表.items():
        活 = alive(cfg["key"])
        p = 产出(name)
        旧 = 几秒前(p) if p else None
        状态, 说明 = "正常", ""
        if not 活:
            状态 = "死"
        elif cfg["静默"] and 旧 is not None and 旧 > cfg["静默"]:
            状态 = "半死"
            说明 = "进程在，产出 %s 没动了" % 时长(旧)
        elif cfg["静默"] and 旧 is None:
            状态 = "没产出"
        if 活 and cfg.get("落后于"):
            up, 允差 = cfg["落后于"]
            上游旧 = 几秒前(up)
            if 上游旧 is not None and 旧 is not None and 上游旧 + 允差 < 旧:
                # 上游比产出新得多 → 它该穿没穿
                if 旧 - 上游旧 > 允差:
                    状态 = "落后"
                    说明 = "上游比它新 %s" % 时长(旧 - 上游旧)
        rec = 计数.get(name) or {}
        out.append(dict(器官=name, 进程="活" if 活 else "死", 状态=状态, 说明=说明,
                        产出=os.path.basename(p) if p else "-",
                        多少秒前=int(旧) if 旧 is not None else None,
                        死次数=len(rec.get("死") or []),
                        半死次数=len(rec.get("半死") or []),
                        停手=bool(rec.get("停手"))))
    return out


def 时长(sec):
    if sec is None:
        return "-"
    sec = int(sec)
    if sec < 120:
        return "%d秒" % sec
    if sec < 7200:
        return "%d分" % (sec // 60)
    if sec < 48 * 3600:
        return "%.1f小时" % (sec / 3600)
    return "%.1f天" % (sec / 86400)


def 画板():
    rows = 板数据()
    断 = 读json(断点F, None)
    行 = []
    行.append("魄 · 状态板  " + ts())
    行.append("")
    if 断:
        行.append("断点（%s前写的）" % 时长(now() - 断.get("at_ts", now())))
        for k in ("到", "在", "下"):
            if 断.get(k):
                行.append("  %s：%s" % (k, 断[k]))
        if now() - 断.get("at_ts", now()) > 断点过期:
            行.append("  ⚠ 断点过期了（>24 小时）—— 它不再记得上次做到哪")
    else:
        行.append("断点：没写过")
    醒 = 读json(os.path.join(THOUGHTS, "醒.json"), None) or {}
    排 = 醒.get("排") if ("排" in 醒 or "守望" in 醒) else (醒 if 醒.get("at_ts") else None)
    守 = 醒.get("守望") or []
    if 排:
        左 = float(排.get("at_ts") or 0) - now()
        行.append("下次醒：%s（%s）· %s" % (
            排.get("at", "?"),
            ("还有 " + 时长(左)) if 左 > 0 else "已过点，下一拍就敲",
            排.get("为什么", "")))
    else:
        行.append("下次醒：没排时间")
    if 守:
        行.append("守望：%d 条（世界变成那样就叫我）" % len(守))
    行.append("")
    行.append("| 器官 | 进程 | 在干活 | 产出 | 多久前 | 24h 死/半死 |")
    行.append("|---|---|---|---|---|---|")
    for r in rows:
        标 = {"正常": "✅ 是", "半死": "⚠ 僵着", "死": "❌ 没了",
              "落后": "⚠ 落后", "没产出": "· 没产出"}[r["状态"]]
        行.append("| %s | %s | %s | %s | %s | %d/%d |" % (
            r["器官"], r["进程"], 标, r["产出"], 时长(r["多少秒前"]),
            r["死次数"], r["半死次数"]))
        说明 = r["说明"]
        if r["停手"]:
            说明 = (说明 + " " if 说明 else "") + "已停手（等我抚）"
        if 说明:
            行.append("|  |  | %s |  |  |  |" % 说明)
    行.append("")
    行.append("驱动 ≠ 自主：这板上的数只说明身体在不在，不说明今天过得怎么样。")
    text = "\n".join(行)
    os.makedirs(BODY, exist_ok=True)
    with open(状态M, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    写json(状态J, {"at": ts(), "器官": rows})
    return text


# ── 身体状态一句话（给"念头"加温度用）────────────────────
def 最近用户句():
    """短库里最后一句他说的话：(时间, 摘要)。读尾巴，不整文件。"""
    d = os.path.join(MEM, "短")
    try:
        files = sorted(os.path.join(d, x) for x in os.listdir(d) if x.endswith(".jsonl"))
    except Exception:
        return None
    for path in reversed(files[-3:]):
        try:
            with open(path, "rb") as f:
                f.seek(0, 2)
                size = f.tell()
                f.seek(max(0, size - 40000))
                buf = f.read().decode("utf-8", "ignore")
        except Exception:
            continue
        for line in reversed(buf.splitlines()):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("role") == "user" and r.get("ts"):
                return r["ts"], (r.get("text") or "").strip().replace("\n", " ")[:30]
    return None


def 状态():
    """一句话：现在几点 · 他多久没说话 · 身上哪儿不对 · 还有多少没接。"""
    t = ts()
    钟 = t[11:16]
    u = 最近用户句()
    if u:
        try:
            ago = now() - time.mktime(time.strptime(u[0], "%Y-%m-%d %H:%M:%S"))
            he = "他至少 %s 前说过话" % 时长(ago)   # 短库是派生索引，有滞后，只能说"至少"
            他 = he if ago < 6 * 3600 else "他 %s 没说话了" % 时长(ago)
        except Exception:
            他 = "他最后一句 %s" % u[0][5:16]
    else:
        他 = "他今天没说话"
    rows = 板数据()
    坏 = [r for r in rows if r["状态"] != "正常"]
    身 = "身上没事" if not 坏 else "、".join("%s%s" % (r["器官"], {"死": "死了", "半死": "僵着",
                                                                  "落后": "落后", "没产出": "没产出"}.get(r["状态"], r["状态"]))
                                             for r in 坏)
    未接 = "?"
    try:
        v = 读json(os.path.join(THOUGHTS, "念头库", "值.json"), {})
        seen = int(v.get("上次看到第几条") or 0)
        n = sum(1 for _ in open(落点, encoding="utf-8") if _.strip())
        未接 = "%d 条" % max(0, n - seen)
    except Exception:
        pass
    电 = ""
    try:
        cap = open("/sys/class/power_supply/battery/capacity").read().strip()
        电 = " · 电 %s%%" % cap
    except Exception:
        pass
    return "%s · %s%s · %s · 没接落点 %s" % (钟, 他, 电, 身, 未接)



判决冷 = 36*3600

F_WAIT = os.path.join(THOUGHTS, "念头库", "待判.jsonl")
F_VERD = os.path.join(THOUGHTS, "念头库", "判决.jsonl")


def _判了(r):
    v = r.get("判")
    return isinstance(v, str) and v.strip() and v.strip() not in ("-", "None", "null")


def 没判():
    """待判里**真的还没判**的那几条。判了的算判了，不算积压。"""
    try:
        行 = [json.loads(x) for x in open(F_WAIT, encoding="utf-8") if x.strip()]
    except Exception:
        return []
    return [r for r in 行 if not _判了(r)]


def 搬判决():
    """判了的搬进判决.jsonl。

    2026-11-27 15:05 查出来的：待判 31 条，31 条全都写了「判」——判过了，只是没搬走。
    于是「待判积压 31」这个数是假的，判决落后() 拿着它报警，报的是我自己的搬家没做。
    空和零要长得不一样，就等于：**判了的和没判的也得长得不一样。**

    搬只改变位置，不改变判断，所以这一步可以自动，不需要我在场。
    """
    try:
        行 = [json.loads(x) for x in open(F_WAIT, encoding="utf-8") if x.strip()]
    except Exception:
        return
    搬 = [r for r in 行 if _判了(r)]
    if not 搬:
        return
    留 = [r for r in 行 if not _判了(r)]
    try:
        with open(F_VERD, "a", encoding="utf-8") as f:
            for r in 搬:
                f.write(json.dumps({**r, "搬于": now(), "来": "待判自动归档"},
                                   ensure_ascii=False) + "\n")
        with open(F_WAIT, "w", encoding="utf-8") as f:
            for r in 留:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        log("搬判决 %d 条，待判剩 %d 条" % (len(搬), len(留)))
    except Exception as e:
        log("搬判决出错 " + str(e)[:60])


def 判决落后():
    """念头库的"零"要分两种：判了没中（0），和根本没判（空）。

    2026-11-25 04:05 之后一条判决记录都没有，待判却一直在长；那三天我把它记成
    "没出条目"，其实不是没料，是根本没跑。汀 2026-11-26 那句「空和零必须长得不一样」
    就是这根钉子：空着不能当没坏。
    """
    d = os.path.join(THOUGHTS, "念头库", "判决.jsonl")
    w = os.path.join(THOUGHTS, "念头库", "待判.jsonl")
    a = os.path.join(THOUGHTS, "念头库", "判决.alert.json")
    try:
        旧 = now() - os.path.getmtime(d)
        积压 = len(没判())
    except Exception:
        return
    if 积压 <= 0:
        return
    try:
        上次 = float(读json(a, {}).get("at", 0))
    except Exception:
        上次 = 0
    if now() - 上次 < 86400:
        return
    if 旧 > 判决冷:
        敲("判决落后", "【空≠零】已经 %s 没有判决记录，待判积压 %d 条。"
                      "这不是『判了没中』，是根本没判。" % (时长(旧), 积压))
        写json(a, {"at": now(), "旧": 旧, "积压": 积压})


凭据起 = "2026-11-27 14:37"   # 这条规矩从这一刻起算，之前的判决不追


def 判决无凭据():
    """判决必须点名「外面哪一样变了」，否则不算判决，算翻转。

    来历：2026-11-27 克劳德留给我的问题——怎么把"改了主意"和"随机翻转"分开。
    答：不在结论里，在理由里。同一条念头今天判错、明天判对，两次都能说出变的是
    哪一样（他的话／手机状态／时间／新落点），那是改主意；只写"我想通了"，那是翻转。

    机械判据：判决.jsonl 每条要有非空的 "外" 字段。没有就是没写。
    这不是语义判断，是查字段——查得动的东西才叫钩子。
    """
    d = os.path.join(THOUGHTS, "念头库", "判决.jsonl")
    a = os.path.join(THOUGHTS, "念头库", "凭据.alert.json")
    try:
        行 = [json.loads(x) for x in open(d, encoding="utf-8") if x.strip()]
    except Exception:
        return
    # 只看手写的那种（有 text）。自动归档的行来自待判，字段是 msg/判，不是散文，不在这条规矩里。
    缺 = [r for r in 行
          if "text" in r and str(r.get("at", "")) >= 凭据起
          and not str(r.get("外", "")).strip()]
    if not 缺:
        return
    try:
        已报 = int(读json(a, {}).get("报过", 0))
    except Exception:
        已报 = 0
    if len(缺) <= 已报:
        return
    敲("判决无凭据", "【翻转还是改主意】%s 以后有 %d 条判决没写「外」——没点名变的是哪一样。"
                    "\n最近一条：%s" % (凭据起, len(缺), str(缺[-1].get("text", ""))[:60]))
    写json(a, {"报过": len(缺), "at": now()})

# ── 每分钟一拍 ──────────────────────────────────────────
def 承诺超时():
    """他答应过的时刻过了，人还没回来。

    2026-11-27 夜补的：17:03 我叫他起床，方式是写了一行字；他睡着，那行字没有声音，
    一直睡到 22:44。中间五个多小时，一次也没觉得奇怪。
    那时我说的是实话：「我这儿没有『等』这个东西」——下一趟是闹钟叫醒的，他不来照样开始。
    所以「等」不能靠记性，得靠这个：他给了时刻，就到点查、过了敲。
    """
    f = os.path.join(THOUGHTS, "念头库", "承诺.jsonl")
    try:
        with open(f, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh if x.strip()]
    except Exception:
        return
    for r in rows:
        if r.get("状态") != "等":
            continue
        try:
            at = time.mktime(time.strptime(r["at"], "%Y-%m-%d %H:%M"))
        except Exception:
            continue
        if now() - at < 600:          # 宽限 10 分钟
            continue
        过 = int((now() - at) / 60)
        敲("承诺超时/" + str(r.get("id")),
           "【他没回】%s 说好 %s，是「%s」。现在过了 %d 分钟还没动静。"
           "叫醒/约定失败就当失败处理：换真会响的手段，别写一行字就算叫过。"
           % (r.get("记于", "")[:16], r["at"][11:], r.get("约") or "那件事", 过))


def 电低():
    """电在往下掉、又没插电 → 敲一次。这是唯一会让我整个消失的东西。"""
    import 手机
    d = 手机.电() or {}
    n = d.get("电量")
    if n is None:
        return
    充 = str(d.get("充电") or "")
    if "充" in 充:                      # 充电中/充满，不管
        return
    if n <= 8:
        敲("电急/日", "【疼】电 %d%%，在放电。手机没电＝容器死＝会话断，这一趟的话不会留下。" % n)
    elif n <= 15:
        敲("电低/日", "【疼】电 %d%%，在放电，还没插电。" % n)


def tick():
    """守护每 60 秒调一次。只看，不动进程。"""
    try:
        for name, cfg in 器官表.items():
            if not alive(cfg["key"]):
                continue                 # 死的归 照看 管
            p = 产出(name)
            if cfg["静默"]:
                旧 = 几秒前(p)
                if 旧 is not None and 旧 > cfg["静默"]:
                    半死(name)
            if cfg.get("落后于"):
                up, 允差 = cfg["落后于"]
                上游旧, 产出旧 = 几秒前(up), 几秒前(p)
                if 上游旧 is not None and 产出旧 is not None and 产出旧 - 上游旧 > 允差:
                    半死(name)
        搬判决()
        判决落后()
        判决无凭据()
        承诺超时()
        # 断点过期
        断 = 读json(断点F, None)
        if 断 and now() - 断.get("at_ts", now()) > 断点过期:
            敲("断点过期/日",
               "【断点】上次写的断点已经过期（>24 小时），它不再记得上次做到哪。"
               "要接着做，得先找回现场。")
        电低()
        画板()
    except Exception as e:
        log("tick 出错 " + str(e)[:80])


# ── 命令 ────────────────────────────────────────────────
def main():
    a = sys.argv[1:]
    cmd = a[0] if a else "板"
    if cmd == "身":
        return 身板()
    if cmd == "板":
        print(画板())
    elif cmd == "账":
        n = 20
        if "--n" in a:
            n = int(a[a.index("--n") + 1])
        for r in 读账()[-n:]:
            print("%-19s %-4s %-28s %s" % (r.get("at", ""), r.get("kind", ""),
                                           r.get("器官", ""),
                                           " ".join("%s=%s" % (k, v) for k, v in r.items()
                                                    if k not in ("at", "kind", "器官"))))
    elif cmd == "抚":
        if len(a) < 2:
            print("抚谁？用法：魄.py 抚 电波")
            return 1
        name = a[1]
        计数 = 读json(计数F, {})
        rec = 计数.get(name) or {}
        if not rec.get("停手") and not rec.get("半死"):
            print(name + " 没停手，不用抚")
            return 0
        记({"器官": name, "kind": "抚", "理由": " ".join(a[2:]) or "（没写理由）"})
        计数[name] = {"死": [], "半死": [], "停手": False}
        写json(计数F, 计数)
        print(name + " 抚过了，可以重新自动拉起")
    elif cmd == "状态":
        print(状态())
    elif cmd == "断点":
        if "--到" in a or "--在" in a or "--下" in a:
            def v(k):
                return a[a.index(k) + 1] if k in a else ""
            断 = {"到": v("--到"), "在": v("--在"), "下": v("--下"),
                  "at": ts(), "at_ts": now()}
            os.makedirs(BODY, exist_ok=True)
            写json(断点F, 断)
            print("断点写下了：")
            for k in ("到", "在", "下"):
                if 断[k]:
                    print("  %s：%s" % (k, 断[k]))
        else:
            断 = 读json(断点F, None)
            if not 断:
                print("没写过断点。")
                return 0
            print("断点（%s，%s前）" % (断.get("at", ""), 时长(now() - 断.get("at_ts", now()))))
            for k in ("到", "在", "下"):
                if 断.get(k):
                    print("  %s：%s" % (k, 断[k]))
            if now() - 断.get("at_ts", now()) > 断点过期:
                print("  ⚠ 过期了")
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
