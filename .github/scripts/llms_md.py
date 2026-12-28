#!/usr/bin/env python3
"""Generate and verify Markdown versions of built HTML pages, plus llms.txt.

  llms_md.py build SITE_DIR --base-url URL --title T --summary S [--exclude GLOB]...
  llms_md.py check SITE_DIR --base-url URL [--exclude GLOB]...

SITE_DIR is the built output that gets deployed, so new pages are covered
automatically. `about/index.html` gets `about/index.md`; `x.html` gets `x.md`. When the site
already ships `about.md` beside `about/`, that file is the page's Markdown.
404 pages and meta-refresh redirect stubs are not content and are skipped.
"""

import argparse
import fnmatch
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "source", "track", "wbr"}
DROP = {"script", "style", "nav", "noscript", "template", "svg", "iframe",
        "head"}
BLOCK = {"address", "article", "aside", "blockquote", "body", "dd", "details",
         "div", "dl", "dt", "figcaption", "figure", "footer", "h1", "h2", "h3",
         "h4", "h5", "h6", "header", "hr", "li", "main", "ol", "p", "pre",
         "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead",
         "tr", "ul", "html"}
BEGIN = "<!-- llms-md: generated page list -->"


class Node:
    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.kids = tag, dict(attrs), []


class Tree(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        # Implied end tags, so unclosed <p>/<li>/<td> do not nest forever.
        closes = {"li": {"li"}, "tr": {"tr", "td", "th"}, "td": {"td", "th"},
                  "th": {"td", "th"}, "dt": {"dt", "dd"}, "dd": {"dt", "dd"}}
        if tag in BLOCK and self.stack[-1].tag == "p":
            self.stack.pop()
        while self.stack[-1].tag in closes.get(tag, ()):
            self.stack.pop()
        node = Node(tag, attrs)
        self.stack[-1].kids.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].kids.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].kids.append(data)


def walk(node):
    yield node
    for kid in node.kids:
        if isinstance(kid, Node):
            yield from walk(kid)


def hidden(node):
    # The `hidden` attribute is not a reason to drop content: tab panels and
    # download lists carry it until a script reveals them.
    return node.tag in DROP or node.attrs.get("aria-hidden") == "true"


# Tables that mark yes/partial/no with an icon alone would otherwise lose it.
ICON_WORDS = {"fa-check": "Yes", "fa-minus": "Partial", "fa-xmark": "No", "fa-times": "No"}


def cell_text(cell, base):
    text = " ".join(inline(cell, base).split())
    if not text:
        classes = {c for n in walk(cell) for c in (n.attrs.get("class") or "").split()}
        text = " ".join(word for icon, word in ICON_WORDS.items() if icon in classes)
    return text.replace("|", "\\|")


def text_of(node, raw=False):
    out = []
    for kid in node.kids:
        if isinstance(kid, str):
            out.append(kid)
        elif raw or not hidden(kid):
            out.append("\n" if kid.tag == "br" else text_of(kid, raw))
    return "".join(out)


def input_text(node):
    kind = node.attrs.get("type", "text").lower()
    if kind == "hidden":
        return ""
    if kind in ("submit", "button"):
        return f" {node.attrs.get('value', '')} "
    name = node.attrs.get("aria-label") or node.attrs.get("placeholder")
    return f" (Field: {name}) " if name else ""


def content_root(tree):
    for tag in ("main", "body"):
        found = [n for n in walk(tree) if n.tag == tag]
        if len(found) == 1:
            return found[0]
    return tree


def inline(node, base):
    out = []
    kids = []
    for kid in node.kids:
        # Adjacent elements (badges, buttons) are laid out apart by CSS only.
        if kids and isinstance(kid, Node) and isinstance(kids[-1], Node):
            kids.append(" ")
        kids.append(kid)
    for kid in kids:
        if isinstance(kid, str):
            out.append(re.sub(r"\s+", " ", kid).replace("<", "\\<"))
            continue
        if hidden(kid):
            continue
        tag = kid.tag
        if tag == "br":
            out.append("\n")
        elif tag == "input":
            out.append(input_text(kid))
        elif tag == "option":
            out.append(f" {' '.join(text_of(kid).split())};")
        elif tag == "img":
            if kid.attrs.get("alt") and kid.attrs.get("src"):
                out.append(f"![{label(kid.attrs['alt']).replace('<', chr(92) + '<')}]({urljoin(base, kid.attrs['src'])})")
        elif tag in ("code", "kbd", "samp"):
            code = text_of(kid).strip()
            fence = "``" if "`" in code else "`"
            out.append(f"{fence}{code}{fence}" if code else "")
        elif tag in BLOCK:
            out.append("\n\n" + blocks(kid, base) + "\n\n")
        else:
            body = inline(kid, base)
            core = body.strip()
            lead = " " if body[:1].isspace() else ""
            tail = " " if body[-1:].isspace() else ""
            href = kid.attrs.get("href", "")
            if tag == "a" and href and core and not href.startswith(("#", "javascript:")):
                core = f"[{' '.join(core.split())}]({urljoin(base, href)})"
            elif tag in ("strong", "b") and core:
                core = f"**{core}**"
            elif tag in ("em", "i") and core:
                core = f"*{core}*"
            out.append(f"{lead}{core}{tail}")
    return "".join(out)


def tidy(text):
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines).strip()


def blocks(node, base):
    """Render a block-level node's children as Markdown blocks."""
    out, run = [], []

    def flush():
        if run:
            holder = Node("span")
            holder.kids = list(run)
            text = tidy(inline(holder, base))
            if text:
                out.append(text)
            run.clear()

    for kid in node.kids:
        if isinstance(kid, str) or (kid.tag not in BLOCK and not hidden(kid)
                                    and not any(n.tag in BLOCK for n in walk(kid))):
            run.append(kid)
            continue
        flush()
        if hidden(kid):
            continue
        tag = kid.tag
        if re.fullmatch(r"h[1-6]", tag):
            text = " ".join(inline(kid, base).split())
            if text:
                out.append("#" * int(tag[1]) + " " + text)
        elif tag == "pre":
            code = text_of(kid).strip("\n")
            cls = " ".join(n.attrs.get("class", "") + " " + n.attrs.get("data-lang", "")
                           for n in walk(kid))
            lang = re.search(r"language-([\w+-]+)", cls)
            fence = "~~~" if "```" in code else "```"
            out.append(f"{fence}{lang.group(1) if lang else ''}\n{code}\n{fence}")
        elif tag in ("ul", "ol"):
            items = []
            for n, li in enumerate((k for k in kid.kids if isinstance(k, Node) and k.tag == "li"), 1):
                marker = f"{n}. " if tag == "ol" else "- "
                body = blocks(li, base).replace("\n\n", "\n")
                if body:
                    items.append(marker + body.replace("\n", "\n" + " " * len(marker)))
            if items:
                out.append("\n".join(items))
        elif tag == "table":
            rows = []
            for tr in (n for n in walk(kid) if n.tag == "tr"):
                cells = [cell_text(c, base)
                         for c in tr.kids if isinstance(c, Node) and c.tag in ("td", "th")]
                if cells:
                    rows.append(cells)
            if rows:
                width = max(map(len, rows))
                rows = [r + [""] * (width - len(r)) for r in rows]
                rows.insert(1, ["---"] * width)
                out.append("\n".join("| " + " | ".join(r) + " |" for r in rows))
        elif tag == "blockquote":
            body = blocks(kid, base)
            if body:
                out.append("\n".join("> " + line if line else ">" for line in body.split("\n")))
        elif tag == "hr":
            out.append("---")
        elif tag == "a" and kid.attrs.get("href", "#")[:1] not in ("", "#") \
                and not kid.attrs["href"].startswith("javascript:"):
            # A card link wrapping headings and paragraphs: keep its target.
            body = blocks(kid, base)
            url = urljoin(base, kid.attrs["href"])
            linked, n = re.subn(r"^(#{1,6} )(?!.*\]\()(.+)$",
                                lambda m: f"{m[1]}[{label(m[2])}]({url})",
                                body, count=1, flags=re.M)
            if body:
                out.append(linked if n else f"{body}\n\n<{url}>")
        else:
            body = blocks(kid, base)
            if body:
                out.append(body)
    flush()
    return "\n\n".join(out)


def pages(site, excludes):
    """Yield (html_path, md_relpath, url_path, tree) for every content page."""
    for path in sorted(site.rglob("*.html")):
        rel = path.relative_to(site).as_posix()
        if path.name == "404.html" or rel.startswith("404/"):
            continue
        if any(fnmatch.fnmatch(rel, pat) for pat in excludes):
            continue
        tree = Tree(path.read_text(encoding="utf-8", errors="replace")).root
        if any(n.tag == "meta" and n.attrs.get("http-equiv", "").lower() == "refresh"
               and re.match(r"\s*[0-5]\s*;\s*url=", n.attrs.get("content", ""), re.I)
               for n in walk(tree)):
            continue
        url = rel[: -len("index.html")] if path.name == "index.html" else rel
        sibling = url.rstrip("/") + ".md"
        shipped = (url.endswith("/") and (site / sibling).is_file()
                   and not (site / (url.rstrip("/") + ".html")).is_file())
        yield path, sibling if shipped else rel[:-5] + ".md", url, tree


def meta(tree, url):
    title = next((" ".join(text_of(n, raw=True).split())
                  for n in walk(tree) if n.tag == "title"), "")
    desc = next((n.attrs.get("content") or "" for n in walk(tree)
                 if n.tag == "meta" and n.attrs.get("name") == "description"), "")
    return (title or url or "Home").replace("<", "\\<"), " ".join(desc.split()).replace("<", "\\<")


def label(text):
    return text.replace("[", "(").replace("]", ")")


def is_authored(site, path, md_rel, authored):
    rel = path.relative_to(site).as_posix()
    return md_rel != rel[:-5] + ".md" or any(fnmatch.fnmatch(rel, p) for p in authored)


def build(site, base, title, summary, excludes, authored=()):
    sections = {}
    found = list(pages(site, excludes))
    tops = {url.split("/")[0] for _, _, url, _ in found if "/" in url.rstrip("/")}
    for path in stale_markdown(site, base, {md_rel for _, md_rel, _, _ in found}):
        path.unlink()
    llms = site / "llms.txt"
    # A hand-written llms.txt is kept; the generated list is appended below it.
    head = llms.read_text(encoding="utf-8").split(BEGIN)[0].rstrip() if llms.exists() else ""
    for path, md_rel, url, tree in found:
        page_url = urljoin(base, quote(url))
        page_title, desc = meta(tree, url)
        body = blocks(content_root(tree), page_url)
        if not re.search(r"^# ", body, re.M):
            body = f"# {page_title}\n\n{body}"
        # Hand-written Markdown (--authored, or a shipped sibling) is only linked.
        if not ((site / md_rel).is_file() and is_authored(site, path, md_rel, authored)):
            (site / md_rel).write_text(f"{body.strip()}\n\nSource: {page_url}\n", encoding="utf-8")
        if f"]({urljoin(base, quote(md_rel))})" in head:
            continue
        top = url.split("/")[0]
        section = top.replace("-", " ").title() if top in tops else "Pages"
        item = f"- [{label(page_title)}]({urljoin(base, quote(md_rel))})"
        sections.setdefault(section, []).append(f"{item}: {desc}" if desc else item)

    head = head or f"# {title}\n\n> {summary}"
    order = sorted(sections, key=lambda s: (s != "Pages", s))
    body = "\n\n".join(f"## {s}\n\n" + "\n".join(sections[s]) for s in order)
    llms.write_text(f"{head}\n\n{BEGIN}\n\n{body}\n", encoding="utf-8")
    return len(found)


def words(text):
    return set(re.findall(r"[^\W_]{3,}", text.lower()))


def visible_words(tree):
    """Page words, extracted without the Markdown renderer."""
    out = []

    def visit(node):
        for kid in node.kids:
            if isinstance(kid, str):
                out.append(kid)
            elif not hidden(kid):
                visit(kid)
                out.append(" ")

    visit(content_root(tree))
    return words("".join(out))


LINK_ITEM = re.compile(r"^\s*[-*] \[(?:[^\[\]]|\[[^\]]*\])*\]\(([^)\s]+)\)")
# Any tag, comment or doctype. Autolinks (<https://...>) and escaped \\< do not match.
HTML_TAG = re.compile(r"(?<!\\)<(!--|!doctype\b|/?[a-z][a-z0-9-]*(?=[\s/>]))", re.I)


def prose(markdown):
    """Markdown with fenced and inline code removed."""
    text = re.sub(r"^[ \t>]*(?:(?:[-*]|\d+\.)[ \t]+)?(```+|~~~+).*?^[ \t>]*\1[ \t]*$", "",
                  markdown, flags=re.M | re.S)
    return re.sub(r"(?<!`)(`+)(?!`)(?:(?!\n\s*\n).)+?(?<!`)\1(?!`)", "", text, flags=re.S)


def parse_llms(text):
    """Return (errors, links listed under an H2) for an llms.txt document."""
    errors, links, sections = [], set(), {}
    lines = [line for line in text.lstrip("\ufeff").strip().split("\n") if line.strip()]
    if not lines:
        return ["llms.txt: missing or empty"], links
    if not lines[0].startswith("# "):
        errors.append("llms.txt: first line is not an H1 title")
    if len(lines) < 2 or not lines[1].startswith(">") or not lines[1].lstrip("> ").strip():
        errors.append("llms.txt: no blockquote summary after the title")
    if sum(line.startswith("# ") for line in prose(text).split("\n")) > 1:
        errors.append("llms.txt: more than one H1")
    current = None
    for line in lines[1:]:
        if line.startswith("## "):
            current = line[3:]
            sections.setdefault(current, 0)
        elif current is not None:
            if line.strip() == BEGIN:
                continue
            if match := LINK_ITEM.match(line):
                sections[current] += 1
                links.add(match[1])
            else:
                errors.append(f"llms.txt: section '{current}' has a line that is not a link "
                              f"item: {line.strip()[:60]}")
    if HTML_TAG.search(prose(text).replace(BEGIN, "")):
        errors.append("llms.txt: contains HTML")
    if not sections:
        errors.append("llms.txt: no H2 section")
    errors += [f"llms.txt: section '{name}' has no link list" for name, n in sections.items() if not n]
    return errors, links


def resolves(site, base, url, external, redirects):
    """Whether a same-site URL is served by a file in the built directory."""
    path = unquote(urlsplit(url).path)
    rel = path.removeprefix(urlsplit(base).path).lstrip("/")
    if any(fnmatch.fnmatch(rel, p) for p in external) or path.rstrip("/") in redirects:
        return True
    options = [rel, f"{rel.rstrip('/')}/index.html".lstrip("/"), f"{rel.rstrip('/')}.html"]
    return any((site / c).is_file() for c in options)


def targets(markdown):
    """Link, image and autolink destinations outside code."""
    text = prose(markdown)
    return set(re.findall(r"\]\(([^)\s]+)\)", text)) | set(re.findall(r"<(https?://[^>\s]+)>", text))


def stale_markdown(site, base, current):
    """Generated Markdown (it ends in a Source line) whose page no longer exists."""
    mark = re.compile(r"\nSource: " + re.escape(base) + r"\S*\s*\Z")
    return [p for p in sorted(site.rglob("*.md"))
            if p.relative_to(site).as_posix() not in current
            and mark.search(p.read_text(encoding="utf-8", errors="replace"))]


def check(site, base, excludes, authored=(), external=()):
    errors = []
    llms = site / "llms.txt"
    text = llms.read_text(encoding="utf-8") if llms.is_file() else ""
    errors, links = parse_llms(text)
    redirects = set()
    if (site / "_redirects").is_file():
        for line in (site / "_redirects").read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                redirects.add(line.split()[0].rstrip("/"))
    host = urlsplit(base).netloc

    def broken(link, parent):
        url = urljoin(parent, link)
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and parts.netloc == host
                and not resolves(site, base, url, external, redirects))

    every = targets(text)
    errors += [f"llms.txt: broken link {link}" for link in sorted(every) if broken(link, base)]
    local = {unquote(urlsplit(urljoin(base, link)).path).removeprefix(urlsplit(base).path).lstrip("/")
             for link in links if urlsplit(urljoin(base, link)).netloc == host}

    count = 0
    urls = set()
    for path, md_rel, url, tree in pages(site, excludes):
        count += 1
        urls.add(url)
        md = site / md_rel
        if not md.is_file():
            errors.append(f"{url or '/'}: no Markdown version ({md_rel})")
            continue
        body = md.read_text(encoding="utf-8")
        content = re.sub(r"^(#.*|Source:.*)$", "", body, flags=re.M).strip()
        # A page that consists of headings only is not empty.
        if not body.strip() or (not content and visible_words(tree) - words(body)):
            errors.append(f"{md_rel}: empty")
        elif HTML_TAG.search(prose(body)):
            errors.append(f"{md_rel}: is HTML, not Markdown")
        else:
            want = visible_words(tree)
            if want and len(want & words(body)) / len(want) < 0.8:
                errors.append(f"{md_rel}: does not correspond to its page")
        page_url = urljoin(base, quote(url))
        for link in sorted(targets(body)):
            if broken(link, page_url):
                errors.append(f"{md_rel}: broken link {link}")
        if md_rel not in local:
            errors.append(f"llms.txt: {md_rel} is not linked")
    current = {md_rel for _, md_rel, _, _ in pages(site, excludes)}
    errors += [f"{p.relative_to(site).as_posix()}: orphaned Markdown, its page no longer exists"
               for p in stale_markdown(site, base, current)]
    if not count:
        errors.append("no HTML pages found; wrong SITE_DIR?")

    # Every sitemap entry must be a page we checked (or a deliberate skip).
    for sitemap in site.glob("sitemap*.xml"):
        for loc in re.findall(r"<loc>\s*([^<\s]+)", sitemap.read_text(encoding="utf-8")):
            rel = unquote(urlsplit(loc).path).removeprefix(urlsplit(base).path).lstrip("/")
            if rel.endswith(".xml") or rel in urls:
                continue
            candidates = [rel, f"{rel.rstrip('/')}/index.html".lstrip("/"), f"{rel}.html"]
            if not any((site / c).is_file() for c in candidates):
                errors.append(f"sitemap: {loc} has no built page")
    return count, errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["build", "check"])
    ap.add_argument("site", type=Path)
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--title", default="")
    ap.add_argument("--summary", default="")
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--authored", action="append", default=[],
                    help="HTML glob whose existing Markdown is a hand-written source")
    ap.add_argument("--external-path", action="append", default=[],
                    help="path glob served outside SITE_DIR (dynamic route); say why in a comment")
    args = ap.parse_args(argv)
    base = args.base_url.rstrip("/") + "/"
    if args.command == "build":
        if not args.title or not args.summary:
            ap.error("build needs --title and --summary")
        n = build(args.site, base, args.title, args.summary, args.exclude, args.authored)
        print(f"llms-md: wrote {n} Markdown pages and llms.txt")
        return 0
    n, errors = check(args.site, base, args.exclude, args.authored, args.external_path)
    for error in errors:
        print(f"llms-md: {error}", file=sys.stderr)
    print(f"llms-md: checked {n} pages, {len(errors)} problems")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
