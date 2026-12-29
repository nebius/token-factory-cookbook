# LangChain Examples for Nebius TF Token Factory

Production-ready LangChain agent examples powered by [Nebius TF Token Factory](https://nebius.com/services/ai-model-studio). Each example demonstrates a real-world agentic pattern — tool-calling, RAG, safe SQL, voice, and more.

## Examples

(*Nebius TF = Nebius Token Factory*)

### 😎 Deep Agents Examples

| Agent | Description | Tech Stack |
| ----- | ----------- | ---------- |
| [Deep Agent Example 1](deep-agent-example-1/) | Deep research agent with planning, virtual file system, and a research sub-agent using DuckDuckGo web search | LangChain deepagents · Nebius TF · DuckDuckGo |
| [Deep Agent Example 2](deep-agent-example-1/) | A Tavily-powered web research variant | LangChain deepagents · Nebius TF · Tavily |
| [Competitive Intelligence Agent](competitive-intelligence-agent/) | Single-company input → 2-3 competitors picked automatically → pricing/news/sentiment sub-agents → synthesized markdown brief, streamed live in the terminal | LangChain deepagents · Nebius TF · Tavily |
| [Deep PR Reviewer](pr-review-bot/) | Self-hosted GitHub App webhook service: reviews PRs with correctness and security sub-agents, validates findings against the diff, and posts a walkthrough plus inline comments | LangChain deepagents · Nebius TF · FastAPI |
| [Self-healing Deep Agent](self-healing-deep-agent/) | Repairs its own broken tools through a `tool-fixer` sub-agent, keeps a patch only if the tool's tests pass and the failed call replays, and retries, corrects or stops on failures that aren't code bugs | LangChain deepagents · langchain-nebius · Nebius TF |
| [Deep Agents Software Factory](deep-agents-software-factory/) | Three Deep Agents fix a backlog in parallel in their own git worktrees; a plain-code gate with hidden tests decides what merges, a person approves payments changes, and every rejection becomes a lesson. Includes a live browser page and a plain-agent baseline | LangChain deepagents · langchain-nebius · Nebius TF |


### More Agent examples

| Agent | Description | Tech Stack |
| ----- | ----------- | ---------- |
| [Customer Support Resolution Agent](customer_support_resolution_agent/) | Resolves support questions with order lookup, policy RAG, and human ticket escalation | LangChain · LangGraph · Nebius TF · FAISS · Streamlit |
| [Customer Support Resolution Agent (v2)](customer-support-resolution-agent/) | CX ticket resolution with KB search, order lookup, policy-grounded draft responses, and approval-aware workflow | LangChain · Nebius TF · Pydantic |
| [LangChain Data Agent PoC](langchain_data_agent_poc/) | Natural-language queries over business data with safe read-only SQL, domain routing, and chart suggestions | LangChain · LangGraph · Nebius TF · SQLGlot · Pandas · Plotly · Streamlit |
| [Meeting Briefing Agent](meeting_briefing_agent/) | Researches a company and generates a cited pre-meeting brief with iterative gap analysis | LangChain · LangGraph · Nebius TF · Tavily · Streamlit |
| [Nebius TF Travel Planner](nebius_travel_planner/) | Builds grounded itineraries with live weather, web research, budgets, currency conversion, and packing prep | LangChain · Nebius TF · DuckDuckGo Search · Streamlit |
| [Voice Agent with Gradium](voice-agent-gradium-nebius-langchain/) | Conversational pitch and public-speaking coach with browser voice turns and real-time feedback | LangChain · Nebius TF · Gradium STT/TTS · FastAPI · Streamlit |
| [Incident Response Agent](incident-response-agent/) | SRE incident triage via tool-driven log search, runbook lookup, deploy correlation, and typed mitigation plans | LangChain · Nebius TF · Pydantic |
| [Vendor Risk Compliance Agent](vendor-risk-compliance-agent/) | Inspects vendor questionnaires and produces risk registers grounded in internal controls and contract evidence | LangChain · Nebius TF · Pydantic |
| [Data Quality Ops Agent](data-quality-ops-agent/) | Investigates data pipeline issues with guarded read-only SQL, schema discovery, and reproducible quality reports | LangChain · Nebius TF · SQLite · Pydantic |
| [Proactive On-Call Agent](proactive-oncall-agent/) | A cron server wakes Kimi K3.1 Pro to triage an event stream, page a human, request an approved rollback and schedule its own follow-ups, with no chat box | LangChain · Nebius TF · croniter · Streamlit |
| [Multi-Agent Orchestrator](multi-agent-orchestrator/) | Kimi K3.1 Pro plans, reviews and synthesizes while cheap parallel workers do the research, with tiered routing, escalation on revision and a live cost ledger | LangGraph · langchain-nebius · Nebius TF · Streamlit |


## Common Patterns

All examples share a consistent architecture:

- **Tool-calling agents** — LangChain agents with explicit tool definitions; the LLM decides which tool to invoke at each step
- **Read-only / draft-only** — agents recommend or draft responses but never mutate systems directly
- **Grounded responses** — tools fetch real data before the LLM generates answers
- **Typed outputs** — Pydantic models for structured, reproducible results
