# 科研资料整理与核对

## 好任务

下载目录里，两份同名论文可能相隔一次修订，另一份改过名的文件却与正式版逐字节相同。把“最终版”文件夹当作出版证据，可能让团队引用错误的实验编号。交接时要能找到原件、核对判断依据，并在归错类后恢复原路径。

## 好作品

按 `SKILL.md` 从原工单和授权目录开始。`python shelf.py build demo ../shelf-demo --apply` 可在合成资料上实际建库。`index.tsv` 并排展示工单标记、文件元数据、去向和未决项。`catalog.json` 留下字段出处、冲突值、哈希、来源和操作。原件保留，修订只交变动项和依据。`result.json` 由使用者或 Agent 依原问题和输出约定完成。换资料、检索、复核和回退见 README。

这里分别处理**同一份字节、同一项研究、同一条管理记录**。相同字节可以归为副本。相同 DOI 或标题只形成待比对的组。补充件引用的主文 DOI 单列。别名可定位到工单原键，但不能证明发表状态。搜索同时给出命中位置和不同字节内容数，便于追查一条结论是否反复引用了同一个文件。

## 好效果

以下是本地合成对照。用同一份 `demo/inbox` 的 7 个文件，逐对直接比较全部 21 对字节作为核验依据。基线按忽略大小写的完整文件名相同判副本，工具按 SHA-256 分组。

| 判为副本的依据 | 正确配对 | 误并 | 漏掉 |
|---|---:|---:|---:|
| 同名 | 0 | 1 | 1 |
| 本工具的字节分组 | 1 | 0 | 0 |

可在本目录用 Python 独立复核这组对照。

```python
from pathlib import Path
from itertools import combinations
files = sorted(p for p in Path("demo/inbox").rglob("*") if p.is_file())
for a, b in combinations(files, 2):
    same_name = a.name.casefold() == b.name.casefold()
    same_bytes = a.read_bytes() == b.read_bytes()
    if same_name or same_bytes:
        print(a, b, same_name, same_bytes)
```

再对照 `catalog.json` 中 `by=bytes` 的组。两份 `paper.md` 内容不同，改名副本 `also.md` 与其中一份相同。检索 `SKY-13` 得到两处正文、一份不同的字节内容。内部 `final` 只命中工单。冲突年份保留两个位置，缺少的原件未补造。重复执行复用 7 份，回退后 7 份逐字节相符。

另用本地合成文件试过损坏、加密和无文本层 PDF、DOCX、不同字段、目标已存在及副本被改动，读权限拒绝用模拟异常检验。小样本只检验这些行为，未运行平台案例、基础 Agent 或模型对照，不能推算真实库准确率或平台增益。
