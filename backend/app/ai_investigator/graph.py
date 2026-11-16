"""Bounded stateful LangGraph orchestration over the existing MCP server."""
import asyncio
from datetime import datetime,timezone,timedelta
from uuid import UUID
import re
import time
from langgraph.graph import StateGraph,START,END
from langgraph.types import interrupt
from app.ai_investigator.schemas import GraphState,Interpretation,Draft,Scope,Report
from app.ai_investigator.configuration import WORKFLOW_VERSION
from app.ai_investigator.llm import ModelError
from app.ai_investigator.mcp_client import ToolError,ALLOWED_TOOLS
from app.ai_investigator.evidence import extract_facts,validate_facts,evaluate_facts,validate_report,MONEY_FIELDS
from app.ingestion.payloads import fingerprint,canonical
from app.services.persistence import InvalidOperation


class InvestigationGraph:
    def __init__(self,repository,settings,model,mcp,checkpointer,*,elapsed_ms=0):
        self.repo=repository;self.settings=settings;self.model=model;self.mcp=mcp;self.saver=checkpointer
        self.started=time.monotonic();self.deadline=self.started+max(0,settings.deadline_seconds-elapsed_ms/1000)
        self.available=set(mcp.tools)

    async def model_call(self,name,schema,payload):
        if len(canonical(payload).encode())>self.settings.max_context_bytes:raise ModelError('model_context_budget_exceeded')
        from app.ai_investigator.prompts import PROMPT_VERSION
        key=fingerprint({'prompt_version':PROMPT_VERSION,'model':self.settings.llm_model,'routes':[self.settings.llm_query_model,self.settings.llm_report_model],'kind':'model','name':name,'input':payload,'workflow':WORKFLOW_VERSION})
        old=self.repo.call(key)
        if old:
            if old.status=='COMPLETED':return old.response,old.usage
            raise ModelError(old.error_code or 'model_outcome_unknown')
        reserved=2*(len(canonical({'schema':schema.model_json_schema(),'payload':payload}).encode())+1024+self.settings.max_output_tokens)
        self.repo.reserve(key,'model',name,self.settings,reserved)
        started=time.monotonic()
        try:
            result=await asyncio.wait_for(self.model.structured(schema,payload,self.settings.max_output_tokens),timeout=min(self.settings.model_timeout_seconds*2+1,max(.01,self.deadline-time.monotonic())))
            validated=schema.model_validate(result.output)
            usage={'input_tokens':result.input_tokens,'output_tokens':result.output_tokens,'model_version':result.model_version,'attempts':result.attempts,'cost_usd':result.estimated_cost_usd,'cached_input_tokens':result.cached_input_tokens,'prompt_version':result.prompt_version,'static_cache_status':result.static_cache_status}
            self.repo.complete(key,response=validated.model_dump(mode='json'),usage=usage,duration_ms=(time.monotonic()-started)*1000)
            return validated.model_dump(mode='json'),usage
        except (ModelError,asyncio.TimeoutError) as exc:
            code=exc.code if isinstance(exc,ModelError) else 'model_timeout'
            self.repo.complete(key,error=code,duration_ms=(time.monotonic()-started)*1000);raise ModelError(code) from None
        except Exception:
            self.repo.complete(key,error='model_invalid_output',duration_ms=(time.monotonic()-started)*1000);raise ModelError('model_invalid_output') from None

    def node(self,name,action):
        async def run(state):
            self.repo.heartbeat(self.settings.deadline_seconds+10)
            if state.get('steps',0)>=self.settings.max_steps or time.monotonic()>=self.deadline:raise InvalidOperation('Investigation execution budget exceeded')
            step=state.get('steps',0)+1
            updates={'steps':step,'remaining_steps':self.settings.max_steps-step}
            self.repo.event(str(step)+':'+name,name,{'step':step,'workflow_version':WORKFLOW_VERSION})
            try:updates.update(await action(state))
            except ModelError as exc:
                updates.update(execution_status='FAILED',classification='TOOL_EXECUTION_FAILED',error_details=state.get('error_details',[])+[exc.code],limitations=state.get('limitations',[])+['The model is unavailable or returned unsupported structured output.'])
                if name=='report_generation':updates.update(await self.report({**state,**updates}))
            return updates
        return run

    async def understand(self,state):
        from app.ai_investigator.routing import route, ROUTER_VERSION
        routed=route(state['original_user_query'],state['identified_scope'])
        if routed is not None:
            result=routed.model_dump(mode='json');usage={'model_version':ROUTER_VERSION}
            self.repo.event('query-routing','query_routed',{'router_version':ROUTER_VERSION,'model_call_saved':True})
        else:
            result,usage=await self.model_call('query_understanding',Interpretation,{'query':state['original_user_query'],
                'provided_scope':state['identified_scope'],'reference_date_utc':datetime.now(timezone.utc).date().isoformat(),
                'available_read_tools':sorted(self.available),'instruction':'Extract only UUIDs actually supplied in the query or provided scope. External labels require clarification. Never interpret a user amount as evidence.'})
        interpretation=Interpretation.model_validate(result);original=Scope.model_validate(state['identified_scope'])
        supplied=set(re.findall(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}',state['original_user_query']))
        for value in original.model_dump(mode='json').values():
            if isinstance(value,list):supplied.update(value)
            elif isinstance(value,str):supplied.add(value)
        inferred=interpretation.scope.model_dump(mode='json')
        for name,value in inferred.items():
            if name.endswith('_ids') and any(identifier not in supplied for identifier in value):raise ModelError('model_fabricated_identifier')
            if name=='provider_id' and value and value not in supplied:raise ModelError('model_fabricated_identifier')
        for key,value in original.model_dump(mode='json').items():
            if value not in (None,[]):inferred[key]=value
        scope=Scope.model_validate(inferred)
        if scope.settlement_ids:interpretation.workflow='settlement'
        elif scope.discrepancy_ids:interpretation.workflow='general'
        elif scope.transaction_ids and interpretation.workflow not in ('transaction','fee','duplicate'):interpretation.workflow='transaction'
        elif scope.reconciliation_run_ids and interpretation.workflow=='daily':interpretation.workflow='general'
        mutating=interpretation.objective!='investigate' or bool(re.search(r'(?i)\b(initiate|execute|issue|make|send|approve|delete|modify|override)\b.{0,35}\b(refund|payout|transfer|ledger|transaction|fee rule|match)\b',state['original_user_query']))
        relevant=any([scope.transaction_ids,scope.settlement_ids,scope.discrepancy_ids,scope.reconciliation_run_ids,scope.provider_id,scope.date,scope.start])
        needs=interpretation.needs_clarification or not relevant
        if interpretation.workflow=='transaction' and not scope.transaction_ids:needs=True
        if interpretation.workflow=='settlement' and not scope.settlement_ids and not scope.reconciliation_run_ids:needs=True
        return {'investigation_type':interpretation.workflow,'investigation_objective':interpretation.objective,'identified_scope':scope.model_dump(mode='json'),
            'needs_clarification':needs and not mutating,'review_reason':'Provide a canonical UUID or an explicit UTC reporting date/provider scope.' if needs and not mutating else None,
            'execution_status':'OUT_OF_SCOPE' if mutating else 'RUNNING','model_version':usage['model_version'],'token_usage':self.repo.usage(),
            'limitations':state.get('limitations',[])+(['Financial mutations and administrative actions are outside this investigator.'] if mutating else [])}

    async def plan(self,state):
        scope=Scope.model_validate(state['identified_scope']);workflow=state['investigation_type'];calls=[];limitations=list(state.get('limitations',[]))
        def tool(name,args):
            if name in self.available:calls.append({'name':name,'arguments':args,'resource':False})
            else:limitations.append('Required MCP capability unavailable: '+name)
        if workflow=='settlement':
            for identifier in scope.settlement_ids[:1]:tool('get_settlement_health',{'settlement_id':str(identifier)})
        if workflow=='transaction':
            for identifier in scope.transaction_ids[:2]:tool('get_transaction_details',{'transaction_id':str(identifier)})
        if workflow in ('fee','duplicate'):
            args={}
            if scope.provider_id:args['provider_id']=str(scope.provider_id)
            if scope.reconciliation_run_ids:args['reconciliation_run_id']=str(scope.reconciliation_run_ids[0])
            if scope.transaction_ids:args['transaction_id']=str(scope.transaction_ids[0])
            name='detect_fee_anomalies' if workflow=='fee' else 'detect_duplicate_transactions'
            tool(name,args);tool(name,args|{'evidence_kind':'anomalies'})
            if scope.date or scope.start:limitations.append('Candidate APIs do not support date filters; findings are not certified as complete for the requested day.')
        if workflow=='daily':
            tool('get_settlement_health',{**({'date':scope.date.isoformat()} if scope.date else {}),**({'provider_id':str(scope.provider_id)} if scope.provider_id else {})})
            calls.extend([{'name':'reconx://providers','arguments':{},'resource':True},{'name':'reconx://discrepancies/open?page_size=10','arguments':{},'resource':True}])
            limitations.append('Provider status and open-discrepancy resource coverage is tenant-wide/current, not a date-filtered historical snapshot.')
        for identifier in scope.discrepancy_ids[:1]:tool('investigate_discrepancy',{'discrepancy_id':str(identifier)})
        for identifier in scope.reconciliation_run_ids[:1]:calls.append({'name':'reconx://reconciliation/'+str(identifier),'arguments':{},'resource':True})
        if not calls:
            args={'page_size':10}
            if scope.provider_id:args['provider_id']=str(scope.provider_id)
            if scope.start:args['start']=scope.start.isoformat()
            if scope.end:args['end']=scope.end.isoformat()
            tool('get_transactions',args)
        unique={fingerprint(call):call for call in calls}
        omitted=len(unique)>self.settings.max_tool_calls
        return {'missing_evidence':state.get('missing_evidence',[])+(['Tool budget omitted planned evidence retrieval.'] if omitted else []),
            'planned_tool_calls':list(unique.values())[:self.settings.max_tool_calls],
            'investigation_plan':[call['name'] for call in unique.values()],'limitations':sorted(set(limitations))}

    async def select(self,state):
        pending=state.get('planned_tool_calls',[])
        return {'selected_tool_call':pending[0] if pending else None,'planned_tool_calls':pending[1:] if pending else []}

    async def execute_tool(self,state):
        call=state.get('selected_tool_call')
        if not call:return {}
        kind='resource' if call['resource'] else 'tool'
        key=fingerprint({'kind':kind,'call':call,'workflow':WORKFLOW_VERSION})
        old=self.repo.call(key)
        if old and old.status=='COMPLETED':return {'pending_call_key':key,'completed_tool_calls':state.get('completed_tool_calls',[])+[key]}
        if old and old.status=='FAILED':return {'pending_call_key':None,'error_details':state.get('error_details',[])+[old.error_code or 'tool_failed']}
        self.repo.reserve(key,kind,call['name'],self.settings)
        started=time.monotonic()
        try:
            result=await asyncio.wait_for(self.mcp.call(call['name'],call['arguments'],resource=call['resource'],correlation_id=state['investigation_id']),
                timeout=min(self.settings.tool_timeout_seconds,max(.01,self.deadline-time.monotonic())))
            self.repo.complete(key,response=result,duration_ms=(time.monotonic()-started)*1000)
            return {'pending_call_key':key,'completed_tool_calls':state.get('completed_tool_calls',[])+[key],'tool_call_count':self.repo.usage()['tool_calls']}
        except Exception as exc:
            code=exc.code if isinstance(exc,ToolError) else 'mcp_tool_timeout' if isinstance(exc,asyncio.TimeoutError) else 'mcp_connection_failed'
            self.repo.complete(key,error=code,duration_ms=(time.monotonic()-started)*1000)
            return {'pending_call_key':None,'error_details':state.get('error_details',[])+[code],'tool_call_count':self.repo.usage()['tool_calls']}

    async def collect(self,state):
        key=state.get('pending_call_key')
        if not key:return {}
        call=self.repo.call(key);response=call.response
        if not response:return {}
        facts=extract_facts(response,call.id)
        metadata={'evidence_id':str(call.id),'call_key':key,'name':call.name,'request_id':response['request_id'],'as_of':response['as_of'],
            'source_completeness':response['source_completeness'],'response_hash':fingerprint(response)}
        records={r['evidence_id']:r for r in state.get('retrieved_records',[])};records[str(call.id)]=metadata
        combined={f['id']:f for f in state.get('facts',[])};combined.update({f['id']:f for f in facts})
        limitations=list(state.get('limitations',[]))+response.get('limitations',[])
        if len(combined)>120:limitations.append('Fact budget reached; evidence coverage is partial.')
        missing=list(state.get('missing_evidence',[]))
        if not facts:missing.append('No usable financial facts were returned by '+call.name+'.')
        if isinstance(response.get('data'),dict) and response['data'].get('next_cursor'):missing.append('Additional MCP result pages were not retrieved; coverage is incomplete.')
        if len(combined)>120:missing.append('Fact budget limited source coverage.')
        if response['source_completeness']!='PERSISTED_EVIDENCE_ONLY':missing.append('MCP evidence source completeness is partial.')
        # Record UUIDs from typed facts; these cannot be generated by a model.
        return {'retrieved_records':list(records.values()),'facts':list(combined.values())[:120],
            'evidence_references':list(records),'source_record_ids':sorted({s for f in combined.values() for s in f['source_record_ids']}),
            'reconciliation_run_ids':sorted({f['reconciliation_run_id'] for f in combined.values() if f['reconciliation_run_id']}),
            'limitations':sorted(set(limitations)),'missing_evidence':sorted(set(missing))}

    def responses(self,state):
        result={}
        for record in state.get('retrieved_records',[]):
            call=self.repo.call(record['call_key'])
            if call and call.response:result[str(call.id)]=call.response
        return result

    async def validate(self,state):
        facts,errors=validate_facts(state.get('facts',[]),self.responses(state),self.repo.ctx.tenant_id)
        freshness=['Persisted Trust Engine freshness evidence is degraded or incomplete.'] if any(f.get('dimension')=='data_freshness' and f['field']=='status' and f['value']!='PASSED' for f in facts) else []
        return {'facts':facts,'missing_evidence':sorted(set(state.get('missing_evidence',[])+errors+freshness))}

    async def analyze(self,state):
        facts=state.get('facts',[])
        return {'confirmed_facts':[f for f in facts if f['field'] not in MONEY_FIELDS],
            'calculated_values':[f for f in facts if f['field'] in MONEY_FIELDS]}

    async def evaluate(self,state):
        classification,contradictions=evaluate_facts(state.get('facts',[]),state.get('missing_evidence',[]),state.get('error_details',[]))
        return {'classification':classification,'contradictions':contradictions}

    async def followup(self,state):
        pending=list(state.get('planned_tool_calls',[]));completed=set(state.get('completed_tool_calls',[]))
        if not pending and state.get('followups',0)==0:
            if state.get('reconciliation_run_ids'):
                pending.append({'name':'reconx://reconciliation/'+state['reconciliation_run_ids'][0],'arguments':{},'resource':True})
            elif state['investigation_type'] in ('fee','duplicate'):
                candidates=[f['entity_id'] for f in state.get('facts',[]) if f.get('entity_id') and f['category']=='transaction']
                if candidates:pending.append({'name':'get_transaction_details','arguments':{'transaction_id':candidates[0]},'resource':False})
        pending=[call for call in pending if fingerprint({'kind':'resource' if call['resource'] else 'tool','call':call,'workflow':WORKFLOW_VERSION}) not in completed]
        return {'planned_tool_calls':pending,'followups':state.get('followups',0)+1}

    async def report(self,state):
        facts=state.get('facts',[]);errors=list(state.get('error_details',[]));classification=state.get('classification','INSUFFICIENT_EVIDENCE');limitations=list(state.get('limitations',[]))
        critical_ids={f.get('entity_id') for f in facts if f['value'] in ('FAILED','BLOCKED')}
        ranked=sorted(facts,key=lambda f:(f.get('entity_id') not in critical_ids,f['category']!='integrity',f['field'] not in ('difference_minor','verification_status','financial_verification_status','status')))
        candidates=ranked[:25]
        selected=candidates;hypotheses=[]
        report_model_version=state.get('model_version',self.settings.llm_model or 'unconfigured')
        if facts and state.get('execution_status') not in ('FAILED','OUT_OF_SCOPE'):
            draft,usage=await self.model_call('report_selection',Draft,{'workflow':state['investigation_type'],
                'facts':[{'id':f['id'],'statement':f['statement']} for f in candidates],
                'missing_evidence':state.get('missing_evidence',[])[:10],
                'instruction':'Select only the supplied fact IDs. Hypotheses are provisional categories, never confirmed causes.'})
            report_model_version=usage['model_version']
            by_id={f['id']:f for f in candidates};requested=[str(v) for v in draft['selected_fact_ids']]
            if any(v not in by_id for v in requested):
                limitations.append('Unsupported model citations were blocked. No model-proposed factual claim was accepted.')
                classification='INVESTIGATION_REQUIRED';selected=[]
            else:selected=[by_id[v] for v in requested]
            allowed={'missing_source':'Hypothesis only: additional source evidence may be missing.',
                'delayed_reporting':'Hypothesis only: reporting delay may be relevant; timing evidence is required.',
                'ambiguous_relationship':'Hypothesis only: a record relationship may require analyst clarification.',
                'fee_policy_mismatch':'Hypothesis only: fee-policy applicability needs independent review.'}
            if state.get('missing_evidence') or classification!='CONFIRMED_FINDING':hypotheses=[allowed[v] for v in draft['hypotheses']]
        if state.get('execution_status')=='OUT_OF_SCOPE':classification='INVESTIGATION_REQUIRED';selected=[]
        if state.get('execution_status')=='FAILED':classification='TOOL_EXECUTION_FAILED';selected=[]
        missing=list(state.get('missing_evidence',[]))
        if not any(f['category']=='integrity' for f in facts):missing.append('No authoritative integrity checks were retrieved; financial verification cannot be established.')
        if not facts:missing.append('No supported financial facts were collected.')
        if missing and classification=='CONFIRMED_FINDING':classification='PARTIALLY_CONFIRMED'
        usage=self.repo.usage()
        report=Report(investigation_id=state['investigation_id'],query=state['original_user_query'],workflow=state.get('investigation_type','general'),
            classification=classification,scope=Scope.model_validate(state['identified_scope']),as_of=datetime.now(timezone.utc),
            executive_summary='Investigation result: '+classification+'. Findings below cite persisted backend evidence; this classification is not financial verification.',
            confirmed_facts=[f for f in selected if f['field'] not in MONEY_FIELDS],calculated_values=[f for f in selected if f['field'] in MONEY_FIELDS],
            hypotheses=hypotheses,contradictions=state.get('contradictions',[]),missing_evidence=sorted(set(missing)),unresolved_questions=state.get('unresolved_questions',[]),
            limitations=sorted(set(limitations+['Only explicitly retrieved MCP evidence is covered; no missing financial amount is inferred.',
                'Source/API/ML coverage is not certified by the language model.'])),
            recommended_next_steps=['Inspect cited backend source records.','Obtain missing evidence and request deterministic verification through existing authorized services.'],
            evidence_citations=sorted({f['evidence_id'] for f in selected}),confidence_explanation='Confidence is based on cited persisted facts and separate backend trust dimensions; no probability or financial success is inferred.',
            model_provider=self.settings.llm_provider,model_version=report_model_version,workflow_version=WORKFLOW_VERSION,
            token_usage=usage,cost_usd=self.repo.estimated_cost())
        return {'final_report':report.model_dump(mode='json'),'classification':classification,'token_usage':usage}

    async def final_validate(self,state):
        report=validate_report(state['final_report'],self.responses(state),self.repo.ctx.tenant_id)
        needs=bool(report.missing_evidence or report.contradictions or report.classification in ('INVESTIGATION_REQUIRED','TOOL_EXECUTION_FAILED'))
        needs=needs or any(f['value'] in ('FAILED','BLOCKED') for f in state.get('facts',[]))
        return {'final_report':report.model_dump(mode='json'),'needs_review':needs and not state.get('review_acknowledged',False) and state.get('execution_status')!='FAILED'}

    async def review(self,state):
        reason=state.get('review_reason') if state.get('needs_clarification') else 'Review incomplete, failed or conflicting financial evidence. Acknowledgment cannot change financial findings.'
        result=interrupt({'reason':reason,'investigation_id':state['investigation_id'],'classification':state.get('classification','INVESTIGATION_REQUIRED'),
            'missing_evidence':state.get('missing_evidence',[])[:10],'requires':'clarify' if state.get('needs_clarification') else 'acknowledge'})
        if result.get('decision')=='clarify' and state.get('needs_clarification'):
            scope=Scope.model_validate(result['scope'])
            return {'identified_scope':scope.model_dump(mode='json'),'needs_clarification':False,'review_acknowledged':False,'review_reason':None,'resume_route':'planning'}
        return {'review_acknowledged':True,'needs_review':False,'resume_route':'finish'}

    def compile(self):
        graph=StateGraph(GraphState)
        nodes={'query_understanding':self.understand,'investigation_planning':self.plan,'tool_selection':self.select,
            'mcp_tool_execution':self.execute_tool,'evidence_collection':self.collect,'evidence_validation':self.validate,
            'financial_analysis':self.analyze,'investigation_evaluation':self.evaluate,'follow_up_investigation':self.followup,
            'report_generation':self.report,'final_response_validation':self.final_validate,'human_review':self.review}
        for name,action in nodes.items():graph.add_node(name,self.node(name,action))
        graph.add_edge(START,'query_understanding')
        graph.add_conditional_edges('query_understanding',lambda s:'report_generation' if s.get('execution_status') in ('FAILED','OUT_OF_SCOPE') else 'human_review' if s.get('needs_clarification') else 'investigation_planning')
        graph.add_edge('investigation_planning','tool_selection');graph.add_edge('tool_selection','mcp_tool_execution')
        graph.add_edge('mcp_tool_execution','evidence_collection');graph.add_edge('evidence_collection','evidence_validation')
        graph.add_edge('evidence_validation','financial_analysis');graph.add_edge('financial_analysis','investigation_evaluation')
        def route(s):
            if s.get('tool_call_count',0)>=self.settings.max_tool_calls:return 'report_generation'
            if s.get('planned_tool_calls') or s.get('followups',0)==0:return 'follow_up_investigation'
            return 'report_generation'
        graph.add_conditional_edges('investigation_evaluation',route)
        graph.add_conditional_edges('follow_up_investigation',lambda s:'tool_selection' if s.get('planned_tool_calls') else 'report_generation')
        graph.add_edge('report_generation','final_response_validation')
        graph.add_conditional_edges('final_response_validation',lambda s:'human_review' if s.get('needs_review') else END)
        graph.add_conditional_edges('human_review',lambda s:'investigation_planning' if s.get('resume_route')=='planning' else END)
        return graph.compile(checkpointer=self.saver)
