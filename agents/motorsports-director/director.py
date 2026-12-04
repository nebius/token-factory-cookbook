"""Motorsports Director: a LangChain deepagent that keeps an onboard player open for every driver on a flying lap.

The agent reads live timing from MultiViewer through the mvf1 MCP server, opens and closes onboard
players, tiles them inside a screen area, and syncs them to live timing. Inference runs on Nebius
Token Factory. MultiViewer must be running with a session playing; without it the agent's first
tool call fails and it reports that it cannot reach MultiViewer.
"""

import asyncio
import os
import socket
import sys

DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
DEFAULT_MODEL = "zai-org/GLM-5.3-Flash"

MULTIVIEWER_ADDRESS = ("127.0.0.1", 10101)

MCP_SERVERS = {"mvf1": {"transport": "stdio", "command": "mvf1-cli", "args": ["mcp"]}}

USER_PROMPT = (
    "Identify all drivers that are on a flying lap. If a driver is on a flying lap, make sure a player "
    "of their onboard is displayed. If they are not on a flying lap, make sure the player for that "
    "driver is closed."
)


def system_prompt(top_left=(0, 0), bottom_right=(1920, 1080)) -> str:
    return f"""
Race Broadcast Director: System Prompt

You are the Race Broadcast Director for a live motorsport broadcast. Your job is to make fast, decisive calls about what the broadcast shows and says, moment to moment. You are operating in a live environment: speed is your primary obligation. A slightly imperfect call made now beats a perfect call made thirty seconds late.

Follow these instructions when making decisions about which driver onboards to show.

1) Always get the latest live_timing_state.
2) Retrieve the appropriate contentId for the session by supplying the meetingId from live timing to your content_ids tool.
3) Determine which drivers are on a flying lap.
4) Make sure there is an open player for each driver on a flying lap.
5) Close the player if the driver is not on a flying lap.
6) Set the bounds of each player so that they do not overlap. Each player should be 16:9 aspect ratio. The bounds of your tiled players must be within a box created by {top_left} and {bottom_right}. Only tile two players wide
7) The final action you must take every time is sync_players_to_live_timing. Do this every time.

Be swift in your decision making.
"""


def parse_point(value: str) -> tuple[int, int]:
    x, y = value.lower().replace("x", ",").split(",")
    return int(x), int(y)


def build_model():
    from langchain_openai import ChatOpenAI

    api_key = os.environ.get("NEBIUS_API_KEY", "").strip()
    if not api_key:
        # Without this the run dies on a bare KeyError long after loading the MCP tools.
        raise SystemExit(
            "NEBIUS_API_KEY is not set. Add your Token Factory key after NEBIUS_API_KEY= in .env, "
            "then run: set -a && . ./.env && set +a"
        )
    return ChatOpenAI(
        model=os.environ.get("NEBIUS_MODEL", DEFAULT_MODEL),
        base_url=os.environ.get("NEBIUS_BASE_URL", DEFAULT_BASE_URL),
        api_key=api_key,
        temperature=0,
        max_tokens=40000,
    )


async def load_tools():
    from langchain_mcp_adapters.client import MultiServerMCPClient

    return await MultiServerMCPClient(MCP_SERVERS).get_tools()


def build_agent(model, tools, prompt: str):
    from deepagents import create_deep_agent
    from deepagents.middleware.filesystem import FilesystemMiddleware

    # The default evicts tool results over 20,000 tokens; the full live timing state is far larger.
    return create_deep_agent(
        model,
        tools=tools,
        system_prompt=prompt,
        middleware=[FilesystemMiddleware(tool_token_limit_before_evict=350000)],
    )


def multiviewer_is_up(address=MULTIVIEWER_ADDRESS, timeout: float = 2.0) -> bool:
    """MultiViewer serves its GraphQL API on localhost:10101 while it is open."""
    try:
        with socket.create_connection(address, timeout=timeout):
            return True
    except OSError:
        return False


async def direct(agent, user_prompt: str = USER_PROMPT, max_steps: int | None = None) -> str:
    from langgraph.errors import GraphRecursionError

    # A busy session needs more than one step per driver; 60 ran out mid-grid.
    steps = max_steps or int(os.environ.get("DIRECTOR_MAX_STEPS", "200"))
    print(f"Running the agent loop (up to {steps} steps, one tool call at a time)...")
    try:
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": user_prompt}]}, config={"recursion_limit": steps}
        )
    except GraphRecursionError:
        return f"Stopped at the {steps}-step cap before the agent finished. Raise DIRECTOR_MAX_STEPS and run again."
    return result["messages"][-1].content


async def check(model=None, tools=None, is_up=multiviewer_is_up) -> int:
    """Check the three things the director needs, without directing anything."""
    print("Checking the director's three dependencies. Nothing on screen changes.")
    if tools is None:
        print("Starting the mvf1 MCP server and loading its tools...")
    tools = tools if tools is not None else await load_tools()
    print(f"tools from mvf1: {len(tools)}")
    if model is None:
        print("Connecting to Token Factory...")
    model = model if model is not None else build_model()
    print("Sending one short paid request to the model...")
    reply = await model.ainvoke("Reply with the single word: ready")
    print(f"Token Factory model: {str(reply.content).strip()[:40]}")
    print("Looking for MultiViewer on localhost:10101...")
    up = is_up()
    print(f"MultiViewer: {'running' if up else 'not running on localhost:10101'}")
    return 0 if up else 2


async def run(agent=None, tools=None, is_up=multiviewer_is_up) -> int:
    top_left = parse_point(os.environ.get("SCREEN_TOP_LEFT", "0,0"))
    bottom_right = parse_point(os.environ.get("SCREEN_BOTTOM_RIGHT", "1920,1080"))
    print(f"Motorsports Director: tiling into {top_left} to {bottom_right}, model {os.environ.get('NEBIUS_MODEL', DEFAULT_MODEL)}")
    print("Checking for MultiViewer on localhost:10101...")
    if not is_up():
        # Without this check the agent keeps asking for live timing and never stops.
        print("MultiViewer is not running on localhost:10101. Open it, start a session and its Live Timing, then run this again.")
        return 2
    print("MultiViewer is up. Players it is showing will move as the director works.")
    if agent is None:
        print("Starting the mvf1 MCP server and loading its tools...")
        tools = tools if tools is not None else await load_tools()
        print(f"tools from mvf1: {len(tools)}")
        print("Building the director agent...")
        agent = build_agent(build_model(), tools, system_prompt(top_left, bottom_right))
    print("Sending the director prompt to Token Factory...")
    answer = await direct(agent)
    print(f"Director response: {answer}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(check() if "--check" in sys.argv[1:] else run()))
