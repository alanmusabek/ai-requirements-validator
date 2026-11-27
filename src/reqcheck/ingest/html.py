"""HTML → markdown."""

from __future__ import annotations

import re


def html_to_markdown(html: str) -> str:
    from bs4 import BeautifulSoup
    from markdownify import markdownify

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    body = soup.body or soup
    md = markdownify(str(body), heading_style="ATX", bullets="*", strip=["img"])
    return re.sub(r"\n{3,}", "\n\n", md).strip() + "\n"
