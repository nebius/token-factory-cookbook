[Cookbook](../README.md) / Tool calling

# Tool calling

Connect model responses to application functions and external tools with Nebius Token Factory.

Start with the [function calling explanation](function-calling-explained.md), then choose an example:

| Recipe | What it demonstrates |
| --- | --- |
| [Simple function calling](function_calling_1.ipynb) | Define a function and handle the model's tool request |
| [Tavily tool calling](tavily_tool_calling.ipynb) | Give a research workflow access to web search |
| [Tool-calling leaderboard](../evaluations/tool-calling-leaderboard/README.md) | Score every live model on choosing among 108 tools, with accuracy, latency and cost, then compare a shortlist on your own tools |
| [Splitter Lite](../apps/splitter-lite/) | Read bills with a vision model, calculate shares with tools, and validate the result |

## Setup

Follow [environment setup](../start-here/setup.md), then install the dependencies specified in the chosen example. Keep API keys in your environment or the recipe's ignored `.env` file. The Tavily example also requires a Tavily key.

## Continue building

- [Agent examples](../agents/README.md)
- [API examples](../api/README.md)
- [Token Factory documentation](https://docs.tokenfactory.nebius.com/)
