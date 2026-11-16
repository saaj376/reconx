"""LangGraph-compatible PostgreSQL saver with a deliberately non-executable JSON codec."""
from datetime import datetime,timezone
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.dialects.postgresql import insert
from langgraph.checkpoint.base import BaseCheckpointSaver,CheckpointTuple,WRITES_IDX_MAP
from langgraph.types import Interrupt
from app import models as m
from app.ingestion.payloads import canonical


class StateAccessError(Exception):pass


def encode(value):
    if value is None or isinstance(value,(str,int,float,bool)):return {'kind':'scalar','value':value}
    if isinstance(value,Interrupt):return {'kind':'interrupt','id':value.id,'value':encode(value.value)}
    if isinstance(value,dict):return {'kind':'dict','value':[[str(k),encode(v)] for k,v in value.items()]}
    if isinstance(value,(list,tuple)):return {'kind':'tuple' if isinstance(value,tuple) else 'list','value':[encode(v) for v in value]}
    raise TypeError('Unsupported private checkpoint type')


def decode(value):
    kind=value['kind']
    if kind=='scalar':return value['value']
    if kind=='dict':return {k:decode(v) for k,v in value['value']}
    if kind in ('list','tuple'):
        items=[decode(v) for v in value['value']]
        return tuple(items) if kind=='tuple' else items
    if kind=='interrupt':return Interrupt(value=decode(value['value']),id=value['id'])
    raise ValueError('Unsupported checkpoint encoding')


class PostgresInvestigationSaver(BaseCheckpointSaver):
    def __init__(self,engine,context,investigation_id,*,owner=None,max_bytes=524288):
        super().__init__();self.engine=engine;self.ctx=context;self.identifier=investigation_id;self.owner=owner;self.max_bytes=max_bytes
        self.thread_id=str(context.tenant_id)+':'+str(investigation_id)

    def _guard(self,db,config,lock=False):
        configurable=config.get('configurable',{})
        if configurable.get('thread_id')!=self.thread_id or configurable.get('checkpoint_ns','')!='':raise StateAccessError('Invalid investigation thread scope')
        stmt=select(m.Investigation).where(m.Investigation.id==self.identifier,m.Investigation.tenant_id==self.ctx.tenant_id,m.Investigation.actor_id==self.ctx.actor_id)
        row=db.scalar(stmt.with_for_update() if lock else stmt)
        if row is None or row.expires_at<=datetime.now(timezone.utc) or row.status=='CANCELLED' or self.owner is not None and row.execution_owner!=self.owner:raise StateAccessError('Investigation is unavailable')

    def _where(self,model):return [model.tenant_id==self.ctx.tenant_id,model.investigation_id==self.identifier]
    def _config(self,identifier):return {'configurable':{'thread_id':self.thread_id,'checkpoint_ns':'','checkpoint_id':identifier}}

    def get_tuple(self,config):
        with Session(self.engine) as db:
            self._guard(db,config)
            stmt=select(m.InvestigationCheckpoint).where(*self._where(m.InvestigationCheckpoint))
            identifier=config.get('configurable',{}).get('checkpoint_id')
            if identifier:stmt=stmt.where(m.InvestigationCheckpoint.checkpoint_id==identifier)
            row=db.scalar(stmt.order_by(m.InvestigationCheckpoint.checkpoint_id.desc()).limit(1))
            if row is None:return None
            writes=list(db.scalars(select(m.InvestigationWrite).where(*self._where(m.InvestigationWrite),m.InvestigationWrite.checkpoint_id==row.checkpoint_id).order_by(m.InvestigationWrite.task_id,m.InvestigationWrite.idx)))
            return CheckpointTuple(self._config(row.checkpoint_id),decode(row.checkpoint),decode(row.checkpoint_metadata),
                self._config(row.parent_id) if row.parent_id else None,[(w.task_id,w.channel,decode(w.value)) for w in writes])

    def put(self,config,checkpoint,metadata,new_versions):
        data,meta=encode(checkpoint),encode(metadata)
        if len(canonical({'data':data,'metadata':meta}).encode())>self.max_bytes:raise StateAccessError('Checkpoint byte budget exceeded')
        with Session(self.engine) as db,db.begin():
            self._guard(db,config,lock=True)
            db.execute(insert(m.InvestigationCheckpoint).values(id=uuid4(),tenant_id=self.ctx.tenant_id,investigation_id=self.identifier,
                checkpoint_id=checkpoint['id'],parent_id=config.get('configurable',{}).get('checkpoint_id'),checkpoint=data,checkpoint_metadata=meta)
                .on_conflict_do_nothing(index_elements=['tenant_id','investigation_id','checkpoint_id']))
        return self._config(checkpoint['id'])

    def put_writes(self,config,writes,task_id,task_path=''):
        with Session(self.engine) as db,db.begin():
            self._guard(db,config,lock=True)
            for idx,(channel,value) in enumerate(writes):
                encoded=encode(value)
                if len(canonical(encoded).encode())>self.max_bytes:raise StateAccessError('Checkpoint write exceeds budget')
                index=WRITES_IDX_MAP.get(channel,idx)
                stmt=insert(m.InvestigationWrite).values(id=uuid4(),tenant_id=self.ctx.tenant_id,investigation_id=self.identifier,
                    checkpoint_id=config['configurable']['checkpoint_id'],task_id=task_id,idx=index,channel=channel,value=encoded)
                keys=['tenant_id','investigation_id','checkpoint_id','task_id','idx']
                db.execute(stmt.on_conflict_do_update(index_elements=keys,set_={'channel':channel,'value':encoded}) if index<0 else stmt.on_conflict_do_nothing(index_elements=keys))

    def list(self,config,*,filter=None,before=None,limit=None):
        if filter:raise ValueError('Arbitrary checkpoint metadata search is unavailable')
        with Session(self.engine) as db:
            self._guard(db,config)
            stmt=select(m.InvestigationCheckpoint.checkpoint_id).where(*self._where(m.InvestigationCheckpoint))
            if before:stmt=stmt.where(m.InvestigationCheckpoint.checkpoint_id<before['configurable']['checkpoint_id'])
            ids=list(db.scalars(stmt.order_by(m.InvestigationCheckpoint.checkpoint_id.desc()).limit(min(limit or 50,100))))
        for identifier in ids:yield self.get_tuple(self._config(identifier))

    async def aget_tuple(self,config):return self.get_tuple(config)
    async def aput(self,config,checkpoint,metadata,new_versions):return self.put(config,checkpoint,metadata,new_versions)
    async def aput_writes(self,config,writes,task_id,task_path=''):return self.put_writes(config,writes,task_id,task_path)
    async def alist(self,config,*,filter=None,before=None,limit=None):
        for item in self.list(config,filter=filter,before=before,limit=limit):yield item
