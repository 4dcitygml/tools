# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""An in-memory GitHub for the kit's tests: the endpoints the kit uses.

It encodes what was observed on throwaway repositories on 2026-11-26, and nothing
it shows is evidence about GitHub itself:

- an edit keeps the earlier version; once edited, the history lists every version,
  the first included, newest first, each with its editor (none for a deleted account), and someone
  with write permission can edit a colleague's comment;
- the notification mail carries the text as created (the sender waits long enough);
- a write by the workflow's own token starts no workflow;
- deleting an issue for good needs admin permission;
- an issue lists the pull requests whose text closes it;
- a body or comment longer than 65536 characters is refused;
- a comment says what its writer is to the repository (`author_association`): an owner or member
  whose membership is private says CONTRIBUTOR (an account's `association`).

- one GraphQL query lists a page of issues with their comments and histories;
- a second open pull request for the same branch is refused;
- two edits sent in one GraphQL request are both kept in the history, and the workflow
  starts only after the request is through;
- what an account may do on the repository is asked with the permission endpoint.

Assumed from GitHub's documentation, not observed (to try on GitHub): a pull request's text is
read and rewritten at the issues' path; opening a pull request, or editing its text, starts
`pull_request_target` with the pull request as `pull_request` (no `issue`); a comment on it starts
`issue_comment`, whose `issue` carries `pull_request`; the lock (`PUT .../issues/{n}/lock`) needs
write permission, and an issue says whether it is `locked`.

Measured on GitHub on 2026-11-29, in a locked conversation: the Actions bot's new comment and its
edit of a comment are answered 403 "Unable to create comment because issue is locked."; its edit of
the locked pull request's own text is carried out; people who may write still comment. Not measured,
and left as it was here: an edit or a deletion of a comment there by anyone else.

The run on an issue (proposal-checks.yml), assumed from GitHub's documentation and to try on GitHub:
which events start it and whose (`World.checks_workflow`); that a newer run of the same issue cancels
the older, so that of the events of one request only the last one's run goes on (`following`); that a
job whose token only reads can read an issue's edit histories.

Assumed from GitHub's documentation, not observed: the search finds an account's issues or
pull requests in a repository (`repo:`, `author:`, `type:`), the latest updated first, a page
at a time; `userContentEdits(last:1)` is the oldest version of a text. A pull request answered
by its number carries no checks here (no workflow runs in this GitHub).

The merge of a pull request (GraphQL `mergePullRequest`), assumed from GitHub's documentation and to try
on GitHub: it needs write permission; `expectedHeadOid` must be the head; a pull request that is not open,
or one that a rule of the repository holds back (`merge_refused`: GitHub's own words, as a required
approval), is answered with an error; the title, the message and `authorEmail` handed in become the merge
commit's (`merge` of the pull request, as it was asked). `email_refused` is what is said, here and to
auto-merge, when the address is not accepted. A request without an address is answered with an error here
(GitHub would choose one itself). A pull request answered at its own path names its head: the
branch, the commit (`heads`, or `head_of` asks a real repository) and the repository it comes from.

Auto-merge (GraphQL `enablePullRequestAutoMerge`, and `disablePullRequestAutoMerge` which takes it off; GitHub's page on auto-merge:
"People with write permissions to a repository and pull request authors can disable auto-merge for a pull request"; what closing a pull
request does to an auto-merge on it is not documented: the kit disables first; here a closed pull request is not merged and is refused a new request), assumed from GitHub's documentation and from memory of its messages, to try
on GitHub: a pull request's one check (`ci-report`) is pending until `check_run` says how it ended; with auto-merge on, the pull
request is merged when that check succeeds (the merge commit as asked); one whose check has passed already has `mergeStateStatus` CLEAN
(any other pull request: BLOCKED, or UNKNOWN while `unknown` is set); a repository that does not allow it (`auto_merge_allowed`) answers
"Auto merge is not allowed for this repository". `conflicting` marks a pull request that cannot be merged because main moved. `merge_state` sets `mergeStateStatus` by hand: a repository that
requires no check says CLEAN before the check has run (GitHub's enum: CLEAN means nothing is pending; the check's own state is read apart).
A pull request asked by its number answers `mergeable`, `autoMergeRequest` and its checks' state.

Assumed, not observed: the list of issues honours the
states and the "updated since" it is asked for; edit histories and the pull requests tied
to an issue are answered a page at a time, like comments.

Also here, for the tests and the cycle run: `World` (a repository with its workflow
and the usual accounts).
"""
from __future__ import annotations

import contextlib
import re
import time
import urllib.parse

LIMIT = 65536
_CLOSES = re.compile(r"^Closes #(\d+)\s*$", re.M)     # GitHub's own reading of a pull request's text
STAFF = ("write", "admin", "bot")
MAY_WRITE = ("write", "admin")      # people who may write to the repository: a lock leaves the conversation to them
LOCKED = "Unable to create comment because issue is locked."      # GitHub's answer, for a new comment and for an edit alike


class FakeGitHub:
    def __init__(self, repo: str = "owner/repo"):
        self.repo = repo
        self.users: dict = {}
        self.nodes: dict = {}        # number -> issue or pull request
        self.comments: dict = {}     # id -> comment
        self.emails: list = []       # the texts mailed at creation
        self.workflow = None         # callable(event), like the repository's workflow
        self.page_size = 100
        self.policy = "all"
        self.down = False            # True: every call fails like a lost connection
        self.writes_left = None      # int: the connection is lost after this many writes
        self.writes = 0
        self._n = 0
        self._cid = 1000
        self.branches = {"main"}     # what the city repository holds; a push is `branches.add(name)`
        self.branch_exists = lambda name: name in self.branches     # or ask a real repository
        self.heads: dict = {}        # branch -> the commit it holds, as whoever pushed it says
        self.head_of = lambda name: self.heads.get(name, "")         # or ask a real repository
        self.merge_refused = ""      # GitHub's words when a rule of the repository holds a merge back
        self.email_refused = ""      # GitHub's words when it does not accept the address given for a merge commit
        self.permission_open = False       # True: any account may ask the permission endpoint (GitHub's page names no requirement; it was measured to refuse a token that does not push)
        self.auto_merge_allowed = True      # the repository's setting "Allow auto-merge"
        self.auto_merge_text = "Auto merge is not allowed for this repository"      # what GitHub says when it is not allowed (the kit reads none of it)
        self.issue_page_size = 50
        self.edit_page_size = 100    # versions of one edit history in an answer
        self.tied_page_size = 100    # pull requests tied to one issue in an answer
        self.search_page_size = 100  # what the search finds, in an answer
        self.today = None            # "2026-08-01T00:00:00Z": what the clock says when something is written; None: the real time
        self.limited = 0             # so many next calls are answered "rate limit", with a time to wait
        self._held = None            # events of a request that is still being carried out
        self.following: list = []    # while the workflow runs for an event: the events of the same request that come after it
        self.out_of_order = ""       # a part of a path: calls to it are answered 502
        self.calls: list = []        # every request as (method, path), answered or not
        self.add_user("bot-token", "github-actions[bot]", 41898282, role="bot", type="Bot")

    def add_user(self, token: str, login: str, user_id: int, role: str = "none", type: str = "User",
                 association: "str | None" = None) -> str:
        self.users[token] = {"login": login, "id": user_id, "role": role, "type": type, "association": association}
        return token

    # ---- the transport -------------------------------------------------------
    def call(self, path: str, token: str, method: str = "GET", payload=None):
        self.calls.append((method, path))
        if method != "GET" and (path != "/graphql" or "mutation" in (payload or {}).get("query", "")):
            if self.writes_left is not None:
                if self.writes_left <= 0:
                    self.down = True
                self.writes_left -= 1
        if self.down:
            raise ConnectionError("connection lost")
        user = self.users.get(token)
        if user is None:
            return 401, {"message": "Bad credentials"}, {}
        if self.out_of_order and self.out_of_order in path:
            return 502, {"message": "Bad Gateway"}, {}
        if self.limited:
            self.limited -= 1
            return 403, {"message": "You have exceeded a secondary rate limit"}, {"retry-after": "7"}
        if method != "GET":
            self.writes += 1
        url = urllib.parse.urlsplit(path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if url.path == "/user":
            return 200, self._user(user), {"x-oauth-scopes": "public_repo"}
        if url.path == "/graphql":
            return 200, self._graphql(user, payload), {}
        prefix = f"/repos/{self.repo}"
        if not url.path.startswith(prefix):
            return 404, {"message": "Not Found"}, {}
        rest = url.path[len(prefix):]
        for verb, pattern, handler in self._routes():
            found = re.fullmatch(pattern, rest)
            if verb == method and found:
                status, data = handler(user, payload or {}, query, *found.groups())
                return status, data, {}
        return 404, {"message": f"Not Found: {method} {rest}"}, {}

    def _routes(self):
        return [
            ("GET", r"", self._repo),
            ("POST", r"/issues", self._issue_create),
            ("GET", r"/issues/(\d+)", self._issue_get),
            ("PATCH", r"/issues/(\d+)", self._issue_patch),
            ("POST", r"/issues/(\d+)/comments", self._comment_create),
            ("GET", r"/issues/(\d+)/comments", self._comment_list),
            ("GET", r"/collaborators/([^/]+)/permission", self._permission),
            ("GET", r"/issues/comments/(\d+)", self._comment_get),
            ("PATCH", r"/issues/comments/(\d+)", self._comment_patch),
            ("DELETE", r"/issues/comments/(\d+)", self._comment_delete),
            ("PUT", r"/issues/(\d+)/lock", self._lock),
            ("POST", r"/pulls", self._pull_create),
            ("GET", r"/pulls", self._pull_list),
            ("GET", r"/pulls/(\d+)", self._pull_get),
            ("PATCH", r"/pulls/(\d+)", self._pull_patch),
            ("DELETE", r"/git/refs/heads/(.+)", self._ref_delete),
        ]

    # ---- views ---------------------------------------------------------------
    @staticmethod
    def _user(user: dict) -> dict:
        return {"login": user["login"], "id": user["id"], "type": user["type"]}

    def _view(self, node: dict) -> dict:
        out = {k: node[k] for k in ("number", "title", "body", "state", "state_reason", "locked")}
        out.update(user=self._user(node["user"]), node_id=node["node_id"],
                   comments=sum(1 for c in self.comments.values() if c["number"] == node["number"]))
        if node["pull"]:
            out["pull_request"] = {}
            out["html_url"] = f"https://example.invalid/{self.repo}/pull/{node['number']}"
        return out

    def _comment_view(self, comment: dict) -> dict:
        return {"id": comment["id"], "node_id": f"C{comment['id']}", "body": comment["body"],
                "user": self._user(comment["user"]),
                "author_association": self._association(comment["user"])}

    @staticmethod
    def _association(user: dict) -> str:
        return user["association"] or {"admin": "OWNER", "write": "COLLABORATOR", "member": "MEMBER"}.get(user["role"], "NONE")

    def _permission(self, user, _payload, _query, login):
        if user["role"] not in STAFF and not self.permission_open:
            return 403, {"message": "Must have push access"}
        role = next((u["role"] for u in self.users.values() if u["login"] == login), "none")
        return 200, {"permission": {"admin": "admin", "write": "write", "member": "read"}.get(role, "none")}

    def _comment_list(self, _user, _payload, query, number):
        rows = sorted((c for c in self.comments.values() if c["number"] == int(number)), key=lambda c: c["id"])
        size, page = int(query.get("per_page", 30)), int(query.get("page", 1))
        return 200, [self._comment_view(c) for c in rows[(page - 1) * size:page * size]]

    @staticmethod
    def _name(user: dict) -> str:
        return "github-actions" if user["type"] == "Bot" else user["login"]

    @staticmethod
    def _page(rows: list, after, size: int) -> dict:
        start = int(after or 0)
        more = start + size < len(rows)
        return {"pageInfo": {"hasNextPage": more, "endCursor": str(start + size) if more else None}, "nodes": rows[start:start + size]}

    @staticmethod
    def _editor(node: dict):
        """GraphQL `editor`: the actor of the last edit, none for a text never edited (and for a deleted account)."""
        who = node["versions"][-1][0] if len(node["versions"]) > 1 else None
        return who and {"login": who, "__typename": "Bot" if who == "github-actions" else "User"}

    def _edits(self, node: dict, after=None) -> dict:
        versions = node["versions"] if len(node["versions"]) > 1 else []
        return self._page([{"editor": who and {"login": who}, "diff": text} for who, text in reversed(versions)], after, self.edit_page_size)

    def _touch(self, number: int) -> None:
        if number in self.nodes:
            self.nodes[number]["updated"] = self.today or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    def _fire(self, user: dict, name: str, action: str, node: dict, comment: "dict | None" = None) -> None:
        if self.workflow is None or user["type"] == "Bot":
            return
        own = "pull_request" if name == "pull_request_target" else "issue"      # a pull request's own event names it so
        event = {"action": action, own: self._view(node), "sender": self._user(user)}
        if comment:
            event["comment"] = self._comment_view(comment)
        if self._held is not None:
            self._held.append(event)             # the event as it is now; the workflow sees it later
        else:
            self.workflow(event)

    @staticmethod
    def _too_long(payload: dict) -> bool:
        return len(payload.get("body") or "") > LIMIT

    # ---- issues --------------------------------------------------------------
    def _repo(self, user, _payload, _query):
        return 200, {"permissions": {"admin": user["role"] == "admin", "push": user["role"] in STAFF, "pull": True},
                     "pull_request_creation_policy": self.policy}

    def _new_node(self, user, title, body, pull: bool) -> dict:
        self._n += 1
        node = {"number": self._n, "node_id": f"N{self._n}", "title": title, "body": body, "state": "open",
                "state_reason": None, "user": user, "pull": pull, "locked": False,
                "versions": [(self._name(user), body)]}
        self.nodes[node["number"]] = node
        self._touch(node["number"])
        node["created"] = node["updated"]
        return node

    def _issue_create(self, user, payload, _query):
        if self._too_long(payload):
            return 422, {"message": "Validation Failed: body is too long"}
        node = self._new_node(user, payload.get("title") or "", payload.get("body") or "", pull=False)
        self.emails.append(node["body"])
        self._fire(user, "issues", "opened", node)
        return 201, self._view(node)

    def _issue_get(self, _user, _payload, _query, number):
        node = self.nodes.get(int(number))
        return (200, self._view(node)) if node else (410, {"message": "This issue was deleted"})

    def _issue_patch(self, user, payload, _query, number):
        node = self.nodes.get(int(number))
        if node is None:
            return 404, {"message": "Not Found"}
        if user["role"] not in STAFF and user["login"] != node["user"]["login"]:
            return 403, {"message": "Must have write access or be the author"}
        if self._too_long(payload):
            return 422, {"message": "Validation Failed: body is too long"}
        self._touch(node["number"])
        if "title" in payload:                 # GitHub's issue update takes a title; a title is no part of the edit history
            node["title"] = payload["title"]
        if "state" in payload:
            node["state"], node["state_reason"] = payload["state"], payload.get("state_reason")
        if "body" in payload and payload["body"] != node["body"]:
            node["body"] = payload["body"]
            node["versions"].append((self._name(user), node["body"]))
            self._fire(user, "pull_request_target" if node["pull"] else "issues", "edited", node)
        return 200, self._view(node)

    def _comment_create(self, user, payload, _query, number):
        node = self.nodes.get(int(number))
        if node is None:
            return 404, {"message": "Not Found"}
        if node["locked"] and user["role"] not in MAY_WRITE:      # the Actions bot too, whatever its token may write
            return 403, {"message": LOCKED}
        if self._too_long(payload):
            return 422, {"message": "Validation Failed: body is too long"}
        self._cid += 1
        comment = {"id": self._cid, "number": node["number"], "body": payload.get("body") or "", "user": user,
                   "versions": [(self._name(user), payload.get("body") or "")]}
        self.comments[comment["id"]] = comment
        self._touch(node["number"])
        self.emails.append(comment["body"])
        self._fire(user, "issue_comment", "created", node, comment)
        return 201, self._comment_view(comment)

    def _comment_get(self, _user, _payload, _query, cid):
        comment = self.comments.get(int(cid))
        return (200, self._comment_view(comment)) if comment else (404, {"message": "Not Found"})

    def _comment_patch(self, user, payload, _query, cid):
        comment = self.comments.get(int(cid))
        if comment is None:
            return 404, {"message": "Not Found"}
        if user["role"] not in STAFF and user["login"] != comment["user"]["login"]:
            return 403, {"message": "Must have write access or be the author"}
        if self.nodes[comment["number"]]["locked"] and user["type"] == "Bot":
            return 403, {"message": LOCKED}
        if self._too_long(payload):
            return 422, {"message": "Validation Failed: body is too long"}
        self._touch(comment["number"])
        if payload.get("body") != comment["body"]:
            comment["body"] = payload.get("body") or ""
            comment["versions"].append((self._name(user), comment["body"]))
            self._fire(user, "issue_comment", "edited", self.nodes[comment["number"]], comment)
        return 200, self._comment_view(comment)

    def _comment_delete(self, user, _payload, _query, cid):
        comment = self.comments.get(int(cid))
        if comment is None:
            return 404, {"message": "Not Found"}
        if user["role"] not in STAFF and user["login"] != comment["user"]["login"]:
            return 403, {"message": "Must have write access or be the author"}
        del self.comments[int(cid)]
        return 204, None

    # ---- pull requests ----------------------------------------------------------
    def _open_pulls(self, head: str) -> list:
        return [n for n in self.nodes.values() if n["pull"] and n["state"] == "open" and n["head"] == head]

    def _pull_list(self, _user, _payload, query):
        if "head" not in query:            # every open pull request, as GitHub lists them: with their branch
            return 200, [self._pull_get(None, None, None, n["number"])[1] for n in self.nodes.values() if n["pull"] and n["state"] == "open"]
        return 200, [self._view(n) for n in self._open_pulls(query.get("head", "").split(":")[-1])]

    def _pull_create(self, user, payload, _query):
        if not self.branch_exists(payload["head"]):
            return 422, {"message": "Validation Failed: head"}
        if self._open_pulls(payload["head"]):
            return 422, {"message": "Validation Failed: a pull request already exists"}
        node = self._new_node(user, payload["title"], payload.get("body") or "", pull=True)
        node.update(head=payload["head"], merged=False, check=None)
        self._fire(user, "pull_request_target", "opened", node)
        return 201, self._view(node)

    def _pull_get(self, _user, _payload, _query, number):
        node = self.nodes.get(int(number))
        if node is None or not node["pull"]:
            return 404, {"message": "Not Found"}
        here = {"full_name": self.repo}
        return 200, {**self._view(node), "merged": node["merged"], "base": {"ref": "main", "repo": here},
                     "head": {"ref": node["head"], "sha": self.head_of(node["head"]), "repo": here}}

    def _ref_delete(self, user, _payload, _query, name):
        """GitHub's `DELETE /git/refs/{ref}`: 204; 422 for a reference that does not exist or the default branch (its page: "Validation failed,
        an attempt was made to delete the default branch, or the endpoint has been spammed"). Needs write permission."""
        if user["role"] not in MAY_WRITE:
            return 403, {"message": "Resource not accessible by personal access token"}
        if name == "main" or name not in self.branches:
            return 422, {"message": "Reference does not exist"}
        self.branches.discard(name)
        self.heads.pop(name, None)
        return 204, None

    def _lock(self, user, _payload, _query, number):
        node = self.nodes.get(int(number))
        if node is None:
            return 404, {"message": "Not Found"}
        if user["role"] not in STAFF:
            return 403, {"message": "Resource not accessible by integration"}
        node["locked"] = True
        return 204, None

    def _pull_patch(self, user, payload, _query, number):
        node = self.nodes.get(int(number))
        if node is None or not node["pull"]:
            return 404, {"message": "Not Found"}
        if user["role"] not in MAY_WRITE:
            return 403, {"message": "Resource not accessible by personal access token"}
        node.update({key: payload[key] for key in ("title", "body") if key in payload})
        if payload.get("state") == "closed" and node["state"] == "open":
            self.close_pull(node["number"], merged=False)
        return 200, self._view(node)

    def check_run(self, number: int, conclusion: str) -> None:
        """The pull request's one check (`ci-report`) ends as `conclusion` ("success" or "failure"); with auto-merge on and a success,
        GitHub merges the pull request as it was asked."""
        node = self.nodes[number]
        node["check"] = conclusion
        if conclusion == "success" and node.get("auto") and node["state"] == "open" and not node.get("conflicting"):
            node["merge"] = {"merge_method": "merge", "sha": node["auto"]["head"], "commit_title": node["auto"]["title"],
                             "commit_message": node["auto"]["body"], "author_email": node["auto"]["email"], "by": node["auto"]["by"]}
            self.close_pull(number, merged=True)

    def close_pull(self, number: int, merged: bool) -> None:
        """What GitHub does when a pull request is merged or closed."""
        pull = self.nodes[number]
        pull.update(state="closed", merged=merged)
        self._touch(number)
        if merged:
            for linked in _CLOSES.findall(pull["body"]):
                if int(linked) in self.nodes:
                    self.nodes[int(linked)].update(state="closed", state_reason="completed")
                    self._touch(int(linked))

    # ---- GraphQL: the operations the kit uses ---------------------------
    def _graphql(self, user, payload) -> dict:
        query, variables = payload["query"], payload.get("variables") or {}
        if "deleteIssue" in query:
            node = next((n for n in self.nodes.values() if n["node_id"] == variables["id"]), None)
            if node is None:                 # GitHub: "Could not resolve to a node with the global id of ..."
                return {"errors": [{"type": "NOT_FOUND", "message": f"Could not resolve to a node with the global id of '{variables['id']}'"}]}
            if user["role"] != "admin":
                return {"errors": [{"type": "FORBIDDEN", "message": "no permission to delete this issue"}]}
            del self.nodes[node["number"]]
            self.comments = {k: c for k, c in self.comments.items() if c["number"] != node["number"]}
            return {"data": {"deleteIssue": {"clientMutationId": None}}}
        if "updateIssue" in query:               # put the data in and take it out of sight, in this order
            self._held = []
            try:
                for text in (variables["data"], variables["after"]):
                    if "updateIssueComment" in query:
                        status, answer = self._comment_patch(user, {"body": text}, {}, variables["id"][1:])
                    else:
                        number = next((n["number"] for n in self.nodes.values() if n["node_id"] == variables["id"]), 0)
                        status, answer = self._issue_patch(user, {"body": text}, {}, number)
                    if status != 200:
                        return {"errors": [{"type": "FORBIDDEN" if status == 403 else "UNPROCESSABLE", "message": answer["message"]}]}
            finally:
                held, self._held = self._held, None
            for at, event in enumerate(held):
                self.following = held[at + 1:]
                self.workflow(event)
            self.following = []
            return {"data": {"put": {"clientMutationId": None}, "hide": {"clientMutationId": None}}}
        if "node(id:" in query:                  # a comment by its node id: its edit history, a page of it
            return {"data": {"node": self._edited(variables.get("id"), variables.get("edits"))}}
        if "search(" in query:                   # an account's issues or its pull requests in this repository
            terms = dict(term.split(":", 1) for term in variables["q"].split())
            rows = [n for n in sorted(self.nodes.values(), key=lambda n: (n["updated"], n["number"]), reverse=True)
                    if terms["repo"] == self.repo and n["pull"] == (terms["type"] == "pr") and self._name(n["user"]) == terms["author"]]
            page = self._page(rows, variables.get("after"), self.search_page_size)
            return {"data": {"search": {**page, "nodes": [self._found(n, "userContentEdits(first:" in query) for n in page["nodes"]]}}}
        if "enablePullRequestAutoMerge" in query:
            node = next((n for n in self.nodes.values() if n["node_id"] == variables["id"] and n["pull"]), None)
            error = (None if node else ("NOT_FOUND", f"Could not resolve to a node with the global id of '{variables['id']}'")) \
                or (None if user["role"] in MAY_WRITE else ("FORBIDDEN", "Resource not accessible by personal access token")) \
                or (None if node["state"] == "open" else ("UNPROCESSABLE", "Pull request is not open")) \
                or (None if self.auto_merge_allowed else ("UNPROCESSABLE", self.auto_merge_text)) \
                or (None if variables["head"] == self.head_of(node["head"]) else ("UNPROCESSABLE", "Head branch was modified")) \
                or self._address_error(query, variables)
            if error:
                return {"errors": [{"type": error[0], "message": error[1]}]}
            node["auto"] = {"head": variables["head"], "title": variables["title"], "body": variables["body"], "email": variables["email"], "by": user["login"]}
            return {"data": {"enablePullRequestAutoMerge": {"clientMutationId": None}}}
        if "mergePullRequest(" in query:
            node = next((n for n in self.nodes.values() if n["node_id"] == variables["id"] and n["pull"]), None)
            error = (None if node else ("NOT_FOUND", f"Could not resolve to a node with the global id of '{variables['id']}'")) \
                or (None if user["role"] in MAY_WRITE else ("FORBIDDEN", "Resource not accessible by personal access token")) \
                or (None if node["state"] == "open" and not node.get("conflicting") and not self.merge_refused
                    else ("UNPROCESSABLE", self.merge_refused or "Pull Request is not mergeable")) \
                or (None if variables["head"] == self.head_of(node["head"]) else ("UNPROCESSABLE", "Head branch was modified. Review and try the merge again.")) \
                or self._address_error(query, variables)
            if error:
                return {"errors": [{"type": error[0], "message": error[1]}]}
            node["merge"] = {"merge_method": "merge", "sha": variables["head"], "commit_title": variables["title"],
                             "commit_message": variables["body"], "author_email": variables["email"], "by": user["login"]}
            self.close_pull(node["number"], merged=True)
            return {"data": {"mergePullRequest": {"pullRequest": {"mergeCommit": {"oid": "c" * 40}}}}}
        if "disablePullRequestAutoMerge" in query:
            node = next((n for n in self.nodes.values() if n["node_id"] == variables["id"] and n["pull"]), None)
            if node is None:
                return {"errors": [{"type": "NOT_FOUND", "message": f"Could not resolve to a node with the global id of '{variables['id']}'"}]}
            if user["role"] not in MAY_WRITE:
                return {"errors": [{"type": "FORBIDDEN", "message": "Resource not accessible by personal access token"}]}
            node.pop("auto", None)
            return {"data": {"disablePullRequestAutoMerge": {"clientMutationId": None}}}
        if "autoMergeRequest" in query:          # one pull request's state: its conflict, its auto-merge, how its check stands
            node = self.nodes.get(variables["num"])
            if node is None or not node["pull"]:
                return {"data": {"repository": {"pullRequest": None}}}
            run = {"success": {"status": "COMPLETED", "conclusion": "SUCCESS"}, "failure": {"status": "COMPLETED", "conclusion": "FAILURE"},
                   "skipped": {"status": "COMPLETED", "conclusion": "SKIPPED"}, "running": {"status": "IN_PROGRESS", "conclusion": None}}.get(node["check"])
            state = node.get("merge_state") or ("DIRTY" if node.get("conflicting") else "UNKNOWN" if node.get("unknown") else "CLEAN" if node["check"] == "success" else "BLOCKED")
            return {"data": {"repository": {"pullRequest": {
                "mergeable": "CONFLICTING" if node.get("conflicting") else "MERGEABLE", "mergeStateStatus": state, "autoMergeRequest": node.get("auto") and {"enabledAt": "x"},
                "commits": {"nodes": [{"commit": {"checkSuites": {"nodes": [{"checkRuns": {"nodes": [run] if run else []}}]}}}]}}}}}
        if "pullRequest(number:" in query:       # pull requests by their numbers, each under a name of its own
            pulls = {alias: self.nodes.get(int(number)) for alias, number in re.findall(r"(\w+):\s*pullRequest\(number:\s*(\d+)\)", query)}
            return {"data": {"repository": {alias: pull and pull["pull"] and {
                "number": pull["number"], "title": pull["title"], "body": pull["body"], "headRefOid": "", "baseRefOid": "",
                "reviewDecision": None, "labels": {"nodes": []}, "commits": {"nodes": []}} or None for alias, pull in pulls.items()}}}
        if "issues(" in query:
            states = variables.get("states") or re.findall(r"states:([A-Z]+)", query) or ["OPEN", "CLOSED"]   # as asked for
            rows = [n for n in sorted(self.nodes.values(), key=lambda n: -n["number"]) if not n["pull"]
                    and n["state"].upper() in states and n["updated"] >= (variables.get("since") or "")]
            page = self._page(rows, variables.get("cursor"), self.issue_page_size)
            return {"data": {"repository": {"issues": {**page, "nodes": [self._issue_node(n, {}) for n in page["nodes"]]}}}}
        node = self.nodes.get(variables.get("num"))
        if ("userContentEdits" not in query and "closedByPullRequestsReferences" not in query and "comments(" not in query) or node is None or node["pull"]:
            return {"data": {"repository": {"issue": None}}}
        return {"data": {"repository": {"issue": self._issue_node(node, variables)}}}

    def _address_error(self, query: str, variables: dict) -> "tuple | None":
        if "authorEmail:$email" not in query or not variables.get("email"):
            return "UNPROCESSABLE", "a merge was asked without an address for its commit"
        return ("UNPROCESSABLE", self.email_refused) if self.email_refused else None

    def _found(self, node: dict, history: bool = False) -> dict:
        """An issue or a pull request as the search answers it (`history`: with every version of the body, else the oldest)."""
        if node["pull"]:
            return {"number": node["number"], "title": node["title"], "state": "MERGED" if node["merged"] else node["state"].upper(),
                    "url": f"https://example.invalid/{self.repo}/pull/{node['number']}", "updatedAt": node["updated"],
                    "headRefName": node["head"], "isCrossRepository": False}
        found = self._issue_node(node, {})
        oldest = node["versions"][:1] if len(node["versions"]) > 1 else []
        return {**found, "url": f"https://example.invalid/{self.repo}/issues/{node['number']}", "updatedAt": node["updated"],
                "userContentEdits": self._edits(node) if history else {"nodes": [{"editor": who and {"login": who}, "diff": text} for who, text in oldest]}}

    def _edited(self, node_id, after=None):
        """`node(id:)`: a comment (by its `C<id>`) or an issue (by its node id) with a page of its edit history."""
        text = str(node_id)
        holder = self.comments.get(int(text[1:] or 0)) if text[:1] == "C" and text[1:].isdigit() else None
        holder = holder or next((n for n in self.nodes.values() if n["node_id"] == text and not n["pull"]), None)
        return holder and {"userContentEdits": self._edits(holder, after)}

    def _issue_node(self, node: dict, at: dict) -> dict:
        """An issue as GraphQL answers it; `at` holds the places asked from: "after" (comments),
        "edits" (the body's history), "tied" (the pull requests tied to it)."""
        mine = sorted((c for c in self.comments.values() if c["number"] == node["number"]), key=lambda c: c["id"])
        tied = [{"number": p["number"], "headRefName": p["head"], "isCrossRepository": False,
                 "state": "MERGED" if p["merged"] else p["state"].upper(),
                 "url": f"https://example.invalid/{self.repo}/pull/{p['number']}"}
                for p in self.nodes.values() if p["pull"] and str(node["number"]) in _CLOSES.findall(p["body"])]
        comments = {**self._page(mine, at.get("after"), self.page_size), "totalCount": len(mine)}
        return {"id": node["node_id"], "number": node["number"], "title": node["title"], "body": node["body"],
                "state": node["state"].upper(), "stateReason": node["state_reason"] and node["state_reason"].upper(), "createdAt": node["created"],
                "author": {"login": self._name(node["user"]), "databaseId": node["user"]["id"]}, "editor": self._editor(node),
                "closedByPullRequestsReferences": self._page(tied, at.get("tied"), self.tied_page_size),
                "userContentEdits": self._edits(node, at.get("edits")),
                "comments": {**comments, "nodes": [{"id": f"C{c['id']}", "databaseId": c["id"], "body": c["body"],
                                                    "author": {"login": self._name(c["user"]), "__typename": c["user"]["type"]}, "editor": self._editor(c), "authorAssociation": self._association(c["user"]),
                                                    "userContentEdits": self._edits(c)} for c in comments["nodes"]]}}


class World:
    """A repository with its workflows, and the usual accounts: an admin, two reviewers
    with write permission, two outside contributors, a member of the organisation without
    rights on this repository.

    `failed` are the jobs that ended red, each (the job or its script, what was said): a job
    that fails tells nobody who wrote. With `received` the run on an issue is there as well
    (`checks_workflow`); `runs` then says how each of its runs ended."""

    ACCOUNTS = (("t-admin", "city-admin", 11, "admin"), ("t-review", "city-reviewer", 12, "write"),
                ("t-second", "city-second", 13, "write"), ("t-ann", "ann", 21, "none"), ("t-bob", "bob", 22, "none"),
                ("t-member", "org-member", 14, "member"))

    def __init__(self, repo: str = "owner/repo", workflow: bool = True, received=None, checks=None, city: "str | None" = None):
        self.repo, self.hub = repo, FakeGitHub(repo)
        for token, login, user_id, role in self.ACCOUNTS:
            self.hub.add_user(token, login, user_id, role=role)
        self.admin, self.reviewer, self.second, self.ann, self.bob, self.member = (self.client(a[0]) for a in self.ACCOUNTS)
        self.failed: list = []
        self.runs: list = []
        if workflow:
            guard = self.intake_workflow(self.client("bot-token"))
            judging = self.checks_workflow(received, checks, city) if received else None
            self.hub.workflow = lambda event: (guard(event), judging and judging(event))[0]

    def intake_workflow(self, bot):
        """The steps of intake.yml in their order: a pull request just opened is locked
        first, then whatever the event brought is guarded, also when the lock failed;
        returns what the guard rewrote."""
        from shared.gh_client import GitHubError
        from workflow import issue_out_of_sight, pull_request_lock

        def step(script, event: dict):
            try:
                return script.run(event, self.repo, bot)
            except GitHubError as exc:
                self.failed.append((script.__name__.rpartition(".")[2], str(exc)))

        def run(event: dict):
            if "pull_request" in event and event.get("action") == "opened":
                step(pull_request_lock, event)
            return step(issue_out_of_sight, event)
        return run

    def checks_workflow(self, received, checks=None, city: "str | None" = None):
        """proposal-checks.yml, as a run of it goes for an event: what starts it, its one run
        an issue, and its two jobs. `judge` holds a token that only reads, and hands on what
        the workflow's outputs hand on: two commit ids and the rows as text; `write` holds the
        token that writes. `received` and `checks` are what the tools' entry hands in (the
        issue stage's receiving, or what stands in for it without git; the city's checks);
        `city` is the runner's checkout of the city's main when git is real."""
        from issue_stage import issue_intake, issue_receiving
        from shared.gh_client import GitHub, GitHubError
        from workflow import issue_run
        asks = lambda method, path, payload: method == "GET" or (path == "/graphql" and "mutation" not in payload["query"])      # noqa: E731
        reads = GitHub("bot-token", pause=0, sleep=lambda _seconds: None, call=lambda path, token, method="GET", payload=None: (
            self.hub.call(path, token, method, payload) if asks(method, path, payload) and "/collaborators/" not in path        # who is of the city: 403 for a token
            else (403, {"message": "Resource not accessible by integration"}, {})))                                            # that does not push (measured)
        writes, running = self.client("bot-token"), {}

        def by_the_proposer(event: dict) -> bool:        # the workflow's concurrency group: the issue, and that its author wrote
            return "issue" in event and event["sender"]["login"] == event["issue"]["user"]["login"]

        def run(event: dict) -> None:
            issue, comment = event.get("issue"), event.get("comment")
            if not issue or event["action"] != "edited" or not by_the_proposer(event):       # `on:`; and anyone else's edit cancels nothing
                return
            number = issue["number"]
            running[number] = me = object()                                                  # a newer run cancels the older
            ended = lambda how: self.runs.append((number, how))                              # noqa: E731
            if "pull_request" in issue or issue["state"] != "open" or (comment and comment["user"]["login"] != issue["user"]["login"]):
                return ended("skipped")                                                      # the job's `if`
            if any(by_the_proposer(later) and later["issue"]["number"] == number for later in self.hub.following):
                return ended("cancelled")
            head = base = crossed = ""
            try:                                                                             # the job `judge`
                got = issue_run.proposal(event, self.repo, reads, issue_intake.load)
                if got:
                    head, base = got["head"], issue_run.git(city, "rev-parse", "HEAD").stdout.strip() if city else "b" * 40
                    with issue_run.cloned(city) if city else contextlib.nullcontext() as clone:
                        found = issue_run.judge(issue_run.taken(issue_run.kept(got)), clone, received, issue_receiving.REFUSED, checks)
                    crossed = issue_run.crossing(found)
            except Exception as exc:  # noqa: BLE001 - whatever ends a step red
                self.failed.append(("judge", str(exc)))
            if running[number] is not me:
                return ended("cancelled")
            if not head:
                return ended("quiet")
            try:                                                                             # the job `write`
                ended(issue_run.write(writes, self.repo, number, head, base, crossed) or "quiet")
            except (ValueError, GitHubError) as exc:
                self.failed.append(("write", str(exc)))
        return run

    def client(self, token: str):
        from shared.gh_client import GitHub
        return GitHub(token, call=self.hub.call, pause=0, sleep=lambda _seconds: None)
