export type RunStatus =
  | "queued"
  | "running"
  | "paused"
  | "awaiting_review"
  | "completed"
  | "failed"
  | "cancelled";

export type NodeState =
  | "queued"
  | "ready"
  | "running"
  | "completed"
  | "retry"
  | "failed"
  | "waiting_approval";

export type NodeKind = "supervisor" | "research" | "critic" | "synthesis";

export type ModelId = "gpt-4o-mini" | "gpt-4.1-mini" | "gpt-4o" | "gpt-4.1";

export type SeedDocument = {
  id: string;
  filename: string;
  mediaType: string;
  charCount: number;
  pageCount?: number | null;
  title?: string | null;
  text?: string;
};

export type RunConfig = {
  depth: "survey" | "standard" | "deep";
  sources: "open-web" | "primary" | "mixed";
  budget: "tight" | "standard" | "extended";
  model?: ModelId;
  requirePlanApproval?: boolean;
  allowedDomains?: string[];
  blockedDomains?: string[];
  seedUrls?: string[];
  seedDocuments?: SeedDocument[];
  synthesisGuidance?: string;
};

export type RunLineageRef = {
  id: string;
  question: string;
  status: RunStatus;
  backendStatus?: string;
  hasReport: boolean;
  createdAt: string | null;
  completedAt: string | null;
  config: Partial<RunConfig>;
};

export type FollowUpVettedSource = {
  sourceId: string;
  title: string;
  domain: string;
  url: string;
  publisher: string;
  excerpt: string;
};

export type FollowUpContext = {
  parentRunId: string;
  parentQuestion: string;
  parentReportTitle: string;
  parentSummary: string;
  unresolvedIssues: string[];
  limitations: string[];
  includeParentSources: boolean;
  vettedSources: FollowUpVettedSource[];
};

export type GuardrailProfile = {
  id: string;
  name: string;
  description: string | null;
  allowedDomains: string[];
  blockedDomains: string[];
  defaultDepth: RunConfig["depth"] | null;
  defaultSources: RunConfig["sources"] | null;
  defaultBudget: RunConfig["budget"] | null;
  defaultModel: ModelId | null;
  requirePlanApproval: boolean | null;
  synthesisGuidance: string | null;
  createdAt: string;
  updatedAt: string;
};

export type GuardrailProfileCreateInput = {
  name: string;
  description?: string | null;
  allowedDomains?: string[];
  blockedDomains?: string[];
  defaultDepth?: RunConfig["depth"] | null;
  defaultSources?: RunConfig["sources"] | null;
  defaultBudget?: RunConfig["budget"] | null;
  defaultModel?: ModelId | null;
  requirePlanApproval?: boolean | null;
  synthesisGuidance?: string | null;
};

export type GuardrailProfileUpdateInput = Partial<GuardrailProfileCreateInput>;

export type Run = {
  id: string;
  parentRunId?: string | null;
  parentRun?: RunLineageRef;
  followUps?: RunLineageRef[];
  followUpCount?: number;
  followUpContext?: FollowUpContext;
  question: string;
  status: RunStatus;
  sourceCount: number;
  startedAt: string | null;
  updatedAt: string;
  completedAt: string | null;
  /** Fixed duration for terminal or paused runs. Null while the clock is live. */
  durationMs: number | null;
  /** Seed elapsed time for a live running fixture, measured from page load. */
  liveElapsedMs?: number;
  phase: string;
  errorSummary?: string;
  config: RunConfig;
  /** True when the run exists only in this browser session. */
  preview?: boolean;
  demoMode?: boolean;
  backendStatus?: string;
  hasReport: boolean;
  approval?: RunApproval;
  collected?: CollectedDossier;
  metrics?: RunMetrics;
};

export type RunsSummary = {
  totalRuns: number;
  completedRuns: number;
  activeRuns: number;
  pendingReviewCount: number;
  pendingPlanApprovalCount: number;
  pendingEvidenceApprovalCount: number;
  medianDurationMs: number | null;
  citationCoverage: {
    cited: number;
    claims: number;
    reportCount: number;
  };
  pendingReviewRuns: Run[];
};

export type ToolCallStatus = "ok" | "failed" | "blocked" | "started";

export type ToolCallRecord = {
  id: string;
  taskId: string;
  attempt: number;
  toolName: string;
  status: ToolCallStatus;
  rawStatus: string;
  query: string | null;
  url: string | null;
  expression: string | null;
  target: string;
  latencyMs: number | null;
  retryCount: number;
  cacheHits: number;
  policyBlocked: boolean;
  errorClass: string | null;
  errorMessage: string | null;
  createdAt: string;
  committedAt: string | null;
};

export type ProvenanceEvidence = {
  id: string;
  taskId: string;
  claim: string;
  passage: string;
  evidenceType: string;
  supportStatus: string;
  semanticSupport?: string;
};

export type SourceProvenance = {
  taskId: string | null;
  taskTitle: string | null;
  fetchStatus: string;
  searchQuery: string | null;
  evidence: ProvenanceEvidence[];
  toolCalls?: ToolCallRecord[];
};

export type ReportApprovalAudit = {
  snapshotHash: string | null;
  preDecisionSnapshotHash?: string | null;
  resolvedAt: string | null;
  excludedSourceCount: number;
  excludedEvidenceCount?: number;
  note: string;
};

export type Source = {
  id: string;
  title: string;
  domain: string;
  url: string;
  publisher: string;
  retrievedAt: string;
  excerpt: string;
  origin?: "seed" | string;
  seedKind?: "url" | "document" | string;
  filename?: string;
  provenance?: SourceProvenance;
};

export type NodeError = {
  class: "transient" | "permanent" | "budget" | "schema" | "system";
  message: string;
};

export type GraphNode = {
  id: string;
  kind: NodeKind;
  title: string;
  subtitle: string;
  state: NodeState;
  taskNumber?: number;
  worker: string;
  attempt: number;
  maxAttempts: number;
  durationMs: number | null;
  sourceCount?: number;
  evidence?: { accepted: number; flagged: number };
  summary: string;
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  error?: NodeError;
  sources: Source[];
  toolCalls?: ToolCallRecord[];
  position: { x: number; y: number };
};

export type EdgeTone = "neutral" | "active" | "done" | "failed";

export type GraphEdge = {
  id: string;
  source: string;
  target: string;
  tone: EdgeTone;
};

export type Graph = {
  runId: string;
  nodes: GraphNode[];
  edges: GraphEdge[];
};

export type ActivitySeverity = "info" | "success" | "warning" | "error";

export type ActivityEvent = {
  id: string;
  at: string;
  severity: ActivitySeverity;
  message: string;
  taskId?: string;
  taskLabel?: string;
};

export type ReportBlock =
  | { type: "paragraph"; text: string }
  | { type: "heading"; id?: string; text: string; level?: 2 | 3 }
  | { type: "list"; items: string[] }
  | {
      type: "callout";
      tone?: "findings" | "conflict" | "limitation" | "method";
      title?: string;
      body?: string;
      /** Present on some live-synthesis payloads before body is normalized. */
      text?: string;
    }
  | {
      type: "table";
      caption: string;
      columns: string[];
      rows: string[][];
    };

export type ReportCriticGap = {
  evidenceId: string;
  semanticSupport: string;
  claim: string;
  sourceTitle: string;
};

export type ReportCritic = {
  summary: string;
  issues: string[];
  verdictCounts: {
    supported: number;
    snippetOnly: number;
    unsupported: number;
    supports: number;
    contradicts: number;
    unclear: number;
  };
  gaps: ReportCriticGap[];
};

export type Report = {
  runId: string;
  parentRunId?: string | null;
  parentRun?: RunLineageRef;
  followUps?: RunLineageRef[];
  followUpContext?: FollowUpContext;
  title: string;
  summary: string;
  generatedAt: string;
  citationCoverage: { cited: number; claims: number };
  outline: { id: string; label: string }[];
  blocks: ReportBlock[];
  sources: Source[];
  limitations: string[];
  critic?: ReportCritic | null;
  approvalAudit?: ReportApprovalAudit;
};

export type ShareLink = {
  id: string;
  token: string;
  sharePath: string;
  createdAt: string;
};

export type ShareStatus = {
  runId: string;
  shareable: boolean;
  active: boolean;
  share: ShareLink | null;
};

export type ShareRevokeResult = {
  runId: string;
  active: boolean;
  revoked: boolean;
  revokedAt: string | null;
};

export type SharedReport = {
  sharedAt: string;
  question: string;
  title: string;
  summary: string;
  generatedAt: string;
  completedAt: string | null;
  model: string | null;
  demoMode: boolean;
  citationCoverage: { cited: number; claims: number };
  outline: { id: string; label: string }[];
  blocks: ReportBlock[];
  sources: Source[];
  limitations: string[];
  critic: ReportCritic | null;
  approvalAudit: ReportApprovalAudit | null;
};

export type PlanDiff = {
  added: string[];
  removed: string[];
  modified: {
    taskId: string;
    before: Record<string, unknown>;
    after: Record<string, unknown>;
  }[];
};

export type ApprovalAuditEntry = {
  id: string;
  gate: "plan" | "evidence" | string;
  status: string;
  note: string;
  createdAt: string;
  resolvedAt: string | null;
  snapshotHash: string | null;
  preDecisionSnapshotHash: string | null;
  effectiveSnapshotHash: string | null;
  planDiff: PlanDiff | null;
  allowedDomains: string[] | null;
  blockedDomains: string[] | null;
  excludedSourceIds: string[];
  excludedEvidenceIds: string[];
  targetTaskIds: string[];
  createdTaskIds: string[];
};

export type TraceTask = {
  id: string;
  taskType: string;
  title: string;
  question: string;
  dependencies: string[];
  status: string;
  worker: string;
  attempt: number;
  maxAttempts: number;
  createdAt: string;
  startedAt: string | null;
  completedAt: string | null;
  durationMs: number | null;
  summary: string;
  error?: { class: string; message: string };
  toolCallCount: number;
  sourceCount: number;
  evidenceCount: number;
};

export type TraceSource = Source & {
  fetchStatus: string;
  excluded: boolean;
  producingTaskIds: string[];
};

export type TraceEvidence = ProvenanceEvidence & {
  sourceId: string;
  excluded: boolean;
  createdAt: string;
};

export type TraceCitationProvenance = {
  index: number;
  sourceId: string;
  citedCount: number;
  searchQuery: string | null;
  source: Source & { fetchStatus: string };
  evidence: ProvenanceEvidence[];
  tasks: {
    id: string;
    title: string;
    question: string;
    status: string;
    searchQuery: string | null;
  }[];
  toolCalls: ToolCallRecord[];
};

export type RunTrace = {
  run: {
    id: string;
    question: string;
    status: RunStatus;
    backendStatus: string;
    phase: string;
    errorSummary: string | null;
    config: Partial<RunConfig>;
    caps: { toolCallCap: number; iterationCap: number };
    metrics: {
      toolCalls: number;
      toolCallCap: number;
      iterations: number;
      iterationCap: number;
      retries: number;
    };
    createdAt: string | null;
    startedAt: string | null;
    updatedAt: string | null;
    completedAt: string | null;
    durationMs: number | null;
    hasReport: boolean;
  };
  plan: {
    proposedTasks: PlanApprovalTask[];
    executedTasks: PlanApprovalTask[];
    diff: PlanDiff | null;
    preDecisionPlanHash: string | null;
    effectivePlanHash: string | null;
    replanCount: number;
    guardrails: {
      allowedDomains: string[];
      blockedDomains: string[];
    };
  };
  tasks: TraceTask[];
  toolCalls: ToolCallRecord[];
  sources: TraceSource[];
  evidence: TraceEvidence[];
  approvals: ApprovalAuditEntry[];
  citations: TraceCitationProvenance[];
};

export type EvalStatus = "passed" | "partial" | "failed" | "not_run";

export type EvaluationScope = "all" | "benchmarks" | "runs";

export type EvaluationMode = "auto" | "demo" | "live";

export type EvaluationFault =
  | "timeout"
  | "rate_limit"
  | "malformed_output"
  | "database_interrupt"
  | "worker_crash";

export type EvaluationRunRequest = {
  questionIds: "all" | string[];
  autoApprove?: boolean;
  fault?: EvaluationFault | null;
  model?: ModelId;
  depth?: RunConfig["depth"];
  budget?: RunConfig["budget"];
  mode?: EvaluationMode;
};

export type EvaluationRunResponse = {
  suiteVersion: string;
  suiteExecution: string;
  mode: "demo" | "live";
  model: string | null;
  runIds: Record<string, string>;
};

export type BenchmarkRow = {
  id: string;
  question: string;
  category: "Technical" | "Factual" | "Science" | "History" | "Current";
  completion: "yes" | "no" | null;
  citation: { supported: number; sampled: number } | null;
  recovery: string;
  status: EvalStatus;
  notes: string;
  rubric: string;
  latestRunId?: string | null;
  latestRunStatus?: string | null;
  latestRunPhase?: string | null;
  activeRunId?: string | null;
  activePhase?: string | null;
  coverage?: { supported: number; required: number } | null;
  toolCalls?: number | null;
  model?: string | null;
  simulated?: boolean | null;
  costEstimate?: string | null;
};

export type ActiveBenchmarkRun = {
  runId: string;
  questionId: string;
  suiteExecution: string;
  backendStatus: string;
  phase: string;
  fault: string | null;
  simulated: boolean;
  model: string | null;
  createdAt: string;
};

export type EvaluatedUserRun = {
  runId: string;
  question: string;
  backendStatus: string;
  phase: string;
  status: "passed" | "partial" | "failed" | "running";
  completion: "yes" | "no" | null;
  citation: { supported: number; sampled: number } | null;
  coverage: { supported: number; required: number } | null;
  toolCalls: number;
  retries: number;
  recovery: string;
  model: string | null;
  simulated: boolean;
  tokenCount: number;
  costEstimate: string | null;
  durationMs: number | null;
  createdAt: string;
  hasReport: boolean;
  notes: string;
};

export type EvaluationCounts = {
  benchmarksScored: number;
  benchmarksActive: number;
  benchmarksTotal: number;
  userRunsScored: number;
  userRunsActive: number;
};

export type HistoryPoint = {
  label: string;
  completion: number;
};

export type RecoveryBar = {
  label: string;
  recovered: number;
  total: number;
};

export type EfficiencyPoint = {
  id: string;
  label?: string;
  runId?: string;
  kind?: "benchmark" | "run";
  toolCalls: number;
  citationPrecision: number;
  coverage: number;
};

export type EvaluationMetric = {
  id: string;
  label: string;
  numerator: number;
  denominator: number;
  hint: string;
  /** Present only when history points support a comparison. */
  trend?: string;
  /** Optional formatted string for non-percentage metrics such as Cost. */
  displayValue?: string;
  detail?: string;
};

export type EvaluationFixture = {
  suiteVersion: string;
  scope?: EvaluationScope;
  historyKind?: "suites" | "runs";
  methodology?: string[];
  metrics: EvaluationMetric[];
  history: HistoryPoint[];
  recovery: RecoveryBar[];
  efficiency: EfficiencyPoint[];
  benchmarks: BenchmarkRow[];
  userRuns?: EvaluatedUserRun[];
  activeRuns?: ActiveBenchmarkRun[];
  counts?: EvaluationCounts;
};

export type RunMetrics = {
  toolCalls: number;
  toolCallCap?: number;
  iterations: number;
  iterationCap?: number;
  retries: number;
  promptTokens: number | null;
  completionTokens: number | null;
  costEstimate: string | null;
  costLabel: string;
};

export type CollectedFinding = {
  taskId: string;
  title: string;
  question: string;
  status: string;
  summary: string;
};

export type CollectedSource = Source & {
  fetchStatus: string;
  injectionFlagged?: boolean;
  injectionSeverity?: string;
};

export type CollectedPassage = {
  id: string;
  taskId: string;
  sourceId: string;
  claim: string;
  passage: string;
  evidenceType: string;
  supportStatus: string;
  title: string;
  url: string;
  domain: string;
  publisher: string;
  excerpt: string;
  semanticSupport?: string;
  injectionFlagged?: boolean;
  injectionSeverity?: string;
};

export type CriticJudgment = {
  evidenceId: string;
  supportStatus?: string;
  semanticSupport?: string;
};

export type CriticGap = {
  evidenceId: string;
  semanticSupport: string;
};

export type CollectedCritic = {
  summary: string;
  issues: string[];
  failedTasks: string[];
  revisionsIgnored: string[];
  judgments: CriticJudgment[];
  gaps: CriticGap[];
};

export type CollectedDossier = {
  findings: CollectedFinding[];
  sources: CollectedSource[];
  evidence: CollectedPassage[];
  critic: CollectedCritic | null;
};

export type PlanApprovalTask = {
  id: string;
  title: string;
  question: string;
  taskType: "research" | "critic" | "synthesis" | string;
  dependencies: string[];
};

export type EditablePlanTaskInput = {
  id?: string;
  title: string;
  question: string;
};

export type ApprovePlanInput = {
  note?: string;
  planSnapshotHash?: string;
  tasks?: EditablePlanTaskInput[];
  allowedDomains?: string[];
  blockedDomains?: string[];
  seedUrls?: string[];
  seedDocuments?: SeedDocument[];
};

export type ApprovalDecisionOptions = {
  excludedSourceIds?: string[];
  excludedEvidenceIds?: string[];
  targetTaskIds?: string[];
};

export type RunApproval = {
  gate?: "plan" | "evidence";
  status: string;
  note: string;
  unresolved: string[];
  outline: { id: string; label: string }[];
  snapshotHash?: string;
  planSnapshotHash?: string;
  tasks?: PlanApprovalTask[];
  allowedDomains?: string[];
  blockedDomains?: string[];
  seedUrls?: string[];
  seedDocuments?: SeedDocument[];
  replanCount?: number;
  maxReplans?: number;
  excludedSourceIds?: string[];
  excludedEvidenceIds?: string[];
  targetTaskIds?: string[];
  collected?: CollectedDossier;
};

export type HealthStatus = {
  status: string;
  demoMode: boolean;
  database: string;
  provider: string;
};

export type ApprovalDecision = {
  decision: "approved" | "revision";
  note: string;
  at: string;
};

export type ControlPreview = {
  status: RunStatus;
  note: string;
};

export type UserRole = "user" | "admin";

export type AuthUser = {
  id: string;
  email: string;
  name: string | null;
  role: UserRole;
  hasPassword: boolean;
  providers: string[];
  createdAt: string;
};

export type AuthSession = {
  authenticated: boolean;
  user: AuthUser | null;
  googleOAuthEnabled: boolean;
};

export type SseTicketResponse = {
  ticket: string;
  expiresIn: number;
};

export type GuardEventDecision =
  | "allow"
  | "reject"
  | "shadow_reject"
  | "error_reject"
  | "error_allow";

export type GuardEventLayer =
  | "rate_limit"
  | "deterministic"
  | "llm_gate"
  | "secondary_input"
  | "demo_skip";

export type GuardEventItem = {
  id: string;
  createdAt: string;
  userId: string | null;
  userEmail: string | null;
  userName: string | null;
  decision: GuardEventDecision | string;
  layer: GuardEventLayer | string;
  reason: string;
  mode: "enforce" | "shadow" | "off" | string;
  confidence: number | null;
  model: string | null;
  latencyMs: number;
  promptTokens: number | null;
  completionTokens: number | null;
  promptSha256: string;
  promptPreview: string | null;
  matchedRule: string | null;
  errorSummary: string | null;
};

export type GuardEventSummary = {
  totalEvents: number;
  allowedCount: number;
  rejectedCount: number;
  shadowRejectedCount: number;
  errorCount: number;
  avgLatencyMs: number;
  topReasons: { reason: string; count: number }[];
  byLayer: { layer: string; count: number }[];
};

export type GuardEventConfig = {
  mode: string;
  failMode: string;
  model: string;
  auditDbEnabled: boolean;
  storePreviewEnabled: boolean;
  rateLimit: number;
  rateWindowSeconds: number;
};

export type GuardEventsResponse = {
  events: GuardEventItem[];
  nextCursor: string | null;
  summary: GuardEventSummary;
  config: GuardEventConfig;
};

export type GuardEventsQuery = {
  limit?: number;
  cursor?: string | null;
  decision?: GuardEventDecision | "";
  layer?: GuardEventLayer | "";
  reason?: string;
  mode?: "enforce" | "shadow" | "off" | "";
  userId?: string;
  q?: string;
  sinceHours?: number | null;
};

export type BillingPlanTier = "free" | "pro";
export type BillingInterval = "month" | "year";
export type BillingPackCode = "pack_small" | "pack_large";

export type BillingSubscriptionStatus =
  | "free"
  | "trialing"
  | "active"
  | "past_due"
  | "canceled"
  | "unpaid"
  | "incomplete"
  | "incomplete_expired"
  | "paused";

export type BillingPlanCatalogItem = {
  tier: BillingPlanTier;
  name: string;
  description: string;
  monthlyRuns: number;
  monthlyPriceCents: number;
  annualPriceCents: number;
  annualSavingsPercent: number;
  allowedModels: ModelId[];
  allowedBudgets: RunConfig["budget"][];
  allowedDepths: RunConfig["depth"][];
  monthlyAvailable: boolean;
  annualAvailable: boolean;
  features: string[];
};

export type BillingPackCatalogItem = {
  code: BillingPackCode;
  name: string;
  runs: number;
  priceCents: number;
  currency: string;
  available: boolean;
  neverExpires: boolean;
};

export type BillingCatalog = {
  billingEnabled: boolean;
  currency: string;
  plans: BillingPlanCatalogItem[];
  packs: BillingPackCatalogItem[];
};

export type BillingUsage = {
  runsUsed: number;
  runsLimit: number | null;
  remainingIncluded: number | null;
  creditBalance: number;
  totalAvailable: number | null;
  unlimited: boolean;
  periodStart: string;
  periodEnd: string;
};

export type BillingEntitlements = {
  allowedModels: ModelId[];
  allowedBudgets: RunConfig["budget"][];
  allowedDepths: RunConfig["depth"][];
};

export type BillingSummary = {
  billingEnabled: boolean;
  planTier: BillingPlanTier;
  effectiveTier: "free" | "pro" | "admin" | "unlimited";
  billingInterval: BillingInterval | null;
  subscriptionStatus: BillingSubscriptionStatus;
  cancelAtPeriodEnd: boolean;
  canceledAt: string | null;
  currentPeriodStart: string;
  currentPeriodEnd: string;
  paymentFailedAt: string | null;
  pastDueGraceActive: boolean;
  pastDueBlocked: boolean;
  graceEndsAt: string | null;
  canManageBilling: boolean;
  usage: BillingUsage;
  entitlements: BillingEntitlements;
};

export type CheckoutRequest =
  | { kind: "subscription"; plan: "pro"; interval: BillingInterval }
  | { kind: "pack"; packCode: BillingPackCode };

export type CheckoutResponse = {
  url: string;
  sessionId: string;
};

export type CheckoutSyncResponse = {
  synced: boolean;
  mode: string;
  creditsGranted: number;
  summary: BillingSummary;
};

export type PortalResponse = {
  url: string;
};

export type AdminBillingWebhookStatus =
  | "processing"
  | "processed"
  | "ignored"
  | "failed";

export type AdminBillingConfig = {
  billingEnabled: boolean;
  stripeApiVersion: string;
  stripeKeyConfigured: boolean;
  webhookSecretConfigured: boolean;
  proMonthlyConfigured: boolean;
  proAnnualConfigured: boolean;
  packSmallConfigured: boolean;
  packLargeConfigured: boolean;
  freeMonthlyRunLimit: number;
  proMonthlyRunLimit: number;
  pastDueGraceDays: number;
};

export type AdminBillingOverview = {
  accounts: {
    totalUsers: number;
    totalAccounts: number;
    byPlan: Record<string, number>;
    byStatus: Record<string, number>;
    cancelingAtPeriodEnd: number;
    pastDue: number;
  };
  credits: {
    outstandingBalance: number;
    totalPurchased: number;
    totalConsumed: number;
    totalRefunded: number;
    totalAdminGranted: number;
    ledgerEntryCount: number;
  };
  webhooks: {
    total: number;
    byStatus: Record<string, number>;
    failedLast24h: number;
    lastReceivedAt: string | null;
  };
  config: AdminBillingConfig;
};

export type AdminBillingAccountItem = {
  id: string;
  userId: string;
  userEmail: string;
  userName: string | null;
  userRole: "member" | "admin";
  planTier: BillingPlanTier;
  billingInterval: BillingInterval | null;
  subscriptionStatus: BillingSubscriptionStatus;
  cancelAtPeriodEnd: boolean;
  canceledAt: string | null;
  paymentFailedAt: string | null;
  currentPeriodStart: string | null;
  currentPeriodEnd: string | null;
  runsUsed: number;
  runsLimit: number | null;
  creditBalance: number;
  stripeCustomerId: string | null;
  stripeSubscriptionId: string | null;
  updatedAt: string | null;
};

export type AdminBillingAccountsQuery = {
  limit?: number;
  cursor?: string;
  planTier?: BillingPlanTier;
  status?: BillingSubscriptionStatus;
  q?: string;
};

export type AdminBillingAccountsResponse = {
  accounts: AdminBillingAccountItem[];
  nextCursor: string | null;
};

export type AdminBillingWebhookItem = {
  eventId: string;
  eventType: string;
  apiVersion: string | null;
  status: AdminBillingWebhookStatus;
  stripeCreatedAt: string | null;
  receivedAt: string | null;
  processedAt: string | null;
  stripeCustomerId: string | null;
  stripeSubscriptionId: string | null;
  userId: string | null;
  userEmail: string | null;
  payloadSha256: string;
  errorSummary: string | null;
};

export type AdminBillingWebhooksQuery = {
  limit?: number;
  cursor?: string;
  status?: AdminBillingWebhookStatus;
  eventType?: string;
  q?: string;
  sinceHours?: number;
};

export type AdminBillingWebhooksResponse = {
  events: AdminBillingWebhookItem[];
  nextCursor: string | null;
};
