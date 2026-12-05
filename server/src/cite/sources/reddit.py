"""Reddit ingestion -- the "community voices" tier.

TWO BACKENDS, because Reddit's own API is no longer obtainable on demand.

    ArcticShiftClient  (default)  -- a public research archive of Reddit data,
                                     the successor to Pushshift. Works today,
                                     no credentials, no approval.
    RedditClient       (optional) -- Reddit's official OAuth Data API. Better
                                     freshness, but see the note below.

WHY THE ARCHIVE IS THE DEFAULT
------------------------------
Reddit overhauled API access. You can no longer create an app by filling in the
web form: every new application is manually reviewed against the Responsible
Builder Policy, and until an admin whitelists your account the app-creation page
just bounces you back to the policy. So `client_credentials` is not a two-minute
setup any more -- it is an unbounded wait, which does not fit a course with a
presentation every three weeks.

We also confirmed there is no unauthenticated way in. All of these 403:

    GET https://www.reddit.com/r/Columbus/hot.json
    GET https://old.reddit.com/r/Columbus/hot.json
    GET https://www.reddit.com/r/Columbus/.rss
    GET https://www.reddit.com/search.json?q=...

A descriptive User-Agent does not help; the block is on the missing token.

We are deliberately NOT routing around that block with proxies or third-party
front-end mirrors. Reddit gated this on purpose, and circumventing an access
control is not something a class project should be built on. Arctic Shift is a
different thing entirely: a published archive intended for research use, which
is exactly what this is.

ARCTIC SHIFT NOTES
------------------
  * Base: https://arctic-shift.photon-reddit.com/api
  * `posts/search`    -- subreddit, selftext (full-text), title, after/before, limit
  * `comments/search` -- link_id to pull a post's comment thread
  * It is rate limited and says so in-band: a request that is too fast returns
    HTTP 422 with `{"data": null, "error": "Timeout. Maybe slow down a bit"}`.
    That is NOT a bad-parameter error -- we retry with backoff. We self-throttle
    to one request every 2.5s, which is slow but polite; a full ingest of ~80
    posts with their comments takes a few minutes.
  * The same message is also what a full-text search that ran too long returns
    (see ARCTIC_MAX_RETRIES), so searches are bounded by date. The 800-thread
    fetch with ~72 searches took about two hours, almost all of it search
    retries, and still lost 14 searches to timeouts. A second `ingest()` over
    just the failed terms (`searches=`, `place_searches=`, `sorts=()`, with
    the stored ids as `skip_ids`) recovered all but one. Re-running the same
    fetch does not: stored threads fill `limit` before the lost terms are
    reached.

IF YOU DO GET OFFICIAL API ACCESS
---------------------------------
Apply at https://support.reddithelp.com/hc/en-us/requests/new -- choose
"I'm a Developer" -> "I want to register to use the Reddit API", or the
Researcher equivalent, and describe the academic use case specifically (vague
requests are auto-denied). Note that Devvit, which Reddit pushes as the
alternative, is NOT a fit: Devvit apps run inside Reddit as community features
and cannot export data to an external Elasticsearch index.

Once approved, put the credentials in .env and set REDDIT_BACKEND=oauth. Both
backends produce identical SourceDocuments, so nothing downstream changes.

    REDDIT_CLIENT_ID=...
    REDDIT_CLIENT_SECRET=...
    REDDIT_USERNAME=...            # for the User-Agent only

Verify either backend with:  python -m cite.cli reddit-check
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import requests

from ..security import sanitize_document_text
from .base import SourceDocument

log = logging.getLogger(__name__)

TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
API_BASE = "https://oauth.reddit.com"

# Reddit asks for a descriptive UA in the form platform:app-id:version (by /u/name).
# A generic browser string is a good way to get rate-limited harder.
def _user_agent() -> str:
    username = os.getenv("REDDIT_USERNAME", "cse5914").strip() or "cse5914"
    return f"python:cse5914-cite-columbus:v0.1 (by /u/{username})"


# Targeted searches that pull the civic-relevant slice of a subreddit.
# Tuned so the community tier actually has something to say about the same
# places the ordinances describe.
CIVIC_SEARCHES = [
    "zoning",
    "rezoning",
    "development",
    "apartments",
    "construction",
    "new building",
    "city council",
    "variance",
    "demolished",
    "traffic",
    "neighborhood",
    "landlord",
    # One or two per council committee the Legistar fetch covers, so each has
    # community voices to set beside it.
    "tax abatement",        # Economic Development
    "bike lane",            # Public Service & Transportation
    "pothole",
    "snow removal",
    "parks",                # Neighborhoods, Recreation, & Parks
    "homeless",             # Housing, Homelessness, & Building
    "eviction",
    # Food, but only where it meets the city: council objects to liquor permit
    # renewals and licenses mobile vendors. "Best brunch?" threads stay out.
    "liquor permit",
    "food truck",
]

# r/OSU is a different community with a different vocabulary. Students do not
# say "rezoning" -- they say "my landlord", "off campus", "noise ordinance".
# Reusing the r/Columbus term list here returned mostly study-abroad and
# late-night-food posts, so the campus subreddit gets its own vocabulary aimed
# at the University District, which is one of the most rezoning-active parts of
# the city and where a large share of residents are students.
CAMPUS_SEARCHES = [
    "University District",
    "off campus housing",
    "landlord",
    "noise ordinance",
    "code violation",
    "rent increase",
    "parking",
    "construction",
    "demolished",
    "new apartment",
    "zoning",
    "neighborhood",
]

# Which search vocabulary to use for each subreddit.
SUBREDDIT_SEARCHES: dict[str, list[str]] = {
    "Columbus": CIVIC_SEARCHES,
    "OSU": CAMPUS_SEARCHES,
}

DEFAULT_SUBREDDITS = ("Columbus", "OSU")

# Subreddits that get the street/neighborhood searches. r/OSU is about one
# neighborhood, which CAMPUS_SEARCHES already targets; "Hilltop" or "Parsons
# Ave" there finds nothing a resident of either would recognize.
PLACE_SUBREDDITS = ("Columbus",)

# Minimum characters (post title + body + kept comments) for a document to be
# worth indexing. A bare link-post title with no body and no substantive
# comments is noise: it cannot answer anything and it dilutes retrieval. In
# practice this rarely bites, because we fetch each post's top comments and
# almost every real thread clears the bar easily.
MIN_DOCUMENT_CHARS = 80


class RedditUnavailable(RuntimeError):
    """Missing or rejected credentials, carrying a fix-it message."""


class RedditClient:
    """Read-only Reddit client using application-only OAuth."""

    # The listings worth sampling from the live API.
    SORTS = ("hot", "top")

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        min_interval: float = 0.6,
    ):
        self.client_id = (client_id or os.getenv("REDDIT_CLIENT_ID") or "").strip()
        self.client_secret = (client_secret or os.getenv("REDDIT_CLIENT_SECRET") or "").strip()
        if not (self.client_id and self.client_secret):
            raise RedditUnavailable(
                "REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET are not set.\n"
                "Reddit blocks all unauthenticated reads (HTTP 403), so the community\n"
                "tier cannot be ingested without them. Setup is free and takes about\n"
                "two minutes -- see the instructions at the top of\n"
                "server/src/cite/sources/reddit.py, then run: cite reddit-check"
            )

        self.session = requests.Session()
        self.session.headers.update({"User-Agent": _user_agent()})
        self._token: str | None = None
        self._token_expires_at: float = 0.0

        # Self-throttling. OAuth clients get 100 requests/minute; we stay well
        # under it and back off further if Reddit says we are running low.
        self.min_interval = min_interval
        self._last_request_at = 0.0

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------
    def _ensure_token(self) -> str:
        """Fetch (or reuse) an application-only bearer token."""
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token

        try:
            resp = self.session.post(
                TOKEN_URL,
                auth=(self.client_id, self.client_secret),
                data={"grant_type": "client_credentials"},
                timeout=30,
            )
        except requests.RequestException as exc:
            raise RedditUnavailable(f"Could not reach Reddit to authenticate: {exc}") from exc

        if resp.status_code == 401:
            raise RedditUnavailable(
                "Reddit rejected the credentials (HTTP 401).\n"
                "  - Check the app type is 'script', not 'web app' or 'installed app'.\n"
                "  - The client id is the short string UNDER the app name, not the name.\n"
                "  - Make sure there is no trailing space or quote in .env."
            )
        if resp.status_code != 200:
            raise RedditUnavailable(
                f"Reddit token request failed (HTTP {resp.status_code}): {resp.text[:200]}"
            )

        payload = resp.json()
        token = payload.get("access_token")
        if not token:
            raise RedditUnavailable(f"Reddit returned no access_token: {payload}")

        self._token = token
        self._token_expires_at = time.time() + float(payload.get("expires_in", 3600))
        log.info("reddit: authenticated, token valid for %ss", payload.get("expires_in"))
        return token

    # ------------------------------------------------------------------
    # HTTP
    # ------------------------------------------------------------------
    def _throttle(self) -> None:
        elapsed = time.time() - self._last_request_at
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_request_at = time.time()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """Authenticated GET. Returns parsed JSON, or None on a handled failure."""
        token = self._ensure_token()
        self._throttle()

        try:
            resp = self.session.get(
                f"{API_BASE}{path}",
                headers={"Authorization": f"Bearer {token}"},
                params={**(params or {}), "raw_json": 1},
                timeout=30,
            )
        except requests.RequestException as exc:
            log.warning("reddit GET %s failed: %s", path, exc)
            return None

        # Reddit reports quota in response headers; back off before it bites.
        remaining = resp.headers.get("X-Ratelimit-Remaining")
        if remaining is not None:
            try:
                if float(remaining) < 5:
                    reset = float(resp.headers.get("X-Ratelimit-Reset", 60))
                    log.warning("reddit rate limit nearly exhausted; sleeping %.0fs", reset)
                    time.sleep(min(reset, 90))
            except ValueError:
                pass

        if resp.status_code == 429:
            log.warning("reddit rate limited (429); backing off 60s")
            time.sleep(60)
            return None
        if resp.status_code == 401:
            # Token expired early -- drop it so the next call re-authenticates.
            self._token = None
            log.warning("reddit token rejected; will re-authenticate")
            return None
        if resp.status_code != 200:
            log.warning("reddit GET %s -> HTTP %s", path, resp.status_code)
            return None

        try:
            return resp.json()
        except ValueError:
            log.warning("reddit GET %s returned non-JSON", path)
            return None

    # ------------------------------------------------------------------
    # Endpoints
    # ------------------------------------------------------------------
    def listing(self, subreddit: str, sort: str = "hot", limit: int = 50) -> list[dict[str, Any]]:
        """Posts from a subreddit listing (hot, new, top)."""
        params: dict[str, Any] = {"limit": min(limit, 100)}
        if sort == "top":
            params["t"] = "year"  # a year of top posts, not all-time classics
        data = self._get(f"/r/{subreddit}/{sort}", params)
        if not isinstance(data, dict):
            return []
        children = data.get("data", {}).get("children", [])
        return [c.get("data", {}) for c in children if isinstance(c, dict)]

    def search(
        self,
        subreddit: str,
        query: str,
        limit: int = 25,
        sort: str = "relevance",
        field: str = "selftext",
        after: str | None = None,
    ) -> list[dict[str, Any]]:
        """Search within a subreddit. This is how we find the civic-relevant slice.

        `field` and `after` are accepted for parity with the archive and
        ignored: Reddit's own search always covers title and body together,
        and is bounded to the past year below."""
        data = self._get(
            f"/r/{subreddit}/search",
            {
                "q": query,
                "restrict_sr": "true",   # stay inside r/Columbus
                "sort": sort,
                "t": "year",
                "limit": min(limit, 100),
            },
        )
        if not isinstance(data, dict):
            return []
        children = data.get("data", {}).get("children", [])
        return [c.get("data", {}) for c in children if isinstance(c, dict)]

    def comments(self, subreddit: str, post_id: str, limit: int = 25) -> list[dict[str, Any]]:
        """Top-level comments for a post. This is where the real 'vibe' lives."""
        data = self._get(
            f"/r/{subreddit}/comments/{post_id}",
            {"limit": limit, "depth": 1, "sort": "top"},
        )
        # The comments endpoint returns [post_listing, comment_listing].
        if not isinstance(data, list) or len(data) < 2:
            return []
        children = data[1].get("data", {}).get("children", [])
        return [c.get("data", {}) for c in children if c.get("kind") == "t1"]

    def check(self) -> dict[str, Any]:
        """Verify credentials end to end. Used by `cite reddit-check`."""
        self._ensure_token()
        posts = self.listing("Columbus", "hot", limit=3)
        return {
            "authenticated": True,
            "user_agent": self.session.headers["User-Agent"],
            "sample_posts": [p.get("title", "")[:70] for p in posts],
        }


# ----------------------------------------------------------------------
# Backend 2: Arctic Shift research archive (default -- no credentials)
# ----------------------------------------------------------------------

ARCTIC_BASE = "https://arctic-shift.photon-reddit.com/api"

# The archive rate limits aggressively and tells us so in-band. 2.5s between
# requests kept us under it across every probe we ran; lower values reliably
# started returning "Timeout. Maybe slow down a bit".
ARCTIC_MIN_INTERVAL = 2.5
# The same in-band message also covers a full-text search the archive could not
# finish in time -- for `selftext` and `title` searches that is the usual
# meaning, not request rate. Its docs say to narrow the date range and to retry
# because the database warms up. Both hold: in one probe, three of six
# unbounded searches exhausted four retries and all three succeeded minutes
# later. Searches carry a date bound (`after`, see `search`); the extra
# retries cover the rest rather than silently dropping a search term.
ARCTIC_MAX_RETRIES = 6


class ArcticShiftClient:
    """Read Reddit data from the Arctic Shift public research archive.

    Exposes the same three methods as RedditClient (`listing`, `search`,
    `comments`) so `ingest()` can drive either backend without branching.
    """

    # The archive has no ranked listings, only recency -- so one pass, not two.
    SORTS = ("new",)

    def __init__(self, min_interval: float = ARCTIC_MIN_INTERVAL):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": _user_agent()})
        self.min_interval = min_interval
        self._last_request_at = 0.0

    def _throttle(self) -> None:
        elapsed = time.time() - self._last_request_at
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_request_at = time.time()

    def _get(self, path: str, **params: Any) -> list[dict[str, Any]]:
        """GET with backoff on the archive's in-band rate-limit message."""
        for attempt in range(ARCTIC_MAX_RETRIES):
            self._throttle()
            try:
                resp = self.session.get(
                    f"{ARCTIC_BASE}/{path}", params=params, timeout=60
                )
            except requests.RequestException as exc:
                log.warning("arctic-shift %s failed: %s", path, exc)
                time.sleep(2**attempt)
                continue

            try:
                payload = resp.json()
            except ValueError:
                # The archive intermittently returns an HTML 502/503 from its
                # reverse proxy. This is transient, and an earlier version
                # treated it as fatal and returned [] on the first occurrence --
                # which silently dropped an entire subreddit from an ingest run
                # without failing the command. Retry instead.
                log.info(
                    "arctic-shift %s returned non-JSON (HTTP %s); retrying",
                    path,
                    resp.status_code,
                )
                time.sleep(self.min_interval * (attempt + 2))
                continue

            data = payload.get("data")
            if data is not None:
                return data if isinstance(data, list) else []

            # data is null -> almost always the rate-limit message.
            error = str(payload.get("error", ""))
            log.info("arctic-shift throttled (%s); backing off", error[:60])
            time.sleep(self.min_interval * (attempt + 2))

        log.warning("arctic-shift %s gave up after %d retries", path, ARCTIC_MAX_RETRIES)
        return []

    # -- RedditClient-compatible surface --------------------------------
    def listing(self, subreddit: str, sort: str = "hot", limit: int = 50) -> list[dict[str, Any]]:
        """Recent posts. The archive has no notion of 'hot', so we take the
        most recent posts instead -- for a civic corpus, recency is the more
        useful axis anyway."""
        return self._get(
            "posts/search", subreddit=subreddit, limit=min(limit, 100), sort="desc"
        )

    def search(
        self,
        subreddit: str,
        query: str,
        limit: int = 25,
        sort: str = "desc",
        field: str = "selftext",
        after: str | None = None,
    ) -> list[dict[str, Any]]:
        """Full-text search within a subreddit, over post bodies (`selftext`)
        or titles (`title`), optionally only posts after an ISO date.

        Titles are the field for place names: a title naming "German Village"
        is about German Village, while a body naming "Parsons Ave" is as often
        a lost-cat post that gives it as a landmark."""
        if field not in ("selftext", "title"):
            raise ValueError(f"arctic-shift cannot search {field!r}")
        params: dict[str, Any] = {field: query}
        if after:
            params["after"] = after
        return self._get(
            "posts/search",
            subreddit=subreddit,
            limit=min(limit, 100),
            sort=sort,
            **params,
        )

    def comments(self, subreddit: str, post_id: str, limit: int = 25) -> list[dict[str, Any]]:
        """A post's comment thread, by link id. `subreddit` is unused here but
        kept so the signature matches RedditClient."""
        return self._get("comments/search", link_id=post_id, limit=min(limit, 100))

    def check(self) -> dict[str, Any]:
        posts = self.listing("Columbus", limit=3)
        return {
            "backend": "arctic-shift (public research archive)",
            "authenticated": True,  # none required
            "user_agent": self.session.headers["User-Agent"],
            "sample_posts": [p.get("title", "")[:70] for p in posts],
        }


def get_backend(name: str | None = None):
    """Pick a Reddit backend.

    'auto' (default) prefers the official API when credentials are present --
    it is fresher -- and otherwise falls back to the archive, which always works.
    """
    name = (name or os.getenv("REDDIT_BACKEND") or "auto").lower().strip()

    if name in ("oauth", "official", "api"):
        return RedditClient()
    if name in ("arctic", "arctic-shift", "archive"):
        return ArcticShiftClient()

    # auto
    if os.getenv("REDDIT_CLIENT_ID") and os.getenv("REDDIT_CLIENT_SECRET"):
        try:
            return RedditClient()
        except RedditUnavailable as exc:
            log.warning("official Reddit API unavailable (%s); using archive", exc)
    return ArcticShiftClient()


# ----------------------------------------------------------------------
# Normalization
# ----------------------------------------------------------------------

def _iso(epoch: float | None) -> str | None:
    if not epoch:
        return None
    try:
        return datetime.fromtimestamp(float(epoch), tz=UTC).date().isoformat()
    except (TypeError, ValueError, OSError):
        return None


# A Reddit permalink as the API and the archive return it:
# "/r/Columbus/comments/abc123/some_title/". Anything else is not used.
_PERMALINK_RE = re.compile(r"^/r/[A-Za-z0-9_]{2,21}/comments/[A-Za-z0-9]+(?:/[^\s?#]*)?$")


def post_url(post: dict[str, Any]) -> str:
    """The citation link for a post.

    The permalink comes from a third-party archive and was appended to
    "https://www.reddit.com" unchecked, so "@evil.example/x" would have made a
    link to another host, and a missing one linked to Reddit's front page.
    Anything that is not a well-formed permalink falls back to the post's
    canonical short link, built from its id.
    """
    permalink = str(post.get("permalink") or "")
    if _PERMALINK_RE.match(permalink):
        return f"https://www.reddit.com{permalink}"
    return f"https://www.reddit.com/comments/{post.get('id', '')}/"


def post_to_document(post: dict[str, Any], comments: list[dict[str, Any]]) -> SourceDocument | None:
    """Fold a post and its top comments into ONE community document.

    We keep them together rather than indexing each comment separately: a
    comment like "yeah that place is awful" is meaningless without the post
    title it replies to, and splitting them would strand the context that makes
    the opinion interpretable.
    """
    post_id = post.get("id")
    if not post_id:
        return None

    title = sanitize_document_text(post.get("title") or "")
    body = sanitize_document_text(post.get("selftext") or "")
    subreddit = post.get("subreddit") or "Columbus"

    parts = [p for p in (title, body) if p]

    kept_comments = 0
    for comment in comments:
        text = sanitize_document_text(comment.get("body") or "")
        # Drop deleted stubs and one-word noise ("this", "lol", "^").
        if not text or text in ("[deleted]", "[removed]") or len(text) < 25:
            continue
        score = comment.get("score", 0)
        # The upvote count is a crude but real signal of how representative an
        # opinion is. We put it in the text so the LLM can weigh it too, e.g.
        # "one widely-upvoted commenter said...".
        parts.append(f"[comment, {score} upvotes] {text}")
        kept_comments += 1

    full_text = "\n\n".join(parts)
    if len(full_text) < MIN_DOCUMENT_CHARS:
        return None

    return SourceDocument(
        doc_id=f"reddit:post:{post_id}",
        tier="community",  # <- the entire reason this source exists
        source="reddit",
        title=title[:200] or f"r/{subreddit} post {post_id}",
        text=full_text,
        url=post_url(post),
        date=_iso(post.get("created_utc")),
        body_name=f"r/{subreddit}",
        status="",
        file_number="",
        extra={
            "score": post.get("score", 0),
            "num_comments": post.get("num_comments", 0),
            "flair": post.get("link_flair_text") or "",
            "comments_kept": kept_comments,
        },
    )


# ----------------------------------------------------------------------
# Ingestion
# ----------------------------------------------------------------------

def _round_robin(streams: list[Iterator[Any]]) -> Iterator[Any]:
    """One item from each stream in turn until all are exhausted."""
    active = list(streams)
    while active:
        for stream in list(active):
            try:
                yield next(stream)
            except StopIteration:
                active.remove(stream)


def ingest(
    subreddits: tuple[str, ...] = DEFAULT_SUBREDDITS,
    limit: int = 80,
    sorts: tuple[str, ...] | None = None,
    searches: list[str] | None = None,
    place_searches: list[str] | None = None,
    with_comments: bool = True,
    backend: str | None = None,
    progress: bool = True,
    skip_ids: set[str] | None = None,
    since: str | None = None,
) -> Iterator[SourceDocument]:
    """Yield community-tier documents from Reddit.

    Uses the Arctic Shift archive by default; uses the official API instead when
    credentials are configured (see `get_backend`). Raises RedditUnavailable
    only if the official backend is explicitly requested and unusable.

    `place_searches` are street and neighborhood names from the official
    records (see `entities.place_searches`), searched in post titles of the
    subreddits in PLACE_SUBREDDITS.

    `since` (ISO date) bounds the searches to the period the official records
    cover.

    `skip_ids` are doc_ids already stored. Like Legistar's, they count toward
    `limit` -- so `limit` is the size of the stored corpus, and re-running the
    same fetch is a no-op -- but cost no comment request and are not yielded.
    """
    client = get_backend(backend)
    sorts = sorts if sorts is not None else getattr(client, "SORTS", ("hot",))
    skip_ids = skip_ids or set()

    if progress:
        print(f"  [reddit] backend: {type(client).__name__}")

    seen: set[str] = set()
    emitted = 0

    def _search_stream(subreddit: str) -> Iterator[tuple[str, dict[str, Any]]]:
        # `searches=None` means "pick the right vocabulary per subreddit";
        # an explicit list overrides that everywhere.
        topics = searches if searches is not None else SUBREDDIT_SEARCHES.get(
            subreddit, CIVIC_SEARCHES
        )
        queries = [(q, "selftext") for q in topics]
        if subreddit in PLACE_SUBREDDITS:
            queries += [(q, "title") for q in place_searches or []]
        for query, field in queries:
            posts = client.search(subreddit, query, limit=25, field=field, after=since)
            if progress and posts:
                print(f"  [reddit] r/{subreddit} {field} {query!r}: {len(posts)} posts")
            for post in posts:
                yield subreddit, post

    def _listing_stream(subreddit: str) -> Iterator[tuple[str, dict[str, Any]]]:
        for sort in sorts:
            posts = client.listing(subreddit, sort=sort, limit=50)
            if progress:
                print(f"  [reddit] r/{subreddit} {sort}: {len(posts)} posts")
            for post in posts:
                yield subreddit, post

    # Pass 1: targeted searches FIRST.
    #
    # Ordering matters because `limit` is a hard budget. r/Columbus posts
    # arrive at a few hundred a week, so a recency listing alone will exhaust
    # the budget on restaurant recommendations and never reach a single zoning
    # thread -- leaving the community tier with no opinion about any ordinance
    # the user can ask about. Civic content is the scarce resource, so it gets
    # first claim on the budget.
    #
    # Pass 2: general listings fill whatever budget is left, giving the ambient
    # neighborhood vibe that makes non-zoning questions work.
    #
    # Within a pass, subreddits take turns post by post, so a chatty one cannot
    # starve the others -- and when one runs out of search results, the rest of
    # the budget goes to another subreddit's searches rather than to a listing.
    # (A fixed per-subreddit share spent r/OSU's unused search budget on its
    # recency listing while r/Columbus still had place searches queued.)
    for stream_for in (_search_stream, _listing_stream):
        if emitted >= limit:
            break
        for subreddit, post in _round_robin([stream_for(s) for s in subreddits]):
            if emitted >= limit:
                break
            post_id = post.get("id")
            if not post_id or post_id in seen:
                continue
            seen.add(post_id)

            if f"reddit:post:{post_id}" in skip_ids:
                emitted += 1
                continue

            # Only spend a request on comments when the post claims to have
            # some -- at ~2.5s per archive request that saves real time.
            comments: list[dict[str, Any]] = []
            if with_comments and (post.get("num_comments") or 0) > 0:
                comments = client.comments(subreddit, post_id)

            doc = post_to_document(post, comments)
            if doc is None:
                continue
            emitted += 1
            if progress and emitted % 10 == 0:
                print(f"  [reddit] {emitted} documents ready")
            yield doc
