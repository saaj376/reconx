"""Import every mapped entity for Alembic and relationship registry discovery."""

from app.models.tenant import Tenant
from app.models.provider import Provider
from app.models.raw_event import RawEvent
from app.models.payment_reference import (
    CanonicalPayment,
    PaymentReference,
    EventPaymentReference,
)
from app.models.financial_event import FinancialEvent
from app.models.settlement import SettlementBatch, SettlementEventAllocation
from app.models.payout import Payout, PayoutAllocation
from app.models.ledger import LedgerJournal, LedgerEntry
from app.models.reconciliation_run import ReconciliationRun, RunInputEvent
from app.models.match_group import MatchGroup, MatchGroupEvent
from app.models.discrepancy import Discrepancy
from app.models.audit_event import AuditEvent

__all__ = [
    "Tenant",
    "Provider",
    "RawEvent",
    "CanonicalPayment",
    "PaymentReference",
    "EventPaymentReference",
    "FinancialEvent",
    "SettlementBatch",
    "SettlementEventAllocation",
    "Payout",
    "PayoutAllocation",
    "LedgerJournal",
    "LedgerEntry",
    "ReconciliationRun",
    "RunInputEvent",
    "MatchGroup",
    "MatchGroupEvent",
    "Discrepancy",
    "AuditEvent",
]

from app.models.ingestion import (IngestionJob, ImportJob, EventRegistry, IngestionDelivery,
                                 OutboxEvent, IngestionError, ReplayRecord, ProcessingAttempt)
__all__ += ['IngestionJob', 'ImportJob', 'EventRegistry', 'IngestionDelivery',
            'OutboxEvent', 'IngestionError', 'ReplayRecord', 'ProcessingAttempt']

from app.models.normalization import (ProviderMappingVersion, CurrencyMetadata, NormalizationJob,
    NormalizationAttempt, ValidationFinding, QuarantinedRecord, QuarantineReview)
__all__ += ['ProviderMappingVersion', 'CurrencyMetadata', 'NormalizationJob', 'NormalizationAttempt',
            'ValidationFinding', 'QuarantinedRecord', 'QuarantineReview']

from app.models.matching import (MatchingPolicyVersion,ReconciliationExecution,MatchCandidate,
    ReconciliationResult,MatchAllocation,ReviewDecision,ReconciliationIssueOccurrence)
__all__ += ['MatchingPolicyVersion','ReconciliationExecution','MatchCandidate','ReconciliationResult',
            'MatchAllocation','ReviewDecision','ReconciliationIssueOccurrence']

from app.models.integrity import (FinancialVerificationPolicy,FeePolicy,FinancialVerificationRun,
    FinancialVerificationResult,FinancialDiscrepancyEvidence)
__all__ += ['FinancialVerificationPolicy','FeePolicy','FinancialVerificationRun','FinancialVerificationResult','FinancialDiscrepancyEvidence']

from app.models.trust import (AssessmentPolicy,AssessmentJob,TrustEvaluation,TrustDimensionResult,DataQualityResult,
    AnomalyBaseline,Anomaly,AnomalyEvidence,AnomalyReview,AnomalyModel,AnomalyModelVersion,AnomalyModelEvaluation,AnomalyDeployment)
__all__ += ['AssessmentPolicy','AssessmentJob','TrustEvaluation','TrustDimensionResult','DataQualityResult','AnomalyBaseline',
    'Anomaly','AnomalyEvidence','AnomalyReview','AnomalyModel','AnomalyModelVersion','AnomalyModelEvaluation','AnomalyDeployment']

from app.models.connection import ProviderConnection, ProviderSync, ProviderSourcePage, ProviderWebhookAudit
__all__ += ['ProviderConnection', 'ProviderSync', 'ProviderSourcePage', 'ProviderWebhookAudit']

from app.models.mcp_report import MCPReportArtifact
__all__ += ['MCPReportArtifact']

from app.models.investigation import Investigation,InvestigationCall,InvestigationEvent,InvestigationCheckpoint,InvestigationWrite
__all__ += ['Investigation','InvestigationCall','InvestigationEvent','InvestigationCheckpoint','InvestigationWrite']
