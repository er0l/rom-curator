"""Read-only comparison of NAS system folders with canonical mappings."""

from dataclasses import dataclass, field
from pathlib import Path

from core.mappings import MappingIssue, is_valid_nas_path


@dataclass
class NasLayoutReport:
    root: Path
    present: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    issues: list[MappingIssue] = field(default_factory=list)
    target: str | None = None
    target_routes: dict[str, str] = field(default_factory=dict)
    no_target_mapping: list[str] = field(default_factory=list)
    support: list[str] = field(default_factory=list)


def check_nas_layout(
    roms_root: str | Path,
    mappings: dict[str, dict[str, object]],
    *,
    exclude_system_folders: list[str] | None = None,
    ignore_hidden: bool = True,
    require_present: bool = False,
    target: str | None = None,
    layout: dict[str, list[str]] | None = None,
) -> NasLayoutReport:
    """Check system boundaries without walking game contents or following links.

    Unknown children are checked only in namespace containers, not inside mapped
    systems: a subdirectory inside a system can legitimately contain game data.
    Explicit nested system mappings are nevertheless checked individually.
    """
    root = Path(roms_root).expanduser()
    report = NasLayoutReport(root=root)
    excluded = set(exclude_system_folders or [])
    owners: dict[str, str] = {}
    folded: dict[str, str] = {}
    for canonical, row in mappings.items():
        if not isinstance(row, dict) or not is_valid_nas_path(row.get("nas")):
            continue  # Structural validation is handled by validate_system_mappings.
        nas = str(row["nas"])
        if nas in owners:
            report.issues.append(MappingIssue(
                "error", f"NAS folder '{nas}' maps to both '{owners[nas]}' and '{canonical}'",
            ))
        owners[nas] = canonical
        previous = folded.get(nas.casefold())
        if previous is not None and previous != nas:
            report.issues.append(MappingIssue(
                "error", f"NAS paths differ only by case: '{previous}' and '{nas}'",
            ))
        folded[nas.casefold()] = nas
        if any(part in excluded or (ignore_hidden and part.startswith(".")) for part in nas.split("/")):
            report.issues.append(MappingIssue(
                "error", f"Mapped NAS path '{nas}' conflicts with ignored folder settings",
            ))

    try:
        if root.is_symlink():
            raise ValueError("ROM root is a symlink; check its resolved directory explicitly")
        if not root.is_dir():
            raise ValueError("ROM root is missing or is not a directory; check the NAS mount")
        # Enumerate each prefix once, catching access errors and preserving case.
        children: dict[str, dict[str, Path]] = {}

        def entries(prefix: str) -> dict[str, Path]:
            if prefix not in children:
                directory = root / prefix
                children[prefix] = {p.name: p for p in directory.iterdir()}
            return children[prefix]

        entries("")
        for nas in sorted(owners):
            prefix = ""
            available = True
            for part in nas.split("/"):
                siblings = entries(prefix)
                candidate = siblings.get(part)
                if candidate is None:
                    matches = [name for name in siblings if name.casefold() == part.casefold()]
                    if matches:
                        report.issues.append(MappingIssue(
                            "error", f"Case mismatch for '{nas}': expected '{part}', found {matches}",
                        ))
                    available = False
                    break
                if candidate.is_symlink():
                    report.issues.append(MappingIssue(
                        "error", f"Mapped path '{nas}' contains symlink '{candidate.relative_to(root)}'; not followed",
                    ))
                    available = False
                    break
                if not candidate.is_dir():
                    report.issues.append(MappingIssue(
                        "error", f"Mapped path '{nas}' is blocked by non-directory '{candidate.relative_to(root)}'",
                    ))
                    available = False
                    break
                prefix = f"{prefix}/{part}" if prefix else part
            if available:
                report.present.append(nas)
            else:
                report.missing.append(nas)
                if require_present:
                    report.issues.append(MappingIssue("error", f"Mapped NAS folder unavailable: '{nas}'"))

        # Root and namespace-only containers may contain systems. Never classify
        # arbitrary subfolders of a mapped system as unknown systems.
        namespaces = {""}
        for nas in owners:
            parts = nas.split("/")
            namespaces.update("/".join(parts[:i]) for i in range(1, len(parts)))
        for prefix in sorted(namespaces):
            if prefix in owners or prefix not in children:
                continue
            for name, path in sorted(entries(prefix).items()):
                rel = f"{prefix}/{name}" if prefix else name
                if name in excluded or (ignore_hidden and name.startswith(".")):
                    report.ignored.append(rel)
                    continue
                if not path.is_dir() and not path.is_symlink():
                    continue
                if rel in owners or rel in namespaces:
                    continue
                report.issues.append(MappingIssue("error", f"Unmapped NAS folder: '{rel}'"))
        if not report.present:
            report.issues.append(MappingIssue(
                "error", "No mapped system folders found; verify the ROM root and NAS mount",
            ))
    except (OSError, ValueError) as exc:
        report.issues.append(MappingIssue("error", f"Cannot completely inspect NAS root '{root}': {exc}"))
    if target is not None:
        report.target = target
        for nas in report.present:
            canonical = owners[nas]
            if canonical == "bios":
                report.support.append(nas)
                continue
            aliases = (layout or {}).get(canonical, [])
            if aliases:
                report.target_routes[nas] = aliases[0]
            else:
                report.no_target_mapping.append(nas)
    return report


def print_nas_layout_report(report: NasLayoutReport, issues: list[MappingIssue]) -> None:
    """Print a bounded summary and actionable errors, without a full alias matrix."""
    print(f"NAS layout check: {report.root}")
    print(f"Mapped folders present: {len(report.present)}; unavailable: {len(report.missing)}; ignored: {len(report.ignored)}")
    if report.target:
        aligned = sum(nas == alias for nas, alias in report.target_routes.items())
        print(f"Target naming ({report.target}): {aligned} match; {len(report.target_routes) - aligned} routed; "
              f"{len(report.no_target_mapping)} without a verified export mapping; {len(report.support)} support folders")
    for nas in report.present:
        destination = report.target_routes.get(nas)
        if nas in report.support:
            print(f"  SUPPORT  {nas} — deploy separately from ROM systems")
        elif nas in report.no_target_mapping:
            print(f"  NO TARGET MAPPING  {nas} — retained on NAS; skipped for {report.target} export")
        elif destination and destination != nas:
            print(f"  ROUTE  {nas} -> {destination}")
        else:
            print(f"  OK  {nas}")
    if report.target:
        destinations: dict[str, list[str]] = {}
        for nas, alias in report.target_routes.items():
            destinations.setdefault(alias, []).append(nas)
        for alias, sources in sorted(destinations.items()):
            if len(sources) > 1:
                print(f"  SHARED  {', '.join(sources)} -> {alias}; conflicting ROM/media paths are refused by device sync")
        print("Target names describe configured export routes, not emulator or ROM-format compatibility.")
    for issue in issues:
        if issue.level != "info":
            print(f"{issue.level}: {issue.message}")
    if report.missing:
        print("Absent mapped systems are optional unless --require-present is used.")
    if not any(issue.level in ("error", "warning") for issue in issues):
        print("NAS mapping validation: OK")
