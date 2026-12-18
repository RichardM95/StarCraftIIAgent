# 从参考原图到命令卡小图

以下命令从工作区根目录执行。示例中的文件名用本次资料目录实际路径替换。素材、提示词和样稿保留在项目本地。查询只需 Python，图板需 Pillow 10.1 或更新版本，DXT5 写入示例使用 Pillow 12。

## 按功能和系列选图

```powershell
$s = "skills/sc2-icon-art/scripts"
python "$s/icon_references.py" search --group Purifier --category ability --query shield
```

用 `--group` 指定分包，`--category` 选 ability、upgrade、unit、building 等清单类别，`--query` 匹配 ID 或文件名，默认显示前 12 项，可用 `--limit` 调整。文件名只用于召回。看不到同类时放宽关键词，再从[图板](icon-library/index.md)目视找同类材质。主参考选同系列内结构与用途最接近的一枚，避免相同内容的换名副本占多个参考位。

用 [官方素材入口](../../sc2-official-assets/SKILL.md) 的 `sc2_official_assets_search` 查 Button，再用 `sc2_official_assets_explain` 核实组件与 Icon。对照实际资源提供者和覆盖链。索引里的记录不能替代 DDS。以守护者之盾为例，按[原生读取流程](../../../wiki/reference/official-casc-cache.md)将文件写到本次新路径。

```powershell
python tools/sc2-official-cache.py extract --asset mods/liberty.sc2mod/base.sc2assets/assets/textures/btn-ability-protoss-shieldbattery-color.dds --output GuardianShield.dds --ui-language zh-CN
python "$s/icon_references.py" prepare Purifier-018 Purifier-008 Purifier-007 GuardianShield.dds --output shield-refs
```

`prepare` 接收清单 ID 或本地路径，查验库内哈希，按输入顺序在新目录写独立的原尺寸无标签 PNG。查看这些图，再传给绘图工具。记录官方构建、组件、虚拟路径、哈希及实际传图顺序。只把选定图交给绘图工具，避免把图板文字或其他按钮带进画面。

## 先看底稿再决定画法

先从项目资料中的已认可版本和否决原因找线索。区分重绘前原图、模组现用、待审候选、用户认可和正式接入。用户指着对照图说“原版”时按所在列、图像内容和哈希对齐。认可一个方案不代表已授权替换。只剩格式问题时复用图面，按消费位置分开导出。

先挑 6–12 个有效候选。把当前和依赖中的实际纹理、已核实的官方素材作为本地组，可与多个分包并排。先查同机制，再换主体、材质同义词，结果太少先撤掉种族过滤。筛选结果仅用于目视选图，图板不要传给生成器。

```powershell
python skills/sc2-icon-art/scripts/icon_references.py shortlist --group Webby --group Golden --category upgrade --race zerg --query plating --query carapace --limit 6 --output screen
```

- 新目录包含 `shortlist.png` 与 `sources.json`。重复参数同类取并集、各类取交集。分包用 `--group`，用途用清单类别 `--category`，`--race` 仅匹配文件名中独立英文词，`--query` 匹配 ID 或文件名。隐含种族、角色、功能和构图仍需看原图确认。
- `--item` 可重复指定本地文件或库 ID，单列为 Local 组，按图板编号定位路径。只给本地组时不额外搜库。每组上限默认 12；解码后相同尺寸与 RGBA 的素材只展示一次，先列本地组。需要跨组比较时可显式加 `--group all`。
- 可附 `--history 项目资料/同主题/decisions.json`，见[制作记录](identity-review.md)。同时用 `--item` 传入要复查的历史图。已认可内容在组内优先并标绿，否决内容按像素指纹过滤。按时间顺序提供记录，同图以最后一次明确决定为准。改过尺寸或重新压缩的图仍要人工核对否决原因。不要拿另一职业或另一用途的决定全局封禁共用图。

## 制作描述模板

按实际参考填写，删掉不适用的字段。每张只分配一个清楚的任务，按真实传图顺序留档。不要给全部图标预填“高对比、厚涂、锐利切面、低分辨率”等风格词。

**改造**。图 1 是要改的原图。逐项列出保持不变的轮廓、朝向、主体比例、暗缝、配色范围和背景。只把【部位】改成【属性变化】，在【接触点】增加【必要效果】。图 2 校准同族或同款变体，官方参考核对具体形态。能保留的像素优先直接复用。在小图中找不到要改的部位，或必须推翻主构图才能成立时，重新选底稿或转原创。

**增强或高清化**。先传对应身份或同款原图。强调“谁”时保留主体层，允许变化的部分单独列出。高清化先找同款高可信素材，只恢复可证实的细节。相近同族角色可校准眼位、口器和肩颈的关系，个人冠甲、面甲与配色仍按身份图。禁止取另一角色的面部直接替换。

**原创**。图 1 选最贴近用途的 SCORE 同系列样本，借用材质、明暗分布、笔触和细节密度。构图从动作和结果推导，官方图校准取景。比如断联要在两个对象之间留可读断口；传递要区分源、接收方和方向。无需照搬参考物件。可用下列模板。

> 画一枚【显示位置和用途】图标。【主体】正在【动作】，从【轮廓、作用点与结果】读出含义。保留【身份特征】。图 1 决定【形体层次、材料、笔触、主色和最亮区域】。图 2 仅借用【局部结构】。官方图只校准【取景、主体占比、明暗间隔】。主体从【位置】延伸至【位置】，亮部【宽度和衰减】，暗部仍可见【结构】。原尺寸保留【材质细节】，缩至【实际像素】仍须辨认【关键形状】。图面内背景【具体处理】，画布四边【透明规格】。排除【与参考冲突的具体画法】。

以净化者护盾为例，Purifier-018 的两层波前具有亮前缘、渐暗带和清楚的负形。Purifier-008 提供半透明弧面。官方 GuardianShield 校准球冠取景。盾面保留沿曲率延伸、在亮侧聚集的连通纹路，受击点局部提亮。缩小后若只剩一条粗金边，优先恢复弧面内外层和盾纹。如果纹路糊成噪点，合并相邻支路，保留清晰主干。不要给所有派系套用这组光效。

## 透明区和检查

```powershell
python "$s/export_button.py" art.png candidate.dds --size 76 --full-art
python "$s/export_button.py" padded.png alternate.dds --size 152 --crop 12 12 128
python "$s/check_dxt5_icon.py" --size 76 --command-card candidate.dds
python "$s/check_dxt5_icon.py" --size 76 --margin 6 --white-rgb menu.dds
python "$s/icon_references.py" compare Purifier-018 GuardianShield.dds candidate.dds --size 48 --output review.png
python "$s/icon_references.py" compare candidate.dds Purifier-018 GuardianShield.dds --size 48 --blind --output numbered.png
```

- 仅未留边的方形图面用 `--full-art`。已有边距时先目视核准位置，用 `--crop 左 上 边长` 指定原稿像素中的完整图面。透明区的零星噪点可能让自动包围盒失真。输出独立新文件。只给已有明暗 Alpha 蒙版的种族着色图加 `--white-rgb`，该选项会把全部 RGB 设成白色。
- 检查器输出左、上、右、下四侧最小全透明距离。比要求多时回看主体占比，排除重复留边。导出器只适用于单层传统 DXT5。若格式或回读失败，停止替换。
- 图板从上到下为原尺寸、深浅底实际尺寸和最近邻观察图。用 `--blind` 隐去标签，先描述主体和动作，再对照预期。诊断底色不能代替 UI 截图。只把有观察记录的状态列为实机通过。
