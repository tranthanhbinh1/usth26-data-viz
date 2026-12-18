"""Build report/report.pdf from the practical-work notebooks.

    uv run python report/build.py            # use the outputs saved in the notebooks
    uv run python report/build.py --execute  # re-run every notebook first

Each notebook becomes a chapter. Its markdown goes through pandoc; code cells and
text outputs become listings environments; SVG outputs are converted to PDF.
"""

import argparse
import base64
import re
import shutil
import subprocess
import sys
from pathlib import Path

import cairosvg
import nbformat

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "report"
BUILD = REPORT / "build"
FIGURES = BUILD / "figures"

NOTEBOOKS = [
    ROOT / "lecture_1" / "PW1_NetworkGraphs.ipynb",
    ROOT / "lecture_1" / "PW2_NetworkGraphs.ipynb",
    ROOT / "lecture_2" / "PW3_SemanticClustering.ipynb",
]

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def raw_latex(tex):
    return f"\n```{{=latex}}\n{tex}\n```\n"


NON_ASCII = re.compile(r"[^\x00-\x7f]+")
# A malformed pipe table: GALACTIC writes `|-:||` when a context has no attributes yet.
BROKEN_PIPE_TABLE = re.compile(r"^\|[-:|]*\|\|", re.MULTILINE)


def listing(env, text):
    text = ANSI.sub("", text).rstrip("\n").expandtabs(4)
    if not text.strip():
        return ""
    # Under LuaTeX, listings typesets characters above U+00FF out of order
    # (['⊥'] comes out as ⊥['']); escaping them to TeX keeps them in place.
    text = NON_ASCII.sub(lambda m: f"(*@{m.group()}@*)", text)
    return raw_latex(f"\\begin{{{env}}}\n{text}\n\\end{{{env}}}")


def html_to_latex(html):
    result = subprocess.run(["pandoc", "--from", "html", "--to", "latex"],
                            input=html, capture_output=True, text=True, check=True)
    return raw_latex(result.stdout)


def figure(path):
    rel = path.relative_to(REPORT).as_posix()  # lualatex runs from report/
    return raw_latex(f"\\begin{{center}}\\pandocbounded{{\\includegraphics{{{rel}}}}}\\end{{center}}")


def joined(value):
    return "".join(value) if isinstance(value, list) else value


def rich_output(data, stem):
    # Pick the representation that reads best on paper, in this order.
    if "image/svg+xml" in data:
        path = FIGURES / f"{stem}.pdf"
        cairosvg.svg2pdf(bytestring=joined(data["image/svg+xml"]).encode(), write_to=str(path))
        return figure(path)
    if "image/png" in data:
        path = FIGURES / f"{stem}.png"
        path.write_bytes(base64.b64decode(joined(data["image/png"])))
        return figure(path)
    if "text/latex" in data:
        return raw_latex(joined(data["text/latex"]))
    if "text/markdown" in data:
        markdown = joined(data["text/markdown"])
        if BROKEN_PIPE_TABLE.search(markdown) and "text/html" in data:
            return html_to_latex(joined(data["text/html"]))
        return "\n" + markdown + "\n"
    if "text/plain" in data:
        return listing("outputcell", joined(data["text/plain"]))
    return ""


def cell_outputs(outputs, stem):
    parts, stream = [], []

    def flush():
        if stream:
            parts.append(listing("outputcell", "".join(stream)))
            stream.clear()

    for j, out in enumerate(outputs):
        kind = out["output_type"]
        if kind == "stream":
            stream.append(joined(out["text"]))
            continue
        flush()
        if kind == "error":
            parts.append(listing("outputcell", "\n".join(out["traceback"])))
        else:
            parts.append(rich_output(out.get("data", {}), f"{stem}-{j}"))
    flush()
    return parts


def notebook_markdown(nb, name):
    parts = []
    for i, cell in enumerate(nb.cells):
        source = joined(cell.source)
        if cell.cell_type == "markdown":
            parts.append("\n" + source + "\n")
        elif cell.cell_type == "code":
            parts.append(listing("codecell", source))
            parts.extend(cell_outputs(cell.get("outputs", []), f"{name}-{i}"))
    return "\n".join(p for p in parts if p)


def execute(path):
    out_dir = BUILD / "executed"
    subprocess.run(
        [sys.executable, "-m", "jupyter", "nbconvert", "--to", "notebook", "--execute",
         "--ExecutePreprocessor.timeout=600", "--output-dir", str(out_dir), str(path)],
        check=True,
    )
    return out_dir / path.name


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true", help="re-run the notebooks before building")
    args = parser.parse_args()

    shutil.rmtree(FIGURES, ignore_errors=True)
    FIGURES.mkdir(parents=True)

    chapters = []
    for path in NOTEBOOKS:
        source = execute(path) if args.execute else path
        nb = nbformat.read(source, as_version=4)
        chapters.append(notebook_markdown(nb, path.stem))

    markdown = BUILD / "body.md"
    markdown.write_text("\n\n".join(chapters), encoding="utf-8")
    subprocess.run(
        ["pandoc", str(markdown), "--from", "markdown+tex_math_dollars-raw_html",
         "--to", "latex", "--top-level-division=chapter", "--output", str(BUILD / "body.tex")],
        check=True,
    )

    # Two passes so the table of contents and page references resolve.
    for _ in range(2):
        subprocess.run(
            ["lualatex", "-interaction=nonstopmode", "-halt-on-error",
             f"-output-directory={BUILD}", "report.tex"],
            cwd=REPORT, check=True, stdout=subprocess.DEVNULL,
        )
    shutil.copy(BUILD / "report.pdf", REPORT / "report.pdf")
    print(f"Wrote {REPORT / 'report.pdf'}")


if __name__ == "__main__":
    main()
