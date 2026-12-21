# Retrieval gate

The `auto-rag` profile bundle forces code questions through the index first. Behavior lives in
`harness/policies/retrieval_gate.js` . [auto-rag](../../harness/auto-rag/index.js) and
[opencode/guards](../../harness/opencode/guards/index.js) adapt it. This page is only the readable account.

1. A fresh user message arms the gate when it uses code/architecture/debug/test wording (a code verb is required, so a bare filename mention in plain discussion does not arm it).
2. While armed, code search and reading tools are denied until one of the index tools runs: CBM (`cbm_*`), graphify graph tools, MCP resource reads or a RAG skill load. Writes, edits, shells and web search tools stay available. Web search never counts as index retrieval, so it does not unlock code reads. One successful lookup disarms the gate.
3. A direct answer with no lookup is steered back to the index at `agent/turn-stopping`, at most twice per turn (`maxSteers`).
4. The gate fails open: if no retrieval tool is visible (index plugin down), everything is allowed.
5. Each new user message re-arms. State is per agent, so subagents are gated independently.

Limits: a lookup can succeed with useless results and still disarm the gate. The gate compels retrieval, not
good use of it, so a question outside the indexed repository costs one lookup and grounds nothing. Writes,
edits, shells and web search pass while the gate is armed. Web search tools (`web_search_exa`, `web_search`,
their provider variants and result fetchers) are never denied and do not satisfy the code-index requirement. The
turn-steer cap means a stubborn answer eventually goes through. The
OpenCode adapter needs a retrieval tool of its own: `graphify-mcp` serves the same `graphify-out/graph.json` ,
namespaced as `tools.graphify.*` , and the gate allows the Code Mode `execute` call that carries it. Config:
`maxSteers` (default 2), `extraAllow` tool names, `extraRetrieval` regex sources.

Live-confirmed in dsh on 2026-11-27: a code-verb prompt was denied with the exact `DENY_REASON` , a `cbm_*`
call and a `query_graph` call each released it, a sibling agent stayed gated, and a memory-only answer
received the steer notice. The fail-open branch was not exercised live. It is the catch in each adapter's
retrieval-visibility check.

Why the gate stays: two replacements were weighed and neither beats it on correctness. Running the lookup in
the bundle and injecting the evidence removes the denied turn, but it needs a classifier that turns a question
into a graphify query. A wrong or partial result shapes the answer before the model has read anything. The
extra MCP call per armed turn costs the same either way.

Denying only a per-question subset (read for a caller question, grep for a definition question) drops the
forced index step for most questions. That is exactly what this gate exists to keep. The measured weakness is
the trigger rather than the mechanism: `VERB` is broad enough that "test" or "fix" in ordinary prose arms the
gate. A sharper trigger is the next change, once a real session shows the false arming.
