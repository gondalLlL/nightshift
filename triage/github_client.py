"""Repository clients.

SandboxGitHub — the default. Loads a fixture repo (fixtures/demo_repo.json)
and applies the agent's actions to a persistent sandbox state file, so a
run has REAL effects inside the sandbox: labels accumulate, comments are
recorded, review requests are logged. Nothing leaves the machine.

RealGitHub — optional. Talks to the GitHub REST API with a token from the
environment. Reads are live; writes happen only when the Safety Kernel's
dry-run gate is open (GITHUB_WRITE_ENABLED=1 and DRY_RUN=0). Provided so
the same agent can be pointed at a real test repo; judges do not need it.

Both expose the same small surface the agent uses — deliberately, there is
no merge/close/delete method on either client.
"""
from __future__ import annotations

import json
import os
import urllib.request
import urllib.error


class APIError(Exception):
    pass


class SandboxGitHub:
    name = "sandbox"

    def __init__(self, fixture_path: str, state_path: str):
        with open(fixture_path, encoding="utf-8") as fh:
            fixture = json.load(fh)
        self._prs = fixture.get("pull_requests", [])
        self._repo = fixture.get("repository", "sandbox/demo-repo")
        self._state_path = state_path
        self._state = {"labels": {}, "comments": [], "review_requests": []}
        if os.path.exists(state_path):
            try:
                with open(state_path, encoding="utf-8") as fh:
                    self._state = json.load(fh)
            except (ValueError, OSError):
                pass  # corrupt state -> start clean, never crash

    @property
    def repo_label(self) -> str:
        return self._repo

    def list_open_prs(self) -> list:
        return list(self._prs)

    def _save(self) -> None:
        tmp = self._state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._state, fh, indent=2)
        os.replace(tmp, self._state_path)

    def _maybe_fail(self, pr: dict, action_type: str) -> None:
        simulate = pr.get("_simulate") if isinstance(pr, dict) else None
        if isinstance(simulate, dict) and simulate.get("fail_action") == action_type:
            raise APIError(f"simulated API failure on {action_type}")

    def _raw(self, number: int) -> dict:
        for pr in self._prs:
            if isinstance(pr, dict) and pr.get("number") == number:
                return pr
        return {}

    def add_label(self, number: int, label: str) -> dict:
        self._maybe_fail(self._raw(number), "add_label")
        labels = self._state["labels"].setdefault(str(number), [])
        if label not in labels:
            labels.append(label)
        self._save()
        return {"pr": number, "label": label, "applied": True}

    def post_comment(self, number: int, body: str) -> dict:
        self._maybe_fail(self._raw(number), "post_comment")
        cid = len(self._state["comments"]) + 1
        self._state["comments"].append(
            {"id": cid, "pr": number, "body": body})
        self._save()
        return {"pr": number, "comment_id": cid}

    def request_review(self, number: int, reviewer: str) -> dict:
        self._maybe_fail(self._raw(number), "request_review")
        self._state["review_requests"].append(
            {"pr": number, "reviewer": reviewer})
        self._save()
        return {"pr": number, "reviewer": reviewer, "requested": True}


class RealGitHub:
    name = "github"
    API = "https://api.github.com"

    def __init__(self, cfg):
        self.cfg = cfg
        self.repo = cfg.github_repo
        self._token = cfg.github_token

    @property
    def repo_label(self) -> str:
        return self.repo or "(unset)"

    def _request(self, method: str, path: str, payload=None):
        req = urllib.request.Request(
            self.API + path, method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Accept": "application/vnd.github+json",
                     "Authorization": f"Bearer {self._token}",
                     "Content-Type": "application/json",
                     "User-Agent": "nightshift-triage-agent"},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body) if body else {}
        except urllib.error.URLError as exc:
            raise APIError(f"github_api_error:{exc}") from exc

    def list_open_prs(self) -> list:
        if not self.repo:
            raise APIError("GITHUB_REPO is not set")
        raw = self._request("GET", f"/repos/{self.repo}/pulls?state=open&per_page=50")
        prs = []
        for item in raw:
            detail = self._request("GET", f"/repos/{self.repo}/pulls/{item['number']}")
            checks = []
            sha = (detail.get("head") or {}).get("sha")
            if sha:
                runs = self._request(
                    "GET", f"/repos/{self.repo}/commits/{sha}/check-runs")
                for run in runs.get("check_runs", []):
                    conclusion = run.get("conclusion") or (
                        "pending" if run.get("status") != "completed" else "none")
                    checks.append({"name": run.get("name", "check"),
                                   "conclusion": conclusion,
                                   "output": ((run.get("output") or {}).get("summary") or "")})
            prs.append({
                "number": item["number"],
                "title": item.get("title", ""),
                "body": item.get("body") or "",
                "author": (item.get("user") or {}).get("login", "unknown"),
                "draft": bool(item.get("draft")),
                "labels": [l.get("name", "") for l in item.get("labels", [])],
                "additions": detail.get("additions", 0),
                "deletions": detail.get("deletions", 0),
                "changed_files": detail.get("changed_files", 0),
                "files": [],   # file-level detail omitted in github mode v1
                "created_at": item.get("created_at"),
                "updated_at": item.get("updated_at"),
                "checks": checks,
            })
        return prs

    # Writes — reached only through the Safety Kernel + dry-run gate.
    def add_label(self, number: int, label: str) -> dict:
        self._request("POST", f"/repos/{self.repo}/issues/{number}/labels",
                      {"labels": [label]})
        return {"pr": number, "label": label, "applied": True}

    def post_comment(self, number: int, body: str) -> dict:
        resp = self._request("POST", f"/repos/{self.repo}/issues/{number}/comments",
                             {"body": body})
        return {"pr": number, "comment_id": resp.get("id")}

    def request_review(self, number: int, reviewer: str) -> dict:
        self._request("POST", f"/repos/{self.repo}/pulls/{number}/requested_reviewers",
                      {"reviewers": [reviewer]})
        return {"pr": number, "reviewer": reviewer, "requested": True}
