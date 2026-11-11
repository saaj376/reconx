"""Explainable Decimal baselines; no incompatible populations or future leakage."""
from decimal import Decimal,localcontext
from datetime import datetime
from app.financial_integrity.money import exact,MoneyError
from app.trust_engine.contracts import AnomalyPolicy
from app.trust_engine.engine import date

def population(row):return tuple(str(row.get(key) or '') for key in ['tenant_id','provider_id','currency','event_type','account_reference','metric'])
def quantile(values,fraction):
    position=Decimal(len(values)-1)*fraction;i=int(position);j=min(i+1,len(values)-1)
    return values[i]+(values[j]-values[i])*(position-i)
def describe(rows,minimum):
    usable=[];excluded=[]
    for row in rows:
        try:exact(row.get('value'));usable.append(row)
        except MoneyError:excluded.append(row.get('id'))
    rows=usable;values=sorted(exact(r['value']) for r in rows)
    if len(values)<minimum:return {'status':'INSUFFICIENT_BASELINE_DATA','sample_count':len(values),'excluded_invalid_ids':excluded,'training_ids':[r['id'] for r in rows]}
    with localcontext() as ctx:
        ctx.prec=80
        n=Decimal(len(values));mean=sum(values)/n;var=sum((v-mean)**2 for v in values)/n;median=quantile(values,Decimal('.5'))
        mad=quantile(sorted(abs(v-median) for v in values),Decimal('.5'));q1=quantile(values,Decimal('.25'));q3=quantile(values,Decimal('.75'))
        return {'status':'READY','sample_count':len(values),'excluded_invalid_ids':excluded,'mean':str(mean),'std':str(var.sqrt()),'median':str(median),'mad':str(mad),'q1':str(q1),'q3':str(q3),'iqr':str(q3-q1),'training_ids':[r['id'] for r in rows]}

def prepare(history,cutoff,as_of,policy):
    groups={}
    for row in history:
        if date(row['occurred_at'])>=cutoff or date(row['available_at'])>min(as_of,cutoff):continue
        try:exact(row.get('value'))
        except MoneyError:continue
        groups.setdefault(population(row),[]).append(row)
    return {key:sorted(rows,key=lambda r:(date(r['occurred_at']),r['id'])) for key,rows in groups.items()}

def evaluate(targets,history,cutoff,as_of,policy=None):
    policy=AnomalyPolicy.model_validate(policy or {});groups=prepare(history,cutoff,as_of,policy);cache={};results=[];baselines=[]
    for row in targets:
        if date(row['available_at'])>as_of or date(row['occurred_at'])>as_of:continue
        key=population(row);season=None
        if policy.seasonality=='weekday_hour':season=(date(row['occurred_at']).weekday(),date(row['occurred_at']).hour)
        cache_key=(*key,season)
        if cache_key not in cache:
            rows=groups.get(key,[])
            if season:rows=[r for r in rows if (date(r['occurred_at']).weekday(),date(r['occurred_at']).hour)==season]
            summary=describe(rows,policy.min_samples);baseline={'population':list(key),'season':season,'cutoff':cutoff.isoformat(),'available_as_of':as_of.isoformat(),**summary}
            if summary['status']=='READY':
                baseline['rolling']=describe(rows[-max(policy.min_samples,30):],policy.min_samples)
                with localcontext() as ctx:
                    ctx.prec=80
                    origin=date(rows[0]['occurred_at']);xs=[Decimal(str((date(r['occurred_at'])-origin).total_seconds())) for r in rows];ys=[exact(r['value']) for r in rows];n=len(xs);xm=sum(xs)/n;ym=sum(ys)/n;den=sum((x-xm)**2 for x in xs)
                    if den:
                        slope=sum((x-xm)*(y-ym) for x,y in zip(xs,ys))/den;intercept=ym-slope*xm;residual=(sum((y-(intercept+slope*x))**2 for x,y in zip(xs,ys))/n).sqrt()
                        baseline['trend']={'origin':origin.isoformat(),'last_time':rows[-1]['occurred_at'],'span_seconds':str(max(xs)-min(xs)),'slope':str(slope),'intercept':str(intercept),'residual_std':str(residual)}
            cache[cache_key]=(rows,baseline);baselines.append(baseline)
        rows,baseline=cache[cache_key]
        try:observed=exact(row.get('value'))
        except MoneyError:
            results.extend({'record_id':row['id'],'population':list(key),'metric':row['metric'],'method':method,'status':'NOT_EVALUABLE','anomalous':False,'explanation':'Missing or nonfinite metric value is excluded, never substituted with zero.'} for method in policy.methods);continue
        for method in policy.methods:
            result={'record_id':row['id'],'population':list(key),'metric':row['metric'],'method':method,'rule_version':'1','observed':str(observed),'expected':None,'deviation':None,'status':baseline['status'],'anomalous':False,'baseline_key':list(cache_key[:-1])+[list(season) if season else None],'severity':'MEDIUM'}
            if baseline['status']!='READY':results.append(result);continue
            with localcontext() as ctx:
                ctx.prec=80
                mean,std,median,mad,iqr=[Decimal(baseline[k]) for k in ['mean','std','median','mad','iqr']];expected=mean;score=None;threshold=None;flag=False;status='NORMAL'
                if method in ['z_score','modified_z_score','iqr']:
                    spread={'z_score':std,'modified_z_score':mad,'iqr':iqr}[method]
                    if not spread:status='ZERO_VARIANCE_BASELINE'
                    elif method=='z_score':score=abs(observed-mean)/std;threshold=policy.z_threshold;flag=score>threshold
                    elif method=='modified_z_score':expected=median;score=Decimal('0.67448975')*abs(observed-median)/mad;threshold=policy.modified_z_threshold;flag=score>threshold
                    else:
                        expected=median;lower=Decimal(baseline['q1'])-policy.iqr_multiplier*iqr;upper=Decimal(baseline['q3'])+policy.iqr_multiplier*iqr
                        flag=not lower<=observed<=upper;result['bounds']={'lower':str(lower),'upper':str(upper)}
                elif method=='rolling':
                    rolling=baseline['rolling'];expected=Decimal(rolling['mean']);spread=Decimal(rolling['std'])
                    if not spread:status='ZERO_VARIANCE_BASELINE'
                    else:score=abs(observed-expected)/spread;threshold=policy.z_threshold;flag=score>threshold
                    result['rolling_sample_count']=rolling['sample_count']
                elif method=='moving_window':
                    # A single metric observation is compared with two equal historical windows.
                    half=min(len(rows)//2,30)
                    if half<max(2,policy.min_samples//2):status='INSUFFICIENT_BASELINE_DATA'
                    else:
                        previous=sum(exact(r['value']) for r in rows[-2*half:-half])/half;recent=sum(exact(r['value']) for r in rows[-half:])/half;expected=recent
                        if not previous or not recent:status='ZERO_VARIANCE_BASELINE'
                        else:score=abs(observed/recent);threshold=policy.window_ratio;flag=score>threshold or score<1/threshold
                        result['historical_window_means']={'previous':str(previous),'recent':str(recent),'sample_count_each':half}
                elif method=='trend':
                    fit=baseline.get('trend')
                    if not fit:status='INSUFFICIENT_BASELINE_DATA'
                    else:
                        horizon=Decimal(str((date(row['occurred_at'])-date(fit['last_time'])).total_seconds()));span=Decimal(fit['span_seconds'])
                        if horizon>span*policy.max_trend_horizon_ratio:status='INSUFFICIENT_BASELINE_DATA'
                        else:
                            slope=Decimal(fit['slope']);intercept=Decimal(fit['intercept']);forecast=intercept+slope*Decimal(str((date(row['occurred_at'])-date(fit['origin'])).total_seconds()));expected=forecast
                            residual=Decimal(fit['residual_std']);epsilon=abs(mean)*policy.rate_delta;limit=max(residual*policy.z_threshold,epsilon);flag=abs(observed-forecast)>limit
                            result['trend']={**fit,'absolute_deviation_limit':str(limit),'horizon_seconds':str(horizon),'max_horizon_ratio':str(policy.max_trend_horizon_ratio)}
                result.update(status='ANOMALOUS' if flag else status,anomalous=bool(flag),expected=str(expected),deviation=str(observed-expected),score=str(score) if score is not None else None,threshold=str(threshold) if threshold is not None else None,
                    explanation='Historical compatible population only; statistical deviation is not a financial discrepancy or fraud conclusion.')
            results.append(result)
    return {'results':results,'baselines':baselines}
