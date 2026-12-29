"""Polite cached fetch helper for Jaina's WoW Forever knowledge crons.

- Honors robots.txt (urllib.robotparser), real UA, >= 2 s between requests per host.
- Conditional requests with ETag / If-Modified-Since; 304 means unchanged.
- Never raises to the caller: returns (status, text, note).
"""
import hashlib, json, os, re, time, urllib.request, urllib.error, urllib.robotparser
from urllib.parse import urlparse

UA = "Mozilla/5.0 (X11; Linux x86_64) JainaKB/1.0 (personal WoW Forever knowledge cache; polite; >=2s between requests)"
MIN_GAP = 2.0
_last = {}
_robots = {}


def _robots_ok(url):
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            req = urllib.request.Request(base + "/robots.txt", headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=30) as r:
                rp.parse(r.read().decode("utf-8", "replace").splitlines())
            _robots[base] = rp
        except urllib.error.HTTPError as e:
            _robots[base] = None if e.code in (401, 403) else rp  # 4xx other than auth: allow
        except Exception:
            _robots[base] = rp
        _gap(p.netloc)
    rp = _robots[base]
    if rp is None:
        return False
    return rp.can_fetch(UA, url) and rp.can_fetch("*", url)


def _gap(host):
    t = _last.get(host)
    if t is not None:
        wait = MIN_GAP - (time.time() - t)
        if wait > 0:
            time.sleep(wait)
    _last[host] = time.time()


def normalize(body):
    """Drop per-request noise (Cloudflare email obfuscation and challenge tokens) before hashing."""
    b = re.sub(rb"/cdn-cgi/l/email-protection#[0-9a-f]+", b"/cdn-cgi/l/email-protection#", body)
    b = re.sub(rb'data-cfemail="[0-9a-f]+"', b'data-cfemail=""', b)
    b = re.sub(rb"window\.__CF\$cv\$params=\{.*?\}", b"", b)
    b = re.sub(rb"/cdn-cgi/challenge-platform/[^\"']+", b"/cdn-cgi/challenge-platform/", b)
    b = re.sub(rb'"serverTime":"[^"]*"', b'"serverTime":""', b)
    b = re.sub(rb"(error-static-cdn\?hash=[0-9a-f]+&at=)\d+", rb"\g<1>", b)
    b = re.sub(rb'<script[^>]*cloudflareinsights\.com[^>]*>\s*<\/script>\s*', b"", b)
    return b


def fetch(url, cache_dir):
    """Returns (status, text_or_None, note). status: 'new', 'changed', 'unchanged', 'blocked', 'error'."""
    os.makedirs(cache_dir, exist_ok=True)
    key = hashlib.sha1(url.encode()).hexdigest()[:16]
    meta_path = os.path.join(cache_dir, key + ".meta.json")
    body_path = os.path.join(cache_dir, key + ".html")
    meta = {}
    if os.path.exists(meta_path):
        try:
            meta = json.load(open(meta_path))
        except Exception:
            meta = {}
    if not _robots_ok(url):
        return "blocked", None, "robots.txt disallows"
    host = urlparse(url).netloc
    _gap(host)
    headers = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"}
    if meta.get("etag"):
        headers["If-None-Match"] = meta["etag"]
    if meta.get("last_modified"):
        headers["If-Modified-Since"] = meta["last_modified"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=45) as r:
            body = r.read()
            etag = r.headers.get("ETag")
            lm = r.headers.get("Last-Modified")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return "unchanged", open(body_path, errors="replace").read() if os.path.exists(body_path) else None, "304 not modified"
        return "error", None, f"HTTP {e.code}"
    except Exception as e:
        return "error", None, f"{type(e).__name__}: {e}"
    digest = hashlib.sha256(normalize(body)).hexdigest()
    existed = os.path.exists(body_path)
    same = existed and meta.get("sha256") == digest
    with open(body_path, "wb") as f:
        f.write(body)
    json.dump({"url": url, "etag": etag, "last_modified": lm, "sha256": digest,
               "fetched": time.strftime("%Y-%m-%d %H:%M:%S")}, open(meta_path, "w"))
    text = body.decode("utf-8", "replace")
    if same:
        return "unchanged", text, "same content"
    return ("changed" if existed else "new"), text, f"{len(body)} bytes"
