# 论文 LaTeX 定点修复

一篇分成多个文件的稿件，补好表格路径后可以生成 PDF，正文却还写着 `Table ??` 和 `[?]`。这个 Skill 帮作者找到实际调用行、核实引用目标、只改确认过的参数，再检查构建是否真的收敛。适合投稿前排错、迁移稿件和合并协作者的修改。

## 一条命令看效果

在本目录打开终端。使用本机 Python 3.10+，若命令名为 `python3`，相应替换。目录名必须是新的。无需联网或安装脚本。

~~~sh
python -B scripts/demo.py try01 --build
~~~

没有 TeX 时用 `python -B scripts/demo.py try02`，可得到同样的三份可编辑源码和差异，状态为 `static_only`。第二种引擎和模板可用 `python -B scripts/demo.py try03 --build --engine xelatex --template report`。

**输入示例**为脚本内原创的合成稿，含主文件、方法与结果子稿、表格、BibTeX 数据库和临时生成的双点示意图。`parts/results.tex` 有三处错误。先核实错写的 `tabs/readings` 对应 `tables/readings.tex`，再核对 `tab:delat` 与 `GridNtoe` 分别对应表格标签和书目键。注释中的同名文本应保留。

**示意输出**来自本地合成演示，实际页码、日志行和字体随环境变化。

~~~text
original exits [1] failed absent
path-only exits [0, 0, 0, 0] needs_review inspect
fixed exits [0, 0, 0, 0] logs_converged matches
verified_example
~~~

1. 打开 `try01/delta.json`，查看从原稿到终稿的三行改动和五个字节相同的文件。`try01/fixed/paper.tex` 是可继续编辑的主稿。
2. 对照 `try01/build/path-only/paper.pdf` 与 `try01/build/fixed/paper.pdf` 第 2 页的表号、引文及数值。再看修复版书目页。`try01/summary.json` 汇总每一步的实测状态。
3. 在 `try01/build/fixed/step-4/proof.json` 核查 `labels`、`bibcite`、`recorded_inputs` 和 `stable`。首个错误在 `try01/build/original/step-1/proof.json`。日志只在本机产生。

## 用在自己的稿件

将本目录整体作为 Skill 加载，入口为 [SKILL.md](SKILL.md)。可以直接提出“检查多文件论文的标签与引用，保留模板、表格数值和原文，给出可编辑副本、逐行差异及尚未验证的事项”。也可独立使用下面的脚本。准备只含本稿必要资源的干净副本，原件只读。脚本把实际稿件视作文本。禁止执行用户材料中的 TeX、脚本、宏和构建配置。

以下命令接着上面的合成演示，实际使用时替换项目目录、相对入口及批准编号。完整阅读每份扫描结果，先修断开的文件依赖，再确认标签与书目。仅在实际源码支持某个目标时批准它。

~~~sh
python -B scripts/texmap.py scan try01/original --main paper.tex --out review1.json
python -B scripts/texmap.py patch try01/original --review review1.json --accept 1 --dest rev1 --out edit1.json
python -B scripts/texmap.py scan rev1 --main paper.tex --out review2.json
python -B scripts/texmap.py patch rev1 --review review2.json --accept 1,2 --dest rev2 --out edit2.json
python -B scripts/texmap.py delta try01/original rev2 --out changes.json
~~~

| 输出 | 看哪里 |
|---|---|
| `review1.json`、`review2.json` | `entry` 和 `dependencies` 给出入口及依赖边。`requirements` 为待核实的类、包、样式与字体。`issues` 列出问题，`review` 留给人工，`proposals` 含参数行列、候选与证据。 |
| `edit1.json`、`edit2.json` | `accepted` 为批准的修改，`diff` 是逐行对照，`after` 为新副本扫描。源码已改变、编号无效或目录已存在时拒绝执行。复扫后使用新的报告。 |
| `rev2/`、`changes.json` | 可编辑副本和总差异。`delta` 也可比较手动编辑前后的目录。检查数字、符号、改动的整行和新增删除文件，原文语义需人工判断。 |

**扫描没有候选时**，按 [修稿卡](references/repair.md) 在新副本手动改，并再次运行 `scan` 和 `delta`。缺图就列出图名、调用行和受影响图号。相似键多于一个时核对题注、正文、题名与作者。禁止猜补内容。构建历史可用 [只读核验步骤](references/build.md) 复核。

## 依赖、范围与维护

- 版本 1.0，所有随附脚本、文档和示例为本作品原创，无需下载模型、数据或宏包。静态检查和 `python -B scripts/selftest.py check01` 只用 Python 标准库。支持 UTF-8 及其 BOM。空参数会报告问题，部分嵌套或未闭合参数会转交人工。遇旧编码先根据原始元数据确认，在副本上无损转码并复核。行列均从 1 开始，路径以项目根为基准，分隔符用 `/`。省略 `--main` 仅适用于能唯一识别入口的情况。
- `--build` 仅编译内置合成例，需已有 TeX Live 及 pdflatex 或 xelatex、BibTeX、article 或 report、amsmath、booktabs、graphicx、plain.bst 及相关依赖。PDF 文本核对优先用可导入 `pymupdf` 的 PyMuPDF，也支持 PATH 中的 Poppler `pdftotext`。无需 latexmk 或 Biber。只有文本提取时须另外看图。缺少读器时状态为待核对。
- 扫描器是词法工具。它跳过常见注释、逐字环境与 `\verb`，支持常见 `\input`、`\include`、图形路径、单组键列表、BibTeX、直接 `\bibitem` 与基础 biblatex 声明。动态宏、嵌套参数、条件、跨文档引用、特殊编码、复杂图形搜索顺序或定制样式均可能漏报或误报。`no_literal_issue` 只说明本次扫描未发现字面错误。`review` 不能替代完整人工检查。
- 复制范围见 `scripts/texmap.py` 的 `COPY`。会复制目录内所有白名单资源，包括未引用的同类文件。隐藏项、生成物和不支持的扩展名可能被排除。先清点实际源树，检查 `omitted`，尤其是作者提供的唯一 .bbl、自定义数据和授权字体。按实际需要单独保留这些合法依赖。发现符号链接会停止，越界引用只报告、不跟随。不要公开未脱敏的工程或本地日志。
- `scan`、`patch`、`delta` 和 `proof.py` 的退出码 0 表示报告已生成，结论在报告内。`demo.py` 的 0 表示请求的演示完成，1 表示尚需核对，2 表示阻塞或参数错误。所有输出用新目录或新文件。新增语法时，先在 `selftest.py` 加入最小失败片段，再复跑测试和演示。
- [作品说明及实测边界](SUBMISSION.md) 记录设计取舍与本地结果。[构建核验](references/build.md) 附案例字段检查、环境记录和交付清单。
