from app.ingestion.converter import MarkdownConverter


def convert(xhtml, resolve=None):
    return MarkdownConverter(resolve).convert(xhtml)


def test_headings_lists_and_inline_marks():
    md = convert("<h2>Goals</h2><ul><li>One <strong>bold</strong></li><li>Two<ul><li>Nested</li></ul></li></ul>"
                 "<p>Use <code>kubectl</code> and <a href='https://x.example'>docs</a>.</p>")
    assert "## Goals" in md
    assert "- One **bold**\n- Two\n  - Nested" in md
    assert "Use `kubectl` and [docs](https://x.example)." in md


def test_table_becomes_markdown_table_with_escaped_pipes():
    md = convert("<table><tbody><tr><th>A</th><th>B</th></tr><tr><td>1|2</td><td>x</td></tr></tbody></table>")
    assert md.strip().splitlines() == ["| A | B |", "| --- | --- |", "| 1\\|2 | x |"]


def test_code_macro_keeps_cdata_and_language():
    md = convert('<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">yaml</ac:parameter>'
                 "<ac:plain-text-body><![CDATA[a:\n  b: 1 < 2\n\n  c: 3]]></ac:plain-text-body></ac:structured-macro>")
    assert md.strip() == "```yaml\na:\n  b: 1 < 2\n\n  c: 3\n```"


def test_panels_status_toc_and_mentions():
    md = convert(
        '<ac:structured-macro ac:name="toc"/>'
        '<ac:structured-macro ac:name="warning"><ac:rich-text-body><p>Careful</p></ac:rich-text-body></ac:structured-macro>'
        '<p>State: <ac:structured-macro ac:name="status"><ac:parameter ac:name="title">DONE</ac:parameter></ac:structured-macro>'
        ' owner <ac:link><ri:user ri:account-id="u1"/></ac:link></p>',
        resolve=lambda account_id: "Ada Lovelace")
    assert "> **Warning:** Careful" in md
    assert "State: [DONE] owner @Ada Lovelace" in md
    assert "toc" not in md.lower()
