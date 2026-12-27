"""Offline regression tests on synthetic data. Write fixtures only in a NEW directory."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch as mock

import casecheck
import demo
import proof
from texmap import delta, patch, scan

BASE = None


class Project(unittest.TestCase):
    def setUp(self):
        self.folder = BASE / self._testMethodName
        self.folder.mkdir()
        self.root = self.folder / "source"
        self.target = self.folder / "target"

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def paper(self, body):
        return self.write("main.tex", "\\documentclass{article}\n\\begin{document}\n"
                          + body + "\n\\end{document}\n")

    def test_approved_changes_only(self):
        cases = demo.exercise(self.folder / "exercise", "article")
        self.assertEqual([len(data["issues"]) for data, _ in cases.values()], [3, 2, 0])
        self.assertEqual(len(cases["fixed"][0]["uses"]), 4)

    def test_numeric_and_symbol_drift(self):
        line = r"$-0.30$ & $\alpha \leq 4$"
        self.write("value.tex", line)
        self.target.mkdir()
        (self.target / "value.tex").write_text(line.replace("-0.30", "0.30").replace("leq", "geq"), "utf-8")
        report = delta(self.root, self.target)
        hunk = report["changes"][0]["hunks"][0]
        self.assertTrue(hunk["numbers_changed"])
        self.assertTrue(hunk["symbols_changed"])

    def test_bib_bom(self):
        self.paper(r"\bibliography{sources}\cite{Alpha}")
        self.write("sources.bib", "\ufeff@misc{Alpha,title={Synthetic}}")
        report = scan(self.root)
        self.assertFalse(report["issues"])
        self.assertEqual(report["definitions"]["bib"]["Alpha"][0]["column"], 8)

    def test_empty_keys_and_unknown_syntax(self):
        self.paper(r"\cite{}\ref{}\input{}\label{}\input{folder/{name}}\ref{eq:mass")
        data = scan(self.root)
        self.assertEqual([i["code"] for i in data["issues"]], ["empty_argument"] * 4)
        self.assertEqual(len(data["review"]), 2)
        self.assertFalse(data["proposals"])

    def test_encoding_error_names_file(self):
        self.paper(r"\input{legacy}")
        self.write("legacy.tex", b"\xff\xfe")
        with self.assertRaisesRegex(ValueError, "legacy.tex"):
            scan(self.root)

    def test_no_figure(self):
        self.paper(r"\includegraphics[width=4cm]{absent}")
        data = scan(self.root)
        self.assertEqual([i["code"] for i in data["issues"]], ["missing_file"])
        self.assertFalse(data["proposals"])

    def test_two_candidates(self):
        self.paper(r"\input{old/info}")
        self.write("a/info.tex", "one")
        self.write("b/info.tex", "two")
        data = scan(self.root)
        self.assertEqual(len(data["issues"][0]["candidates"]), 2)
        self.assertFalse(data["proposals"])

    def test_ambiguous_main(self):
        self.paper("Body")
        self.write("supplement.tex", r"\documentclass{book}")
        with self.assertRaises(ValueError):
            scan(self.root)
        self.assertEqual(scan(self.root, "main.tex")["reachable"], ["main.tex"])

    def test_literals_and_comments(self):
        self.paper(r"""% \input{discard}
\verb|\cite{ignored}|
\begin{verbatim}\image{bogus}\ref{unknown}\end{verbatim}
\begin{lstlisting}
\include{fake}
\end{lstlisting}
\begin{minted}{tex}
\cite{ignored}
\end{minted}
\label{eq:true} 50\% \eqref{eq:true}\\% \ref{bad}
\input extra.tex""")
        self.write("extra.tex", r"\label{eq:other}")
        data = scan(self.root)
        self.assertFalse(data["issues"])
        self.assertEqual(len(data["uses"]), 1)
        self.assertIn("extra.tex", data["reachable"])

    def test_bibliography_and_graphicspath(self):
        self.paper(r"""\graphicspath{{media/}{art/}}
\includegraphics{chart}
\addbibresource{library.bib}
\parencite[see][p. 7]{Alpha, Beta}\nocite{*}
\cref{t:a, t:b}\label{t:a}\label{t:b}""")
        self.write("media/chart.png", demo.figure())
        self.write("library.bib", "@misc{Alpha, title={a}}\n@misc(Beta, title={b})")
        data = scan(self.root)
        self.assertFalse(data["issues"])
        self.assertEqual([v["value"] for v in data["uses"]], ["Alpha", "Beta", "t:a", "t:b"])

    def test_citation_families_and_absent_record(self):
        self.paper(r"""\citet*{Xu}\citep[cf.][p.~1]{Xu, Lost}\citeyearpar{Xu}
\parencite{Xu}\textcite{Xu}\autocite{Xu}\footcite{Xu}\Citeauthor{Xu}
\begin{thebibliography}{1}
\bibitem[Author]{Xu} Synthetic source.
\end{thebibliography}""")
        data = scan(self.root)
        self.assertEqual(len(data["uses"]), 9)
        self.assertEqual([(v["code"], v["value"]) for v in data["issues"]], [("unresolved_bib", "Lost")])

    def test_old_pdf_is_never_delivered(self):
        self.paper(r"\label{fig:screen}\ref{fig:screeen}")
        self.write("main.pdf", b"previous build marker")
        data = scan(self.root)
        self.assertIn("main.pdf", data["omitted"])
        patch(self.root, data, [1], self.target)
        self.assertFalse((self.target / "main.pdf").exists())

    def test_conditional_and_dynamic_source(self):
        self.paper(r"\ifdraft\input{\jobname-x}\fi")
        data = scan(self.root)
        self.assertTrue(data["review"])
        self.assertFalse(data["proposals"])

    def test_repeated_keys_and_outside(self):
        self.paper(r"""\input{../secret}
\input{child}
\label{a}\label{a}
\bibliography{notes}""")
        self.write("child.tex", r"\input{main}")
        self.write("notes.bib", "@misc{x,title={a}}\n@misc{x,title={b}}")
        data = scan(self.root)
        self.assertEqual({i["code"] for i in data["issues"]},
                         {"outside", "include_cycle", "duplicate_label", "duplicate_bib"})

    def test_stale_or_overwrite(self):
        manuscript = self.paper(r"\label{eq:mass}\ref{eq:mas}")
        data = scan(self.root)
        self.target.mkdir()
        with self.assertRaises(ValueError):
            patch(self.root, data, [1], self.target)
        manuscript.write_bytes(manuscript.read_bytes() + b"% modified")
        dest = self.folder / "new"
        with self.assertRaises(ValueError):
            patch(self.root, data, [1], dest)
        self.assertFalse(dest.exists())

    def test_exact_bytes(self):
        old = "\ufeff\\documentclass{article}\r\n\\label{tab:word}\r\n"
        old += "数据 3.10 \\ref{tab:wrod}，\\ref{tab:wrod} % \\ref{tab:wrod}\r\n"
        self.write("main.tex", old)
        self.write("unused.tex", r"\label{tab:wrod}")
        self.write("discard.aux", "old")
        result = patch(self.root, scan(self.root), [2], self.target)
        self.assertEqual(result["changed"], ["main.tex"])
        self.assertEqual((self.target / "main.tex").read_bytes(),
                         old.replace("，\\ref{tab:wrod}", "，\\ref{tab:word}").encode())
        self.assertFalse((self.target / "discard.aux").exists())

    def test_missing_tool(self):
        with mock.object(demo.shutil, "which", return_value=None):
            with self.assertRaises(FileNotFoundError):
                demo.tools("pdflatex", self.folder, {})

    def test_missing_exit_is_not_a_build(self):
        self.paper("text")
        data = scan(self.root)
        self.write("main.aux", r"\relax")
        log = self.write("main.log", "No PDF was built.")
        report = proof.observe(data, log, 1)
        self.assertEqual(report["status"], "needs_review")
        self.assertFalse(report["completed"])

    def test_stop_line_is_not_declaration(self):
        self.write("main.tex", "\\documentclass{campus}\n\\begin{document}")
        messages = proof.messages(["! LaTeX Error: File 'campus.cls' not found.",
                                   "./main.tex:2: Emergency stop."], "main.log")
        proof.link(messages, scan(self.root))
        self.assertEqual(messages[0]["engine_location"]["line"], 2)
        self.assertEqual(messages[0]["source_matches"][0]["line"], 1)

    def test_diagnostics(self):
        for line, category in [
            ("! LaTeX Error: File 'school.cls' not found.", "missing_class"),
            ("! LaTeX Error: File 'table.sty' not found.", "missing_package"),
            ("! I can't write on file 'paper.aux'.", "access"),
            ("! Package fontspec Error: The font cannot be found.", "missing_font"),
            ("Missing character: There is no glyph.", "missing_glyph"),
            ("! Extra alignment tab has been changed to \\cr.", "alignment"),
            ("Overfull \\hbox (22.1pt too wide)", "layout"),
            ("! Undefined control sequence.", "undefined_command"),
        ]:
            with self.subTest(line=line):
                self.assertEqual(proof.classify(line), category)

    def test_field_shapes(self):
        for contract in [{"fields": [{"name": "draft"}, {"key": "map"}]},
                         {"required_fields": ["draft", "map"]},
                         {"draft": "editable", "map": "evidence"}, ["draft", "map"]]:
            data = casecheck.checklist({"case_id": 0, "output_contract": contract},
                                       {"case_id": "0", "draft": "notes.tex"})
            self.assertEqual(len(data["issues"]), 2)
        with self.assertRaises(ValueError):
            casecheck.fields("The required fields are in the accompanying document.")

    def test_schema_and_bool(self):
        contract = {"properties": {"findings": {"type": "array", "items": {
            "type": "object", "required": ["page"], "properties": {"page": {"type": "integer"}}}}}}
        case = {"case_id": "local", "output_contract": contract}
        data = casecheck.checklist(case, {"case_id": "local", "findings": [{"page": True}, {}]})
        self.assertEqual(len(data["issues"]), 2)
        self.assertFalse(casecheck.checklist(case, {"case_id": "local", "findings": [{"page": 1}]})["issues"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -B scripts/selftest.py NEW_DIRECTORY")
    BASE = Path(sys.argv.pop())
    BASE.mkdir(parents=True)
    unittest.main(verbosity=2)
