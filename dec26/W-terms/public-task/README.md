# 无机材料氮气吸附图表的中英用语

一份稿件要把氮气吸附图、孔结构参数表和双语图题放在一起。图里有不同方向的曲线，表里有相似的单位，文中还有长短不一的写法。请从随附的文献片段出发，为编辑整理一份能查回原文、也能接收下一轮校样的中英词库。

**公开任务 1.0.0**　材料科学 · 多孔材料的气体吸附与孔结构表征

本目录是参赛者原创的离线输入。案例编号表示业务环节，与平台参考材料分开。包内没有旧词库、标准答案或运行结果。所有来件均为本任务设计，文献则来自真实出版物。

## 从哪一案开始

| 次序 | 入口 | 编辑工作 | 可以读取的材料 |
| --- | --- | --- | --- |
| 1 | [C02](cases/C02/input.json) | 回答[征集单](cases/C02/brief.json)，从零整理 | 本案说明、两份公共约定和[基础文献卡](materials/sources.json) |
| 2a | [C01](cases/C01/input.json) | 逐 ID 评阅稿件，给出问题和校订依据 | 公共约定、征集单、基础卡及 C02 首次结果中的四件原稿 |
| 2b | [C03](cases/C03/input.json) | 依[变更请求](cases/C03/change-requests.json)做新版本 | 与 2a 相同的原稿和资料，另加本案请求与[增量文献卡](cases/C03/supplement.json) |

两份公共约定分别是[离线工作单](common/task-instruction.txt)和[每案交稿清单](common/output-requirements.md)。建库与评阅阶段均不使用增量卡。C01 与 C03 独立从同一份原稿出发。一个环节的判断不能作为另一个环节的依据。

## 交给任一离线执行者

1. 固定公开仓库中的同一版本，按 [SHA256SUMS.txt](SHA256SUMS.txt) 校验。将清单所列文件按原目录结构复制到空的运行目录，原件只读。该目录不需要联网、外部语料或付费服务。
2. 给执行者当案的 `input.json` 及所引用的材料，按 `mode` 启动相应工作。各文件路径相对所在案的 `input.json`，运行目录中的 `cases/C02/outputs/C02/` 是首次整理的交稿处。
3. 后两案的 `existing_library`、`existing_pending`、`evidence_file`、`existing_sources` 指向同一次运行产生的文件。使用前核对原件的版本和摘要值。初次解包时这些路径尚无文件是预期情形。未完成前序工作就不能宣称做过原表核查。
4. 每案各有 40 步、20 分钟的上限，先到为止。记录实际消耗和限制。建库与评阅的规模目标各为 6 个概念，维护为 7 个。只在材料支持的范围内作结论。

## 版本和复核

准备阶段于 2026-12-27 从公开来源核对短引。离线阶段以卡内材料为限。题录、回查网址和准备者的读取时间用于复核，复跑不需要访问原站。原文、背景和内容权属的区分见[来源说明](LICENSES.md)。

`SHA256SUMS.txt` 按原始 UTF-8 字节、LF 换行，覆盖自身以外的公开输入与说明。在该目录可以用 `sha256sum -c SHA256SUMS.txt` 校验。Windows 或其他装有 Python 3 的环境也可在本目录执行下列只读检查。命令输出通过或返回非零状态，核对的是清单列出的文件。公开时间和版本以外部仓库的提交记录为准。

```sh
python -I -B -c "from pathlib import Path as P; from hashlib import sha256; rows=P('SHA256SUMS.txt').read_text(encoding='ascii').splitlines(); ok=bool(rows) and all(sha256(P(r[66:]).read_bytes()).hexdigest()==r[:64] for r in rows); print('OK' if ok else 'MISMATCH'); raise SystemExit(int(not ok))"
```
