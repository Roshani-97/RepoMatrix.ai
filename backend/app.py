from flask import Flask, g as request_state, jsonify, request, send_from_directory
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from github import Auth, Github, GithubException, RateLimitExceededException
from collections import OrderedDict
from dotenv import load_dotenv
from groq import Groq, GroqError, RateLimitError
from limits import RateLimitItemPerDay
from redis import ConnectionPool
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from tavily import TavilyClient
from urllib.parse import urlparse
from werkzeug.exceptions import HTTPException
import base64
import hmac
import ipaddress
import itertools
import os
import re
import textwrap
import threading
import time
import requests

PUBLIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")

load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # request bodies only hold a URL or two

# ── Where is this running? ──
running_locally = __name__ == "__main__"  # started with "python app.py"; servers import the file
vercel_env = os.getenv("VERCEL_ENV")  # set by Vercel: production, preview or development
on_vercel = bool(vercel_env)
on_render = bool(os.getenv("RENDER"))  # set by Render


def secret(name):
    """Read a secret, but only where it may be used.

    Vercel makes a preview deployment for every branch. Previews must not spend the production
    quotas, so they get no secrets even if someone adds them there by mistake.
    """
    if running_locally or on_render or vercel_env == "production":
        return os.getenv(name) or None
    return None


github_token = secret("GITHUB_TOKEN")
groq_key = secret("GROQ_API_KEY")
tavily_key = secret("TAVILY_API_KEY")
e2b_key = secret("E2B_API_KEY")

# Groq retires models regularly, so the model is configuration, not code.
groq_model = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"
# Only reasoning models accept this. Set it to an empty string for other models.
groq_reasoning_effort = os.getenv("GROQ_REASONING_EFFORT", "low")


def allow_origins(flask_app, origins):
    """Let the listed websites call the API from a browser. Everyone else is refused.

    Usually nothing needs listing, because the page and the API share one address.
    """
    allowed = [origin.strip() for origin in origins.split(",") if origin.strip()]
    if allowed:
        CORS(flask_app, resources={r"/api/*": {"origins": allowed}})


allow_origins(app, os.getenv("ALLOWED_ORIGINS") or "")

# Needed only if this server runs somewhere else and Vercel forwards requests to it, as in the
# earlier Render setup. Its own address would be public, so Vercel then proves itself with a
# secret header. When Flask runs on Vercel there is no second address, and this stays unset.
origin_secret = (os.getenv("ORIGIN_SECRET") or "").strip()
if on_render and not origin_secret:
    app.logger.error("ORIGIN_SECRET is not set, so every API request will be refused")

# A host's health check cannot send the secret, and the page itself contains nothing private.
PUBLIC_ENDPOINTS = ("health", "frontend")


@app.before_request
def require_vercel():
    """Refuse requests that did not come through Vercel. New routes are protected by default."""
    if request.endpoint in PUBLIC_ENDPOINTS:
        return
    if not origin_secret and not on_render:
        return  # local development

    # compare_digest takes the same time however much of a guess is right, so response times
    # give no hints about the secret.
    sent = request.headers.get("X-Origin-Secret", "")
    if origin_secret and hmac.compare_digest(sent.encode(), origin_secret.encode()):
        request_state.from_vercel = True
        return
    raise UserError("Please use this service through the RepoMatrix.ai website.", 403)


def visitor_address():
    """Return the address whose requests are counted together."""
    if on_vercel:
        # Vercel sets REMOTE_ADDR to the visitor. Do not read X-Forwarded-For here: Vercel's
        # Python runtime lets a visitor's X_Forwarded_For (underscores) overwrite it.
        address = request.remote_addr or ""
    elif request_state.get("from_vercel"):
        # Vercel replaces X-Forwarded-For with the visitor's address, and each proxy after it
        # adds an address to the end. So the first entry is the visitor. This is only safe
        # because the secret has proved that Vercel wrote it.
        address = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    else:
        return get_remote_address()
    try:
        return str(ipaddress.ip_address(address))
    except ValueError:
        app.logger.warning("Vercel sent no usable visitor address")
        return "unknown visitor"


# Vercel can run several copies of this server, so they count together in Redis. Counting in
# memory would give every copy its own limits.
def choose_limit_storage(urls, local):
    """Return where to count, and whether that is good enough to allow any work.

    Uses the first address that is encrypted. An unencrypted one would send the password in
    readable form, so it is only accepted for a Redis on this computer.
    """
    given = [url.strip() for url in urls if url and url.strip()]
    for url in given:
        try:
            parsed = urlparse(url)
            host, _ = parsed.hostname or "", parsed.port  # reading the port checks it
        except ValueError:
            continue  # do not log the error: it can quote part of the password
        if parsed.scheme == "redis" and host.endswith(".upstash.io"):
            # Upstash accepts only encrypted connections, so ask for one.
            return "rediss" + url[len("redis"):], True
        if (parsed.scheme == "rediss" and host) or (parsed.scheme == "redis" and host in ("localhost", "127.0.0.1")):
            return url, True
    return "memory://", local and not given


# Vercel's Upstash integration adds both names.
limit_storage, limits_ready = choose_limit_storage([secret("REDIS_URL"), secret("KV_URL")], running_locally)
if not limits_ready:
    app.logger.error("No usable Redis address in REDIS_URL or KV_URL, so the API is switched off")

REDIS_IDLE_SECONDS = 10


class FreshConnectionPool(ConnectionPool):
    """Opens a new connection to Redis after a quiet period.

    Vercel pauses servers that nobody uses, and a connection can die meanwhile without the
    server noticing. Replacing it before anything is sent is always safe. Sending a count again
    after an error is not: Redis may have counted already, and only its reply was lost.
    """

    def get_connection(self, *args, **kwargs):
        connection = super().get_connection(*args, **kwargs)
        # Real time, because a server's own timers can stand still while it is paused.
        if time.time() - getattr(connection, "released_at", time.time()) > REDIS_IDLE_SECONDS:
            try:
                connection.disconnect()
                connection.connect()
            except BaseException:
                self.release(connection)
                raise
        return connection

    def release(self, connection):
        connection.released_at = time.time()
        super().release(connection)


def redis_options(url):
    """Return the settings for counting in Redis. Each command is sent once and never repeated."""
    pool = FreshConnectionPool.from_url(
        url, socket_connect_timeout=3, socket_timeout=3, retry=Retry(NoBackoff(), 0))
    return {"key_prefix": "repomatrix", "connection_pool": pool}


# If Redis fails, requests must fail too. Falling back to memory or ignoring the error would
# quietly remove the limits, so both are switched off explicitly.
limiter = Limiter(
    visitor_address, app=app,
    storage_uri=limit_storage,
    storage_options=redis_options(limit_storage) if limit_storage != "memory://" else {},
    in_memory_fallback_enabled=False,
    swallow_errors=False,
)
visitor_limit = limiter.shared_limit("5 per minute; 20 per day", scope="paid")

# How much new work to do per day for all visitors together. The defaults fit the free plans:
# Groq allows 100 requests a day and Tavily 1,000 searches a month (an analysis uses two).
DAILY_LIMITS = {
    "analysis": int(os.getenv("DAILY_ANALYSIS_LIMIT") or 15),
    "guide": int(os.getenv("DAILY_GUIDE_LIMIT") or 30),
    "run": int(os.getenv("DAILY_RUN_LIMIT") or 15),
}
ANALYSES_PER_VISITOR = 5  # new ones per day, so that one visitor cannot use up the shared total
VISITOR_LIMIT_MESSAGE = (f"You have used your {ANALYSES_PER_VISITOR} new analyses for today. "
                         "Recently viewed results still work, or try again tomorrow.")
DAILY_LIMIT_MESSAGE = ("This demo has reached its daily limit for new requests. "
                       "Recently viewed results still work, or try again tomorrow.")


def use_daily_allowance(kind):
    """Count one piece of new work. Returns False if today's allowance is used up.

    Redis adds and answers in one step, so servers asking at the same moment cannot both get
    the last piece. If Redis cannot answer, this raises an error and the work does not start.
    """
    limit = DAILY_LIMITS[kind]
    return limit > 0 and limiter.limiter.hit(RateLimitItemPerDay(limit), "daily", kind)


def use_analysis_allowance():
    """Count a new analysis for this visitor and for everyone, or refuse it."""
    total = DAILY_LIMITS["analysis"]
    # Look first, so that a visitor is not charged when nothing is left for anyone. This is only
    # a courtesy: the two counts below are what enforces the limits.
    if total <= 0 or not limiter.limiter.test(RateLimitItemPerDay(total), "daily", "analysis"):
        raise UserError(DAILY_LIMIT_MESSAGE, 429)
    # The visitor comes first, so that someone over their own limit cannot use up the total.
    if not limiter.limiter.hit(RateLimitItemPerDay(ANALYSES_PER_VISITOR), "visitor-analysis", visitor_address()):
        raise UserError(VISITOR_LIMIT_MESSAGE, 429)
    if not use_daily_allowance("analysis"):
        raise UserError(DAILY_LIMIT_MESSAGE, 429)


class RecentResults:
    """Remembers results so that repeat requests cost nothing.

    A commit never changes, but it can stop being public. Before showing a saved result, check
    that its commit can still be read (see is_still_public). Each server remembers its own
    results and loses them when it stops, which only costs some of the daily allowance.
    """

    def __init__(self, size, seconds):
        self.size = size
        self.seconds = seconds
        self.items = OrderedDict()  # least recently used first
        self.lock = threading.Lock()  # the server handles several requests at once

    def get(self, key):
        with self.lock:
            saved_at, value = self.items.get(key, (0, None))
            if value is None or time.monotonic() - saved_at > self.seconds:
                self.items.pop(key, None)
                return None
            self.items.move_to_end(key)
            return value

    def put(self, key, value):
        with self.lock:
            self.items[key] = (time.monotonic(), value)
            self.items.move_to_end(key)
            if len(self.items) > self.size:
                self.items.popitem(last=False)

    def clear(self):
        with self.lock:
            self.items.clear()


recent = RecentResults(size=50, seconds=24 * 60 * 60)

# Seconds to wait for each external service, so a slow one cannot hold a request forever.
HTTP_TIMEOUT = 15
AI_TIMEOUT = 30
AI_RETRIES = 1  # each retry counts towards the Groq quota

# Anyone can submit a huge commit, so limit how much of one is loaded and sent to the AI.
# Groq's free plan allows 8,000 tokens a minute, and one token is roughly 3 or 4 characters.
MAX_FILES = 30
MAX_PATCH_CHARS = 20_000
MAX_MESSAGE_CHARS = 2_000
MAX_AI_DIFF_CHARS = 6_000

# retry=None: by default PyGithub sleeps until a rate limit resets, which can take an hour.
g = Github(auth=Auth.Token(github_token) if github_token else None, timeout=HTTP_TIMEOUT, retry=None)
# Without a key these stay None, so the rest of the app still works.
groq_client = Groq(api_key=groq_key, timeout=AI_TIMEOUT, max_retries=AI_RETRIES) if groq_key else None
tavily_client = TavilyClient(api_key=tavily_key) if tavily_key else None

LIMITS_UNAVAILABLE = "This service is switched off at the moment. Please try again later."
NOT_FOUND = "Not found. Check the URL, and note that private repositories are not supported."


class UserError(Exception):
    """A problem whose message is safe and useful to show to the visitor."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def error_response(message, status):
    return jsonify({"success": False, "error": message}), status


@app.errorhandler(UserError)
def handle_user_error(error):
    return error_response(str(error), error.status)


@app.before_request
def require_limits():
    """Refuse API requests if they could not be counted. Runs after require_vercel."""
    if not limits_ready and request.endpoint not in PUBLIC_ENDPOINTS:
        raise UserError(LIMITS_UNAVAILABLE, 503)


@app.errorhandler(HTTPException)
def handle_http_error(error):
    if error.code == 429:
        return error_response("Too many requests. Please wait a while and try again.", 429)
    return error_response(error.description, error.code)


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    """Log the real error for us; show the visitor something that reveals no internals."""
    app.logger.error("Request to %s failed", request.path, exc_info=error)

    if isinstance(error, RedisError):
        return error_response(LIMITS_UNAVAILABLE, 503)
    if isinstance(error, RateLimitExceededException):
        return error_response("GitHub's request limit has been reached. Please try again later.", 503)
    if isinstance(error, GithubException):
        # GitHub answers 422 when a commit SHA does not exist.
        if error.status in (404, 422):
            return error_response(NOT_FOUND, 404)
        return error_response("GitHub is not responding properly. Please try again later.", 502)
    if isinstance(error, RateLimitError):
        return error_response("The AI service is busy right now. Please try again in a few minutes.", 503)
    if isinstance(error, GroqError):
        return error_response("The AI service is not available right now. Please try again later.", 502)
    if isinstance(error, requests.RequestException):
        return error_response("An external service did not respond. Please try again later.", 502)
    return error_response("Something went wrong on our side. Please try again.", 500)


def read_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise UserError("The request must contain a JSON object.")
    return data


def read_text(values, name, label, max_length=500):
    """Read a required text value from a JSON body or query string."""
    value = values.get(name)
    if not isinstance(value, str) or not value.strip():
        raise UserError(f"Please provide {label}.")
    if len(value) > max_length:
        raise UserError(f"That is too long for {label}.")
    return value.strip()


def split_repo_url(url):
    """Return the host and path parts of a GitHub or GitLab URL."""
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
        host = (parsed.hostname or "").removeprefix("www.")
    except ValueError:
        host = ""
    if host not in ("github.com", "gitlab.com") or parsed.scheme not in ("http", "https"):
        raise UserError("URL not recognized. Please use a GitHub or GitLab URL.")
    return host, [part for part in parsed.path.split("/") if part]


def check_sha(sha):
    if not re.fullmatch(r"[0-9a-fA-F]{4,64}", sha):
        raise UserError("That URL does not contain a valid commit SHA.")
    return sha


def get_public_repo(owner, name):
    """Load a GitHub repo, refusing private ones that only our token can see."""
    repo = g.get_repo(f"{owner}/{name}")
    if repo.private:
        raise UserError(NOT_FOUND, 404)
    return repo


# ── YouTube video links per concept ──
CONCEPT_VIDEOS = {
    "branching": {
        "title": "Git Branches Tutorial",
        "url": "https://www.youtube.com/watch?v=e2IbNHi4uCI",
        "channel": "Fireship",
        "duration": "5 min"
    },
    "commits": {
        "title": "Git Commits Explained",
        "url": "https://www.youtube.com/watch?v=Uszj_k0DGsg",
        "channel": "freeCodeCamp",
        "duration": "8 min"
    },
    "merging": {
        "title": "Git Merge vs Rebase",
        "url": "https://www.youtube.com/watch?v=CRlGDDprdOQ",
        "channel": "Fireship",
        "duration": "5 min"
    },
    "debugging": {
        "title": "Git Bisect — Find Bugs Fast",
        "url": "https://www.youtube.com/watch?v=D7JJnLFOn4A",
        "channel": "The Coding Train",
        "duration": "10 min"
    },
    "refactoring": {
        "title": "Code Refactoring Explained",
        "url": "https://www.youtube.com/watch?v=vhYK3pDUijk",
        "channel": "Fireship",
        "duration": "6 min"
    },
    "tagging": {
        "title": "Git Tags and Releases",
        "url": "https://www.youtube.com/watch?v=govmXpDGLpo",
        "channel": "Codevolution",
        "duration": "7 min"
    }
}


def clean_markdown(text):
    if not text:
        return text
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'\*(.*?)\*', r'\1', text)
    text = re.sub(r'={3,}', '', text)
    text = re.sub(r'-{4,}', '', text)
    text = re.sub(r'`{3}[a-z]*\n?(.*?)`{3}', r'\1', text, flags=re.DOTALL)
    text = re.sub(r'`(.*?)`', r'\1', text)
    text = re.sub(r'#{1,6}\s+', '', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def result_key(kind, url):
    """Name a result so that different ways of writing one URL share it."""
    host, parts = split_repo_url(url)
    return kind, "/".join([host, *parts]).lower()


def load_commit(url):
    host, _ = split_repo_url(url)
    commit = parse_github_commit(url) if host == "github.com" else parse_gitlab_commit(url)
    return limit_commit(commit)


def limit_commit(commit):
    """Shorten a very large commit, and record that it was shortened."""
    files = commit["files_changed"]
    commit["shortened"] = len(files) > MAX_FILES or len(commit["message"]) > MAX_MESSAGE_CHARS
    commit["files_changed"] = files[:MAX_FILES]
    commit["message"] = commit["message"][:MAX_MESSAGE_CHARS]
    commit["author"] = commit["author"][:100]

    for f in commit["files_changed"]:
        f["patch_shortened"] = len(f["patch"]) > MAX_PATCH_CHARS
        f["patch"] = f["patch"][:MAX_PATCH_CHARS]
        commit["shortened"] = commit["shortened"] or f["patch_shortened"]
    return commit


def parse_github_commit(url):
    _, parts = split_repo_url(url)
    if len(parts) < 4 or parts[2] != "commit":
        raise UserError("That is not a commit URL. It should look like github.com/owner/repo/commit/sha.")
    owner, repo_name = parts[0], parts[1]
    sha = check_sha(parts[3])

    # Ask for one file more than we keep, which shows whether there were more.
    repo = get_public_repo(owner, repo_name)
    commit = repo.get_commit(sha, commit_files_per_page=MAX_FILES + 1)

    files_changed = []
    for file in itertools.islice(commit.files, MAX_FILES + 1):
        files_changed.append({
            "filename": file.filename,
            "status": file.status,
            "additions": file.additions,
            "deletions": file.deletions,
            "patch": file.patch if file.patch else "Binary file or too large to display"
        })

    return {
        "source": "GitHub",
        "sha": commit.sha[:10],
        "full_sha": commit.sha,
        "message": commit.commit.message,
        "author": commit.commit.author.name,
        "date": commit.commit.author.date.strftime("%B %d, %Y"),
        "files_changed": files_changed,
        "total_additions": commit.stats.additions,
        "total_deletions": commit.stats.deletions,
        "repo": f"{owner}/{repo_name}",
        "repo_id": repo.id,
        "url": url
    }


def locate_gitlab_commit(url):
    """Return the project path and SHA in a GitLab commit URL."""
    _, parts = split_repo_url(url)
    if len(parts) < 4:
        raise UserError("That is not a commit URL. It should look like gitlab.com/owner/repo/-/commit/sha.")
    project_path = f"{parts[0]}/{parts[1]}"

    sha = None
    for i, part in enumerate(parts):
        if part == "commit" and i + 1 < len(parts):
            sha = parts[i + 1]
            break

    if not sha:
        raise UserError("Could not find a commit SHA in that GitLab URL.")
    check_sha(sha)

    return project_path, sha


def gitlab_commit_api(project_path, sha):
    encoded_path = project_path.replace("/", "%2F")
    return f"https://gitlab.com/api/v4/projects/{encoded_path}/repository/commits/{sha}"


def fetch_public_gitlab_commit(commit_url):
    # No token on purpose: GitLab then only returns public code, never the owner's private projects.
    commit_resp = requests.get(commit_url, timeout=HTTP_TIMEOUT)
    if commit_resp.status_code in (401, 403, 404):
        raise UserError(NOT_FOUND, 404)
    commit_resp.raise_for_status()
    return commit_resp.json()


def is_still_public(commit):
    """Check that a saved commit is still public, in the same repository.

    Returns False if the name now belongs to another repository. Raises an error if the commit
    cannot be read or the check cannot be completed, so nothing saved is shown.
    """
    if commit["source"] == "GitHub":
        repo = get_public_repo(*commit["repo"].split("/"))
        # The id is permanent, while a deleted repository's name can be used again.
        return repo.id == commit["repo_id"] and repo.get_git_commit(commit["full_sha"]).sha == commit["full_sha"]

    current = fetch_public_gitlab_commit(gitlab_commit_api(commit["repo"], commit["full_sha"]))
    return (current["project_id"], current["id"]) == (commit["repo_id"], commit["full_sha"])


def parse_gitlab_commit(url):
    project_path, sha = locate_gitlab_commit(url)
    commit_url = gitlab_commit_api(project_path, sha)
    commit_data = fetch_public_gitlab_commit(commit_url)

    diff_resp = requests.get(f"{commit_url}/diff", timeout=HTTP_TIMEOUT)
    diff_resp.raise_for_status()
    diff_data = diff_resp.json()

    files_changed = []
    total_additions = 0
    total_deletions = 0

    for diff in diff_data:
        additions = diff.get("diff", "").count("\n+")
        deletions = diff.get("diff", "").count("\n-")
        total_additions += additions
        total_deletions += deletions

        status = "modified"
        if diff.get("new_file"): status = "added"
        elif diff.get("deleted_file"): status = "removed"
        elif diff.get("renamed_file"): status = "renamed"

        files_changed.append({
            "filename": diff.get("new_path", diff.get("old_path", "unknown")),
            "status": status,
            "additions": additions,
            "deletions": deletions,
            "patch": diff.get("diff", "No diff available")
        })

    return {
        "source": "GitLab",
        "sha": sha[:10],
        "full_sha": commit_data["id"],
        "message": commit_data.get("message", "No message"),
        "author": commit_data.get("author_name", "Unknown"),
        "date": commit_data.get("authored_date", "")[:10],
        "files_changed": files_changed,
        "total_additions": total_additions,
        "total_deletions": total_deletions,
        "repo": project_path,
        "repo_id": commit_data["project_id"],
        "url": url
    }


def search_web(query, **options):
    """Return Tavily results, or None if the search could not run. Each call costs one credit."""
    if not tavily_client:
        return None
    try:
        response = tavily_client.search(query=query, max_results=5, search_depth="basic",
                                        timeout=HTTP_TIMEOUT, **options)
        return [r for r in response.get("results", []) if r.get("url")]
    except Exception:
        app.logger.warning("Tavily search failed", exc_info=True)
        return None


def search_web_evidence(commit):
    """Return related pages: [] if there are none, None if the search could not run."""
    commit_msg = commit["message"].split("\n")[0][:80]
    results = search_web(f"{commit['repo']} {commit_msg}")
    if results is None:
        return None

    evidence = []
    for r in results[:4]:
        url = r["url"]
        source_type = "web"
        if "stackoverflow.com" in url: source_type = "stackoverflow"
        elif "github.com" in url: source_type = "github"
        elif "docs." in url or "documentation" in url.lower(): source_type = "docs"
        evidence.append({
            "title": (r.get("title") or "")[:80],
            "url": url,
            "snippet": (r.get("content") or "")[:150],
            "source_type": source_type
        })
    return evidence


def find_similar_patterns(commit):
    """Return similar code on GitHub: [] if there is none, None if the search could not run."""
    files = commit["files_changed"]
    file_name = files[0]["filename"].split("/")[-1][:100] if files else ""
    first_word = (commit["message"].split() or [""])[0][:40]
    results = search_web(f"{file_name} {first_word} similar implementation", include_domains=["github.com"])
    if results is None:
        return None

    return [{
        "title": (r.get("title") or "")[:80],
        "url": r["url"],
        "snippet": (r.get("content") or "")[:150],
        "repo": extract_repo_from_url(r["url"])
    } for r in results[:4]]


def extract_repo_from_url(url):
    parts = url.replace("https://github.com/", "").replace("http://github.com/", "").split("/")
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return "unknown"


def extract_added_python(commit):
    """Return the lines a commit added to its first two Python files."""
    snippets = []
    for f in commit["files_changed"]:
        if not f["filename"].lower().endswith(".py"):
            continue
        added = [line[1:] for line in (f.get("patch") or "").split("\n") if line.startswith("+")]
        code = textwrap.dedent("\n".join(added))
        if code.strip():
            snippets.append({"file": f["filename"], "code": code, "shortened": f.get("patch_shortened", False)})
    return snippets[:2]


# Runs one file as its own process. The output is saved inside the sandbox and only its first
# 2,000 bytes are sent back, so code that prints endlessly cannot fill this server's memory.
# Base64 keeps the three printed lines apart whatever the code writes.
RUN_SCRIPT = """cd {folder}
timeout -k 1 10 python -u main.py > out.txt 2> err.txt < /dev/null
echo $?
head -c 2000 out.txt | base64 -w0; echo
tail -c 2000 err.txt | base64 -w0; echo"""


def run_snippet(sandbox, snippet, folder):
    code = snippet["code"]
    result = {"file": snippet["file"], "code": code[:200]}

    if snippet["shortened"]:
        return {**result, "success": None, "skipped": True,
                "output": "Skipped: This file is too large to load completely."}

    image_patterns = ["matplotlib", "plt.", "plot(", "sns.", " PIL ", "Image.open", "cv2."]
    if any(pattern in code for pattern in image_patterns):
        return {**result, "success": None, "skipped": True,
                "output": "Skipped: This code generates visual output which cannot be displayed as text."}

    try:
        sandbox.files.write(f"{folder}/main.py", code)
        printed = sandbox.commands.run(RUN_SCRIPT.format(folder=folder), timeout=15).stdout
        exit_code, out, err = printed.split("\n")[:3]
        exit_code = int(exit_code)
        out, err = (base64.b64decode(text).decode("utf-8", "replace").strip() for text in (out, err))
    except Exception:
        app.logger.error("Sandbox could not run a file", exc_info=True)
        return {**result, "success": False, "sandbox_error": True,
                "output": "The sandbox could not finish running this file."}

    if exit_code in (124, 137):  # how the timeout command reports that it stopped something
        return {**result, "success": False, "output": "Stopped: it ran for longer than 10 seconds."}
    if exit_code != 0:
        last_line = err.split("\n")[-1]
        return {**result, "success": False, "output": last_line[:500] or f"Stopped with exit code {exit_code}"}
    return {**result, "success": True, "output": out[:500] or "Ran without errors (no output)"}


def execute_code_proof(commit):
    if not e2b_key:
        return {"error": "Running code is not set up on this server.", "available": False}
    snippets = extract_added_python(commit)
    if not snippets:
        return {"error": "This commit adds no Python code to run.", "available": False}
    if not use_daily_allowance("run"):
        return {"error": DAILY_LIMIT_MESSAGE, "available": False}
    try:
        from e2b_code_interpreter import Sandbox
        # This is untrusted code, so it gets no internet access and a short lifetime.
        with Sandbox.create(api_key=e2b_key, timeout=45, allow_internet_access=False) as sandbox:
            return {"available": True, "results": [
                run_snippet(sandbox, snippet, f"/home/user/file{n}") for n, snippet in enumerate(snippets)
            ]}
    except Exception:
        app.logger.error("Sandbox run failed", exc_info=True)
        return {"error": "The sandbox could not finish running this code.", "available": False}


def ask_groq(prompt, temperature):
    """Send one prompt to Groq and return the answer text."""
    if not groq_client:
        raise UserError("The AI service is not configured on this server.", 503)

    options = {}
    if groq_reasoning_effort:
        options["reasoning_effort"] = groq_reasoning_effort

    response = groq_client.chat.completions.create(
        model=groq_model,
        messages=[{"role": "user", "content": prompt}],
        # Hidden reasoning counts towards this limit, so leave room for the answer.
        max_tokens=2000,
        temperature=temperature,
        **options
    )
    choice = response.choices[0]
    if not choice.message.content:
        raise ValueError(f"Groq returned no answer (finish_reason={choice.finish_reason})")
    return choice.message.content


def parse_explanation(response_text):
    """Turn the labelled text answer into a dictionary."""
    result = {"problem": "", "thinking": "", "bug_before": "", "still_relevant": "", "lesson": ""}
    current_key = None

    for line in response_text.strip().split("\n"):
        line = clean_markdown(line.strip())
        if line.upper().startswith("PROBLEM:"):
            current_key = "problem"
            result["problem"] = line.split(":", 1)[-1].strip()
        elif line.upper().startswith("THINKING:"):
            current_key = "thinking"
            result["thinking"] = line.split(":", 1)[-1].strip()
        elif line.upper().startswith("BUG_BEFORE:"):
            current_key = "bug_before"
            result["bug_before"] = line.split(":", 1)[-1].strip()
        elif line.upper().startswith("STILL_RELEVANT:"):
            current_key = "still_relevant"
            result["still_relevant"] = line.split(":", 1)[-1].strip()
        elif line.upper().startswith("LESSON:"):
            current_key = "lesson"
            result["lesson"] = line.split(":", 1)[-1].strip()
        elif line and current_key:
            result[current_key] += " " + line

    return {key: value.strip() for key, value in result.items()}


def summarize_changes(commit):
    """Return the part of the diff to show the AI, and whether anything was left out."""
    files = commit["files_changed"]
    partial = commit["shortened"] or len(files) > 3
    summary = ""
    for f in files[:3]:
        summary += f"\nFile: {f['filename'][:200]} ({f['status']})\n"
        if f["patch"] and f["patch"] != "Binary file or too large to display":
            lines = f["patch"].split("\n")
            partial = partial or len(lines) > 30 or any(len(line) > 300 for line in lines[:30])
            summary += "\n".join(line[:300] for line in lines[:30]) + "\n"
    return summary[:MAX_AI_DIFF_CHARS], partial or len(summary) > MAX_AI_DIFF_CHARS


def explain_with_groq(commit, web_evidence):
    files_summary, partial = summarize_changes(commit)
    if partial:
        files_summary = "(Only part of this commit is shown.)\n" + files_summary

    evidence_context = ""
    if web_evidence:
        evidence_context = "\n\nRELATED WEB CONTEXT FOUND:\n"
        for e in web_evidence[:3]:
            evidence_context += f"- {e['title']}: {e['snippet']}\n"

    prompt = f"""You are an expert code archaeologist. Analyze this Git commit and explain WHY it was written.
Use plain English only. No markdown, no asterisks, no dashes, no backticks.

COMMIT DETAILS:
- Message: {commit['message']}
- Author: {commit['author']}
- Date: {commit['date']}
- Repository: {commit.get('repo', 'unknown')}
- Files changed: {len(commit['files_changed'])}
- Total additions: {commit['total_additions']}
- Total deletions: {commit['total_deletions']}

CODE CHANGES:
{files_summary}
{evidence_context}

Respond in this EXACT format:

PROBLEM: (1-2 sentences: what problem was this commit solving?)

THINKING: (2-3 sentences: what was the developer thinking and why this approach?)

BUG_BEFORE: (start with yes or no + 1 sentence: was there a bug before this change?)

STILL_RELEVANT: (start with yes or no + 1 sentence: is this approach still valid today?)

LESSON: (1 sentence: what can a beginner developer learn from this commit?)"""

    answer = ask_groq(prompt, temperature=0.3)
    result = parse_explanation(answer)
    if not any(result.values()):
        app.logger.error("Could not read the AI answer: %.500r", answer)
        raise UserError("The AI gave an answer we could not read. Please try again.", 502)
    result["model"] = f"{groq_model} via Groq"
    result["partial"] = partial
    return result


def get_git_guide_explanation(repo_full_name, concept, real_examples):
    examples_text = ""
    if real_examples:
        examples_text = "\n\nReal examples from this repo:\n"
        for ex in real_examples[:3]:
            examples_text += f"- {ex['sha']}: {ex['message']} by {ex['author']}\n"

    prompt = f"""You are a friendly Git teacher explaining to a complete beginner who has never used Git before.
Explain the concept of {concept} in Git.
Repository context: {repo_full_name}
{examples_text}

Write in plain conversational English. No markdown. No asterisks. No bold. No backticks. No dashes as separators.
Short sentences. Simple words. Like talking to a friend.

Your response must have exactly these 4 labeled sections:

WHAT IT IS:
Write 2 to 3 sentences explaining what {concept} is. Use a simple everyday analogy.

WHY IT MATTERS:
Write 2 sentences explaining the real problem that {concept} solves for developers.

HOW TO USE IT:
Write 3 to 4 sentences with actual steps to use {concept}. Write commands in plain text without backticks.

PRO TIP:
Write exactly 1 sentence with the most important thing a beginner must know about {concept}."""

    raw = clean_markdown(ask_groq(prompt, temperature=0.4))
    sections = {"what_it_is": "", "why_it_matters": "", "how_to_use_it": "", "pro_tip": ""}
    current = None

    for line in raw.split("\n"):
        line = line.strip()
        upper = line.upper()
        if "WHAT IT IS" in upper:
            current = "what_it_is"
            val = line.split(":", 1)[-1].strip() if ":" in line else ""
            if val: sections["what_it_is"] = val
        elif "WHY IT MATTERS" in upper:
            current = "why_it_matters"
            val = line.split(":", 1)[-1].strip() if ":" in line else ""
            if val: sections["why_it_matters"] = val
        elif "HOW TO USE IT" in upper:
            current = "how_to_use_it"
            val = line.split(":", 1)[-1].strip() if ":" in line else ""
            if val: sections["how_to_use_it"] = val
        elif "PRO TIP" in upper:
            current = "pro_tip"
            val = line.split(":", 1)[-1].strip() if ":" in line else ""
            if val: sections["pro_tip"] = val
        elif line and current:
            sections[current] += " " + line

    for k in sections:
        sections[k] = sections[k].strip()

    if not any(sections.values()):
        sections["what_it_is"] = raw[:400]

    return sections


# ── Page (local development; Vercel serves public/ itself) ──

@app.route("/", methods=["GET"])
def frontend():
    return send_from_directory(PUBLIC_DIR, "index.html")


# ── API Routes ──

@app.route("/api/commit", methods=["POST"])
@visitor_limit
def get_commit():
    data = read_json()
    url = read_text(data, "url", "a commit URL")
    response_data = {"success": True, **analyze_commit(url)}

    if data.get("include_execution") is True:
        response_data["execution"] = run_commit_code(response_data["commit"])

    return jsonify(response_data)


def saved_analysis(url):
    """Return the saved analysis of a commit, if there is one and its commit is still public."""
    analysis = recent.get(result_key("analysis", url))
    if analysis and is_still_public(analysis["commit"]):
        return analysis
    return None


def analyze_commit(url):
    analysis = saved_analysis(url)
    if analysis:
        return analysis

    commit = load_commit(url)
    use_analysis_allowance()

    web_evidence = search_web_evidence(commit)
    analysis = {
        "commit": commit,
        "explanation": explain_with_groq(commit, web_evidence),
        "web_evidence": web_evidence,
        "similar_patterns": find_similar_patterns(commit)
    }
    # If a search failed, let the next request try it again.
    searched = web_evidence is not None and analysis["similar_patterns"] is not None
    if searched or not tavily_client:
        recent.put(result_key("analysis", url), analysis)
    return analysis


def run_commit_code(commit):
    """Run a commit's code, or return the saved result.

    The commit must have been loaded or checked during this request. The saved result belongs to
    that exact commit and repository, so it needs no check of its own.
    """
    key = ("run", commit["source"], commit["repo_id"], commit["full_sha"])
    execution = recent.get(key)
    if not execution:
        execution = execute_code_proof(commit)
        # If the sandbox itself failed, let the next request try again.
        if execution["available"] and not any(r.get("sandbox_error") for r in execution["results"]):
            recent.put(key, execution)
    return execution


@app.route("/api/execute", methods=["POST"])
@visitor_limit
def execute_code():
    url = read_text(read_json(), "url", "a commit URL")
    analysis = saved_analysis(url)
    commit = analysis["commit"] if analysis else load_commit(url)
    return jsonify({"success": True, "execution": run_commit_code(commit)})


# Words that suggest a commit is a real example of each concept.
CONCEPT_KEYWORDS = {
    "branching": ["branch", "merge", "checkout"],
    "commits": ["fix", "feat", "refactor", "add", "update"],
    "debugging": ["fix", "bug", "error", "issue", "resolve"],
    "refactoring": ["refactor", "cleanup", "restructure", "reorganize", "improve"],
    "merging": ["merge", "rebase", "integrate"],
    "tagging": ["tag", "release", "version"]
}


@app.route("/api/git-guide", methods=["POST"])
@visitor_limit
def git_guide():
    data = read_json()
    host, parts = split_repo_url(read_text(data, "repo_url", "a repository URL"))
    concept = read_text(data, "concept", "a concept")

    if host != "github.com":
        raise UserError("Git Guide currently supports GitHub only.")
    if len(parts) < 2:
        raise UserError("That is not a repository URL. It should look like github.com/owner/repo.")
    # The concept goes into the AI prompt, so only accept the ones we offer.
    if concept not in CONCEPT_KEYWORDS:
        raise UserError("Please choose one of the listed concepts.")

    repo = get_public_repo(parts[0], parts[1])
    search_terms = CONCEPT_KEYWORDS[concept]
    real_examples = []
    count = 0

    for commit in repo.get_commits():
        if count > 50: break
        msg = commit.commit.message.lower()
        if any(term in msg for term in search_terms):
            real_examples.append({
                "sha": commit.sha[:10],
                "message": commit.commit.message.split("\n")[0][:80],
                "author": commit.commit.author.name,
                "date": commit.commit.author.date.strftime("%B %d, %Y")
            })
        count += 1
        if len(real_examples) >= 5: break

    # The examples above were just read from GitHub. The AI text is only reused for exactly the
    # same commits in the same repository, because it may mention them.
    key = ("guide", repo.id, concept, *(example["sha"] for example in real_examples))
    sections = recent.get(key)
    if not sections:
        if not use_daily_allowance("guide"):
            raise UserError(DAILY_LIMIT_MESSAGE, 429)
        sections = get_git_guide_explanation(f"{parts[0]}/{parts[1]}", concept, real_examples)
        recent.put(key, sections)

    return jsonify({
        "success": True,
        "concept": concept,
        "repo": f"{parts[0]}/{parts[1]}",
        "explanation_sections": sections,
        "real_examples": real_examples,
        "video": CONCEPT_VIDEOS.get(concept)
    })


@app.route("/api/issues", methods=["GET"])
@limiter.limit("10 per minute")
def find_issues():
    query = read_text(request.args, "q", "a search query", max_length=200)
    language = request.args.get("lang", "").strip()
    label = request.args.get("label", "good first issue").replace('"', "").strip()

    if not re.fullmatch(r"[A-Za-z0-9+#.-]{0,30}", language) or len(label) > 50:
        raise UserError("That language or label is not valid.")

    search_query = query
    if language:
        search_query += f" language:{language}"
    search_query += f" label:\"{label}\" is:issue is:open"

    # Extra keyword arguments here become search qualifiers, so don't pass per_page.
    first_page = g.search_issues(search_query).get_page(0)
    issues = []
    for issue in first_page[:10]:
        issues.append({
            "title": issue.title,
            "url": issue.html_url,
            "repo": issue.repository.full_name,
            "labels": [l.name for l in issue.labels[:5]],
            "body": (issue.body or "")[:200],
            "created": issue.created_at.strftime("%B %d, %Y")
        })

    return jsonify({"success": True, "query": query, "count": len(issues), "issues": issues})


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({
        "status": "running",
        "supports": ["GitHub", "GitLab"],
        "ai": f"Groq ({groq_model})",
        "search": "Tavily",
        "sandbox": "E2B configured" if e2b_key else "E2B not configured — add E2B_API_KEY to .env",
        "modes": ["commit-analyzer", "git-guide", "issue-finder"]
    })


if __name__ == "__main__":
    app.run(debug=True, port=5000)
