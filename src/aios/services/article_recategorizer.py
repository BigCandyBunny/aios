"""Article re-categorizer — assign articles to context hub areas.

Uses Ollama qwen3:8b to classify articles into the 23 context hub
areas based on title and abstract.

Author: Leif Naess
"""

import logging
import re
from collections.abc import Awaitable, Callable

from aios.models.article import Article
from aios.services.model_router import ModelRouter, TaskType
from aios.services.ollama import OllamaError

logger = logging.getLogger(__name__)

AREAS: dict[str, str] = {
    "agentic-ai": "Autonomous AI agents, tool use, planning, multi-agent systems",
    "business-clusters": "Regional business ecosystems, cluster development",
    "business-development": "Growth opportunities, partnerships, market expansion",
    "business-mergers": "Mergers, acquisitions, due diligence, integration",
    "career": "Career growth, hiring, management, professional development",
    "change-management": "Organizational transformation, stakeholder alignment",
    "claude-code": "Anthropic Claude Code CLI, workflows, configuration",
    "cloud": "Cloud platforms, services, deployment patterns, cost optimization",
    "computing-backend": "Server infrastructure, APIs, databases, backend architecture",
    "customers": "Customer relationships, needs analysis, engagement",
    "industry-academia": "Collaborative research, knowledge transfer, education",
    "innovation": "New ideas, emerging technologies, creative problem-solving",
    "knowledge-scout": "Information gathering, research methodology, intelligence",
    "lean-manufacturing": "Waste reduction, continuous improvement, operational excellence",
    "llms": "Large language models, architecture, prompting, fine-tuning",
    "machine-learning": "ML models, training pipelines, evaluation, deployment",
    "process-equipment": "Design, selection, specification of industrial equipment",
    "process-simulation": "Computational modeling of process operations",
    "process-synthesis": "Design and optimization of chemical/industrial processes",
    "programming": "Software development, languages, tooling, architecture",
    "strategy": "Long-term planning, competitive analysis, organizational direction",
    "systems-engineering": "Integrated system design, requirements, lifecycle engineering",
    "virtual-computers": "Virtual machines, Proxmox, containerization, compute",
}

VALID_AREAS = frozenset(AREAS.keys())

SYSTEM_PROMPT = (
    "You are a librarian categorizing articles into a knowledge base.\n"
    "Given an article summary inside <article> tags, output EXACTLY ONE line:\n"
    "the area name from the list below that best fits the article.\n\n"
    "Areas:\n"
    + "\n".join(f"- {name}: {desc}" for name, desc in sorted(AREAS.items()))
    + "\n\nOutput ONLY the area name, nothing else. No explanation, no punctuation."
)


def _parse_area(raw: str) -> str | None:
    """Parse the LLM response into a valid area name.

    Author: Leif Naess

    Args:
        raw: Raw LLM response text.

    Returns:
        Valid area name, or None when the response names no known area
        (including an empty response) — the caller counts that as a failure
        rather than filing the article under a default.
    """
    cleaned = raw.strip().lower().strip('"').strip("'")
    # Remove any markdown or prefix
    cleaned = re.sub(r"^[-*•]\s*", "", cleaned)
    cleaned = re.sub(r"^area:\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip()

    if cleaned in VALID_AREAS:
        return cleaned

    # Fuzzy: check if any area name is contained in the response
    for area in VALID_AREAS:
        if area in cleaned:
            return area

    return None


def _build_prompt(article: Article) -> str:
    """Build the user prompt for area classification.

    Author: Leif Naess

    Args:
        article: Article with summarization data.

    Returns:
        User prompt string.
    """
    header = article.header or article.title
    line1 = article.abstract_line1 or ""
    line2 = article.abstract_line2 or ""
    line3 = article.abstract_line3 or ""

    return f"<article>\nTitle: {header}\n{line1}\n{line2}\n{line3}\n</article>"


OnResultCallback = Callable[[int, str], Awaitable[None]]


async def recategorize_article(router: ModelRouter, article: Article) -> str | None:
    """Classify a single article into a context hub area.

    Author: Leif Naess

    Args:
        router: ModelRouter instance.
        article: Article with summarization data.

    Returns:
        Area name, or None when the model named no known area.

    Raises:
        OllamaError: If Ollama is unavailable.
    """
    prompt = _build_prompt(article)
    messages = [{"role": "user", "content": prompt}]

    result = await router.complete(
        task_type=TaskType.SUMMARIZE,
        messages=messages,
        system=SYSTEM_PROMPT,
        max_tokens=50,
        allow_fallback=False,
        think=False,
    )

    return _parse_area(result.text)


async def batch_recategorize(
    router: ModelRouter,
    articles: list[Article],
    on_result: OnResultCallback | None = None,
) -> tuple[int, int]:
    """Re-categorize a batch of articles.

    Author: Leif Naess

    Args:
        router: ModelRouter instance.
        articles: Articles to re-categorize.
        on_result: Optional async callback(article_id, area) per result.

    Returns:
        Tuple of (successes, failures).

    Raises:
        OllamaError: If Ollama becomes unavailable mid-batch.
    """
    successes = 0
    failures = 0

    for i, article in enumerate(articles, start=1):
        try:
            area = await recategorize_article(router, article)

            if i % 100 == 0 or i == len(articles):
                print(f"  [{i}/{len(articles)}] processed")

            if area is None:
                logger.warning("Article %d: model response named no area", article.id)
                failures += 1
                continue

            successes += 1
            if on_result is not None:
                await on_result(article.id, area)

        except OllamaError:
            logger.error(
                "Ollama unavailable at article %d/%d. Halting.",
                i,
                len(articles),
            )
            raise
        except Exception:
            logger.exception("Error recategorizing article %d", article.id)
            failures += 1

    return successes, failures
