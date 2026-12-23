# Build a voice agent with Bolna and Nebius Token Factory

A caller wants to know if Cedar Bike Shop opens on Sunday. First check the shop's answer directly on Nebius Token Factory. Then use the same prompt and model in a Bolna Web Call. Testing the two paths separately helps you locate a delay or a wrong answer.

Setting this up with a coding agent? Point it at [AGENTS.md](AGENTS.md).

## Requirements

Run commands from `integrations/bolna`. The verification script uses Python 3.9+ and the standard library. You'll need a [Token Factory API key](https://tokenfactory.nebius.com/), a [Bolna account](https://platform.bolna.ai/agent-studio) with credit, a browser and a microphone. No phone number is required. The script makes one billable chat request after checking model availability. Bolna bills separately for its services.

## Test offline

```bash
python3 -m unittest -v
```

This checks the prompt, model selection, streamed text assembly and error handling without a key or network connection.

## Set your API key and verify the model

With [uv](https://docs.astral.sh/uv/), create a local settings file once.

```bash
[ -f .env ] || cp env.example .env
```

Set `NEBIUS_API_KEY` in the ignored `.env` file. Keep it out of the prompt and source code. Then run the check.

```bash
uv run --env-file .env verify.py
```

Without uv, supply the same environment variable through your shell's secret manager and run `python3 verify.py`. For a one-off Bash or Zsh session, you can also enter the key silently at the prompt.

```bash
(read -rs NEBIUS_API_KEY && NEBIUS_API_KEY="$NEBIUS_API_KEY" python3 verify.py)
```

[verify.py](verify.py) checks the catalog, reads [shop.txt](shop.txt), and streams the reply from `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast`. On December 23, 2026, we received this answer.

```text
Are you open on Sunday?
No, we are closed on Sundays.
```

Wording can vary. The script checks for “closed” and a short answer. Read the reply to confirm its meaning. If the model is unavailable, check the [catalog](https://tokenfactory.nebius.com/models) before choosing a replacement in both the script and Bolna.

## Connect Bolna

1. In **Agent Studio**, select **Build from scratch** and **Cascaded**. Set English as the default language. Use “Hi, this is Cedar Bike Shop. How can I help?” as the welcome message. Paste [shop.txt](shop.txt) into the agent canvas.
2. Open **Intelligence → Provider → Add custom LLM**. In the new dialog choose **Nebius**. Enter `https://api.tokenfactory.nebius.com/v1` as the endpoint, `deepseek-ai/DeepSeek-V4.1-Flash-1017-fast` as the model, and `deepseek` as the family. Enter your Token Factory key in the masked field and choose **Add model**. Confirm the full ID under the custom provider.
3. Under **Languages & Voice**, choose Deepgram Nova-3 and ElevenLabs Eleven Turbo v2.5. We used the Sheps Rocky voice. Save the agent.
4. In **Test options → Chat with agent**, ask about Saturday closing time and then “And on Sunday?” Expect four PM and closed. Ask about helmet rentals. The agent should acknowledge that it doesn't know.
5. Choose **Web Call**, allow microphone access and ask about Sunday and tune-ups. End the call. In **Call History → Debug**, compare **Transcript** with your words and confirm that the `llm` response in **Execution logs** shows the same model ID. The fixed greeting alone cannot verify inference.

We tested the dashboard workflow in chat and a browser call. The agent correctly said it was closed on Sundays and quoted forty dollars for a tune-up. The script runs independently of Bolna. It doesn't create an agent or test audio. Telephone calls and dedicated endpoints were outside this test.

## Cleanup

Use fictional details because the call history can retain recordings. Remove the test agent and unused custom model when finished, checking for other agents that may depend on it. Revoke a dedicated test key and remove your local `.env` when you no longer need them.

## Reference

[Bolna's guide to using Nebius Token Factory](https://www.bolna.ai/docs/custom-llm-inference/nebius#use-nebius-token-factory-as-the-llm-for-bolna-agents)
