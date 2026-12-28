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
