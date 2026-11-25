#!/usr/bin/env python3
"""Create a credential-free snapshot of the local STAT3799 project.

No network or Git operations are performed. The destination must not exist.
Original files are copied without rewriting; dependencies, Git history,
credentials and generated caches are excluded. See BACKUP_EXCLUSIONS.json.
"""
from __future__ import annotations
import argparse
import ast
import configparser
import hashlib
import json
import os
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path

DIRECTORY_EXCLUSIONS = {
    '.git': 'Git metadata/history excluded; nested repositories become ordinary source files',
    'node_modules': 'Installed dependency tree or external dependency link; reconstruct from project configuration',
    '.venv': 'Local Python virtual environment',
    'venv': 'Local Python virtual environment',
    '__pycache__': 'Generated Python bytecode cache',
    '.pytest_cache': 'Generated test cache',
    '.mypy_cache': 'Generated type-checker cache',
    '.ruff_cache': 'Generated linter cache',
    '.cache': 'Generated application cache',
    '.next': 'Generated Next.js cache/build output',
}
UPSTREAMS = {
    'AlloSpatial': 'https://github.com/Heathcliff-saku/AlloSpatial',
    'GPT4Scene-and-VLN-R1': 'https://github.com/Qi-Zhangyang/GPT4Scene-and-VLN-R1',
    'LLaVA-3D': 'https://github.com/ZCMax/LLaVA-3D',
    'SpaceTools': 'https://github.com/spacetools/SpaceTools',
    'SpaceTools-RL': 'https://github.com/ChicyChen/SpaceTools-RL',
    'SpaceTools-SFT': 'https://github.com/ChicyChen/SpaceTools-SFT',
    'SpaceTools-Toolshed': 'https://github.com/NVlabs/SpaceTools-Toolshed',
    'SpatialCLI': 'https://github.com/IANNXANG/SpatialCLI',
    'VG-LLM': 'https://github.com/LaVi-Lab/VG-LLM',
}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def repository_head(repo: Path) -> str | None:
    gitdir = repo / '.git'
    if not gitdir.is_dir():
        return None
    head = (gitdir / 'HEAD').read_text().strip()
    if head.startswith('ref: '):
        ref = head[5:]
        if (gitdir / ref).is_file():
            return (gitdir / ref).read_text().strip()
        packed = gitdir / 'packed-refs'
        if packed.is_file():
            return next((line.split()[0] for line in packed.read_text().splitlines()
                         if line.endswith(' ' + ref)), None)
        return None
    return head


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    source = args.source.resolve(strict=True)
    destination = args.destination.absolute()
    if destination.exists() or destination.is_symlink():
        raise SystemExit('Destination already exists; no files were overwritten.')
    if source == destination or source in destination.parents:
        raise SystemExit('Destination must be outside the original project.')
    destination.mkdir(mode=0o700)
    files, links, directories, excluded = [], [], [], []

    def exclusion(path: Path, reason: str) -> None:
        excluded.append({'path': path.relative_to(source).as_posix(),
                         'kind': 'symlink' if path.is_symlink() else ('directory' if path.is_dir() else 'file'),
                         'reason': reason})

    for base, names, filenames in os.walk(source, followlinks=False):
        base = Path(base)
        relbase = base.relative_to(source)
        targetbase = destination / relbase
        targetbase.mkdir(parents=True, exist_ok=True)
        if relbase != Path('.'):
            directories.append(relbase.as_posix())
        for name in sorted(names):
            path = base / name
            reason = DIRECTORY_EXCLUSIONS.get(name)
            if relbase == Path('.') and name.startswith('.chart-data-'):
                reason = 'Temporary chart-authoring snapshots; final presentation artifacts are retained'
            if name.startswith('.env'):
                reason = 'Environment/credential configuration or backup; never copy original values'
            if reason:
                exclusion(path, reason)
                names.remove(name)
            elif path.is_symlink():
                names.remove(name)
                if path.exists() and path.resolve().is_relative_to(source) and not os.path.isabs(os.readlink(path)):
                    target = os.readlink(path)
                    os.symlink(target, targetbase / name)
                    links.append({'path': path.relative_to(source).as_posix(), 'target': target})
                else:
                    exclusion(path, 'External, absolute or invalid symlink; avoids exposing host dependencies')
        for name in sorted(filenames):
            path = base / name
            if name == '.git':
                exclusion(path, 'Git metadata marker; nested repository is flattened to ordinary source files')
                continue
            if name.startswith('.env'):
                exclusion(path, 'Environment/credential configuration, example or backup; never copy original values')
                continue
            if name == '.DS_Store' or name.endswith(('.pyc', '.pyo')):
                exclusion(path, 'Generated OS metadata or Python bytecode cache')
                continue
            rel = path.relative_to(source).as_posix()
            target = targetbase / name
            if path.is_symlink():
                if path.exists() and path.resolve().is_relative_to(source) and not os.path.isabs(os.readlink(path)):
                    linktarget = os.readlink(path)
                    os.symlink(linktarget, target)
                    links.append({'path': rel, 'target': linktarget})
                else:
                    exclusion(path, 'External, absolute or invalid symlink; avoids exposing host dependencies')
                continue
            if not path.is_file():
                raise RuntimeError('Unexpected non-regular source entry: ' + rel)
            before = path.stat()
            source_hash = digest(path)
            shutil.copy2(path, target)
            copy_hash = digest(target)
            after = path.stat()
            if source_hash != copy_hash or digest(path) != source_hash or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise RuntimeError('Source changed during copy or hash verification failed: ' + rel)
            files.append({'path': rel, 'size': before.st_size, 'sha256': source_hash,
                          'mode': format(stat.S_IMODE(before.st_mode), '04o')})

    # Derive safe configuration names from the application code, not from any .env.
    tree = ast.parse((source / 'work/gpt4scene_smoke/run.py').read_text())
    config_keys = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'CONFIG_KEYS' for t in node.targets):
            config_keys = sorted(ast.literal_eval(node.value))
            break
    if not config_keys or not all(isinstance(k, str) and k.isupper() for k in config_keys):
        raise RuntimeError('Unable to derive safe config keys from CONFIG_KEYS')
    template = destination / 'work/gpt4scene_smoke/.env.example'
    template.write_text('# Generated from run.py CONFIG_KEYS. Fill values locally; do not commit credentials.\n'
                        '# Select the model and HTTPS API endpoint explicitly before inference.\n'
                        + ''.join(key + '=\n' for key in config_keys), encoding='utf-8')
    toolsdir = destination / 'tools'
    toolsdir.mkdir(exist_ok=True)
    scriptpath = toolsdir / 'export_project_snapshot.py'
    shutil.copy2(Path(__file__).resolve(), scriptpath)
    generated = [
        {'path': template.relative_to(destination).as_posix(), 'size': template.stat().st_size,
         'sha256': digest(template), 'purpose': 'New blank environment template derived from run.py CONFIG_KEYS; no original env content copied'},
        {'path': scriptpath.relative_to(destination).as_posix(), 'size': scriptpath.stat().st_size,
         'sha256': digest(scriptpath), 'purpose': 'Reproducible local export helper; no network or Git operations'},
    ]
    thirdparty = []
    for name, upstream in UPSTREAMS.items():
        repo = source / 'work/literature_code' / name
        reporel = repo.relative_to(source).as_posix()
        licenses = sorted(f['path'] for f in files if f['path'].startswith(reporel + '/')
                          and Path(f['path']).name.lower().startswith(('license', 'licence', 'copying', 'notice')))
        submodules = []
        for gm in sorted(repo.rglob('.gitmodules')):
            if '.git' in gm.parts:
                continue
            config = configparser.ConfigParser()
            config.read(gm)
            for section in config.sections():
                subpath = gm.parent / config.get(section, 'path')
                prefix = subpath.relative_to(source).as_posix() + '/'
                localfiles = sum(f['path'].startswith(prefix) for f in files)
                submodules.append({'declared_by': gm.relative_to(source).as_posix(),
                                   'path': subpath.relative_to(source).as_posix(),
                                   'upstream_url': config.get(section, 'url'),
                                   'directory_exists': subpath.is_dir(), 'exported_regular_file_count': localfiles,
                                   'state': 'populated_local_source' if localfiles else 'empty_local_directory'})
        thirdparty.append({'path': reporel, 'canonical_source_url': upstream,
                           'local_head': repository_head(repo), 'license_notice_paths': licenses,
                           'license_note': 'Preserved available upstream license/notice files without changes' if licenses else 'No license/notice file found in this local snapshot; no license is inferred',
                           'submodules': submodules})

    created_at = datetime.now(timezone.utc).isoformat()
    write_json(destination / 'THIRD_PARTY_SOURCES.json', {
        'schema_version': 1, 'created_at_utc': created_at,
        'scope': 'Provenance read from existing local checkouts; no network fetching was performed',
        'flattening': 'All .git directories/files are excluded. Available upstream source files, documentation, licenses and .gitmodules are retained verbatim. Empty uninitialized submodules remain recorded as empty local directories.',
        'repositories': thirdparty,
    })
    write_json(destination / 'BACKUP_EXCLUSIONS.json', {
        'schema_version': 1, 'created_at_utc': created_at,
        'policy': 'Exclude credential/environment originals and backups, Git history/metadata, installed dependencies and generated caches. Preserve user data/results, presentation/TeX/ZIP artifacts, third-party sources and upstream dist assets.',
        'entries': sorted(excluded, key=lambda e: e['path']),
        'generated_environment_template': template.relative_to(destination).as_posix(),
    })
    write_json(destination / 'BACKUP_MANIFEST.json', {
        'schema_version': 1, 'created_at_utc': created_at,
        'source_root': str(source), 'source_regular_file_count': len(files),
        'source_regular_file_bytes': sum(f['size'] for f in files),
        'source_files': sorted(files, key=lambda e: e['path']),
        'source_symlinks': sorted(links, key=lambda e: e['path']),
        'source_directories': sorted(directories),
        'generated_files': generated,
        'metadata_files': ['BACKUP_MANIFEST.json', 'BACKUP_EXCLUSIONS.json', 'THIRD_PARTY_SOURCES.json'],
        'verification': 'Every source file SHA256 compared with its copy, then source rehashed; source size and modification time unchanged during its copy. Additional source/copy verification performed before handoff.',
    })
    failures = []
    for entry in files:
        rel = entry['path']
        if digest(source / rel) != entry['sha256'] or digest(destination / rel) != entry['sha256']:
            failures.append(rel)
    for entry in links:
        rel = entry['path']
        if os.readlink(source / rel) != entry['target'] or os.readlink(destination / rel) != entry['target']:
            failures.append(rel)
    if failures:
        raise RuntimeError('Final source/copy verification failed: ' + ', '.join(failures))
    print(json.dumps({'destination': str(destination), 'source_regular_files': len(files),
                      'source_bytes': sum(f['size'] for f in files), 'symlinks': len(links),
                      'generated_files': len(generated), 'metadata_files': 3,
                      'excluded_entries': len(excluded), 'source_copy_hash_mismatches': 0,
                      'third_party_repositories': len(thirdparty)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
