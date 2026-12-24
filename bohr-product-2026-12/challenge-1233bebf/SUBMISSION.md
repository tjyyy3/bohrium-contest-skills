## 好任务

本 Skill 用于修改已有的科研流程图、框架图和机制图。输入包括原图、节点与正确关系清单、方向及含义、目标版面和允许修改范围。交付物是实际修改后的图片、修改说明，以及包含 case_id 和案例要求字段的 result.json。

一条画反的汇聚边会改变读者对作用对象的理解。换版时同一条线还可能因文字遮盖或端点靠得过近而被误读。因此要同时核对关系和最终图面。正确关系须由输入给出，不推断新机制，不擅自删减、合并或改写科学内容。

## 好作品

入口 SKILL.md 指导执行者查看原图与任务要求，核对节点和关系，调用图像模型分轮纠错与重排，再从导出图片独立反查。reference/relations-guide.md 说明端点、符号和歧义处理，reference/image-edit-prompts.md 提供局部修订与换版模板。

在挂载目录下使用 Python 3.11+ 运行 `python -B -X utf8 scripts/g02_tools.py inspect /input/case.json --input-root /input --out /app/work`。随后按入口说明把本例关系路径传给 relations，先出表，再按需选择 horizontal 或 vertical 生成辅助草图。图像检查和绘图使用 Pillow，绘图需可用字体。

- scripts/contracts.py 读取契约、核对路径和图像。result 预览字段，明确加 --write 才会在必填值已知且文件检查通过时新建结果文件。
- scripts/relations.py 整理节点和多重边。错误行需对照原文处理。scripts/geometry.py 分层、分配边界端口并绕开节点。scripts/render.py 测量文字并绘制 PNG 和 SVG 草图。
- scripts/g02_tools.py 的 check 检查结果字段、文件和可选画布方向。提供独立转录的 --observed 时还比较节点、边、方向、标签及出现次数。执行者另行核对原图风格、修改边界及所有可见标记。

## 好效果

核对了公开清单与 G02-R01 的 case.json 哈希。inspect 如实报告公开目录缺少原图、关系文件、任务文件和能力范围文件。result 预览读取到 figure 对应 figure.png、changes 对应 changes.md。公开数据未提供实际改图素材。

本地运行 `python -B -X utf8 tests/selftest.py`，20 项测试通过。自备样例覆盖中英文节点、反向汇聚、双向与抑制、平行边、自环、反馈、跨层绕行、孤立节点、长标签、换行与横竖版。对 2、3、6、9 路单中心汇入和发散样例，几何测试未发现交叉。三对三全连接样例仍有交叉，测试核对了实际相交位置与报告的一致性。另验证了错字段、伪造文件头、损坏或空白图、缺文件及等数量错边等反例。

这些结果仅覆盖本地脚本与合成图。未运行隐藏案例或验证真实生图模型的改图质量。复杂图仍可能需要人工调整线路、文字和图例。结构草图不能自动复原原图样式，文件检查无法判定图片中的科学关系。
