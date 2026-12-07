"""Owner-run smoke check of the dossier against the real provider (plan #28, point 3).

Not a scored eval: calls the real `research_company` (never a re-implementation of it) to prove
that `max_tool_calls` (via `extra_body`), the returned source list, `normalize_url` matching and
the real cost and timing all work as this plan assumes, before the registry's generous limits
(ADR-0016) are tightened with evidence. Run it by hand, in a terminal of your own, with a separate
low-spend OpenAI project key, against 2-3 real, well-known public companies (no personal data):

    OPENAI_API_KEY=... uv run python -m jobfinder.evals.dossier_smoke \\
        [--title TITLE] [--location LOCATION] "<Company A>" ["<Company B>" ...]

`--title` and `--location` default to "Software Engineer" and "Spain"; a real run uses a matched
vacancy's own title and location text instead. Prints, per company and per request: how many
`web_search` calls were actually made, how many source urls the search returned, how many results
it reported versus how many `verify_sources`/`company_name_guard` dropped and kept, how many facts
synthesis produced versus how many `verify_dossier` kept, whether a `salary_estimate` survived,
plus the elapsed time and the real cost. `research_company`'s own optional `trace` parameter
supplies all of this: this command never re-derives it by calling
`employer_search`/`dossier_synthesis` itself. Paste the output into the pull request description.
The key is never printed.
"""

import asyncio
import os
import sys
import time

from jobfinder.config import Settings
from jobfinder.evals.profile_extraction import EnvSecretReader
from jobfinder.llm.dossier import RequestTrace, ResearchTrace, SearchAttempt, research_company
from jobfinder.llm.gateway import BudgetExceeded, LlmError, LlmGateway
from jobfinder.storage.ledger import InMemoryCostLedger

KEY_VARIABLE = "OPENAI_API_KEY"
DEFAULT_TITLE = "Software Engineer"
DEFAULT_LOCATION = "Spain"
FACETS = ("business", "rating", "pros", "cons", "salary_notes", "interview")


def _parse_args(args: list[str]) -> tuple[str, str, list[str]]:
    title, location = DEFAULT_TITLE, DEFAULT_LOCATION
    companies: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--title" and i + 1 < len(args):
            title, i = args[i + 1], i + 2
        elif args[i] == "--location" and i + 1 < len(args):
            location, i = args[i + 1], i + 2
        else:
            companies.append(args[i])
            i += 1
    return title, location, companies


def _spent(before: dict[str, float], after: dict[str, float]) -> float:
    return sum(after.get(step, 0.0) - before.get(step, 0.0) for step in after)


def _attempt_line(request: int, n: int, a: SearchAttempt) -> str:
    what = f"failed ({a.reason})" if a.failed else f"{a.search_calls} search(es)"
    return f"   request {request} attempt {n}: {what}, {a.model_requests} model request(s)"


def _request_lines(r: RequestTrace) -> list[str]:
    head: list[str] = []
    if len(r.attempts) > 1:
        first = r.attempts[0]
        how = f"failed ({first.reason})" if first.failed else f"made {first.search_calls} searches"
        head.append(f"   request {r.request}: retried, attempt 1 {how}")
    head += [_attempt_line(r.request, n, a) for n, a in enumerate(r.attempts, start=1)]
    if r.attempts and all(a.failed for a in r.attempts):
        return head  # nothing came back to summarise
    summary = (
        f"   request {r.request}: {r.search_calls} web_search call(s), {r.source_urls} source "
        f"url(s), {r.results_reported} result(s) reported, {r.dropped_unverified} dropped "
        f"(unverified url), {r.dropped_name_guard} dropped (name guard), {r.results_kept} kept"
    )
    lines = [*head, summary]
    if r.synthesis_skipped:
        lines.append("      synthesis skipped: nothing left to synthesize from")
    else:
        lines.append(
            f"      facts: {r.facts_before_verify} produced, {r.facts_after_verify} kept after "
            f"verify_dossier; salary_estimate: {r.salary_before_verify} before, "
            f"{r.salary_after_verify} after"
        )
    return lines


async def smoke_one(gateway: LlmGateway, company: str, title: str, location: str) -> list[str]:
    lines = [f"== {company}"]
    started = time.monotonic()
    before = dict(gateway.cost_by_step)
    trace = ResearchTrace()
    try:
        dossier = await research_company(
            gateway, company, title, location, salary_known=False, trace=trace
        )
    except (LlmError, BudgetExceeded) as exc:
        for r in trace.requests:
            lines += _request_lines(r)
        lines.append(f"   failed: {exc}")
        lines.append(_timing_line(started, before, gateway))
        return lines
    for r in trace.requests:
        lines += _request_lines(r)
    filled = [facet for facet in FACETS if getattr(dossier, facet)]
    lines.append(
        f"   final facets filled: {filled or 'none'}; "
        f"salary_estimate: {dossier.salary_estimate is not None}"
    )
    lines.append(_timing_line(started, before, gateway))
    return lines


def _timing_line(started: float, before: dict[str, float], gateway: LlmGateway) -> str:
    elapsed = time.monotonic() - started
    return f"   elapsed: {elapsed:.1f}s; cost: ${_spent(before, gateway.cost_by_step):.4f}"


def main(argv: list[str] | None = None, *, gateway: LlmGateway | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    title, location, companies = _parse_args(args)
    if not companies:
        print(
            "usage: python -m jobfinder.evals.dossier_smoke [--title TITLE] [--location LOCATION] "
            "'<Company A>' ['<Company B>' ...]"
        )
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
        for company in companies:
            lines += await smoke_one(gateway, company, title, location)
        return lines

    for line in asyncio.run(everything()):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
