// One mark for both themes: the mascot reads on light and dark surfaces.
export const OPENUI_LOGO = "/openui-logo.svg";

// No icon: starters show the default lightbulb.
export const STARTERS = [
  {
    displayText: "Triage INC-2041",
    prompt: "Triage INC-2041: what broke, who is affected, and what should on-call do next?",
  },
  {
    displayText: "What's on fire right now?",
    prompt: "Show me every open incident, most severe first, with how long each has been open.",
  },
  {
    displayText: "Did the deploy do it?",
    prompt:
      "Compare checkout-api p95 latency and error rate before and after the 09:42 deploy, and show what that deploy changed.",
  },
  {
    displayText: "Draft a status update",
    prompt: "Draft a customer-facing status page update for INC-2041.",
  },
];
