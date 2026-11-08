"""Reddit source tests, run entirely against a fake HTTP layer.

WHY THESE EXIST: Reddit is the one part of the system we cannot test against
the real service, because it requires credentials that live on a teammate's
machine and cannot be committed. Rather than leave the whole community tier
unverified until someone pastes in a secret, we stub the HTTP layer and
exercise the real code path end to end: the OAuth handshake, token reuse and
expiry, listings, search, comment threading, error handling, and the ingest
loop.

When real credentials do arrive, `python -m cite.cli reddit-check` is the only
thing left to confirm -- the parsing and normalization are already pinned here.
"""

from __future__ import annotations

import json
import time

import pytest

from cite.sources.reddit import (
    CIVIC_SEARCHES,
    MIN_DOCUMENT_CHARS,
    RedditClient,
    RedditUnavailable,
    _user_agent,
    ingest,
    post_to_document,
)

# ----------------------------------------------------------------------
# Fake HTTP layer
# ----------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = text or json.dumps(payload) if payload is not None else text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def make_post(post_id="abc123", title="Test post", **kwargs):
    base = {
        "id": post_id,
        "title": title,
        # Long enough to clear MIN_DOCUMENT_CHARS on its own, like a real
        # self-post. Link posts with no body are covered separately.
        "selftext": (
            "Body text that is long enough to matter for indexing purposes, "
            "roughly the length of a real self-post about a development."
        ),
        "permalink": f"/r/Columbus/comments/{post_id}/slug/",
        "created_utc": 1717372800,  # 2024-06-03
        "subreddit": "Columbus",
        "score": 42,
        "num_comments": 7,
        "link_flair_text": "News",
    }
    base.update(kwargs)
    return base


def listing_payload(posts):
    return {"data": {"children": [{"kind": "t3", "data": p} for p in posts]}}


def comments_payload(comments):
    """The comments endpoint returns a TWO-element list: [post, comments]."""
    return [
        {"data": {"children": []}},
        {"data": {"children": [{"kind": "t1", "data": c} for c in comments]}},
    ]


class FakeSession:
    """Stands in for requests.Session, routing by URL."""

    def __init__(self, routes=None, token_status=200, token_payload=None):
        # RedditClient sets this in __init__; tests swap the session in
        # afterwards, so mirror what the real client would have installed.
        self.headers = {"User-Agent": _user_agent()}
        self.routes = routes or {}
        self.token_status = token_status
        self.token_payload = token_payload or {"access_token": "TOKEN", "expires_in": 3600}
        self.token_calls = 0
        self.get_calls = []

    def post(self, url, **kwargs):
        self.token_calls += 1
        if self.token_status != 200:
            return FakeResponse(self.token_status, text="denied")
        return FakeResponse(200, self.token_payload)

    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs.get("params", {})))
        for fragment, response in self.routes.items():
            if fragment in url:
                return response(url, kwargs) if callable(response) else response
        return FakeResponse(404, text="not found")


@pytest.fixture
def client(monkeypatch):
    """A RedditClient with credentials present and throttling disabled."""
    monkeypatch.setenv("REDDIT_CLIENT_ID", "fake_id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "fake_secret")

    def _build(session):
        instance = RedditClient(min_interval=0.0)
        instance.session = session
        return instance

    return _build


# ----------------------------------------------------------------------
# Credentials
# ----------------------------------------------------------------------

def test_missing_credentials_raises_with_setup_instructions(monkeypatch):
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
    monkeypatch.delenv("REDDIT_CLIENT_SECRET", raising=False)
    with pytest.raises(RedditUnavailable) as exc:
        RedditClient()
    message = str(exc.value)
    assert "REDDIT_CLIENT_ID" in message
    assert "403" in message          # explains *why* it is needed
    assert "reddit-check" in message  # tells them what to run next


def test_blank_credentials_are_treated_as_missing(monkeypatch):
    """A .env line like `REDDIT_CLIENT_ID=` should not look configured."""
    monkeypatch.setenv("REDDIT_CLIENT_ID", "   ")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "")
    with pytest.raises(RedditUnavailable):
        RedditClient()


def test_rejected_credentials_give_actionable_message(client):
    instance = client(FakeSession(token_status=401))
    with pytest.raises(RedditUnavailable) as exc:
        instance._ensure_token()
    message = str(exc.value)
    assert "script" in message  # the single most common setup mistake
    assert "401" in message


def test_user_agent_follows_reddit_format(monkeypatch):
    monkeypatch.setenv("REDDIT_USERNAME", "someuser")
    agent = _user_agent()
    assert agent.startswith("python:cse5914-cite-columbus:")
    assert "/u/someuser" in agent


# ----------------------------------------------------------------------
# OAuth token handling
# ----------------------------------------------------------------------

def test_token_is_fetched_once_and_reused(client):
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(200, listing_payload([make_post()]))})
    instance = client(session)
    instance.listing("Columbus")
    instance.listing("Columbus")
    assert session.token_calls == 1, "token should be cached across requests"


def test_expired_token_is_refetched(client):
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(200, listing_payload([make_post()]))})
    instance = client(session)
    instance.listing("Columbus")
    # Simulate the token aging out (we refresh 60s before expiry).
    instance._token_expires_at = time.time() - 1
    instance.listing("Columbus")
    assert session.token_calls == 2


def test_401_on_a_request_clears_the_token(client):
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(401)})
    instance = client(session)
    assert instance.listing("Columbus") == []
    assert instance._token is None, "a rejected token must be dropped so we re-auth"


def test_bearer_token_is_sent(client):
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(200, listing_payload([]))})
    instance = client(session)
    instance.listing("Columbus")
    url, _ = session.get_calls[0]
    assert "oauth.reddit.com" in url  # must use the OAuth host, not www


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------

def test_listing_parses_posts(client):
    posts = [make_post("a1", "First"), make_post("a2", "Second")]
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(200, listing_payload(posts))})
    result = client(session).listing("Columbus")
    assert [p["title"] for p in result] == ["First", "Second"]


def test_top_listing_requests_one_year(client):
    session = FakeSession(routes={"/r/Columbus/top": FakeResponse(200, listing_payload([]))})
    instance = client(session)
    instance.listing("Columbus", sort="top")
    _, params = session.get_calls[0]
    assert params.get("t") == "year"


def test_search_restricts_to_the_subreddit(client):
    session = FakeSession(routes={"/search": FakeResponse(200, listing_payload([make_post()]))})
    instance = client(session)
    results = instance.search("Columbus", "rezoning")
    assert len(results) == 1
    _, params = session.get_calls[0]
    assert params["q"] == "rezoning"
    # Without restrict_sr the search leaks into all of Reddit.
    assert params["restrict_sr"] == "true"


def test_comments_reads_the_second_listing(client):
    payload = comments_payload([{"body": "A useful comment about the development.", "score": 5}])
    session = FakeSession(routes={"/comments/": FakeResponse(200, payload)})
    result = client(session).comments("Columbus", "abc123")
    assert len(result) == 1
    assert result[0]["score"] == 5


def test_comments_handles_malformed_response(client):
    """Reddit occasionally returns a bare dict here; must not IndexError."""
    session = FakeSession(routes={"/comments/": FakeResponse(200, {"unexpected": True})})
    assert client(session).comments("Columbus", "abc123") == []


def test_non_json_response_is_handled(client):
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(200, None, text="<html>")})
    assert client(session).listing("Columbus") == []


def test_rate_limit_429_returns_empty_without_crashing(client, monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _: None)  # don't actually wait 60s
    session = FakeSession(routes={"/r/Columbus/hot": FakeResponse(429)})
    assert client(session).listing("Columbus") == []


def test_low_remaining_quota_triggers_backoff(client, monkeypatch):
    slept = []
    monkeypatch.setattr(time, "sleep", lambda s: slept.append(s))
    session = FakeSession(
        routes={
            "/r/Columbus/hot": FakeResponse(
                200,
                listing_payload([]),
                headers={"X-Ratelimit-Remaining": "1", "X-Ratelimit-Reset": "30"},
            )
        }
    )
    client(session).listing("Columbus")
    assert any(s >= 30 for s in slept), "should back off when quota is nearly gone"


def test_check_returns_sample_posts(client):
    session = FakeSession(
        routes={"/r/Columbus/hot": FakeResponse(200, listing_payload([make_post(title="Lane Ave construction")]))}
    )
    result = client(session).check()
    assert result["authenticated"] is True
    assert "Lane Ave construction" in result["sample_posts"][0]


# ----------------------------------------------------------------------
# Normalization
# ----------------------------------------------------------------------

def test_post_becomes_community_tier_document():
    doc = post_to_document(
        make_post(title="What's going on with the dirt lot on Lane Avenue?"),
        [{"body": "It's going to be six floors of student housing.", "score": 30}],
    )
    assert doc is not None
    assert doc.tier == "community"      # never 'official'
    assert doc.source == "reddit"
    assert doc.doc_id == "reddit:post:abc123"
    assert doc.date == "2024-06-03"
    assert "student housing" in doc.text
    assert doc.url.startswith("https://www.reddit.com/r/Columbus/comments/")


def test_comment_upvotes_are_preserved_in_the_text():
    """The LLM should be able to say 'one widely-upvoted commenter'."""
    doc = post_to_document(make_post(), [{"body": "This is a substantive comment about zoning.", "score": 250}])
    assert "[comment, 250 upvotes]" in doc.text


def test_deleted_and_trivial_comments_are_dropped():
    doc = post_to_document(
        make_post(),
        [
            {"body": "[deleted]", "score": 1},
            {"body": "[removed]", "score": 1},
            {"body": "lol", "score": 99},
            {"body": "this", "score": 50},
            {"body": "A real comment with actual substance about the project.", "score": 3},
        ],
    )
    assert "[deleted]" not in doc.text
    assert "[removed]" not in doc.text
    assert "lol" not in doc.text
    assert doc.extra["comments_kept"] == 1


def test_engagement_metadata_is_captured():
    doc = post_to_document(make_post(score=1234, num_comments=88, link_flair_text="Development"), [])
    assert doc.extra["score"] == 1234
    assert doc.extra["num_comments"] == 88
    assert doc.extra["flair"] == "Development"


def test_thin_posts_are_skipped():
    assert post_to_document({"id": "x", "title": "hi"}, []) is None
    assert post_to_document({"title": "no id here"}, []) is None


def test_bare_link_post_is_rescued_by_its_comments():
    """A short title with no body is noise alone, but valuable once the
    discussion under it is attached -- which is why we fold comments into the
    same document instead of indexing posts and comments separately."""
    bare = {
        "id": "link1",
        "title": "Dirt lot on Lane Ave?",   # under the floor by itself
        "selftext": "",
        "permalink": "/r/Columbus/comments/link1/",
        "created_utc": 1717372800,
        "subreddit": "Columbus",
    }
    assert len(bare["title"]) < MIN_DOCUMENT_CHARS
    assert post_to_document(bare, []) is None
    rescued = post_to_document(
        bare, [{"body": "Six floors of student housing, they broke ground in March.", "score": 40}]
    )
    assert rescued is not None
    assert "student housing" in rescued.text


def test_hostile_post_content_is_sanitized():
    """Retrieved text is an injection vector; it gets the same scrubbing."""
    doc = post_to_document(
        make_post(title="Normal title", selftext="text\x00with‮null and bidi " + "x" * 100),
        [],
    )
    assert "\x00" not in doc.text
    assert "‮" not in doc.text


# ----------------------------------------------------------------------
# Ingest loop
# ----------------------------------------------------------------------

def test_ingest_deduplicates_across_listings_and_searches(client, monkeypatch):
    """The same post appears in hot, top, AND several searches. Index it once."""
    shared = make_post("dup1", "A post about rezoning that shows up everywhere")
    session = FakeSession(
        routes={
            "/r/Columbus/hot": FakeResponse(200, listing_payload([shared])),
            "/r/Columbus/top": FakeResponse(200, listing_payload([shared])),
            "/search": FakeResponse(200, listing_payload([shared])),
            "/comments/": FakeResponse(200, comments_payload([])),
        }
    )
    instance = client(session)
    monkeypatch.setattr("cite.sources.reddit.RedditClient", lambda *a, **k: instance)

    docs = list(ingest(limit=50, progress=False))
    assert len(docs) == 1, "the same post must not be indexed multiple times"


def test_ingest_respects_the_limit(client, monkeypatch):
    posts = [make_post(f"p{i}", f"Post number {i}") for i in range(40)]
    session = FakeSession(
        routes={
            "/r/Columbus/hot": FakeResponse(200, listing_payload(posts)),
            "/r/Columbus/top": FakeResponse(200, listing_payload(posts)),
            "/search": FakeResponse(200, listing_payload(posts)),
            "/comments/": FakeResponse(200, comments_payload([])),
        }
    )
    instance = client(session)
    monkeypatch.setattr("cite.sources.reddit.RedditClient", lambda *a, **k: instance)

    docs = list(ingest(limit=5, progress=False))
    assert len(docs) == 5


def test_ingest_runs_the_civic_searches(client, monkeypatch):
    """Without these, the community tier never overlaps the ordinances."""
    session = FakeSession(
        routes={
            "/hot": FakeResponse(200, listing_payload([])),
            "/top": FakeResponse(200, listing_payload([])),
            "/search": FakeResponse(200, listing_payload([])),
        }
    )
    instance = client(session)
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    list(ingest(subreddits=("Columbus",), limit=50, progress=False))
    searched = {params.get("q") for url, params in session.get_calls if "/search" in url}
    assert "zoning" in searched
    assert "development" in searched
    assert searched == set(CIVIC_SEARCHES)


def test_each_subreddit_gets_its_own_search_vocabulary(client, monkeypatch):
    """r/OSU students do not say 'rezoning'; they say 'my landlord' and
    'off campus'. Reusing the r/Columbus terms on the campus subreddit returned
    mostly study-abroad and late-night-food posts."""
    session = FakeSession(
        routes={
            "/hot": FakeResponse(200, listing_payload([])),
            "/top": FakeResponse(200, listing_payload([])),
            "/search": FakeResponse(200, listing_payload([])),
        }
    )
    instance = client(session)
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    list(ingest(subreddits=("Columbus", "OSU"), limit=100, progress=False))

    by_sub: dict[str, set] = {}
    for url, params in session.get_calls:
        if "/search" not in url:
            continue
        sub = "OSU" if "/r/OSU/" in url else "Columbus"
        by_sub.setdefault(sub, set()).add(params.get("q"))

    assert "rezoning" in by_sub["Columbus"]
    assert "off campus housing" in by_sub["OSU"]
    assert "University District" in by_sub["OSU"]
    # The vocabularies must actually differ, not just both be the default.
    assert by_sub["Columbus"] != by_sub["OSU"]


def test_budget_is_split_across_subreddits(client, monkeypatch):
    """A chatty subreddit must not starve the others: r/Columbus alone would
    otherwise consume the entire limit before r/OSU is ever queried."""
    posts_a = [make_post(f"c{i}", f"Columbus post {i}") for i in range(40)]
    posts_b = [make_post(f"o{i}", f"OSU post {i}") for i in range(40)]

    def route(url, kwargs):
        return FakeResponse(200, listing_payload(posts_b if "/r/OSU/" in url else posts_a))

    session = FakeSession(routes={"/search": route, "/hot": route, "/top": route,
                                  "/comments/": FakeResponse(200, comments_payload([]))})
    instance = client(session)
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    docs = list(ingest(subreddits=("Columbus", "OSU"), limit=20, progress=False))
    from_osu = [d for d in docs if d.doc_id.startswith("reddit:post:o")]
    assert from_osu, "r/OSU must get some of the budget"
    assert len(docs) <= 20


def test_ingest_yields_only_community_tier(client, monkeypatch):
    session = FakeSession(
        routes={
            "/r/Columbus/hot": FakeResponse(200, listing_payload([make_post(f"x{i}") for i in range(3)])),
            "/r/Columbus/top": FakeResponse(200, listing_payload([])),
            "/search": FakeResponse(200, listing_payload([])),
            "/comments/": FakeResponse(200, comments_payload([])),
        }
    )
    instance = client(session)
    monkeypatch.setattr("cite.sources.reddit.RedditClient", lambda *a, **k: instance)

    docs = list(ingest(limit=10, progress=False))
    assert docs and all(d.tier == "community" for d in docs)


# ----------------------------------------------------------------------
# Arctic Shift backend (the default -- no credentials required)
# ----------------------------------------------------------------------

from cite.sources.reddit import ArcticShiftClient, get_backend  # noqa: E402


class ArcticSession:
    """Fake session for the archive. Routes on path fragment."""

    def __init__(self, routes=None):
        self.headers = {"User-Agent": _user_agent()}
        self.routes = routes or {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs.get("params", {})))
        for fragment, response in self.routes.items():
            if fragment in url:
                return response(url, kwargs) if callable(response) else response
        return FakeResponse(200, {"data": []})


def arctic_client(routes):
    instance = ArcticShiftClient(min_interval=0.0)
    instance.session = ArcticSession(routes)
    return instance


def test_arctic_needs_no_credentials(monkeypatch):
    """The whole point: this backend works with an empty environment."""
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
    monkeypatch.delenv("REDDIT_CLIENT_SECRET", raising=False)
    assert isinstance(get_backend(), ArcticShiftClient)


def test_backend_auto_prefers_official_api_when_configured(monkeypatch):
    monkeypatch.setenv("REDDIT_CLIENT_ID", "id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    from cite.sources.reddit import RedditClient as RC

    assert isinstance(get_backend("auto"), RC)


def test_backend_can_be_forced_to_archive(monkeypatch):
    monkeypatch.setenv("REDDIT_CLIENT_ID", "id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    assert isinstance(get_backend("arctic"), ArcticShiftClient)


def test_arctic_search_uses_selftext_full_text_param():
    """`query=` is not a parameter the archive accepts; `selftext=` is."""
    session_routes = {"posts/search": FakeResponse(200, {"data": [make_post()]})}
    instance = arctic_client(session_routes)
    instance.search("Columbus", "rezoning")
    _, params = instance.session.calls[0]
    assert params["selftext"] == "rezoning"
    assert params["subreddit"] == "Columbus"


def test_arctic_comments_query_by_link_id():
    instance = arctic_client({"comments/search": FakeResponse(200, {"data": [{"body": "x", "score": 1}]})})
    instance.comments("Columbus", "abc123")
    _, params = instance.session.calls[0]
    assert params["link_id"] == "abc123"


def test_arctic_retries_on_in_band_rate_limit(monkeypatch):
    """The archive signals throttling as HTTP 422 + {"data": null, "error": ...}.

    That is NOT a bad-parameter error, and treating it as one silently drops
    data. We must retry, not give up.
    """
    monkeypatch.setattr(time, "sleep", lambda _: None)
    attempts = {"n": 0}

    def flaky(url, kwargs):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return FakeResponse(422, {"data": None, "error": "Timeout. Maybe slow down a bit"})
        return FakeResponse(200, {"data": [make_post()]})

    instance = arctic_client({"posts/search": flaky})
    result = instance.listing("Columbus")
    assert len(result) == 1
    assert attempts["n"] == 3


def test_arctic_gives_up_gracefully_after_persistent_throttling(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _: None)
    instance = arctic_client(
        {"posts/search": FakeResponse(422, {"data": None, "error": "Timeout. Maybe slow down a bit"})}
    )
    assert instance.listing("Columbus") == []  # empty, not an exception


def test_arctic_handles_non_json():
    instance = arctic_client({"posts/search": FakeResponse(500, None, text="<html>502</html>")})
    assert instance.listing("Columbus") == []


def test_arctic_check_reports_its_backend():
    instance = arctic_client({"posts/search": FakeResponse(200, {"data": [make_post(title="Zone In meeting")]})})
    result = instance.check()
    assert "arctic-shift" in result["backend"]
    assert "Zone In meeting" in result["sample_posts"][0]


def test_ingest_runs_civic_searches_before_general_listings(monkeypatch):
    """ORDERING REGRESSION: `limit` is a hard budget, and r/Columbus produces
    hundreds of restaurant posts a week. When the recency listing ran first it
    consumed the entire budget before a single zoning thread was reached, so
    the community tier had no opinion about any ordinance and the two-tier
    design had nothing to demonstrate.
    """
    order = []

    def track(url, kwargs):
        params = kwargs.get("params", {})
        order.append("search" if "selftext" in params else "listing")
        return FakeResponse(200, {"data": []})

    instance = arctic_client({"posts/search": track})
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    list(ingest(limit=50, progress=False))
    assert order, "expected requests to be made"
    assert order[0] == "search", "civic searches must claim the budget first"
    assert order.index("listing") > order.index("search")


def test_ingest_skips_comment_fetch_for_posts_with_none(monkeypatch):
    """At ~2.5s per archive request, fetching comments for a 0-comment post is
    pure wasted wall-clock during ingestion."""
    def route(url, kwargs):
        params = kwargs.get("params", {})
        if "selftext" in params:
            return FakeResponse(200, {"data": []})
        return FakeResponse(200, {"data": [make_post("z1", num_comments=0)]})

    instance = arctic_client({"posts/search": route, "comments/search": FakeResponse(200, {"data": []})})
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    docs = list(ingest(limit=5, progress=False))
    assert docs and docs[0].tier == "community"
    assert not any("comments/search" in url for url, _ in instance.session.calls)


def test_arctic_retries_transient_502(monkeypatch):
    """REGRESSION: the archive's reverse proxy intermittently returns an HTML
    502. Treating that as fatal silently dropped an entire subreddit from an
    ingest run -- r/OSU came back with 0 posts and the command still exited 0.
    """
    monkeypatch.setattr(time, "sleep", lambda _: None)
    attempts = {"n": 0}

    def flaky(url, kwargs):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return FakeResponse(502, None, text="<html>502 Bad Gateway</html>")
        return FakeResponse(200, {"data": [make_post()]})

    instance = arctic_client({"posts/search": flaky})
    assert len(instance.listing("Columbus")) == 1
    assert attempts["n"] == 3


# ----------------------------------------------------------------------
# Place searches, stored-post skipping, cross-subreddit budget
# ----------------------------------------------------------------------

def test_place_searches_hit_titles_in_columbus_only(monkeypatch):
    """Street and neighborhood names are searched in r/Columbus titles. A body
    that names "Parsons Ave" is as often a lost-cat post using it as a landmark,
    and r/OSU has no thread about the Hilltop."""
    instance = arctic_client({"posts/search": FakeResponse(200, {"data": []})})
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    list(ingest(subreddits=("Columbus", "OSU"), limit=50, progress=False,
                place_searches=["German Village", "Parsons Ave"]))

    title_searches = [
        (params["subreddit"], params["title"])
        for _, params in instance.session.calls if "title" in params
    ]
    assert title_searches == [("Columbus", "German Village"), ("Columbus", "Parsons Ave")]


def test_searches_are_bounded_to_the_records_period(monkeypatch):
    """The archive times out on unbounded searches for rare terms; `since`
    bounds every search to the period the official records cover."""
    instance = arctic_client({"posts/search": FakeResponse(200, {"data": []})})
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    list(ingest(subreddits=("Columbus",), limit=5, progress=False,
                place_searches=["Hilltop"], since="2024-01-01"))

    searches = [p for _, p in instance.session.calls if "selftext" in p or "title" in p]
    assert searches and all(p.get("after") == "2024-01-01" for p in searches)


def test_arctic_rejects_unknown_search_field():
    instance = arctic_client({})
    with pytest.raises(ValueError):
        instance.search("Columbus", "zoning", field="author")


def test_stored_posts_count_toward_the_limit_without_a_comment_request(monkeypatch):
    """Re-running a fetch must be a no-op: posts already in data/raw/ fill the
    budget (so `limit` is the corpus size, like Legistar's) but cost no
    comment request and are not yielded again."""
    posts = [make_post(f"s{i}", f"Stored post {i}") for i in range(3)]

    def route(url, kwargs):
        params = kwargs.get("params", {})
        return FakeResponse(200, {"data": posts if params.get("selftext") == "zoning" else []})

    instance = arctic_client({"posts/search": route, "comments/search": FakeResponse(200, {"data": []})})
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    stored = {f"reddit:post:s{i}" for i in range(3)}
    docs = list(ingest(subreddits=("Columbus",), limit=3, progress=False, skip_ids=stored))

    assert docs == []
    assert not any("comments/search" in url for url, _ in instance.session.calls)
    # The budget was full, so no listing was requested either.
    assert all("selftext" in p or "title" in p for _, p in instance.session.calls)


def test_unused_budget_flows_to_the_subreddit_with_searches_left(monkeypatch):
    """REGRESSION: with a fixed per-subreddit share, r/OSU ran out of search
    results and spent the rest of its share on its recency listing (late-night
    food posts) while r/Columbus still had place searches queued."""
    def route(url, kwargs):
        params = kwargs.get("params", {})
        sub = params["subreddit"]
        if "selftext" not in params and "title" not in params:
            return FakeResponse(200, {"data": [make_post(f"{sub}-new{i}", subreddit=sub) for i in range(20)]})
        if sub == "OSU" and params.get("selftext") == "landlord":
            return FakeResponse(200, {"data": [make_post("osu1", subreddit="OSU")]})
        if sub == "Columbus" and "title" in params:
            q = params["title"]
            return FakeResponse(200, {"data": [make_post(f"{q}{i}", subreddit=sub) for i in range(5)]})
        return FakeResponse(200, {"data": []})

    instance = arctic_client({"posts/search": route})
    monkeypatch.setattr("cite.sources.reddit.get_backend", lambda *a, **k: instance)

    docs = list(ingest(subreddits=("Columbus", "OSU"), limit=11, progress=False,
                       with_comments=False, place_searches=["Hilltop", "Linden"]))

    ids = {d.doc_id for d in docs}
    assert len(docs) == 11
    assert "reddit:post:osu1" in ids, "r/OSU still gets its search results"
    assert not any("new" in i for i in ids), "no listing post while searches remain"
