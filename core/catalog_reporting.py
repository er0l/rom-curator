"""Readable presentation of saved master catalog observations."""

from __future__ import annotations

import io
import shutil

from core.reporting import _format_bytes

try:
    from rich.console import Console
    from rich.table import Table
    from rich.text import Text
except ImportError:  # pragma: no cover - minimal installations
    Console = Table = Text = None


def render_catalog_report(report: dict) -> str:
    """Render without accessing the library or changing the JSON report data."""
    output = io.StringIO()
    console = Console(file=output, width=shutil.get_terminal_size((120, 24)).columns,
                      color_system=None) if Console else None

    def line(value: str = '') -> None:
        if console:
            console.print(Text(value))
        else:
            output.write(value + '\n')

    def table(title: str, columns: list[str], rows: list[list[str]]) -> None:
        if console:
            rendered = Table(title=title)
            for index, column in enumerate(columns):
                rendered.add_column(column, justify='left' if index == 0 else 'right')
            for row in rows:
                rendered.add_row(*(Text(value) for value in row))
            console.print(rendered)
        else:
            line(title)
            widths = [max(len(column), *(len(row[i]) for row in rows))
                      for i, column in enumerate(columns)]
            line(' | '.join(column.ljust(widths[i]) for i, column in enumerate(columns)))
            line('-+-'.join('-' * width for width in widths))
            for row in rows:
                line(' | '.join(value.ljust(widths[i]) for i, value in enumerate(row)))

    totals = report['totals']
    line('Master catalog: ' + report['database'])
    line('Saved observations; this report does not scan the library.')
    line(f"Game entries present: {totals.get('game_entries_present', 0):,} | "
         f"Files: {totals.get('files', 0):,} | Size: {_format_bytes(totals.get('bytes', 0))}")
    line('Game entries are not deduplicated titles; files include ROM components and media.')
    line()
    rows = []
    unavailable = 0
    for system in report['systems']:
        counts = report['system_totals'].get(system['system'], {})
        if system['status'] == 'unavailable' and not counts:
            unavailable += 1
            continue
        rows.append([system['system'], f"{counts.get('game_entries_present', 0):,}",
                     f"{counts.get('files', 0):,}", _format_bytes(counts.get('bytes', 0)),
                     *(f"{counts.get(kind, 0):,}" for kind in ('image', 'video', 'manual')),
                     system['status']])
    if rows:
        table('Systems', ['System', 'Games', 'Files', 'Size', 'Images', 'Videos', 'Manuals', 'Status'], rows)
    if unavailable:
        line(f'{unavailable:,} unavailable system(s) with no saved files; mapped systems are optional.')
    line('Counts for unavailable or failed systems may reflect older observations.')
    summary = [
        ['Missing game entries', totals.get('game_entries_missing', 0)],
        ['Missing previously observed files', totals.get('missing_files', 0)],
        ['Current text metadata fields', totals.get('current_metadata_fields', 0)],
        ['Files with current SHA-256 verification', totals.get('verified_file_hashes', 0)],
    ]
    summary.extend(['XML media references: ' + status, count]
                   for status, count in sorted(report['media_links'].items()))
    summary.append(['Media files without XML references', report['unreferenced_media_files']])
    table('Metadata and checks', ['Measure', 'Count'], [[name, f'{count:,}'] for name, count in summary])
    line('Unreferenced media is not proof of orphaned files.')
    if report['issues_by_kind']:
        table('Issues from latest observation of each selected system', ['Issue', 'Count'],
              [[kind.replace('_', ' '), f'{count:,}'] for kind, count in sorted(report['issues_by_kind'].items())])
    else:
        line('No issues recorded in the latest observations of the selected systems.')
    if report.get('library_issues_by_kind'):
        table('Library-wide issues from latest scan/update', ['Issue', 'Count'],
              [[kind.replace('_', ' '), f'{count:,}'] for kind, count in sorted(report['library_issues_by_kind'].items())])
    return output.getvalue().rstrip()
