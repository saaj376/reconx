"""Read-only live Sandbox -> existing financial services, against an explicit connection.

python -m app.connectors.live_smoke CONNECTION_UUID --start ISO --end ISO
No transactions, refunds, payouts or independent evidence are created by this command.
"""
import argparse
from datetime import datetime, timezone
from uuid import UUID, uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import models as m
from app.core.config import get_settings
from app.database.session import get_engine
from app.services.persistence import TenantContext, InvalidOperation
from app.connectors.service import schedule_sync
from app.connectors.worker import run_one
from app.schemas.connection import SyncRequest


def run(connection_id,start,end,model_version_id=None):
    settings=get_settings()
    if not settings.dev_api_enabled or not settings.dev_tenant_id:
        raise InvalidOperation('Enable the existing authorized development tenant before live verification')
    engine=get_engine();ctx=TenantContext(settings.dev_tenant_id,'provider-live-worker')
    with Session(engine) as db,db.begin():
        job=schedule_sync(db,ctx,connection_id,SyncRequest(request_key=uuid4(),start=start,end=end))
        sync_id=job.id
    for _ in range(1000):
        run_one(engine)
        with Session(engine) as db:
            job=db.get(m.ProviderSync,sync_id)
            if job.status not in ('PENDING','RUNNING'):break
            if job.next_retry_at:
                raise InvalidOperation('Live synchronization needs a scheduled retry; inspect sync history')
    with Session(engine) as db:
        job=db.get(m.ProviderSync,sync_id)
        if job.status not in ('COMPLETED','COMPLETED_WITH_WARNINGS'):
            raise InvalidOperation('Live synchronization did not complete; inspect sync history')
        provider_id=job.provider_id
        counters={key:getattr(job,key) for key in ('retrieved','accepted','rejected','duplicates','failed')}
    from app.ingestion.worker import dispatch,claim,process
    from app.normalization.service import dispatch as dispatch_normalization
    from app.normalization.dispatcher import run_one as normalize_one
    dispatch(engine)
    for _ in range(10000):
        token=claim(engine)
        if not token:break
        process(engine,token)
    with Session(engine) as db,db.begin():dispatch_normalization(db)
    for _ in range(10000):
        if not normalize_one(engine):break
    from app.reconciliation.service import create_run,enqueue,execute as match
    from app.reconciliation.contracts import RunRequest
    from app.financial_integrity.service import create_verification,execute as verify
    from app.financial_integrity.contracts import VerifyRequest
    from app.trust_engine.service import create_job,execute as assess
    from app.trust_engine.contracts import EvaluationRequest,DetectRequest
    with Session(engine) as db,db.begin():
        # Only records actually observed by this sync can support live evidence claims.
        # Identical repeated API records reuse their original raw event through delivery history.
        observed_raw_ids=select(m.EventRegistry.raw_event_id).join(m.IngestionDelivery,
            (m.IngestionDelivery.event_id==m.EventRegistry.id) & (m.IngestionDelivery.tenant_id==m.EventRegistry.tenant_id)).where(
                m.EventRegistry.tenant_id==ctx.tenant_id,
                m.IngestionDelivery.request_metadata['sync_id'].astext==str(sync_id),
                m.IngestionDelivery.outcome.in_(['accepted','duplicate']))
        rows=db.scalars(select(m.FinancialEvent).where(m.FinancialEvent.tenant_id==ctx.tenant_id,
            m.FinancialEvent.provider_id==provider_id,m.FinancialEvent.raw_event_id.in_(observed_raw_ids),m.FinancialEvent.occurred_at>=start,m.FinancialEvent.occurred_at<end)
            .order_by(m.FinancialEvent.id).limit(2001)).all()
        if not rows:raise InvalidOperation('No actual Sandbox canonical records; live record acceptance is not met')
        if len(rows)>2000:raise InvalidOperation('Narrow the live verification range to at most 2000 canonical records')
        execution=create_run(db,ctx,RunRequest(request_key=uuid4(),source_event_ids=[r.id for r in rows],
            source_dataset='actual-paypal-sandbox',target_dataset='independent-evidence-unavailable'))
        enqueue(db,ctx,execution.reconciliation_run_id);match(db,execution)
        financial=create_verification(db,ctx,VerifyRequest(request_key=uuid4(),reconciliation_run_id=execution.reconciliation_run_id));verify(db,financial)
        trust=create_job(db,ctx,EvaluationRequest(request_key=uuid4(),reconciliation_run_id=execution.reconciliation_run_id,verification_run_id=financial.id),'trust');assess(db,trust)
        detection=create_job(db,ctx,DetectRequest(request_key=uuid4(),provider_ids=[provider_id],window_start=start,window_end=end,model_version_id=model_version_id),'detect');assess(db,detection)
        return {'environment':'SANDBOX','source':'actual_paypal_api','sync_id':str(sync_id),**counters,
            'canonical_records':len(rows),'reconciliation_run_id':str(execution.reconciliation_run_id),
            'financial_status':financial.verification_status,'trust_status':trust.status,'detection_status':detection.status,
            'ml':'inference_executed_with_explicit_active_model' if model_version_id else 'not_requested_requires_suitable_population_labelled_evaluation_and_explicit_activation'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('connection_id',type=UUID)
    parser.add_argument('--start',type=datetime.fromisoformat,required=True)
    parser.add_argument('--end',type=datetime.fromisoformat,required=True)
    parser.add_argument('--model-version-id',type=UUID)
    args=parser.parse_args()
    try:
        import json
        print(json.dumps(run(args.connection_id,args.start,args.end,args.model_version_id),indent=2))
    except InvalidOperation as exc:
        parser.exit(1,str(exc)+'\n')


if __name__=='__main__':main()
