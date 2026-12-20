export type PromptFeedbackTone =
  | "guidance"
  | "blocked"
  | "rate_limit"
  | "service"
  | "billing";

export type PromptFeedback = {
  title: string;
  message: string;
  code?: string;
  reason?: string;
  suggestion?: string;
  retryAfter?: number;
  actionLabel?: string;
  actionHref?: string;
  tone: PromptFeedbackTone;
};

const MIN_CLIENT_PROMPT_LENGTH = 8;
const NON_SPACED_SCRIPT = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u0e00-\u0e7f]/g;

export function validateComposerPrompt(raw: string): PromptFeedback | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return {
      title: "Enter a question",
      message: "Enter a research question before starting research.",
      reason: "empty_prompt",
      tone: "guidance",
    };
  }
  const nonSpaced = trimmed.match(NON_SPACED_SCRIPT)?.length ?? 0;
  if (nonSpaced < 6 && trimmed.length < MIN_CLIENT_PROMPT_LENGTH) {
    return {
      title: "Add a bit more detail",
      message:
        "Your prompt is too short to plan multi-source research. Add a few more words about what you want to investigate.",
      reason: "too_short",
      tone: "guidance",
    };
  }
  return null;
}

type ErrorLike = {
  status?: number;
  code?: string;
  message?: string;
  reason?: string;
  suggestion?: string;
  retryAfter?: number;
  upgradePath?: string;
  requiredPlan?: string;
};

export function formatRejectionFeedback(caught: unknown): PromptFeedback {
  const err = (caught && typeof caught === "object" ? caught : {}) as ErrorLike;
  const status = typeof err.status === "number" ? err.status : 0;
  const code = typeof err.code === "string" ? err.code : undefined;
  const reason = typeof err.reason === "string" ? err.reason : undefined;
  const suggestion =
    typeof err.suggestion === "string" && err.suggestion.trim()
      ? err.suggestion.trim()
      : undefined;
  const retryAfter =
    typeof err.retryAfter === "number" && Number.isFinite(err.retryAfter) && err.retryAfter > 0
      ? err.retryAfter
      : undefined;
  const upgradePath =
    typeof err.upgradePath === "string" && err.upgradePath.startsWith("/")
      ? err.upgradePath
      : undefined;
  const fallbackMessage =
    typeof err.message === "string" && err.message.trim()
      ? err.message.trim()
      : "The API did not accept the run. Nothing was stored in this browser.";

  if (
    status === 402 ||
    code === "quota_exceeded" ||
    code === "plan_feature_required" ||
    code === "payment_past_due"
  ) {
    if (code === "payment_past_due") {
      return {
        title: "Subscription payment past due",
        message: fallbackMessage,
        code,
        actionLabel: "Update payment method",
        actionHref: upgradePath ?? "/settings?section=billing",
        tone: "billing",
      };
    }
    if (code === "plan_feature_required") {
      return {
        title: "Pro plan required",
        message: fallbackMessage,
        code,
        actionLabel: "Upgrade to Pro",
        actionHref: upgradePath ?? "/pricing",
        tone: "billing",
      };
    }
    return {
      title: "Run quota reached",
      message: fallbackMessage,
      code: code ?? "quota_exceeded",
      actionLabel: err.requiredPlan === "pack" ? "Buy top-up credits" : "Upgrade or buy credits",
      actionHref: upgradePath ?? "/pricing",
      tone: "billing",
    };
  }

  if (status === 429 || code === "rate_limited") {
    return {
      title: "Too many runs started",
      message: fallbackMessage,
      reason: reason ?? "rate_limited",
      retryAfter,
      tone: "rate_limit",
    };
  }

  if (status === 503 || code === "prompt_guard_unavailable") {
    return {
      title: "Prompt check temporarily unavailable",
      message: fallbackMessage,
      reason: reason ?? "classifier_unavailable",
      tone: "service",
    };
  }

  if (reason === "prompt_injection" || reason === "abusive_or_harmful") {
    return {
      title: "Prompt blocked",
      message: fallbackMessage,
      reason,
      tone: "blocked",
    };
  }

  if (code === "prompt_rejected") {
    const titleByReason: Record<string, string> = {
      too_vague: "Try a more specific question",
      random_statement: "Needs a research question",
      non_research_chat: "Best suited for research questions",
      gibberish: "Could not understand prompt",
      too_short: "Add a bit more detail",
      trivial_filler: "Needs a research question",
      empty_prompt: "Enter a question",
    };
    return {
      title: (reason && titleByReason[reason]) || "Needs a clearer research question",
      message: fallbackMessage,
      reason,
      suggestion,
      tone: "guidance",
    };
  }

  return {
    title: "Could not start run",
    message: fallbackMessage,
    reason,
    suggestion,
    tone: "blocked",
  };
}
