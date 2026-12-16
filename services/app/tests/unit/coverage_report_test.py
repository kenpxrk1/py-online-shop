import pytest
from scripts.update_readme_coverage import END, START, update_readme


def test_readme_coverage_counts_lines_and_branches(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text(f"Shop\n{START}\nold\n{END}\nTests\n")
    (tmp_path / "coverage.xml").write_text(
        '<coverage lines-valid="8" lines-covered="6" branches-valid="2" branches-covered="1"/>'
    )
    update_readme(tmp_path)
    assert readme.read_text() == f"Shop\n{START}\n**Общее покрытие — 70.0%**\n{END}\nTests\n"


def test_invalid_or_missing_coverage_preserves_readme(tmp_path):
    readme = tmp_path / "README.md"
    original = f"{START}\nold\n{END}"
    readme.write_text(original)
    with pytest.raises(FileNotFoundError):
        update_readme(tmp_path)
    for xml in [
        "<coverage",
        "<coverage/>",
        '<coverage lines-valid="8" lines-covered="9" branches-valid="0" branches-covered="0"/>',
    ]:
        (tmp_path / "coverage.xml").write_text(xml)
        with pytest.raises(ValueError):
            update_readme(tmp_path)
    assert readme.read_text() == original
