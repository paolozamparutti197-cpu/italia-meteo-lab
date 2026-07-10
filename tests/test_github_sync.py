from __future__ import annotations

import importlib
import json


def _configure(settings, **overrides):
    config = {
        "enabled": True,
        "mode": "local",
        "local_repository": str(settings.root),
        "branch": "main",
        "publish_files": ["data/exports/report.md"],
        "max_file_mb": 25,
    }
    config.update(overrides)
    settings.values["github_sync"] = config


def test_github_sync_is_preview_by_default(settings, database):
    (settings.path("exports") / "report.md").write_text("safe", encoding="utf-8")
    _configure(settings)
    module = importlib.import_module("italiameteolab.github_sync.sync")
    result = module.sync_github(settings, database)
    assert result["status"] == "preview"
    assert result["files"] == ["data/exports/report.md"]
    assert result["file_count"] == 1


def test_local_publish_uses_safe_git_arguments(settings, database, monkeypatch):
    module = importlib.import_module("italiameteolab.github_sync.sync")
    (settings.root / ".git").mkdir()
    (settings.path("exports") / "report.md").write_text("safe", encoding="utf-8")
    _configure(settings)
    calls = []

    def fake_run(repository, arguments):
        calls.append(arguments)
        if arguments[:2] == ["rev-parse", "--is-inside-work-tree"]:
            return "true\n"
        if arguments[0] == "status":
            return " M data/exports/report.md"
        if arguments[:2] == ["remote", "get-url"]:
            return "https://example.test/repo.git"
        return ""

    monkeypatch.setattr(module, "_run_git", fake_run)
    result = module.sync_github(settings, database, publish=True)
    assert result["status"] == "pushed"
    assert [call[0] for call in calls] == [
        "rev-parse", "add", "status", "remote", "commit", "push"
    ]
    assert calls[-1][-1] == "HEAD:main"
    assert all(isinstance(call, list) for call in calls)


def test_secret_blocks_publish_plan(settings, database):
    path = settings.path("exports") / "report.md"
    path.write_text("password=" + "ThisMustNeverBePublished123", encoding="utf-8")
    _configure(settings)
    module = importlib.import_module("italiameteolab.github_sync.sync")
    result = module.sync_github(settings, database)
    assert result["status"] == "blocked"
    assert result["blocked"] == [
        {"path": "data/exports/report.md", "reason": "possible_secret"}
    ]


def test_external_publish_removes_only_previously_managed_stale_file(tmp_path):
    module = importlib.import_module("italiameteolab.github_sync.sync")
    repository = tmp_path / "repo"
    repository.mkdir()
    stale = repository / "old.md"
    stale.write_text("old", encoding="utf-8")
    unrelated = repository / "personal.md"
    unrelated.write_text("keep", encoding="utf-8")
    (repository / module.MANIFEST_NAME).write_text(
        json.dumps({"managed_files": ["old.md"]}), encoding="utf-8"
    )
    source = tmp_path / "new.md"
    source.write_text("new", encoding="utf-8")
    removed = module._copy_publish_tree(repository, [("new.md", source)])
    assert removed == ["old.md"]
    assert not stale.exists()
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert (repository / "new.md").read_text(encoding="utf-8") == "new"


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        return self.payload


class FakeGitHubSession:
    def __init__(self):
        self.headers = {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        if "/git/ref/heads/" in url:
            return FakeResponse({"object": {"sha": "parent-sha"}})
        if "/git/commits/parent-sha" in url:
            return FakeResponse({"tree": {"sha": "base-tree"}})
        if "/git/trees/base-tree" in url:
            return FakeResponse({"tree": []})
        raise AssertionError(url)

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if url.endswith("/git/blobs"):
            return FakeResponse({"sha": "blob-sha"}, 201)
        if url.endswith("/git/trees"):
            return FakeResponse({"sha": "new-tree"}, 201)
        if url.endswith("/git/commits"):
            return FakeResponse({"sha": "new-commit"}, 201)
        raise AssertionError(url)

    def patch(self, url, **kwargs):
        self.calls.append(("PATCH", url, kwargs))
        return FakeResponse({"object": {"sha": "new-commit"}})


def test_api_publish_creates_one_atomic_commit(settings, database, monkeypatch):
    module = importlib.import_module("italiameteolab.github_sync.sync")
    (settings.path("exports") / "report.md").write_text("safe", encoding="utf-8")
    _configure(settings, mode="api")
    fake = FakeGitHubSession()
    monkeypatch.setattr(module.requests, "Session", lambda: fake)
    monkeypatch.setenv("GITHUB_TOKEN", "test-token-not-a-real-secret")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repository")
    result = module.sync_github(settings, database, publish=True)
    assert result["status"] == "pushed"
    assert result["changed_files"] == 1
    assert result["commit_sha"] == "new-commit"
    commit_calls = [call for call in fake.calls if call[0] == "POST" and call[1].endswith("/git/commits")]
    assert len(commit_calls) == 1
    assert sum(call[0] == "PATCH" for call in fake.calls) == 1
