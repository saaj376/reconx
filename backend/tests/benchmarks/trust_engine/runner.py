"""Reproducible synthetic Stage 7 measurements, never financial/fraud accuracy claims."""
import argparse,csv,copy,gc,hashlib,json,os,platform,random,resource,statistics,subprocess,sys,time
from datetime import datetime,timedelta,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4];sys.path.insert(0,str(ROOT/'backend'))
from app.trust_engine.engine import evaluate as trust
from app.trust_engine.quality import assess
from app.anomaly_detection.engine import detect
from app.anomaly_detection import engine as anomaly_engine
from app.anomaly_detection.models import train,predict,metrics
from app.trust_engine.contracts import ENGINE_VERSION
D=datetime(2026,11,10,12,tzinfo=timezone.utc)

def observation(index,history=False,size=1000):
    t=D-timedelta(days=1)+timedelta(seconds=index/max(size,1)*3600) if history else D+timedelta(seconds=index%3600)
    rng=random.Random(70000+index if history else 90000+index)
    amount=10000+sum(rng.randint(-250,250) for _ in range(6)) if history or index%100 else 50000
    return {'id':('training-' if history else 'target-')+str(index),'tenant_id':'SYNTHETIC-tenant','provider_id':'SYNTHETIC-provider','currency':'USD','event_type':'capture','account_reference':None,
        'metric':'amount','value':str(amount),'source_id':('training-' if history else 'target-')+str(index),'amount_minor':amount,'occurred_at':t.isoformat(),'available_at':(t+timedelta(seconds=1)).isoformat(),
        'ingested_at':(t+timedelta(seconds=1)).isoformat(),'lifecycle_status':'captured','source_reference':'SYNTHETIC-'+str(index),'references':{'provider_transaction_id':'SYNTHETIC-'+str(index)},'parent_event_id':None}

def template():
    return {'raw_event_id':'SYNTHETIC-raw','normalization_attempt_id':'SYNTHETIC-normalization','validation_status':'valid','audit_ids':['SYNTHETIC-audit'],
        'raw_evidence':{'id':'SYNTHETIC-raw','hash_matches':True,'payload_preserved':True,'provenance':'synthetic'},'validation_findings':[],
        'matching':{'run_id':'SYNTHETIC-run','classification':'matched','completed_at':D.isoformat(),'candidates':[{'id':'SYNTHETIC-candidate','decision':'accepted','accepted_effect':True,'reviewed':False,'evidence':{'constraints':{'currency':True,'amount':True},'matched_attributes':['reference','currency','timestamp'],'reference_comparison':[{'equal':True,'namespace':'SYNTHETIC-guaranteed-reference'}],'amount_difference_minor':0}}]},
        'financial':{'id':'SYNTHETIC-verification-fixture','status':'VERIFIED','completed_at':D.isoformat(),'checks':[{'rule_id':'settlement.equation','status':'VERIFIED','code':'CHECK_PASSED','event_ids':[]}]},'discrepancies':[]}

def measure(size,repetitions):
    before=time.perf_counter();training=[observation(i,True,size) for i in range(size)];targets=[observation(i,False,size) for i in range(size)];base=template();context={'as_of':(D+timedelta(days=1)).isoformat()}
    policy={'max_amount_minor':20000,'thresholds_currency':'USD','enabled_rule_ids':['transaction.large',*[f'statistical.{m}' for m in ['z_score','modified_z_score','iqr','rolling','moving_window','trend']]]}
    snapshot={'tenant_id':'SYNTHETIC-tenant','as_of':context['as_of'],'window_start':D.isoformat(),'window_end':context['as_of'],'events':targets,'history_events':training,'context_events':training,'history':training,'targets':targets,'financial_checks':[]}
    generation=time.perf_counter()-before
    # Baseline sample cap is explicit; model training still measures the full requested size.
    snapshot['history']=training[:256];snapshot['history_events']=training[:256]
    trust(targets[0]|base,context);assess(targets[0]|base);detect(snapshot|{'events':targets[:1],'targets':targets[:1]},policy)
    train(training[:30],{'contamination':'0.01'})
    raw=[]
    for repetition in range(repetitions):
        print(f'size={size} repetition={repetition+1}',file=sys.stderr,flush=True);gc.collect();timings={};counts={}
        start=time.perf_counter()
        classifications={}
        for row in targets:
            result=trust(row|base,context);classifications[result['classification']]=classifications.get(result['classification'],0)+1
        timings['trust_seconds']=time.perf_counter()-start;counts['trust_classifications']=classifications;del result
        start=time.perf_counter();checks=0
        for row in targets:checks+=len(assess(row|base)['findings'])
        timings['quality_seconds']=time.perf_counter()-start;counts['quality_checks']=checks
        original_statistical=anomaly_engine.statistical;statistical_elapsed=[0.0]
        def timed_statistical(*args,**kwargs):
            began=time.perf_counter()
            try:return original_statistical(*args,**kwargs)
            finally:statistical_elapsed[0]+=time.perf_counter()-began
        anomaly_engine.statistical=timed_statistical
        start=time.perf_counter()
        try:result=detect(snapshot,policy)
        finally:anomaly_engine.statistical=original_statistical
        timings['detection_seconds']=time.perf_counter()-start;timings['statistical_seconds']=statistical_elapsed[0]
        counts.update(anomaly_occurrences=len(result['findings']),statistical_checks=len(result['statistical_results']),baselines=len(result['baselines']));del result;gc.collect()
        start=time.perf_counter();artifact=train(training,{'contamination':'0.01'});timings['isolation_training_seconds']=time.perf_counter()-start
        start=time.perf_counter();predictions=predict(targets,artifact);timings['isolation_prediction_seconds']=time.perf_counter()-start;counts['isolation_outliers']=sum(p['anomalous'] for p in predictions);del predictions,artifact
        raw.append({'repetition':repetition+1,'records':size,'training_records':size,'statistical_baseline_records':min(size,256),**timings,**counts,
            'trust_evaluations_per_second':size/timings['trust_seconds'],'quality_checks_per_second':checks/timings['quality_seconds'],'peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024})
    fields=['trust_seconds','quality_seconds','detection_seconds','statistical_seconds','isolation_training_seconds','isolation_prediction_seconds','trust_evaluations_per_second','quality_checks_per_second']
    return {'records':size,'repetitions':repetitions,'generation_seconds':generation,'raw_results':raw,'aggregate':{key:{'median':statistics.median(r[key] for r in raw),'mean':statistics.mean(r[key] for r in raw),'stdev':statistics.stdev(r[key] for r in raw)} for key in fields}|{'peak_rss_bytes':max(r['peak_rss_bytes'] for r in raw)}}

def evaluate_golden():
    golden=json.loads((ROOT/'datasets/synthetic/trust-engine/golden.json').read_text());cases=golden['cases'];families={name:[] for name in ['rule','statistical']};labels={name:{} for name in families};raw=[]
    for case in cases:
        start=time.perf_counter();result=detect(case['snapshot'],case['policy']);elapsed=time.perf_counter()-start
        for family in families:
            found=any(f['method']==family for f in result['findings']);expected=case['expected_anomalous'] and case['expected_method']==family
            families[family].append({'record_id':case['name'],'anomalous':found});labels[family][case['name']]=expected
        raw.append({'case':case['name'],'expected_anomalous':case['expected_anomalous'],'expected_method':case['expected_method'],'actual_methods':sorted({f['method'] for f in result['findings']}),'detection_seconds':elapsed})
    training=[observation(i,True,1000) for i in range(1000)];holdout=[];truth={}
    for i in range(260):
        row=observation(i,False,260);row['id']='labelled-holdout-'+str(i);rng=random.Random(110000+i);row['value']=str(10000+sum(rng.randint(-250,250) for _ in range(6)) if i<220 else 50000 if i<240 else 100);holdout.append(row);truth[row['id']]=i>=220
    artifact=train(training,{'contamination':'0.01'});start=time.perf_counter();predictions=predict(holdout,artifact);elapsed=time.perf_counter()-start
    stress=[dict(row,value=str(100+i%11)) for i,row in enumerate(training)]
    try:train(stress,{'contamination':'0.01'});stress_status='unexpectedly accepted'
    except ValueError as exc:stress_status=str(exc)
    return {'tied_population_gate':{'status':stress_status,'distinct_values':11,'minimum_required':20,'model_activated':False},'label':'SYNTHETIC anomaly labels, never fraud labels','methodology':'Rule/statistical metrics use their method-specific labelled golden scenarios under each explicit case configuration; a case assigned to another method is negative for this method. Isolation Forest uses an independently seeded, integer-only, six-uniform-sum synthetic amount population, 1000-row training set, contamination=0.01 and 260-row temporal holdout (220 normal, 40 amount outliers). Metrics are not pooled; no real-world detection accuracy is inferred.',
        'rule':metrics(families['rule'],labels['rule']),'statistical':metrics(families['statistical'],labels['statistical']),
        'isolation_forest':metrics(predictions,truth),'isolation_holdout':{'training_records':1000,'holdout_records':260,'normal_labels':220,'anomaly_labels':40,'prediction_seconds':elapsed,'configuration':artifact['configuration'],'predictions':predictions,'labels':truth},'golden_results':raw}

def environment():
    def git(*args):
        try:return subprocess.check_output(['git',*args],cwd=ROOT,text=True).strip()
        except (subprocess.CalledProcessError,FileNotFoundError):return None
    import sklearn,numpy
    digest=hashlib.sha256()
    for folder in ['trust_engine','anomaly_detection']:
        for path in sorted((ROOT/'backend/app'/folder).glob('*.py')):digest.update(path.name.encode()+path.read_bytes())
    info=Path('/proc/cpuinfo').read_text() if Path('/proc/cpuinfo').exists() else '';model=next((l.split(':',1)[1].strip() for l in info.splitlines() if l.startswith('model name')),platform.processor())
    return {'platform':platform.platform(),'python':sys.version,'numpy':numpy.__version__,'scikit_learn':sklearn.__version__,'cpu_count':os.cpu_count(),'cpu_model':model,
        'memory':Path('/proc/meminfo').read_text().splitlines()[:3] if Path('/proc/meminfo').exists() else [],'git_commit':git('rev-parse','HEAD'),'working_tree_dirty':bool(git('status','--porcelain')),
        'engine_version':ENGINE_VERSION,'engine_sha256':digest.hexdigest(),'runner_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}

def database_query(identifier):
    if not identifier:return {'status':'not measured','reason':'No explicit synthetic evaluation ID supplied'}
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env',override=True)
    from sqlalchemy import select,text
    from sqlalchemy.orm import Session
    from uuid import UUID
    from app import models as m
    from app.database.session import get_engine
    with Session(get_engine()) as db:
        evaluation=db.get(m.TrustEvaluation,UUID(identifier))
        if not evaluation:raise ValueError('Evaluation does not exist')
        tenant=db.get(m.Tenant,evaluation.tenant_id)
        if 'synthetic' not in tenant.display_name.lower():raise ValueError('Read-only query timings require an explicitly synthetic tenant')
        query=select(m.TrustDimensionResult.dimension,m.TrustDimensionResult.score).where(m.TrustDimensionResult.tenant_id==evaluation.tenant_id,m.TrustDimensionResult.evaluation_id==evaluation.id).order_by(m.TrustDimensionResult.dimension);db.execute(query).all();samples=[]
        for _ in range(50):
            start=time.perf_counter();rows=db.execute(query).all();samples.append((time.perf_counter()-start)*1000)
        values=sorted(samples)
        return {'status':'measured','methodology':'50 warmed indexed SELECTs of five dimension names/scores, Python host to Docker PostgreSQL; not HTTP latency','evaluation_id':identifier,'rows_returned':len(rows),'raw_milliseconds':samples,'postgresql_version':db.scalar(text('SHOW server_version')),
            'p50_ms':values[int(49*.5)],'p95_ms':values[int(49*.95)],'p99_ms':values[int(49*.99)]}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--sizes',default='1000,10000');parser.add_argument('--repetitions',type=int,default=3);parser.add_argument('--child-size',type=int);parser.add_argument('--query-evaluation-id');parser.add_argument('--output',default='reports/benchmarks/trust-engine.json');args=parser.parse_args()
    if args.child_size:print(json.dumps(measure(args.child_size,args.repetitions)));return
    if args.repetitions<3:parser.error('Use at least three repetitions')
    report={'timestamp':datetime.now(timezone.utc).isoformat(),'environment':environment(),'methodology':'Pure Stage 7 functions over prebuilt labelled synthetic observations and synthetic evidence fixtures; generation excluded, one warm-up, GC before each repetition, fresh subprocess/RSS high-water per size. Trust/quality outputs consumed incrementally; detection returns all check results. The statistical phase is timed directly within the combined detector call; it is not inferred from subtraction. Statistical baseline uses at most 256 historical samples; Isolation Forest training uses N records with 50 trees and max_samples=256 per tree, one statistical amount/median feature, contamination=0.01 and at least 20 distinct training values. Training amounts use a seeded sum of six bounded integer uniforms centered at 10000 minor units; 1% of benchmark targets are 50000 minor units. No ingestion, normalization, matching, financial verification, database persistence or HTTP throughput is claimed.','datasets':[]}
    for size in map(int,args.sizes.split(',')):
        print('Measuring',size,'synthetic records',flush=True)
        output=subprocess.check_output([sys.executable,str(Path(__file__).resolve()),'--child-size',str(size),'--repetitions',str(args.repetitions)],text=True,cwd=ROOT);report['datasets'].append(json.loads(output))
    report['evaluation']=evaluate_golden();report['database_query']=database_query(args.query_evaluation_id)
    target=ROOT/args.output;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(report,indent=2)+'\n')
    with target.with_suffix('.csv').open('w',newline='') as stream:
        fields=['records','repetition','trust_seconds','quality_seconds','detection_seconds','statistical_seconds','isolation_training_seconds','isolation_prediction_seconds','anomaly_occurrences','statistical_checks','peak_rss_bytes'];writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for d in report['datasets']:
            for row in d['raw_results']:writer.writerow({key:row[key] for key in fields})
    lines=['# Stage 7 synthetic trust and anomaly benchmarks','',report['methodology'],'',f"Timestamp: {report['timestamp']}",'','| Records | Repetitions | Trust/sec | Quality checks/sec | Detection seconds | Statistical phase seconds | IF train seconds | IF predict seconds | Peak RSS MiB |','| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for d in report['datasets']:
        a=d['aggregate'];lines.append(f"| {d['records']} | {d['repetitions']} | {a['trust_evaluations_per_second']['median']:.2f} | {a['quality_checks_per_second']['median']:.2f} | {a['detection_seconds']['median']:.6f} | {a['statistical_seconds']['median']:.6f} | {a['isolation_training_seconds']['median']:.6f} | {a['isolation_prediction_seconds']['median']:.6f} | {a['peak_rss_bytes']/1048576:.2f} |")
    lines+=['','## Labelled synthetic evaluation','','Metrics refer to different labelled fixtures per method, not pooled accuracy or fraud performance.','','| Method | TP | FP | TN | FN | Precision | Recall | F1 | FPR | FNR |','| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for name in ['rule','statistical','isolation_forest']:
        m=report['evaluation'][name];lines.append('| '+name+' | '+' | '.join(str(m[k]) for k in ['tp','fp','tn','fn','precision','recall','f1','false_positive_rate','false_negative_rate'])+' |')
    lines+=['','Raw JSON includes case labels/outcomes, model holdout predictions, configuration, environment/source hashes, per-repetition timing/counts, query samples and measurements. CSV contains raw phase timings. Database query metrics are distinct from HTTP latency.','','```json',json.dumps(report['environment'],indent=2),'```','','Database query measurements:','```json',json.dumps(report['database_query'],indent=2),'```']
    target.with_suffix('.md').write_text('\n'.join(lines)+'\n');print('Saved',target,flush=True)
if __name__=='__main__':main()
