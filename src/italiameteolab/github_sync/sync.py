from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import requests

from ..config import Settings
from ..database import Database


DEFAULT_PUBLISH_FILES = [
    ".env.example", ".gitignore", "README.md", "LICENSE", "SECURITY.md",
    "CONTRIBUTING.md", "pyproject.toml", "requirements.txt",
    "avvia_italia_meteo_lab.bat", "config/*.yaml", "docs/**/*.md",
    "notebooks/README.md", "src/**/*.py", "tests/**/*.py",
    "data/exports/dashboard.html", "data/exports/events.json",
    "data/exports/stations.geojson", "data/exports/climatologies.csv",
    "data/exports/status.json", "data/exports/report.md",
    "data/exports/report.html", "data/exports/CHANGELOG_AUTO.md",
]
FORBIDDEN_PARTS = {".git", ".venv", "__pycache__", "raw", "validated", "processed"}
FORBIDDEN_SUFFIXES = {".duckdb", ".wal", ".pyc", ".pyo"}
SECRET_PATTERNS = [
    re.compile(r"gh[ps]_[A-Za-z0-9_]{30,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),
    # Un'assegnazione è sospetta solo se il valore assomiglia a una credenziale,
    # non quando è un'espressione Python/JavaScript o un testo di documentazione.
    re.compile(
        r"(?i)(password|passwd|api[_-]?key|access[_-]?token)\s*[=:]\s*"
        r"['\"]?[A-Za-z0-9_!@#$%^&*+=]{12,}['\"]?"
    ),
    re.compile(r"AKIA[0-9A-Z]{16}"),
]
MANIFEST_NAME = ".italia-meteo-lab-publish.json"


def sync_github(
    settings: Settings,
    database: Database,
    *,
    dry_run: bool = False,
    publish: bool = False,
) -> dict[str, object]:
    """Prepara o pubblica il manifest GitHub.

    L'anteprima è il comportamento predefinito. La mutazione remota richiede
    ``publish=True`` oppure ``auto_publish: true`` nella configurazione.
    """
    config = settings.section("github_sync")
    if not config.get("enabled", False) and not dry_run:
        return {"status": "skipped", "message": "GitHub sync disabilitato in configurazione"}
    plan, files = _build_publish_plan(settings, config)
    if plan["blocked"]:
        return {"status": "blocked", **plan}
    should_publish = bool(publish or config.get("auto_publish", False)) and not dry_run
    if not should_publish:
        return {"status": "preview", **plan}
    if not config.get("enabled", False):
        return {"status": "blocked", **plan, "message": "Abilitare github_sync prima del push"}
    message = _commit_message(database)
    if str(config.get("mode", "local")) == "api":
        return _api_sync(settings, config, message, files, plan)
    return _local_sync(settings, config, message, files, plan)


def preview_publish(settings: Settings) -> dict[str, object]:
    plan, _ = _build_publish_plan(settings, settings.section("github_sync"))
    return {"status": "blocked" if plan["blocked"] else "preview", **plan}


def _build_publish_plan(
    settings: Settings, config: dict[str, object]
) -> tuple[dict[str, object], list[tuple[str, Path]]]:
    configured = config.get("publish_files") or config.get("api_files") or DEFAULT_PUBLISH_FILES
    patterns = [str(value) for value in configured]
    maximum = int(float(config.get("max_file_mb", 25)) * 1024 * 1024)
    selected: dict[str, Path] = {}
    for pattern in patterns:
        if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            continue
        for path in settings.root.glob(pattern):
            if not path.is_file():
                continue
            resolved = path.resolve()
            if settings.root not in resolved.parents:
                continue
            relative = resolved.relative_to(settings.root).as_posix()
            selected[relative] = resolved
    files: list[tuple[str, Path]] = []
    skipped: list[dict[str, object]] = []
    blocked: list[dict[str, str]] = []
    total = 0
    for relative, path in sorted(selected.items()):
        reason = _forbidden_reason(relative)
        if reason:
            blocked.append({"path": relative, "reason": reason})
            continue
        size = path.stat().st_size
        if size > maximum:
            skipped.append({"path": relative, "reason": "file_too_large", "bytes": size})
            continue
        if _contains_secret(path):
            blocked.append({"path": relative, "reason": "possible_secret"})
            continue
        files.append((relative, path))
        total += size
    plan = {
        "mode": str(config.get("mode", "local")),
        "branch": str(config.get("branch", "main")),
        "repository": _target_label(settings, config),
        "file_count": len(files),
        "total_bytes": total,
        "total_mb": round(total / 1024 / 1024, 2),
        "files": [relative for relative, _ in files],
        "skipped": skipped,
        "blocked": blocked,
    }
    return plan, files


def _target_label(settings: Settings, config: dict[str, object]) -> str:
    if str(config.get("mode", "local")) == "api":
        return os.getenv("GITHUB_REPOSITORY", "").strip() or "non configurato"
    raw = str(config.get("local_repository", "")).strip()
    return str(Path(raw).resolve()) if raw else str(settings.root)


def _forbidden_reason(relative: str) -> str | None:
    path = Path(relative)
    lowered = {part.lower() for part in path.parts}
    if path.name.lower() == ".env":
        return "environment_file"
    if lowered & FORBIDDEN_PARTS:
        return "private_or_generated_directory"
    if path.suffix.lower() in FORBIDDEN_SUFFIXES:
        return "database_or_bytecode"
    return None


def _local_sync(
    settings: Settings,
    config: dict[str, object],
    message: str,
    files: list[tuple[str, Path]],
    plan: dict[str, object],
) -> dict[str, object]:
    raw_repository = str(config.get("local_repository", "")).strip()
    repository = Path(raw_repository).resolve() if raw_repository else settings.root
    if not (repository / ".git").exists():
        raise RuntimeError(f"La cartella non è un repository Git: {repository}")
    if _run_git(repository, ["rev-parse", "--is-inside-work-tree"]).strip() != "true":
        raise RuntimeError(f"Repository Git non valido: {repository}")
    relative_files = [relative for relative, _ in files]
    stale: list[str] = []
    if repository != settings.root:
        stale = _copy_publish_tree(repository, files)
    manifest = repository / MANIFEST_NAME
    manifest.write_text(
        json.dumps({"managed_files": relative_files}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    staged = [*relative_files, *stale, MANIFEST_NAME]
    _run_git(repository, ["add", "-f", "--", *staged])
    status = _run_git(repository, ["status", "--porcelain", "--", *staged])
    if not status.strip():
        return {"status": "unchanged", **plan}
    remote = str(config.get("remote", "origin"))
    _run_git(repository, ["remote", "get-url", remote])
    _run_git(repository, ["commit", "-m", message, "--", *staged])
    branch = str(config.get("branch", "main"))
    _run_git(repository, ["push", remote, f"HEAD:{branch}"])
    return {"status": "pushed", **plan, "message": message}


def _copy_publish_tree(repository: Path, files: list[tuple[str, Path]]) -> list[str]:
    manifest = repository / MANIFEST_NAME
    previous: set[str] = set()
    if manifest.exists():
        try:
            previous = set(json.loads(manifest.read_text(encoding="utf-8")).get("managed_files", []))
        except (OSError, ValueError, AttributeError):
            previous = set()
    current = {relative for relative, _ in files}
    removed: list[str] = []
    for stale in sorted(previous - current):
        target = (repository / stale).resolve()
        if repository in target.parents and target.is_file():
            target.unlink()
            removed.append(stale)
    for relative, source in files:
        destination = repository / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    return removed


def _api_sync(
    settings: Settings,
    config: dict[str, object],
    message: str,
    files: list[tuple[str, Path]],
    plan: dict[str, object],
) -> dict[str, object]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    repository = os.getenv("GITHUB_REPOSITORY", "").strip()
    branch = os.getenv("GITHUB_BRANCH", str(config.get("branch", "main"))).strip()
    if not token or not repository:
        raise RuntimeError("GITHUB_TOKEN e GITHUB_REPOSITORY sono obbligatori in modalità API")
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    base = f"https://api.github.com/repos/{repository}"
    ref = _api_json(session.get(
        f"{base}/git/ref/heads/{quote(branch, safe='')}", timeout=30
    ), "lettura branch")
    parent_sha = str(ref["object"]["sha"])
    commit = _api_json(
        session.get(f"{base}/git/commits/{parent_sha}", timeout=30), "lettura commit"
    )
    base_tree = str(commit["tree"]["sha"])
    tree_data = _api_json(
        session.get(f"{base}/git/trees/{base_tree}", params={"recursive": "1"}, timeout=60),
        "lettura albero",
    )
    remote = {str(item["path"]): str(item["sha"]) for item in tree_data.get("tree", []) if item.get("type") == "blob"}
    changed = [(relative, path) for relative, path in files if remote.get(relative) != _git_blob_sha(path.read_bytes())]
    if not changed:
        return {"status": "unchanged", **plan}
    entries = []
    for relative, path in changed:
        blob = _api_json(session.post(
            f"{base}/git/blobs",
            json={"content": base64.b64encode(path.read_bytes()).decode("ascii"), "encoding": "base64"},
            timeout=120,
        ), f"creazione blob {relative}")
        entries.append({"path": relative, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    new_tree = _api_json(session.post(
        f"{base}/git/trees", json={"base_tree": base_tree, "tree": entries}, timeout=60
    ), "creazione albero")
    new_commit = _api_json(session.post(
        f"{base}/git/commits",
        json={"message": message, "tree": new_tree["sha"], "parents": [parent_sha]},
        timeout=60,
    ), "creazione commit")
    _api_json(session.patch(
        f"{base}/git/refs/heads/{quote(branch, safe='')}",
        json={"sha": new_commit["sha"], "force": False}, timeout=60,
    ), "aggiornamento branch")
    return {
        "status": "pushed", **plan, "repository": repository,
        "changed_files": len(changed), "commit_sha": new_commit["sha"], "message": message,
    }


def _api_json(response: requests.Response, action: str) -> dict[str, object]:
    if response.status_code not in range(200, 300):
        raise RuntimeError(f"GitHub API: {action} fallita ({response.status_code})")
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"GitHub API: risposta inattesa durante {action}")
    return payload


def _git_blob_sha(content: bytes) -> str:
    header = f"blob {len(content)}\0".encode("ascii")
    return hashlib.sha1(header + content).hexdigest()  # noqa: S324 - formato oggetto Git


def _commit_message(database: Database) -> str:
    with database.connect(read_only=True) as connection:
        latest = connection.execute("""
            SELECT coalesce(stations_updated,0), coalesce(rows_inserted,0),
              coalesce(events_detected,0)
            FROM update_log ORDER BY started_at DESC LIMIT 1
        """).fetchone() or (0, 0, 0)
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    return (
        f"Meteo update {stamp}: {latest[0]} stazioni, "
        f"{latest[1]} nuovi dati, {latest[2]} eventi"
    )


def _contains_secret(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return True
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


def _run_git(repository: Path, arguments: list[str]) -> str:
    process = subprocess.run(
        ["git", "-C", str(repository), *arguments],
        text=True, capture_output=True, check=False,
    )
    if process.returncode != 0:
        raise RuntimeError(process.stderr.strip() or process.stdout.strip())
    return process.stdout
