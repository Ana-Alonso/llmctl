"""Offline tests for web search, academic rigor scale (1..5), scholarly APIs, and SSRF guard."""

from __future__ import annotations

import io

import pytest

from llmctl import web_search


class _FakeResponse:
    def __init__(
        self,
        body: bytes,
        *,
        status: int = 200,
        content_type: str = "text/html; charset=utf-8",
        url: str = "https://example.org/page",
    ) -> None:
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = {"Content-Type": content_type}
        self._url = url

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def geturl(self) -> str:
        return self._url

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_rigor_scale_domain_scoring_and_filtering() -> None:
    # Level 1 allows almost everything
    ok1, _, tier1 = web_search.score_source_rigor(
        "https://www.reddit.com/r/LocalLLaMA/1", rigor_level=1
    )
    assert ok1 is True
    assert tier1 == "low_trust"

    # Level 3 blocks social/low_trust but allows official docs
    ok3_reddit, _, _ = web_search.score_source_rigor(
        "https://www.reddit.com/r/LocalLLaMA/1", rigor_level=3
    )
    assert ok3_reddit is False
    ok3_docs, sc3, tier3 = web_search.score_source_rigor(
        "https://docs.python.org/3/", rigor_level=3
    )
    assert ok3_docs is True
    assert tier3 == "technical"
    assert sc3 >= 0.8

    # Level 4 rejects generic blogs, allows .edu / peer-reviewed / arxiv
    ok4_blog, _, _ = web_search.score_source_rigor(
        "https://randomblog.example.com/post", rigor_level=4
    )
    assert ok4_blog is False
    ok4_edu, sc4_edu, tier4_edu = web_search.score_source_rigor(
        "https://cs.stanford.edu/paper.pdf", rigor_level=4
    )
    assert ok4_edu is True
    assert tier4_edu == "institutional"
    assert sc4_edu >= 0.9

    # Level 5 (strict-academic) rejects Wikipedia/blogs and accepts Nature/arXiv/.gov
    ok5_wiki, _, _ = web_search.score_source_rigor(
        "https://en.wikipedia.org/wiki/LLM", rigor_level=5
    )
    assert ok5_wiki is False
    ok5_nature, sc5, tier5 = web_search.score_source_rigor(
        "https://www.nature.com/articles/s41586-026-0001", rigor_level=5
    )
    assert ok5_nature is True
    assert tier5 == "peer_reviewed"
    assert sc5 >= 0.95


def test_ssrf_guard_blocks_private_loopback_and_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    for blocked in (
        "http://127.0.0.1:8080/admin",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://[::1]/",
    ):
        with pytest.raises(ValueError):
            web_search.ensure_safe_fetch_url(blocked)

    # DNS resolving to private IP must also be rejected
    monkeypatch.setattr(
        web_search.socket,
        "getaddrinfo",
        lambda *_a, **_k: [(2, 1, 6, "", ("192.168.1.50", 443))],
    )
    with pytest.raises(ValueError):
        web_search.ensure_safe_fetch_url("https://internal.corp.example/page")

    # Public IP passes
    monkeypatch.setattr(
        web_search.socket,
        "getaddrinfo",
        lambda *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )
    assert web_search.ensure_safe_fetch_url("https://example.org/doc") == "https://example.org/doc"


def test_duckduckgo_parser_and_rate_limit_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    sample_html = b"""
    <html><body>
      <div class="result">
        <a class="result__a"
           href="//duckduckgo.com/l/?uddg=https%3A%2F%2Farxiv.org%2Fabs%2F2501.00001">KV Survey</a>
        <a class="result__snippet">A rigorous study on KV cache quantization.</a>
      </div>
    </body></html>
    """
    monkeypatch.setattr(
        web_search.urllib.request, "urlopen", lambda *_a, **_k: _FakeResponse(sample_html)
    )
    prov = web_search.DuckDuckGoProvider()
    hits = prov.search("kv cache quantization")
    assert len(hits) == 1
    assert hits[0].url == "https://arxiv.org/abs/2501.00001"
    assert hits[0].title == "KV Survey"

    # Bot challenge must raise SearchError(rate_limited=True)
    challenge = b"<html><body>Please complete the following challenge CAPTCHA</body></html>"
    monkeypatch.setattr(
        web_search.urllib.request, "urlopen", lambda *_a, **_k: _FakeResponse(challenge)
    )
    with pytest.raises(web_search.SearchError) as exc_info:
        prov.search("test")
    assert exc_info.value.rate_limited is True


def test_openalex_arxiv_searxng_brave_tavily_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    # OpenAlex
    oa_payload = {
        "results": [
            {
                "display_name": "Quantized Attention at Scale",
                "doi": "https://doi.org/10.1000/test.2026",
                "publication_year": 2026,
                "authorships": [{"author": {"display_name": "A. Researcher"}}],
                "primary_location": {"source": {"display_name": "Nature Machine Intelligence"}},
                "abstract_inverted_index": {"Quantization": [0], "reduces": [1], "VRAM.": [2]},
            }
        ]
    }
    monkeypatch.setattr(web_search, "request_json", lambda *_a, **_k: oa_payload)
    oa_hits = web_search.OpenAlexProvider().search("quantized attention")
    assert len(oa_hits) == 1
    assert oa_hits[0].full_text == "Quantization reduces VRAM."
    assert oa_hits[0].authors == "A. Researcher"
    assert oa_hits[0].year == "2026"

    # arXiv
    arxiv_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>https://arxiv.org/abs/2601.12345</id>
        <published>2026-01-15T00:00:00Z</published>
        <title>Flash KV Compression</title>
        <summary>Efficient memory reduction for local inference.</summary>
        <author><name>Jane Doe</name></author>
      </entry>
    </feed>"""
    monkeypatch.setattr(
        web_search.urllib.request, "urlopen", lambda *_a, **_k: _FakeResponse(arxiv_xml)
    )
    ax_hits = web_search.ArxivProvider().search("flash kv")
    assert len(ax_hits) == 1
    assert ax_hits[0].rigor_tier == "preprint"
    assert ax_hits[0].year == "2026"

    # SearXNG / Brave / Tavily
    monkeypatch.setattr(
        web_search,
        "request_json",
        lambda *_a, **_k: {
            "results": [{"title": "T1", "url": "https://nih.gov/a", "content": "ok"}]
        },
    )
    assert len(web_search.SearxngProvider("http://127.0.0.1:8888").search("q")) == 1

    monkeypatch.setattr(
        web_search,
        "request_json",
        lambda *_a, **_k: {
            "web": {"results": [{"title": "B1", "url": "https://ieee.org/1", "description": "d"}]}
        },
    )
    assert len(web_search.BraveSearchProvider("key-123").search("q")) == 1

    monkeypatch.setattr(
        web_search,
        "request_json",
        lambda *_a, **_k: {
            "results": [{"title": "V1", "url": "https://acm.org/1", "content": "full"}]
        },
    )
    tv_hits = web_search.TavilyProvider("key-456").search("q")
    assert len(tv_hits) == 1
    assert tv_hits[0].full_text == "full"


def test_search_with_rigor_triggers_scholarly_and_filters_results() -> None:
    class _StubProvider(web_search.SearchProvider):
        name = "stub"

        def __init__(self, hits: list[web_search.SearchResult]) -> None:
            self._hits = hits

        def search(self, query: str, *, max_results: int = 8) -> list[web_search.SearchResult]:
            return list(self._hits[:max_results])

    web_stub = _StubProvider(
        [
            web_search.SearchResult("Forum Post", "https://reddit.com/r/test/1", "opinion"),
            web_search.SearchResult("MIT Paper", "https://mit.edu/research/2026", "empirical"),
        ]
    )
    sch_stub = _StubProvider(
        [
            web_search.SearchResult(
                "DOI Study",
                "https://doi.org/10.1000/abc",
                "peer reviewed",
                provider="openalex",
                doi="https://doi.org/10.1000/abc",
            )
        ]
    )
    hits, warnings = web_search.search_with_rigor(
        "llm quantization", web_stub, rigor_level=5, scholarly_providers=[sch_stub]
    )
    assert warnings == []
    urls = [h.url for h in hits]
    assert "https://reddit.com/r/test/1" not in urls
    assert "https://doi.org/10.1000/abc" in urls
    assert "https://mit.edu/research/2026" in urls


def test_extract_readable_html_and_fetch_page(monkeypatch: pytest.MonkeyPatch) -> None:
    html_doc = (
        "<html><head><title>Spec Doc</title><style>body{color:red}</style></head>"
        "<body><nav>Menu</nav><main><h1>Overview</h1><p>Useful technical content.</p>"
        "<script>alert(1)</script></main><footer>Copyright</footer></body></html>"
    )
    title, text = web_search.extract_readable_html(html_doc)
    assert title == "Spec Doc"
    assert "Useful technical content." in text
    assert "alert(1)" not in text
    assert "Menu" not in text

    monkeypatch.setattr(
        web_search.socket,
        "getaddrinfo",
        lambda *_a, **_k: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr(
        web_search.urllib.request,
        "urlopen",
        lambda *_a, **_k: _FakeResponse(html_doc.encode("utf-8"), url="https://example.org/spec"),
    )
    page = web_search.fetch_and_extract_page("https://example.org/spec")
    assert page.error == ""
    assert page.title == "Spec Doc"
    assert page.word_count >= 3


def test_honest_source_types_openalex_metadata_and_anti_hyper_specificity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # OpenAlex distinguishes Peer-reviewed, Working paper (NBER), Repo/Book & drops retracted
    oa_payload = {
        "results": [
            {
                "display_name": "Retracted Fake Climate Paper",
                "doi": "https://doi.org/10.1000/retracted",
                "type": "article",
                "is_retracted": True,
                "cited_by_count": 500,
                "primary_location": {
                    "source": {"display_name": "Nature Climate Change", "type": "journal"}
                },
            },
            {
                "display_name": "NBER Economic Impacts of Warming",
                "doi": "https://doi.org/10.3386/w31000",
                "type": "preprint",
                "cited_by_count": 40,
                "primary_location": {
                    "landing_page_url": "https://www.nber.org/papers/w31000",
                    "source": {"display_name": "NBER Working Paper Series", "type": "repository"},
                },
            },
            {
                "display_name": "Climate Handbook Ebook",
                "doi": "https://doi.org/10.1000/book1",
                "type": "book",
                "cited_by_count": 12,
                "primary_location": {
                    "source": {"display_name": "University Repository", "type": "ebook platform"}
                },
            },
            {
                "display_name": "Global Warming Systematic Review",
                "doi": "https://doi.org/10.1000/globalrev",
                "type": "review",
                "cited_by_count": 850,
                "primary_location": {
                    "source": {"display_name": "Nature Climate Change", "type": "journal"}
                },
            },
        ]
    }
    monkeypatch.setattr(web_search, "request_json", lambda *_a, **_k: oa_payload)
    hits = web_search.OpenAlexProvider().search("calentamiento global", max_results=10)
    by_title = {h.title: h for h in hits}
    assert "Retracted Fake Climate Paper" not in by_title
    assert by_title["NBER Economic Impacts of Warming"].rigor_tier == "preprint"
    assert by_title["Climate Handbook Ebook"].rigor_tier == "repository_book"
    assert by_title["Global Warming Systematic Review"].rigor_tier == "peer_reviewed"
    assert by_title["Global Warming Systematic Review"].cited_by_count == 850

    # Broad query must rank Global Synthesis / Review well above a narrow local case study
    _, global_score, _ = web_search.score_source_rigor(
        "https://nature.com/articles/global-warming-review",
        title="Global Warming Trends: A Systematic Review",
        rigor_level=5,
        query="calentamiento global",
        cited_by_count=850,
        work_type="review",
    )
    _, local_score, _ = web_search.score_source_rigor(
        "https://nature.com/articles/local-county-case",
        title="Temperature effects on farmers in Smallville County: a case study",
        rigor_level=5,
        query="calentamiento global",
        cited_by_count=5,
        work_type="article",
    )
    assert global_score > local_score + 0.15

    # When the user explicitly asks for a county case study, do not penalize
    _, explicit_local_score, _ = web_search.score_source_rigor(
        "https://nature.com/articles/local-county-case",
        title="Temperature effects on farmers in Smallville County: a case study",
        rigor_level=5,
        query="warming county case study",
        cited_by_count=5,
        work_type="article",
    )
    assert explicit_local_score > local_score
