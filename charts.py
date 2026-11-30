"""График полноты сложной серии по исходному плану, без внешних библиотек."""
from collections import Counter
from html import escape
from tempfile import NamedTemporaryFile
from pathlib import Path


def write_coverage_chart(folder, rows):
    """Для каждой модели показываем с меткой / запланировано во всех условиях."""
    totals = {}
    for row in rows:
        counts = totals.setdefault(row["model"], Counter())
        counts["parsed"] += row["parsed"]
        counts["planned"] += row["planned"]
    height = 74 + 42 * len(totals)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="780" height="{}">'.format(height),
           '<title>Охват в сложной серии по всем условиям</title>',
           '<rect width="100%" height="100%" fill="white"/>',
           '<g font-family="Arial,sans-serif" font-size="15" fill="#202529">',
           '<text x="14" y="27" font-size="19">Охват в сложной серии по всем условиям</text>']
    if not totals:
        svg.append('<text x="14" y="60">В плане нет сложной серии.</text>')
    for i, (model, counts) in enumerate(totals.items()):
        y = 52 + i * 42
        n, total = counts["parsed"], counts["planned"]
        svg.append('<text x="14" y="{}">{}</text>'.format(y + 14, escape(model)))
        svg.append('<rect x="224" y="{}" width="365" height="17" fill="#e2e7e9"/>'.format(y))
        svg.append('<rect x="224" y="{}" width="{:.2f}" height="17" fill="#326179"/>'.format(y, 365 * n / total))
        svg.append('<text x="604" y="{}">{} / {} ({:.1%})</text>'.format(y + 14, n, total, n / total))
    svg.append('</g></svg>')
    stream = NamedTemporaryFile("w", encoding="utf-8", dir=str(folder), delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            stream.write("\n".join(svg))
        pending.replace(folder / "coverage.svg")
    finally:
        if pending.exists():
            pending.unlink()
