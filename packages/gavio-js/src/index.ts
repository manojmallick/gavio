/**
 * Gavio — the open standard AI gateway for production systems.
 *
 * Public API surface (v0.1.0):
 *
 *     import { Gateway, GavioRequest, GavioResponse, Provider } from 'gavio'
 *
 * See https://gavio.io for documentation. MIT licensed.
 */

export { VERSION } from './version.js'

export {
  ControlPlaneClient,
  ControlPlaneError,
  loadControlPlaneConfig,
  unavailableConfig,
} from './control-plane.js'
export type {
  ControlPlaneFailMode,
  ControlPlaneOptions,
  ControlPlaneRuntimeConfig,
} from './control-plane.js'

export { Gateway } from './gateway.js'
export type { GatewayOptions, CompleteOptions, EmbedOptions } from './gateway.js'

export { Inspector } from './inspector/inspector.js'
export { buildCostReconciliationReport } from './inspector/cost-reconciliation.js'
export { buildCostAttributionReport } from './inspector/cost-attribution.js'
export { InspectorBus } from './inspector/bus.js'
export type { InspectorConfig, InspectorMode } from './inspector/config.js'
export type { InspectorEvent } from './inspector/events.js'
export type { TraceRecord, TraceSummary } from './inspector/buffer.js'

export { GavioRequest } from './request.js'
export type { GavioRequestInit, PdfInput } from './request.js'
export { GavioResponse } from './response.js'
export type { GavioResponseInit } from './response.js'
export { InterceptorContext } from './context.js'
export type { InterceptorContextInit } from './context.js'

export { uuid7, newTraceId } from './ids.js'
export { PricingProvider, estimateTokens } from './pricing.js'
export type { PricingAssessment, PricingStatus, RateCard, UsageBreakdown } from './pricing.js'

export {
  ADAPTER_SCHEMA_VERSION,
  compatibilityMatrix,
  getIntegration,
  integrationAdapterPayload,
  integrationMetadata,
  langchainAdapterPayload,
  langfuseAdapterPayload,
  langgraphAdapterPayload,
  litellmAdapterPayload,
  listIntegrations,
  openlitAdapterPayload,
  promptfooAdapterPayload,
  vercelAiSdkAdapterPayload,
} from './integrations.js'
export type { IntegrationAdapterPayload, IntegrationRecipe } from './integrations.js'

export {
  DEFAULT_PLATFORM_REQUIRED_SURFACES,
  PLATFORM_RUNTIME_SCHEMA_VERSION,
  buildPlatformRuntimeProfile,
  platformProfileHash,
  platformRuntimeReadiness,
  verifyPlatformRuntimeProfile,
} from './platform-runtime.js'
export type {
  PlatformJsonValue,
  PlatformRuntimeGap,
  PlatformRuntimeProfile,
  PlatformRuntimeProfileOptions,
  PlatformRuntimeReadiness,
  PlatformRuntimeSurface,
  PlatformRuntimeVerification,
} from './platform-runtime.js'

export {
  PROMPT_MANIFEST_SCHEMA_VERSION,
  PROMPT_MANIFEST_SIGNATURE_ALGORITHM,
  PromptTemplate,
  PromptRegistry,
  EvalAssertion,
  EvalCase,
  EvalSuite,
  CLASSIFIER_BATCH_RESPONSE_SCHEMA_VERSION,
  CLASSIFIER_JUDGE_CACHE_KEY_SCHEMA_VERSION,
  CLASSIFIER_RUBRIC_CALIBRATION_REPORT_SCHEMA_VERSION,
  CLASSIFIER_RUBRIC_SCHEMA_VERSION,
  CLASSIFIER_REQUEST_SCHEMA_VERSION,
  CLASSIFIER_RESPONSE_SCHEMA_VERSION,
  CLASSIFIER_RESULT_SCHEMA_VERSION,
  CRITERIA_REQUEST_SCHEMA_VERSION,
  CRITERIA_RESPONSE_SCHEMA_VERSION,
  CRITERIA_RESULT_SCHEMA_VERSION,
  PAIRWISE_REQUEST_SCHEMA_VERSION,
  PAIRWISE_RESPONSE_SCHEMA_VERSION,
  PAIRWISE_RESULT_SCHEMA_VERSION,
  ClassifierJudge,
  ClassifierJudgeAuditEntry,
  ClassifierJudgeBatchResponse,
  ClassifierJudgeBatchResult,
  ClassifierJudgeConfig,
  InMemoryClassifierJudgeCache,
  ClassifierJudgeResponse,
  CriteriaJudge,
  CriteriaJudgeConfig,
  CriteriaJudgeRequest,
  CriteriaJudgeResponse,
  CriteriaJudgeVerdict,
  ClassifierRubric,
  ClassifierRubricCalibrationCase,
  ClassifierRubricCalibrationCaseResult,
  ClassifierRubricCalibrationReport,
  ClassifierRubricCalibrationSet,
  PairwiseJudge,
  PairwiseJudgeConfig,
  PairwiseJudgeRequest,
  PairwiseJudgeResponse,
  JudgeRequest,
  JudgeUnavailableError,
  buildPromptReleaseBundle,
  canonicalPromptManifest,
  diffPromptTemplates,
  evaluatePromptVersionGate,
  evaluatePromptWorkflow,
  promptEvalLink,
  promptEvalLinksFromManifest,
  promptManifestDigest,
  resolvePairwiseWinner,
  signPromptManifest,
  validateSemanticVersion,
  verifyPromptManifestSignature,
} from './prompts/index.js'
export type {
  PromptApprovalInit,
  PromptDiff,
  PromptDiffChange,
  PromptDiffChangeType,
  PromptManifest,
  PromptManifestSignature,
  PromptRegistryManifestOptions,
  PromptTemplateInit,
  RenderedPrompt,
  EvalAssertionInit,
  EvalAssertionResult,
  EvalAssertionType,
  EvalCaseInit,
  EvalCaseResult,
  EvalCompletion,
  BatchJudgeAdapter,
  ClassifierJudgeCache,
  ClassifierJudgeAuditEntryInit,
  ClassifierJudgeAuditSink,
  ClassifierJudgeAdapter,
  ClassifierAction,
  ClassifierFallbackAction,
  ClassifierJudgeBatchResponseInit,
  ClassifierJudgeBatchResultInit,
  ClassifierJudgeConfigInit,
  ClassifierJudgeResponseInit,
  ClassifierJudgeResult,
  ClassifierRubricInit,
  ClassifierRubricCalibrationCaseInit,
  ClassifierRubricCalibrationCaseResultInit,
  ClassifierRubricCalibrationReportInit,
  ClassifierRubricCalibrationSetInit,
  CriteriaJudgeAdapter,
  CriteriaJudgeConfigInit,
  CriteriaJudgeCriterionInit,
  CriteriaJudgeOutcomeInit,
  CriteriaJudgeRequestInit,
  CriteriaJudgeResponseInit,
  CriteriaJudgeResult,
  CriteriaJudgeVerdictInit,
  TaskJudgeResult,
  CriteriaVerdictValue,
  PairwiseJudgeAdapter,
  PairwiseJudgeConfigInit,
  PairwiseJudgeRequestInit,
  PairwiseJudgeResponseInit,
  PairwiseJudgeResult,
  PairwiseOrder,
  PairwisePreference,
  PairwiseWinner,
  JudgeAdapter,
  JudgeRequestInit,
  EvalFailureTriage,
  EvalFailureTriageInit,
  EvalReport,
  PromptEvalLink,
  PromptEvalLinkInit,
  PromptReleaseBundle,
  PromptVersionGate,
  PromptWorkflowResult,
  CompletionFn,
} from './prompts/index.js'

export {
  EVAL_RUNNER_SCHEMA_VERSION,
  EvalRunResult,
  evaluateGate,
  loadEvalDocument,
  runEvalFile,
} from './prompts/runner.js'
export type { EvalGate, EvalGateOptions, RunEvalFileOptions } from './prompts/runner.js'

export {
  WORKFLOW_MANIFEST_SCHEMA_VERSION,
  WORKFLOW_RELEASE_SCHEMA_VERSION,
  buildPlatformWorkflowRelease,
  canonicalJson,
  platformWorkflowReleaseHash,
  runPlatformWorkflowReleaseFile,
} from './workflow.js'
export type {
  BuildPlatformWorkflowReleaseOptions,
  PlatformWorkflowReleaseResult,
} from './workflow.js'

export {
  jsonlRuntimeExporter,
  metadataOnlyEvent,
  otelSpanExporter,
  otelSpansFromEvents,
} from './exporters/index.js'
export type {
  GavioRuntimeEvent,
  GavioRuntimeExporter,
  OtelSpan,
  OtelSpanExporterOptions,
} from './exporters/index.js'

export {
  TRUST_SCHEMA_VERSION,
  buildResidencyEvidenceReport,
  buildProductionTrustBundle,
  trustBundleHash,
  verifyProductionTrustBundle,
} from './trust.js'
export type {
  ProductionTrustBundle,
  ProductionTrustBundleOptions,
  ResidencyEvidenceReportOptions,
  ResidencyPeriodSummary,
  TrustBundleVerification,
  TrustJsonValue,
} from './trust.js'

export {
  Provider,
  CacheType,
  PiiMode,
  Sensitivity,
  GuardrailOutcome,
  TokenUsage,
  ToolCall,
  ToolResult,
  FinishReason,
  PromptLineage,
  RagChunk,
  coerceProvider,
} from './types.js'
export type {
  Message,
  PromptLineageInit,
  RagChunkInit,
  ToolCallInit,
  ToolChoice,
  ToolDefinition,
  ToolResultInit,
} from './types.js'

export { ProviderCompletion } from './tool-calling.js'
export type { ProviderCompletionInit } from './tool-calling.js'

export type { Interceptor, Executor, ExecutorPolicy } from './interceptors/base.js'
export { InterceptorChain } from './interceptors/chain.js'

export { RootRunResolver, explicitRunId } from './root-run.js'
export type { LoopGuardAuditEntry } from './context.js'

// errors
export {
  GavioError,
  ConfigurationError,
  ProviderError,
  ProviderCancelledError,
  ProviderUnavailableError,
  RateLimitError,
  ServerError,
  TimeoutError,
  PiiBlockedError,
  ModalitySecurityError,
  ResidencyPolicyBlockedError,
  McpGovernanceBlockedError,
  BudgetExceededError,
  LoopGuardError,
  GuardrailViolationError,
  ToolRuntimeError,
  MalformedToolCallError,
} from './errors.js'
export { evaluateResidency } from './residency.js'
export type { EndpointRegion, ResidencyDecision, ResidencyRequirement } from './residency.js'
export { withEndpointRegions } from './providers/region-aware.js'
