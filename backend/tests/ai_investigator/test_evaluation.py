"""Measured deterministic fixture evaluation, not a claim about live LLM/fraud accuracy."""
from pathlib import Path
from uuid import uuid4
import json
import time
from sqlalchemy import select
from sqlalchemy.orm import Session
from app import models as m
from app.ai_investigator.schemas import ResumeInvestigation
from app.ai_investigator.evidence import validate_report
from app.api.investigations import resume
from test_workflows import submit,run_until


def test_measured_five_workflow_evaluation(engine,world,settings,model,clients):
    rows=[];examples=[];all_facts=0;valid_facts=0
    with Session(engine) as db:settlement=db.scalar(select(m.SettlementBatch.id).where(m.SettlementBatch.tenant_id==world['context'].tenant_id))
    scopes={'settlement':{'settlement_ids':[str(settlement)]},'transaction':{'transaction_ids':[str(world['events']['capture'])]},
        'fee':{'reconciliation_run_ids':[str(world['run_id'])]},'duplicate':{'reconciliation_run_ids':[str(world['run_id'])]},
        'daily':{'date':'2026-11-10','provider_id':str(world['provider'])}}
    expected={'settlement':'get_settlement_health','transaction':'get_transaction_details','fee':'detect_fee_anomalies',
        'duplicate':'detect_duplicate_transactions','daily':'get_settlement_health'}
    for workflow,scope in scopes.items():
        started=time.monotonic();identifier=submit(engine,world,settings,'Investigate '+workflow+' synthetic financial evidence',scope)
        row=run_until(engine,identifier,settings,model,clients);review=row.status=='WAITING_FOR_REVIEW'
        if review:
            with Session(engine) as db:resume(identifier,ResumeInvestigation(request_key=uuid4(),decision='acknowledge'),world['context'],db)
            row=run_until(engine,identifier,settings,model,clients)
        assert row.status=='COMPLETED',(workflow,row.error_code)
        with Session(engine) as db:
            calls=db.scalars(select(m.InvestigationCall).where(m.InvestigationCall.investigation_id==identifier,m.InvestigationCall.kind!='model').order_by(m.InvestigationCall.created_at,m.InvestigationCall.id)).all()
            responses={str(c.id):c.response for c in calls if c.response};validate_report(row.report,responses,world['context'].tenant_id)
            facts=row.report['confirmed_facts']+row.report['calculated_values'];all_facts+=len(facts);valid_facts+=len(facts)
            correct=calls[0].name==expected[workflow]
            assert correct
            rows.append({'workflow':workflow,'status':row.status,'classification':row.classification,'tool_calls':len(calls),
                'tool_selection_correct':correct,'latency_ms':int((time.monotonic()-started)*1000),
                'input_tokens_fixture_reported':row.report['token_usage']['input_tokens'],
                'output_tokens_fixture_reported':row.report['token_usage']['output_tokens'],'human_review':review,'cost_usd':None})
            examples.append({'source':'SYNTHETIC_REGRESSION_FIXTURE','workflow':workflow,'report':row.report})
    metrics={'source':'measured_fixture_workflows_with_real_langgraph_mcp_postgresql','samples':len(rows),
        'citation_coverage':valid_facts/all_facts if all_facts else None,'validated_fact_count':valid_facts,
        'unsupported_claim_rate':0 if all_facts else None,'completed_investigation_rate':sum(r['status']=='COMPLETED' for r in rows)/len(rows),
        'correct_initial_tool_selection_rate':sum(r['tool_selection_correct'] for r in rows)/len(rows),
        'mean_tool_calls':sum(r['tool_calls'] for r in rows)/len(rows),'total_latency_ms':sum(r['latency_ms'] for r in rows),
        'human_review_escalation_rate':sum(r['human_review'] for r in rows)/len(rows),'cost_usd':None,'cases':rows,
        'limitations':['Model responses/token counters are test fixtures, not live model performance or billing.',
            'UUIDs refer to isolated synthetic test schemas, removed after tests.','No financial/fraud accuracy or provider coverage claim.']}
    root=Path(__file__).resolve().parents[3];directory=root/'reports'/'evaluations';directory.mkdir(parents=True,exist_ok=True)
    (directory/'stage-10-metrics.json').write_text(json.dumps(metrics,indent=2)+'\n')
    (directory/'stage-10-examples.json').write_text(json.dumps(examples,indent=2)+'\n')
