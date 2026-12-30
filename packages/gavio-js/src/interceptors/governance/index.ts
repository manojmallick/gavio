/** Cost & governance (F-GOV-02 budget, F-GOV-03 rate limit, F-GOV-04 RBAC,
 * F-GOV-06 cost-optimiser routing, F-GOV-07 drift detection). */

export { costControl } from './budget.js'
export type { CostControlOptions, Scope, Window } from './budget.js'
export {
  InMemoryBudgetStore,
  budgetPolicyControl,
  evaluateBudget,
  resolvePolicyScope,
  windowBucket,
} from './budget-v2.js'
export type {
  BudgetAction,
  BudgetDecision,
  BudgetPolicy,
  BudgetPolicyControlOptions,
  BudgetScopeType,
  BudgetStore,
  BudgetWindow,
  HardLimitAction,
  ThresholdStatus,
} from './budget-v2.js'
export {
  InMemoryStrictBudgetStore,
  StrictBudgetPolicy,
} from './strict-budget.js'
export { FileStrictBudgetStore } from './file-strict-budget.js'
export type { FileStrictBudgetStoreOptions } from './file-strict-budget.js'
export { PostgresStrictBudgetStore } from './postgres-strict-budget.js'
export type {
  PostgresStrictBudgetClient,
  PostgresStrictBudgetPool,
  PostgresStrictBudgetQueryResult,
} from './postgres-strict-budget.js'
export type {
  StrictBudgetAdmission,
  StrictBudgetAdmissionResolver,
  StrictBudgetActualResolver,
  StrictBudgetLimit,
  StrictBudgetPolicyOptions,
  StrictBudgetReservationRecord,
  StrictBudgetReserveResult,
  StrictBudgetSettlementResult,
  StrictBudgetStore,
  StrictBudgetTotals,
} from './strict-budget.js'
export { buildCostGovernanceReport } from './cost-report.js'
export type { BudgetRollup, CostGovernanceReportOptions } from './cost-report.js'
export { rateLimiter } from './rate-limit.js'
export type { RateLimiterOptions } from './rate-limit.js'
export { modelPolicy } from './model-policy.js'
export type { ModelPolicyOptions } from './model-policy.js'
export { costRouter, heuristicComplexityScorer } from './cost-router.js'
export type { ComplexityScorer, CostRouterOptions } from './cost-router.js'
export { driftMonitor, StatisticalDriftDetector } from './drift.js'
export type {
  DriftDetector,
  DriftAlert,
  DriftBaseline,
  DriftMonitorOptions,
  StatisticalDriftDetectorOptions,
} from './drift.js'
