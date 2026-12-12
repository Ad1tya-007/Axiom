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
import { ArrowRight, ArrowUpRight, ChevronDown, Cpu, Gauge, Globe } from "lucide-react";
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

const starterPrompts = [
  "How does Postgres replay a WAL record after a crash?",
  "How have evaluation suites measured citation faithfulness since 2023?",
  "Can single-node SQLite replace PostgreSQL for checkpointed agent runs?",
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

  function applyStarter(prompt: string) {
    setQuestion(prompt);
    setError("");
    const input = document.getElementById("research-question");
    if (input instanceof HTMLTextAreaElement) {
      input.focus();
    }
  }

  return (
    <div className="composer-wrap">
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
          onKeyDown={(event) => {
            if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
              event.preventDefault();
              void submit();
            }
          }}
          placeholder="Ask anything to research deeply…"
          rows={3}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? "composer-error" : "composer-hint"}
        />

        <div className="composer-row">
          <div className="composer-controls">
            <div className="composer-pill-group">
              <span className="sr-only" id="depth-label">Depth</span>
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

            <div className="composer-select">
              <span className="sr-only" id="source-label">Sources</span>
              <Select value={sources} onValueChange={(value) => value && setSources(value as RunConfig["sources"])}>
                <SelectTrigger className="composer-trigger" aria-labelledby="source-label">
                  <Globe aria-hidden="true" className="trigger-icon" />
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

            <div className="composer-select">
              <span className="sr-only" id="budget-label">Budget</span>
              <Select value={budget} onValueChange={(value) => value && setBudget(value as RunConfig["budget"])}>
                <SelectTrigger className="composer-trigger" aria-labelledby="budget-label">
                  <Gauge aria-hidden="true" className="trigger-icon" />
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

            <div className="composer-select">
              <span className="sr-only" id="model-label">Model</span>
              <Select value={model} onValueChange={(value) => value && setModel(value as ModelId)}>
                <SelectTrigger className="composer-trigger" aria-labelledby="model-label">
                  <Cpu aria-hidden="true" className="trigger-icon" />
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

          <div className="composer-submit-group">
            {question.length > 0 ? (
              <span className="char-count meta">{question.length}</span>
            ) : null}
            <Button
              className="btn btn-primary composer-submit"
              onClick={() => submit()}
              pendingAnnouncement="Starting research"
              type="button"
            >
              <span data-show="idle">
                Start research
                <ArrowRight aria-hidden="true" />
              </span>
              <span data-show="pending">Starting…</span>
            </Button>
          </div>
        </div>
      </form>

      {error ? (
        <p id="composer-error" role="alert" className="composer-error">
          {error}
        </p>
      ) : (
        <p id="composer-hint" className="composer-hint">
          Stronger models such as gpt-4.1 or gpt-4o produce deeper research plans and cited reports, with higher cost and latency. Press ⌘↵ to submit.
        </p>
      )}

      <div className="starter-strip" aria-label="Suggested research questions">
        {starterPrompts.map((prompt) => (
          <button
            key={prompt}
            type="button"
            className="starter-chip"
            onClick={() => applyStarter(prompt)}
          >
            <span>{prompt}</span>
            <ArrowUpRight aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  );
}
