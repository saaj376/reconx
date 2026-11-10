"""Reproducible Stage 6-only synthetic verification benchmark. Never a provider/ingestion claim."""
import argparse,csv,gc,hashlib,json,os,platform,resource,statistics,subprocess,sys,time
from pathlib import Path
from uuid import uuid5,NAMESPACE_URL
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'backend'))
from app.financial_integrity import engine
from app.financial_integrity.contracts import COMPONENTS,ENGINE_VERSION

def uid(value): return str(uuid5(NAMESPACE_URL,'reconx-stage6-benchmark:'+value))
A,B,T=uid('provider'),uid('ledger'),uid('tenant')

def dataset(size):
    if size<2 or size%2: raise ValueError('Use an even number of mirrored canonical observations')
    events=[]; pair_alloc=[]; members=[]; settlement_alloc=[]; gross=size//2*100
    for index in range(size//2):
        left,right=uid('source-'+str(index)),uid('target-'+str(index)); group=uid('group-'+str(index))
        for identifier,provider in [(left,A),(right,B)]:
            events.append({'id':identifier,'tenant_id':T,'provider_id':provider,'raw_event_id':uid('raw-'+identifier),'event_type':'capture',
                'amount_minor':100,'original_amount':'1.00','currency':'USD','exponent':2,'occurred_at':'2026-11-10T07:00:00+00:00',
                'source_reference':'SYNTHETIC-capture-'+str(index),'references':{'provider_transaction_id':'SYNTHETIC-capture-'+str(index)},'parent_event_id':None,'validation_status':'valid','lifecycle_status':'captured'})
        pair_alloc.append({'id':uid('pair-'+str(index)),'match_group_id':group,'candidate_id':uid('candidate-'+str(index)),
            'source_event_id':left,'target_event_id':right,'amount_minor':100,'currency':'USD','exponent':2})
        members.extend({'match_group_id':group,'event_id':identifier,'side':side,'amount_minor':100,'currency':'USD','exponent':2} for identifier,side in [(left,'left'),(right,'right')])
        settlement_alloc.append({'event_id':left,'component':'gross','amount_minor':100,'currency':'USD','exponent':2})
    components={key:0 for key in COMPONENTS}; components.update(gross=gross,net=gross)
    policy={'name':'synthetic-benchmark','version':'v1','max_records':size+10,'fee_provider_ids':[A],
        'fee_scope_reason':'Synthetic mirrored ledger observations do not incur additional fees','valid_account_references':['cash','clearing'],'account_registry_source':'Synthetic chart'}
    fee={'rule_id':'synthetic-zero-fixed','version':'v1','provider_id':A,'kind':'processing_fee','event_types':['capture'],'currency':'USD','exponent':2,'model':'fixed','fixed_minor':0,
        'effective_from':'2026-01-01T00:00:00+00:00','rounding':'EXACT','source':'SYNTHETIC zero-fee contract, not a provider rate','source_kind':'synthetic','configuration_status':'active'}
    statement={'id':uid('statement'),'provider_id':A,'raw_event_id':uid('raw-statement'),'reference':'SYNTHETIC benchmark statement','currency':'USD','exponent':2,'status':'completed',
        'period_start':'2026-11-10T00:00:00+00:00','period_end':'2026-11-10T23:59:59+00:00','components':components,'allocations':settlement_alloc}
    payout={'id':uid('payout'),'provider_id':A,'raw_event_id':uid('raw-payout'),'reference':'SYNTHETIC payout','destination_reference':'SYNTHETIC destination',
        'amount_minor':gross,'currency':'USD','exponent':2,'status':'completed','initiated_at':'2026-11-10T08:00:00+00:00','completed_at':'2026-11-10T09:00:00+00:00',
        'adjustment_minor':0,'adjustment_reason':'Explicit synthetic zero','allocations':[{'settlement_id':statement['id'],'amount_minor':gross,'currency':'USD','exponent':2}]}
    journal={'id':uid('journal'),'currency':'USD','exponent':2,'reference':'SYNTHETIC journal','posting_status':'completed','reversal_of_id':None,'lines':[
        {'id':uid('debit'),'raw_event_id':events[0]['raw_event_id'],'financial_event_id':events[0]['id'],'account_reference':'cash','transaction_reference':'SYNTHETIC journal','debit_minor':gross,'credit_minor':0,'currency':'USD','exponent':2},
        {'id':uid('credit'),'raw_event_id':events[0]['raw_event_id'],'financial_event_id':events[0]['id'],'account_reference':'clearing','transaction_reference':'SYNTHETIC journal','debit_minor':0,'credit_minor':gross,'currency':'USD','exponent':2}]}
    return {'label':'SYNTHETIC STAGE 6 BENCHMARK — no live provider data','tenant_id':T,'reconciliation_run_id':uid('recon'),'scope':'reconciliation','policy':policy,
        'reconciliation':{'status':'completed','classifications':['matched']*size},'events':events,'settlements':[statement],'payouts':[payout],'journals':[journal],
        'fee_policies':[fee],'match_allocations':pair_alloc,'group_members':members}

def measure(size,repetitions):
    # Separate process per size gives an independent process RSS high-water mark.
    started=time.perf_counter(); snapshot=dataset(size); generation=time.perf_counter()-started
    engine.evaluate(dataset(10))  # One documented warm-up, excluded from measurements.
    names=['verify_currency','verify_allocations','verify_lifecycle','verify_reserves','verify_fees','verify_settlements','verify_payouts','verify_ledger']
    originals={name:getattr(engine,name) for name in names}; phases={}
    def wrapper(name):
        def call(value):
            start=time.perf_counter()
            try: return originals[name](value)
            finally: phases[name]=time.perf_counter()-start
        return call
    for name in names: setattr(engine,name,wrapper(name))
    raw=[]
    for repetition in range(repetitions):
        gc.collect(); phases.clear(); start=time.perf_counter(); result=engine.evaluate(snapshot); elapsed=time.perf_counter()-start
        if result['status']!='VERIFIED':
            raise RuntimeError('Benchmark failed verification: '+repr([(c['rule_id'],c['code']) for c in result['checks'] if c['status'] not in ['VERIFIED','VERIFIED_WITH_WARNINGS']][:10]))
        failures=sum(c['status']=='FAILED' for c in result['checks'])
        raw.append({'repetition':repetition+1,'verification_seconds':elapsed,'financial_events_per_second':size/elapsed,'phase_seconds':dict(phases),
            'records_examined':result['records_examined'],'financial_events':size,'source_transactions':size//2,'checks_evaluated':len(result['checks']),
            'failed_checks':failures,'discrepancies':sum(c['status'] in ['FAILED','NOT_VERIFIABLE'] for c in result['checks']),'status':result['status'],
            'process_peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024})
        del result
    times=[row['verification_seconds'] for row in raw]
    return {'financial_events':size,'repetitions':repetitions,'dataset_generation_seconds':generation,'raw_results':raw,
        'aggregate':{'median_seconds':statistics.median(times),'mean_seconds':statistics.mean(times),'stdev_seconds':statistics.stdev(times) if repetitions>1 else None,
            'median_events_per_second':statistics.median(row['financial_events_per_second'] for row in raw),
            'peak_rss_bytes':max(row['process_peak_rss_bytes'] for row in raw),
            'median_phase_seconds':{name:statistics.median(row['phase_seconds'][name] for row in raw) for name in names}}}

def environment():
    def git(*args):
        try: return subprocess.check_output(['git',*args],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip()
        except (subprocess.CalledProcessError,FileNotFoundError): return None
    digest=hashlib.sha256()
    for path in sorted((ROOT/'backend/app/financial_integrity').glob('*.py')): digest.update(path.name.encode()+path.read_bytes())
    memory={}
    if Path('/proc/meminfo').exists():
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith(('MemTotal:','MemAvailable:')): memory[line.split(':')[0]+'_bytes']=int(line.split()[1])*1024
    cpu_model=next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),None) if Path('/proc/cpuinfo').exists() else platform.processor()
    return {'platform':platform.platform(),'python':sys.version,'cpu_count':os.cpu_count(),'cpu_model':cpu_model,**memory,'git_commit':git('rev-parse','HEAD'),'working_tree_dirty':bool(git('status','--porcelain')),
        'dataset_generator_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'financial_engine_source_sha256':digest.hexdigest(),'engine_version':ENGINE_VERSION}

def database_metrics(run_id):
    if not run_id: return {'status':'not measured','reason':'No explicit synthetic verification run ID supplied'}
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=True)
    from sqlalchemy import select,text
    from sqlalchemy.orm import Session
    from app import models as m
    from app.database.session import get_engine
    from uuid import UUID
    engine_db=get_engine()
    with Session(engine_db) as db:
        run=db.get(m.FinancialVerificationRun,UUID(run_id))
        if run is None: raise ValueError('Benchmark query run does not exist')
        tenant=db.get(m.Tenant,run.tenant_id)
        if 'synthetic' not in tenant.display_name.lower(): raise ValueError('Query benchmarks require an explicitly synthetic tenant')
        query=select(m.FinancialVerificationResult.id,m.FinancialVerificationResult.status,m.FinancialVerificationResult.expected_amount).where(
            m.FinancialVerificationResult.tenant_id==run.tenant_id,m.FinancialVerificationResult.verification_run_id==run.id).order_by(m.FinancialVerificationResult.ordinal).limit(100)
        db.execute(query).all(); values=[]; rows=0
        for _ in range(50):
            start=time.perf_counter(); rows=len(db.execute(query).all()); values.append((time.perf_counter()-start)*1000)
        values.sort()
        percentile=lambda value:values[min(len(values)-1,int((len(values)-1)*value))]
        return {'status':'measured','methodology':'50 warm indexed SELECTs of first 100 check ID/status/expected-amount rows from one persisted synthetic verification; local host Python to Docker PostgreSQL; not HTTP latency',
            'postgresql_version':db.scalar(text('SHOW server_version')),'synthetic_verification_run_id':run_id,'rows_returned':rows,'repetitions':50,'raw_milliseconds':values,
            'p50_ms':percentile(.5),'p95_ms':percentile(.95),'p99_ms':percentile(.99)}

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--sizes',default='1000,10000'); parser.add_argument('--repetitions',type=int,default=3)
    parser.add_argument('--child-size',type=int); parser.add_argument('--query-run-id'); parser.add_argument('--output',default='reports/benchmarks/financial-integrity.json')
    args=parser.parse_args()
    if args.child_size:
        print(json.dumps(measure(args.child_size,args.repetitions))); return
    if args.repetitions<3: parser.error('Use at least three repetitions for reported benchmarks')
    from datetime import datetime,timezone
    report={'timestamp':datetime.now(timezone.utc).isoformat(),'environment':environment(),
        'methodology':'Stage 6 pure verification of reproducible mirrored canonical-event snapshots; fixed synthetic zero-fee policy, one settlement/payout/journal; one untimed 10-event warm-up, GC before each of 3+ evaluations; independent process per size; source generation excluded from verification timing. RSS is Linux cumulative process high-water including input/output/engine allocations, not Python-only memory. No ingestion, normalization, live provider, network API, or PostgreSQL persistence throughput is claimed.',
        'datasets':[]}
    for size in [int(value) for value in args.sizes.split(',')]:
        print('Measuring synthetic financial events:',size,flush=True)
        result=subprocess.check_output([sys.executable,str(Path(__file__).resolve()),'--child-size',str(size),'--repetitions',str(args.repetitions)],cwd=ROOT,text=True)
        report['datasets'].append(json.loads(result))
    report['database_query']=database_metrics(args.query_run_id)
    target=ROOT/args.output; target.parent.mkdir(parents=True,exist_ok=True); target.write_text(json.dumps(report,indent=2)+'\n')
    with target.with_suffix('.csv').open('w',newline='') as output:
        fields=['financial_events','repetition','verification_seconds','financial_events_per_second','records_examined','checks_evaluated','failed_checks','discrepancies','process_peak_rss_bytes']
        writer=csv.DictWriter(output,fieldnames=fields); writer.writeheader()
        for data in report['datasets']:
            for row in data['raw_results']: writer.writerow({key:row[key] for key in fields})
    lines=['# Synthetic Stage 6 financial verification benchmark','',report['methodology'],'',f"Timestamp: {report['timestamp']}",'',
        '| Financial events | Repetitions | Median verification seconds | Median events/sec | Peak process RSS MiB |','| --- | --- | --- | --- | --- |']
    for data in report['datasets']:
        a=data['aggregate']; lines.append(f"| {data['financial_events']} | {data['repetitions']} | {a['median_seconds']:.6f} | {a['median_events_per_second']:.2f} | {a['peak_rss_bytes']/1048576:.2f} |")
    lines.extend(['','## Phase medians','', '| Events | Settlement seconds | Payout seconds | Ledger seconds |','| --- | --- | --- | --- |'])
    for data in report['datasets']:
        phases=data['aggregate']['median_phase_seconds']; lines.append(f"| {data['financial_events']} | {phases['verify_settlements']:.6f} | {phases['verify_payouts']:.6f} | {phases['verify_ledger']:.6f} |")
    lines.extend(['','## Environment and raw results','', '```json',json.dumps(report['environment'],indent=2),'```','', 'Database query measurements:','```json',json.dumps(report['database_query'],indent=2),'```','',f'Raw repetition/phase results: `{target.name}` and `{target.with_suffix(".csv").name}`. Timings are local synthetic measurements, not real provider performance or production capacity. No untested throughput is extrapolated.'])
    target.with_suffix('.md').write_text('\n'.join(lines)+'\n'); print('Saved',target,flush=True)
if __name__=='__main__': main()
