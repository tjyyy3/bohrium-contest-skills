---
name: local-edit-version-protection
description: 在指定历史版本上局部修改科研插图的颜色、材质、形状或素材，保护非目标像素和已确认修改，生成真实前后对照、修改记录与案例要求的结果文件。
---

# 好任务

适用于 G03 单轮或连续局部修改。每一轮先确认底图、目标对象、参考素材、允许边界、明确保护项和须继承的成果。仅执行案例授权的改动，不复原不存在的实验细节，不处理成组文字翻译或排版。输出必须是真实图稿和可核对的记录。

# 好作品

**先读合同和材料。** 在 /app/work 工作，读取 /input/case.json、指定的 task.md、能力范围、版本清单及可用的 environment/resources.yaml。逐项列出输出字段、值、类型、路径和限制。按环境核实工具与预算，参考上限为 64 次请求、900 秒。以下命令从工作目录调用挂载的脚本，示例采用公开 G03-R02 的文件名，实际路径服从案例。

```bash
T=/skills/weekly-skill/scripts/g03_tools.py
python -B -X utf8 "$T" inspect /input/case.json --input-root /input --out /app/work
python -B -X utf8 "$T" versions /input/versions.json --task /input/task.md --input-root /input
```

检查 found、problems、实际字节数与摘要。材料缺失、校验失败先查清，不把其他同名文件当底图。阅读任务全文，按本轮明确指定的版本选取，版本清单的 specified 次之。current、文件名、提及顺序和最后一项都不能独立证明指定版本。核对 parent、confirmed、modifications 和画面。多轮文字、否定句或脚本不识别的结构需人工逐条解析。有明确依据时用 `--select ID` 指定本轮，记录冲突和选择理由。没有版本列表时依任务核对文件与版本的明确映射，不猜测缺失关系。

在工作区记下每轮版本号、父版路径和 SHA-256、目标及其视觉验收条件、保护项和掩膜依据。先在原尺寸上检查全图和局部。坐标从左上起，框为整数半开区间。默认保护所有非目标内容。把文字、箭头、线条、背景、其他图例与历史成果从可编辑像素中扣除，详见 [版本与掩膜](reference/version-and-mask-guide.md)。

**制作补丁。** 按案例要求调用可用的生图模型，使用 [局部编辑提示](reference/edit-prompts.md)。把选中版本的局部上下文与相应参考裁片交给模型，要求在相同视角、光照、尺度和纹理方向下仅改目标。材质替换保留轮廓与光影，形状替换同时处理旧轮廓残留和新边缘，缺少被遮挡的实验信息时不得虚构。对齐后裁回目标框。对精确素材或纯色且案例允许直接合成的情形可用原始参考裁片或填色。没有可用模型时如实记录，不能把脚本合成说成模型调用。

**写入独立版本。** 图像命令依赖 Pillow、NumPy。下面变量由本轮计划给出。BASE 为只读父版，SHA 为已核过的摘要，BOX 为 x0,y0,x1,y1，PATCH 为等尺寸补丁，MASK 为整图二值允许掩膜。新文件和回执不得重名。

```bash
python -B -X utf8 "$T" edit "$BASE" /app/work/r1.png --base-sha256 "$SHA" \
  --region "$BOX" --source "$PATCH" --allow-mask "$MASK" --receipt /app/work/r1.json
```

纯色可把 --source 参数换成 `--fill '#3377aa'`。先核对工具输出和图稿，确认后独立记录 receipt.sha256。下一轮沿用指定父版的回执和摘要，重新指定目标与保护项，例如

```bash
python -B -X utf8 "$T" edit /app/work/r1.png /app/work/r2.png --history /app/work/r1.json \
  --history-sha256 "$R1_HASH" --region "$BOX2" --allow-mask "$MASK2" \
  --source "$PATCH2" --receipt /app/work/r2.json
```

每次续编均重放前序操作并锁定先前有效掩膜。对输入已有的历史修改须另外标定保护范围。回退时选指定旧父版与对应回执，另起新路径，保留原分支。若本轮明确要求重改已锁区域，先复核旧链，以已验证父图新开一条链，单独锁定仍应保留的内容，记录两链衔接和授权范围。禁止为通过检查自行放宽保护范围。

# 好效果

1. 检查每轮 ok、protected_ok、metadata_unchanged 均为真，visible_pixels_inside 大于零，changed_pixels_outside 为零。再放大核对目标是否正确、边缘有无残影或跳色、文字逐字一致、图例与科学含义匹配。数字不能证明语义或自然融合。失败则从已确认父图重做，不沿用失败图。
2. 将已验收末版逐字节复制到案例要求的输出路径，保留工作区的父图、补丁、掩膜和回执。下面以末轮直接父版 BEFORE 对照，LOG 为末版回执，HASH 为其已记录摘要。若要求整链首尾对照，BEFORE 改为链首底图，并在 compare、result、check 三处都加 --from-root。
3. 在 /app/output/changes.md 写明每轮版本依据、继承项、目标、素材来源和方法、保护范围、实际内外改动数、人工观察及限制。对照图左为修改前、右为修改后。命令按顺序执行，任一失败即停止交付。

```bash
O=/app/output
C=/input/case.json
python -B -X utf8 "$T" compare "$BEFORE" "$O/figure.png" --history "$LOG" --history-sha256 "$HASH" --out "$O/before_after.png"
python -B -X utf8 "$T" result "$C" "$O" --base "$BEFORE" --history "$LOG" --history-sha256 "$HASH"
python -B -X utf8 "$T" check "$O" "$C" --base "$BEFORE" --history "$LOG" --history-sha256 "$HASH"
```

result 验证产物后新建 /app/output/result.json，含原 case_id 和全部契约路径字段。check 重新读取结果并逐字段、逐像素核验。仅交付案例要求的文件。单轮无回执可用 --mask 加原有掩膜参数代替历史参数，不能据此证明编辑来源。脚本面向 figure、comparison、changes 路径契约和静态 PNG 输出。其他结构须按实际合同单独实现并验证。不得虚报成功。
