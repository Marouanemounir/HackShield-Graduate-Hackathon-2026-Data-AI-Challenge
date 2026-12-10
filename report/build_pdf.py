"""Build report/RAPPORT.pdf from report/RAPPORT.md (Markdown -> HTML -> headless Chromium).

Usage: uv run --no-project --with markdown python report/build_pdf.py
Chromium: the Playwright headless shell (`npx playwright install chromium-headless-shell`)
or any Chrome/Chromium binary given in the CHROME environment variable.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
CSS = """
@page { size: A4; margin: 16mm 15mm; }
body { font-family: "DejaVu Sans", Arial, sans-serif; font-size: 10pt; line-height: 1.42; color: #111; }
h1 { font-size: 18pt; margin: 0 0 4pt; }
h2 { font-size: 13pt; margin: 16pt 0 6pt; border-bottom: 1px solid #999; padding-bottom: 2pt; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 8.6pt; page-break-inside: avoid; }
th, td { border: 1px solid #888; padding: 3pt 5pt; vertical-align: top; text-align: left; }
th { background: #eee; }
code { font-family: "DejaVu Sans Mono", monospace; font-size: 8.6pt; background: #f3f3f3; padding: 0 2pt; }
pre { background: #f6f6f6; border: 1px solid #ccc; padding: 6pt; font-size: 6.9pt; line-height: 1.25;
      white-space: pre; overflow: hidden; page-break-inside: avoid; }
pre code { background: none; padding: 0; }
"""


def _is_item(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith(("- ", "* ")) or (
        stripped[:1].isdigit() and stripped.split(" ", 1)[0].rstrip(".").isdigit()
        and stripped.split(" ", 1)[0].endswith(".")
    )


def _loose_lists(text: str) -> str:
    """Python-Markdown needs a blank line before a list that follows a paragraph."""
    out: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if not fenced and _is_item(line) and out and out[-1].strip() and not _is_item(out[-1]) \
                and not out[-1].startswith(" "):
            out.append("")
        out.append(line)
    return "\n".join(out) + "\n"


def _chrome() -> str:
    candidates = [os.environ.get("CHROME", "")]
    for pattern in (
        "~/.cache/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell",
        "~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome",
    ):
        candidates += sorted(glob.glob(os.path.expanduser(pattern)))
    candidates += [shutil.which(n) or "" for n in ("chromium", "chromium-browser", "google-chrome")]
    for path in candidates:
        if path and Path(path).exists():
            return path
    sys.exit("no Chromium found: set CHROME")


def main() -> None:
    body = markdown.markdown(
        _loose_lists((HERE / "RAPPORT.md").read_text(encoding="utf-8")),
        extensions=["tables", "fenced_code", "sane_lists"],
    )
    html = HERE / "RAPPORT.html"
    html.write_text(
        f'<!doctype html><html lang="fr"><head><meta charset="utf-8"><style>{CSS}</style>'
        f"</head><body>{body}</body></html>",
        encoding="utf-8",
    )
    pdf = HERE / "RAPPORT.pdf"
    subprocess.run(
        [_chrome(), "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
         f"--print-to-pdf={pdf}", html.as_uri()],
        check=True, capture_output=True,
    )
    html.unlink()
    print(pdf)


if __name__ == "__main__":
    main()
