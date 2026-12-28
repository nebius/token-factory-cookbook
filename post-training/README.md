[Cookbook](../README.md) / Post-training

# Post-training

Adapt model behavior for a specific task with Nebius Token Factory. Follow the recipe for dataset preparation, training configuration, and evaluation.

| Recipe | Focus |
| --- | --- |
| [Fine-tune Qwen3-1.7B to review pull requests](fine-tune-pr-reviewer/) | Compare four reviewers on 30 synthetic changes, vote on a booking error and test a corrected commit in a temporary Git repository |
| [Read a Barcelona bag tag with Qwen3-0.6B](barcelona-bag-tags/) | Train a LoRA adapter for letter recognition and compare Qwen before and after tuning with Astra and Fable on 160 held-out letters |
| [Fine-tuning Meta-Llama-3.1](fine-tuning-1/) | Prepare data, configure a fine-tuning job, and evaluate the result |
| [Gemma 4 for efficient agentic coding](gemma-4-agentic-coding/) | Distill Kimi-K3 and DeepSeek-V4.1-Flash coding-agent runs into a Gemma 4 LoRA, then measure the change on held-out repositories |
| [Fine-Tuning Inkling 2 Mini with Kimi K3.1 Pro for CSS Bug Fixes](inkling-mini-mobile-repair/) | Train on Kimi-written CSS, then compare both checkpoints in a browser at five widths |

For a related adaptation workflow, see [distillation](../distillation/README.md). For current platform features and supported models, use the [official post-training documentation](https://docs.tokenfactory.nebius.com/post-training/overview).
