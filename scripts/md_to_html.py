"""Render every .md file in deliverables/ to an .html sibling.

Uses mistune (a nbconvert dep, already in .venv). Wraps the rendered body in
the same visual template as deliverables/Index.html so the four documents
look like a set.

Run: python scripts/md_to_html.py
"""
from __future__ import annotations

from pathlib import Path

import mistune

DELIVERABLES = Path(__file__).resolve().parent.parent / "deliverables"

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", Roboto, sans-serif; max-width: 900px;
         margin: 2em auto; padding: 0 1em; color: #222; line-height: 1.5; }}
  h1 {{ border-bottom: 2px solid #b22; padding-bottom: 0.3em; }}
  h2 {{ margin-top: 1.8em; color: #b22; }}
  h3 {{ margin-top: 1.4em; color: #333; }}
  ul, ol {{ padding-left: 1.4em; }}
  li {{ margin: 0.4em 0; }}
  a {{ color: #06c; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  hr {{ border: 0; border-top: 1px solid #ddd; margin: 2em 0; }}
  blockquote {{ border-left: 4px solid #ccc; margin: 1em 0; padding: 0.4em 1em;
               color: #555; background: #fafafa; }}
  code {{ background: #f4f4f4; padding: 0.1em 0.3em; border-radius: 3px; font-size: 0.9em; }}
  pre {{ background: #f4f4f4; padding: 0.8em 1em; border-radius: 4px; overflow-x: auto;
        font-size: 0.9em; line-height: 1.4; }}
  pre code {{ background: none; padding: 0; }}
  table {{ border-collapse: collapse; margin: 1em 0; }}
  th, td {{ border: 1px solid #ccc; padding: 0.4em 0.8em; text-align: left; }}
  th {{ background: #f4f4f4; }}
  .footer {{ margin-top: 3em; color: #888; font-size: 0.85em; }}
</style>
</head>
<body>
{body}
<p class="footer">
Fire Station Location Optimizer &mdash; 
</p>
</body>
</html>
"""


def first_h1(md_text: str, fallback: str) -> str:
    for line in md_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return fallback


def convert_file(md_path: Path) -> Path:
    md_text = md_path.read_text(encoding="utf-8")
    renderer = mistune.create_markdown(
        plugins=["table", "strikethrough", "url"],
        escape=False,
    )
    body = renderer(md_text)
    title = first_h1(md_text, md_path.stem)
    html = TEMPLATE.format(title=title, body=body)
    out_path = md_path.with_suffix(".html")
    out_path.write_text(html, encoding="utf-8")
    return out_path


def main() -> None:
    md_files = sorted(DELIVERABLES.glob("*.md"))
    if not md_files:
        print(f"No .md files found in {DELIVERABLES}")
        return
    for md in md_files:
        out = convert_file(md)
        print(f"  {md.name}  ->  {out.name}")
    print(f"Converted {len(md_files)} file(s).")


if __name__ == "__main__":
    main()
