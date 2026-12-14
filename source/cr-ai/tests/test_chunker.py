from app.ingestion.chunker import chunk_markdown
from app.textutil import count_tokens


def sentences(prefix, n):
    return " ".join(f"{prefix} sentence number {i} describes one more detail of the design." for i in range(n))


def test_long_section_is_split_within_max_with_overlap():
    md = "# Title\n\n" + sentences("Alpha", 60)
    chunks = chunk_markdown(md, min_tokens=300, max_tokens=800, overlap_tokens=80)
    assert len(chunks) >= 2
    assert all(c.tokens <= 800 for c in chunks)
    first_tail = chunks[0].text.split(". ")[-1]
    assert first_tail.strip(". ") in chunks[1].text  # last sentence of chunk 1 repeats at the start of chunk 2


def test_table_and_code_are_never_split():
    rows = "\n".join(f"| row{i} | {'x' * 60} |" for i in range(40))
    table = f"| a | b |\n| --- | --- |\n{rows}"
    code = "```yaml\n" + "\n\n".join(f"key{i}: {'v' * 50}" for i in range(30)) + "\n```"
    md = f"# T\n\n{sentences('Intro', 30)}\n\n{table}\n\n{sentences('Mid', 30)}\n\n{code}"
    chunks = chunk_markdown(md, 300, 800, 80)
    holding_table = [c for c in chunks if "| row0 |" in c.text]
    assert len(holding_table) == 1 and "| row39 |" in holding_table[0].text
    holding_code = [c for c in chunks if "key0:" in c.text]
    assert len(holding_code) == 1 and "key29:" in holding_code[0].text and holding_code[0].text.rstrip().endswith("```")


def test_small_sections_merge_and_large_ones_stay_apart():
    small = "# Page\n\n## One\n\nShort text.\n\n## Two\n\nAlso short.\n"
    merged = chunk_markdown(small, 300, 800, 80)
    assert len(merged) == 1 and "## One" in merged[0].text and "## Two" in merged[0].text

    big = f"## One\n\n{sentences('A', 25)}\n\n## Two\n\n{sentences('B', 25)}\n"
    parts = chunk_markdown(big, 300, 800, 80)
    assert [p.section for p in parts] == ["One", "Two"]
    assert all(count_tokens(p.text) >= 300 for p in parts)


def test_section_path_follows_heading_hierarchy():
    chunks = chunk_markdown(f"# Top\n\n## Mid\n\n### Leaf\n\n{sentences('Z', 40)}", 300, 800, 80)
    assert chunks[0].path[:3] == ["Top", "Mid", "Leaf"][: len(chunks[0].path)]
    assert chunks[-1].path == ["Top", "Mid", "Leaf"]
