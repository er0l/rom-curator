"""Functional CLI routes sharing the existing tools and their safety controls."""

from __future__ import annotations

import argparse
import copy


# One canonical grouped route for each original tool. Used by help/documentation.
TOOL_ROUTES = {
    'report': 'inventory details',
    'curate-report': 'roms curate',
    'romm-sync': 'metadata refresh',
    'mappings': 'inventory mappings',
    'scan-systems': 'inventory systems',
    'compare-systems': 'inventory compare PROFILE',
    'profiles': 'device list',
    'profile': 'device show --device PROFILE',
    'profile-add': 'device add-systems --device PROFILE --systems SYSTEMS',
    'profile-remove': 'device remove-systems --device PROFILE --systems SYSTEMS',
    'media-report': 'metadata audit',
    'scrape-media': 'scrape fetch',
    'fetch-media': 'scrape fetch-romm',
    'cleanup-gamelist': 'metadata cleanup-gamelist',
    'gen-gamelist': 'metadata enrich',
    'rename-media': 'metadata rename-media',
    'normalize-media': 'metadata normalize-media',
    'clean-media': 'metadata clean-media',
    'explain': 'export plan --device PROFILE',
    'build': 'export build --device PROFILE',
    'sync': 'export refresh --device PROFILE',
    'rom-rsync': 'export transfer --device PROFILE',
    'nas-curate': 'import review-deletions --device PROFILE',
    'zip-roms': 'roms zip',
    'dedup-roms': 'roms dedup',
    'zip-check': 'roms check-zips',
    'gen-m3u': 'roms playlists',
    'folder-check': 'roms compare --source PATH --target PATH',
    'arcade-import': 'metadata import-arcade',
    'arcade-analyze': 'metadata arcade-report',
    'dat-check': 'roms check-dat',
    'compat-import': 'metadata import-compat',
}


def _actions(parser: argparse.ArgumentParser) -> argparse._SubParsersAction:
    return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))


def _group_help(parser: argparse.ArgumentParser, action_dest: str) -> None:
    """Allow a group name alone to print help before configuration is loaded."""
    _actions(parser).required = False
    if not parser.epilog:
        parser.epilog = "Use %(prog)s ACTION --help for that action's supported parameters."
    parser.set_defaults(_group_help=parser.print_help, _group_action_dest=action_dest)


def install_functional_groups(root: argparse._SubParsersAction) -> None:
    """Add grouped aliases after all original parsers have been registered.

    Copies isolate argument renaming from compatibility commands and preserve
    types, choices, mutually exclusive flags and execution defaults.
    """
    sources = dict(root.choices)
    groups = {}
    for name, description, examples in (
        ('import', 'Compare incoming libraries and import missing metadata/media into the master. '
         'ROM payload import plans support mapped cartridge systems; metadata reconciliation supports other systems.',
         'compare --source /media/card/roms/gba --target /mnt/storage/roms/gba\n'
         'metadata --device odroidgosuper --systems gba --source /media/card/roms'),
        ('export', 'Plan and export master-library selections using device profiles. '
         'Preview is the default; use --execute to apply an action.',
         'plan --device odroidgosuper --systems gba\n'
         'sync --device odroidgosuper --systems gba --dest /media/card/roms'),
        ('scrape', 'Fetch missing metadata and media through the configured provider. '
         'Preview is the default; ROMM is the primary provider.',
         'fetch --systems gba --lookup\nfetch --systems gba --execute'),
        ('roms', 'Inspect and maintain ROM files. Mutating tools preview by default; '
         'read each action help before using --execute.',
         'check-zips --systems gba\ndedup --system gba\nplaylists --systems psx'),
    ):
        parser = root.add_parser(name, help=description.partition('. ')[0], description=description,
            formatter_class=argparse.RawDescriptionHelpFormatter,
            epilog='Examples:\n' + '\n'.join('  romcurator ' + name + ' ' + e for e in examples.splitlines())
                   + '\n\nUse romcurator ' + name + ' ACTION --help for supported parameters.')
        actions = parser.add_subparsers(dest='group_action')
        _group_help(parser, 'group_action')
        groups[name] = actions
    for name, dest in (('metadata', 'metadata_action'), ('device', 'action'),
                       ('library', 'action'), ('media', 'action'), ('inventory', 'inventory_action')):
        parser = sources[name]
        _group_help(parser, dest)
        groups[name] = _actions(parser)

    def alias(group: str, action: str, source: str, description: str, *,
              template=None, positional_options=None, option_names=None,
              omit=(), defaults=None, dispatch_action=None) -> argparse.ArgumentParser:
        parent = copy.deepcopy(template or sources[source])
        # Drop inherited help; the child receives its own action-specific help.
        for arg in list(parent._actions):
            if arg.dest == 'help' or arg.dest in omit or arg.dest in (positional_options or {}):
                parent._remove_action(arg)
                for section in parent._action_groups:
                    if arg in section._group_actions:
                        section._group_actions.remove(arg)
                for mutex in parent._mutually_exclusive_groups:
                    if arg in mutex._group_actions:
                        mutex._group_actions.remove(arg)
                for option in arg.option_strings:
                    parent._option_string_actions.pop(option, None)
        # Python 3.11–3.13 reject empty mutex groups when formatting usage.
        parent._mutually_exclusive_groups = [group for group in parent._mutually_exclusive_groups
                                             if group._group_actions]
        for old, new in (option_names or {}).items():
            arg = parent._option_string_actions.pop(old)
            arg.option_strings = [new if opt == old else opt for opt in arg.option_strings]
            parent._option_string_actions[new] = arg
        child = groups[group].add_parser(action, parents=[parent], help=description,
            description=description, epilog=f'Use romcurator {group} to see other actions.')
        for dest, option in (positional_options or {}).items():
            child.add_argument(option, dest=dest, required=True,
                               metavar='PROFILE' if option == '--device' else 'VALUE',
                               help='Saved device profile' if option == '--device' else 'Required ' + dest.replace('_', ' '))
        child.set_defaults(_dispatch_command=source, **(defaults or {}))
        if dispatch_action:
            child.set_defaults(_dispatch_action=dispatch_action)
        return child

    for group, action, source, description in (
        ('metadata', 'audit', 'media-report', 'Inspect local media and XML references; optionally save a detailed report.'),
        ('metadata', 'enrich', 'gen-gamelist', 'Add ROM entries, link local media and fetch remaining ROMM gaps; preview by default.'),
        ('metadata', 'cleanup-gamelist', 'cleanup-gamelist', 'Consolidate duplicate XML entries, preserving useful values and reviewing conflicts.'),
        ('metadata', 'refresh', 'romm-sync', 'Refresh the saved ROMM metadata cache; writes SQLite, not ROM files.'),
        ('metadata', 'rename-media', 'rename-media', 'Preview media filename alignment; use --execute to rename.'),
        ('metadata', 'normalize-media', 'normalize-media', 'Preview media folder/naming normalization; use --execute to apply.'),
        ('metadata', 'clean-media', 'clean-media', 'Preview media cleanup; use --execute to recycle selected files.'),
        ('metadata', 'import-compat', 'compat-import', 'Import compatibility spreadsheets into mapping YAML files.'),
        ('metadata', 'arcade-report', 'arcade-analyze', 'Report cached arcade classification; saves a timestamped report.'),
        ('scrape', 'fetch', 'scrape-media', 'Look up or fetch missing media/text through ROMM (default); preview unless --execute.'),
        ('scrape', 'fetch-romm', 'fetch-media', 'Fetch selected media directly from the ROMM cache; preview unless --execute.'),
        ('roms', 'zip', 'zip-roms', 'Preview compression of eligible ROM files; use --execute to apply.'),
        ('roms', 'dedup', 'dedup-roms', 'Preview duplicate variants for recycling; use --execute to apply.'),
        ('roms', 'check-zips', 'zip-check', 'Inspect archive contents against system extension rules.'),
        ('roms', 'playlists', 'gen-m3u', 'Preview multi-disc playlists; use --execute to write.'),
        ('roms', 'curate', 'curate-report', 'Report low-value candidates or top-rated games; saves a timestamped report.'),
        ('roms', 'check-dat', 'dat-check', 'Compare a ROM folder against MAME DAT files.'),
        ('inventory', 'details', 'report', 'Detailed legacy inventory breakdown; saves a timestamped report.'),
        ('inventory', 'mappings', 'mappings', 'Show mappings and optionally validate NAS and target folder names.'),
        ('device', 'list', 'profiles', 'List and validate configured device profiles.'),
    ):
        alias(group, action, source, description)
    for action, source in (('show', 'profile'), ('add-systems', 'profile-add'), ('remove-systems', 'profile-remove')):
        options = {'name': '--device'}
        if source != 'profile':
            options['systems'] = '--systems'
        alias('device', action, source, 'Inspect a device profile.' if source == 'profile'
              else 'Update systems in a saved device profile (writes the profile YAML).', positional_options=options)
    for action, source in (('plan', 'explain'), ('build', 'build'), ('refresh', 'sync'), ('transfer', 'rom-rsync')):
        alias('export', action, source,
              {'plan': 'Explain profile selection without writing files.',
               'build': 'Preview or build a local selection manifest and export tree.',
               'refresh': 'Preview or refresh an existing local export; legacy pruning requires explicit flags.',
               'transfer': 'Transfer an existing profile selection; preview unless --execute.'}[action],
              positional_options={'profile' if source == 'rom-rsync' else 'name': '--device'})
    sync = _actions(sources['device']).choices['sync']
    outgoing = alias('export', 'sync', 'device', 'Refresh inventory, select games, prepare frontend files and transfer; preview unless --execute.',
          template=sync, positional_options={'name': '--device'}, dispatch_action='sync',
          omit=('reconcile', 'reconcile_report', 'rehash', 'no_hash_cache', 'verbose'),
          defaults=dict(reconcile=False, reconcile_report=None, rehash=False, no_hash_cache=False, verbose=False))
    incoming = alias('import', 'metadata', 'device', 'Verify matching ROMs and fill missing master metadata/media from a device. '
          'No unmatched ROM copies, overwrites, device writes or deletions; preview unless --execute.',
          template=sync, positional_options={'name': '--device'}, option_names={'--dest': '--source', '--reconcile-report': '--report'},
          omit=('reconcile', 'media_dest', 'gamelists_dest'), dispatch_action='sync',
          defaults=dict(reconcile=True, media_dest=None, gamelists_dest=None))
    incoming._option_string_actions['--source'].metavar = 'PATH'
    incoming._option_string_actions['--source'].help = 'Incoming device ROM root (default: profile rsync.dest)'
    incoming._option_string_actions['--systems'].help = 'Canonical systems, comma-separated (default: device profile systems)'
    incoming._option_string_actions['--execute'].help = 'Import missing master metadata/media (default: preview)'
    outgoing._option_string_actions['--execute'].help = 'Apply selection, frontend preparation and device transfer (default: preview)'
    for flag in ('--verbose', '--rehash', '--no-hash-cache'):
        arg = incoming._option_string_actions[flag]
        arg.help = arg.help.replace('With --reconcile, ', '')
    alias('import', 'review-deletions', 'nas-curate', 'Legacy manifest-based deletion review. '
          'Execution prompts before recycling master ROMs; this does not import new ROMs.',
          positional_options={'profile': '--device'})
    for group in ('import', 'roms'):
        alias(group, 'compare', 'folder-check', 'Compare filenames/sizes; optionally verify ZIP contents for size mismatches. No library writes.',
              positional_options={'source': '--source', 'target': '--target'})

    rom_import = groups['import'].add_parser('roms',
        help='Audit cartridge payloads and plan incoming copies/recovery; preview by default.',
        description='Audit raw cartridges and single-payload ZIPs for one mapped system. '
        'Save a plan, then explicitly select additions and/or zero-filled master recovery. '
        'Requires declared raw extensions; folder/disc systems are excluded. Payload limit: 64 MiB. '
        'No metadata, device writes or deletion inference.')
    rom_import.add_argument('--source', metavar='ROM_ROOT', help='Incoming ROM root containing the mapped system folder')
    rom_import.add_argument('--target', metavar='ROM_ROOT', help='Master ROM root containing the mapped system folder (default: configured master)')
    rom_import.add_argument('--systems', metavar='SYSTEM', help='One canonical cartridge system, such as gbc, gb, gba, gamegear, nes or snes; one system per plan')
    rom_import.add_argument('--report', metavar='NEW_PLAN.json', help='Save a new preview plan outside both ROM roots')
    rom_import.add_argument('--plan', metavar='PLAN.json', help='Show a saved plan; combine with --execute to apply selected actions')
    hashes = rom_import.add_mutually_exclusive_group()
    hashes.add_argument('--rehash', action='store_true', help='Force fresh payload hashing during preview')
    hashes.add_argument('--no-hash-cache', action='store_true', help='Do not read/write the payload cache during preview')
    rom_import.add_argument('--add-missing', action='store_true', help='With --plan --execute, copy proposed new payloads')
    rom_import.add_argument('--recover-zero-filled', action='store_true', help='With --plan --execute, recycle zero-filled master copies and replace from incoming')
    rom_import.add_argument('--execute', action='store_true', help='Apply explicitly selected actions from a saved, revalidated plan')
    rom_import.add_argument('--result', metavar='NEW_RESULT.json', help='Execution journal path (default: unique file beside plan)')
    rom_import.set_defaults(_dispatch_command='rom-import')

    # Saved status is deliberately separate from the filesystem-based metadata audit.
    status = groups['metadata'].add_parser('status', help='Show saved catalog metadata/media counts without scanning.',
        description='Show saved catalog observations; no filesystem scan or provider requests.')
    status.add_argument('--systems', help='Canonical systems, comma-separated (default: all systems)')
    status.add_argument('--json', metavar='NEW_PATH', help='Also save JSON; refuses an existing file')
    status.set_defaults(_dispatch_command='inventory', inventory_action='status')

    clean_zero = groups['roms'].add_parser('clean-zero',
        help='Verify and recycle entirely zero-filled GBA payloads; preview by default.')
    clean_zero.add_argument('--systems', required=True, choices=('gba',), help='Supported scope: gba')
    clean_zero.add_argument('--from-report', metavar='GBA_AUDIT.json',
                            help='Recheck zero candidates from an import roms report instead of scanning every ROM')
    clean_zero.add_argument('--execute', action='store_true', help='Verify, back up and remove zero-filled ROMs from the library')
    clean_zero.set_defaults(_dispatch_command='clean-zero')

    compare = groups['metadata'].add_parser('compare',
        help='Compare artwork, videos and manuals; copy missing files with --execute.',
        description='Recursively compare media files by exact relative path and content. '
        'Copy only missing target files with --execute; preserve existing files, ROMs and gamelists. '
        'Source and target must be existing, separate local directories. No profile or inventory required.',
        epilog='Example: romcurator metadata compare --source /media/card/roms/gba '
               '--target /mnt/storage/roms/gba --detail')
    compare.add_argument('--source', required=True, metavar='PATH', help='Incoming media or ROM/system directory')
    compare.add_argument('--target', required=True, metavar='PATH', help='Existing destination directory with the same relative media layout')
    compare.add_argument('--detail', action='store_true', help='Also list missing, identical and target-only files')
    compare.add_argument('--execute', action='store_true', help='Copy missing media only (default: compare without writing)')
    compare.set_defaults(_dispatch_command='metadata-compare')

    casing = groups['metadata'].add_parser('consolidate-case',
        help='Resolve case-only media collisions by renaming unreferenced alternatives; preview by default.')
    casing.add_argument('--target', required=True, metavar='SYSTEM_DIR', help='One existing system directory containing media and optionally gamelist.xml')
    casing.add_argument('--report', metavar='NEW_JSON', help='Save a private report outside the system folder; refuses existing files')
    casing.add_argument('--execute', action='store_true', help='Rename alternatives without changing media bytes or XML links; journal under .curator-backups')
    casing.set_defaults(_dispatch_command='metadata-consolidate-case')

    scummvm = groups['metadata'].add_parser('consolidate-scummvm',
        help='Detect ScummVM games and plan verified launcher/XML consolidation; game data is retained.')
    scummvm.add_argument('--target', metavar='SYSTEM_DIR', help='ScummVM system directory to audit')
    scummvm.add_argument('--report', metavar='NEW_JSON', help='Save a new plan outside the system directory')
    scummvm.add_argument('--plan', metavar='JSON', help='Revalidate a saved plan; --execute applies launcher/XML changes')
    scummvm.add_argument('--scummvm', default='scummvm', metavar='EXECUTABLE', help='ScummVM detector executable')
    scummvm.add_argument('--format', choices=('libretro', 'unofficialos'), default=None,
                         help='Launcher format (preview default: libretro)')
    scummvm.add_argument('--device-root', metavar='PATH', help='Device ScummVM data directory for UnofficialOS command launchers')
    scummvm.add_argument('--conflicts', choices=('review', 'first'), default=None,
                         help='Keep XML conflicts for review (default), or explicitly prefer first non-empty fields')
    scummvm.add_argument('--execute', action='store_true', help='Apply a saved, freshly revalidated plan; back up retired launchers and XML')
    scummvm.set_defaults(_dispatch_command='metadata-consolidate-scummvm')

    mapping = groups['metadata'].add_parser('map-media',
        help='Rescue media with different ROM names using verified raw/ZIP payload matches.',
        description='Compare cartridge ROM payloads in two system directories, then map source '
        'media to unique target ROM names. Preview by default; --execute creates verified media '
        'copies without removing originals, overwriting target files or editing ROMs/XML. '
        'Supports raw cartridge extensions declared for the system and single-payload ZIPs up to 64 MiB.',
        epilog='Example: romcurator metadata map-media --system gb --source /media/card/roms/gb '
               '--target /mnt/storage/roms/gb --report /tmp/gb-media-map.json')
    mapping.add_argument('--system', required=True, metavar='SYSTEM', help='One canonical cartridge system, such as gb or gamegear')
    mapping.add_argument('--source', required=True, metavar='PATH', help='Card system directory containing original ROMs and media')
    mapping.add_argument('--target', required=True, metavar='PATH', help='NAS system directory containing target ROMs and optionally already-copied media')
    mapping.add_argument('--detail', action='store_true', help='List every mapping and unresolved media file')
    mapping.add_argument('--report', metavar='NEW_PATH', help='Save detailed JSON outside both roots; existing files are refused')
    mapping.add_argument('--execute', action='store_true', help='Create mapped media copies; preserve original media and all ROM/XML files')
    mapping.set_defaults(_dispatch_command='metadata-map-media')


def dispatch_grouped_args(args: argparse.Namespace) -> None:
    """Route aliases to the existing dispatcher after group help is handled."""
    if hasattr(args, '_dispatch_command'):
        args.command = args._dispatch_command
    if hasattr(args, '_dispatch_action'):
        args.action = args._dispatch_action
