"""Original miniature library. All people, works and identifiers are synthetic."""
from pathlib import Path
import json
import sys

# path, role for the example test, material
ITEMS = [
    ("incoming/final.txt", "preprint", """Title: Night maps of coastal algae
Authors: Lin Reed; Ira Shore
Year: 2022
Version: Preprint v2
DOI: 10.99999/demo-pre
Abstract: Satellite imagery of algae in coastal waters.
Keywords: algae; remote sensing"""),
    ("press/final.txt", "article", """Title: Night maps of coastal algae
Authors: Lin Reed; Ira Shore
Published: 2023
Journal: Synthetic Tide
Version: Version of Record
DOI: https://doi.org/10.99999/demo-paper
Keywords: remote sensing; algae
Methods: spectral imaging
References
Other work. 10.99999/ref-only"""),
    ("press/appendix.md", "supplement", """# Supplementary information
Supplement to: Night maps of coastal algae
Parent DOI: 10.99999/demo-paper
Table S1. Algae, site names and units."""),
    ("new/final.txt", "revision", """Title: Night maps of coastal algae
Authors: Lin Reed; Ira Shore
Year: 2023
Version: Revised manuscript R3
DOI: 10.99999/demo-paper
Abstract: Recomputed uncertainty for satellite data."""),
    ("lab/论文.csv", "dataset", "site,algae_count,unit\nN1,41,cells\nN2,20,cells\n"),
    ("inbox/结果.md", "thesis", """题名：河口藻类的遥感监测
作者：周岸
学位年度：2021
文献类型：硕士学位论文
关键词：藻类、遥感
摘要：利用卫星影像测量水质。"""),
    ("inbox/preview.txt", "unknown", "Blue estuary\nCheck provenance before release.\n"),
    ("inbox/supplement.txt", "conference", """Title: Regional spectra
Author: E. Sand
Year: 2020
Type: Conference paper
Venue: Demo Workshop
Abstract: Not a preprint. No supplement was released."""),
    ("lab/README.md", "note", """# Curation note
Alias for press/final.txt: green-7
Use the published file for citation. Do not delete earlier versions."""),
    ("ambiguous.txt", "unknown", """Title: Pelagic transport
Version: Preprint
Version: Version of record
DOI: 10.99999/left
DOI: 10.99999/right"""),
]
ITEMS.append(("backup/paper.txt", "article", ITEMS[1][2]))


def build(root):
    root.mkdir(parents=True, exist_ok=False)
    for name, _, material in ITEMS:
        dst = root / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(material.encode("utf-8"))
    print(json.dumps({"input": root.name, "files": len(ITEMS)}))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
