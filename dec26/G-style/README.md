# 系列图的素材与风格统一

把每个科学角色绑定到一份可复用素材。原图只改指定位置，新图按同一套规则排版。交付的 SVG 保留文字、图标组与连线，配置收录素材本体、来源摘要、样式和每次出现的位置。面向 AI 的执行入口见 [SKILL.md](SKILL.md)，输入字段和边界见 [GUIDE.md](GUIDE.md)。

## 先看一组光学插图

在本目录用 Python 3.10+ 运行。选择一个空目录存放演示结果。

~~~sh
python -B demo.py ../optics-demo --svg-only
~~~

打开生成的 **index.html**。A 展示三阶段测量顺序。B 将已有原稿中的两个占位图替换为同系列部件，保留原有箭头、尺寸线和文字。C 直接读取前两张图的配置，用另一套输入字段画反向检查顺序。参数和图标都是为演示创作的合成材料，没有实验结论。

- SVG 演示只需 Python 和可读取的系统 TrueType 字体。默认寻找 DejaVu Sans、Liberation Sans 或 Arial。完整预览演示用另一个目录运行下条命令。
- PNG 路径需要 Pillow、fontTools 和一个可用的 SVG 后端。本地验证使用 PyMuPDF。也可指定 cairo 或 rsvg，需环境已具备对应工具。脚本不负责安装或联网。声明完整 JSON Schema 时需 jsonschema。
- 页面下方列出本次实际拦截的错误。可打开 trials 里的错误输入，对照原始输入和 controls.json。网页显示本机字体，默认 PNG 路径使用构建时的字形。完整演示另在 tiles.json 中逐个记录图标框、实际墨迹范围和相对同素材首次出现的像素差。

~~~sh
python -B demo.py ../optics-full --backend fitz
~~~

## 用自己的图

复制 [example/pair.json](example/pair.json) 到工作目录，替换图稿、素材路径、角色、样式、节点和本案输出绑定。相对输入路径从该 JSON 所在目录解析。以下命令直接运行包内样例。新增或替换时保留旧配置，写到新的输出目录。

~~~sh
python -B series.py scan example/pair.json example/original.svg
python -B series.py build example/pair.json --out ../pair
python -B series.py check example/pair.json --out ../pair
python -B series.py build example/extend.json --reuse ../pair/mapping.json --out ../next
python -B series.py check example/extend.json --reuse ../pair/mapping.json --out ../next
~~~

打开 pair/figures/path.svg 或 reference.svg，选中标签和对象组分别编辑。对照预览检查朝向、色值、标签和样式。要长期保持一致，请将变更写回计划并重新生成。配置中包含素材本体，传播前核对授权。

## 使用范围

清楚给出原文、对象、参考和方向的科研图适用。线性流程和可定位 SVG 有脚本支持。复杂原稿用原生工具保留几何，生图或位图重绘由运行环境中的实际工具完成。无法从外观推断缺失的科学数据、辨明模糊的对象身份或替用户批准参考样式。包内没有预生成的案例答案。
