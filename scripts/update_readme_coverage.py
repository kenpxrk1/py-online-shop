from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- COVERAGE:START -->"
END = "<!-- COVERAGE:END -->"


def coverage_percent(report: Path) -> float:
    try:
        root = ElementTree.parse(report).getroot()
        if root.tag != "coverage":
            raise ValueError
        covered = total = 0
        for metric in ("lines", "branches"):
            hits = int(root.attrib[f"{metric}-covered"])
            count = int(root.attrib[f"{metric}-valid"])
            if not 0 <= hits <= count:
                raise ValueError
            covered += hits
            total += count
        if not total:
            raise ValueError
        return 100 * covered / total
    except (ElementTree.ParseError, KeyError, ValueError) as error:
        raise ValueError(f"Некорректный отчёт покрытия {report}") from error


def update_readme(directory: Path) -> None:
    percent = coverage_percent(directory / "coverage.xml")
    readme = directory / "README.md"
    content = readme.read_text(encoding="utf-8", newline="")
    if (
        content.count(START) != 1
        or content.count(END) != 1
        or content.index(START) > content.index(END)
    ):
        raise ValueError("Проверьте маркеры COVERAGE в README.md")
    prefix = content.split(START)[0]
    suffix = content.split(END)[1]
    newline = "\r\n" if "\r\n" in content else "\n"
    block = newline.join((START, f"**Общее покрытие — {percent:.1f}%**", END))
    readme.write_text(prefix + block + suffix, encoding="utf-8", newline="")


if __name__ == "__main__":
    try:
        update_readme(ROOT)
    except (OSError, ValueError) as error:
        raise SystemExit(f"Не удалось обновить README.md. {error}") from None
