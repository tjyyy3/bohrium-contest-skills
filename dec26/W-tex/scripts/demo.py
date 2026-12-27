"""Original synthetic input for a reproducible offline exercise. No manuscript arguments."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from proof import observe
from texmap import delta, patch, scan

SOURCES = {
    "paper.tex": r"""\documentclass{article}
\usepackage{amsmath,booktabs,graphicx}
\listfiles
\title{Grid check: a synthetic example}
\author{Example group}
\date{}
\begin{document}
\maketitle
\input{parts/method}
\include{parts/results}
\bibliographystyle{plain}
\bibliography{refs/notes}
\end{document}
""",
    "parts/method.tex": r"""\section{Definition}
Let $a$ and $b$ be readings in seconds. We use the signed difference
\begin{equation}
  \Delta = b - a .
  \label{eq:delta}
\end{equation}
The diagram in Figure~\ref{fig:grid} identifies the two readings.
\begin{figure}[ht]
  \centering
  \includegraphics[width=.33\linewidth]{art/grid}
  \caption{Synthetic sampling points.}\label{fig:grid}
\end{figure}
""",
    "parts/results.tex": r"""\section{Readings}
Using Eq.~\eqref{eq:delta}, the change in Table~\ref{tab:delat}
is negative. See the synthetic note~\cite{GridNtoe}.
\input{tabs/readings}
% Editorial example only: \ref{tab:delat}, \input{old}
""",
    "tables/readings.tex": r"""\begin{table}[ht]
\centering
\caption{Toy readings, in seconds.}\label{tab:delta}
\begin{tabular}{@{}rrr@{}}
\toprule
$a$ & $b$ & $\Delta$ \\
\midrule
12.40 & 12.10 & $-0.30$ \\
\bottomrule
\end{tabular}
\end{table}
""",
    "refs/notes.bib": r"""@misc{GridNote,
  author = {Example, Ada},
  title = {Grid note for a synthetic demonstration},
  year = {2024}
}
""",
}


def figure():
    """Grayscale diagram with two sampling points. Generated locally, never downloaded."""
    import struct
    import zlib

    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload)))

    def shade(x, y):
        if min((x - 30)**2, (x - 209)**2) + (y - 29)**2 <= 9**2:
            return 0
        return 90 if 30 <= x <= 209 and 28 <= y <= 30 else 255

    raw = b"".join(b"\x00" + bytes(shade(x, y) for x in range(240)) for y in range(60))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 240, 60, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def fixture(folder, template):
    files = dict(SOURCES)
    if template == "report":
        files["paper.tex"] = files["paper.tex"].replace("{article}", "{report}")
        for name in ["parts/method.tex", "parts/results.tex"]:
            files[name] = files[name].replace(r"\section", r"\chapter")
    contents = {k: v.encode("utf-8") for k, v in files.items()}
    contents["art/grid.png"] = figure()
    for name, content in contents.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(content)
    return contents


def exercise(dest, template):
    start = dest / "original"
    original = fixture(start, template)
    first = scan(start)
    save(dest / "original.json", first)
    repair = patch(start, first, [1], dest / "path-only")
    save(dest / "path-only.json", repair)
    final = patch(dest / "path-only", repair["after"], [1, 2], dest / "fixed")
    save(dest / "fixed.json", final)
    # These three explicit approvals and byte checks apply ONLY to this authored fixture.
    name = "parts/results.tex"
    path_only = dict(original)
    path_only[name] = path_only[name].replace(b"tabs/readings", b"tables/readings", 1)
    fixed = dict(path_only)
    fixed[name] = fixed[name].replace(b"tab:delat", b"tab:delta", 1).replace(b"GridNtoe", b"GridNote", 1)
    for stage, approved in [("original", original), ("path-only", path_only), ("fixed", fixed)]:
        if any((dest / stage / n).read_bytes() != content for n, content in approved.items()):
            raise ValueError("Bytes differ from authored exercise")
    save(dest / "delta.json", delta(start, dest / "fixed"))
    if final["after"]["issues"] or final["after"]["review"]:
        raise ValueError("Unresolved literal problem in exercise")
    return {"original": (first, original), "path-only": (repair["after"], path_only),
            "fixed": (final["after"], fixed)}


def environment(home):
    allowed = {"PATH", "SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "WINDIR", "OS",
               "PROCESSOR_ARCHITECTURE", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMP", "TEMP", "TMPDIR",
                 "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "TEXMFVAR", "TEXMFCONFIG",
                 "TEXMFHOME", "TEXMFCACHE", "VARTEXFONTS", "TEXMFOUTPUT"):
        p = home / name.lower()
        p.mkdir(parents=True, exist_ok=True)
        env[name] = str(p)
    env.update(OMP_NUM_THREADS="1", RAYON_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               openin_any="p", openout_any="p", shell_escape="f", MKTEXFMT="0",
               MKTEXTFM="0", MKTEXPK="0", MKTEXMF="0", MKTEXBASE="0", MKTEXTEX="0")
    return env


def execute(argv, cwd, env, timeout=35):
    before = time.monotonic()
    output = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, cwd=cwd, env=env, timeout=timeout)
    return output.returncode, output.stdout, round(time.monotonic() - before, 3)


def tools(engine, dest, env):
    result = {}
    versions = {}
    for name in [engine, "bibtex"]:
        path = shutil.which(name)
        if not path:
            raise FileNotFoundError(f"{name} not installed")
        code, raw, _ = execute([path, "--version"], dest, env, 15)
        banner = raw.decode("utf-8", "replace").splitlines()
        if code or not banner or "TeX Live" not in banner[0]:
            raise ValueError("Demo build requires local TeX Live, no package installation")
        result[name], versions[name] = path, banner[0]
    save(dest / "versions.json", versions)
    return result


def inspect_pdf(folder, template, env):
    """Check the authored example only. Bare PDF existence does not pass."""
    pdf = folder / "paper.pdf"
    if not pdf.is_file():
        return {"status": "absent"}
    fonts, images, pages = [], None, None
    try:
        import pymupdf
    except ImportError:
        tool = shutil.which("pdftotext")
        if not tool:
            return {"status": "no_reader", "inspect": "Read page text, glyphs and image visually"}
        code, raw, _ = execute([tool, "-enc", "UTF-8", "-layout", "paper.pdf", "-"], folder, env)
        if code:
            return {"status": "reader_failed", "exit": code}
        text, reader = raw.decode("utf-8", "replace"), "pdftotext"
    else:
        with pymupdf.open(pdf) as doc:
            text = "\n".join(p.get_text() for p in doc)
            reader, pages = "PyMuPDF " + pymupdf.__version__, len(doc)
            fonts = sorted({v[3].split("+")[-1] for p in doc for v in p.get_fonts()})
            images = sum(len(p.get_images()) for p in doc)
    (folder / "extracted.txt").write_text(text, encoding="utf-8")
    compact = re.sub(r"\s+", "", text).replace("−", "-").replace("∆", "Δ")
    eq, tab = ("1", "1") if template == "article" else ("1.1", "2.1")
    checks = {
        "equation": "Δ=b-a" in compact, "readings": "12.4012.10-0.30" in compact,
        "reference": f"Eq.({eq})" in compact, "figure": f"Figure{eq}identifies" in compact,
        "table": f"Table{tab}isnegative" in compact, "citation": "note[1]" in compact,
        "bibliography": "Gridnoteforasyntheticdemonstration" in compact,
        "no_question_marks": "??" not in text and "[?]" not in text
    }
    if images is not None:
        checks["embedded_image"] = images > 0
    return {"status": "matches" if all(checks.values()) else "inspect", "checks": checks,
            "pages": pages, "images": images, "fonts": fonts, "reader": reader}


def compile_stage(dest, stage, source, contents, engine, template, paths, env):
    folder = dest / "build" / stage
    # Write only in-memory fixture constants to a fresh directory, never copy external build inputs.
    folder.mkdir(parents=True)
    for name, data in contents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    args = ["-no-shell-escape", "-no-parse-first-line", "-no-mktex=tex", "-no-mktex=tfm",
            "-interaction=nonstopmode", "-file-line-error", "-halt-on-error", "-recorder"]
    if engine == "pdflatex":
        args.append("-no-mktex=pk")
    commands = [[engine, *args, "paper.tex"], ["bibtex", "paper"],
                [engine, *args, "paper.tex"], [engine, *args, "paper.tex"]]
    history = []
    prior, bib_code, number = None, None, 0
    for index, command in enumerate(commands, 1):
        logdir = folder / f"step-{index}"
        logdir.mkdir()
        code, stream, elapsed = execute([paths[command[0]], *command[1:]], folder, env)
        (logdir / "console.txt").write_bytes(stream)
        entry = {"command": command, "exit": code, "seconds": elapsed}
        history.append(entry)
        save(logdir / "command.json", entry)
        if command[0] == "bibtex":
            bib_code = code
        else:
            number += 1
            if not (folder / "paper.log").is_file():
                entry["status"] = "no_log"
                break
            prior = observe(source, folder / "paper.log", number, code, prior, bib_code)
            save(logdir / "proof.json", prior)
            entry.update(status=prior["status"], signals=len(prior["signals"]), stable=prior["stable"])
        for name in ("paper.log", "paper.fls", "paper.aux", "paper.blg", "paper.bbl", "parts/results.aux"):
            src = folder / name
            if src.is_file():
                (logdir / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, logdir / name)
        if code and command[0] != "bibtex":
            break
    info = {"steps": history, "pdf": inspect_pdf(folder, template, env)}
    if prior:
        info["diagnostic_kinds"] = sorted({s["kind"] for s in prior["signals"]})
        info["notes"] = prior["notes"]
    save(folder / "summary.json", info)
    return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="a new directory for this run")
    parser.add_argument("--build", action="store_true", help="only compile the built-in example")
    parser.add_argument("--engine", choices=["pdflatex", "xelatex"], default="pdflatex")
    parser.add_argument("--template", choices=["article", "report"], default="article")
    args = parser.parse_args()
    dest = args.destination.absolute()
    try:
        dest.mkdir(parents=True)
    except OSError as exc:
        print(f"Cannot create a new directory: {exc}", file=sys.stderr)
        return 2
    summary = {"template": args.template, "engine": args.engine, "stages": {}}
    status = 0
    try:
        examples = exercise(dest, args.template)
        for stage, (source, _) in examples.items():
            summary["stages"][stage] = {"static_issues": [r["code"] for r in source["issues"]]}
            print(stage, summary["stages"][stage]["static_issues"])
        summary["status"] = "static_only"
        if args.build:
            env = environment(dest / "cache")
            paths = tools(args.engine, dest, env)
            for stage, (source, contents) in examples.items():
                run = compile_stage(dest, stage, source, contents, args.engine, args.template, paths, env)
                summary["stages"][stage].update(run)
                print(stage, "exits", [s["exit"] for s in run["steps"]],
                      run["steps"][-1].get("status"), run["pdf"]["status"])
            original, path_only, fixed = summary["stages"].values()
            ok = ("missing_file" in original.get("diagnostic_kinds", [])
                  and original["steps"][0]["exit"] != 0
                  and len(path_only["steps"]) == 4 and path_only["steps"][-1]["exit"] == 0
                  and {"citation", "reference"} <= set(path_only.get("diagnostic_kinds", []))
                  and len(fixed["steps"]) == 4 and all(s["exit"] == 0 for s in fixed["steps"])
                  and fixed["steps"][-1].get("status") == "logs_converged"
                  and fixed["pdf"]["status"] == "matches")
            summary["status"] = "verified_example" if ok else "needs_review"
            status = 0 if ok else 1
    except (OSError, ValueError, subprocess.TimeoutExpired, RuntimeError) as error:
        summary.update(status="blocked", reason=str(error))
        print(f"Stopped: {error}", file=sys.stderr)
        status = 2
    save(dest / "summary.json", summary)
    print(summary["status"], dest / "summary.json")
    return status


if __name__ == "__main__":
    sys.exit(main())
