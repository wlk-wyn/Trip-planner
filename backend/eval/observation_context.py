"""Backend evaluation provenance; never collect prompts, endpoints or credentials."""
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import os
from pathlib import Path
import platform
import re
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]


def utc_stamp():
    return datetime.now(timezone.utc).isoformat()


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def source_digest(root=REPO):
    root = Path(root)
    paths = set((root / 'backend/app').rglob('*.py'))
    paths.update((root / 'backend/eval').glob('*.py'))
    paths.update(path for name in ('requirements.txt', 'constraints-demo.txt')
                 if (path := root / 'backend' / name).is_file())
    digest = hashlib.sha256()
    for path in sorted(paths):
        name = path.relative_to(root).as_posix().encode('utf-8')
        content = path.read_bytes().replace(b'\r\n', b'\n')
        digest.update(len(name).to_bytes(4, 'big'))
        digest.update(name)
        digest.update(len(content).to_bytes(8, 'big'))
        digest.update(content)
    return {'algorithm': 'sha256-path-lf-v1', 'sha256': digest.hexdigest(), 'files': len(paths),
            'scope': 'backend/app/**/*.py; backend/eval/*.py; requirements and direct constraints'}


def _git(root, *args):
    try:
        result = subprocess.run(['git', *args], cwd=root, capture_output=True, text=True, timeout=3)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def capture_context(case_file, *, root=REPO):
    """Model config name belongs to the private report; never copy the environment."""
    root = Path(root)
    revision = _git(root, 'rev-parse', 'HEAD')
    dirty = _git(root, 'status', '--porcelain', '--untracked-files=all', '--',
                 'backend/app', 'backend/eval', 'backend/requirements.txt', 'backend/constraints-demo.txt',
                 ':(exclude)backend/eval/results', ':(exclude)backend/eval/evidence')
    versions = {}
    constraints = root / 'backend/constraints-demo.txt'
    if constraints.exists():
        for line in constraints.read_text(encoding='utf-8').splitlines():
            match = re.fullmatch(r'([A-Za-z0-9_.-]+)==[^\s]+', line.strip())
            if match:
                name = match[1]
                try:
                    versions[name] = metadata.version(name)
                except metadata.PackageNotFoundError:
                    versions[name] = None
    return {'schema_version': 1, 'started_at': utc_stamp(), 'finished_at': None,
            'git_revision': revision, 'source_dirty': bool(dirty) if dirty is not None else None,
            'backend_source': source_digest(root), 'source_matches_at_finish': None,
            'case_file_sha256': file_digest(case_file),
            'runtime': {'python': sys.version.split()[0], 'system': platform.system(), 'machine': platform.machine()},
            'dependencies': versions, 'dependency_scope': 'installed versions of direct constrained packages; not a complete lock',
            'engine': os.getenv('PLANNER_ENGINE', 'agent'),
            'fast_multiday_enabled': os.getenv('LLM_FAST_MULTIDAY_TRIPS', '').lower() == 'true',
            'fast_day_trips_enabled': os.getenv('LLM_FAST_DAY_TRIPS', '').lower() == 'true',
            'model_environment_value': os.getenv('LLM_MODEL_ID') or None,
            'model_identity_scope': 'configured name only; no endpoint, credential or provider-side resolved revision'}


def finish_context(context, *, root=REPO):
    ending = source_digest(root)
    context['finished_at'] = utc_stamp()
    context['source_matches_at_finish'] = ending['sha256'] == context['backend_source']['sha256']
    context['final_backend_source_sha256'] = ending['sha256']
