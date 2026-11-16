import { parseFinancialJSON } from '../services/financialJson';
import { useEffect, useState } from 'react';
import { useWorkspace } from '../services/workspace';
import { config } from '../services/config';

type Connection = { id:string; provider_id:string; name:string; status:string; environment:string; capabilities:string[]; last_successful_sync:string|null; last_sync_status:string|null };
type Sync = { id:string; status:string; kind:string; checkpoint:number; retrieved:number; accepted:number; rejected:number; duplicates:number; failed:number; last_error:string|null };
type ProviderRecord = { raw_id:string; environment:string; payload:unknown; canonical:unknown[]; normalization:unknown[]; reconciliation:unknown[]; financial_integrity:unknown[]; trust:unknown[]; anomalies:unknown[] };

export function ProvidersPage() {
  const workspace=useWorkspace();
  const [token,setToken]=useState(workspace.token);
  useEffect(() => { setToken(workspace.token); setConnections([]); setSelected(null); setSyncs([]); setRecords([]); }, [workspace.token]);
  const [connections,setConnections]=useState<Connection[]>([]);
  const [selected,setSelected]=useState<Connection|null>(null);
  const [syncs,setSyncs]=useState<Sync[]>([]);
  const [records,setRecords]=useState<ProviderRecord[]>([]);
  const [providerId,setProviderId]=useState('');
  const [name,setName]=useState('PayPal Sandbox');
  const [start,setStart]=useState(''); const [end,setEnd]=useState('');
  const [message,setMessage]=useState(''); const [busy,setBusy]=useState(false);
  const [offset,setOffset]=useState(0);
  async function api<T>(path:string,method='GET',body?:unknown):Promise<T> {
    const result=await fetch(`${config.apiBaseUrl}/api/v1/provider-connections${path}`,{method,
      headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
    const data=typeof result.text === 'function' ? parseFinancialJSON(await result.text()) : await result.json();
    if(!result.ok) throw new Error(data.error?.message || `Request failed (${result.status})`);
    return data;
  }
  async function action(work:()=>Promise<void>) {
    setBusy(true);setMessage('');try{await work();}catch(e){setMessage(e instanceof Error?e.message:'Request failed');}finally{setBusy(false);}
  }
  async function load(){setConnections(await api<Connection[]>(''));}
  async function inspect(connection:Connection,pageOffset=0){
    setSelected(connection);setOffset(pageOffset);
    const [jobs,rows]=await Promise.all([api<Sync[]>(`/${connection.id}/syncs`),api<ProviderRecord[]>(`/${connection.id}/records?offset=${pageOffset}`)]);
    setSyncs(jobs);setRecords(rows);
  }
  return <section className="panel"><span className="small-tag">STAGE 8 · SANDBOX</span><h1>Providers</h1>
    <p>Connect PayPal Sandbox and inspect source evidence, synchronization, and financial results.</p>
    <form onSubmit={e=>{e.preventDefault();void action(load);}}>
      <label>Development operator token <input type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)}/></label>
      <button disabled={busy||!token}>Load connections</button>
    </form>
    <p>Configure PAYPAL_CLIENT_ID, PAYPAL_CLIENT_SECRET and PAYPAL_WEBHOOK_ID in the backend environment. Credentials stay on the server. This page uses your existing operator access token for this session.</p>
    {message&&<p role="status">{message}</p>}
    <form onSubmit={e=>{e.preventDefault();void action(async()=>{await api('','POST',{provider_id:providerId,name});await load();setMessage('Sandbox connection saved. Test connectivity next.');});}}>
      <h2>Add PayPal Sandbox connection</h2>
      <label>Existing native PayPal provider UUID <input required value={providerId} onChange={e=>setProviderId(e.target.value)}/></label>
      <label>Connection name <input required maxLength={100} value={name} onChange={e=>setName(e.target.value)}/></label>
      <button disabled={busy||!token}>Create connection</button>
    </form>
    {connections.map(c=><article key={c.id}><h2>{c.name} <span className="small-tag">{c.environment}</span></h2>
      <p>{c.status} · Last sync: {c.last_successful_sync||'Never'} · {c.last_sync_status||'No synchronization yet'}</p>
      <p>Available adapter capabilities: {c.capabilities.join(', ')}. Account permissions are checked when each API is called.</p>
      <button disabled={busy} onClick={()=>void action(()=>inspect(c))}>Inspect</button>{' '}
      <button disabled={busy} onClick={()=>void action(async()=>{const result=await api(`/${c.id}/test`,'POST');setMessage(JSON.stringify(result));await load();})}>Test connection</button>{' '}
      <button disabled={busy} onClick={()=>void action(async()=>{await api(`/${c.id}/${c.status==='DISCONNECTED'?'reconnect':'disconnect'}`,'POST');await load();})}>{c.status==='DISCONNECTED'?'Reconnect':'Disconnect'}</button>
    </article>)}
    {selected&&<><h2>Synchronization · {selected.name}</h2>
      <form onSubmit={e=>{e.preventDefault();void action(async()=>{await api(`/${selected.id}/sync`,'POST',{request_key:crypto.randomUUID(),...(start?{start:new Date(start).toISOString()}:{}),...(end?{end:new Date(end).toISOString()}:{})});await inspect(selected);});}}>
        <label>Start (local time) <input type="datetime-local" value={start} onChange={e=>setStart(e.target.value)}/></label>
        <label>End (local time) <input type="datetime-local" value={end} onChange={e=>setEnd(e.target.value)}/></label>
        <p>Leave dates empty for incremental synchronization. Date ranges are limited to 31 days. Reporting can lag behind Sandbox activity.</p>
        <button disabled={busy}>Queue synchronization</button>{' '}<button type="button" disabled={busy} onClick={()=>void action(()=>inspect(selected,offset))}>Refresh</button>
      </form>
      <div style={{overflowX:'auto'}}><table><thead><tr>{['Job','Status','Retrieved','Accepted','Rejected','Duplicates','Failed attempts','Next page','Error','Recovery'].map(h=><th key={h}>{h}</th>)}</tr></thead>
      <tbody>{syncs.map(s=><tr key={s.id}><td>{s.id.slice(0,8)}</td><td>{s.status}</td><td>{s.retrieved}</td><td>{s.accepted}</td><td>{s.rejected}</td><td>{s.duplicates}</td><td>{s.failed}</td><td>{s.checkpoint}</td><td>{s.last_error||'—'}</td><td>{['PAUSED','FAILED','PENDING','RUNNING'].includes(s.status)&&<button disabled={busy} onClick={()=>void action(async()=>{await api(`/${selected.id}/syncs/${s.id}/${['PAUSED','FAILED'].includes(s.status)?'resume':'pause'}`,'POST');await inspect(selected,offset);})}>{['PAUSED','FAILED'].includes(s.status)?'Resume':'Pause'}</button>}</td></tr>)}</tbody></table></div>
      <h2>Provider transaction explorer</h2><p>Sandbox evidence. Empty result sections mean no result has been recorded.</p>
      {records.map(r=><details key={r.raw_id}><summary>{r.environment} · {r.raw_id}</summary><pre style={{overflowX:'auto'}}>{JSON.stringify(r,null,2)}</pre></details>)}
      <button disabled={busy||offset===0} onClick={()=>void action(()=>inspect(selected,Math.max(0,offset-25)))}>Previous records</button>{' '}
      <button disabled={busy||records.length<25} onClick={()=>void action(()=>inspect(selected,offset+25))}>Next records</button>
    </>}
  </section>;
}
