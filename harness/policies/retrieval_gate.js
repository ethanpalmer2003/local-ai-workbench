/** Harness-agnostic policy: a code question must consult the code index before searching. */

// - model-facing names that count as index retrieval (CBM tools, graphify tools, qmd tools, MCP resource
//   reads, and namespaced MCP equivalents)
export const DEFAULT_RETRIEVAL = [
  String.raw`^cbm_`,
  String.raw`graphify`,
  String.raw`^(query_graph|get_node|get_neighbors|get_community|shortest_path|god_nodes|graph_stats)$`,
  String.raw`^read_mcp_resource$`,
  String.raw`^list_mcp_resource`,
  String.raw`^qmd_`,
  String.raw`^mcp__.*(cbm|codebase|graphify|knowledge|qmd).*`,
];

// - a web search, its provider variants and its result fetchers never wait on the code index
export const DEFAULT_WEB_SEARCH = [
  String.raw`(?:^|[^a-z])(?:web|internet|online)[_\-]?search`,
  String.raw`(?:^|[^a-z])search[_\-]?(?:web|internet|online)`,
  String.raw`(?:^|[^a-z])websearch`,
  String.raw`(?:^|[^a-z])(?:exa|tavily|brave|perplexity|google|bing|duckduckgo|searx|searxng|serper|kagi|firecrawl|jina|linkup|youcom)[_\-]?search`,
  String.raw`^get_search_content$`,
];

// - search tools wait for the index; direct reads, writes, edits and shells stay available
export const DEFAULT_GATED = [
  String.raw`^(?:grep|glob|find|find_files|list|list_files)$`,
  String.raw`search`,
];

// - arming signals: a code verb is required; a bare file suffix never arms alone,
//   so mentioning a filename in plain discussion does not trigger retrieval-only mode
export const VERB =
  /\b(function|method|class|caller|callee|symbol|trace|definition|reference|import|dependency|dependencies|architecture|refactor|test|pytest|bug|error|exception|stack trace|where is|where are|who calls|what calls|how does|how do|find the|find all|locate|implement|signature|fix)\b/i;

export const DENY_REASON =
  'Retrieval gate: this looks like a code/architecture question, so consult the code index first ' +
  'with a cbm_*, graphify, or qmd tool (for example cbm_search, cbm_trace, query_graph, or qmd_search). ' +
  'Search tools unlock after one successful index lookup; direct reads, writes and edits stay open.';

export const STEER_TEXT =
  'Retrieval gate: answer this code question from the index. Call one cbm_*, graphify, or qmd tool ' +
  '(cbm_search, cbm_trace, query_graph, qmd_search, or similar) and ground your answer in its result before searching further.';

/** Compile one `*`-wildcard pattern, or treat the entry as a RegExp source. */
export function compilePattern(entry) {
  if (entry.includes('*') && !entry.startsWith('^')) {
    return new RegExp(`^${entry.replace(/[|\\{}()[\]^$+?.]/g, String.raw`\$&`).replaceAll('*', '.*')}$`, 'i');
  }
  return new RegExp(entry, 'i');
}

/** One gate state machine, shared by every harness adapter. */
export class RetrievalGate {
  /**
   * @param {object} options
   * @param {number} [options.maxSteers] how many times a direct answer is steered back to the index
   * @param {string[]} [options.allow] tool names that never count as retrieval or get denied
   * @param {string[]} [options.retrieval] extra retrieval-name patterns
   */
  constructor({ maxSteers = 2, allow = [], retrieval = [] } = {}) {
    if (!Number.isInteger(maxSteers) || maxSteers < 0) {
      throw new Error(`retrieval gate: invalid maxSteers ${String(maxSteers)} (must be an integer >= 0)`);
    }
    this.maxSteers = maxSteers;
    this.allowedNames = new Set(allow);
    this.patterns = [...DEFAULT_RETRIEVAL, ...retrieval].map(compilePattern);
    this.gatedPatterns = DEFAULT_GATED.map(compilePattern);
    this.webSearchPatterns = DEFAULT_WEB_SEARCH.map(compilePattern);
    this.required = false;
    this.satisfied = false;
    this.steers = 0;
  }

  /** Arm the gate when a fresh user message reads like a code question. */
  arm(userText) {
    const text = String(userText ?? '');
    if (text.length > 0) {
      this.required = VERB.test(text);
      this.satisfied = false;
      this.steers = 0;
    }
  }

  /** Whether a tool name matches a retrieval pattern, whether or not an allow entry exempts it. */
  matches(name) {
    return this.patterns.some((pattern) => pattern.test(name));
  }

  /** Whether a call counts as index retrieval (skill loads only count for RAG skills). */
  isRetrieval(name, args) {
    if (this.allowedNames.has(name)) return false;
    if (name === 'skill') {
      const skillName = typeof args?.name === 'string' ? args.name : '';
      return /codebase|graphify|memory|search/i.test(skillName);
    }
    return this.matches(name);
  }

  /** Whether a tool name is a web search or web search result tool that must never be gated. */
  isWebSearch(name) {
    return this.webSearchPatterns.some((pattern) => pattern.test(name));
  }

  /** Whether a tool name is a search tool the gate holds back. */
  gated(name) {
    return !this.isWebSearch(name) && this.gatedPatterns.some((pattern) => pattern.test(name));
  }

  /** Whether the gate refuses this call; direct reads, writes, edits, shells and web search always pass. */
  blocked(name, args) {
    if (this.allowedNames.has(name)) return false;
    if (this.required !== true || this.satisfied === true) return false;
    if (!this.gated(name)) return false;
    return !this.isRetrieval(name, args);
  }

  /** One successful lookup satisfies the gate. */
  satisfy(name, args, result) {
    if (this.required !== true || this.satisfied === true) return;
    if (!this.isRetrieval(name, args)) return;
    if (result?.isError === false && Array.isArray(result?.content) && result.content.length > 0) {
      this.satisfied = true;
    }
  }

  /** The next steering notice, or '' when the cap is reached or a lookup already happened. */
  steerText() {
    if (this.required !== true || this.satisfied === true || this.steers >= this.maxSteers) return '';
    this.steers += 1;
    return STEER_TEXT;
  }
}

/** A per-key gate table; a new agent or session starts unsatisfied. */
export class RetrievalGates {
  constructor(options) {
    this.options = options;
    this.gates = new Map();
  }

  for(key) {
    let gate = this.gates.get(key);
    if (!gate) {
      gate = new RetrievalGate(this.options);
      this.gates.set(key, gate);
    }
    return gate;
  }

  drop(key) {
    this.gates.delete(key);
  }
}
