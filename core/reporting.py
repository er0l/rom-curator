"""Inventory reporting."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
import sqlite3

from .database import InventoryDatabase

try:
    from rich.console import Console
    from rich.markup import escape as markup_escape
    from rich.table import Table
except ImportError:  # pragma: no cover
    Console = None
    markup_escape = None  # type: ignore[assignment]
    Table = None


@dataclass(frozen=True)
class SystemTotals:
    system: str
    files: int
    games: int
    size: int


@dataclass(frozen=True)
class InventoryOverview:
    files: int
    games: int
    size: int
    systems: tuple[SystemTotals, ...]


def inventory_overview(connection: sqlite3.Connection,
                       mappings: dict[str, dict[str, object]] | None = None,
                       systems: list[str] | None = None) -> InventoryOverview:
    """Read shared report/dashboard totals without schema changes or filesystem walks.

    Only folder-based systems collapse game-data files into immediate game
    folders. Strip the mapped NAS prefix, including nested system paths, first.
    Other systems count individual ROM entries, as the per-system report does.
    """
    settings = [(key, str(meta.get("nas", key)), int(bool(meta.get("folder_based"))))
                for key, meta in (mappings or {}).items() if isinstance(meta, dict)]
    params = [value for row in settings for value in row]
    values = "VALUES " + ",".join("(?,?,?)" for _ in settings) if settings else "SELECT NULL,NULL,0 WHERE 0"
    where = ""
    if systems:
        where = "WHERE r.system IN (" + ",".join("?" for _ in systems) + ")"
        params.extend(systems)
    rows = connection.execute(f"""
        WITH settings(system,nas,folder_based) AS ({values}), entries AS (
            SELECT r.system, r.size, COALESCE(r.relative_path, r.filename) AS relative_path,
                   COALESCE(s.folder_based, 0) AS folder_based,
                   SUBSTR(r.relative_path, LENGTH(COALESCE(s.nas, r.system)) + 2) AS game_path
            FROM roms r LEFT JOIN settings s ON s.system=r.system {where}
        )
        SELECT system, COUNT(*), COUNT(DISTINCT
            CASE WHEN folder_based=1 AND INSTR(game_path,'/')>0
                 THEN SUBSTR(game_path,1,INSTR(game_path,'/')-1)
                 ELSE relative_path END), COALESCE(SUM(size),0)
        FROM entries GROUP BY system ORDER BY SUM(size) DESC, system
    """, params).fetchall()
    totals = tuple(SystemTotals(str(row[0]), int(row[1]), int(row[2]), int(row[3])) for row in rows)
    return InventoryOverview(sum(row.files for row in totals), sum(row.games for row in totals),
                             sum(row.size for row in totals), totals)


def print_inventory_overview(overview: InventoryOverview, *, limit: int = 5) -> None:
    """Compact startup report from the saved index; never save a report file."""
    console = Console() if Console else None
    _print_heading("Inventory overview (saved index)", console)
    _print_line(f"Games: {overview.games:,} | Files: {overview.files:,} | Systems: {len(overview.systems)} | Total size: {_format_bytes(overview.size)}", console)
    if overview.systems:
        _print_table("Largest systems", ["System", "Games", "Files", "Size"],
                     [(row.system, row.games, row.files, _format_bytes(row.size))
                      for row in overview.systems[:limit]], console)
    if len(overview.systems) > limit:
        _print_line(f"Showing {limit} of {len(overview.systems)} systems. Full breakdown: report", console)


def run_report(
    config: dict[str, object],
    mappings: dict[str, dict[str, object]] | None = None,
    systems: list[str] | None = None,
) -> None:
    paths = config.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError("Invalid config: expected 'paths' mapping")

    database_path = Path(str(paths["database"])).expanduser()
    if not database_path.exists():
        raise FileNotFoundError(f"Inventory database does not exist: {database_path}")

    # Systems where each game is a subfolder — file counts are misleading for these.
    folder_based: frozenset[str] = frozenset(
        s for s, meta in (mappings or {}).items()
        if isinstance(meta, dict) and meta.get("folder_based")
    )
    # Systems whose subfolder files are raw game data without region tags
    # (e.g. scummvm data files, megacd audio tracks).  These are excluded from
    # region breakdown and duplicate detection.  Systems like switch are
    # folder_based but their depth-3 files ARE the ROM with proper naming, so
    # they do NOT set subfolder_exclude.
    subfolder_exclude: frozenset[str] = frozenset(
        s for s, meta in (mappings or {}).items()
        if isinstance(meta, dict) and meta.get("subfolder_exclude")
    )

    # Build a reusable SQL fragment + params tuple that scopes every query to
    # the requested systems when --systems is given.
    if systems:
        placeholders = ",".join("?" * len(systems))
        sys_where = f"WHERE system IN ({placeholders})"   # standalone WHERE
        sys_and   = f"AND system IN ({placeholders})"     # appended AND
        sys_params: tuple = tuple(systems)
    else:
        sys_where = ""
        sys_and   = ""
        sys_params = ()

    reports_root = _reports_root(paths)
    console = Console(record=reports_root is not None) if Console else None

    with InventoryDatabase(database_path) as db:
        db.initialize()

        # --- Headline totals ------------------------------------------------
        # Share the dashboard's mapped-root game counts. Only folder-based
        # systems group data files; ordinary nested ROM folders stay individual.
        overview = inventory_overview(db.connection, mappings, systems)
        total_files, total_games, total_size = overview.files, overview.games, overview.size

        if systems:
            heading = f"Report ({', '.join(systems)}): {database_path}"
        else:
            heading = f"Inventory Report: {database_path}"
        _print_heading(heading, console)
        _print_line(f"Games: {total_games}", console)
        if total_games != total_files:
            _print_line(f"Files on disk: {total_files}", console)
        _print_line(f"Total size: {_format_bytes(total_size)}", console)

        # --- Systems by size ------------------------------------------------
        # When filtered to a specific set of systems show all of them (no LIMIT
        # truncation); for the full-archive view keep the top-25 cap.
        systems_rows = overview.systems if systems else overview.systems[:25]
        # When only one system is requested this table would be a single row —
        # skip it; the headline already shows the same numbers.
        if not systems or len(systems) > 1:
            _print_table(
                "Systems by Size",
                ["System", "Games", "Files", "Size"],
                [
                    (
                        row.system,
                        row.games,
                        row.files,
                        _format_bytes(row.size),
                    )
                    for row in systems_rows
                ],
                console,
            )

        # --- Top extensions -------------------------------------------------
        _print_table(
            "Top Extensions",
            ["Extension", "Files", "Size"],
            [
                (row["extension"] or "(none)", row["files"], _format_bytes(row["size"]))
                for row in db.fetch_all(
                    f"""
                    SELECT extension, COUNT(*) AS files, SUM(size) AS size
                    FROM roms
                    {sys_where}
                    GROUP BY extension
                    ORDER BY files DESC
                    LIMIT 25
                    """,
                    sys_params,
                )
            ],
            console,
        )

        # --- Largest ROMs ---------------------------------------------------
        largest_cols = ["Size", "Relative Path"] if systems and len(systems) == 1 else ["System", "Size", "Relative Path"]
        largest_rows_raw = db.fetch_all(
            f"""
            SELECT system, size, relative_path
            FROM roms
            {sys_where}
            ORDER BY size DESC
            LIMIT 20
            """,
            sys_params,
        )
        largest_rows = (
            [(_format_bytes(r["size"]), r["relative_path"]) for r in largest_rows_raw]
            if systems and len(systems) == 1
            else [(r["system"], _format_bytes(r["size"]), r["relative_path"]) for r in largest_rows_raw]
        )
        _print_table("Largest ROMs", largest_cols, largest_rows, console)

        # --- Region breakdown -----------------------------------------------
        # Two levels of subfolder exclusion:
        #
        # 1. subfolder_exclude systems (scummvm, dos, windows, megacd):
        #    depth-3+ files are raw game data with no region tags — exclude all.
        #    Pattern: relative_path LIKE '%/%/%'  (2+ slashes → depth ≥ 3)
        #
        # 2. Other folder_based systems (switch):
        #    depth-3 files ARE the ROM (e.g. switch/GameName/game.nsp) — include.
        #    depth-4+ files are supplementary packages (updates/) — exclude.
        #    Pattern: relative_path LIKE '%/%/%/%'  (3+ slashes → depth ≥ 4)
        active_se  = subfolder_exclude & set(systems) if systems else subfolder_exclude
        active_fb_only = (folder_based - subfolder_exclude) & set(systems) if systems else (folder_based - subfolder_exclude)

        clauses: list[str] = []
        if active_se:
            se_list = ",".join(f"'{s}'" for s in sorted(active_se))
            clauses.append(f"(system NOT IN ({se_list}) OR relative_path NOT LIKE '%/%/%')")
        if active_fb_only:
            fb_only_list = ",".join(f"'{s}'" for s in sorted(active_fb_only))
            clauses.append(f"(system NOT IN ({fb_only_list}) OR relative_path NOT LIKE '%/%/%/%')")

        combined_clause = " AND ".join(clauses)
        if sys_where and combined_clause:
            region_filter = f"{sys_where} AND {combined_clause}"
        elif combined_clause:
            region_filter = f"WHERE {combined_clause}"
        else:
            region_filter = sys_where  # may be empty or "WHERE system IN (...)"

        region_total = db.fetch_scalar(
            f"SELECT COUNT(*) FROM roms {region_filter}", sys_params
        )
        _print_table(
            "Region Breakdown",
            ["Region", "Files", "Percent"],
            [
                (
                    row["region"] or "Unknown",
                    row["files"],
                    _format_percent(row["files"], region_total),
                )
                for row in db.fetch_all(
                    f"""
                    SELECT COALESCE(region, 'Unknown') AS region, COUNT(*) AS files
                    FROM roms
                    {region_filter}
                    GROUP BY COALESCE(region, 'Unknown')
                    ORDER BY files DESC
                    """,
                    sys_params,
                )
            ],
            console,
        )

        # --- Possible duplicates --------------------------------------------
        # Same two-level exclusion as region breakdown.
        dup_clauses = [f"AND {c}" for c in clauses]
        dup_extra = " ".join(dup_clauses)

        dup_limit = "" if systems else "LIMIT 25"
        _print_table(
            "Possible Duplicates",
            ["System", "Title", "Files"],
            [
                (row["system"], row["title"], row["files"])
                for row in db.fetch_all(
                    f"""
                    SELECT system, title, COUNT(*) AS files
                    FROM roms
                    WHERE 1=1 {sys_and} {dup_extra}
                    GROUP BY system, title
                    HAVING COUNT(*) > 1
                      AND COUNT(DISTINCT COALESCE(disc, '')) < COUNT(*)
                    ORDER BY files DESC, system, title
                    {dup_limit}
                    """,
                    sys_params,
                )
            ],
            console,
        )

    report_prefix = f"report-{'_'.join(systems)}" if systems else "report"
    _save_report(console, reports_root, report_prefix)


def run_arcade_analyze(config: dict[str, object], *, system: str = "arcade") -> None:
    paths = config.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError("Invalid config: expected 'paths' mapping")

    database_path = Path(str(paths["database"])).expanduser()
    if not database_path.exists():
        raise FileNotFoundError(f"Inventory database does not exist: {database_path}")

    reports_root = _reports_root(paths)
    console = Console(record=reports_root is not None) if Console else None
    p = (system,)

    with InventoryDatabase(database_path) as db:
        db.initialize()
        total = db.fetch_scalar("SELECT COUNT(*) FROM roms WHERE system = ?", p)
        total_size = db.fetch_scalar("SELECT SUM(size) FROM roms WHERE system = ?", p)
        chd_files = db.fetch_scalar("SELECT COUNT(*) FROM roms WHERE system = ? AND extension = 'chd'", p)
        mame_total = db.fetch_scalar("SELECT COUNT(*) FROM mame_machines")

        _print_heading(f"Arcade Analysis ({system}): {database_path}", console)
        _print_line(f"Files:         {total}", console)
        _print_line(f"Total size:    {_format_bytes(total_size)}", console)
        _print_line(f"CHD files:     {chd_files}", console)
        if mame_total:
            _print_line(f"MAME machines: {mame_total}", console)

        # --- MAME-enriched sections (only when mame_machines is populated) ----
        if mame_total:
            matched = db.fetch_scalar(
                "SELECT COUNT(*) FROM roms r"
                " JOIN mame_machines mm ON mm.name = LOWER(r.title)"
                " WHERE r.system = ?",
                p,
            )
            unmatched = (total or 0) - (matched or 0)
            _print_table(
                "MAME Coverage",
                ["Status", "Files", "Percent"],
                [
                    ("matched",   matched,   _format_percent(matched,   total)),
                    ("unmatched", unmatched, _format_percent(unmatched, total)),
                ],
                console,
            )

            _print_table(
                "By Arcade Sub-system",
                ["Sub-system", "Files", "Size"],
                [
                    (row["subsystem"], row["files"], _format_bytes(row["size"]))
                    for row in db.fetch_all(
                        "SELECT COALESCE(arcade_system, 'unmatched') AS subsystem,"
                        "       COUNT(*) AS files, SUM(size) AS size"
                        " FROM roms WHERE system = ?"
                        " GROUP BY subsystem ORDER BY files DESC",
                        p,
                    )
                ],
                console,
            )

            _print_table(
                "Driver Status",
                ["Status", "Files", "Percent"],
                [
                    (row["status"], row["files"], _format_percent(row["files"], matched))
                    for row in db.fetch_all(
                        "SELECT COALESCE(mm.driver_status, 'unknown') AS status,"
                        "       COUNT(*) AS files"
                        " FROM roms r"
                        " JOIN mame_machines mm ON mm.name = LOWER(r.title)"
                        " WHERE r.system = ?"
                        " GROUP BY status ORDER BY files DESC",
                        p,
                    )
                ],
                console,
            )

            _print_table(
                "Parent vs Clone",
                ["Kind", "Files", "Percent"],
                [
                    (row["kind"], row["files"], _format_percent(row["files"], matched))
                    for row in db.fetch_all(
                        "SELECT CASE WHEN mm.cloneof IS NULL THEN 'parent' ELSE 'clone' END AS kind,"
                        "       COUNT(*) AS files"
                        " FROM roms r"
                        " JOIN mame_machines mm ON mm.name = LOWER(r.title)"
                        " WHERE r.system = ?"
                        " GROUP BY kind ORDER BY files DESC",
                        p,
                    )
                ],
                console,
            )

            _print_table(
                "Top Manufacturers",
                ["Manufacturer", "Files"],
                [
                    (row["manufacturer"], row["files"])
                    for row in db.fetch_all(
                        "SELECT COALESCE(mm.manufacturer, 'Unknown') AS manufacturer,"
                        "       COUNT(*) AS files"
                        " FROM roms r"
                        " JOIN mame_machines mm ON mm.name = LOWER(r.title)"
                        " WHERE r.system = ?"
                        " GROUP BY manufacturer ORDER BY files DESC LIMIT 20",
                        p,
                    )
                ],
                console,
            )

        _print_table(
            "Extensions",
            ["Extension", "Files", "Size"],
            [
                (row["extension"] or "(none)", row["files"], _format_bytes(row["size"]))
                for row in db.fetch_all(
                    "SELECT extension, COUNT(*) AS files, SUM(size) AS size"
                    " FROM roms WHERE system = ?"
                    " GROUP BY extension ORDER BY files DESC",
                    p,
                )
            ],
            console,
        )

    _save_report(console, reports_root, "arcade-analyze")


def _reports_root(paths: dict) -> Path | None:
    value = paths.get("reports")
    return Path(str(value)).expanduser() if value else None


def _save_report(console, reports_root: Path | None, prefix: str) -> None:
    if not reports_root or not console:
        return
    reports_root.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    report_file = reports_root / f"{prefix}_{timestamp}.txt"
    console.save_text(str(report_file))
    print(f"\nReport saved: {report_file}")


def _print_heading(text: str, console) -> None:
    if console:
        console.rule(f"[bold]{text}[/bold]")
    else:
        print(f"\n{text}\n{'=' * len(text)}")


def _print_line(text: str, console) -> None:
    if console:
        console.print(text)
    else:
        print(text)


def _print_table(title: str, columns: list[str], rows: list[tuple[object, ...]], console) -> None:
    if console and Table:
        table = Table(title=title)
        for column in columns:
            table.add_column(column)
        for row in rows:
            table.add_row(*(str(value) for value in row))
        console.print(table)
        return

    print(f"\n{title}")
    print("-" * len(title))
    print(" | ".join(columns))
    for row in rows:
        print(" | ".join(str(value) for value in row))


def _format_bytes(value: int) -> str:
    size = float(value or 0)
    for unit in ("B", "K", "M", "G", "T", "P"):
        if size < 1024 or unit == "P":
            if unit == "B":
                return f"{int(size)}{unit}"
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}P"


def _format_percent(count: int, total: int) -> str:
    if not total:
        return "0.0%"
    return f"{(count / total) * 100:.1f}%"
