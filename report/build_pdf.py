"""Build report/RAPPORT.pdf from report/RAPPORT.md (Markdown -> HTML -> headless Chromium).

Usage: uv run --no-project --with markdown --with playwright python report/build_pdf.py

The cover page and the table of contents are generated here; figures are written in the
Markdown as <figure> blocks and numbered by CSS. With Playwright, pages get a running
footer (team, page x / y); without it, the Chromium command line prints the same layout
without footer. Chromium: the Playwright headless shell, or any binary in $CHROME.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
FONTS = (
    "https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500"
    "&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Serif:wght@400;500&display=swap"
)
CSS = """
@page { size: A4; margin: 18mm 17mm 20mm; }
@page :first { margin: 0; }
:root { --ink: #171717; --ink-2: #3f3f46; --muted: #6b6b70; --line: #e4e4e7; --accent: #1f4e79;
        --soft: #f4f6f9; }
* { box-sizing: border-box; }
body { font-family: "IBM Plex Sans", "DejaVu Sans", sans-serif; font-size: 9.6pt; line-height: 1.5;
       color: var(--ink); margin: 0; counter-reset: fig; }
p { margin: 0 0 6pt; }
a { color: var(--accent); text-decoration: none; }
strong { font-weight: 600; }

/* cover */
.cover { height: 297mm; padding: 30mm 22mm 22mm; display: flex; flex-direction: column;
         page-break-after: always; border-left: 9mm solid var(--accent); }
.cover-kicker { font-size: 10pt; color: var(--muted); letter-spacing: .02em; }
.cover h1 { font-family: "IBM Plex Serif", "DejaVu Serif", serif; font-weight: 500; font-size: 36pt;
            line-height: 1.1; margin: 10mm 0 4mm; border: 0; }
.cover-sub { font-size: 14pt; color: var(--ink-2); max-width: 140mm; line-height: 1.4; }
.cover-stamp { display: inline-block; margin-top: 12mm; font-family: "IBM Plex Mono", monospace;
               font-size: 9pt; color: var(--accent); border: 1.2px solid var(--accent); border-radius: 4px;
               padding: 2pt 8pt; transform: rotate(-2deg); align-self: flex-start; }
.cover-arch { margin-top: 14mm; }
.cover-arch img { width: 100%; }
.cover-figures { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5mm; margin-top: auto;
                 border-top: 1px solid var(--line); padding-top: 7mm; }
.cover-figures div { font-size: 8.4pt; color: var(--muted); line-height: 1.35; }
.cover-figures b { display: block; font-size: 20pt; font-weight: 500; color: var(--ink);
                   font-variant-numeric: tabular-nums; margin-bottom: 1mm; }
.cover-team { margin-top: 9mm; display: grid; grid-template-columns: 1fr 1fr; gap: 4mm;
              font-size: 9pt; color: var(--ink-2); }
.cover-team span { display: block; color: var(--muted); font-size: 8.2pt; }

/* table of contents */
.toc-page { page-break-after: always; }
.toc-page h2 { border: 0; margin-top: 0; }
.toc ul { list-style: none; padding: 0; margin: 0; }
.toc > ul > li { border-bottom: 1px solid var(--line); padding: 5pt 0; font-size: 10.5pt; }
.toc ul ul { display: none; }
.toc a { color: var(--ink); }

/* headings */
h2 { font-family: "IBM Plex Serif", "DejaVu Serif", serif; font-weight: 500; font-size: 15pt;
     margin: 18pt 0 8pt; padding-bottom: 4pt; border-bottom: 1px solid var(--line);
     page-break-after: avoid; }
h2.newpage { page-break-before: always; margin-top: 0; }
h3 { font-size: 10.5pt; font-weight: 600; margin: 12pt 0 4pt; page-break-after: avoid; }
ul, ol { margin: 0 0 6pt; padding-left: 14pt; }
li { margin-bottom: 2pt; }

/* tables */
table { border-collapse: collapse; width: 100%; margin: 6pt 0 10pt; font-size: 8.5pt;
        font-variant-numeric: tabular-nums; }
tr { page-break-inside: avoid; }
th, td { border-bottom: 1px solid var(--line); padding: 4pt 6pt; vertical-align: top; text-align: left; }
th { font-weight: 600; color: var(--ink-2); border-bottom: 1.2px solid var(--ink-2); }
tr:last-child td { border-bottom: 1.2px solid var(--ink-2); }

/* code */
code { font-family: "IBM Plex Mono", "DejaVu Sans Mono", monospace; font-size: 8.3pt;
       background: var(--soft); padding: 0 2pt; border-radius: 2px; }
pre { background: var(--soft); border-left: 2px solid var(--accent); padding: 7pt 9pt;
      font-size: 7.4pt; line-height: 1.35; white-space: pre-wrap; page-break-inside: avoid; }
pre code { background: none; padding: 0; }

/* figures */
figure { margin: 10pt 0 12pt; page-break-inside: avoid; counter-increment: fig; }
figure img { display: block; width: 100%; border: 1px solid var(--line); border-radius: 4px; }
figure.bare img { border: 0; }
figure.narrow img { width: 72%; margin: 0 auto; }
figcaption { font-size: 8.3pt; color: var(--muted); margin-top: 4pt; line-height: 1.4; }
figcaption::before { content: "Figure " counter(fig) ". "; font-weight: 600; color: var(--ink-2); }
.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 10pt; page-break-inside: avoid; }
.pair figure { margin: 6pt 0; }

/* key figures and callouts */
.keys { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6pt; margin: 8pt 0 12pt; }
.keys div { border: 1px solid var(--line); border-radius: 6px; padding: 7pt 8pt; font-size: 8pt;
            color: var(--muted); line-height: 1.35; }
.keys b { display: block; font-size: 15pt; font-weight: 500; color: var(--ink);
          font-variant-numeric: tabular-nums; margin-bottom: 2pt; }
.note { border-left: 2px solid var(--accent); background: var(--soft); padding: 6pt 9pt; margin: 8pt 0;
        font-size: 9pt; page-break-inside: avoid; }
"""

COVER = """
<section class="cover">
  <div class="cover-kicker">HackShield Graduate Hackathon 2026 · Data &amp; AI Challenge · sujet VeriClaim</div>
  <h1>VeriClaim</h1>
  <div class="cover-sub">Tri explicable et traçable des sinistres automobiles&nbsp;: chaque décision
  cite des preuves et des clauses vérifiées, et la fraude reste un signal qui oriente vers une revue.</div>
  <div class="cover-stamp">RAPPORT TECHNIQUE · ÉQUIPE N7_arch</div>
  <div class="cover-figures">
    <div><b>100/100</b>décisions et routes correctes sur le split de test caché</div>
    <div><b>0</b>citation invalide sur 100 décisions publiées</div>
    <div><b>0/15</b>injections de prompt approuvées</div>
    <div><b>375 ms</b>latence médiane par dossier, chaîne complète sur CPU</div>
  </div>
  <div class="cover-team">
    <div>Marouane Mounir<span>marouane.mounir1-etu@etu.univh2c.ma</span></div>
    <div>Hiba Ouafi<span>hiba.ouafi-etu@etu.univh2c.ma</span></div>
  </div>
</section>
"""

FOOTER = (
    '<div style="width:100%;font-family:DejaVu Sans,sans-serif;font-size:7.5pt;color:#6b6b70;'
    'padding:0 17mm;display:flex;justify-content:space-between">'
    "<span>VeriClaim · équipe N7_arch · rapport technique</span>"
    '<span><span class="pageNumber"></span> / <span class="totalPages"></span></span></div>'
)
NEW_PAGE = ("3-architecture-et-flux", "8-resultats-et-metriques", "13-difficultes-rencontrees")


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


def _html() -> str:
    source = (HERE / "RAPPORT.md").read_text(encoding="utf-8")
    # The Markdown title block (up to the first section) is replaced by the cover page.
    source = re.sub(r"\A# .*?\n(?=## )", "", source, flags=re.S)
    md = markdown.Markdown(
        extensions=["tables", "fenced_code", "sane_lists", "toc", "md_in_html"],
        extension_configs={"toc": {"toc_depth": "2-2"}},
    )
    body = md.convert(_loose_lists(source))
    for prefix in NEW_PAGE:  # major parts start on a new page
        body = re.sub(rf'<h2 id="({prefix}[^"]*)">', r'<h2 class="newpage" id="\1">', body)
    toc = f'<section class="toc-page"><h2>Sommaire</h2>{md.toc}</section>'  # type: ignore[attr-defined]
    return (
        f'<!doctype html><html lang="fr"><head><meta charset="utf-8">'
        f'<link rel="stylesheet" href="{FONTS}"><style>{CSS}</style></head>'
        f"<body>{COVER}{toc}{body}</body></html>"
    )


def main() -> None:
    html = HERE / "RAPPORT.html"
    html.write_text(_html(), encoding="utf-8")
    pdf = HERE / "RAPPORT.pdf"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        subprocess.run(
            [_chrome(), "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
             f"--print-to-pdf={pdf}", html.as_uri()],
            check=True, capture_output=True,
        )
    else:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=_chrome())
            page = browser.new_page()
            page.goto(html.as_uri(), wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            page.pdf(
                path=str(pdf), format="A4", print_background=True, prefer_css_page_size=True,
                display_header_footer=True, header_template="<span></span>", footer_template=FOOTER,
            )
            browser.close()
    if not os.environ.get("KEEP_HTML"):
        html.unlink()
    print(pdf)


if __name__ == "__main__":
    main()
