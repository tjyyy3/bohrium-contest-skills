# 从原案到图稿

## 输入适配

[小样](example/pair.json) 给出脚本能直接处理的计划。若原始字段不同，在工作目录另写 plan.json。读原案全部字段和附件，将各项要求分别落到计划、局改底图或独立检查中。原案无需改动。scan 只清点顶层结构和简单 SVG 的直接属性，不能代替阅读原文、CSS 或参考图。

例如原案中记录了一个对象和测量注记。

~~~json
{
  "case_id": "one-source",
  "instrument": {"caption": "Emission", "value": "1.5 mW"},
  "output_contract": {"required_fields": ["case_id", "files", "recipe"]}
}
~~~

在存放 lamp.svg 的目录构建如下计划，将 value 直接传给可编辑注记。这里的角色和颜色仅用于这份自备示例。

~~~json
{
  "case_id": "one-source",
  "assets": {"emitter": {"file": "lamp.svg", "origin": "authored"}},
  "mapping": {"source": "emitter"},
  "style_file": "",
  "recipe": "library.json",
  "formats": ["svg"],
  "figures": [{
    "id": "light", "direction": "lr", "count": 1,
    "nodes": [{"id": "first", "role": "source",
      "label": {"$input": "/instrument/caption"},
      "detail": {"$input": "/instrument/value"}}]
  }],
  "result": {"files": "@svg", "recipe": "@recipe"}
}
~~~

用 build 和 check，均传入 plan.json、--case 原案路径和 --out 空的结果目录或上一步的构建目录。指针按 JSON Pointer 取值，数组从 0 开始。也可在计划顶层写 **lock_fields**，例如下项要求人工录入的单位与数值也必须精确相等。

~~~json
{"lock_fields":{"/figures/0/nodes/0/detail":"/instrument/value"}}
~~~

指针选错仍会取到错误内容。用原始图稿独立复核绑定。PDF、截图和正文中的数值逐项对照原件，不用 OCR 推测模糊字符。科学照片、谱线、比例尺等保持原数据及坐标关系。

## 可编辑图稿

| 位置 | 约定 |
|---|---|
| assets | 素材 ID 到文件规格，或含 id、file 的列表。file 可以是独立 SVG、正向 PNG 或 JPEG。origin 为 provided、authored 或 generated。生成素材需在 evidence 简述真实工具、来源与操作。可提供 sha256 核对原件。 |
| mapping | 角色到素材 ID 的字典，或含 role、asset_id 的列表。一个角色使用同一个版本。确有不同状态时分别命名角色并记录依据。 |
| figures | 也读 figure_specs、drawings 或 diagrams。每图有唯一 id 或 figure_id。figure_count 约束全套图数，count 约束本图节点数，counts 按素材 ID 指定本图出现次数，可为 0。顶层 asset_counts 和 role_counts 可分别核对全套素材与角色出现次数。 |
| nodes | 也读 stages、steps 或 objects。按科学顺序列 id、role、label。可用 stage_id、node_id、object_type、text 和显式 asset_id。确实没有文字的对象用 unlabeled 为 true。 |
| direction | lr、rl、tb、bt 分别表示向右、向左、向下、向上。支持 layout.orientation 的 horizontal、vertical 和英文全称。非线性原图用 free，独立核对拓扑。 |
| 新图 | 可设 title、canvas 两个尺寸和节点 detail。只有显式 connect 为 true 才顺序相连，或用 edges 数组逐条给 from、to 和可选 label。仅支持相邻的正向边。数值与常见单位整体换行。复杂量纲、特殊空格和长标签用 breaks 指定若干串，拼接值必须等于 label。 |
| 已有图 | source 指向原 SVG。节点 target 为独立旧图标的 XML id，box 为其父坐标系中的 x、y、宽、高。替换整个旧图标及其局部变换，等比居中。新增对象显式用 insert 为 true，box 按根坐标。label_id 指向保留的 text。protect 是不可改元素 ID 列表。 |
| 文件 | svg 和 png 指定输出相对路径。默认 figures/图ID.svg 和同名 PNG。formats 或单图 required_outputs 可只含 svg。recipe 默认 mapping.json，style_file 默认同目录 style.json，设为空串时合并为一个配置。 |

保持原稿页面尺寸与 viewBox。目标是图标本身，避免选中带文字的外层组或被其他元素引用的母版。多分支、网格、曲线和固定位置图先在工作副本上标明允许改动的槽位 ID，再用 source。脚本不接受外链、脚本、复杂样式块或隐含字体替换。含 CSS 的图先在原生工具中展开计算样式并比对，复杂效果由原生工具导出。

## 样式与素材版本

- style.palette 用六位十六进制色，包含 paper、ink、muted、line，可增补语义色。给定颜色优先。按对象或源图的 paint 指定元素 ID 到属性的映射。例如小样将滤片的 glass 部件填为 $glass，其他部件原样保留。可设 fill、stroke、stroke-width、stroke-linecap、stroke-linejoin，源文字还支持 font-size 与 font-family 的 $font。参考位图只从稳定实色区采样，避开抗锯齿和压缩噪声。
- font 按顺序列允许的字体，若明确指定一种，只列这一种。可重复传 --font 指定本地字体文件。size、small、heading 是正文、注记、标题字号，icon、gap、margin、label_width 为图标框边长、间距、留白、标签宽度，stroke 控制新连线，均用 SVG 用户单位。scale 只改变预览采样倍率。源图 normalize_text 仅在允许统一全部简单文字时打开，另用 paint 恢复标题和注记层级。
- 映射文件存有源文件 SHA-256、可放置的独立 SVG 内容与其摘要、角色和各图实例。位图以嵌入图像保存，像素不能当矢量路径编辑。--reuse 指向上次的映射文件，读取相邻样式或内联样式。新增图无需再复制相同素材。若获准更新已锁定的画法，另建版本并重建受影响图，保留原批准版。按同一比例核对图标视觉大小及细线可读性。
- 位图整图处理先锁定科学内容区域。用实际可用的编辑工具和原图做区域编辑，限制重绘范围，核对非目标区像素、图例和定量特征。可编辑交付要将文字和图标分层，不能只把整幅图塞进 SVG。没有适用工具或输入不清楚时说明具体缺口。

## 结果与检查

result 是逐案填写的对象模板。脚本从原案补入 case_id。可用 @figures 取得由 id、svg、可选 png 构成的对象列表，@svg 和 @png 得到路径数组，@style 和 @recipe 取得对应配置路径，@mapping 和 @instances 取实际映射及实例。任意其他结构按原案逐字段给出。必须先读本案约定，禁止猜字段、杜撰调用或用空文件填充。未给模板只生成图和配置，需完成后续交付。

check 使用相同的输入、字体、参数和渲染器重建，逐字节比较文件，检查多余文件。命名字段合同只检查可识别的字段、类型和枚举，完整的本地 JSON Schema 使用 jsonschema。文字约束、其他合同结构及路径含义需人工核验。画布与碰撞检查覆盖简单文字墨迹和图标占位框。源图继承变换、富文本、边线、实际字形塑形及复杂遮挡不保证自动检出。预览模式会单独探测素材的越界和空白，SVG 单独交付时另看素材边界。审阅报告中的 review、unmeasured 和源图保留项。

若案例要求其他格式、复杂图或原生排版，直接用允许的工具制作实际文件。另存可复用映射与样式，包含语义角色、每图位置、素材路径或本体、色值、字体、线型与版本。工作目录中写好完整的字段值 fields.json，运行下条命令。finish 检查可识别的结果字段以及常用扩展名的文件引用，不能替代图像质检。

~~~sh
python -B /skills/weekly-skill/series.py finish fields.json --case /input/case.json --out /app/output
~~~

本地默认先选 CairoSVG，其次 rsvg-convert，最后 PyMuPDF。--backend fitz 仅用于简单素材，不支持复杂裁剪、渐变等。--backend native 交给 CairoSVG 处理文字，需独立核对缺字和回退。复杂文字塑形、刻度密集的图、带公式的多级标注请保留原始编辑器及字体环境。目录检查失败后先诊断，再用新目录重新生成。
