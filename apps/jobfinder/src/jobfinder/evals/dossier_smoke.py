"""Owner-run smoke check of the dossier against the real provider (plan #28, point 3).

Not a scored eval: proves that `max_tool_calls` (via `extra_body`), the returned source list,
`normalize_url` matching and the real cost and timing all work as this plan assumes, before the
registry's generous limits (ADR-0016) are tightened with evidence. Run it by hand, in a terminal
of your own, with a separate low-spend OpenAI project key, against 2-3 real, well-known public
companies (no personal data):

    OPENAI_API_KEY=... uv run python -m jobfinder.evals.dossier_smoke "<Company A>" "<Company B>"

Prints, per company: how many `web_search` calls were actually made, how many results the search
returned versus how many `verify_sources`/`company_name_guard` kept, which facets ended up
filled, the elapsed time and the real cost. Paste this output into the PR2a pull request
description. The key is never printed.
"""

import asyncio
import os
import sys
import time

from jobfinder.config import Settings
from jobfinder.domain.dossiers import company_name_guard, verify_sources
from jobfinder.evals.profile_extraction import EnvSecretReader
from jobfinder.llm.dossier import dossier_synthesis, employer_search
from jobfinder.llm.gateway import BudgetExceeded, LlmError, LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger

KEY_VARIABLE = "OPENAI_API_KEY"
TITLE = "Software Engineer"  # a representative title; a real run uses a matched vacancy's own
FACETS = ("business", "rating", "pros", "cons", "salary_notes", "interview")


def _spent(before: dict[str, float], after: dict[str, float]) -> float:
    return sum(after.get(step, 0.0) - before.get(step, 0.0) for step in after)


async def smoke_one(gateway: LlmGateway, company: str) -> list[str]:
    lines = [f"== {company}"]
    started = time.monotonic()
    before = dict(gateway.cost_by_step)
    try:
        search1 = await employer_search(gateway, company, TITLE, None, request=1)
    except (LlmError, BudgetExceeded) as exc:
        lines.append(f"   request 1 failed: {exc}")
        return lines
    kept1 = company_name_guard(verify_sources(search1.output.results, search1.search_urls), company)
    lines.append(
        f"   request 1: {search1.search_calls} web_search call(s), "
        f"{len(search1.output.results)} result(s) returned, {len(kept1)} kept"
    )
    try:
        dossier = await dossier_synthesis(gateway, kept1)
    except LlmError as exc:
        lines.append(f"   synthesis 1 failed: {exc.reason}")
        return lines
    filled = [facet for facet in FACETS if getattr(dossier, facet)]
    has_salary = dossier.salary_estimate is not None
    lines.append(f"   facets filled: {filled or 'none'}; salary_estimate: {has_salary}")

    if dossier.salary_estimate is None:
        try:
            search2 = await employer_search(gateway, company, None, None, request=2)
            kept2 = company_name_guard(
                verify_sources(search2.output.results, search2.search_urls), company
            )
            lines.append(
                f"   request 2: {search2.search_calls} web_search call(s), "
                f"{len(search2.output.results)} result(s) returned, {len(kept2)} kept"
            )
            dossier2 = await dossier_synthesis(gateway, kept1 + kept2)
            filled2 = [facet for facet in FACETS if getattr(dossier2, facet)]
            lines.append(
                f"   after request 2, facets filled: {filled2 or 'none'}; "
                f"salary_estimate: {dossier2.salary_estimate is not None}"
            )
        except (LlmError, BudgetExceeded) as exc:
            lines.append(f"   request 2 / synthesis 2 failed: {exc}")

    lines.append(
        f"   elapsed: {time.monotonic() - started:.1f}s; "
        f"cost: ${_spent(before, gateway.cost_by_step):.4f}"
    )
    return lines


def main(argv: list[str] | None = None, *, gateway: LlmGateway | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print("usage: python -m jobfinder.evals.dossier_smoke '<Company A>' ['<Company B>' ...]")
        return 2
    if gateway is None:
        if not os.environ.get(KEY_VARIABLE):
            print(f"{KEY_VARIABLE} is not set; see evals/README.md for how to pass the eval key.")
            return 2
        gateway = LlmGateway(
            InMemoryCostLedger(), EnvSecretReader(), Settings().llm_monthly_cap_usd
        )

    async def everything() -> list[str]:
        lines: list[str] = []
        for company in args:
            lines += await smoke_one(gateway, company)
        return lines

    for line in asyncio.run(everything()):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
