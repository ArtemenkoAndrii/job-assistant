Scenario: 06-validate-27

Checks what the search run of #27 relies on (ADR-0011 §10 item 2, adapted). Read only. No filter is set by clicking; the only click is on ONE result card.

Replace the placeholders with your own search (keep the shape of the URL):
- Positions: <e.g. Lead Backend, Solution Architect>
- Location: <e.g. Madrid>

Steps:
1. Run `browser_tabs` to see which page is open.
2. Open this URL (positions in parentheses, joined with OR, URL-encoded; past week; first page):
   `https://www.linkedin.com/jobs/search/?keywords=%28<Position%20one>%29%20OR%20%28<Position%20two>%29&location=<Location>&f_TPR=r604800&start=0`
3. Take a snapshot. If `browser_snapshot` accepts a `target` or similar parameter, say what its parameters are and take a second, targeted snapshot of the results list only.
4. Report: how many cards the first page shows; whether the results match BOTH positions (not only the first); whether the `(…) OR (…)` keywords were understood or treated as plain text; whether any card has a link in the snapshot.
5. Open the same URL with `start=25` and report how many cards it shows and whether the first card is different from page 1.
6. On page 1, click ONE card (title only). Report the `currentJobId` in the page URL afterwards, and whether the detail pane is in the snapshot. Do not click Apply, Save, or anything else.

Write to notes/06-validate-27.md:
- pass or fail for each of steps 3 to 6, with the numbers;
- the exact parameters `browser_snapshot` accepts;
- any login page, challenge or restriction (stop at once if you see one).

Do not copy vacancy text, company names or any personal data into the notes: numbers and yes/no only.
