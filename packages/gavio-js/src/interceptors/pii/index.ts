/** PII guard public surface. */

export { piiGuard, piiGuardFromPolicyPack, resolveOverlaps } from './guard.js'
export type { PiiGuardOptions } from './guard.js'
export { piiStreamJudge } from './stream-judge.js'
export type { PiiStreamJudgeOptions } from './stream-judge.js'
export { McpGovernanceInterceptor, evaluateMcpCall } from './mcp-governance.js'
export type { McpCallEvaluation, McpGovernanceOptions } from './mcp-governance.js'
export { ScanContext } from './context.js'
export {
  COMPLIANCE_CATALOGUE_SCHEMA_VERSION,
  COMPLIANCE_EVIDENCE_EXPORT_NOTICE,
  COMPLIANCE_EVIDENCE_EXPORT_SCHEMA_VERSION,
  buildComplianceEvidenceExport,
  complianceEvidenceExportDigest,
  complianceCatalogueDigest,
  verifyComplianceEvidenceExport,
  verifyComplianceCatalogue,
} from './compliance-catalogue.js'
export type {
  ComplianceEvidenceExport,
  ComplianceFramework,
  ComplianceCatalogue,
  ComplianceControlMapping,
  ComplianceEvidenceArtifact,
  ComplianceLegalReference,
} from './compliance-catalogue.js'
export {
  COMPLIANCE_GAP_REPORT_NOTICE,
  COMPLIANCE_GAP_REPORT_SCHEMA_VERSION,
  buildComplianceGapReport,
  complianceGapReportDigest,
  verifyComplianceGapReport,
} from './compliance-gap-report.js'
export type {
  ComplianceArticleGap,
  ComplianceArticleGapReport,
  ComplianceGapArtifactStatus,
  ComplianceGapEvidenceArtifact,
  ComplianceGapReport,
} from './compliance-gap-report.js'
export {
  DORA_PROVIDER_REGISTER_EXPORT_SCHEMA_VERSION,
  DORA_PROVIDER_REGISTER_NOTICE,
  DORA_PROVIDER_REGISTER_SCHEMA_VERSION,
  buildDoraProviderRegister,
  buildDoraProviderRegisterExport,
  doraProviderRegisterDigest,
  doraProviderRegisterExportDigest,
  verifyDoraProviderRegister,
  verifyDoraProviderRegisterExport,
} from './dora-provider-register.js'
export type {
  DoraB05ProviderRow,
  DoraProviderCallRouteEvidence,
  DoraProviderRecord,
  DoraProviderRegister,
  DoraProviderRegisterExport,
} from './dora-provider-register.js'
export { ScannerRegistry, scannerTier } from './scanner.js'
export type { PiiScanner } from './scanner.js'
export { makeMatch, matchLength } from './match.js'
export type { PiiMatch } from './match.js'
export { modalityGuard, ocrModalityScanner } from './modality.js'
export type { PdfMasker, PdfModalityScanner, ModalityRegion } from './modality.js'
export type {
  ModalityScanner,
  ModalityScanResult,
  ModalityGuardOptions,
  ModalityAction,
} from './modality.js'
export {
  corePolicyPack,
  customPolicyPack,
  fintechPolicyPack,
  listPolicyPacks,
  loadPolicyPack,
  loadPolicyPackPath,
  policyPackFromManifest,
  policyPackScanners,
  regexRuleScanner,
} from './policy-pack.js'
export type {
  CustomPolicyPackOptions,
  PolicyAction,
  PolicyPackOverrides,
  PolicyPack,
  PolicyPackDetector,
  PolicyPackManifest,
  PolicyPackSignature,
  PolicySeverity,
  RedactionStrategy,
  RegexPolicyRule,
} from './policy-pack.js'
export { PiiMode, Sensitivity } from '../../types.js'
export {
  bsnScanner,
  creditCardScanner,
  emailScanner,
  ibanScanner,
  ipAddressScanner,
  phoneScanner,
  secretScanner,
  ssnScanner,
  swiftBicScanner,
  routingNumberScanner,
  defaultScanners,
  fintechScanners,
} from './scanners/index.js'
