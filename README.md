# Whereabouts

[![tests](https://github.com/Sylvie0u0/Whereabouts/actions/workflows/tests.yml/badge.svg)](https://github.com/Sylvie0u0/Whereabouts/actions/workflows/tests.yml)
![python](https://img.shields.io/badge/python-3.9%2B-blue)
![deps](https://img.shields.io/badge/dependencies-none-brightgreen)

**English** · [中文](#中文)

Location awareness for chat assistants. It answers three questions an
LLM is bad at answering by itself:

1. **What is this coordinate?** → `Locator`: your own places first (offline), OpenStreetMap only for the rest.
2. **How long from A to B?** → `RouteBook`: a plain-text book of places, travel times, aliases and areas, with shortest paths.
3. **Where is the user right now, and does that make sense?** → `Tracker`: place · activity · until-when, with all time maths done in code and a **teleport check** that refuses impossible jumps.

Standard library only, Python 3.9+, fully tested.

```text
[Where the user is] Library · studying · until 14:00 (1 h 50 min left). Noted by you at 12:00.
```

## Why

A model that chats all day loses track of time and space. It says "have fun at the library" two
hours after the user left, or puts them in another city ten minutes after class. Whereabouts keeps
that state outside the model. The model only writes a one-line marker; the code resolves times,
fills in what didn't change, checks the move is physically possible, and hands back one short
paragraph for the system prompt.

## Quick start

```bash
git clone https://github.com/Sylvie0u0/Whereabouts.git
cd Whereabouts
python examples/demo.py      # no install, no dependencies
pip install pytest && pytest # 31 tests
```

## 1. Route book

One text file a person (or an LLM summarizing a chat) can read and append to. English and Chinese keywords both work.

```text
Maple Hall -> Library = 12 min walk          # route, both directions; min / h / 分钟 / 小时
Union Station -> Harbor City = 2.5 h train
alias: dorm, my room, 宿舍 = Maple Hall       # other names
area: Campus = Maple Hall, Library, campus    # places or keywords in one area
place: Maple Hall = 47.6553, -122.3035, 120m  # coordinates + radius, for the Locator
```

```python
from whereabouts import RouteBook

book = RouteBook(open("examples/routes.txt").read())
book.match("宿舍")                         # 'Maple Hall'
book.travel_minutes("dorm", "Pier 9")      # 190  (Dijkstra across every route)
book.area_of("the noodle place downtown")  # 'Harbor City'
book.min_minutes("a cafe on campus", "a bar downtown")  # 175  (falls back to areas)
book, added = book.with_routes(["Gym -> Library = 6 min"])   # learn new routes from chat
```

## 2. Coordinates → place name

```python
from whereabouts import Locator, ReverseGeocoder

loc = Locator(book)                                    # offline: your `place:` lines only
loc.locate(47.6554, -122.3037)
# Fix(name='Maple Hall', source='known', distance_m=18.7, area='Campus', ...)

geo = ReverseGeocoder("my-app/1.0 (me@example.com)")   # optional OpenStreetMap fallback
loc = Locator(book, geo)
loc.locate(48.8584, 2.2945)                            # Fix(name=..., source='osm', city=..., ...)
```

- Known places are checked first; inside a radius means you are there. Nothing leaves the machine.
- For everywhere else, coordinates are **rounded (3 decimals ≈ 100 m) before they are sent**, results are cached per rounded cell, and requests are throttled to 1/s as the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/) requires (it also requires a real `User-Agent`, so the constructor insists on one).
- Any network error just means "don't know" (`source='none'`).

## 3. Where is the user now

The model ends a reply with one marker:

```text
[status: Library | studying | 2h]             place | activity | minutes, "2h" or "HH:MM"
[status: dorm -> Union Station | bus | ]      on the way; the ETA comes from the route book
[status: Pier 9 | dinner | | confirm]         the user confirmed a jump that looked impossible
```

```python
from whereabouts import Tracker, SQLiteStore, extract_marker

tracker = Tracker(book, store=SQLiteStore("state.db"), lang="en")   # or lang="zh"

text, marker = extract_marker(model_reply)      # strip the marker before showing the reply
if marker:
    tracker.apply_marker(marker)

system_prompt += "\n" + tracker.context_block()
warning = tracker.pop_warning()                 # e.g. a rejected teleport, shown once next turn
```

What the tracker does for the model:

| situation | result |
|---|---|
| no duration given | the model is asked to estimate how long that usually takes |
| activity still running | "until then, don't ask whether it's done after just a few minutes" |
| `30` / `2h` / `13:30` | absolute time; at 01:00, "until 06:30" means today 06:30, at noon "until 09:00" means tomorrow |
| only the activity changed | keeps the last place (dinner is over, still at home) |
| on the way, ETA passed | treated as arrived at the destination |
| activity time passed | "has ended", but the place stays valid for `ttl_hours` |
| nothing new for `ttl_hours` | "may be out of date — don't treat it as now" |
| **new place too far for the time elapsed** | **not saved**; the model is told to ask first, then resend with `confirm` |
| the user presses "that's wrong" (`update(source="user", wrong=True)`) | cleared, and the model is told what it got wrong |

The teleport check uses the route book, or the two areas when a place is unknown, and allows
moves that take at least `teleport_factor` (default 0.6) of the fastest known time. Updates
with `source="user"` are always accepted.

## Design notes

- **The model never does arithmetic.** It writes what it heard; code resolves "30 min", ETAs and staleness.
- **Plain text over schema.** The route book is meant to be edited by hand or appended to by a summarizer.
- **Local first.** Known places, routes and history never leave the machine; the only network call is the optional reverse geocoder, with rounded coordinates.
- **Deterministic tests.** Every method takes `now=`; the HTTP call is injectable.

## License

[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) — free to use, modify and share with attribution; no commercial use. See [LICENSE](LICENSE).

---

## 中文

**给 AI 陪伴 / 个人助理用的"位置感"。** 它回答三个模型自己答不好的问题：

1. **这个坐标是哪？** → `Locator`：先对你自己存的地点（不联网），对不上才问 OpenStreetMap。
2. **从 A 到 B 要多久？** → `RouteBook`：一个纯文本的路线表（地点、路程、别名、片区），自动算最短路。
3. **她现在在哪？说得通吗？** → `Tracker`：地点 · 在做什么 · 到几点。时间全由代码算，还有**防瞬移**：时间上不可能到的地方不记，让模型先问她。

只用标准库，Python 3.9+，有完整测试。

### 为什么要这个

聊一整天的模型会忘记时间和空间：她离开图书馆两小时了还说"在图书馆好好学习"，或者下课十分钟就让她出现在另一个城市。Whereabouts 把这些状态放在模型外面：模型只写一行标记，代码负责算时间、补上没变的部分、检查能不能到，再交回一段给 system prompt 的话。

### 跑起来

```bash
git clone https://github.com/Sylvie0u0/Whereabouts.git
cd Whereabouts
python examples/demo.py      # 不用安装，没有依赖
pip install pytest && pytest # 31 个测试
```

### 1. 路线表

一个人能看懂、也能让后台模型往里加的文本文件，中英文关键词都认（见上面英文部分的例子）：

- `A -> B = 12 min 走路`：路线，双向；单位 `min / h / 分钟 / 小时`。
- `别名：宿舍、dorm = Maple Hall`：别的叫法。
- `片区：Campus = Maple Hall, Library, 学校`：同一片区的地方或关键词。路线表里没有的地方（"学校旁边那家咖啡店"）按片区算。
- `地点：Maple Hall = 47.6553, -122.3035, 120m`：坐标 + 半径，给坐标识别用。

### 2. 坐标 → 地名

- 先对自己存的地点：在半径里就算在那儿，**不联网**。
- 别的地方才问 OpenStreetMap（可选）：**先把坐标四舍五入到小数点后 3 位（约 100 米）再发**，按格子缓存，每秒最多 1 次（Nominatim 的规定，也要求写真实的 User-Agent，所以不填会报错）。
- 断网、被限流都只是"不知道"，不会报错。

### 3. 她现在在哪

模型在回复最后写一行：

```text
[status: 图书馆 | 自习 | 2h]                 地点 | 在做什么 | 分钟数、"2h" 或 "HH:MM"
[status: 宿舍 -> Union Station | 坐车 | ]     在路上；预计到达时间从路线表算
[status: Pier 9 | 吃饭 | | 确认]              她确认了一次看起来不可能的移动
```

`Tracker(book, lang="zh")` 会给出中文的那段话，比如：

```text
【她的现在】在路上：Maple Hall → Union Station · 坐车 · 预计到达 12:25（还有 20 分钟）。12:00 你记的。
```

代码替模型做的事：

- "30 分钟 / 2 小时 / 13:30"换成具体时间；凌晨 1 点说"睡到 6:30"是今天 6:30，中午说"到 9:00"是明天。
- 她没说要多久 → 让模型按这件事通常要的时间估。
- **防催**：事情还没到点 → 提醒模型按通常要的时间判断进度，不要几分钟后就问她做完没有。
- 只换了在做的事 → 地点沿用上一条（吃完饭还在宿舍）。
- 在路上、预计时间过了 → 当作已经到了。
- 事情到点结束，但地点在 `ttl_hours` 内仍然有效；太久没更新就提醒"可能已过时"。
- **防瞬移**：新地点离上一个太远、时间不够 → 不记，让模型先问她；她确认后带"确认"再写一次。路线表里没有的地方按片区算；够用的时间 = 最快时间 × `teleport_factor`（默认 0.6）。她自己改的（`source="user"`）一律照记。
- 她点"错了"（`update(source="user", wrong=True)`）→ 清空，并告诉模型上一条记错了。

### 许可

[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)（署名-非商业性使用）：可以随便改、可以转发，但**要署名**、**不能商用**。详见 [LICENSE](LICENSE)。
