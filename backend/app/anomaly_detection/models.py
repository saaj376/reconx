"""Optional seeded Isolation Forest; persist safe JSON trees, never unpickle artifacts."""
import math
from decimal import Decimal,localcontext
from app.trust_engine.contracts import ModelConfig
from app.anomaly_detection.statistics import population,quantile
from app.financial_integrity.money import exact

def features(rows,scale):
    with localcontext() as ctx:
        ctx.prec=80
        return [[float(exact(r['value'])/exact(scale))] for r in rows]
def train(rows,configuration):
    import numpy as np,sklearn
    from sklearn.ensemble import IsolationForest
    config=ModelConfig.model_validate(configuration)
    if len(rows)<config.min_samples:raise ValueError('INSUFFICIENT_BASELINE_DATA')
    if len({population(r) for r in rows})!=1:raise ValueError('Model training requires exactly one tenant/provider/currency/event/account/metric population')
    values=sorted(exact(r['value']) for r in rows)
    if values[0]==values[-1]:raise ValueError('ZERO_VARIANCE_BASELINE')
    if len(set(values))<config.min_distinct_values:raise ValueError('INSUFFICIENT_FEATURE_DIVERSITY')
    with localcontext() as ctx:
        ctx.prec=80;scale=max(Decimal(1),quantile(values,Decimal('.5')).copy_abs())
    matrix=np.asarray(features(rows,str(scale)),dtype=np.float32)
    if not np.isfinite(matrix).all():raise ValueError('Nonfinite statistical features')
    forest=IsolationForest(n_estimators=config.n_estimators,max_samples=min(config.max_samples,len(rows)),contamination=float(config.contamination),random_state=config.random_seed,n_jobs=1).fit(matrix)
    trees=[]
    for tree in forest.estimators_:
        t=tree.tree_;trees.append({'left':t.children_left.tolist(),'right':t.children_right.tolist(),'feature':t.feature.tolist(),'threshold':[str(v) for v in t.threshold.tolist()],'samples':t.n_node_samples.tolist()})
    return {'format':'reconx-isolation-json-v1','library':'scikit-learn','library_version':sklearn.__version__,'population':list(population(rows[0])),
        'features':['amount_to_training_median_ratio'],'scale':str(scale),'max_samples':int(forest.max_samples_),'offset':str(float(forest.offset_)),'trees':trees,
        'configuration':config.model_dump(mode='json'),'training_ids':[r['id'] for r in rows],'training_count':len(rows),'training_end':max(r['occurred_at'] for r in rows),'training_available_at':max(r['available_at'] for r in rows)}

def path_length(n):
    if n<=1:return 0.0
    if n==2:return 1.0
    return 2*(math.log(n-1)+0.5772156649015329)-2*(n-1)/n

def predict(rows,artifact):
    import numpy as np
    if artifact.get('format')!='reconx-isolation-json-v1':raise ValueError('Unsupported model artifact version')
    if len(artifact['trees'])>200 or not artifact['trees']:raise ValueError('Invalid model tree budget')
    matrix=np.asarray(features(rows,artifact['scale']),dtype=np.float32)
    if not np.isfinite(matrix).all():raise ValueError('Nonfinite features')
    output=[];denominator=path_length(artifact['max_samples'])
    training_ids=set(artifact['training_ids'])
    for row,vector in zip(rows,matrix):
        if list(population(row))!=artifact['population']:raise ValueError('Model population does not match tenant/provider/currency/type/account/metric')
        from app.trust_engine.engine import date
        if date(row['available_at'])<date(artifact['training_available_at']):raise ValueError('Prediction precedes training evidence availability')
        if row['id'] in training_ids:raise ValueError('Training observations are not holdout predictions')
        depth_total=0.0
        for tree in artifact['trees']:
            node=0;depth=0
            while tree['left'][node]!=-1:
                node=tree['left'][node] if float(vector[tree['feature'][node]])<=float(tree['threshold'][node]) else tree['right'][node];depth+=1
                if depth>64:raise ValueError('Invalid model tree depth')
            depth_total+=depth+path_length(tree['samples'][node])
        score=-(2**(-depth_total/(len(artifact['trees'])*denominator))) if denominator else -.5
        decision=score-float(artifact['offset']);output.append({'record_id':row['id'],'anomalous':decision<0,'decision_function':str(decision),'score_samples':str(score),'offset':artifact['offset'],
            'observed':row['value'],'features':{'amount_to_training_median_ratio':str(float(vector[0]))},'training_scale':artifact['scale'],'explanation':'Seeded isolation depth in one compatible population; the sole statistical feature is amount/training median. This is an outlier signal, not fraud or financial correctness.'})
    return output

def metrics(predictions,labels):
    if set(p['record_id'] for p in predictions)!=set(labels):raise ValueError('Labels must cover exactly the evaluated records')
    tp=fp=tn=fn=0
    for p in predictions:
        truth=labels[p['record_id']];flag=p['anomalous']
        tp+=int(truth and flag);fp+=int(not truth and flag);tn+=int(not truth and not flag);fn+=int(truth and not flag)
    def ratio(a,b):
        with localcontext() as ctx:
            ctx.prec=80;return str(Decimal(a)/Decimal(b)) if b else None
    return {'tp':tp,'fp':fp,'tn':tn,'fn':fn,'precision':ratio(tp,tp+fp),'recall':ratio(tp,tp+fn),'f1':ratio(2*tp,2*tp+fp+fn),'false_positive_rate':ratio(fp,fp+tn),'false_negative_rate':ratio(fn,fn+tp)}
