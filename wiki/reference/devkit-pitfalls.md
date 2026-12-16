# 开发坑记录（PITFALLS）

本页记录使用 `python tools/sc2cat.py` 开发 SC2 模组时实测确认的坑与数据：现象、根因与正确做法。

相关内容：[自由之翼 mod 制作指导](../guides/wol-mod.md)、[工具指南](../../tools/README.md)。

## B. XML / catalog

### B1. 自闭合元素走 Empty 事件，不是 Start

- 现象：扫 catalog 只拿到 3,646 行，真实 45,706 行，**漏 92%**。
- 根因：`<CUnit id="X"/>` 在流式解析器里是自闭合（Empty）事件，只处理 Start 就全漏。
- 怎么发现的：单元测试对不上，再用 Python ElementTree 独立计数。
- 改进：已修。**任何 XML 扫描都必须有独立解析器对账**。

### B2. 类型到文件的映射只对「写新行」成立

- 现象：以为 CUnit 一定在 UnitData.xml。
- 根因：第三方 mod 把 CUnit 按指挥官拆进 `commanders/commanderzeratul_zealot.xml` 等 61 个随意命名的文件。
- 怎么发现的：读 `泽拉图之遗` 的实际目录。
- 改进：**读用全树扫描建索引**（按根元素 Catalog 判断），写才用族表选标准文件。

### B3. Value 不一定是单位引用

- 只有 `ValueGameType Type="Unit"` 的才算。`<Value>Zealot</Value>` 在地图里出现过，但不在 Unit 类型的 Param 里，所以工具报 0 是**对的**。
- 改进：工具报 0 时先怀疑题目，别先怀疑工具。

## C. MPQ 打包

### C1. 散列类型索引错位

- 现象：哈希表 50 条全在，但一条都查不到。
- 根因：MPQ 约定 slot=类型 0、HASH_A=类型 1、HASH_B=类型 2；写成 A=0/B=1/slot=2 则全部查不到。
- 改进：已用 mpyq 的独立实现把标准值钉成测试。

### C2. 哈希表与块表强制加密

- 现象：表写对了，读取器读出来是随机数。
- 根因：两张表用 `hash("(hash table)", TABLE)` / `hash("(block table)", TABLE)` 当密钥加密存储。
- 改进：已实现 encrypt_table。

### C3. 加解密不是对合（这条最坑）

- 现象：加密后解不回来；表头第一个字段对、后面全乱。
- 根因：种子更新必须用**明文**。解密时明文是输出，加密时明文是**输入**，所以不能共用一次运算。
- 怎么发现的：用 Python 复刻一份解密、与第一版实现比对，**两边一致**；但两份都基于同一个错误理解，比对无效。真正定位靠「不是对合」这个反证（第一个 u32 能还原、后面不能）。
- 改进：**验证不能用自己写的第二个实现**，必须用第三方（这里是 mpyq）。

### C4. 交付形态是单文件 MPQ

- 解开目录是编辑器「存成组件」的开发形态（49 个碎文件）；分发必须是单个 .SC2Map。
- 真实地图两种格式都有：EditorTest 是 v1（32 字节头），Enslavers Redux 是 v3（208 字节头），引擎都认，所以写 v1 就够。

## D. 地图与触发器语义

### D1. 生成点有三种形态，扫描要全覆盖

| 形态 | 在哪 | 当时工具 |
|---|---|---|
| UnitCreate / libNtve_gf_CreateUnitsAtPoint2 | MapScript.galaxy | 有 |
| UnitCargoCreate（装载，卸载时才算进场） | MapScript.galaxy | **没有** |
| 地图里预置的单位 | Objects（二进制） | 没有 |

「从运输机上下来的 5 个」属于**第二种**；只改 CreateUnitsAtPoint2 的群演与它无关。
- 改进：`python tools/sc2cat.py spawns` 要把 UnitCargoCreate 也算进去，并标注「装载」而非「生成」。

### D2. 过场与落地是两段，只改一处只改一半

- Intro Cinematic 装货 5 个 → Intro Cargo Unload 卸货转玩家 → Intro Cleanup - Escape **再造 5 个**给玩家操作。
- 改进：改单位时按名字前缀扫出全部引用点并按触发器分组，提示「这个单位出现在 3 个触发器，是否一起改」。

### D3. 地图文件名必须与战役任务名一致

- 现象：交付 `traynor01_zeratul.SC2Map`，进游戏和原版没区别。
- 根因：战役任务表认的是 `traynor01`，文件名不同等于不覆盖。
- 改进：包约定里加硬检查；pack/shrink 应保留原文件名。

### D4. DocumentHeader 是二进制

- 格式：u32 条数 + N 个 NUL 结尾的 UTF-8 串（`file:Mods\X.SC2Mod`）。
- 改进：已实现 add-dep；还应加 rm-dep 与「列出全部依赖」。

## E. 启动器与交付

### E1. mods 只标记，不挂载

- 现象：声明了依赖，启用后 Mods/ 里却没有它，地图报「模块或地图关联内容已不可用」。
- 根因：mods 只用来在 UI 上标 required；真正挂载的是 variant.payloads（包里带的）加当前启用版本。
- 怎么发现的：读启动器源码（`library/mod.rs` 与 `package.rs`）的 payload 收集。
- 改进：**交付物必须自带全部依赖 mod**，或者明确要求用户先装。仅声明不够。

### E2. 启用/停用会换掉整个 Maps/ 与 Mods/

- 现象：启用后 Maps/Campaign 变空、Mods/ 只剩新带的那一个，游戏回落 CASC 原版。
- 根因：启动器「同一时刻只能启用一个版本」，启用新战役会顶掉用户原来的战役包，连带撤走它的 mod。
- 改进：**调试交付物时必须先确认游戏目录实际状态**，别把「没效果」当成代码问题。工具应提供 `python tools/sc2cat.py doctor` 核对每个 file: 依赖能否解析。

### E3. 包元数据字段类型

- `miyin.mods` 是字符串数组，写成字符串会让整个 metadata.json 解析失败，连带 campaign 丢失、回落到按地图名猜归属。
- `miyin.format` 文档自相矛盾（一张表写 1、另一份写 2、版本表又说 2 = kind/priority/requires）。当前取 2。
- 改进：套件侧加 verify-metadata，按 StandardMetadata / MiyinExtensions 的结构逐字段校验类型。

### E4. HSCL 依赖模组校验有 bug（已提 issue #36）

- mod_identity().key 保留 .SC2Mod 后缀，normalize_mod_key() 去掉，两者判等永远不等。
- 改进：等上游修。

## F. 工具与流程

### F1. 按字面量替换匹配不上是静默无操作

- 用按字面量替换的方式改代码，旧串打错一个字就什么也没改，且没有任何提示。
- 改进：改完必须 grep 回来确认，或者用会报错的编辑工具。

### F2. 「看起来完成」不等于完成

- 交付的文件行数够了、TODO 也没了，但结构性错误（在已出栈的节点上找父节点）会让函数对任何输入都返回空，其自带测试全部失败。
- 改进：交付后**自己跑一遍验收命令**。

### F3. 中文标识符容易混进空格

- `空_edits` 这类中文标识符中间混进一个空格就编译不过。
- 改进：审查中文标识符时逐个核对，别只看行数。

### F4. PowerShell 引号地狱

- 多层嵌套引号、here-string、$args 自动变量、反斜杠被当正则都会造成语法错。
- 改进：超过两三行的命令一律写脚本文件，不塞进 -Command。

### F5. Python 脚本名撞标准库

- 脚本命名成 bisect.py，tempfile 间接 import bisect 时被顶掉，报 partially initialized module。
- 改进：起名避让标准库。

### F6. 文档写作时占位符冲突

- 用特殊字符当反引号占位符，结果和章节号冲突（「见 §7」被替换成「见 `7」）。
- 改进：占位符换成不会出现在正文里的字符。

## G. CASC 原件与地图基底

> 这一组是「做自由日替换地图」全过程踩出来的，**顺序即教训**。

### G1. 不要拿参考项目当基底

从参考目录里的战役包取 `traynor01.SC2Map` 会拿到别人的改版：依赖 `3疯批帝国之翼` / `kit_liberty_story` / `Alenger`（合计 236 MB），为单位换名（`Marine` → `WarPigLand` → `3diguochongfengdui`）。
为了让地图能跑而把这些 mod 全打进包，**整条链都是错的**。

**真实开发不会提供这些参考。** 基底只能从游戏本体取。

### G2. SC2 的地图在 CASC 里，是解开形态

`casc` CLI（`casc-cli`，包 Zezula 的 CascLib，有 Windows 预编译 + sha256）能直接读 SC2 的 CASC：

```text
CASC 总条目 779,211   其中 .sc2map 6,479
campaigns\liberty.sc2campaign\base.sc2maps\maps\campaign\traynor01.sc2map\
```

**这一层是编辑器组件形态**，不是打包的 MPQ。

### G3. 抽取必须用递归通配

```bash
casc extract -o out <SC2Data> "…/traynor01.sc2map/*"     # ✗ 只有一层
casc extract -o out <SC2Data> "…/traynor01.sc2map/**"    # ✓ 递归
```

用 `*` 时漏掉了 **嵌套子目录**——正好是最关键的两个：

```text
base.sc2data\gamedata\terraindata.xml      地图本地 GameData
base.sc2data\gamedata\unitdata.xml
base.sc2data\gamedata\waterdata.xml
zhcn.sc2data\localizeddata\gamestrings.txt  中文字符串
```

**症状：进游戏文本全是英文、部分键缺失。** 32 个 vs 48 个的差别全在这里。

### G4. ComponentList 必须与实际语系一致

`componentlist.sc2components` 声明了 12 个语系，但游戏只下载了 `zhcn`（其余在 CASC 里抽不出来）。
**声明了却没有文件，本身就是「缺键」的来源。** 交付前要把 `text` 条目收敛到实际存在的语系。

### G5. `base.sc2data` 不是语系

清理空语系目录时按「没有 gamestrings 就删」处理，会把 `base.sc2data`（里面是地图本地 GameData）**一起删掉**。
判据要加一条：`loc == 'base'` 时跳过。

### G6. `triggers` 与 `mapscript.galaxy` 是两回事（本条最贵）

| 文件 | 是什么 | 谁在用 |
|---|---|---|
| `triggers` | 编辑器的**源**（触发器图） | **只有编辑器** |
| `mapscript.galaxy` | 从触发器编译出的 Galaxy 代码 | **游戏运行时执行的是它** |

只改 6 处 `triggers` 而不同步 `mapscript.galaxy`，进游戏**毫无变化**——游戏跑的是没改过的 `mapscript.galaxy`。

**套件规则「不手改 MapScript.galaxy」的前提是「在编辑器里开发」**（编辑器保存会重新生成）。
但**产出交付物**时没有编辑器参与，必须同时改它，否则改动不生效。

> 工具侧结论：`python tools/sc2cat.py set-unit` 必须**同时改两份**——`triggers` 里的 `Param` 与 `mapscript.galaxy` 里的字面量调用，按同一组调用点对齐。

验证信号：改完 `mapscript.galaxy` 后，**原本的陆战队员消失了** → 说明改动生效了。剩下的问题就不在触发层。

### G7. 单位 id 在不同改版里不一样

同一个「运输机上下来的陆战队员」，在三张图里是三个 id：

| 图 | id |
|---|---|
| 暴雪原版 | `Marine` |
| 枪兵之翼 | `WarPigLand` |
| 测试1（帝国之翼系） | `3diguochongfengdui` |

**在原版里搜 `WarPigLand` 一处都搜不到**——所以选错基底时，「目标单位」这个词本身就变了。

原版真正的结构（`gt_IntroCinematic_Func`）：

```galaxy
libNtve_gf_CreateUnitsAtPoint2(1, "SpecialOpsDropship", 0, gv_p1_USER, PointFromId(379));
gv_introDropship = UnitLastCreated();
UnitCargoCreate(gv_introDropship, "Raynor01", 1);   // 雷诺
UnitCargoCreate(gv_introDropship, "Marine", 5);     // ← 这五个
```

配合 `gt_IntroCargoUnload_Func`（卸货时 `UnitSetOwner(EventUnitCargo(), gv_p1_USER)`）
与 `gt_IntroCleanupEscape_Func`（过场结束**再造 5 个**给玩家操作）——**两段都要改**。

### G8. 精简 mod：catalog 闭包看不到 `.m3` 内部引用

按 catalog 引用做闭包（45,816 条 → 1,005 条）后，`Assets` 只剩 20 个文件。
但 `Zealot_Ihanrii_Elite.m3` **内部**还引用了 27 个贴图路径——这些**不在任何 catalog XML 里**，闭包看不见。

> 本例里那 27 个其实是暴雪自带资源（原 mod 里也没有），所以不是本次故障原因；
> 但**机制上的坑是真的**：模型文件的内部引用必须单独扫。

### G8b. 「看不见单位」不等于「模型缺失」（这条纠正了 G8/G9 的推理方向）

**星际争霸的模型丢失会显示错误模型（占位方块），不是让单位消失。**

所以：

| 现象 | 含义 |
|---|---|
| 画面上是错误模型 / 粉色方块 | 模型或贴图缺失 → 资源问题 |
| **单位完全看不到** | **单位根本没被创建** → 数据/加载问题，与渲染无关 |

出现「看不到」时，**先怀疑 `CUnit` 是否存在、mod 的 GameData 有没有加载**，
不要去查 `.m3`、贴图、actor——那条路是错的。

判断办法：按 **F2**（选中全部部队）看单位数。
有 5 个但画面空 → 渲染；单位数是 0 → 没创建。

### G9. 组件格式 mod 的 `.version` 与 `Preload.xml`

精简时把 `DocumentInfo.version` / `GameData.version` / `GameText.version` / `Preload.xml` 一起丢了。
原 mod 四个都有。组件格式靠 `.version` 识别组件，缺了有理由怀疑整个 `gada` 组件被跳过。

**但按 G8b 的判据，补回这四个文件后如果单位仍然完全看不到，就不该再往资源方向查**——
说明 `ZeratulZealot` 这个 `CUnit` 在运行时确实不存在，问题在 mod 加载本身。
最后改用**完整未精简的 mod** 做对照实验，就是为了切断「精简」这个变量。

### G12. 移植协同作战单位：卡技能的是**建筑**，不是升级

把 `ZeratulZealot` 放到战役图上后技能栏是空的。查下来门控是：

```text
HaveZeratulArtifactTier1AndCyberCore
  = AndCountUnitZeratulCyberneticsCoreCompleteOnly
    + CountUpgradeZeratulArtifactTier1CompleteOnly
```

**要求一个「泽拉图控制核心」建筑**——协同作战专有，战役图上不存在。
所以「发给玩家升级」这条修路走不通：**建筑那一半永远满足不了**。

### G13. 「面板什么都不显示」的正确修法是让**锁定态可见**，不是解开门控（★）

直接把 5 处 `Requirements` 全删掉是错的——需求是「像正常情况那样显示尚未获得的科技」。

正确机制：SC2 用 **`parent="ResearchLocked"` 的锁形占位按钮**表示「未获得」。

原 mod 的卡片布局是**一个槽位挂两个按钮、靠 Requirements 互斥**：

| 槽位 | 正常时显示 | 未获得时显示 |
|---|---|---|
| 1,0 | `ZeratulZealotWhirlwindPassive`（Tier1） | **（作者漏了占位）** |
| 1,1 | `ZeratulZealotStunPassive`（Tier2） | `ZeratulLockedLevel3` |
| 1,2 | `ZeratulZealotRetreatPassive`（Tier3） | `ZeratulLockedLevel11` |

**坑在占位按钮的门控是指挥官等级**（`ZeratulLevel03` / `ZeratulLevel11`）——
战役图里没有指挥官等级，所以**占位也不显示**，整个第一行为空。

**修法**：加反向 requirement，把占位的门控从「等级到了」改成「对应科技还没拿到」：

```xml
<CRequirementNot id="NotHaveZeratulArtifactTier1AndCyberCore">
    <NodeArray index="Use" Link="HaveZeratulArtifactTier1AndCyberCore"/>
</CRequirementNot>
```

然后 `Requirements="ZeratulLevel03"` → `Requirements="NotHaveZeratulArtifactTier2AndCyberCore"`，
并给 1,0 补一个原本缺失的占位。

**原有的科技门控一个都不要删**——删了就等于把「未获得」这个状态本身删掉了。

### G14. 单位显示名在 `Actor/Name`，不在 `Unit/Name`

这个 mod 里**没有** `Unit/Name/ZeratulZealot`，显示名是 `Actor/Name/ZeratulZealot=Xel'Naga Warrior`。
汉化时两个键都写一份最稳。

### G15. 任务简报也是触发器里的 Marine

「开场运输机卸下的 5 个」和「任务简报页面的陆战队员」是**两组不同**的调用点：

| 触发器 | 处数 | 归属玩家 |
|---|---|---|
| `CC2D6739` Intro Cinematic | 1 | `gv_p1_USER`（`UnitCargoCreate(..., 5)`） |
| `EEEC2125` Intro Cleanup - Escape | 5 | `gv_p1_USER` |
| `5E09D203` Briefing Scene 00 | 4 | `gv_p2_DOMINION_RED` |
| `F12B8538` Briefing Scene 01 | 4 | `gv_p4_ACTORS_BLUE` |

合计 14 处，`triggers` 与 `mapscript.galaxy` **两处都要改**，字节变化应为 `14 × 7 = 98`（`"Marine"` 8 字符 → `"ZeratulZealot"` 15 字符）。

### G10. DocumentHeader 的依赖表有两种串格式

```text
file:Mods\X.SC2Mod                                 裸的形式
bnet:Liberty (Mod)/0.0/999,file:Mods/Liberty.SC2Mod  带 bnet 前缀
```

两种都会出现。依赖**条数固定在偏移 44**（u32），串从 48 起、NUL 结尾。
靠「第一个 `file:` 往前 4 字节」定位会读到 741947705 这种荒谬值。

### G11. 交付物形态

- 地图必须是**单文件 MPQ**（解开目录是编辑器开发形态）
- 包布局 `Maps/Campaign/traynor01.SC2Map` + `Mods/<mod>/`，**文件名必须与战役任务名一致**（否则不覆盖）
- `mods=` 只是标记必需，**不负责挂载**；依赖要么打进包，要么确认用户已装

## H. 本地化与组件结构

> 这一组全是「看起来改对了、进游戏全是裸键」的坑。

### H1. CASC 抽出来的是**源形态**，不是分发形态

| | CASC 源形态 | 能跑的成品图 |
|---|---|---|
| 语系目录名 | `zhcn.sc2data` 全小写 | `zhCN.SC2Data` **驼峰** |
| 语系数量 | 只带当前语系 | **12 个全带** |
| `ComponentList` | 声明 12 个（文件可能缺） | 声明 12 个、文件也齐 |

按源形态打出来的图，**文本组件不生效，画面上所有文字变成裸键**（`Param/Value/803351AA` 这种）。
修法：`python tools/sc2cat.py normalize` —— 驼峰化 + 补齐 12 语系 + 重写 `ComponentList`。

**症状特征**：游戏自身的 UI 字符串（`等级: 信徒`、`轻甲 - 生物单位`）是中文，只有地图/mod 的文本是裸键。

### H2. 本地化文件要带 UTF-8 BOM

Blizzard 的文件带 `\xef\xbb\xbf`，手写的不带就**读不到**。
`python tools/sc2cat.py localize` 现在会保留原 BOM。

### H3. 一个语系目录里要放**整套**文件，不是只有要改的那个

原版 mod 的 `enUS.SC2Data/LocalizedData/` 有 5 个文件
（`ConversationStrings` / `GameHotkeys` / `GameStrings` / `ObjectStrings` / `TriggerStrings`），
功能正常的第三方 mod 每份都有 4 个。
只放一个 `ObjectStrings.txt` 的语系**不生效**。

### H4. 设置字符串是**替换**，不是追加

往文件末尾追加 `Unit/Name/X=中文`，而文件前面已经有 `Unit/Name/X=Xel'Naga Warrior` 时，
**先出现的赢** —— 追加等于没改。必须就地替换。

### H5. `.version` 清单与实际文件集必须一致

`GameText.version` 这类文件记录「这个组件有哪些文件」。
改了文件集（比如从 1 个语系变 12 个）而清单没跟着变，**组件会被判无效**。
生成不出正确清单时，删掉它比留一份错的强（游戏能容忍缺清单）。

## I. 常见误用与边界

### I1. `set-unit` 的两个作用域参数各管一半（★ 危险）

`--in-trigger` 管 `Triggers`，`--galaxy-fn` 管 `MapScript.galaxy`，**彼此独立**：

| 给了什么 | Triggers | galaxy | 结果 |
|---|---|---|---|
| 只 `--in-trigger` | 改 | **不改** | 进游戏毫无变化 |
| 只 `--galaxy-fn` | **全图改 25 处** | 改 3 处 | 两边不一致，更糟 |
| 两个都给 | 按触发器 | 按触发器 | ✅ |

`--galaxy-fn` **必须与 `--in-trigger` 同时给**（参数依赖强制）。帮助文本里「没有 TriggerStrings 时才需要」指的是 galaxy 侧的**总开关**，不是可选补丁。

### I2. 打包产物要能读回

`pack` 出来的单文件 MPQ 早期读不回来：`layout` / `find-unit` / `spawns` 只吃目录，交付形态只能靠「打包前验目录 + 体积对账」这类间接证据。现提供 `python tools/sc2cat.py unpack` 读回 MPQ 成员。

（写入器里「加解密是同一套运算（对称）」的注释是错的，见 C 段 C3。）

### I3. `find --type` 的 `C` 前缀可有可无

`--type CUnit` 与 `--type Unit` 都认。类型写错会**静默 0 命中**，容易误判成「模组里没有这个单位」。

### I4. `find-unit` 的「(无归属)」不一定是触发器外

`find-unit` 可能报出若干 `(无归属)` 引用，其中一部分实际在某个触发器内 —— 而且往往是最像目标的诱饵（`UnitGroup("Marine", ...)` 这类统计查询）。需要改触发器的边界解析。

### I5. 引用数最多的触发器不一定是要改的那个

「从运输机上下来的 5 个陆战队员」在 `find-unit` 里引用最多的触发器可能是**空投舱**那段；真目标在只有 1 处引用的那个触发器，靠同块的 `SpecialOpsDropship` + 参数 `5` 才能认出来。**按表象找目标是典型陷阱。**

### I6. `doctor` 直接吃目录或 zip

交付物是 zip 时 `doctor` 也能自检（用标准库 `zipfile` 解到临时目录）。

### I7. `inject` 只写 `MapScript.galaxy`

它和 `set-unit`（两边都写）行为不一致。用 Galaxy 代码往 `Triggers` 里补 GUI 动作需要构造带 id 的 Element，成本远高于收益 —— 所以 `inject` 只写产物，**代价是编辑器打开并保存这张图时会被覆盖**。

### I8. `package` 也能吃 `.SC2Mod`

`package` 的输入目录里放 `Maps/`、`Mods/` 或单独的 `metadata.json` 都可以，`metadata.json` 的 `mods` 字段仍必须是字符串数组。

### I9. 不要重复定义依赖里已有的 id

为让技能面板亮起来而在 mod 里新建 `CampaignContext.xml`、定义 `CUpgrade ZeratulCommander` / `CommanderLevel`，会覆盖依赖里已有的同名定义：

| id | 依赖里本来就有 | 在哪 |
|---|---|---|
| `ZeratulCommander` | ✅ 而且是**十几条 `EffectArray`** 的丰富定义 | `commanders/commanderzeratul.xml` |
| `CommanderLevel` | ✅ | `UpgradeData.xml` |

重复定义只会覆盖掉丰富的那个，让星灵枢纽/探针的改名等 `EffectArray` 失效。真正让面板亮起来的是地图里那条 `TechTreeUpgradeAddLevel`。

**先查依赖里有没有，再决定要不要自己造。**

### I10. `doctor` 查的是结构，不是完整性

`doctor` 查的是**能不能解析**，不是**包是不是完整**：一个只有本地化文件的空壳包，在依赖能被解析时也会通过自检。它同样不核对改动处数是否符合预期 —— 意图只能在需求侧写清。

## L. 依赖 mod 会把战役原文「抄」进来

### L1. 现象：包能加载，但**部分战役原文变成英文**

截图样本：目标栏 `Hero Units` / `Marines`、字幕 `Keep your intervals wide…`。
而同一屏的 `教程`、CHEAT 提示是中文 —— 说明中文数据在，只是**被盖住了**。

### L2. 根因：第三方 mod 是「在战役基础上做的」，导出时把战役文本整包抄进了自己

那个泽拉图 mod 的 `enUS/GameStrings.txt`（25,885 行、**0 个中文字**）里：

| 前缀 | 条数 | 是什么 |
|---|---|---|
| `Conversation/` | 7,924 | 战役对话：`TRaynor01` `TZeratul01` `TValerian02A` … |
| `ConversationState/` | 2,139 | `StoryTips` / `MissionObjective` / `CinematicSubtitles` … |
| `Param/` | 1,045 | **战役地图的字符串键** |

`TRaynor01` 就是自由日。这些键覆盖了战役自己的中文 → 玩家看到英文。

**而 `ObjectStrings.txt` 反而不覆盖原版**（实测 `Unit/Name/Marine` 等都不在里面）——
所以**不能整个删掉 locale 文件**，只能**按前缀裁**。

### L3. 两次错误做法

1. 把 mod 的 `enUS` 目录**原样复制**成 `zhCN` —— 等于把那份英文抄进了中文语系
2. 为了让单位名显示，补了一堆语系文件，但从没检查过里面装的是什么

**教训：补语系文件前，先看清楚那份内容属于谁。**
第三方 mod 的本地化文件不一定只描述它自己。

### L4. 修法：按前缀裁（已做成命令）

```bash
python tools/sc2cat.py prune-locale <mod> --drop-prefix Conversation/ --drop-prefix ConversationState/ --drop-prefix Param/
```

裁掉 36,216 个键（6 个文件），保留 mod 自己的 `Button/` / `Effect/` / `Unit/` / `UserData/`。

效果：两段英文样本消失 ✓，`ObjectStrings` 仍有 29,826 行（单位名都留着）✓，`doctor` 全绿 ✓。

> **边界**：哪些前缀算「战役专属」要判断，不能自动推。
> 这三个是这次的答案，换一个 mod 要重看。

## M. **拒绝全局替换**（硬规则）

> 这是一条硬规则，不是可选建议。

### M1. 规则

**改动的影响面，必须等于需求的影响面。**

| 拒绝 | 为什么 |
|---|---|
| 覆盖**游戏自带的全局 id**（如 `WarPig`、`Marine`、`Zealot`） | 一个 `Unit/Name/WarPig=…` 会让**整场战役**所有陆战队员改名；覆盖它的 actor 会让全战役换外观 |
| 全量字符串替换 | 同上，影响面失控 |
| 整类覆盖（"把一类单位全换掉"） | 需求通常只针对**某几个点**，不是某一类 |

**允许**：改**具体创建点**、造**新 id**、只动**本包内的文件**。

### M2. 为什么这条比「能跑通」更重要

为了定位「简报面板的单位怎么绑的」，用**只改两行字符串**的探针
（`Unit/Name/WarPig` / `Button/Tooltip/WarPig`）确实能一次定死方向，
代价是**整场战役的陆战队员全叫「萨尔那加狂热者」**。

这被否决是对的：一个「能跑」但污染全局的探针，比没有探针更糟 ——
用完要卸包恢复，中间还可能出现存档、Bank、成就状态被写入。

**推论**：**当一个实验必须靠全局替换才能做，这个实验就不该做。**
应该换静态分析路线，或者承认结论到此为止。

### M3. 写文档时怎么落实

任何「验证方法」写进文档前，先过一遍：**它会不会改到全局 id？**
会 → 不写，或者写成「不推荐」并说明为什么不行。

## N. 测试前先核对部署状态

### N1. 现象

报告「敌方陆战队员没替换」「没汉化」「模型变成普通狂热者」——三个都像代码 bug。

### N2. 真相：**装的是旧残留**

查游戏目录：

```text
Maps/Campaign/   空的                                    ← 地图根本没装
Mods/            zeratul-zealot-kit.SC2Mod  8 MB  16:46   ← 早期「精简版」实验的残留
                                         只有 enUS.SC2Data  ← 所以没汉化
                                         Assets 只有 20 个文件 ← 贴图缺，所以模型是普通狂热者
```

三个症状**全部**由「装的是旧残留」解释 ✓。真正的新包（298 MB mod + 2 张地图）**一个文件都没进去**。

### N3. 为什么难发现

- 报告「能正常加载」→ 看起来像新包能跑 ✓ 实际上**原版也能加载** ✗
- 中文/模型的外观差异，看起来太像「数据写错」✗ 实际是「根本没换」✗

### N4. 规则

**任何游戏内测试结果，先核对三件事再分析：**

| 核对什么 | 怎么查 |
|---|---|
| 游戏目录里的地图是不是**这次的** | 对比文件时间戳与包生成时间 |
| 游戏目录里的 mod 是不是**这次的** | 对比目录大小（新包 298 MB vs 旧残留 8 MB） |
| 是不是有多余的**旧残留**抢占 | `ls Mods/` `ls Maps/Campaign/` |

**同一个 mod 目录只留一份**：换过名字（`zeratul-zealot-kit.SC2Mod` / `kit_lotv_zeratul.SC2Mod`）时，
残留的那份会一直生效且不会被发现。

> 这条和 E 段的 E2（启动器会换掉整个 Maps/Mods）是一类问题：
> **测试环境的状态是测试结论的一部分**，不能默认它是对的。

### H5b. `.version` 清单：地图删了，**mod 也要删**

H5 说过「清单与实际文件集不一致，组件会被判无效」。给**地图**删了 `gametext.version` ✓，
但**没有给 mod 删** `GameText.version`。

`normalize` 把 mod 从 2 个语系扩成 12 个之后，那份 44 字节的旧清单（只声明 2 个）就再也对不上了
→ **文本组件被判无效** → 游戏回落到 `enUS`
→ 症状：单位名显示 `Xel'Naga Warrior` 而不是写入的「萨尔那加狂热者」。

**规则**：`normalize` 只要改了语系数量，就必须同时删 `GameText.version`。
（`doctor` 该查这一条，现在没查。）

## O. 「模型看起来不对」先比贴图表，别猜

### O1. 现象

换上的单位名字、提示、数值都对（护盾 150 证明 GameData 加载了），
但**模型看起来像普通狂热者**，报告「模型不对」。

### O2. 查了什么（全部通过，所以不是 bug）

| 检查 | 结果 |
|---|---|
| 模型链路 | `CUnit` → `CActorUnit`（`<Model value="ZealotZeratul"/>`）→ `CModel` → `.m3` 全在 |
| `.m3` 文件 | 在包里，468,816 字节，与原始 zip 逐字节相同 |
| 它引用的 27 张贴图 | CASC 里 **27/27 全部存在** |
| PreloadAssetDB | `id=ZealotZeratul` + `asset=…Zealot_Ihanrii_Elite.m3` —— **暴雪官方就是这个映射** |
| 改动 | 324 文件里只有 2 个不同，模型链路一个字节没动 |

### O3. 真正原因：那个模型的**主材质就是普通狂热者的贴图**

把三个 `.m3` 的字符串表拉出来比前三条贴图引用：

| 模型 | 前三张 |
|---|---|
| `zealot.m3`（普通狂热者） | `Zealot_Diffuse` / `Zealot_Specular` / `Zealot_Normal` |
| `zealot_ihanrii.m3`（纯 Ihan-rii） | `Zealot_Ihanrii_Diffuse` / `_Emissive` / `_Normal` |
| mod 的 `Zealot_Ihanrii_Elite.m3` | **和普通狂热者完全一样** |

**所以它不是「渲染错了」，是「长这样」。** mod 作者拿普通狂热者贴图当基础涂装，
Ihan-rii 和精英涂装只用在次级材质上。

### O4. 规则

**「模型看起来不对」先做两件事，再怀疑代码：**

1. **比贴图表**：把目标 `.m3` 和「看起来正常的那个模型」的贴图字符串表拉出来比。
   前几条不同 → 外观本来就不同；前几条相同 → 外观本来就该一样。
2. **查 `PreloadAssetDB.txt`**：它会写明「哪个 `CModel` id 对应哪个 `.m3`」。
   如果映射和暴雪官方一致，就说明**这条链是原厂设计**，不是接错的。

> 反例教训：曾先后猜过「`<Optimized/>` 屏蔽组件」「贴图缺失」「被 tstory01 那次改动影响」——
> **三个全错**。前两个查文件就能否掉，第三个用「数据逐字节相同」否掉。
> **时间相关 ≠ 因果。**

### O5. 想要不同外观时的正确改法（非全局）

`CModel ZealotZeratul` 在整个模组里**只有一份定义、只被 `CActorUnit ZeratulZealot` 引用**，
所以改它的 `<Model value="…"/>` 指向别的 `.m3` **不会影响任何其它单位** —— 符合规则 M。
改完要重新 pack / 重装，并确认新模型的动画（如 `Attack,00/03/04`）齐全。

## P. **迁移必须留痕**：依赖漂移报告

### P1. 问题

拿别人做好的 mod、改一点、连同包一起发，**没有任何东西能回答「到底改了什么」** ——
只能改完、发出去、等测出来才发现漏了或改坏了。这是反复出错的根因。

### P2. 命令

```bash
python tools/sc2cat.py diff-dep <原始依赖目录> <交付的拷贝>
```

输出三行：**丢了几个 / 加了几个 / 改了几个**，逐个列出。

**判据**：

| 结果 | 含义 |
|---|---|
| **丢了 ≥ 1** | **迁移事故，直接拒收**（工具会 FAIL） |
| 加了 / 改了 | 每一条都**必须能解释清楚**才能交付 |

### P3. 实测输出

```text
丢了 0 个 / 加了 5 个 / 改了 3 个
  +  zhCN.SC2Data/LocalizedData/ 的 5 个文件
  ~  ComponentList.SC2Components            409 -> 480 字节
  ~  enUS.SC2Data/LocalizedData/ConversationStrings.txt   688977 -> 680134
  ~  enUS.SC2Data/LocalizedData/GameStrings.txt          2418683 -> 1425525
```

**324 个文件里 302 个逐字节相同** —— 包括全部 GameData 表与 Assets。
所以「模型是不是被改坏的」这个问题，**现在有工具能一眼回答**，不用再靠猜。

### P4. 规矩

**交付前必跑 `diff-dep`。** 它把「迁移有没有掉东西」从**事后发现**变成**事前拦截**。
没有它，任何「只改了一点点」的说法都是不可验证的。

## Q. 「文件没变但外观变了」= 依赖顺序

### Q1. 症状

依赖 mod 提供的单位，**特制模型变成普通模型**。但：

- mod 与原始包**逐字节对比：324 个文件里 302 个相同**，模型链路一个字节没动
- 那个 `.m3` 引用的 **27 张贴图，CASC 里 27/27 全在**
- `CModel` 直连模型无 parent；`CActorUnit` 的 parent 是标准模板
- 名字、提示、数值**全对**（护盾 150 证明 GameData 加载了）

**五个猜测全部被证伪**：Optimized 标记屏蔽组件 / 贴图缺失 / 模型数据被改 /
两个 mod 来源不同 / 合作指挥官 mod 撞名覆盖。

### Q2. 定位方法：**依赖二分**

正好有一条阶梯——四个包，每个只比前一个多一个变量：

| 包 | 相对上一个新增 |
|---|---|
| ① 基线 | —— |
| ② | ＋合作指挥官依赖 |
| ③ | ＋第二张地图 |
| ④ | ＋改预置单位 |

**从基线逐个装，第一个变错的包就是元凶。** 一次定位到「加合作指挥官依赖」。

> **这是唯一有效的方法；此前的静态分析全部落空。**

### Q3. 机制

地图依赖表是**有序**的，**后面的盖前面的**（`DocumentHeader` 偏移 44 起是条数，
随后是 N 个 NUL 结尾串，顺序即优先级）。

初始顺序：

```text
1  Liberty.SC2Mod
2  Liberty.SC2Campaign
3  LibertyStory.SC2Campaign
4  kit_lotv_zeratul.SC2Mod                     ← 自制 mod
5  StarCoop/Commanders/ArcturusMengsk.SC2Mod   ← 后加的，排最后
```

合作指挥官 mod 只依赖 `StarCoop.SC2Mod` 一条，但那是**合作模式基础 mod** ——
它把整套合作数据加进来，**优先级高于前面的自制 mod**，盖掉了自制 mod 的 actor 解析。

### Q4. 修法

**把自制 mod 排到最后**：

```bash
python tools/sc2cat.py set-deps <地图> --dep '...' --dep 'file:Mods\\kit_lotv_zeratul.SC2Mod'
```

**非全局**：只改这一张地图的依赖顺序，不动任何 mod 的内容。

### Q5. 三条教训

1. **静态分析全绿也可能漏掉「加载顺序」** —— 它不是文件内容，是**列表顺序**。
2. **二分法比猜快得多**：五个猜测不如四个包。
3. **保留中间产物**：那条阶梯之所以存在，只是因为当时没删旧包。
   **每个交付版本留一份**，排查时就是现成的二分工具。

## R. 依赖冲突检查：`kit_lotv_zeratul` 是**全面转换**，不是插件

### R1. 工具

```bash
python tools/sc2cat.py dep-conflicts <地图目录> --search <依赖目录根> [--kind CUnit]
```

展开**完整依赖闭包**（含传递依赖，保持优先级顺序），统计每个 `(表, id)` 被谁定义了几次、
**谁赢**（最后的最优先）。找不到的依赖会列出来 —— 闭包不完整时先补。

### R2. 实测数据（自由日 + Liberty + LibertyStory + 蒙斯克 + 自制 mod + Void×2）

```text
依赖闭包 7 个 · 总冲突 9163 处
赢家：#5 kit_lotv_zeratul 拿下 7321 处

按表：CSound 3572 · CModel 555 · CUnit 477 · CConversation 255
      CButton 235 · CActorUnit 176 · CUpgrade 175 · CRequirement 167 …
```

**`kit_lotv_zeratul` 不是「一个单位包」，它是把整个游戏重做了一遍。**
连蒙斯克自己的 `CButton ArtilleryMengsk` / `CUnit ArmoryMengsk` 都被它盖掉。

### R3. 所以「调顺序」和「改名字」都不是解

| 方案 | 结果 |
|---|---|
| 自家 mod 排最后 | 模型对了 ✓，但**战役 F10 菜单没了**（235 个 `CButton` 被盖）、**合作技能没了**（它的旧 `CAbil*` 盖掉 StarCoop 的新版） |
| 自家 mod 排前面 | 菜单和技能正常 ✓，但**单位外观变了** |
| 重命名冲突 id | **9163 处** —— 不现实 |

**⇒ 结论：这个 mod 不能和战役图混用。它是「底座」，不是「插件」。**

### R4. 唯一可行的方向：**只抽需要的部分，做成独立带前缀的 mod**

不要整个 mod 一起装，而是把它**某个单位及其所需的 catalog 闭包**抽出来，
id 全部加前缀（如 `sqzZealot`），做成一个**几十个 id** 的小 mod。

**判据**：`dep-conflicts` 在这个小 mod 上应该报 **0 处冲突**。
它不是插件形态 —— 它和游戏自带的 id 完全没有交集。

> 这正是早期那个 8 MB 的 `zeratul-zealot-kit.SC2Mod` 干的事 —— 它当时是对的。
> 后来把它当成「垃圾残留」删掉、换成了完整 mod，问题就是从那里开始的。

### R5. 附带确认：找不到依赖时工具会报

闭包缺了 `Void.SC2Campaign` / `VoidStory.SC2Campaign`（自制 mod 自己的依赖）时，
工具会直接列出来 —— 闭包不完整时的冲突统计**不可信**，必须先补齐。

## S. 单单位链路分析：两个工具 + 两个负面结果

### S1. `unit-closure` —— 只看目标单位能走到的那一小撮

```bash
python tools/sc2cat.py unit-closure <地图> --search <依赖根> --unit <id> --within <自制mod相对路径>
```

它把自制 mod 的 catalog 建成 id 引用图，从起点做 BFS，列出**可达的 id** 以及
**其中哪些被别的依赖也定义**。

**引用属性不手写白名单**（那是猜）：统计每个属性名的取值里有多少是已定义的 id，
命中率 ≥60% 且样本 ≥5 的才算引用属性。跑出来 112 个。

### S2. 三个解析 bug

| Bug | 症状 | 修法 |
|---|---|---|
| 把所有引号记号当引用 | 闭包膨胀到 **9180 个 id**（≈ 全部冲突 9163），毫无区分度 | 只认属性里的值 |
| **把标签名当属性名** | `<AbilArray Link="stop"/>` 记成 `(AbilArray,"stop")` → **每个带 `id=` 的标签都命中** → 学出 328 个假引用属性 | 属性名前必须是空白 |
| **按 id 单键索引** | `ZeratulZealot` 既是 `CUnit` 又是 `CActorUnit`，后者顶掉前者 → **actor 那条链整个丢了**（模型正在那里） | 同 id **合并**两条链 |

### S3. 负面结果一：单位自己的链**不冲突**

```text
从 ZeratulZealot 出发可达 51 个 id
  CAbilAttack attack  ← 也被 #1 Liberty 定义
链路里 1 个 id 被别人也定义了
```

那唯一一条是**共用的 `attack` 能力**，本来就该用暴雪的 —— **不该改名**。
**⇒ 模型的差异不在单位自己的 id 链上。**

### S4. 负面结果二：资产路径**不冲突**

那个 `.m3` 引用的 27 张贴图，**mod 一张都没带**，全部来自游戏。逐个查 CASC：

```text
zealot_diffuse.dds        1 个包: liberty.sc2mod
zealot_specular.dds       1 个包: liberty.sc2mod
zealotelite_diff.dds      1 个包: liberty.sc2mod
zealotdreads_diffuse2.dds 1 个包: liberty.sc2mod
…
```

**每个路径只有一个包提供** —— 没有路径级冲突。
**⇒ 模型差异也不在资产路径上。**

### S5. 所以「调顺序改外观」的精确链路**仍未定位**

已排除：id 引用图 · 资产路径 · `GenericUnitStandard`（它一处都不冲突）· 贴图缺失 · `<Optimized/>`。

**没有第三个解释前不要动手改。** 下一步该做的是把两个顺序下的
**实际生效数据**摊开对比（需要游戏内或编辑器侧的证据），而不是继续猜。

## T. 定位成功 + 重命名解耦

### T1. 二分结果：元凶是 `StarCoop.SC2Mod`

四个包（地图内容相同，只差依赖表）：

| 包 | 依赖 | 模型 |
|---|---|---|
| P1 | Liberty×2 + kit | 对 |
| **P2** | P1 + **StarCoop** | **错** ← 元凶 |
| P3 | P1 + Void | 对 |
| P4 | P1 + 蒙斯克 | 错 |

蒙斯克只依赖 StarCoop 一条 —— 所以之前「加蒙斯克会错」的真实原因是 **StarCoop**。

### T2. 精确到 id

`dep-conflicts` 在 P2 配置上一跑就出来了：

```text
CActorUnit ZeratulZealot  被 2 个依赖定义 → 赢家是 #5 StarCoop.SC2Mod
```

**泽拉图本来就是暴雪的合作指挥官**，所以 StarCoop 里有一套 `ZeratulZealot` ✓ ——
和自制 kit 撞了。StarCoop 排后面就用它的（普通狂热者 actor）✓，kit 排后面就用 kit 的（精英模型）✓。

**同一条链上共 9 个冲突 id：**

```text
CAbilEffectInstant ZeratulZealotWhirlwind   CEffectTeleport   ZeratulZealotBlink
CActorAction      ZeratulZealotAttack       CEffectSet        ZeratulZealotBlinkSet
CActorModel       ZeratulZealotBlinkOut     CEffectModifyUnit ZeratulZealotBlinkHeal
CActorUnit        ZeratulZealot            CUpgrade          ZeratulZealotBlinkHeal
CBehaviorBuff     ZeratulZealotBlinkStun    CButton           ZealotZeratul / ZeratulZealotBlink
```

### T3. 早先为什么漏了它

| 漏在哪 | 原因 |
|---|---|
| 手工 grep StarCoop | 只查了 `actordata.xml` / `modeldata.xml`，这条在**别的文件**里 |
| `unit-closure` | 为了修「同 id 覆盖」把表名合并成 `CUnit+CActorUnit` ✗ —— 结果**匹配不上**别的依赖里的纯 `CActorUnit` |

**两条都是「修一个 bug 引出另一个」的典型。**

### T4. 修法：重命名解耦（不是改优先级）

```bash
python tools/sc2cat.py rename-id <自制mod> <地图…> --pair 旧id=新id --pair …
```

实测改了 **14 个文件 / 189 处**，9 个 id 全部加 `sqz` 前缀。

**为什么这样对**：两边各用各的 id，谁也不盖谁 ——
模型用自制 mod 那一份 ✓，F10 菜单和吸附技能用 StarCoop 的 ✓，**同时成立**。

而「把自家 mod 排最后」是让自家赢**全部** 7321 处冲突 ✗ —— 菜单和技能就是这么没的。

### T5. 客观判据（这条最重要）

```text
解耦前：总冲突 9163，其中狂热者链上 9 个 id 冲突
解耦后：总冲突 9163，狂热者链上 0 个
```

**总数没变** —— 因为只动了那一条链。这正是「最小改动」的证明，
不是「看着好了就行」。任何一次这样的修复都应该能给出这个对比。

## U. 改名要按**标识符边界**，不是按整值

### U1. 症状

用 `rename-id` 把 9 个 id 加前缀后，模型和 F10 菜单都对了 ✓，
但**命令卡上少了一个主动技能** ✗。

### U2. 根因：工具漏了两种真实写法

早先只替换「带引号的整值」`"旧id"` 和本地化键 `旧id=`。漏掉的是：

| 写法 | 例子 | 后果 |
|---|---|---|
| **复合值** | `AbilCmd="ZeratulZealotWhirlwind,Execute"` | **命令卡按钮指向旧 id → 按钮消失** |
| **点号限定** | `Terms="Abil.ZeratulZealotWhirlwind.TargetOn"` | actor 事件不触发 |
| 点号限定（行为） | `Terms="Behavior.ZeratulZealotBlinkStun.On"` | 同上 |

改完残留 **392 处**旧 id，其中真引用约 8 处。

### U3. 正确规则：前后不是 `[A-Za-z0-9_]` 才算一个完整 id

一条规则覆盖全部三种写法，而且不误伤别的 id：

```text
id="X"                          前后引号     → 改
AbilCmd="X,Execute"             引号+逗号    → 改
Terms="Abil.X.TargetOn"         点号         → 改
DefaultButtonFace="ResearchX"   前面是字母   → 不改（那是另一个 id）
```

### U4. 客观验收：引用完整性检查

改完必须跑一遍「旧的 id 还有没有漏的」——判据是**前后非标识符**且**未加新前缀**：

```text
漏掉的引用总数: 0
```

**这一条是硬判据。** 改名从来没有「看着对了」这回事 —— 漏一处就是一处断链，
而断链在游戏里的表现可能隔几个界面才显形（命令卡按钮、actor 特效、升级图标）。

### U5. 教训

**改名的本质是重写一张图的所有边。** 边的「写法」不唯一（整值 / 复合值 / 点号限定 / 本地化键），
只处理其中一种，剩下的就是静默断链。工具必须**把边的写法列全并逐个覆盖**，
再用**独立的检查**确认没有残留 —— 两边都做完才算完成。

## V. 引用写法的完整清单

### V1. 改名要覆盖的**六类**引用写法

9 个 id 改名后，旧 id 仍有 **70 处**存活，逐类如下：

| # | 写法 | 处数 | 漏了会怎样 |
|---|---|---|---|
| 1 | `AbilCmd="ID,Command"` | 1 | **命令卡按钮消失**（就是「虚空飓风」没了） |
| 2 | `Terms="Kind.ID.Event"` | 8 | actor 事件不触发 |
| 3 | Triggers 里**不带引号**的 `<Value>ID</Value>` | 10 | 地图触发器指向别人的单位 |
| 4 | `Reference="Table,ID,Field"` | 11 | 图标/字段引用断 |
| 5 | 本地化值里的 `<d ref="Table,ID,Field"/>` | 19 | 技能数值引用断 |
| 6 | `PreloadAssetDB.txt` 的 `id=` 键 | 21 | 预载失效 |

另有：`PreloadAssetDB` 的逗号列表（`Unit=`/`Effect=`/`Model=`/`Button=`）、
本地化键 `ID\Field=`（反斜杠两段）、`Table/ID` 全限定、`UserData` 的 `GameLink=`。

用「标识符边界」规则重做后，**这六类全部覆盖**（两套独立检查都为 0）。

### V2. 裸「全 token 替换」**不能**用

反例：`DocumentInfo` 的
`<Value>bnet:Void (Campaign)/0.0/999,file:Campaigns/Void.SC2Campaign</Value>`
和 Triggers 的 `<Value>ID</Value>` **形状完全一样**，但**绝对不能动**。

⇒ 必须**按上下文分类**替换，并维护一份**拒绝改写名单**
（`DocumentInfo`/`DocumentHeader`、asset 路径、`index=`、`##macro##`、Bank 名、Triggers 的 `Id=`/`Library=`）。

### V3. 引用完整性检查：**守恒**比「悬空」管用

- 裸「引号里的都是引用」→ **1,698,760** 个候选（就是 S2 第 1 条那个坑）；加学习门槛后降到 4335
- 纯「悬空判定」**报不出**这次的 bug：改名后 `ZeratulZealotWhirlwind` 仍被 StarCoop 定义着
- **真正管用的是引用数守恒**：`after_old == 0` 且 `after_new >= before_old`
  —— **不依赖闭包是否完整**。

```text
实测对 9 个 id 全部报 BROKEN（如 ZeratulZealot before=73 afterOld=22 afterNew=78）
一网打尽 70 处泄漏。
```

### V4. 工具链两个实测 bug

| Bug | 影响 | 状态 |
|---|---|---|
| 定位定义时自己拼 `<{kind} id="{id}"`，要求 id 是**第一个**属性 | kit 里 **92 条** `id=` 非首位的定义被整个跳过 → 链路不全 | ✅ 已修（逐个候选取表名匹配的那处） |
| 改名器不懂复合值，而分析侧的闭包早就 `split(',')` | 分析器懂、改写器不懂 → 直接导致 70 处泄漏 | ✅ 已修（改成标识符边界规则） |

### V5. 映射表：加依赖不用重推链路

工作目录下的 `sc2cat-rename-map.tsv` —— 一行一个 id：`old_id / new_id / table / dependency / status`。
**加新依赖 = 加行 + apply + check**，不用重推整改链路。
`dependency` 列是审计线索（这处改名是为了躲谁），`status` 列可批量重跑 `todo` 行。

```bash
python tools/sc2cat.py rename-map --add 旧id=新id --table CUnit --why StarCoop.SC2Mod
python tools/sc2cat.py rename-map
python tools/sc2cat.py ref-check --baseline <原始> --current <改后>
```

### V6. 全量重命名 9163：**原位不可行**（维持 R4）

卡点不是数量，是非 catalog 耦合面：`PreloadAssetDB.txt`（按 id 建索引）、`Preload.xml`、
`Assets/`（135 dds / 39 m3 / 5 tga）、`UI/*.SC2Layout`（31 个）、`DocumentInfo`、`BankList.xml`。

**⇒ 只抽几十个 id 做成独立带前缀的包**，不要原位改 9163。
