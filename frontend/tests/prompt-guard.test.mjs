import assert from "node:assert/strict";
import test from "node:test";

import {
  formatRejectionFeedback,
  validateComposerPrompt,
} from "../lib/prompt-guard.ts";

test("validateComposerPrompt catches empty and overly short prompts while allowing valid queries", () => {
  const empty = validateComposerPrompt("   ");
  assert.equal(empty?.reason, "empty_prompt");

  const short = validateComposerPrompt("hi");
  assert.equal(short?.reason, "too_short");

  assert.equal(validateComposerPrompt("Compare Raft vs Paxos"), null);
  assert.equal(validateComposerPrompt("量子計算機の仕組みは？"), null);
});

test("formatRejectionFeedback maps prompt_rejected with suggested rewrite to guidance feedback", () => {
  const fb = formatRejectionFeedback({
    status: 422,
    code: "prompt_rejected",
    reason: "too_vague",
    message: "Your prompt is too broad.",
    suggestion: "How have LFP batteries compared to NMC batteries in EVs since 2022?",
  });
  assert.equal(fb.tone, "guidance");
  assert.equal(fb.title, "Try a more specific question");
  assert.equal(
    fb.suggestion,
    "How have LFP batteries compared to NMC batteries in EVs since 2022?",
  );
});

test("formatRejectionFeedback maps injection blocks, 503 fail-closed, and 429 rate limits", () => {
  const blocked = formatRejectionFeedback({
    status: 422,
    code: "prompt_rejected",
    reason: "prompt_injection",
    message: "Override attempt blocked.",
  });
  assert.equal(blocked.tone, "blocked");
  assert.equal(blocked.title, "Prompt blocked");
  assert.equal(blocked.suggestion, undefined);

  const unavailable = formatRejectionFeedback({
    status: 503,
    code: "prompt_guard_unavailable",
    message: "Unable to validate right now.",
  });
  assert.equal(unavailable.tone, "service");
  assert.equal(unavailable.title, "Prompt check temporarily unavailable");

  const limited = formatRejectionFeedback({
    status: 429,
    code: "rate_limited",
    message: "Too many runs.",
    retryAfter: 45,
  });
  assert.equal(limited.tone, "rate_limit");
  assert.equal(limited.retryAfter, 45);
});

test("formatRejectionFeedback maps 402 quota, feature gate, and past_due errors to billing tone", () => {
  const quota = formatRejectionFeedback({
    status: 402,
    code: "quota_exceeded",
    message: "You have used all 5 Free runs.",
    upgradePath: "/pricing",
    requiredPlan: "pro",
  });
  assert.equal(quota.tone, "billing");
  assert.equal(quota.title, "Run quota reached");
  assert.equal(quota.actionHref, "/pricing");
  assert.match(quota.actionLabel ?? "", /Upgrade|credits/i);

  const feature = formatRejectionFeedback({
    status: 402,
    code: "plan_feature_required",
    message: "Model gpt-4.1 requires Pro.",
    upgradePath: "/pricing",
  });
  assert.equal(feature.tone, "billing");
  assert.equal(feature.title, "Pro plan required");

  const pastDue = formatRejectionFeedback({
    status: 402,
    code: "payment_past_due",
    message: "Payment past due.",
    upgradePath: "/settings?section=billing",
  });
  assert.equal(pastDue.tone, "billing");
  assert.equal(pastDue.title, "Subscription payment past due");
  assert.equal(pastDue.actionHref, "/settings?section=billing");
});
