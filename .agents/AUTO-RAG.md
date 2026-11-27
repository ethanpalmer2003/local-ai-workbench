# Retrieval gate

The `auto-rag` profile bundle forces code questions through the index first. Behavior lives in `harness/policies/retrieval_gate.js`; [auto-rag](../harness/auto-rag/index.js) and [opencode/guards](../harness/opencode/guards/index.js) adapt it; this page is only the readable account.

1. A fresh user message arms the gate when it uses code/architecture/debug/test wording (a code verb is required, so a bare filename mention in plain discussion does not arm it).
2. While armed, `tools/pre-execute` denies every tool except CBM (`cbm_*`), graphify graph tools, MCP resource reads, and RAG skill loads. One successful lookup disarms the gate.
3. A direct answer with no lookup is steered back to the index at `agent/turn-stopping`, at most twice per turn (`maxSteers`).
4. The gate fails open: if no retrieval tool is visible (index plugin down), everything is allowed.
5. Each new user message re-arms; state is per agent, so subagents are gated independently.

Limits: a lookup can succeed with useless results and still disarm the gate; the gate compels retrieval, not good use of it. The turn-steer cap means a stubborn answer eventually goes through. The OpenCode adapter needs a retrieval tool of its own: `graphify-mcp` serves the same `graphify-out/graph.json`, namespaced as `tools.graphify.*`, and the gate allows the Code Mode `execute` call that carries it. Config: `maxSteers` (default 2), `extraAllow` tool names, `extraRetrieval` regex sources.
