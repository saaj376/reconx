"""Typed Stage 7 operation outputs; evidence is structured JSON, not executable artifacts."""
from datetime import datetime
from typing import Any
from uuid import UUID
from pydantic import BaseModel,ConfigDict
class View(BaseModel):model_config=ConfigDict(from_attributes=True)
class PolicyView(View):
    id:UUID;name:str;version:str;kind:str;source:str;definition:dict[str,Any];definition_hash:str;created_at:datetime
class JobView(View):
    id:UUID;kind:str;policy_id:UUID|None;model_id:UUID|None;request_key:UUID;engine_version:str;snapshot_hash:str;status:str;retry_count:int;next_retry_at:datetime|None;started_at:datetime|None;completed_at:datetime|None;last_error:str|None;statistics:dict[str,Any];created_at:datetime
class JobDetail(BaseModel):
    job:JobView;output:dict[str,Any]
class EvaluationView(View):
    id:UUID;job_id:UUID;financial_event_id:UUID;reconciliation_run_id:UUID|None;verification_run_id:UUID|None;previous_evaluation_id:UUID|None;classification:str;policy_id:UUID;gates:list[str];evaluated_at:datetime;created_at:datetime
class DimensionView(View):
    id:UUID;evaluation_id:UUID;dimension:str;score:int;status:str;result:dict[str,Any];created_at:datetime
class EvaluationDetail(BaseModel):
    evaluation:EvaluationView;dimensions:list[DimensionView];previous_dimension_score_changes:dict[str,int]
class QualityView(View):
    id:UUID;job_id:UUID;financial_event_id:UUID;status:str;findings:list[dict[str,Any]];created_at:datetime
class AnomalyView(View):
    id:UUID;first_job_id:UUID;method:str;rule_id:str;rule_version:str;category:str;severity:str;related_ids:list[str];observed:str|None;expected:str|None;deviation:str|None;explanation:str;status:str;created_at:datetime
class BaselineView(View):
    id:UUID;job_id:UUID;population:list[Any];definition:dict[str,Any];created_at:datetime
class EvidenceView(View):
    id:UUID;anomaly_id:UUID;job_id:UUID;baseline_id:UUID|None;evidence:dict[str,Any];created_at:datetime
class ReviewView(View):
    id:UUID;anomaly_id:UUID;request_key:UUID;actor_id:str;decision_number:int;previous_status:str;status:str;comments:str;created_at:datetime
class ModelView(View):
    id:UUID;name:str;provider_id:UUID;currency:str;event_type:str;account_reference:str|None;configuration:dict[str,Any];created_at:datetime
class VersionView(View):
    id:UUID;model_id:UUID;job_id:UUID;version:str;artifact_hash:str;training_metadata:dict[str,Any];created_at:datetime
class ModelEvaluationView(View):
    id:UUID;model_id:UUID;version_id:UUID;job_id:UUID;metrics:dict[str,Any];label_source:str;source_kind:str;passed:bool;created_at:datetime
class DeploymentView(View):
    id:UUID;model_id:UUID;version_id:UUID|None;sequence_number:int;action:str;actor_id:str;comments:str;created_at:datetime
class ModelDetail(BaseModel):
    model:ModelView;active_deployment:DeploymentView|None
class RuleView(BaseModel):
    rule_id:str;version:str;description:str
    source:str|None=None
    severity:str|None=None
    enabled:bool=True
class DimensionDescription(BaseModel):
    dimension:str;description:str;rule_version:str='1'
class AnomalySummary(BaseModel):
    total:int;by_status:dict[str,int];by_method:dict[str,int];by_severity:dict[str,int];false_positive_reviews:int;financial_actions_authorized:bool=False
