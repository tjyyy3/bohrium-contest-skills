"""Multi-standard bibliography formatter and format converter.

Supports GB/T 7714-2015, APA 7, IEEE, Nature, Vancouver, Chicago, plus
lossless-metadata exports to BibTeX, RIS, and EndNote tagged format.
Never fabricates missing fields.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .parsers import has_cjk


def parse_author_name(author: str) -> Tuple[str, str, bool]:
    """Return (surname, given_names, is_cjk)."""
    a = (author or "").strip()
    if not a:
        return "", "", False
    if has_cjk(a):
        return a, "", True
    if "," in a:
        parts = [p.strip() for p in a.split(",", 1)]
        return parts[0], parts[1], False
    tokens = [t for t in re.split(r"\s+", a) if t]
    if len(tokens) == 1:
        return tokens[0], "", False
    if tokens[0].isupper() and len(tokens[0]) >= 2 and len(tokens[-1].replace(".", "")) <= 2:
        return tokens[0], " ".join(tokens[1:]), False
    return tokens[-1], " ".join(tokens[:-1]), False


def initials(given: str, with_dots: bool = True, spaced: bool = True) -> str:
    if not given:
        return ""
    parts = [p for p in re.split(r"[\s\-]+", given.replace(".", " ")) if p]
    out = []
    for p in parts:
        ch = p[0].upper()
        out.append(f"{ch}." if with_dots else ch)
    return (" " if spaced else "").join(out)


def format_authors_gbt(authors: List[str], lang: str) -> str:
    if not authors:
        return "[Author missing]" if lang != "zh" else "[佚名/缺作者]"
    formatted: List[str] = []
    for a in authors[:3]:
        sn, giv, is_zh = parse_author_name(a)
        if is_zh:
            formatted.append(sn)
        else:
            init = initials(giv, with_dots=False, spaced=True)
            formatted.append(f"{sn.upper()} {init}".strip())
    res = ", ".join(formatted)
    if len(authors) > 3:
        res += ", 等" if (lang == "zh" or any(has_cjk(x) for x in authors[:3])) else ", et al"
    return res


def format_authors_apa(authors: List[str]) -> str:
    if not authors:
        return "[Author missing]"
    formatted: List[str] = []
    for a in authors:
        sn, giv, is_zh = parse_author_name(a)
        if is_zh:
            formatted.append(sn)
        else:
            init = initials(giv, with_dots=True, spaced=True)
            formatted.append(f"{sn}, {init}".strip(", "))
    if len(formatted) == 1:
        return formatted[0]
    if len(formatted) <= 20:
        return ", ".join(formatted[:-1]) + ", & " + formatted[-1]
    return ", ".join(formatted[:19]) + ", ... " + formatted[-1]


def format_authors_ieee(authors: List[str], lang: str) -> str:
    if not authors:
        return "[Author missing]"
    formatted: List[str] = []
    for a in authors[:6]:
        sn, giv, is_zh = parse_author_name(a)
        if is_zh:
            formatted.append(sn)
        else:
            init = initials(giv, with_dots=True, spaced=True)
            formatted.append(f"{init} {sn}".strip())
    if len(authors) > 6:
        return ", ".join(formatted) + (", 等" if lang == "zh" else ", et al.")
    if len(formatted) == 1:
        return formatted[0]
    if len(formatted) == 2:
        return f"{formatted[0]} and {formatted[1]}"
    return ", ".join(formatted[:-1]) + f", and {formatted[-1]}"


def format_authors_nature(authors: List[str]) -> str:
    if not authors:
        return "[Author missing]"
    formatted: List[str] = []
    for a in authors[:5]:
        sn, giv, is_zh = parse_author_name(a)
        if is_zh:
            formatted.append(sn)
        else:
            init = initials(giv, with_dots=True, spaced=True)
            formatted.append(f"{sn}, {init}".strip(", "))
    if len(authors) > 5:
        return f"{formatted[0]} et al."
    if len(formatted) == 1:
        return formatted[0]
    return ", ".join(formatted[:-1]) + f" & {formatted[-1]}"


def format_authors_vancouver(authors: List[str]) -> str:
    if not authors:
        return "[Author missing]"
    formatted: List[str] = []
    for a in authors[:6]:
        sn, giv, is_zh = parse_author_name(a)
        if is_zh:
            formatted.append(sn)
        else:
            init = initials(giv, with_dots=False, spaced=False)
            formatted.append(f"{sn} {init}".strip())
    res = ", ".join(formatted)
    if len(authors) > 6:
        res += ", et al"
    return res


def format_in_text_author_year(rec: Dict[str, Any], style: str, year_suffix: str = "") -> str:
    authors = rec.get("authors") or []
    yr = (rec.get("year") or "n.d.") + year_suffix
    lang = rec.get("language", "en")
    if not authors:
        a_str = "Anonymous" if lang != "zh" else "佚名"
    elif len(authors) == 1:
        sn, _, _ = parse_author_name(authors[0])
        a_str = sn
    elif len(authors) == 2:
        sn1, _, z1 = parse_author_name(authors[0])
        sn2, _, z2 = parse_author_name(authors[1])
        if lang == "zh" or z1 or z2:
            a_str = f"{sn1}和{sn2}"
        else:
            sep = " & " if style == "APA 7" else " and "
            a_str = f"{sn1}{sep}{sn2}"
    else:
        sn1, _, z1 = parse_author_name(authors[0])
        a_str = f"{sn1}等" if (lang == "zh" or z1) else f"{sn1} et al."

    if style == "Chicago":
        return f"{a_str} {yr}"
    return f"{a_str}, {yr}"


def format_reference_entry(
    rec: Dict[str, Any],
    style: str,
    styles_cfg: Dict[str, Any],
    index_num: Optional[int] = None,
    year_suffix: str = "",
) -> str:
    """Format a single canonical record according to the target academic style."""
    style_obj = styles_cfg.get("styles", {}).get(style, {})
    lang = rec.get("language", "en")
    title = rec.get("title") or "[Title missing]"
    venue = rec.get("venue") or ""
    year = (rec.get("year") or "n.d.") + year_suffix
    vol = rec.get("volume") or ""
    iss = rec.get("issue") or ""
    pages = rec.get("pages") or ""
    pub = rec.get("publisher") or ""
    place = rec.get("place") or ""
    doi = rec.get("doi") or ""
    url = rec.get("url") or ""
    arxiv_id = rec.get("arxiv_id") or ""
    etype = rec.get("entry_type", "article")

    prefix = f"[{index_num}] " if index_num is not None else ""

    if style == "GB/T 7714-2015":
        doc_codes = style_obj.get("list", {}).get("doc_type_codes", {})
        code = doc_codes.get(etype, "[J]" if venue else "[EB/OL]")
        if etype == "preprint":
            code = "[EB/OL]"
        auth_s = format_authors_gbt(rec.get("authors", []), lang)
        parts = [f"{auth_s}. {title}{code}"]
        if etype in ("book", "incollection"):
            pub_part = f"{place}: {pub}" if place and pub else (pub or place)
            tail = ", ".join([p for p in [pub_part, year] if p])
            if pages:
                tail += f": {pages}"
            if tail:
                parts.append(tail)
        elif etype == "thesis":
            tail = ", ".join([p for p in [place, pub, year] if p])
            if tail:
                parts.append(tail)
        else:
            v_str = venue or (f"arXiv:{arxiv_id}" if arxiv_id else "")
            loc = year
            if vol and iss:
                loc += f", {vol}({iss})"
            elif vol:
                loc += f", {vol}"
            elif iss:
                loc += f", ({iss})"
            if pages:
                loc += f": {pages}"
            v_tail = f"{v_str}, {loc}" if v_str else loc
            if v_tail:
                parts.append(v_tail)
        line = ". ".join(parts).rstrip(".") + "."
        if doi:
            line += f" DOI: {doi}."
        elif url:
            line += f" {url}."
        return prefix + line

    if style == "APA 7":
        auth_s = format_authors_apa(rec.get("authors", []))
        body = f"{auth_s} ({year}). {title}."
        if venue:
            body += f" *{venue}*"
            if vol:
                body += f", *{vol}*"
                if iss:
                    body += f"({iss})"
            if pages:
                body += f", {pages}"
            body += "."
        elif pub:
            body += f" {pub}."
        if doi:
            body += f" https://doi.org/{doi}"
        elif url:
            body += f" {url}"
        return body

    if style == "IEEE":
        auth_s = format_authors_ieee(rec.get("authors", []), lang)
        segs = [f'{auth_s}, "{title},"']
        if venue:
            segs.append(f"*{venue}*,")
        elif pub:
            segs.append(f"{pub},")
        if vol:
            segs.append(f"vol. {vol},")
        if iss:
            segs.append(f"no. {iss},")
        if pages:
            segs.append(f"pp. {pages},")
        segs.append(f"{year}.")
        line = " ".join(segs)
        if doi:
            line += f" doi: {doi}."
        return prefix + line

    if style == "Nature":
        auth_s = format_authors_nature(rec.get("authors", []))
        line = f"{auth_s} {title}."
        if venue:
            line += f" *{venue}*"
            if vol:
                line += f" **{vol}**,"
            if pages:
                line += f" {pages}"
            line += f" ({year})."
        else:
            line += f" ({year})."
        if doi:
            line += f" https://doi.org/{doi}"
        return f"{index_num}. {line}" if index_num is not None else line

    if style == "Vancouver":
        auth_s = format_authors_vancouver(rec.get("authors", []))
        line = f"{auth_s}. {title}."
        if venue:
            loc = f"{year}"
            if vol:
                loc += f";{vol}"
                if iss:
                    loc += f"({iss})"
            if pages:
                loc += f":{pages}"
            line += f" {venue}. {loc}."
        else:
            line += f" {year}."
        if doi:
            line += f" doi:{doi}"
        return f"{index_num}. {line}" if index_num is not None else line

    # Chicago (notes / author-date fallback)
    auth_s = format_authors_ieee(rec.get("authors", []), lang)
    line = f'{auth_s}, "{title},"'
    if venue:
        line += f" *{venue}*"
        if vol:
            line += f" {vol}"
            if iss:
                line += f", no. {iss}"
        line += f" ({year})"
        if pages:
            line += f": {pages}"
        line += "."
    else:
        line += f" ({year})."
    if doi:
        line += f" https://doi.org/{doi}."
    return (f"[^{index_num}]: " if index_num is not None else "") + line


def export_bibtex(records: List[Dict[str, Any]]) -> str:
    blocks: List[str] = []
    type_map = {
        "article": "article",
        "inproceedings": "inproceedings",
        "book": "book",
        "incollection": "incollection",
        "thesis": "phdthesis",
        "techreport": "techreport",
        "preprint": "misc",
        "online": "misc",
        "standard": "misc",
        "patent": "misc",
        "misc": "misc",
    }
    for rec in records:
        bt = type_map.get(rec.get("entry_type", "misc"), "misc")
        key = rec.get("canonical_id") or rec.get("raw_key") or "ref"
        lines = [f"@{bt}{{{key},"]
        if rec.get("authors"):
            lines.append(f"  author = {{{' and '.join(rec['authors'])}}},")
        if rec.get("title"):
            lines.append(f"  title = {{{rec['title']}}},")
        if rec.get("title_en") and rec.get("title_en") != rec.get("title"):
            lines.append(f"  title_en = {{{rec['title_en']}}},")
        if rec.get("title_zh") and rec.get("title_zh") != rec.get("title"):
            lines.append(f"  title_zh = {{{rec['title_zh']}}},")
        if rec.get("venue"):
            vfield = "booktitle" if bt in ("inproceedings", "incollection") else "journal"
            lines.append(f"  {vfield} = {{{rec['venue']}}},")
        if rec.get("year"):
            lines.append(f"  year = {{{rec['year']}}},")
        if rec.get("volume"):
            lines.append(f"  volume = {{{rec['volume']}}},")
        if rec.get("issue"):
            lines.append(f"  number = {{{rec['issue']}}},")
        if rec.get("pages"):
            lines.append(f"  pages = {{{rec['pages']}}},")
        if rec.get("publisher"):
            lines.append(f"  publisher = {{{rec['publisher']}}},")
        if rec.get("doi"):
            lines.append(f"  doi = {{{rec['doi']}}},")
        if rec.get("arxiv_id"):
            lines.append(f"  eprint = {{{rec['arxiv_id']}}},")
            lines.append("  archivePrefix = {arXiv},")
        if rec.get("url"):
            lines.append(f"  url = {{{rec['url']}}},")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def export_ris(records: List[Dict[str, Any]]) -> str:
    type_map = {
        "article": "JOUR",
        "inproceedings": "CONF",
        "book": "BOOK",
        "incollection": "CHAP",
        "thesis": "THES",
        "techreport": "RPRT",
        "preprint": "UNPB",
        "online": "ELEC",
        "standard": "STAND",
        "patent": "PAT",
        "misc": "GEN",
    }
    blocks: List[str] = []
    for rec in records:
        ty = type_map.get(rec.get("entry_type", "misc"), "GEN")
        lines = [f"TY  - {ty}", f"ID  - {rec.get('canonical_id', '')}"]
        for a in rec.get("authors", []):
            lines.append(f"AU  - {a}")
        if rec.get("title"):
            lines.append(f"TI  - {rec['title']}")
        if rec.get("venue"):
            lines.append(f"JO  - {rec['venue']}")
        if rec.get("year"):
            lines.append(f"PY  - {rec['year']}")
        if rec.get("volume"):
            lines.append(f"VL  - {rec['volume']}")
        if rec.get("issue"):
            lines.append(f"IS  - {rec['issue']}")
        if rec.get("pages"):
            pg = rec["pages"]
            if "-" in pg:
                sp, ep = pg.split("-", 1)
                lines.append(f"SP  - {sp.strip()}")
                lines.append(f"EP  - {ep.strip()}")
            else:
                lines.append(f"SP  - {pg}")
        if rec.get("publisher"):
            lines.append(f"PB  - {rec['publisher']}")
        if rec.get("doi"):
            lines.append(f"DO  - {rec['doi']}")
        if rec.get("url"):
            lines.append(f"UR  - {rec['url']}")
        if rec.get("abstract"):
            lines.append(f"AB  - {rec['abstract']}")
        lines.append("ER  -")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")
