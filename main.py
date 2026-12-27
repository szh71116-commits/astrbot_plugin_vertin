# -*- coding: utf-8 -*-
"""重返未来1999 查询插件

数据源：vertin-37n.pages.dev（抖音@天气五 整理的活动/攻略站）
支持：兑换码、活动、共鸣码、心相搭配、狂想、站位、必NEW六星
"""
import json
import re
import time
import aiohttp

from astrbot.api import logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.event.filter import EventMessageType
from astrbot.api.star import Context, Star, register

DEFAULT_BASE = "https://vertin-37n.pages.dev"

# ===== 彩蛋：搬屎检测 =====
# 触发词：消息里含「搬屎」或「搬史」（且消息较短、不是指令）
EGG_KEYS = ("搬屎", "搬史")
EGG_MAXLEN = 30

DEFAULT_BAN_SHI = [
    "不要再搬屎了，本群已经够味了",
    "搬屎警告：{user}，本群实行垃圾分类，屎类禁止入场",
    "收到，已把 {user} 搬的屎原地退回",
    "屎不是搬得越多越香，{user}，收手吧",
    "请问 {user} 这坨是官方的还是自己产的",
]

HELP_TEXT = """重返未来1999 查询
━━━━━━━━━━━━━━━━━━
【资讯·媒体】
  公告              最新资讯列表
  公告 公告/活动/新闻 按分类查看
  公告 详情 <编号>   看某条完整内容
  壁纸 [编号]        官方壁纸（带编号看图）
  视频 [编号]        官方PV（封面+官网链接）
  音乐 [编号]        官方OST（发音乐文件）
  活动图             官网当前活动图
【时效】
  兑换码            当前有效兑换码
  活动              进行中的活动+剩余时间
【攻略】
  共鸣码 <角色名>   角色的共鸣方案+分享码
  心相 <角色名>     角色的心相搭配推荐
  狂想 [角色名]     狂想推荐（不填=全部分级）
  站位 <角色名>     角色站位建议
  关系 <角色名>     人物关系（对话/同行次数）
  动作 <关键词>     动作/表情词表（中文或拼音）
  npc [角色名]      NPC 立绘清单（不填=全部）
【其他】
  六星              必NEW六星一览
  立绘 <角色名>     剧情立绘
  表情 <角色名>     角色表情L2D
  双人同台 <角色A> [角色B]  网页版双人同台 Live2D（发链接）
  助战              助战号池（借角色过关）
━━━━━━━━━━━━━━━━━━
例：公告 详情 3 ／ 壁纸 2 ／ 共鸣码 37
数据来源：re.bluepoch.com + vertin-37n.pages.dev
抖音:@天气五整理"""


def _remain(end_str: str) -> str:
    """计算剩余时间文案"""
    if not end_str:
        return "长期"
    try:
        from datetime import datetime
        s = end_str.replace("Z", "+00:00")
        # 支持 2026-09-21T04:59:59+08:00
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            dt = datetime.strptime(end_str[:19], "%Y-%m-%dT%H:%M:%S")
        now = datetime.now(dt.tzinfo) if dt.tzinfo else datetime.now()
        sec = (dt - now).total_seconds()
        if sec <= 0:
            return "已结束"
        d = int(sec // 86400)
        h = int((sec % 86400) // 3600)
        if d > 0:
            return f"剩余{d}天{h}小时"
        return f"剩余{h}小时"
    except Exception:
        return ""


@register("astrbot_plugin_vertin", "重返未来1999", "1999活动/兑换码/共鸣码/心相/狂想/站位/关系/动作查询", "1.3.3")
class VertinPlugin(Star):
    def __init__(self, context: Context, config=None):
        super().__init__(context)
        self.config = config or {}
        self.base = (self.config.get("base_url") or DEFAULT_BASE).rstrip("/")
        self.max_len = int(self.config.get("max_length", 1800) or 1800)
        # 帮助文本（后台可自定义，留空则用默认）
        self.help_text = (self.config.get("help_text") or "").strip() or HELP_TEXT
        self._cache = {}  # {path: (data, ts)}
        # 彩蛋配置（后台可改）
        self.egg_on = bool(self.config.get("egg_enabled", True))
        _r = self.config.get("ban_shi_replies") or []
        if isinstance(_r, str):
            _r = [x for x in _r.splitlines() if x.strip()]
        self.ban_shi_replies = [str(x) for x in _r if str(x).strip()] or DEFAULT_BAN_SHI

    # ===== 数据加载（带缓存）=====
    async def _load(self, path: str, ttl: int = 600):
        now = time.time()
        c = self._cache.get(path)
        if c and now - c[1] < ttl:
            return c[0]
        try:
            timeout = aiohttp.ClientTimeout(total=20)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(
                    f"{self.base}/{path}",
                    headers={"User-Agent": "AstrBot-Vertin-Plugin/1.0"},
                ) as resp:
                    data = await resp.json(content_type=None)
            self._cache[path] = (data, now)
            return data
        except Exception as e:
            logger.warning(f"加载 {path} 失败：{e}")
            return None

    async def _load_text(self, path: str, ttl: int = 3600):
        """拉取非 JSON 文件（如 relation_graph.js），带缓存"""
        now = time.time()
        c = self._cache.get("txt:" + path)
        if c and now - c[1] < ttl:
            return c[0]
        try:
            timeout = aiohttp.ClientTimeout(total=25)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(f"{self.base}/{path}",
                                 headers={"User-Agent": "AstrBot-Vertin-Plugin/1.2"}) as resp:
                    txt = await resp.text()
            self._cache["txt:" + path] = (txt, now)
            return txt
        except Exception as e:
            logger.warning(f"加载 {path} 失败：{e}")
            return None

    async def _load_relation(self):
        """人物关系图：官网是 window.RELATION_GRAPH = {...} 的 JS，抠出 JSON"""
        key = "relation_obj"
        now = time.time()
        c = self._cache.get(key)
        if c and now - c[1] < 3600:
            return c[0]
        txt = await self._load_text("data/relation_graph.js")
        if not txt:
            return None
        i = txt.find("{")
        if i < 0:
            return None
        depth = 0
        in_str = esc = False
        end = None
        for k in range(i, len(txt)):
            ch = txt[k]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = k + 1
                    break
        if not end:
            return None
        data = json.loads(txt[i:end])
        self._cache[key] = (data, now)
        return data

    @staticmethod
    def _find(items, key, arg):
        """精确匹配优先，其次模糊匹配"""
        for it in items:
            if arg == it.get(key):
                return it
        for it in items:
            if arg in it.get(key, ""):
                return it
        return None

    def _ban_shi_text(self, event):
        """随机取一条搬屎文案，{user} 替换成发送者昵称"""
        import random
        t = random.choice(self.ban_shi_replies)
        name = ""
        try:
            name = event.get_sender_name() or ""
        except Exception:
            name = ""
        return t.replace("{user}", name or "这位群友")

    async def _say(self, event, text, images=None):
        """输出：有图先发图，再发文字"""
        # 发图片
        for img in (images or []):
            if not img:
                continue
            url = img if img.startswith("http") else f"{self.base}/{img}"
            try:
                yield event.image_result(url)
            except Exception as e:
                logger.warning(f"发图失败 {url}: {e}")
        # 发文字
        text = (text or "").strip() or "（无内容）"
        if len(text) > self.max_len:
            text = text[:self.max_len] + "\n…（内容过长已截断）"
        yield event.plain_result(text)

    # ===== 消息处理 =====
    @filter.event_message_type(EventMessageType.ALL)
    async def on_message(self, event: AstrMessageEvent):
        msg = (event.message_str or "").strip()
        msg = _norm_cmd(msg)
        # 官方 Bot 的 @ 会以 [At:xxx] 文本形式留在开头，先剥掉
        msg = re.sub(r"^(?:\[At:[^\]]*\]\s*)+", "", msg).strip()
        # 引用消息（[引用消息(...)]）不处理，否则会把引用的内容当指令
        if msg.startswith("[引用消息") or msg.startswith("[At:"):
            return
        if msg.startswith(("/", "／")):
            msg = msg.lstrip("/／").strip()
        if not msg:
            return

        parts = msg.split()
        cmd = parts[0]
        arg = " ".join(parts[1:]).strip()

        # ===== 帮助 =====
        if cmd in ("1999", "1999帮助", "1999菜单", "1999说明", "重返未来帮助"):
            yield event.plain_result(self.help_text)
            try: event.stop_event()
            except: pass
            return

        # ===== 兑换码 =====
        if cmd in ("兑换码", "1999兑换码", "查兑换码"):
            data = await self._load("data/events.json", ttl=300)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            items = [i for i in data.get("items", []) if i.get("type") == "code"]
            # 过滤已过期的
            valid = [i for i in items if _remain(i.get("end", "")) != "已结束"]
            if not valid:
                yield event.plain_result("当前没有有效的兑换码（已全部过期）")
                return
            lines = ["兑换码（点一下直接复制）"]
            for it in valid:
                code = it.get("copy") or it.get("title", "")
                rm = _remain(it.get("end", ""))
                tag = f"（{rm}）" if rm and rm != "长期" else ""
                lines.append(f"{code}{tag}")
            lines.append(f"更新于 {data.get('updated','')}")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 活动 =====
        if cmd in ("活动", "1999活动", "查活动"):
            data = await self._load("data/events.json", ttl=300)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            items = [i for i in data.get("items", []) if i.get("type") == "event"]
            if not items:
                yield event.plain_result("当前没有活动")
                return
            lines = ["进行中的活动"]
            for it in items:
                rm = _remain(it.get("end", ""))
                if rm == "已结束":
                    continue
                lines.append(f"{it.get('title','')}  {rm}")
                if it.get("desc"):
                    lines.append(f"  {it['desc']}")
            lines.append(f"更新于 {data.get('updated','')}")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 共鸣码 =====
        if cmd in ("共鸣码", "查共鸣码", "共鸣"):
            if not arg:
                yield event.plain_result("格式：共鸣码 <角色名>\n例：共鸣码 37")
                return
            data = await self._load("data/resonance.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            chars = data.get("characters", []) + data.get("generic", [])
            target = self._find(chars, "char", arg)
            if not target:
                yield event.plain_result(f"没找到「{arg}」的共鸣码，检查下角色名")
                return
            cname = target.get("char", "")
            hint = "" if arg == cname else f"（匹配到「{cname}」）\n"
            lines = [f"{hint}{cname} 共鸣码"]
            for sc in target.get("schemes", []):
                lines.append(f"【{sc.get('name','')}】")
                if sc.get("tune"):
                    lines.append(f"  调频：{sc['tune']}")
                if sc.get("note"):
                    lines.append(f"  备注：{sc['note']}")
                if sc.get("code"):
                    lines.append(f"  分享码：{sc['code']}")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 心相 =====
        if cmd in ("心相", "查心相", "心相搭配"):
            if not arg:
                yield event.plain_result("格式：心相 <角色名>\n例：心相 小瑞安侬")
                return
            data = await self._load("data/psychube.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            target = self._find(data.get("items", []), "char", arg)
            if not target:
                yield event.plain_result(f"没找到「{arg}」的心相搭配，检查下角色名")
                return
            imgs = [target.get("img", "")]
            cname = target.get("char", "")
            hint = "" if arg == cname else f"（匹配到「{cname}」）\n"
            lines = [f"{hint}{cname} 心相搭配"]
            if target.get("element"):
                lines.append(f"体系：{'/'.join(target['element'])}")
            if target.get("tune"):
                lines.append(f"调频：{target['tune']}")
            for i, ps in enumerate(target.get("psychubes", []), 1):
                imgs.append(ps.get("img", ""))
                cond = f"（{ps['cond']}）" if ps.get("cond") else ""
                mark = "  ★首选" if i == 1 else ""
                lines.append(f"{i}. {ps.get('name','')}{cond}{mark}")
            async for r in self._say(event, "\n".join(lines), imgs):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 狂想 =====
        if cmd in ("狂想", "查狂想"):
            data = await self._load("data/euphoria.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            items = data.get("items", [])
            if arg:
                exact = [i for i in items if arg == i.get("char")]
                hits = exact or [i for i in items if arg in i.get("char", "")]
                if not hits:
                    yield event.plain_result(f"没找到「{arg}」的狂想数据")
                    return
                imgs = [hits[0].get("img", "")] if hits else []
                cname = hits[0].get("char", arg)
                hint = "" if arg == cname else f"（匹配到「{cname}」）\n"
                lines = [f"{hint}{arg} 狂想"]
                for it in hits:
                    el = f"［{'/'.join(it['element'])}］" if it.get("element") else ""
                    lines.append(f"【{it.get('tierName','')}】{el}{it.get('eu','')}")
                    if it.get("tags"):
                        lines.append(f"  标签：{it['tags']}")
                    if it.get("note"):
                        lines.append(f"  备注：{it['note']}")
                async for r in self._say(event, "\n".join(lines), imgs):
                    yield r
            else:
                lines = ["狂想推荐（按梯队）"]
                order = ["rec", "good", "mid", "meh", "no"]
                name_map = {t["key"]: t["name"] for t in data.get("tiers", [])}
                for key in order:
                    group = [i for i in items if i.get("tier") == key]
                    if not group:
                        continue
                    lines.append(f"【{name_map.get(key, key)}】")
                    lines.append("  " + "、".join(i.get("char", "") for i in group))
                async for r in self._say(event, "\n".join(lines)):
                    yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 站位 =====
        if cmd in ("站位", "查站位"):
            if not arg:
                yield event.plain_result("格式：站位 <角色名>\n例：站位 皮克勒斯")
                return
            data = await self._load("data/position.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            target = self._find(data.get("items", []), "char", arg)
            if not target:
                yield event.plain_result(f"没找到「{arg}」的站位数据")
                return
            imgs = [target.get("img", "")]
            cname = target.get("char", "")
            hint = "" if arg == cname else f"（匹配到「{cname}」）\n"
            lines = [f"{hint}{cname} 站位"]
            if target.get("rule"):
                lines.append(f"要点：{target['rule']}")
            if target.get("tip"):
                lines.append(f"说明：{target['tip']}")
            srcs = target.get("sources", [])
            if srcs:
                lines.append("")
                lines.append("详细来源：")
                for s in srcs:
                    lines.append(f"【{s.get('from','')}】{s.get('text','')}")
            async for r in self._say(event, "\n".join(lines), imgs):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 必NEW六星 =====
        if cmd in ("六星", "必new六星", "必NEW六星", "查六星"):
            data = await self._load("data/sixstar.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            items = data.get("items", [])
            names = []
            has_out = False
            for it in items:
                n = it.get("name", "")
                if it.get("outPool"):
                    n += "※"
                    has_out = True
                names.append(n)
            lines = [f"必NEW六星（共{data.get('total', len(items))}个）"]
            if has_out:
                lines.append("（※ = 不在必NEW范围内）")
            for i in range(0, len(names), 4):
                lines.append("  " + "  ".join(names[i:i+4]))
            async for r in self._say(event, "\n".join(lines)):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 剧情立绘 =====
        if cmd in ("立绘", "剧情立绘", "查立绘"):
            if not arg:
                yield event.plain_result("格式：立绘 <角色名>\n例：立绘 塞梅尔维斯")
                return
            data = await self._load("data/story.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            target = self._find(data.get("items", []), "char", arg)
            if not target:
                yield event.plain_result(f"没找到「{arg}」的立绘")
                return
            imgs = [a.get("img", "") for a in target.get("arts", [])]
            cname = target.get("char", "")
            hint = "" if arg == cname else f"（匹配到「{cname}」）\n"
            lines = [f"{hint}{cname} 剧情立绘"]
            if not target.get("confirmed", True):
                lines.append("（该立绘尚未确认）")
            async for r in self._say(event, "\n".join(lines), imgs):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 角色表情 L2D =====
        if cmd in ("表情", "查表情", "l2d", "L2D", "表情列表"):
            if not arg:
                yield event.plain_result("格式：表情 <角色名>\n例：表情 纳西索斯")
                return
            data = await self._load("data/faces.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            target = self._find(data.get("items", []), "name", arg)
            if not target:
                yield event.plain_result(f"没找到「{arg}」的表情数据")
                return
            cname = target.get("name", "")
            hint = "" if arg == cname else f"（匹配到「{cname}」）\n"
            lines = [f"{hint}{cname} 表情L2D"]
            lines.append(f"皮肤 {target.get('skinCount', len(target.get('skins', [])))} 个，表情 {target.get('expTotal','?')} 个")
            for sk in target.get("skins", []):
                exps = "、".join(e.get("zh", "") for e in sk.get("exps", []))
                lines.append(f"【{sk.get('label','')}】{len(sk.get('exps',[]))}个")
                if exps:
                    lines.append(f"  {exps}")
            lines.append("")
            lines.append(f"看动态效果 → {self.base}/faces.html")
            imgs = [target.get("img", "")]
            async for r in self._say(event, "\n".join(lines), imgs):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 双人同台（网页 Live2D 链接）=====
        if cmd in ("双人同台", "双人Live2D", "双人live2d", "同台"):
            data = await self._load("data/faces.json", ttl=3600)
            if not data:
                yield event.plain_result("暂时获取不到数据，请稍后再试")
                return
            items = data.get("items", [])
            names = arg.split()
            params, matched = [], []
            for nm in names[:2]:
                target = self._find(items, "name", nm)
                if not target:
                    yield event.plain_result(f"没找到「{nm}」这个角色\n格式：双人同台 角色A 角色B（例：双人同台 德雷克 37）")
                    return
                skins = target.get("skins") or []
                skin_id = str((skins[0] or {}).get("skin") or "") if skins else ""
                if not skin_id:
                    yield event.plain_result(f"「{target.get('name')}」没有可用的 Live2D 皮肤")
                    return
                params.append(skin_id)
                matched.append(target.get("name"))
            if not params:
                yield event.plain_result(
                    f"双人同台（网页 Live2D）\n{self.base}/duo.html\n\n"
                    "想直接指定角色：双人同台 角色A 角色B\n例：双人同台 德雷克 37")
                try: event.stop_event()
                except: pass
                return
            q = f"a={params[0]}" + (f"&b={params[1]}" if len(params) > 1 else "")
            lines = ["双人同台（网页 Live2D，点开就能看）"]
            if len(matched) > 1:
                lines.append(f"左：{matched[0]} ／ 右：{matched[1]}")
            else:
                lines.append(f"左：{matched[0]}（右边进网页后自己选）")
            lines.append(f"{self.base}/duo.html?{q}")
            lines.append("（皮肤 / 动作 / 表情 进网页后可自己选）")
            yield event.plain_result("\n".join(lines))
            try: event.stop_event()
            except: pass
            return

        # ===== 助战号池 =====
        if cmd in ("关系", "查关系", "关系图谱"):
            data = await self._load_relation()
            if not data:
                yield event.plain_result("关系图数据加载失败，稍后再试")
                return
            if not arg:
                yield event.plain_result(
                    "格式：关系 <角色名> [条数]（例：关系 维尔汀 / 关系 37 全部）")
                return
            # 「关系 37 5」→ 前5条；「关系 37 全部」→ 全列；默认前 20 条
            # 注意：角色名本身可能全是数字（如「37」），所以只有 ≥2 个词时才把末尾数字当条数
            limit = 20
            parts_ = arg.split()
            if len(parts_) >= 2 and parts_[-1].isdigit():
                limit = max(1, int(parts_[-1])); arg = " ".join(parts_[:-1]).strip()
            elif len(parts_) >= 2 and parts_[-1] in ("全部", "all", "全"):
                limit = None; arg = " ".join(parts_[:-1]).strip()
            if not arg:
                yield event.plain_result("格式：关系 <角色名> [条数]")
                return
            node = self._find(data.get("nodes") or [], "id", arg)
            if not node:
                yield event.plain_result(f"没找到「{arg}」这个角色")
                return
            name = node.get("id")
            edges = [e for e in (data.get("edges") or []) if name in (e.get("a"), e.get("b"))]
            if not edges:
                yield event.plain_result(f"{name} 暂无关系记录")
                return
            edges.sort(key=lambda e: (1 if e.get("label") else 0, e.get("talk") or 0), reverse=True)
            hint = "" if name == arg else f"（匹配到「{name}」）\n"
            show = edges if limit is None else edges[:max(1, limit)]
            lines = [f"{hint}{name} 的人物关系"
                     f"（共 {len(edges)} 条 / 出镜 {node.get('lines', 0)} 句）"]
            for i, e in enumerate(show, 1):
                other = e.get("b") if e.get("a") == name else e.get("a")
                label = (e.get("label") or "").strip()
                lines.append(f"{i}. {other}" + (f"  {label}" if label else "")
                             + f"｜对话 {e.get('talk', 0)} / 同行 {e.get('co', 0)}")
            if len(show) < len(edges):
                lines.append(f"…还有 {len(edges) - len(show)} 条（发「关系 {name} 全部」看完整）")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            return

        if cmd in ("动作", "动作表", "表情动作", "拼音对照"):
            data = await self._load("data/motion_names/motion_index.json", ttl=3600)
            items = (data or {}).get("items") or []
            if not items:
                yield event.plain_result("动作数据加载失败，稍后再试")
                return
            if not arg:
                yield event.plain_result(
                    f"动作/表情词表共 {len(items)} 条\n"
                    f"用法：动作 <关键词>（中文或拼音，例：动作 挥手 / 动作 huisou）")
                return
            low = arg.lower()
            hits = [x for x in items
                    if arg in str(x[1]) or low in str(x[0]).lower()]
            if not hits:
                yield event.plain_result(f"没有匹配「{arg}」的动作")
                return
            hits.sort(key=lambda x: (x[5] or 0), reverse=True)
            lines = [f"「{arg}」匹配到 {len(hits)} 条（按使用次数排）"]
            for x in hits[:12]:
                code, zh, kind, state = x[0], x[1], x[2], x[3]
                lines.append(f"{zh}  {code}  （{kind}，{x[5]} 次）")
            if len(hits) > 12:
                lines.append(f"…还有 {len(hits) - 12} 条，换个词再查")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            return

        if cmd.lower() in ("npc", "npc立绘"):
            data = await self._load("data/npc.json", ttl=3600)
            items = (data or {}).get("items") or []
            if not items:
                yield event.plain_result("NPC 数据加载失败，稍后再试")
                return
            if not arg:
                # 官网里混着内部代号（xms / btqzs 之类），只挑有中文的；同名去重
                seen, names = set(), []
                for i in items:
                    n = str(i.get("name") or "").strip()
                    if not n or not re.search(r"[\u4e00-\u9fff]", n) or n in seen:
                        continue
                    seen.add(n)
                    names.append(n)
                lines = [f"NPC 立绘清单（共 {data.get('total', len(items))} 个）",
                         "、".join(names[:20]) + ("…" if len(names) > 20 else ""),
                         "",
                         "看详情：npc <角色名>"]
                async for r in self._say(event, "\n".join(lines)):
                    yield r
                return
            it = self._find(items, "name", arg)
            if not it:
                yield event.plain_result(f"没找到「{arg}」这个 NPC")
                return
            d = it.get("defaults") or {}
            groups = it.get("groups") or {}
            def _nn(v, default="-"):
                s = str(v if v is not None else "")
                return default if s in ("", "None", "null", "0") else s
            lines = [f"【NPC】{it.get('name')}",
                     f"星级：{_nn(it.get('rarity'))}",
                     f"默认动作：{_nn(d.get('motion'))}",
                     f"默认表情：{_nn(d.get('expression'))}"]
            if groups:
                cnt = "，".join(f"{k} {len(v) if isinstance(v, list) else v}" for k, v in list(groups.items())[:4])
                lines.append(f"动作组：{cnt}")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            return

        if cmd in ("助战", "助战号池", "号池", "借角色"):
            try:
                timeout = aiohttp.ClientTimeout(total=15)
                async with aiohttp.ClientSession(timeout=timeout) as s:
                    async with s.get(
                        f"{self.base}/api/board",
                        headers={"User-Agent": "AstrBot-Vertin-Plugin/1.0"},
                    ) as resp:
                        data = await resp.json(content_type=None)
            except Exception as e:
                yield event.plain_result(f"获取助战号池失败：{e}")
                return
            if not data or not data.get("ok"):
                yield event.plain_result("暂时获取不到助战号池数据")
                return
            slots = data.get("slots", {})
            lenders = data.get("lenders", [])
            lines = ["助战号池（借好友角色过关）"]
            lines.append(f"槽位：空闲 {slots.get('free', '?')}/{slots.get('total', '?')}，等待 {slots.get('waiting', '?')} 人")
            lines.append(f"提供者 {len(lenders)} 位")
            server_name = {"official": "官服", "huawei": "华为服", "bilibili": "B服"}
            for srv_key, srv_name in server_name.items():
                group = [l for l in lenders if l.get("server") == srv_key]
                if not group:
                    continue
                lines.append("")
                lines.append(f"【{srv_name}】")
                for l in group:
                    owner = " ★作者" if l.get("isOwner") else ""
                    lines.append(f"{l.get('name', '')}  UID:{l.get('uid', '')}{owner}")
                    chars = "、".join(
                        f"{c.get('name', '')}({c.get('build', '')}塑)"
                        for c in l.get("chars", [])
                    )
                    if chars:
                        lines.append(f"  {chars}")
                    if l.get("note"):
                        lines.append(f"  备注：{l['note']}")
            lines.append("")
            lines.append("用完请删好友，腾位置给下一个人")
            async for r in self._say(event, "\n".join(lines)):
                yield r
            try: event.stop_event()
            except: pass
            return

        # ===== 彩蛋：不要再搬屎了 =====
        if self.egg_on and len(msg) <= EGG_MAXLEN and any(k in msg for k in EGG_KEYS):
            yield event.plain_result(self._ban_shi_text(event))
            try: event.stop_event()
            except: pass
            return


# ===== 命令与参数之间没空格时自动补 =====
CMDS = ('兑换码', '活动', '共鸣码', '心相', '狂想', '站位', '关系', '动作', 'npc', '六星', '立绘', '表情', '助战', '双人同台', '双人Live2D', '1999帮助', '1999菜单', '1999说明', '1999', '重返未来帮助', '公告')


def _norm_cmd(msg: str) -> str:
    """壁纸1 -> 壁纸 1；共鸣码37 -> 共鸣码 37（只对数字/英文/@ 生效，避免切坏中文句子）"""
    if not msg:
        return msg
    if msg in CMDS:
        return msg
    for c in sorted(CMDS, key=len, reverse=True):
        if msg.startswith(c) and len(msg) > len(c):
            rest = msg[len(c):]
            if rest[0].isspace():
                return c + rest
            ch = rest[0]
            if ch.isdigit() or (ch.isascii() and ch.isalpha()) or ch in "@[":
                return c + " " + rest.strip()
            return msg
    return msg
