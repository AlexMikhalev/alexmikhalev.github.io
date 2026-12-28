"""Run: python3 -m unittest discover -s <this directory> -p 'test_llms_md.py'"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import llms_md  # noqa: E402

BASE = "https://example.test/"
PAGE = """<!doctype html><html><head><title>{title}</title>
<meta name="description" content="About {title}"></head><body>
<nav><a href="/">Home</a></nav><main><h1>{title}</h1>
<p>Knowledge graphs for <a href="/docs/">engineers</a> with <code>automata</code>.</p>
<ul><li>first item<li>second item</ul><pre><code class="language-rust">fn main() {{}}</code></pre>
<table><tr><th>Name</th><th>Value</th></tr><tr><td>alpha</td><td>beta</td></tr></table>
</main></body></html>"""


class LlmsMdTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.site = Path(tmp.name)
        self.write("index.html", PAGE.format(title="Home"))
        self.write("docs/index.html", PAGE.format(title="Docs"))
        self.write("docs/start.html", PAGE.format(title="Start"))
        self.write("404.html", "<html><body>missing</body></html>")
        self.write("old/index.html", '<meta http-equiv="refresh" content="0; url=/docs/">')

    def write(self, rel, text):
        path = self.site / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def build(self):
        return llms_md.main(["build", str(self.site), "--base-url", BASE,
                             "--title", "Example", "--summary", "An example."])

    def errors(self):
        return llms_md.check(self.site, BASE, [])[1]

    def test_valid_build_passes(self):
        self.build()
        self.assertEqual(self.errors(), [])
        self.assertEqual(llms_md.main(["check", str(self.site), "--base-url", BASE]), 0)
        md = (self.site / "docs/start.md").read_text()
        for part in ("# Start", "[engineers](https://example.test/docs/)", "`automata`",
                     "- first item\n- second item", "```rust\nfn main() {}", "| alpha | beta |"):
            self.assertIn(part, md)
        self.assertNotIn("[Home]", md)
        self.assertFalse((self.site / "404.md").exists())
        self.assertFalse((self.site / "old/index.md").exists())

    def test_hidden_panels_and_icon_cells_are_kept(self):
        self.write("tabs/index.html", "<html><body><main><h1>Tabs</h1>"
                   '<div hidden><a href="/dl/">Linux download</a></div><table>'
                   '<tr><th>Local</th><td><i class="fa-solid fa-check" aria-hidden="true"></i></td></tr>'
                   "</table></main></body></html>")
        self.write("dl/index.html", PAGE.format(title="Downloads"))
        self.build()
        md = (self.site / "tabs/index.md").read_text()
        self.assertIn("[Linux download](https://example.test/dl/)", md)
        self.assertIn("| Local | Yes |", md)
        self.assertEqual(self.errors(), [])

    def test_heading_only_page_is_not_empty(self):
        self.write("embed.html", "<html><body><header><h1>Embed example</h1></header>"
                                 "<div></div></body></html>")
        self.build()
        self.assertEqual(self.errors(), [])

    def test_authored_markdown_is_not_overwritten(self):
        source = "# Start\n\nKnowledge graphs for engineers with automata, first item second item, fn main Name Value alpha beta\n"
        self.write("docs/start.md", source)
        llms_md.main(["build", str(self.site), "--base-url", BASE, "--title", "Example",
                      "--summary", "An example.", "--authored", "docs/*.html"])
        self.assertEqual((self.site / "docs/start.md").read_text(), source)
        self.assertEqual(self.errors(), [])

    def test_rebuild_is_idempotent_and_keeps_hand_written_intro(self):
        self.write("llms.txt", "# Mine\n\n> Curated.\n")
        self.build()
        first = (self.site / "llms.txt").read_text()
        self.build()
        self.assertEqual((self.site / "llms.txt").read_text(), first)
        self.assertTrue(first.startswith("# Mine\n\n> Curated.\n"))

    def test_links_wrapping_blocks_keep_their_target(self):
        self.write("cards.html", "<html><body><main><h1>Cards</h1>"
                   '<a class="card" href="/docs/"><span>core</span><h3>Docs card</h3><p>Read it.</p></a>'
                   '<a href="/docs/start.html"><div>No heading here</div></a></main></body></html>')
        self.build()
        md = (self.site / "cards.md").read_text()
        self.assertIn("### [Docs card](https://example.test/docs/)", md)
        self.assertIn("No heading here\n\n<https://example.test/docs/start.html>", md)
        self.assertEqual(self.errors(), [])

    def test_shipped_sibling_markdown_is_used_and_not_listed_twice(self):
        source = "# Docs\n\nKnowledge graphs for engineers with automata. first item second " \
                 "item fn main Name Value alpha beta\n"
        self.write("docs.md", source)
        self.write("llms.txt", f"# Mine\n\n> Curated.\n\n## Posts\n\n- [Docs]({BASE}docs.md)\n")
        self.build()
        self.assertEqual((self.site / "docs.md").read_text(), source)
        self.assertFalse((self.site / "docs/index.md").exists())
        self.assertEqual((self.site / "llms.txt").read_text().count("docs.md"), 1)
        self.assertEqual(self.errors(), [])
        (self.site / "docs.md").unlink()
        self.assertIn("docs/: no Markdown version (docs/index.md)", self.errors())

    def test_adjacent_inline_elements_stay_separate_words(self):
        self.write("tags.html", "<html><body><main><h1>Tags</h1><div><span>Rust</span>"
                   '<span>AI</span></div><p><a href="/docs/">One</a><a href="/">Two</a></p>'
                   "</main></body></html>")
        self.build()
        md = (self.site / "tags.md").read_text()
        self.assertIn("Rust AI", md)
        self.assertIn("[One](https://example.test/docs/) [Two](https://example.test/)", md)

    def test_llms_without_blockquote_or_section_links_fails(self):
        self.build()
        llms = self.site / "llms.txt"
        good = llms.read_text()
        llms.write_text(good.replace("> An example.\n", ""))
        self.assertEqual(self.errors(), ["llms.txt: no blockquote summary after the title"])
        llms.write_text(good + "\n## Empty\n")
        self.assertEqual(self.errors(), ["llms.txt: section 'Empty' has no link list"])
        llms.write_text("# T\n\n> S.\n\n" + "- [Docs](docs/index.md)\n## X\n- [Home](index.md)\n")
        self.assertIn("llms.txt: docs/index.md is not linked", self.errors())

    def test_html_fragments_fail_but_code_and_literal_brackets_pass(self):
        self.write("tags.html", "<html><body><main><h1>Tags</h1><p>Use &lt;div&gt; and "
                   "<code>&lt;span&gt;</code> here.</p><pre>&lt;p&gt;x&lt;/p&gt;</pre></main></body></html>")
        self.build()
        self.assertEqual(self.errors(), [])
        md = self.site / "tags.md"
        md.write_text(md.read_text() + "\n<div>Tags use and here</div>\n")
        self.assertEqual(self.errors(), ["tags.md: is HTML, not Markdown"])

    def test_empty_blockquote_and_other_block_tags_fail(self):
        self.build()
        llms = self.site / "llms.txt"
        good = llms.read_text()
        llms.write_text(good.replace("> An example.", ">"))
        self.assertEqual(self.errors(), ["llms.txt: no blockquote summary after the title"])
        llms.write_text(good)
        md = self.site / "docs/start.md"
        body = md.read_text()
        for tag in ("aside", "dl", "figure", "details"):
            md.write_text(f"{body}\n<{tag}>x</{tag}>\n")
            self.assertEqual(self.errors(), ["docs/start.md: is HTML, not Markdown"], tag)

    def test_wrapped_or_comment_prefixed_html_and_missing_page_link_fail(self):
        self.build()
        md = self.site / "docs/start.md"
        body = md.read_text()
        for wrapped in (f"<!-- c -->\n<html>\n{body}", f"<main><p>{body}</p></main>",
                        f"<article>\n{body}", f"<p>{body}"):
            md.write_text(wrapped)
            self.assertEqual(self.errors(), ["docs/start.md: is HTML, not Markdown"], wrapped[:20])
        md.write_text(f"{body}\n[Gone](missing/index.md)\n")
        self.assertEqual(self.errors(), ["docs/start.md: broken link missing/index.md"])

    def test_broken_link_inside_markdown_fails(self):
        self.write("shot.html", '<html><body><main><h1>Shot</h1><img src="/a.png" alt="shot">'
                   '<a href="/docs">ok</a><a href="/api/x">api</a></main></body></html>')
        self.build()
        self.assertEqual(llms_md.check(self.site, BASE, [], external=["api/*"])[1],
                         ["shot.md: broken link https://example.test/a.png"])
        self.write("a.png", "x")
        self.assertEqual(llms_md.check(self.site, BASE, [], external=["api/*"])[1], [])

    def test_visible_control_text_is_kept(self):
        self.write("form.html", '<html><body><main><h1>Claim</h1><form><input placeholder="Your email">'
                   '<input type="submit" value="Send it"><button>Claim My Forge</button></form></main></body></html>')
        self.build()
        md = (self.site / "form.md").read_text()
        for part in ("(Field: Your email)", "Send it", "Claim My Forge"):
            self.assertIn(part, md)

    def test_any_html_tag_fails_whatever_the_provenance(self):
        self.build()
        md = self.site / "docs/start.md"
        good = md.read_text()
        for tag in ("aside", "details", "canvas", "dialog", "time", "my-widget"):
            md.write_text(good.replace("# Start", f"# Start\n\n<{tag}>x</{tag}>"))
            self.assertIn("docs/start.md: is HTML, not Markdown", self.errors(), tag)
            self.assertIn("docs/start.md: is HTML, not Markdown",
                          llms_md.check(self.site, BASE, [], authored=["docs/*"])[1], tag)

    def test_llms_sections_hold_only_link_items(self):
        self.build()
        llms = self.site / "llms.txt"
        good = llms.read_text()
        for line in ("Not a list.", "### Nested", "<div>x</div>"):
            llms.write_text(good + line + "\n")
            self.assertTrue(any("not a link item" in e for e in self.errors()), line)

    def test_missing_autolink_target_fails(self):
        self.write("auto.html", "<html><body><main><h1>Auto</h1>"
                   '<a href="/gone/"><div>Card without heading</div></a></main></body></html>')
        self.build()
        self.assertEqual(self.errors(), ["auto.md: broken link https://example.test/gone/"])

    def test_orphaned_generated_markdown_fails_and_rebuild_removes_it(self):
        self.build()
        (self.site / "docs/start.html").unlink()
        llms = self.site / "llms.txt"
        llms.write_text("\n".join(x for x in llms.read_text().split("\n") if "start.md" not in x))
        self.write("NOTES.md", "# Notes\n")
        self.assertEqual(self.errors(),
                         ["docs/start.md: orphaned Markdown, its page no longer exists"])
        self.build()
        self.assertFalse((self.site / "docs/start.md").exists())
        self.assertTrue((self.site / "NOTES.md").exists())
        self.assertEqual(self.errors(), [])

    def test_html_in_shipped_sibling_markdown_fails(self):
        source = "# Docs\n\nKnowledge graphs for engineers with automata. first item second " \
                 "item fn main Name Value alpha beta\n"
        self.write("docs.md", f"<div>\n{source}\n</div>\n")
        self.build()
        self.assertIn("<div>", (self.site / "docs.md").read_text())
        self.assertIn("docs.md: is HTML, not Markdown", self.errors())

    def test_new_page_without_markdown_fails(self):
        self.build()
        self.write("new/index.html", PAGE.format(title="New"))
        self.assertIn("new/: no Markdown version (new/index.md)", self.errors())
        self.assertEqual(llms_md.main(["check", str(self.site), "--base-url", BASE]), 1)

    def test_unlinked_page_fails(self):
        self.build()
        llms = self.site / "llms.txt"
        llms.write_text("\n".join(line for line in llms.read_text().split("\n")
                                  if "docs/start.md" not in line))
        self.assertEqual(self.errors(), ["llms.txt: docs/start.md is not linked"])

    def test_empty_html_or_unrelated_markdown_fails(self):
        self.build()
        for body, expected in (("", "empty"), ("<!DOCTYPE html><p>x</p>", "is HTML"),
                               ("# Docs\n\nsomething else entirely\n", "does not correspond")):
            (self.site / "docs/index.md").write_text(body)
            self.assertTrue(any(expected in e for e in self.errors()), (body, self.errors()))

    def test_broken_link_and_invalid_llms_fail(self):
        self.build()
        llms = self.site / "llms.txt"
        llms.write_text(llms.read_text() + "- [Gone](gone.md)\n")
        self.assertIn("llms.txt: broken link gone.md", self.errors())
        llms.write_text("<!DOCTYPE html>")
        self.assertIn("llms.txt: first line is not an H1 title", self.errors())
        llms.unlink()
        self.assertIn("llms.txt: missing or empty", self.errors())

    def test_sitemap_entry_without_page_fails(self):
        self.build()
        self.write("sitemap.xml", f"<urlset><url><loc>{BASE}docs/</loc></url>"
                                  f"<url><loc>{BASE}ghost/</loc></url></urlset>")
        self.assertEqual(self.errors(), [f"sitemap: {BASE}ghost/ has no built page"])


if __name__ == "__main__":
    unittest.main()
