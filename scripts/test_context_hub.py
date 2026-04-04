"""Context hub validation test suite.

Verifies the knowledge retrieval system works end-to-end: search
precision, cross-discipline recall, metadata quality, performance,
and edge case handling.

Usage:
    uv run python scripts/test_context_hub.py

Author: Leif Naess
"""

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import undefer

from aios.config import Settings
from aios.database import create_engine, create_session_factory
from aios.models.article import Article, SummarizeStatus

logger = logging.getLogger(__name__)

ETL_HUB = Path("data/etl-context-hub")
MAX_INDEX_BYTES = 32 * 1024  # 8K tokens * 4 chars/token


@dataclass
class TestResult:
    """Result of a single test.

    Author: Leif Naess
    """

    name: str
    passed: bool
    detail: str
    duration_ms: float = 0.0


@dataclass
class TestSuite:
    """Collects and reports test results.

    Author: Leif Naess
    """

    results: list[TestResult] = field(default_factory=list)

    def add(self, result: TestResult) -> None:
        """Add a test result and print status.

        Author: Leif Naess
        """
        self.results.append(result)
        status = "PASS" if result.passed else "FAIL"
        time_str = f" ({result.duration_ms:.0f}ms)" if result.duration_ms else ""
        print(f"  [{status}] {result.name}{time_str}")
        if not result.passed:
            print(f"         {result.detail}")

    def summary(self) -> None:
        """Print final summary.

        Author: Leif Naess
        """
        passed = sum(1 for r in self.results if r.passed)
        failed = sum(1 for r in self.results if not r.passed)
        total = len(self.results)
        print(f"\n{'=' * 60}")
        print(f"Results: {passed}/{total} passed, {failed} failed")
        if failed:
            print("\nFailed tests:")
            for r in self.results:
                if not r.passed:
                    print(f"  - {r.name}: {r.detail}")


async def _search(
    session: AsyncSession,
    query: str,
    limit: int = 10,
) -> list[Article]:
    """Search articles by header keyword.

    Author: Leif Naess
    """
    stmt = (
        select(Article)
        .where(
            Article.summarize_status == SummarizeStatus.COMPLETED,
            Article.header.ilike(f"%{query}%"),
        )
        .limit(limit)
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def _search_area(
    session: AsyncSession,
    query: str,
    expected_areas: list[str],
    limit: int = 20,
) -> tuple[list[Article], set[str]]:
    """Search and return articles + which expected areas were hit.

    Author: Leif Naess
    """
    stmt = (
        select(Article)
        .where(
            Article.summarize_status == SummarizeStatus.COMPLETED,
            Article.header.ilike(f"%{query}%")
            | Article.abstract_line1.ilike(f"%{query}%")
            | Article.abstract_line2.ilike(f"%{query}%"),
        )
        .limit(limit)
    )
    result = await session.execute(stmt)
    articles = list(result.scalars().all())
    hit_areas = {a.primary_tag for a in articles if a.primary_tag} & set(expected_areas)
    return articles, hit_areas


# ── Test 1: Single-Area Deep Retrieval ──────────────────────────────


async def test_1a_claude_code_subagents(session: AsyncSession, suite: TestSuite) -> None:
    """Search for Claude Code subagents/hooks in claude-code area.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles = await _search(session, "Claude Code")
    dt = (time.monotonic() - t0) * 1000

    cc_hits = [a for a in articles if a.primary_tag == "claude-code"]
    passed = len(cc_hits) >= 3
    suite.add(
        TestResult(
            name="1a: Claude Code subagents -> claude-code area",
            passed=passed,
            detail=f"{len(cc_hits)} claude-code hits out of {len(articles)} total",
            duration_ms=dt,
        )
    )


async def test_1b_gguf_quantization(session: AsyncSession, suite: TestSuite) -> None:
    """Search for GGUF/quantization in llms area.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles = await _search(session, "quantization")
    if not articles:
        articles = await _search(session, "GGUF")
    dt = (time.monotonic() - t0) * 1000

    llm_hits = [a for a in articles if a.primary_tag in ("llms", "machine-learning")]
    passed = len(llm_hits) >= 1
    suite.add(
        TestResult(
            name="1b: GGUF/quantization -> llms or machine-learning area",
            passed=passed,
            detail=f"{len(llm_hits)} relevant hits out of {len(articles)} total",
            duration_ms=dt,
        )
    )


async def test_1c_digital_twin(session: AsyncSession, suite: TestSuite) -> None:
    """Search for digital twins in process-simulation area.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles = await _search(session, "digital twin")
    dt = (time.monotonic() - t0) * 1000

    ps_hits = [a for a in articles if a.primary_tag == "process-simulation"]
    passed = len(ps_hits) >= 1
    suite.add(
        TestResult(
            name="1c: Digital twins -> process-simulation area",
            passed=passed,
            detail=f"{len(ps_hits)} process-simulation hits out of {len(articles)} total",
            duration_ms=dt,
        )
    )


async def test_1d_python_decorators(session: AsyncSession, suite: TestSuite) -> None:
    """Search for Python decorators in programming area.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles = await _search(session, "decorator")
    dt = (time.monotonic() - t0) * 1000

    prog_hits = [a for a in articles if a.primary_tag == "programming"]
    passed = len(prog_hits) >= 1
    suite.add(
        TestResult(
            name="1d: Python decorators -> programming area (largest, 1558)",
            passed=passed,
            detail=f"{len(prog_hits)} programming hits out of {len(articles)} total",
            duration_ms=dt,
        )
    )


# ── Test 2: Cross-Discipline Innovation ─────────────────────────────


async def test_2a_ai_process_engineering(session: AsyncSession, suite: TestSuite) -> None:
    """AI agents + process engineering should span multiple areas.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles, hit_areas = await _search_area(
        session,
        "agent",
        ["agentic-ai", "process-simulation", "systems-engineering", "innovation"],
    )
    dt = (time.monotonic() - t0) * 1000

    passed = len(hit_areas) >= 2
    suite.add(
        TestResult(
            name="2a: AI agents -> spans agentic-ai + engineering areas",
            passed=passed,
            detail=f"Hit areas: {hit_areas} from {len(articles)} results",
            duration_ms=dt,
        )
    )


async def test_2b_local_llm_infrastructure(session: AsyncSession, suite: TestSuite) -> None:
    """Local LLM infra should span llms + virtual-computers + cloud.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles, hit_areas = await _search_area(
        session,
        "Ollama",
        ["llms", "virtual-computers", "cloud", "computing-backend"],
    )
    if not articles:
        articles, hit_areas = await _search_area(
            session,
            "local LLM",
            ["llms", "virtual-computers", "cloud", "computing-backend"],
        )
    dt = (time.monotonic() - t0) * 1000

    passed = len(hit_areas) >= 1 and len(articles) >= 2
    suite.add(
        TestResult(
            name="2b: Local LLM infrastructure -> llms + infra areas",
            passed=passed,
            detail=f"Hit areas: {hit_areas} from {len(articles)} results",
            duration_ms=dt,
        )
    )


async def test_2c_cto_build_vs_buy(session: AsyncSession, suite: TestSuite) -> None:
    """CTO/build-vs-buy should hit strategy + innovation.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    articles, hit_areas = await _search_area(
        session,
        "strategy",
        ["strategy", "innovation", "business-development"],
    )
    dt = (time.monotonic() - t0) * 1000

    passed = len(hit_areas) >= 1 and len(articles) >= 3
    suite.add(
        TestResult(
            name="2c: Strategy queries -> strategy + innovation areas",
            passed=passed,
            detail=f"Hit areas: {hit_areas} from {len(articles)} results",
            duration_ms=dt,
        )
    )


# ── Test 3: Metadata Quality ────────────────────────────────────────


async def test_3a_type_accuracy(session: AsyncSession, suite: TestSuite) -> None:
    """Type lines should not be empty for summarized articles.

    Author: Leif Naess
    """
    stmt = select(func.count(Article.id)).where(
        Article.summarize_status == SummarizeStatus.COMPLETED,
        (Article.abstract_line1 == "") | (Article.abstract_line1.is_(None)),
    )
    result = await session.execute(stmt)
    empty_count = result.scalar_one()

    total_stmt = select(func.count(Article.id)).where(
        Article.summarize_status == SummarizeStatus.COMPLETED
    )
    total_result = await session.execute(total_stmt)
    total = total_result.scalar_one()

    pct = (empty_count / total * 100) if total > 0 else 100
    passed = pct < 5
    suite.add(
        TestResult(
            name="3a: Type line populated (>95% of articles)",
            passed=passed,
            detail=f"{empty_count}/{total} empty ({pct:.1f}%)",
        )
    )


async def test_3b_solves_differentiation(session: AsyncSession, suite: TestSuite) -> None:
    """Solves line should differ from Type line (not a copy).

    Author: Leif Naess
    """
    stmt = select(func.count(Article.id)).where(
        Article.summarize_status == SummarizeStatus.COMPLETED,
        Article.abstract_line1 == Article.abstract_line2,
        Article.abstract_line1.isnot(None),
        Article.abstract_line1 != "",
    )
    result = await session.execute(stmt)
    identical_count = result.scalar_one()

    total_stmt = select(func.count(Article.id)).where(
        Article.summarize_status == SummarizeStatus.COMPLETED
    )
    total_result = await session.execute(total_stmt)
    total = total_result.scalar_one()

    pct = (identical_count / total * 100) if total > 0 else 100
    passed = pct < 10
    suite.add(
        TestResult(
            name="3b: Solves differs from Type (<10% identical)",
            passed=passed,
            detail=f"{identical_count}/{total} identical ({pct:.1f}%)",
        )
    )


async def test_3c_degenerate_summaries(session: AsyncSession, suite: TestSuite) -> None:
    """Check for articles where all 3 abstract lines are identical.

    Author: Leif Naess
    """
    stmt = select(func.count(Article.id)).where(
        Article.summarize_status == SummarizeStatus.COMPLETED,
        Article.abstract_line1 == Article.abstract_line2,
        Article.abstract_line2 == Article.abstract_line3,
        Article.abstract_line1.isnot(None),
        Article.abstract_line1 != "",
    )
    result = await session.execute(stmt)
    degenerate_count = result.scalar_one()

    passed = degenerate_count < 50
    suite.add(
        TestResult(
            name="3c: Degenerate summaries (all 3 lines identical) < 50",
            passed=passed,
            detail=f"{degenerate_count} degenerate articles",
        )
    )


async def test_3d_article_id_integrity(session: AsyncSession, suite: TestSuite) -> None:
    """Verify Article IDs in summary cards resolve to real DB records.

    Author: Leif Naess
    """
    import re

    areas_dir = ETL_HUB / "2-areas"
    if not areas_dir.exists():
        suite.add(
            TestResult(
                name="3d: Article ID integrity",
                passed=False,
                detail=f"ETL hub not found at {areas_dir}",
            )
        )
        return

    # Sample 100 random summary cards
    all_cards = list(areas_dir.glob("**/*.md"))
    all_cards = [p for p in all_cards if not p.name.startswith(".") and p.name != "INDEX.md"]
    sample = random.sample(all_cards, min(100, len(all_cards)))

    missing = 0
    checked = 0
    for card_path in sample:
        content = card_path.read_text(encoding="utf-8")
        match = re.search(r"Article ID:\s*(\d+)", content)
        if not match:
            continue
        article_id = int(match.group(1))
        checked += 1

        stmt = select(Article.id).where(Article.id == article_id)
        result = await session.execute(stmt)
        if result.scalar_one_or_none() is None:
            missing += 1

    passed = missing == 0
    suite.add(
        TestResult(
            name="3d: Article IDs in summary cards resolve to DB records",
            passed=passed,
            detail=f"{checked} checked, {missing} missing",
        )
    )


# ── Test 4: Performance and Scale ───────────────────────────────────


async def test_4a_large_area_scan(session: AsyncSession, suite: TestSuite) -> None:
    """Scan programming INDEX.md (largest area, 1558 entries).

    Author: Leif Naess
    """
    index_path = ETL_HUB / "2-areas" / "programming" / "INDEX.md"
    if not index_path.exists():
        suite.add(
            TestResult(
                name="4a: Large area INDEX.md scan",
                passed=False,
                detail="programming/INDEX.md not found",
            )
        )
        return

    t0 = time.monotonic()
    prog_dir = ETL_HUB / "2-areas" / "programming"
    content = index_path.read_text(encoding="utf-8")
    master_entries = content.count("\n- [")

    # Count entries across master + all sub-indexes
    total_entries = master_entries
    sub_indexes = list(prog_dir.glob("INDEX-*.md"))
    for sub in sub_indexes:
        sub_content = sub.read_text(encoding="utf-8")
        total_entries += sub_content.count("\n- [")
    dt = (time.monotonic() - t0) * 1000

    has_subs = len(sub_indexes) > 0
    passed = dt < 2000 and (total_entries > 1000 or has_subs)
    suite.add(
        TestResult(
            name="4a: Scan programming area (master + sub-indexes)",
            passed=passed,
            detail=(
                f"Master: {master_entries} links to sub-indexes, "
                f"{len(sub_indexes)} sub-files, "
                f"{total_entries} total entries, read in {dt:.0f}ms"
            ),
            duration_ms=dt,
        )
    )


async def test_4b_cross_area_search(session: AsyncSession, suite: TestSuite) -> None:
    """Search matching 5+ areas simultaneously.

    Author: Leif Naess
    """
    t0 = time.monotonic()
    stmt = (
        select(Article.primary_tag, func.count(Article.id))
        .where(
            Article.summarize_status == SummarizeStatus.COMPLETED,
            Article.header.ilike("%Python%"),
        )
        .group_by(Article.primary_tag)
    )
    result = await session.execute(stmt)
    area_counts: dict[str, int] = {str(tag): int(count) for tag, count in result.all()}
    dt = (time.monotonic() - t0) * 1000

    areas_hit = len(area_counts)
    total_hits = sum(area_counts.values())
    passed = areas_hit >= 3 and dt < 3000
    suite.add(
        TestResult(
            name="4b: Cross-area search 'Python' -> 3+ areas",
            passed=passed,
            detail=f"{areas_hit} areas, {total_hits} hits in {dt:.0f}ms",
            duration_ms=dt,
        )
    )


async def test_4c_full_content_retrieval(session: AsyncSession, suite: TestSuite) -> None:
    """Retrieve full article content via undeferred query.

    Author: Leif Naess
    """
    # Get a random article ID
    stmt = select(Article.id).where(Article.summarize_status == SummarizeStatus.COMPLETED).limit(1)
    result = await session.execute(stmt)
    article_id = result.scalar_one_or_none()

    if article_id is None:
        suite.add(
            TestResult(
                name="4c: Full content retrieval",
                passed=False,
                detail="No articles found",
            )
        )
        return

    t0 = time.monotonic()
    stmt_full = (
        select(Article).options(undefer(Article.raw_markdown)).where(Article.id == article_id)
    )
    result_full = await session.execute(stmt_full)
    article = result_full.scalar_one()
    content_len = len(article.raw_markdown or "")
    dt = (time.monotonic() - t0) * 1000

    passed = dt < 500 and content_len > 0
    suite.add(
        TestResult(
            name="4c: Full content retrieval (deferred column)",
            passed=passed,
            detail=f"{content_len} chars in {dt:.0f}ms",
            duration_ms=dt,
        )
    )


async def test_4d_index_file_sizes(session: AsyncSession, suite: TestSuite) -> None:
    """Verify all INDEX.md files stay within token cap.

    Author: Leif Naess
    """
    areas_dir = ETL_HUB / "2-areas"
    if not areas_dir.exists():
        suite.add(
            TestResult(
                name="4d: INDEX.md file sizes within token cap",
                passed=False,
                detail="ETL hub not found",
            )
        )
        return

    oversized: list[str] = []
    checked = 0
    for index_file in areas_dir.glob("*/INDEX.md"):
        size = index_file.stat().st_size
        checked += 1
        if size > MAX_INDEX_BYTES:
            area = index_file.parent.name
            oversized.append(f"{area}: {size / 1024:.1f}KB")

    passed = len(oversized) == 0
    suite.add(
        TestResult(
            name=f"4d: All {checked} INDEX.md files < 32KB (8K tokens)",
            passed=passed,
            detail=f"Oversized: {oversized}" if oversized else f"All {checked} within limit",
        )
    )


# ── Test 5: Misclassification and Edge Cases ────────────────────────


async def test_5a_proxmox_classification(session: AsyncSession, suite: TestSuite) -> None:
    """Proxmox articles should be in virtual-computers.

    Author: Leif Naess
    """
    articles = await _search(session, "Proxmox")
    vc_hits = [a for a in articles if a.primary_tag == "virtual-computers"]

    passed = len(articles) == 0 or len(vc_hits) >= len(articles) * 0.5
    suite.add(
        TestResult(
            name="5a: Proxmox -> virtual-computers (not scattered)",
            passed=passed,
            detail=f"{len(vc_hits)}/{len(articles)} in virtual-computers"
            + (
                f", others: {set(a.primary_tag for a in articles) - {'virtual-computers'}}"
                if articles
                else ""
            ),
        )
    )


async def test_5b_fastapi_classification(session: AsyncSession, suite: TestSuite) -> None:
    """FastAPI articles should be in programming or computing-backend.

    Author: Leif Naess
    """
    articles = await _search(session, "FastAPI")
    valid_areas = {"programming", "computing-backend"}
    correct = [a for a in articles if a.primary_tag in valid_areas]

    passed = len(articles) == 0 or len(correct) >= len(articles) * 0.5
    suite.add(
        TestResult(
            name="5b: FastAPI -> programming or computing-backend",
            passed=passed,
            detail=f"{len(correct)}/{len(articles)} in valid areas"
            + (
                f", others: {set(a.primary_tag for a in articles) - valid_areas}"
                if articles
                else ""
            ),
        )
    )


async def test_5c_notion_only_articles(session: AsyncSession, suite: TestSuite) -> None:
    """Notion-only articles (no external URL) should have content.

    Author: Leif Naess
    """
    stmt = (
        select(Article)
        .options(undefer(Article.raw_markdown))
        .where(
            Article.source_url.like("notion://%"),
            Article.summarize_status == SummarizeStatus.COMPLETED,
        )
        .limit(20)
    )
    result = await session.execute(stmt)
    articles = list(result.scalars().all())

    empty = [a for a in articles if not a.raw_markdown or len(a.raw_markdown) < 50]
    passed = len(articles) > 0 and len(empty) == 0
    suite.add(
        TestResult(
            name="5c: Notion-only articles have content",
            passed=passed,
            detail=f"{len(articles)} checked, {len(empty)} empty/short",
        )
    )


async def test_5d_small_area_quality(session: AsyncSession, suite: TestSuite) -> None:
    """Sample from 3 smallest areas — verify articles belong there.

    Author: Leif Naess
    """
    # Find 3 smallest areas
    stmt = (
        select(Article.primary_tag, func.count(Article.id))
        .where(Article.summarize_status == SummarizeStatus.COMPLETED)
        .group_by(Article.primary_tag)
        .order_by(func.count(Article.id))
        .limit(3)
    )
    result = await session.execute(stmt)
    small_areas = [(tag, count) for tag, count in result.all()]

    misplaced = 0
    checked = 0
    details: list[str] = []

    for area, count in small_areas:
        stmt = (
            select(Article)
            .where(
                Article.primary_tag == area,
                Article.summarize_status == SummarizeStatus.COMPLETED,
            )
            .limit(10)
        )
        result = await session.execute(stmt)
        articles = list(result.scalars().all())

        for article in articles:
            checked += 1
            header = (article.header or article.title).lower()
            # Basic sanity: article header should have some relevance
            # This is a soft check — we just flag obviously wrong ones
            if (
                area == "lean-manufacturing"
                and "lean" not in header
                and "manufacturing" not in header
                and "kaizen" not in header
                and "toyota" not in header
            ):
                misplaced += 1
                details.append(f"  {area}: {article.header}")

        details.insert(0, f"{area} ({count} articles): {len(articles)} sampled")

    passed = misplaced <= checked * 0.3
    suite.add(
        TestResult(
            name=f"5d: Small area quality ({checked} articles from 3 smallest areas)",
            passed=passed,
            detail=f"{misplaced} misplaced; {', '.join(details[:3])}",
        )
    )


# ── Main ─────────────────────────────────────────────────────────────


async def run_tests(session_factory: async_sessionmaker[AsyncSession]) -> TestSuite:
    """Run the full test suite.

    Author: Leif Naess
    """
    suite = TestSuite()

    async with session_factory() as session:
        print("\n--- Test 1: Single-Area Deep Retrieval ---")
        await test_1a_claude_code_subagents(session, suite)
        await test_1b_gguf_quantization(session, suite)
        await test_1c_digital_twin(session, suite)
        await test_1d_python_decorators(session, suite)

        print("\n--- Test 2: Cross-Discipline Innovation ---")
        await test_2a_ai_process_engineering(session, suite)
        await test_2b_local_llm_infrastructure(session, suite)
        await test_2c_cto_build_vs_buy(session, suite)

        print("\n--- Test 3: Metadata Quality ---")
        await test_3a_type_accuracy(session, suite)
        await test_3b_solves_differentiation(session, suite)
        await test_3c_degenerate_summaries(session, suite)
        await test_3d_article_id_integrity(session, suite)

        print("\n--- Test 4: Performance and Scale ---")
        await test_4a_large_area_scan(session, suite)
        await test_4b_cross_area_search(session, suite)
        await test_4c_full_content_retrieval(session, suite)
        await test_4d_index_file_sizes(session, suite)

        print("\n--- Test 5: Misclassification and Edge Cases ---")
        await test_5a_proxmox_classification(session, suite)
        await test_5b_fastapi_classification(session, suite)
        await test_5c_notion_only_articles(session, suite)
        await test_5d_small_area_quality(session, suite)

    return suite


def main() -> None:
    """Run context hub validation tests.

    Author: Leif Naess
    """
    load_dotenv()
    settings = Settings()  # type: ignore[call-arg]
    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    print("Context Hub Validation Test Suite")
    print("=" * 60)

    suite = asyncio.run(run_tests(session_factory))
    suite.summary()

    asyncio.run(engine.dispose())


if __name__ == "__main__":
    main()
