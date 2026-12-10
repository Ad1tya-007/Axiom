"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "@ui-sdk/react/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@ui-sdk/react/select";
import {
  SegmentedControl,
  SegmentedControlIndicator,
  SegmentedControlItem,
} from "@ui-sdk/react/segmented-control";
import { Textarea } from "@ui-sdk/react/textarea";
import { ArrowRight, ChevronDown } from "lucide-react";
import { modelOptions } from "@/lib/formatters";
import type { ModelId, RunConfig } from "@/lib/types";
import { useWorkspace } from "@/lib/workspace";

const budgets = [
  { value: "tight", label: "Tight · 12 calls" },
  { value: "standard", label: "Standard · 30 calls" },
  { value: "extended", label: "Extended · 60 calls" },
] as const;

const sourceOptions = [
  { value: "open-web", label: "Open web" },
  { value: "primary", label: "Primary literature" },
  { value: "mixed", label: "Mixed sources" },
] as const;

export function PromptComposer() {
  const router = useRouter();
  const { startRun } = useWorkspace();
  const [question, setQuestion] = useState("");
  const [depth, setDepth] = useState<RunConfig["depth"]>("standard");
  const [sources, setSources] = useState<RunConfig["sources"]>("mixed");
  const [budget, setBudget] = useState<RunConfig["budget"]>("standard");
  const [model, setModel] = useState<ModelId>("gpt-4o-mini");
  const [error, setError] = useState("");

  async function submit() {
    const trimmed = question.trim();
    if (!trimmed) {
      setError("Enter a question before starting research.");
      return Promise.resolve();
    }
    setError("");
    try {
      const run = await startRun({ question: trimmed, config: { depth, sources, budget, model } });
      setQuestion("");
      router.push(`/runs/${run.id}`);
    } catch {
      setError("The API did not accept the run. Nothing was stored in this browser.");
    }
  }

  return (
    <form
      className="composer"
      onSubmit={(event) => event.preventDefault()}
    >
      <label className="sr-only" htmlFor="research-question">
        Research question
      </label>
      <Textarea
        id="research-question"
        value={question}
        onValueChange={(value) => {
          setQuestion(value);
          if (error) setError("");
        }}
        placeholder="What would you like to investigate?"
        rows={4}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? "composer-error" : "composer-hint"}
      />
      <div className="composer-row">
        <div className="composer-controls">
          <div className="field">
            <span className="meta-label" id="depth-label">Depth</span>
            <SegmentedControl
              aria-labelledby="depth-label"
              value={depth}
              onValueChange={(value) => value && setDepth(value as RunConfig["depth"])}
            >
              <SegmentedControlIndicator />
              <SegmentedControlItem value="survey">Survey</SegmentedControlItem>
              <SegmentedControlItem value="standard">Standard</SegmentedControlItem>
              <SegmentedControlItem value="deep">Deep</SegmentedControlItem>
            </SegmentedControl>
          </div>
          <div className="field">
            <span className="meta-label" id="source-label">Sources</span>
            <Select value={sources} onValueChange={(value) => value && setSources(value as RunConfig["sources"])}>
              <SelectTrigger aria-labelledby="source-label">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {sourceOptions.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="field">
            <span className="meta-label" id="budget-label">Budget</span>
            <Select value={budget} onValueChange={(value) => value && setBudget(value as RunConfig["budget"])}>
              <SelectTrigger aria-labelledby="budget-label">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {budgets.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="field">
            <span className="meta-label" id="model-label">Model</span>
            <Select value={model} onValueChange={(value) => value && setModel(value as ModelId)}>
              <SelectTrigger aria-labelledby="model-label">
                <SelectValue />
                <ChevronDown aria-hidden="true" />
              </SelectTrigger>
              <SelectContent>
                {modelOptions.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        <span className="char-count meta">{question.length}</span>
        <Button className="btn btn-primary" onClick={() => submit()} pendingAnnouncement="Starting research" type="button">
          <span data-show="idle">
            Start research
            <ArrowRight aria-hidden="true" />
          </span>
          <span data-show="pending">Starting…</span>
        </Button>
      </div>
      <p id="composer-hint" className="meta" style={{ marginTop: 8 }}>
        Stronger models (such as gpt-4.1 or gpt-4o) produce better research plans and cited reports, with higher cost and slower speed.
      </p>
      {error ? (
        <p id="composer-error" role="alert" style={{ margin: "6px 0 0", color: "var(--status-error)", fontSize: 13 }}>
          {error}
        </p>
      ) : null}
    </form>
  );
}
