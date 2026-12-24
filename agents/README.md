[Cookbook](../README.md) / Agents

# Agent examples

Build agents with open models on Nebius Token Factory. Choose a starter example to learn one pattern, an intermediate workflow to extend, or a framework index to work with a familiar stack.

[Starter agents](#starter-agents) · [Intermediate agents](#intermediate-agents) · [Frameworks](#agents-by-framework) · [Environment setup](../start-here/setup.md)

## Agents by functionality

<a id="-starter-agents"></a>

### Starter agents

**Quick-start agents for learning and extending:**

| Agent                                                               | Description                                         | Tech Stack                 |
| ------------------------------------------------------------------- | --------------------------------------------------- | -------------------------- |
| [CrewAI Research agent](crewai-research-agent/)                     | CrewAI research agent                               | CrewAI                     |
| [Google ADK Tool calling agent](google-adk-tool-calling/)           | Function calling agent                              | Google ADK                 |
| [Agno Hacker News Agent](agno-hacker-news-agent/)                   | Analyze hacker news                                 | AgnoAI                     |
| [Agno websearch agent](agno-agents-examples/)                       | Use web search to do research                       | Agno + Duckduckgo          |
| [Llama-index task timer](llamaindex-task-timer/)                    | Calculate time spent on tasks                       | Llama-index                |
| [Pydantic weather agent](pydantic-weather-agent/)                   | Get weather info in realtime                        | Pydantic + Duckduckgo      |
| [n8n E-commerce Data Analyst](n8n-ecommerce-analytics-agent/)       | E-commerce data analysis and reporting              | n8n + Google Workspace     |
| [AWS Strands Weather Agent](aws-strands-weather-agent/)             | Weather assistant using Strands SDK and Nebius LLMs | Strands + Nebius + NWS     |
| [Camel AI Model Comparison Agent](camel-ai-model-comparison-agent/) | Model Comparison Agent using Camel AI Framework     | Camel AI + Nebius + OpenAI |

### Intermediate agents

| Agent                                     | Description                                             | Tech Stack                        |
| ----------------------------------------- | ------------------------------------------------------- | --------------------------------- |
| [Agno multi agent](agno-agents-examples/) | Multiple agents working together to do finance research | Agno + Duckduckgo + Yahoo Finance |
| [Vintage Parts Search](vintage-parts-search/) | Have Hermes Agent build and use its own skill for finding vintage car parts | Hermes Agent + Tavily + Kimi K3 |
| [Motorsports Director](motorsports-director/) | Keep an onboard video player open for every F1 driver on a flying lap, using live timing through MCP | LangChain deepagents + mvf1 + MultiViewer |
| [Customer Support Resolution Agent](langchain/customer_support_resolution_agent/) | Resolve support questions with order lookup, policy RAG, and human ticket escalation | LangChain + Nebius TF + FAISS + Streamlit |
| [LangChain Data Agent PoC](langchain/langchain_data_agent_poc/) | Ask natural language questions over sample business data with safe SQL and charts | LangChain + LangGraph + Nebius TF + SQLite + Streamlit |
| [Meeting Briefing Agent](langchain/meeting_briefing_agent/) | Research a company and generate a cited pre-meeting brief with iterative gap analysis | LangChain + LangGraph + Nebius TF + Tavily + Streamlit |
| [Nebius Travel Planner](langchain/nebius_travel_planner/) | Build grounded itineraries with weather, web research, budgets, currency conversion, and packing prep | LangChain + Nebius TF + Streamlit |
| [Insurance Claims Assistant](langchain/insurance-claims-assistant/) | Drop-any-folder multimodal claims triage: reads PDFs + photos + forms, auto-classifies the documents, confirms the claim with the user, reconciles stated vs evidence, and emits an assessor verdict | LangChain + Nebius TF (Nemotron Ultra 253B + Cosmos3 VLM) + PyMuPDF + Streamlit |
| [OpenCrewBot](mastra/opencrewbot/) | A chat app for your own team of AI bots: each bot has its own open model, tools, `MEMORY.md` and cloud browser, and bots work together in rooms with @mentions and hand-offs | Mastra + Nebius TF + Tavily + Browserbase + Next.js |
| [OpenDuet](mastra/openduet/) | A proactive agent app on open models: bots send a morning brief, check your connected apps while you're away, and wait for your OK before they send, post or pay | Mastra + Nebius TF + Tavily + Browserbase + Composio + Next.js |
| [Jev-Style Typed Decision Model](jev-style-decision-model-glm/) | Typed, probabilistic decisions (route, yes/no, score) read from GLM-5.3 Flash logprobs, with rotation debiasing and a confidence gate for human escalation | Nebius TF (GLM-5.3 Flash) + OpenAI SDK |
| [KubeTrace AI: Kubernetes incident repair with Beam](kubetrace-ai/) | Investigate a checkout failure, patch code, run sandboxed tests and verify a deployed repair with hidden checks | Beam + Nebius TF + OpenAI SDK + Kubernetes |
| [Self-healing Deep Agent](langchain/self-healing-deep-agent/) | A cost-report agent that repairs its own broken tools behind tests, replay and rollback, and knows when to retry, fix its arguments or stop instead, with a 9-situation benchmark against a plain Deep Agent | LangChain Deep Agents + Nebius TF (DeepSeek V4.1 Flash) |
| [Deep Agents Software Factory](langchain/deep-agents-software-factory/) | Three Deep Agents fix a six-ticket backlog in parallel; a plain-code gate with hidden tests decides what merges and a person approves risky changes: 17/18 tickets fixed against 2/18 for a plain Deep Agent | LangChain Deep Agents + Nebius TF (DeepSeek V4.1 Flash) |
| [Python AI Agent With Reflection Beam](beam-python-ai-agent/) | A data analyst agent: Beam answers business questions about a sales CSV by writing and running pandas code through tool calls, with per-run cost tracking and a reasoning-effort sweep | Nebius TF (Reflection Beam) + OpenAI SDK + pandas |
| [Proactive On-Call Agent](langchain/proactive-oncall-agent/) | A cron server wakes Kimi K3.1 Pro to triage an event stream, page a human, request an approved rollback and schedule its own follow-ups, with no chat box | LangChain + Nebius TF (Kimi K3.1 Pro) + croniter + Streamlit |
| [Multi-Agent Orchestrator](langchain/multi-agent-orchestrator/) | Kimi K3.1 Pro plans, reviews and synthesizes while cheap parallel workers do the research, with tiered routing, escalation on revision and a live cost ledger | LangGraph + Nebius TF (Kimi K3.1 Pro + Inkling 2 Small + Nemotron 3.5 Lightning) + Streamlit |

## Agents by framework

### CrewAI

https://www.crewai.com/

| Agent                                           | Description           | Tech Stack |
| ----------------------------------------------- | --------------------- | ---------- |
| [CrewAI Research agent](crewai-research-agent/) | CrewAI research agent | CrewAI     |

### Google ADK (Agent Development Kit)

https://google.github.io/adk-docs/

| Agent                                                     | Description            | Tech Stack |
| --------------------------------------------------------- | ---------------------- | ---------- |
| [Google ADK Tool calling agent](google-adk-tool-calling/) | Function calling agent | Google ADK |

### Agno

https://www.agno.com/

| Agent                                             | Description                                             | Tech Stack                        |
| ------------------------------------------------- | ------------------------------------------------------- | --------------------------------- |
| [Agno Hacker News Agent](agno-hacker-news-agent/) | Analyze hacker news                                     | AgnoAI                            |
| [Agno websearch agent](agno-agents-examples/)     | Use web search to do research                           | Agno + Duckduckgo                 |
| [Agno multi agent](agno-agents-examples/)         | Multiple agents working together to do finance research | Agno + Duckduckgo + Yahoo Finance |

### LangChain

https://docs.langchain.com/

Browse the [LangChain examples](langchain/README.md).

**Deep research examples**

| Agent | Description | Tech Stack |
| ----- | ----------- | ---------- |
| [Deep Agent Example 1](langchain/deep-agent-example-1/) | Deep research agent with planning, virtual file system, and a research sub-agent using DuckDuckGo web search | LangChain deepagents · Nebius TF · DuckDuckGo |
| [Deep Agent Example 2](langchain/deep-agent-example-1/tavily_agent.py) | A Tavily-powered web research variant | LangChain deepagents · Nebius TF · Tavily |
| [Competitive Intelligence Agent](langchain/competitive-intelligence-agent/) | Single-company input → 2-3 competitors picked automatically → pricing/news/sentiment sub-agents → synthesized markdown brief, streamed live in the terminal | LangChain deepagents · Nebius TF · Tavily |
| [Deep PR Reviewer](langchain/pr-review-bot/) | Self-hosted GitHub webhook service that reviews pull requests with correctness and security sub-agents, validates every finding against the diff, and posts a walkthrough plus inline comments | LangChain deepagents · Nebius TF · FastAPI |
| [Self-healing Deep Agent](langchain/self-healing-deep-agent/) | Repairs its own broken tools through a `tool-fixer` sub-agent, keeps a patch only if the tool's tests pass and the failed call replays, and retries, corrects or stops on failures that aren't code bugs | LangChain deepagents · langchain-nebius · Nebius TF |
| [Deep Agents Software Factory](langchain/deep-agents-software-factory/) | Three Deep Agents fix a backlog in parallel in their own git worktrees; a plain-code gate with hidden tests decides what merges, a person approves payments changes, and every rejection becomes a lesson | LangChain deepagents · langchain-nebius · Nebius TF |

**LangChain agents**

| Agent | Description | Tech Stack |
| ----- | ----------- | ---------- |
| [Customer Support Resolution Agent](langchain/customer_support_resolution_agent/) | Resolve support questions with order lookup, policy RAG, and human ticket escalation | LangChain + Nebius TF + FAISS + Streamlit |
| [Customer Support Resolution Agent (v2)](langchain/customer-support-resolution-agent/) | CX ticket resolution with KB search, order lookup, and policy-grounded draft responses | LangChain + Nebius TF |
| [LangChain Data Agent PoC](langchain/langchain_data_agent_poc/) | Natural-language queries over business data with safe read-only SQL and chart suggestions | LangChain + LangGraph + Nebius TF + SQLGlot + Streamlit |
| [Meeting Briefing Agent](langchain/meeting_briefing_agent/) | Research a company and generate a cited pre-meeting brief with iterative gap analysis | LangChain + LangGraph + Nebius TF + Tavily + Streamlit |
| [Nebius Travel Planner](langchain/nebius_travel_planner/) | Build grounded itineraries with weather, web research, budgets, and currency conversion | LangChain + Nebius TF + Streamlit |
| [Voice Agent with Gradium](langchain/voice-agent-gradium-nebius-langchain/) | Conversational pitch and public-speaking coach with browser voice turns | LangChain + Nebius TF + Gradium STT/TTS + FastAPI |
| [Incident Response Agent](langchain/incident-response-agent/) | SRE incident triage with log search, runbook lookup, and typed mitigation plans | LangChain + Nebius TF |
| [Vendor Risk Compliance Agent](langchain/vendor-risk-compliance-agent/) | Vendor questionnaire review producing risk registers from contract evidence | LangChain + Nebius TF |
| [Data Quality Ops Agent](langchain/data-quality-ops-agent/) | Data pipeline investigation with guarded read-only SQL and quality reports | LangChain + Nebius TF |
| [Insurance Claims Assistant](langchain/insurance-claims-assistant/) | Drop-any-folder multimodal claims triage: reads PDFs + photos + forms, auto-classifies the documents, confirms the claim with the user, reconciles stated vs evidence, and emits an assessor verdict | LangChain + Nebius TF (Nemotron Ultra 253B + Cosmos3 VLM) + PyMuPDF + Streamlit |
| [Proactive On-Call Agent](langchain/proactive-oncall-agent/) | A cron server wakes Kimi K3.1 Pro to triage an event stream, page a human, request an approved rollback and schedule its own follow-ups, with no chat box | LangChain + Nebius TF + croniter + Streamlit |
| [Multi-Agent Orchestrator](langchain/multi-agent-orchestrator/) | Kimi K3.1 Pro plans, reviews and synthesizes while cheap parallel workers do the research, with tiered routing, escalation on revision and a live cost ledger | LangGraph + Nebius TF + Streamlit |

---

### Llama-index

https://www.llamaindex.ai/

| Agent                                            | Description                   | Tech Stack  |
| ------------------------------------------------ | ----------------------------- | ----------- |
| [Llama-index task timer](llamaindex-task-timer/) | Calculate time spent on tasks | Llama-index |

### Pydantic AI

https://ai.pydantic.dev/

| Agent                                             | Description                  | Tech Stack            |
| ------------------------------------------------- | ---------------------------- | --------------------- |
| [Pydantic weather agent](pydantic-weather-agent/) | Get weather info in realtime | Pydantic + Duckduckgo |

### Strands Agent

https://strandsagents.com/latest/

| Agent                                                   | Description       | Tech Stack      |
| ------------------------------------------------------- | ----------------- | --------------- |
| [AWS Strands Weather Agent](aws-strands-weather-agent/) | Weather assistant | AWS Strands SDK |

### Camel AI

https://www.camel-ai.org/

| Agent                    | Description                                                         | Tech Stack |
| ------------------------ | ------------------------------------------------------------------- | ---------- |
| [Camel AI Model Comparison Agent](camel-ai-model-comparison-agent/) | Compare  multiple AI models | Camel AI   |

### Mastra

https://mastra.ai/

| Agent | Description | Tech Stack |
| ----- | ----------- | ---------- |
| [OpenCrewBot](mastra/opencrewbot/) | A chat app for your own team of AI bots: each bot has its own open model, tools, `MEMORY.md` and cloud browser, and bots work together in rooms with @mentions and hand-offs | Mastra + Nebius TF + Tavily + Browserbase + Next.js |
| [OpenDuet](mastra/openduet/) | A proactive agent app on open models: bots send a morning brief, check your connected apps while you're away, and wait for your OK before they send, post or pay | Mastra + Nebius TF + Tavily + Browserbase + Composio + Next.js |
