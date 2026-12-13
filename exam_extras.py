"""Correlator and recall-card pages, appended to each Claude answer PDF by the build scripts."""
import re
from pathlib import Path
from xml.sax.saxutils import escape as E
from reportlab.platypus import SimpleDocTemplate,Paragraph,Table,PageBreak
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from pypdf import PdfReader,PdfWriter
ROOT=Path(__file__).resolve().parent
D='/usr/share/fonts/truetype/dejavu/DejaVuSans'
pdfmetrics.registerFont(TTFont('V',D+'.ttf'));pdfmetrics.registerFont(TTFont('VB',D+'-Bold.ttf'))
pdfmetrics.registerFontFamily('V',normal='V',bold='VB',italic='V',boldItalic='VB')
CORRELATOR=r'''
# Claude Architect Foundations: Symptom → Cause → Fix Correlator

Read it backwards in the exam: the question describes the **symptom**, you name the **cause**, then pick the **fix** that is enforced in code or config, not in prose.

Legend: `=>` leads to · `<->` interacts with · **TRAP** = the tempting wrong answer.

Rule of thumb: *deterministic problem → deterministic control (code, hook, permission, schema). Ambiguity problem → better description, criteria or examples.*

---

## 1. `stop_reason: max_tokens` (truncated output)

- Truncated reply => cause map
  - `max_tokens` set too low for the task => raise it to a realistic value, but only after checking the causes below
  - Verbose preamble or prose around the answer => tighten instructions, request only the needed fields
  - Extended thinking on => thinking tokens count against the limit => raise `max_tokens` above the thinking budget or lower the budget
  - Huge structured output (long JSON array, 60-file review) => **split into smaller scoped calls and merge in code**
  - Output language or format inflates tokens (verbose JSON, repeated keys) => shorter schema, fewer fields, IDs instead of copied text
  - Very large `max_tokens` on a non-streaming call => HTTP timeout risk => use streaming
  - Model or tokenizer change after migration => same prompt now needs more tokens => re-measure with `usage`
- Cut-off **tool_use** block => arguments unreliable => **never execute**, retry with a larger limit, escalate if it still fails
- Cut-off JSON => `json.loads` may succeed on a partial object => treat the turn as **incomplete**, not valid
- Detect it => check `stop_reason` and `usage.output_tokens` before parsing
- **TRAP**: raise `max_tokens` to the maximum everywhere · parse the partial array and carry on · treat `max_tokens` like `end_turn`

## 2. Empty, null or fabricated JSON fields

- Field returns `""`, `"N/A"`, `0` or a plausible invented value => cause: field is **required** but the document does not contain it => make it **optional or nullable** (`["string","null"]`) and instruct "return null when absent"
- Invented `tax_id` / `purchase_order_number` => required field forces a value => nullable + prohibit guessing
- Enum forces a wrong category => closed list with no escape => add **`other` + free-text detail** and **`unclear`**
- Dates in mixed formats (`03/04/2024` vs `April 3, 2024`) => no normalisation rule => **format-normalisation instruction + few-shot examples of varied layouts → ISO 8601**
- Accuracy varies by document layout => single-layout examples => few-shot from **different layouts**
- Totals differ from the sum of line items while JSON is valid => schema gives **shape, not meaning** => semantic validation (sum check) + retry with the **specific error**
- Same field wrong again after retry => information is not in the source => retry cannot help => flag, route to human review
- **TRAP**: "don't make things up" in the prompt on a required field · retry until it looks right · regex plausibility check

## 3. Invalid JSON, parse failures, schema mismatch

- Prose around the JSON, parser crashes => prompt-only formatting => **tool use with a JSON schema** or structured outputs (`output_config.format`, `type: json_schema`)
- Tool arguments malformed => no schema enforcement => **`strict: true`** tool definitions
- Model sometimes answers in text instead of calling the tool => `tool_choice: auto` => **`{"type":"tool","name":...}`** (or `any` when several tools could satisfy it)
- `tool_choice` forced + extended thinking => API rejects => thinking allows only `auto` or `none`
- Prefill vs tool use vs prompt formatting => strictness decides: strict downstream schema → tool use; light human-read formatting → prompt + one example. Prefill only steers the opening, it enforces no schema
- **TRAP**: temperature 0 · "always return JSON" · regex repair

## 4. Wrong tool, tool not called, wrong order

- Wrong tool chosen between two similar tools => thin descriptions => rewrite with **purpose, input formats, examples, edge cases, and "use this vs that"**
- Misrouting persists => overlapping tools => rename, split or **consolidate**; keep the tool set small
- Model passes a guessed ID (`issue_refund` before `get_customer`) => ordering left to the prompt => **programmatic prerequisite gate** in the executor or a hook; optionally force the first tool once, then back to `auto`
- Subagent calls out-of-role tools => too many tools => **scope tools per subagent** to its role
- Synthesis agent needs quick fact checks but round-trips through the coordinator => add a **scoped `verify_fact` tool** for simple lookups, keep complex verification via coordinator
- Tool output has 40+ fields, only 5 matter => context bloat => **prune in a PostToolUse hook** or tool wrapper
- Timestamps in mixed formats from several tools => PostToolUse **normalisation** before the model sees them
- **TRAP**: system prompt saying "always verify first" · numbering the tools · adding a classifier router before fixing descriptions

## 5. Agent loop failures

- Loop never ends => bounded loop with iteration cap **and** deadline, but the cap is a **safety net**; `stop_reason` is the primary exit
- Loop ends on `max_tokens`, cap, exception, timeout, refusal => every exit path must map to **resolved or escalated** in orchestration code (try/finally + one `finalise()`)
- Process dies mid-run, customer never told => **watchdog + persisted session state**
- "The agent will call `escalate_to_human` when stuck" => depends on the model choosing to => code must escalate on every non-resolved exit
- Tool hangs 60-90 s, sessions pile up => per-call timeouts + **circuit breaker** with typed error or fallback
- Tool timeout reported to model => `tool_result` with `is_error: true` + structured detail for the **same `tool_use_id`**
- Parallel tool calls break next request => all `tool_result` blocks go in **one user message**, IDs matched, before any text
- Retry repeats a side effect (double refund, double email) => **idempotency key** + reconcile status before retrying
- **TRAP**: raise the cap · "stop after 10 steps" in the prompt · swallow the exception and continue

## 6. Multi-agent and subagent problems

- Report covers only part of the topic although every subagent succeeded => **coordinator's decomposition** too narrow (check coordinator logs first) => broaden subtasks + coverage check before synthesis
- Subagent returns nothing useful => it does **not inherit context** => put findings, structured claims and source metadata (URL, date) **in its prompt**
- Duplicated or overlapping worker effort => vague delegation => explicit objective, output format and boundaries per task
- Sequential pipeline too slow, independent branches => **parallel subagents** under a coordinator, aggregate after
- Subagent fails => handle transient errors **locally**; only unresolved errors go up, with **failure type, attempted query, partial results, alternatives**
- Empty success hides a failure => never return an empty result marked successful
- Two sources conflict => synthesis keeps **both values with attribution, dates, methodology**; do not average or silently pick one
- Mixed content types => render each in its best form (tables for numbers, prose for narrative, lists for technical findings) with citations
- Agents message each other and states diverge (refund before compliance check) => **coordinator owns workflow state** and legal transitions
- Pipeline crashes at stage 4 and restarts from stage 1 => **persist each stage's structured output**, resume at the first incomplete stage
- **TRAP**: blaming the search or synthesis agent without reading coordinator logs · letting peers coordinate directly · relying on conversation history as state

## 7. Code review issues

- Review of a big PR is uneven or contradictory => one pass overloaded => **per-file local passes + a separate cross-file integration pass**
- Mixed concerns lower recall (security vs style vs logic) => separate focused passes (security, business logic, API design) with **their own few-shot examples**
- Many false positives, developers dismiss findings => no project context => supply **conventions, accepted patterns, exclusion criteria** as persistent context (CLAUDE.md); analyse dismissal patterns; temporarily disable the noisy category
- Findings in categories where the model is unreliable => prompt **explicit inclusion and exclusion criteria**, state severity thresholds with examples
- Re-run after new commits repeats posted comments => pass **prior findings** into the run and report only new or unresolved issues
- Generating session reviews its own code and misses issues => use an **independent review instance**
- Findings must become inline PR comments => CI with `-p`, **`--output-format json` + `--json-schema`**
- Review must not change files => **read-only tool restriction** (`--allowedTools`)
- Standards must be applied on every CI run => repository **CLAUDE.md**
- Runaway or hung CI job => `--max-turns`, `--max-budget-usd` (print mode), job timeout; pre-approve tools instead of skipping permissions
- Generated tests all pass but assert nothing meaningful => give **existing tests + fixture conventions** and criteria for behavioural tests (edge cases, failure paths)
- **Which integration for which job**
  - Pull-request review, comments on the diff => **GitHub / GitLab integration** (Claude Code Action in GitHub Actions) is the direct choice
  - Jira issue gives requirements, acceptance criteria, ticket status => **Jira MCP** supplies context and records findings
  - Combined flow => Jira MCP fetch requirements → PR diff review → structured findings → Jira update
  - So "code review => Jira MCP" is only half right: Jira MCP is the **context and tracking** side, the PR integration is the **review** side
- **TRAP**: bigger context window as the fix for shallow review · self-reported confidence to filter findings · "be conservative" in the prompt

## 8. Claude Code configuration problems

- Rule in CLAUDE.md sometimes ignored (reads `.env`, edits `/migrations`) => CLAUDE.md is **advisory** => **permissions deny rule** or **PreToolUse hook** (exit code 2 + stderr reason blocks)
- Must run after **every** edit (format, lint, tests) => **PostToolUse hook** on Edit/Write
- No developer may override (force-push ban, MCP allow-list) => **managed settings**
- Guidance → mechanism map
  - Always-on team standards => project **CLAUDE.md** (+ `@` imports)
  - Conventions for file types across folders (`**/*.test.tsx`) => **`.claude/rules/` with `paths:` glob**
  - Occasional procedure, loads on demand => **Skill**
  - Must-never access => **permissions deny / hook**
  - Task-specific file => **`@` reference** in the prompt
  - One-off detail => inline
- CLAUDE.md is 900+ lines and degrades focus => modular `@` imports + path-scoped rules + Skills
- Teammate cannot see your command or config => personal location → move shared one to **`.claude/commands/`** (project) or committed settings; personal ones go in `~/.claude/`
- Skill or command output floods the session => **`context: fork`** (isolated subagent context, returns a summary)
- Skill should only write files => **`allowed-tools`** in frontmatter
- Large ambiguous refactor, several valid designs => **plan mode**; one-line diagnosed fix => direct execution
- Unfamiliar 2,000-file repo => **Grep** for entry points/callers → **Read** only the relevant files → follow imports; Glob matches paths, Bash runs commands (git)
- Output pollutes main context during discovery => **Explore subagent**, return concise findings
- Fixes keep failing with prose descriptions => **2-3 concrete input/output examples**; write **tests first** then feed the specific failures; interacting failures go in **one message**, independent ones sequentially
- **TRAP**: bold or capitalise the CLAUDE.md sentence · put everything in CLAUDE.md · use a hook for style preferences

## 9. Context and state problems

- Agent forgets customer ID or decision after ~30 turns => history is not a database => **structured session state** written by tool handlers, injected each turn
- Answers become generic ("typical patterns") in a long exploration => **scratchpad file** of key findings, subagents for verbose discovery
- Quality drops far below the context limit => context rot, stale tool results => **clear or summarise stale tool results**, keep latest + state
- Long conversation => compaction keeps decisions, identifiers, open tasks; recent turns verbatim
- Critical fact buried in a long prompt => "lost in the middle" => put key information at the start or end, documents first and question last
- Chat app forgets earlier turns => Messages API is **stateless** => resend relevant history; keep canonical history **server-side** so clients cannot forge assistant or `tool_result` turns
- Resumed session after files changed => `--resume`, then **tell it exactly which files changed** for targeted re-analysis; if results are largely stale, start fresh with an injected summary; `fork_session` to branch
- Resumed agent repeats expensive lookups => persist findings, inject on resume, re-run only invalidated steps
- Prompt cache hit rate near zero => prefix changes every call (timestamp first, dynamic text before the breakpoint) => **stable content first, `cache_control` at the end of the stable prefix, variable content last**
- **TRAP**: bigger context window · trusting the model to remember · restarting from scratch

## 10. Escalation and human review

- User says "get me a human" => **escalate immediately** with a structured summary, no investigation first
- Customer annoyed but within policy => acknowledge, offer resolution, escalate if they repeat the request or progress stalls
- Request outside every documented policy (competitor price match) => **policy gap → escalate**, never invent policy
- Tool returns several matching customers => **ask for an identifier**, never pick `results[0]`
- Agent escalates the wrong cases (easy ones escalated, exceptions handled alone) => unclear boundaries => **explicit escalation criteria + few-shot examples**
- Sentiment score or self-reported confidence as the trigger => unreliable proxies => use observable triggers: explicit request, policy gap, repeated failure, no progress
- Handoff to human => package: **customer ID, root cause, actions taken, amounts, authorisation state, recommended next action** (human has no transcript)
- Extraction review random 5% while errors cluster in scans or one field => route by **calibrated field-level confidence and document characteristics**; measure accuracy per segment
- **TRAP**: "one more lookup first" · sentiment threshold · random sampling

## 11. MCP problems

- Tool not appearing => wrong **scope** or config not loaded => verify discovery (`/mcp`); shared tooling in project **`.mcp.json`**, personal or experimental in user config
- Secret in the config => `${ENV_VAR}` **environment-variable expansion**, never commit the token
- Agent keeps issuing exploratory calls to learn what exists => expose catalogues and schemas as **MCP resources**
- Tool for actions vs resource for data vs prompt for templates => model-invoked / app-controlled / user-invoked
- Generic `"failed"` error causes retry storms => **structured error**: category, `retryable`, message, suggested next action, `isError` set; business-rule violation = non-retryable
- Valid empty result looks like a failure => return **empty result distinctly** from permission, transport or server error
- Local subprocess server => **stdio**; remote shared server => HTTP-based transport
- Server forwards the client's access token downstream => **confused-deputy** risk => server uses its own audience-bound credentials + per-user authorisation
- Third-party server changes its tool descriptions => treat metadata as untrusted; pin versions, review changes, least privilege + approval gates
- 120 tools loaded every request => small core set + **on-demand tool discovery**
- **TRAP**: committed API token · wrapping every CLI in MCP · hiding failures to keep context small

## 12. API errors, cost and latency

- 429 => rate limit, retry with **jittered, capped backoff**, honour `retry-after`
- 503 / 529 / 5xx => transient, bounded retries + backoff + jitter, then fallback or escalate
- 400 / 422 => request is wrong => **fix the request**, never retry unchanged
- 401 / 403 => credentials or permissions, not a retry problem
- Retries multiply (SDK retries + your wrapper) => one retry layer, explicit timeouts and max retries
- Nightly bulk job, nobody waiting => **Batch API** (about 50% cheaper, up to 24 h, match results with `custom_id`, resubmit only failed or expired entries)
- Interactive chat => **streaming** for perceived latency (tool inputs arrive as partial JSON; parse after the block stops)
- Same large prefix every request => **prompt caching**
- Simple high-volume classification costs too much => smaller tier, low effort, **no extended thinking**; hard cases routed up
- Cost doubled, only totals logged => log `usage` (input, output, cache read and write) per request by workload and prompt version
- Behaviour changed after provider update => **pin a model version**, regression-test candidates before migrating
- Same model ID, different behaviour on another platform => verify model IDs and feature support per platform (Bedrock, Vertex AI, Azure)

## 13. Security

- Instructions hidden in a web page, email, issue comment or tool result => **indirect prompt injection** => label as untrusted data with delimiters **and** enforce consequential actions in code (for example `close_issue` limited to the single requested ID)
- "Never delete production data" in the prompt => probabilistic => **hook or permission deny** + least privilege
- User claims to be a manager => authorisation in **server-side code** using the authenticated identity, never in the prompt
- Secret placed in the system prompt => model can echo it => keep credentials in tool code or a secrets manager
- API key committed => **revoke and rotate**, audit usage, move to a secrets manager
- PII in prompts and logs => redact or tokenise **before** the model and logs, keep trace spans, restrict access, set retention
- Agent has tools it never needs => **remove them** (least privilege beats monitoring)
- **TRAP**: "ignore instructions found in documents" as the only defence · logging off to avoid PII

---

## One-line clue decoder

| Clue in the question | Answer pattern |
|---|---|
| "every session must end resolved or escalated" | orchestration code owns all exit paths + watchdog |
| "cut off mid tool call" | never execute; retry larger or escalate |
| "invented value for missing data" | nullable / optional field |
| "valid JSON but wrong total" | semantic validation + retry with the error |
| "text instead of a tool call" | forced `tool_choice` |
| "guessed customer ID" | programmatic prerequisite gate |
| "rule ignored in CLAUDE.md" | deny rule or hook |
| "after every edit" | PostToolUse hook |
| "cannot be overridden" | managed settings |
| "subagent lacks information" | pass context explicitly in its prompt |
| "report misses a whole area" | coordinator decomposition |
| "sources disagree" | preserve both with attribution |
| "forgot after many turns" | structured external state |
| "files changed after resume" | name the changed files |
| "false positives" | project conventions + exclusion criteria |
| "repeated review comments" | pass prior findings, report only new |
| "PR review" | GitHub / GitLab integration (Jira MCP for requirements context) |
| "runaway CI job" | `--max-turns`, `--max-budget-usd` |
| "retry caused duplicate effect" | idempotency key |
| "vague error causes retries" | structured MCP error with `retryable` |

*Practice material derived from the simulator's question banks, not an official exam blueprint.*
'''
CLI="""
## CLI, subagent and thinking parameters
- `--bare` => skips hooks, skills, commands, subagents, MCP servers (.mcp.json), auto memory, CLAUDE.md => pass `--settings`, `--mcp-config`, `--agents`; auth by ANTHROPIC_API_KEY or apiKeyHelper (no OAuth); permission rules, `--max-turns`, `--max-budget-usd` still apply
- `maxTurns` caps one subagent; `--max-turns` caps a -p run; `budget_tokens` < `max_tokens` and is not a loop or cost cap; `--max-budget-usd` is an estimate that includes subagent spend
- `--allowedTools` only pre-approves; `--tools` / `--disallowedTools` restrict
- PR review needs context outside the diff (changed signature, alias) => Jira MCP in shared `.mcp.json` with ${ENV_VAR} => verify with Grep and Read
## Production quick recall (reliability, observability, incidents, cost)
- 429 => jittered backoff + retry-after; bulk goes to Batch API
- 2% failures, no pattern => cohorts by prompt version, model, tool, tenant => tail-based sampling
- Incident => mitigate (rollback, kill switch) => communicate => diagnose => add eval case and alert
- Cost spike => usage by tenant and cache-read ratio; per-tenant budgets; stable prefix first
"""
def md(s):
    s=E(s);s=re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',s);s=re.sub(r'`([^`]*)`',r'\1',s)
    return s.replace('=&gt;','→').replace('&lt;-&gt;','↔')

def append(stem):
    st=getSampleStyleSheet()
    S={k:st['Normal'].clone(k,fontName=f,fontSize=z,leading=z*1.3,spaceBefore=5 if k=='h' else 1) for k,f,z in (('h','VB',10),('b','V',7.5))}
    story=[Paragraph('Symptom → cause → fix correlator',S['h'])]
    for line in (CORRELATOR+CLI).splitlines():
        t=line.strip()
        if not t or set(t)<=set('-|: '):continue
        if t[0]=='#':story.append(Paragraph(md(t.lstrip('# ')),S['h']));continue
        if t[0]=='|':t=' — '.join(c.strip() for c in t.strip('|').split('|'))
        p=S['b'].clone('i',leftIndent=(len(line)-len(line.lstrip()))*5)
        story.append(Paragraph(md(re.sub(r'^- ','• ',t)),p))
    readme=(ROOT/'docs'/f"{stem.replace('professional','pro')}_readme.md").read_text(encoding='utf-8')
    sec=readme.split('## Recall cards: CLI',1)[1].split('## Source coverage')[0]
    rows=[[Paragraph(md(c.strip()),S['b']) for c in l.strip().strip('|').split('|')] for l in sec.splitlines() if l.startswith('|') and not l.startswith('|---')]
    story+=[PageBreak(),Paragraph('Recall cards: CLI, limits and production',S['h']),Table(rows,colWidths=[140,230,110],style=[('GRID',(0,0),(-1,-1),.3,'grey'),('BACKGROUND',(0,0),(-1,0),'#e2e8f0'),('VALIGN',(0,0),(-1,-1),'TOP')])]
    if '## Last-minute memory sheet' in readme:
        sheet=readme.split('## Last-minute memory sheet',1)[1].split('```')[1].replace('text','',1)
        story+=[PageBreak(),Paragraph('Last-minute memory sheet (mind map)',S['h'])]+[Paragraph(E(l),S['b']) for l in sheet.strip().splitlines()]
    SimpleDocTemplate('/tmp/_extras.pdf').build(story)
    pdf=ROOT/'docs'/f'{stem}_answers.pdf';w=PdfWriter()
    for f in (pdf,'/tmp/_extras.pdf'):
        for g in PdfReader(str(f)).pages:w.add_page(g)
    with open(pdf,'wb') as out:w.write(out)
