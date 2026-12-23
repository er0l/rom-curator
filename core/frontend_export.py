"""Render selected games for device frontends without modifying the NAS library."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import json
import xml.etree.ElementTree as ET

from core.exporter import ExportPlan
from core.gamelist import game_entries
from core.media import MEDIA_FIELDS, media_root, path_key, safe_path
from core.media_library import load_library
from tools.gen_gamelist import generate_gamelist


@dataclass
class FrontendBundle:
    roms: Path
    media: Path
    gamelists: Path
    games: int = 0
    assets: int = 0
    unresolved: int = 0


def write_rom_manifest(plan: ExportPlan) -> None:
    """Group by physical source root, including classified arcade routing.

    A canonical CPS selection may contain files from both cps1/ and arcade/.
    Those need separate rsync sources even though the device folder is shared.
    """
    groups = {}
    for item in plan.items:
        relative = item.destination.relative_to(plan.export_root / item.target_system)
        base = item.source
        for _ in relative.parts:
            base = base.parent
        groups.setdefault((base, item.target_system), []).append((item, relative))
    plan.export_root.mkdir(parents=True, exist_ok=True)
    manifest = {"profile": plan.profile_name, "target": plan.target,
                "built_at": datetime.now(timezone.utc).isoformat(), "systems": {}}
    for number, ((base, alias), rows) in enumerate(groups.items()):
        key = rows[0][0].system
        if key in manifest["systems"]:
            key += f"-{number}"
        files = sorted({relative.as_posix() for _, relative in rows})
        (plan.export_root / f"{key}.files").write_text("\n".join(files) + "\n")
        manifest["systems"][key] = {"nas_folder": base.relative_to(plan.roms_root).as_posix(),
                                    "device_folder": alias, "count": len(files)}
    (plan.export_root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def prepare_frontend(config: dict, mappings: dict, plan: ExportPlan,
                     directory: Path, *, kind: str = "emulationstation") -> FrontendBundle:
    """Stage filtered XML and links to selected assets for rsync --copy-links.

    Media bytes stay on the NAS. Generated XML and temporary symlinks exist only
    in the staging directory. Separate ES-DE roots are supplied by the workflow.
    """
    if kind not in ("emulationstation", "es-de"):
        raise ValueError(f"Unsupported frontend: {kind}")
    bundle = FrontendBundle(*(directory / name for name in ("roms", "media", "gamelists")))
    roms = Path(config["paths"]["roms"])
    selected = {}
    destinations = {}
    for item in plan.items:
        target = item.destination.relative_to(plan.export_root)
        key = target.as_posix().casefold()
        if key in destinations and destinations[key] != item.source:
            raise ValueError(f"Two ROMs map to the same device path: {target}")
        destinations[key] = item.source
        selected.setdefault(item.source, []).append(item)
    source_systems = [system for system, meta in mappings.items()
                      if any(path.is_relative_to(roms / str(meta["nas"])) for path in selected)]
    if not source_systems:
        return bundle
    fields = [field for field, _ in MEDIA_FIELDS]
    games, roots = load_library(config, mappings, source_systems, fields,
                                progress=lambda message: print(message, flush=True))
    rendered = {}
    for system in source_systems:
        nas = str(mappings[system]["nas"])
        root_name = media_root(nas)
        root = roms / root_name
        parent_system = next((key for key, meta in mappings.items() if meta["nas"] == root_name), system)
        results = []
        print(f"Rendering frontend metadata: {system}", flush=True)
        generate_gamelist(system, roms, Path(config["paths"]["database"]), nas_folder=nas,
                          media_dir=root, gamelist_dir=root,
                          rom_path_prefix=(nas[len(root_name):].strip("/") + "/") if nas != root_name else "",
                          romm_system=parent_system, dry_run=True, rendered=results.append,
                          progress=lambda message: print(message, flush=True))
        rendered[system] = game_entries(results[0], path_root=root)

    output = {}
    claims = {}
    es_folders = {"image": "covers", "screenshot": "screenshots", "thumbnail": "screenshots",
                  "marquee": "marquees", "fanart": "fanart", "video": "videos", "manual": "manuals"}
    for game in games:
        for item in selected.get(game.rom, []):
            relative = item.destination.relative_to(plan.export_root / item.target_system)
            alias = item.target_system
            if alias not in output:
                output[alias] = ET.Element("gameList", roots[game.root].attrib)
                # Retain root-level custom data/comments, but never unselected games.
                for child in roots[game.root]:
                    if child.tag not in ("game", "folder"):
                        output[alias].append(deepcopy(child))
            source = rendered[game.system].get(path_key(game.xml_path))
            if source is None:
                continue
            element = deepcopy(source)
            element.find("path").text = "./" + relative.as_posix()
            for field in fields:
                for child in element.findall(field):
                    element.remove(child)
                state = game.media[field]
                if state.status in ("ambiguous", "invalid"):
                    bundle.unresolved += 1
                if state.status not in ("linked", "unlinked"):
                    continue
                asset = safe_path(game.root, state.path)
                if kind == "es-de":
                    # Prefer an explicit screenshot over a thumbnail fallback.
                    if field == "thumbnail" and game.media["screenshot"].status in ("linked", "unlinked"):
                        continue
                    target = bundle.media / alias / es_folders[field] / relative.with_suffix(asset.suffix.lower())
                else:
                    target = bundle.roms / alias / asset.relative_to(game.root)
                    ET.SubElement(element, field).text = "./" + asset.relative_to(game.root).as_posix()
                identity = str(target).casefold()
                if identity in claims and claims[identity] != asset:
                    raise ValueError(f"Conflicting media for device path: {target.relative_to(directory)}")
                if identity not in claims:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.symlink_to(asset)
                    claims[identity] = asset
                    bundle.assets += 1
            output[alias].append(element)
            bundle.games += 1

    for alias, root in output.items():
        base = bundle.gamelists if kind == "es-de" else bundle.roms
        path = base / alias / "gamelist.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(root, space="  ")
        path.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True) + b"\n")
    return bundle
