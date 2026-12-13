"""Zero-dependency pluggable web search, academic rigor filter, scholarly APIs, and HTML fetcher."""

from __future__ import annotations

import html
import ipaddress
import json
import math
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from typing import Any

from llmctl import __version__
from llmctl.http_client import HttpError, default_headers, request_json, validate_http_url
from llmctl.i18n import tr

DEFAULT_FETCH_TIMEOUT = 12.0
DEFAULT_MAX_HTML_BYTES = 1_500_000
DEFAULT_MAX_PAGE_CHARS = 10_000


@dataclass(frozen=True)
class RigorProfile:
    """Configuration for one level of the 1..5 academic rigor scale."""

    level: int
    key: str
    label_es: str
    label_en: str
    description_es: str
    description_en: str
    use_scholarly_apis: bool
    strict_allowlist: bool

    def label(self) -> str:
        return tr(self.label_es, self.label_en)

    def description(self) -> str:
        return tr(self.description_es, self.description_en)

    def to_dict(self) -> dict[str, object]:
        return {
            "level": self.level,
            "key": self.key,
            "label": self.label(),
            "description": self.description(),
            "use_scholarly_apis": self.use_scholarly_apis,
            "strict_allowlist": self.strict_allowlist,
        }


RIGOR_PROFILES: dict[int, RigorProfile] = {
    1: RigorProfile(
        level=1,
        key="general",
        label_es="Divulgativo / Abierto",
        label_en="General / Open Web",
        description_es="Acepta toda la web (noticias, guías, comunidades y blogs).",
        description_en="Accepts open web sources (news, guides, communities, blogs).",
        use_scholarly_apis=False,
        strict_allowlist=False,
    ),
    2: RigorProfile(
        level=2,
        key="balanced",
        label_es="Equilibrado",
        label_en="Balanced",
        description_es="Prioriza medios serios, documentación y enciclopedias; filtra spam.",
        description_en="Prefers reputable media, documentation, and encyclopedias; filters spam.",
        use_scholarly_apis=False,
        strict_allowlist=False,
    ),
    3: RigorProfile(
        level=3,
        key="technical",
        label_es="Profesional / Técnico",
        label_en="Professional / Technical",
        description_es=(
            "Prioriza documentación oficial, informes y organismos; bloquea redes sociales."
        ),
        description_en="Prioritizes official docs, reports, and agencies; blocks social forums.",
        use_scholarly_apis=False,
        strict_allowlist=False,
    ),
    4: RigorProfile(
        level=4,
        key="academic",
        label_es="Académico",
        label_en="Academic",
        description_es="Prioriza revistas científicas, .edu/.gov y activa OpenAlex + arXiv.",
        description_en="Prioritizes scientific journals, .edu/.gov, and enables OpenAlex + arXiv.",
        use_scholarly_apis=True,
        strict_allowlist=False,
    ),
    5: RigorProfile(
        level=5,
        key="strict-academic",
        label_es="Académico estricto",
        label_en="Strict Academic (Peer-reviewed)",
        description_es=(
            "Solo fuentes científicas, universitarias o institucionales + OpenAlex y arXiv."
        ),
        description_en=(
            "Strictly scientific, university, or institutional sources + OpenAlex & arXiv."
        ),
        use_scholarly_apis=True,
        strict_allowlist=True,
    ),
}


def get_rigor_profile(level: int) -> RigorProfile:
    clamped = max(1, min(5, int(level)))
    return RIGOR_PROFILES[clamped]


_PEER_REVIEWED_DOMAINS = (
    "doi.org",
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "pmc.ncbi.nlm.nih.gov",
    "nature.com",
    "science.org",
    "sciencemag.org",
    "sciencedirect.com",
    "springer.com",
    "link.springer.com",
    "ieee.org",
    "ieeexplore.ieee.org",
    "acm.org",
    "dl.acm.org",
    "wiley.com",
    "onlinelibrary.wiley.com",
    "plos.org",
    "journals.plos.org",
    "jstor.org",
    "thelancet.com",
    "bmj.com",
    "nejm.org",
    "jamanetwork.com",
    "pnas.org",
    "cell.com",
    "oup.com",
    "academic.oup.com",
    "cambridge.org",
    "tandfonline.com",
    "sagepub.com",
    "mdpi.com",
    "frontiersin.org",
    "semanticscholar.org",
    "scholar.google.com",
    "openalex.org",
    "crossref.org",
    "scielo.org",
    "scielo.es",
    "aclanthology.org",
    "openreview.net",
    "jmlr.org",
    "proceedings.mlr.press",
    "neurips.cc",
)

_PREPRINT_DOMAINS = (
    "arxiv.org",
    "biorxiv.org",
    "medrxiv.org",
    "chemrxiv.org",
    "ssrn.com",
    "osf.io",
    "hal.science",
    "researchsquare.com",
    "nber.org",
    "cepr.org",
    "iza.org",
    "repec.org",
    "ideas.repec.org",
    "econpapers.repec.org",
    "econstor.eu",
    "mpra.ub.uni-muenchen.de",
    "researchgate.net",
    "preprints.org",
    "techrxiv.org",
    "eartharxiv.org",
    "essoar.org",
    "psyarxiv.com",
    "socarxiv.org",
)

_REPOSITORY_BOOK_DOMAINS = (
    "zenodo.org",
    "figshare.com",
    "books.google.com",
    "archive.org",
    "openlibrary.org",
    "gutenberg.org",
    "oapen.org",
    "doabooks.org",
    "core.ac.uk",
    "eric.ed.gov",
    "dialnet.unirioja.es",
    "redalyc.org",
    "handle.net",
)

_INSTITUTIONAL_DOMAINS = (
    "ipcc.ch",
    "wmo.int",
    "unep.org",
    "unfccc.int",
    "noaa.gov",
    "iea.org",
    "fao.org",
    "copernicus.eu",
    "eea.europa.eu",
    "usgs.gov",
    "metoffice.gov.uk",
    "who.int",
    "oecd.org",
    "unesco.org",
    "un.org",
    "europa.eu",
    "worldbank.org",
    "imf.org",
    "nist.gov",
    "nasa.gov",
    "nih.gov",
    "cdc.gov",
    "fda.gov",
    "epa.gov",
    "cern.ch",
    "esa.int",
    "csic.es",
    "ine.es",
    "boe.es",
    "mit.edu",
    "stanford.edu",
    "harvard.edu",
    "ox.ac.uk",
    "cam.ac.uk",
)

_TECHNICAL_DOMAINS = (
    "ietf.org",
    "datatracker.ietf.org",
    "w3.org",
    "rfc-editor.org",
    "github.com",
    "docs.python.org",
    "python.org",
    "developer.mozilla.org",
    "rust-lang.org",
    "go.dev",
    "kubernetes.io",
    "huggingface.co",
    "pytorch.org",
    "tensorflow.org",
    "kernel.org",
    "linux.org",
    "postgresql.org",
    "sqlite.org",
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "ai.google.dev",
    "research.google",
    "llama.cpp",
)

_ENCYCLOPEDIC_DOMAINS = (
    "wikipedia.org",
    "britannica.com",
    "plato.stanford.edu",
)

_LOW_TRUST_DOMAINS = (
    "reddit.com",
    "quora.com",
    "x.com",
    "twitter.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "pinterest.com",
    "tumblr.com",
    "brainly.com",
    "brainly.lat",
    "coursehero.com",
    "chegg.com",
    "answers.com",
    "ehow.com",
    "wikihow.com",
    "buzzfeed.com",
    "dailymail.co.uk",
)

_BLOG_PLATFORM_DOMAINS = (
    "medium.com",
    "substack.com",
    "blogspot.com",
    "wordpress.com",
    "dev.to",
    "hashnode.dev",
)

_RIGOR_TIER_LABELS: dict[str, tuple[str, str]] = {
    "peer_reviewed": ("Peer-reviewed", "Peer-reviewed"),
    "preprint": ("Working paper / Preprint", "Working paper / Preprint"),
    "institutional": ("Institutional / Report", "Institutional / Report"),
    "repository_book": ("Repository / Book", "Repository / Book"),
    "technical": ("Técnico / Documentación", "Technical / Official Docs"),
    "encyclopedic": ("Enciclopédico", "Encyclopedic"),
    "general": ("Web general", "General web"),
    "low_trust": ("Foro / Red social", "Forum / Social"),
}

_PREPRINT_VENUE_HINTS = (
    "working paper",
    "preprint",
    "discussion paper",
    "research paper series",
    "nber",
    "ssrn",
    "arxiv",
    "biorxiv",
    "medrxiv",
    "cepr",
    "iza ",
    "mpra",
)
_REPO_BOOK_PATH_HINTS = (
    "/book/",
    "/books/",
    "/chapter/",
    "/ebook/",
    "/handle/",
    "/bitstream/",
    "/dspace/",
    "/thesis/",
    "/tesis/",
    "/repositorio/",
    "/repository/",
    "/eprint/",
)
_REPO_BOOK_VENUE_HINTS = (
    "repository",
    "repositorio",
    "dspace",
    "ebook",
    "e-book",
    "thesis",
    "tesis",
    "dissertation",
    "monograph",
    "springer ebooks",
    "google books",
)
_WORKING_PAPER_PATH_HINTS = ("/working-paper", "/working_paper", "/papers/w", "/preprint")

_LOCAL_QUERY_MARKERS = (
    "case study",
    "caso de estudio",
    "estudio de caso",
    "regional",
    "local",
    "municipal",
    "municipio",
    "provincia",
    "province",
    "county",
    "district",
    "ciudad",
    "city",
    "village",
    "rural",
    "barrio",
    "comarca",
    "cuenca",
    "watershed",
    "estuary",
)
_SYNTHESIS_HINTS = (
    "systematic review",
    "revisión sistemática",
    "meta-analysis",
    "meta-análisis",
    "synthesis",
    "síntesis",
    "assessment report",
    "informe de evaluación",
    "global",
    "worldwide",
    "mundial",
    "annual review",
    "state of the",
    "overview",
    "ipcc",
    "ar6",
    "ar5",
    "comprehensive review",
    "literature review",
    "survey",
)
_HYPER_SPECIFIC_PATTERNS = (
    re.compile(r"\bcase study\b", re.IGNORECASE),
    re.compile(r"\bestudio de caso\b", re.IGNORECASE),
    re.compile(r"\bevidence from\b", re.IGNORECASE),
    re.compile(r"\bevidencia de\b", re.IGNORECASE),
    re.compile(
        r"\b(district|county|municipality|municipio|province|provincia|prefecture|"
        r"village|township|watershed|estuary|river basin|smallholder|farmers in|"
        r"households in|hospital in|school in|clinic in|city of|ciudad de)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\ba study of .+ in [A-Z][a-z]+"),
)


def rigor_tier_label(tier: str) -> str:
    es, en = _RIGOR_TIER_LABELS.get(tier, ("Web", "Web"))
    return tr(es, en)


class SearchError(Exception):
    """Raised when a search provider fails or hits rate limiting / bot challenges."""

    def __init__(self, message: str, *, provider: str = "", rate_limited: bool = False) -> None:
        super().__init__(message)
        self.provider = provider
        self.rate_limited = rate_limited


@dataclass
class SearchResult:
    """Single search hit returned by a web or scholarly provider."""

    title: str
    url: str
    snippet: str
    provider: str = "duckduckgo"
    authors: str = ""
    year: str = ""
    venue: str = ""
    doi: str = ""
    rigor_tier: str = "general"
    rigor_score: float = 0.5
    full_text: str = ""
    cited_by_count: int = 0
    work_type: str = ""
    source_type: str = ""
    is_retracted: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class FetchedPage:
    """Readable plain-text extraction from an HTTP(S) web page."""

    url: str
    title: str = ""
    text: str = ""
    word_count: int = 0
    error: str = ""
    rigor_tier: str = "general"
    rigor_score: float = 0.5

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _domain_matches(host: str, domains: Sequence[str]) -> bool:
    clean = host.lower().strip(".")
    return any(clean == d or clean.endswith(f".{d}") for d in domains)


def is_broad_query(query: str) -> bool:
    """Return True when *query* is a broad/global topic rather than a local case-study query."""
    q = query.strip().lower()
    if not q:
        return False
    return not any(marker in q for marker in _LOCAL_QUERY_MARKERS)


def _hyper_specificity_penalty(query: str, title: str, snippet: str) -> float:
    """Penalize narrow local case studies when the user asked a broad/global query."""
    if not query or not is_broad_query(query):
        return 0.0
    q_lower = query.lower()
    title_l = (title or "").lower()
    if any(k in title_l for k in ("global", "worldwide", "mundial", "systematic review", "ipcc")):
        return 0.0
    for pat in _HYPER_SPECIFIC_PATTERNS:
        m = pat.search(title or "")
        if m:
            matched_token = m.group(0).lower().strip()
            if matched_token and matched_token in q_lower:
                continue
            return 0.16
    if "case study" in (snippet or "").lower() or "estudio de caso" in (snippet or "").lower():
        return 0.08
    return 0.0


def classify_domain_tier(
    url: str,
    *,
    scholarly_api: bool = False,
    work_type: str = "",
    venue: str = "",
    source_type: str = "",
    is_retracted: bool = False,
) -> str:
    """Classify *url* and real bibliographic metadata into an honest credibility tier."""
    if is_retracted:
        return "low_trust"
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower().strip(".")
    path_l = (parsed.path or "").lower()
    wtype = work_type.strip().lower()
    stype = source_type.strip().lower()
    venue_l = venue.strip().lower()

    if not host:
        return "low_trust"

    if (
        wtype in {"preprint", "working-paper", "posted-content"}
        or _domain_matches(host, _PREPRINT_DOMAINS)
        or any(h in path_l for h in _WORKING_PAPER_PATH_HINTS)
        or any(h in venue_l for h in _PREPRINT_VENUE_HINTS)
    ):
        return "preprint"

    if (
        wtype
        in {"book", "book-chapter", "monograph", "dissertation", "reference-book", "edited-book"}
        or stype in {"repository", "ebook platform", "book series"}
        or _domain_matches(host, _REPOSITORY_BOOK_DOMAINS)
        or any(h in path_l for h in _REPO_BOOK_PATH_HINTS)
        or any(h in venue_l for h in _REPO_BOOK_VENUE_HINTS)
        or host.startswith(("repositorio.", "repository.", "dspace.", "eprints.", "books."))
    ):
        return "repository_book"

    if (
        wtype == "report"
        or _domain_matches(host, _INSTITUTIONAL_DOMAINS)
        or host.endswith((".edu", ".gov", ".gob.es", ".mil", ".ac.uk", ".ac.jp", ".edu.es"))
        or ".ac." in host
        or ".edu." in host
    ):
        return "institutional"

    if _domain_matches(host, _PEER_REVIEWED_DOMAINS):
        return "peer_reviewed"
    if scholarly_api:
        if wtype in {"article", "review", "journal-article", "proceedings-article"} and (
            stype in {"journal", "conference"} or bool(venue_l)
        ):
            return "peer_reviewed"
        if not wtype and not stype and (bool(venue_l) or _domain_matches(host, ("doi.org",))):
            return "peer_reviewed"
        return "repository_book"

    if _domain_matches(host, _LOW_TRUST_DOMAINS):
        return "low_trust"
    if _domain_matches(host, _TECHNICAL_DOMAINS) or host.startswith("docs."):
        return "technical"
    if _domain_matches(host, _ENCYCLOPEDIC_DOMAINS):
        return "encyclopedic"
    return "general"


def score_source_rigor(
    url: str,
    title: str = "",
    snippet: str = "",
    *,
    rigor_level: int = 3,
    scholarly_api: bool = False,
    query: str = "",
    cited_by_count: int = 0,
    work_type: str = "",
    venue: str = "",
    source_type: str = "",
    is_retracted: bool = False,
) -> tuple[bool, float, str]:
    """Return `(allowed, score_0_to_1, tier)` using honest source types, citations & focus."""
    if is_retracted:
        return False, 0.0, "low_trust"

    level = max(1, min(5, int(rigor_level)))
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower().strip(".")
    tier = classify_domain_tier(
        url,
        scholarly_api=scholarly_api,
        work_type=work_type,
        venue=venue,
        source_type=source_type,
        is_retracted=is_retracted,
    )
    is_blog_host = _domain_matches(host, _BLOG_PLATFORM_DOMAINS)

    base_scores = {
        "peer_reviewed": 0.95,
        "institutional": 0.90,
        "preprint": 0.82,
        "technical": 0.80,
        "repository_book": 0.74,
        "encyclopedic": 0.66,
        "general": 0.54 if not is_blog_host else 0.40,
        "low_trust": 0.15,
    }
    score = base_scores.get(tier, 0.5)

    if level >= 4 and cited_by_count > 0:
        score = min(0.99, score + min(0.08, 0.023 * math.log10(cited_by_count + 1)))

    title_l = (title or "").lower()
    is_synthesis = (
        work_type.strip().lower() == "review"
        or any(h in title_l for h in _SYNTHESIS_HINTS)
        or (snippet and any(h in snippet.lower() for h in ("systematic review", "meta-analysis")))
    )
    if is_synthesis:
        score = min(1.0, score + (0.05 if is_broad_query(query) else 0.02))

    penalty = _hyper_specificity_penalty(query, title, snippet)
    if penalty > 0:
        score = max(0.15, score - penalty)

    if parsed.path.lower().endswith(".pdf") and tier in {
        "institutional",
        "peer_reviewed",
        "preprint",
    }:
        score = min(1.0, score + 0.01)
    if snippet and "doi" in snippet.lower():
        score = min(1.0, score + 0.01)

    if level == 1:
        return True, round(score, 3), tier
    if level == 2:
        allowed = tier != "low_trust" or host in {"reddit.com", "www.reddit.com"}
        return allowed, round(score, 3), tier
    if level == 3:
        allowed = tier != "low_trust"
        return allowed, round(score, 3), tier
    if level == 4:
        if tier in {"peer_reviewed", "preprint", "institutional", "repository_book", "technical"}:
            return True, round(score, 3), tier
        if tier == "encyclopedic":
            return True, round(score * 0.85, 3), tier
        return False, round(score * 0.5, 3), tier
    allowed = tier in {"peer_reviewed", "institutional", "preprint", "repository_book"}
    return allowed, round(score, 3), tier


def canonicalize_url(url: str) -> str:
    """Normalize URL for deduplication (strip fragments and common tracking params)."""
    parsed = urllib.parse.urlparse(url.strip())
    query_pairs = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "mc_"))
    ]
    clean_query = urllib.parse.urlencode(query_pairs)
    clean_path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", clean_query, "")
    )


def _is_public_ip(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def ensure_safe_fetch_url(url: str, *, allow_private: bool = False) -> str:
    """Validate HTTP(S) URL and block SSRF targets (loopback, private, link-local, metadata)."""
    safe_url = validate_http_url(url)
    if allow_private:
        return safe_url
    parsed = urllib.parse.urlparse(safe_url)
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "localhost.localdomain"}:
        raise ValueError(
            tr(
                "URL bloqueada por protección SSRF (host local): {url}",
                "URL blocked by SSRF protection (local host): {url}",
                url=safe_url,
            )
        )
    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not _is_public_ip(host):
            raise ValueError(
                tr(
                    "URL bloqueada por protección SSRF (IP no pública): {url}",
                    "URL blocked by SSRF protection (non-public IP): {url}",
                    url=safe_url,
                )
            )
        return safe_url

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except OSError as exc:
        raise ValueError(
            tr(
                "No se pudo resolver el dominio '{host}': {err}",
                "Could not resolve host '{host}': {err}",
                host=host,
                err=exc,
            )
        ) from exc

    resolved_ips = {str(item[4][0]) for item in infos if len(item) >= 5}
    if not resolved_ips or any(not _is_public_ip(ip) for ip in resolved_ips):
        raise ValueError(
            tr(
                "URL bloqueada por protección SSRF (resuelve a red privada/local): {url}",
                "URL blocked by SSRF protection (resolves to private/local network): {url}",
                url=safe_url,
            )
        )
    return safe_url


class _ReadableHtmlParser(HTMLParser):
    """Minimal zero-dependency HTML-to-readable-text extractor."""

    _SKIP_TAGS = frozenset(
        {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "iframe"}
    )
    _BLOCK_TAGS = frozenset(
        {
            "p",
            "div",
            "section",
            "article",
            "main",
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "li",
            "tr",
            "br",
            "blockquote",
            "pre",
        }
    )

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "title":
            self._in_title = True
        elif t in {"h1", "h2", "h3", "h4"}:
            self.chunks.append(f"\n{'#' * int(t[1])} ")
        elif t == "li":
            self.chunks.append("\n- ")
        elif t in self._BLOCK_TAGS:
            self.chunks.append("\n")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if t == "title":
            self._in_title = False
        elif self._skip_depth == 0 and t in self._BLOCK_TAGS:
            self.chunks.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0:
            return
        if self._in_title:
            self.title_parts.append(data)
            return
        if data.strip():
            self.chunks.append(data)


def extract_readable_html(
    raw_html: str, *, max_chars: int = DEFAULT_MAX_PAGE_CHARS
) -> tuple[str, str]:
    """Return `(title, clean_text)` stripped of scripts/chrome/boilerplate."""
    parser = _ReadableHtmlParser()
    parser.feed(raw_html)
    parser.close()
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    joined = "".join(parser.chunks)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in joined.splitlines()]
    compact_lines = [ln for ln in lines if ln]
    text = "\n".join(compact_lines)
    if max_chars > 0 and len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0].rstrip() + "..."
    return title, text


_REAL_URLOPEN = urllib.request.urlopen


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every HTTP redirect target against SSRF rules *before* following it."""

    def __init__(self, *, allow_private: bool = False) -> None:
        super().__init__()
        self._allow_private = allow_private

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        safe_target = ensure_safe_fetch_url(resolved, allow_private=self._allow_private)
        return super().redirect_request(req, fp, code, msg, headers, safe_target)


def fetch_and_extract_page(
    url: str,
    *,
    timeout: float = DEFAULT_FETCH_TIMEOUT,
    max_bytes: int = DEFAULT_MAX_HTML_BYTES,
    max_chars: int = DEFAULT_MAX_PAGE_CHARS,
    allow_private: bool = False,
) -> FetchedPage:
    """Safely download and extract readable text from an HTTP(S) web page."""
    try:
        safe_url = ensure_safe_fetch_url(url, allow_private=allow_private)
    except ValueError as exc:
        return FetchedPage(url=url, error=str(exc))

    headers = default_headers(
        extra={
            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
            "Accept-Language": "es,en;q=0.9",
        }
    )
    req = urllib.request.Request(safe_url, headers=headers, method="GET")
    try:
        if urllib.request.urlopen is _REAL_URLOPEN:
            opener = urllib.request.build_opener(_SafeRedirectHandler(allow_private=allow_private))
            ctx_mgr = opener.open(req, timeout=timeout)
        else:
            ctx_mgr = urllib.request.urlopen(req, timeout=timeout)
        with ctx_mgr as resp:
            final_url = resp.geturl() if hasattr(resp, "geturl") else safe_url
            if final_url != safe_url:
                ensure_safe_fetch_url(final_url, allow_private=allow_private)
            ctype = (
                str(resp.headers.get("Content-Type") or "").lower()
                if hasattr(resp, "headers")
                else ""
            )
            if ctype and not any(
                allowed in ctype
                for allowed in ("text/html", "text/plain", "application/xhtml", "application/xml")
            ):
                return FetchedPage(
                    url=safe_url,
                    error=tr(
                        "Tipo de contenido no textual ignorado: {ctype}",
                        "Skipped non-text content type: {ctype}",
                        ctype=ctype.split(";", 1)[0],
                    ),
                )
            raw = resp.read(max_bytes + 1)
    except (
        urllib.error.HTTPError,
        urllib.error.URLError,
        TimeoutError,
        ValueError,
        OSError,
    ) as exc:
        return FetchedPage(url=safe_url, error=str(exc))

    decoded = raw[:max_bytes].decode("utf-8", errors="replace")
    if "text/plain" in ctype:
        text = decoded.strip()
        if max_chars > 0 and len(text) > max_chars:
            text = text[:max_chars].rsplit(" ", 1)[0].rstrip() + "..."
        title = urllib.parse.urlparse(safe_url).netloc
    else:
        title, text = extract_readable_html(decoded, max_chars=max_chars)

    words = len(text.split())
    tier = classify_domain_tier(safe_url)
    _, score, _ = score_source_rigor(safe_url, title, text[:300], rigor_level=3)
    return FetchedPage(
        url=safe_url,
        title=title or urllib.parse.urlparse(safe_url).netloc,
        text=text,
        word_count=words,
        rigor_tier=tier,
        rigor_score=score,
    )


def fetch_pages_parallel(
    urls: Sequence[str],
    *,
    max_workers: int = 4,
    max_chars: int = DEFAULT_MAX_PAGE_CHARS,
    timeout: float = DEFAULT_FETCH_TIMEOUT,
) -> list[FetchedPage]:
    """Fetch and extract multiple pages concurrently while preserving input order."""
    unique_urls: list[str] = []
    seen: set[str] = set()
    for raw in urls:
        canon = canonicalize_url(raw)
        if canon not in seen:
            seen.add(canon)
            unique_urls.append(raw)
    if not unique_urls:
        return []

    results: dict[str, FetchedPage] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(unique_urls)))) as pool:
        future_map = {
            pool.submit(fetch_and_extract_page, u, timeout=timeout, max_chars=max_chars): u
            for u in unique_urls
        }
        for fut in as_completed(future_map):
            orig = future_map[fut]
            try:
                results[orig] = fut.result()
            except Exception as exc:
                results[orig] = FetchedPage(url=orig, error=str(exc))
    return [results[u] for u in unique_urls]


class SearchProvider(ABC):
    """Abstract interface for web and scholarly search providers."""

    name: str = "base"

    @abstractmethod
    def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
        """Execute a search query and return normalized SearchResult entries."""


def _unwrap_ddg_url(raw_href: str) -> str:
    href = html.unescape(raw_href.strip())
    if href.startswith("//"):
        href = f"https:{href}"
    parsed = urllib.parse.urlparse(href)
    if _domain_matches(parsed.hostname or "", ("duckduckgo.com",)) and parsed.path.startswith(
        "/l/"
    ):
        qs = urllib.parse.parse_qs(parsed.query)
        uddg = qs.get("uddg")
        if uddg and uddg[0]:
            return urllib.parse.unquote(uddg[0])
    return href


class _DdgHtmlParser(HTMLParser):
    """Parse search hits from html.duckduckgo.com/html/ and lite.duckduckgo.com/lite/."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple[str, str, str]] = []
        self._cur_href: str = ""
        self._cur_title: list[str] = []
        self._cur_snippet: list[str] = []
        self._in_title_link = False
        self._in_snippet = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls = attr_map.get("class", "")
        if tag.lower() == "a" and ("result__a" in cls or "result-link" in cls):
            if self._cur_href and self._cur_title:
                self._flush()
            self._cur_href = _unwrap_ddg_url(attr_map.get("href", ""))
            self._cur_title = []
            self._cur_snippet = []
            self._in_title_link = True
        elif tag.lower() in {"a", "div", "span", "td"} and (
            "result__snippet" in cls or "result-snippet" in cls
        ):
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "a" and self._in_title_link:
            self._in_title_link = False
        elif t in {"a", "div", "span", "td"} and self._in_snippet:
            self._in_snippet = False
            if self._cur_href and self._cur_title:
                self._flush()

    def handle_data(self, data: str) -> None:
        if self._in_title_link:
            self._cur_title.append(data)
        elif self._in_snippet:
            self._cur_snippet.append(data)

    def _flush(self) -> None:
        title = re.sub(r"\s+", " ", "".join(self._cur_title)).strip()
        snippet = re.sub(r"\s+", " ", "".join(self._cur_snippet)).strip()
        url = self._cur_href.strip()
        if title and url.startswith(("http://", "https://")):
            self.items.append((title, url, snippet))
        self._cur_href = ""
        self._cur_title = []
        self._cur_snippet = []

    def finalize(self) -> list[tuple[str, str, str]]:
        if self._cur_href and self._cur_title:
            self._flush()
        return self.items


def _looks_like_bot_challenge(body: str) -> bool:
    low = body.lower()
    return any(
        marker in low
        for marker in (
            "anomaly-modal",
            "please complete the following challenge",
            "verify you are human",
            "bots use duckduckgo too",
            "captcha",
        )
    )


class DuckDuckGoProvider(SearchProvider):
    """Zero-API-key DuckDuckGo HTML/Lite search provider with clean rate-limit detection."""

    name = "duckduckgo"

    def __init__(self, *, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def _fetch_endpoint(self, url: str, query: str) -> str:
        payload = urllib.parse.urlencode({"q": query, "kl": ""}).encode("utf-8")
        headers = {
            "User-Agent": (
                f"Mozilla/5.0 (compatible; llmctl/{__version__}; "
                "+https://github.com/Ana-Alonso/llmctl)"
            ),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "text/html,application/xhtml+xml",
        }
        req = urllib.request.Request(
            validate_http_url(url), data=payload, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status = getattr(resp, "status", 200)
                body = resp.read(DEFAULT_MAX_HTML_BYTES).decode("utf-8", errors="replace")
                if status in {202, 429} or _looks_like_bot_challenge(body):
                    raise SearchError(
                        tr(
                            "DuckDuckGo devolvió un límite de peticiones o reto anti-bot. "
                            "Configura `searxng`, `brave` o `tavily` en config.toml ([search]).",
                            "DuckDuckGo returned a rate limit or anti-bot challenge. "
                            "Configure `searxng`, `brave`, or `tavily` in config.toml ([search]).",
                        ),
                        provider=self.name,
                        rate_limited=True,
                    )
                return body
        except urllib.error.HTTPError as exc:
            if exc.code in {403, 429}:
                raise SearchError(
                    tr(
                        "DuckDuckGo limitó las consultas (HTTP {code}). "
                        "Configura `searxng`, `brave` o `tavily` en config.toml ([search]).",
                        "DuckDuckGo rate-limited requests (HTTP {code}). "
                        "Configure `searxng`, `brave`, or `tavily` in config.toml ([search]).",
                        code=exc.code,
                    ),
                    provider=self.name,
                    rate_limited=True,
                ) from exc
            raise SearchError(
                f"DuckDuckGo HTTP {exc.code}: {exc.reason}", provider=self.name
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SearchError(f"Error consultando DuckDuckGo: {exc}", provider=self.name) from exc

    def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
        last_err: SearchError | None = None
        for endpoint in (
            "https://html.duckduckgo.com/html/",
            "https://lite.duckduckgo.com/lite/",
        ):
            try:
                body = self._fetch_endpoint(endpoint, query)
            except SearchError as exc:
                last_err = exc
                if exc.rate_limited:
                    raise
                continue
            parser = _DdgHtmlParser()
            parser.feed(body)
            parser.close()
            parsed = parser.finalize()
            if parsed:
                return [
                    SearchResult(title=t, url=u, snippet=s, provider=self.name)
                    for t, u, s in parsed[:max_results]
                ]
        if last_err is not None:
            raise last_err
        return []


class SearxngProvider(SearchProvider):
    """Self-hosted SearXNG JSON search provider."""

    name = "searxng"

    def __init__(self, base_url: str, *, timeout: float = 15.0) -> None:
        cleaned = base_url.strip().rstrip("/")
        if not cleaned:
            raise SearchError(
                tr(
                    "Falta `searxng_url` en config.toml ([search]) o LLMCTL_SEARXNG_URL.",
                    "Missing `searxng_url` in config.toml ([search]) or LLMCTL_SEARXNG_URL.",
                ),
                provider=self.name,
            )
        self.base_url = validate_http_url(cleaned)
        self.timeout = timeout

    def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
        qs = urllib.parse.urlencode({"q": query, "format": "json"})
        url = f"{self.base_url}/search?{qs}"
        try:
            data = request_json(url, timeout=self.timeout)
        except HttpError as exc:
            raise SearchError(f"SearXNG error: {exc}", provider=self.name) from exc
        raw_results = data.get("results", []) if isinstance(data, dict) else []
        out: list[SearchResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            item_url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("content") or item.get("snippet") or "").strip()
            if item_url.startswith(("http://", "https://")) and title:
                out.append(
                    SearchResult(title=title, url=item_url, snippet=snippet, provider=self.name)
                )
            if len(out) >= max_results:
                break
        return out


class BraveSearchProvider(SearchProvider):
    """Brave Web Search REST API provider."""

    name = "brave"

    def __init__(self, api_key: str | None, *, timeout: float = 15.0) -> None:
        if not api_key or not api_key.strip():
            raise SearchError(
                tr(
                    "Falta API key de Brave (`[search].api_key`, LLMCTL_SEARCH_API_KEY "
                    "o BRAVE_API_KEY).",
                    "Missing Brave API key (`[search].api_key`, LLMCTL_SEARCH_API_KEY, "
                    "or BRAVE_API_KEY).",
                ),
                provider=self.name,
            )
        self.api_key = api_key.strip()
        self.timeout = timeout

    def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
        qs = urllib.parse.urlencode({"q": query, "count": max(1, min(20, max_results))})
        url = f"https://api.search.brave.com/res/v1/web/search?{qs}"
        try:
            data = request_json(
                url,
                headers={"X-Subscription-Token": self.api_key, "Accept": "application/json"},
                timeout=self.timeout,
            )
        except HttpError as exc:
            raise SearchError(
                f"Brave Search error: {exc}",
                provider=self.name,
                rate_limited=(exc.status == 429),
            ) from exc
        web_sec = data.get("web", {}) if isinstance(data, dict) else {}
        raw_results = web_sec.get("results", []) if isinstance(web_sec, dict) else []
        out: list[SearchResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            item_url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("description") or "").strip()
            if item_url.startswith(("http://", "https://")) and title:
                out.append(
                    SearchResult(title=title, url=item_url, snippet=snippet, provider=self.name)
                )
            if len(out) >= max_results:
                break
        return out


class TavilyProvider(SearchProvider):
    """Tavily Search API provider."""

    name = "tavily"

    def __init__(self, api_key: str | None, *, timeout: float = 20.0) -> None:
        if not api_key or not api_key.strip():
            raise SearchError(
                tr(
                    "Falta API key de Tavily (`[search].api_key`, LLMCTL_SEARCH_API_KEY "
                    "o TAVILY_API_KEY).",
                    "Missing Tavily API key (`[search].api_key`, LLMCTL_SEARCH_API_KEY, "
                    "or TAVILY_API_KEY).",
                ),
                provider=self.name,
            )
        self.api_key = api_key.strip()
        self.timeout = timeout

    def search(self, query: str, *, max_results: int = 8) -> list[SearchResult]:
        payload = {
            "api_key": self.api_key,
            "query": query,
            "max_results": max(1, min(20, max_results)),
            "search_depth": "advanced",
        }
        try:
            data = request_json(
                "https://api.tavily.com/search",
                method="POST",
                payload=payload,
                timeout=self.timeout,
            )
        except HttpError as exc:
            raise SearchError(
                f"Tavily error: {exc}",
                provider=self.name,
                rate_limited=(exc.status == 429),
            ) from exc
        raw_results = data.get("results", []) if isinstance(data, dict) else []
        out: list[SearchResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            item_url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            snippet = str(item.get("content") or "").strip()
            if item_url.startswith(("http://", "https://")) and title:
                out.append(
                    SearchResult(
                        title=title,
                        url=item_url,
                        snippet=snippet[:400],
                        full_text=snippet,
                        provider=self.name,
                    )
                )
            if len(out) >= max_results:
                break
        return out


def _reconstruct_openalex_abstract(inverted_index: Any) -> str:
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        if not isinstance(idxs, list):
            continue
        positions.extend((pos, str(word)) for pos in idxs if isinstance(pos, int))
    if not positions:
        return ""
    positions.sort(key=lambda p: p[0])
    return " ".join(word for _, word in positions)


class OpenAlexProvider(SearchProvider):
    """Free open scholarly search via OpenAlex API (no API key required)."""

    name = "openalex"

    def __init__(self, *, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def search(self, query: str, *, max_results: int = 6) -> list[SearchResult]:
        qs = urllib.parse.urlencode(
            {
                "search": query,
                "per-page": max(1, min(10, max_results)),
                "sort": "relevance_score:desc",
            }
        )
        url = f"https://api.openalex.org/works?{qs}"
        try:
            data = request_json(url, timeout=self.timeout)
        except HttpError as exc:
            raise SearchError(f"OpenAlex error: {exc}", provider=self.name) from exc
        raw_results = data.get("results", []) if isinstance(data, dict) else []
        out: list[SearchResult] = []
        for work in raw_results:
            if not isinstance(work, dict):
                continue
            if bool(work.get("is_retracted")):
                continue
            work_type = str(work.get("type") or "").strip().lower()
            if work_type in {"erratum", "retraction", "paratext"}:
                continue
            title = str(work.get("display_name") or work.get("title") or "").strip()
            if not title:
                continue
            doi_raw = str(work.get("doi") or "").strip()
            primary_loc = work.get("primary_location") or {}
            landing = (
                str(primary_loc.get("landing_page_url") or "").strip()
                if isinstance(primary_loc, dict)
                else ""
            )
            item_url = (
                doi_raw if doi_raw.startswith("http") else (landing or str(work.get("id") or ""))
            )
            if not item_url.startswith(("http://", "https://")):
                continue
            year = str(work.get("publication_year") or "").strip()
            cited_raw = work.get("cited_by_count")
            cited_by = int(cited_raw) if isinstance(cited_raw, int) and cited_raw > 0 else 0
            authorships = work.get("authorships") or []
            author_names: list[str] = []
            for a in authorships[:4]:
                if isinstance(a, dict):
                    author_obj = a.get("author") or {}
                    if isinstance(author_obj, dict) and author_obj.get("display_name"):
                        author_names.append(str(author_obj["display_name"]))
            authors = ", ".join(author_names)
            if len(authorships) > 4 and authors:
                authors += " et al."
            source_obj = (
                primary_loc.get("source") if isinstance(primary_loc, dict) else None
            ) or {}
            venue = (
                str(source_obj.get("display_name") or "").strip()
                if isinstance(source_obj, dict)
                else ""
            )
            src_type = (
                str(source_obj.get("type") or "").strip().lower()
                if isinstance(source_obj, dict)
                else ""
            )
            abstract = _reconstruct_openalex_abstract(work.get("abstract_inverted_index"))
            snippet = abstract[:450] if abstract else f"{authors} ({year}). {venue}".strip()
            honest_tier = classify_domain_tier(
                landing or item_url,
                scholarly_api=True,
                work_type=work_type,
                venue=venue,
                source_type=src_type,
            )
            out.append(
                SearchResult(
                    title=title,
                    url=item_url,
                    snippet=snippet,
                    full_text=abstract,
                    provider=self.name,
                    authors=authors,
                    year=year,
                    venue=venue,
                    doi=doi_raw,
                    rigor_tier=honest_tier,
                    rigor_score=0.92 if honest_tier == "peer_reviewed" else 0.78,
                    cited_by_count=cited_by,
                    work_type=work_type,
                    source_type=src_type,
                )
            )
            if len(out) >= max_results:
                break
        return out


class ArxivProvider(SearchProvider):
    """Free open preprint search via arXiv Atom API (no API key required)."""

    name = "arxiv"

    def __init__(self, *, timeout: float = 15.0) -> None:
        self.timeout = timeout

    def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        qs = urllib.parse.urlencode(
            {
                "search_query": f"all:{query}",
                "start": 0,
                "max_results": max(1, min(10, max_results)),
            }
        )
        url = f"https://export.arxiv.org/api/query?{qs}"
        req = urllib.request.Request(
            validate_http_url(url), headers=default_headers(), method="GET"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw_xml = resp.read(DEFAULT_MAX_HTML_BYTES).decode("utf-8", errors="replace")
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SearchError(f"arXiv error: {exc}", provider=self.name) from exc

        try:
            root = ET.fromstring(raw_xml)  # noqa: S314
        except ET.ParseError as exc:
            raise SearchError(f"arXiv XML inválido: {exc}", provider=self.name) from exc

        ns = {"atom": "http://www.w3.org/2005/Atom"}
        out: list[SearchResult] = []
        for entry in root.findall("atom:entry", ns):
            title = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "")).strip()
            item_url = (entry.findtext("atom:id", "", ns) or "").strip()
            summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "")).strip()
            published = (entry.findtext("atom:published", "", ns) or "").strip()
            year = published[:4] if len(published) >= 4 else ""
            author_els = entry.findall("atom:author/atom:name", ns)
            author_names = [a.text.strip() for a in author_els[:4] if a.text and a.text.strip()]
            authors = ", ".join(author_names)
            if len(author_els) > 4 and authors:
                authors += " et al."
            if title and item_url.startswith(("http://", "https://")):
                out.append(
                    SearchResult(
                        title=title,
                        url=item_url,
                        snippet=summary[:450],
                        full_text=summary,
                        provider=self.name,
                        authors=authors,
                        year=year,
                        venue="arXiv",
                        rigor_tier="preprint",
                        rigor_score=0.80,
                        work_type="preprint",
                        source_type="repository",
                    )
                )
            if len(out) >= max_results:
                break
        return out


def create_search_provider(
    provider_name: str,
    *,
    api_key: str | None = None,
    searxng_url: str = "",
) -> SearchProvider:
    """Instantiate a configured web search provider."""
    clean = provider_name.strip().lower() or "duckduckgo"
    if clean == "duckduckgo":
        return DuckDuckGoProvider()
    if clean == "searxng":
        return SearxngProvider(searxng_url)
    if clean == "brave":
        return BraveSearchProvider(api_key)
    if clean == "tavily":
        return TavilyProvider(api_key)
    raise ValueError(
        tr(
            "Proveedor de búsqueda no soportado: '{name}'. "
            "Usa duckduckgo, searxng, brave o tavily.",
            "Unsupported search provider: '{name}'. Use duckduckgo, searxng, brave, or tavily.",
            name=provider_name,
        )
    )


def search_with_rigor(
    query: str,
    provider: SearchProvider,
    *,
    rigor_level: int = 3,
    max_results: int = 8,
    scholarly_providers: Sequence[SearchProvider] | None = None,
) -> tuple[list[SearchResult], list[str]]:
    """Run web (+ scholarly when rigor >= 4) search, filter by rigor scale, and rank results."""
    profile = get_rigor_profile(rigor_level)
    warnings: list[str] = []
    raw_hits: list[tuple[SearchResult, bool]] = []

    providers_to_run: list[tuple[SearchProvider, bool]] = [(provider, False)]
    if profile.use_scholarly_apis:
        extra = (
            list(scholarly_providers)
            if scholarly_providers is not None
            else [OpenAlexProvider(), ArxivProvider()]
        )
        providers_to_run.extend((sp, True) for sp in extra)

    with ThreadPoolExecutor(max_workers=len(providers_to_run)) as pool:
        future_map = {
            pool.submit(p.search, query, max_results=max_results): (p, is_sch)
            for p, is_sch in providers_to_run
        }
        for fut in as_completed(future_map):
            prov, is_sch = future_map[fut]
            try:
                hits = fut.result()
                raw_hits.extend((item, is_sch) for item in hits)
            except SearchError as exc:
                warnings.append(str(exc))
            except Exception as exc:
                warnings.append(f"{prov.name}: {exc}")

    filtered: list[SearchResult] = []
    seen_urls: set[str] = set()
    for item, is_sch in raw_hits:
        canon = canonicalize_url(item.url)
        if canon in seen_urls:
            continue
        allowed, score, tier = score_source_rigor(
            item.url,
            item.title,
            item.snippet,
            rigor_level=profile.level,
            scholarly_api=is_sch,
            query=query,
            cited_by_count=item.cited_by_count,
            work_type=item.work_type,
            venue=item.venue,
            source_type=item.source_type,
            is_retracted=item.is_retracted,
        )
        if not allowed:
            continue
        seen_urls.add(canon)
        item.rigor_tier = tier
        item.rigor_score = score
        filtered.append(item)

    filtered.sort(
        key=lambda r: (r.rigor_score, r.cited_by_count, bool(r.doi), bool(r.full_text)),
        reverse=True,
    )
    return filtered[:max_results], warnings


def format_search_results_json(results: Sequence[SearchResult]) -> str:
    """Compact JSON representation of search hits returned to tool-calling LLMs."""
    compact = [
        {
            "title": r.title,
            "url": r.url,
            "snippet": r.snippet[:320],
            "provider": r.provider,
            "source_type": rigor_tier_label(r.rigor_tier),
            "rigor_tier": r.rigor_tier,
            "rigor_score": r.rigor_score,
            **({"cited_by_count": r.cited_by_count} if r.cited_by_count else {}),
            **({"authors": r.authors} if r.authors else {}),
            **({"year": r.year} if r.year else {}),
            **({"venue": r.venue} if r.venue else {}),
            **({"doi": r.doi} if r.doi else {}),
        }
        for r in results
    ]
    return json.dumps({"results": compact}, ensure_ascii=False)
