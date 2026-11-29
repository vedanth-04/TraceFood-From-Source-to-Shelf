import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { day, qty, money, timestamp, useApi, useCatalog, type Activity, type Batch, type Journey, type Page, type Resource } from './api';

export function Icon({name}: {name: string}) {
  const paths: Record<string,string> = {overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',farm:'M12 21V10 M12 15C3 15 3 7 3 7s9-1 9 8Zm0-4c0-8 9-8 9-8s0 9-9 8Z',facility:'M3 21V9l6 4V9l6 4V3h4v18Z M6 17h2m3 0h2m3 0h2',retailer:'M4 10v11h16V10 M2 10l3-7h14l3 7 M8 21v-7h8v7 M2 10c0 3 5 3 5 0 0 3 5 3 5 0 0 3 5 3 5 0 0 3 5 3 5 0',batch:'M5 4h5v5H5z M14 15h5v5h-5z M5 15h5v5H5z M7.5 9v6m2.5-8h7v8',registration:'M4 3h13l3 3v15H4Z M8 12h8m-4-4v8',search:'M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm6-2 6 6',copy:'M8 8h12v13H8z M16 8V3H3v13h5',menu:'M3 6h18M3 12h18M3 18h18',market:'M4 21V11h4v10m4 0V5h4v16m4 0V2h3v19',assistant:'M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3Z'};
  return <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]||paths.batch}/></svg>;
}
export function CopyId({value}: {value: string}) {
  const [message,setMessage] = useState('');
  return <span className="copy-wrap"><button type="button" className="icon-button" aria-label={`Copy ID ${value}`} title="Copy ID" onClick={async () => {try {await navigator.clipboard.writeText(value);setMessage('Copied');} catch {setMessage('Select the ID to copy');}}}><Icon name="copy"/></button><span className="sr-only" role="status">{message}</span></span>;
}
export function Status<T>({resource,children}: {resource: Resource<T>; children: (data: T) => ReactNode}) {
  if (resource.loading&&resource.data===undefined) return <p className="state" role="status">Loading records…</p>;
  if (resource.error) return <div className="state error" role="alert"><p>{resource.error}</p><button onClick={resource.retry}>Retry</button></div>;
  return resource.data === undefined ? null : <>{resource.loading&&<p className="note" role="status">Refreshing records…</p>}{children(resource.data)}</>;
}
export function Empty({children}: {children?: ReactNode}) {return <p className="state">{children||'No records match these filters.'}</p>;}
export function Heading({title,children,actions}: {title: string; children?: ReactNode; actions?: ReactNode}) {return <header className="page-heading"><div><h1>{title}</h1>{children&&<p>{children}</p>}</div>{actions&&<div className="heading-actions">{actions}</div>}</header>;}
export function Back({fallback,label}: {fallback: string; label: string}) {
  const location=useLocation();const from=location.state?.from;
  return <Link className="back-link" to={typeof from==='string'&&from.startsWith('/')&&!from.startsWith('//') ? from : fallback}>Back to {label}</Link>;
}
export function RecordLink({to,children}: {to: string;children: ReactNode}) {const l=useLocation();return <Link to={to} state={{from:l.pathname+l.search}}>{children}</Link>;}
export function Pagination({data,param='page'}: {data:{total:number;page:number;page_size:number};param?:string}) {
  const [params,setParams]=useSearchParams();const pages=Math.max(1,Math.ceil(data.total/data.page_size));
  const change=(page:number)=>{const next=new URLSearchParams(params);next.set(param,String(page));setParams(next);};
  return <div className="pagination"><span>{data.total ? `${(data.page-1)*data.page_size+1}–${Math.min(data.page*data.page_size,data.total)} of ${qty(data.total)}` : '0 records'}</span><div><button disabled={data.page<=1} onClick={()=>change(data.page-1)}>Previous</button><span>Page {data.page} of {pages}</span><button disabled={data.page>=pages} onClick={()=>change(data.page+1)}>Next</button></div></div>;
}
export function Filters({children}: {children: ReactNode}) {
  const [,setParams]=useSearchParams();return <div className="filters">{children}<button className="text-button" onClick={()=>setParams({})}>Clear filters</button></div>;
}
export function useFilters() {
  const [params,setParams]=useSearchParams();
  const set=(key:string,value:string)=>{const next=new URLSearchParams(params);if(value)next.set(key,value);else next.delete(key);next.delete('page');next.delete('history_page');setParams(next,{replace:true});};
  return {params,set};
}

export function JourneyMini({journey}: {journey: Journey}) {
  const stages=['FARM','FACILITY','RETAILER'];const labels=['Farms','Facilities','Retailers'];
  const has=(a:string,b:string)=>journey.routes.some(r=>r[0]===a&&r[1]===b);
  return <div className="journey-mini" aria-label={'Recorded journey: '+journey.stages.map(s=>`${s.count} ${s.kind.toLowerCase()} locations`).join(', ')}>
    <svg viewBox="0 0 300 62" aria-hidden="true"><g fill="none" stroke="currentColor" strokeWidth="1.2">{has('FARM','FACILITY')&&<path d="M62 22H126m-4-3 4 3-4 3"/>}{has('FACILITY','RETAILER')&&<path d="M173 22H237m-4-3 4 3-4 3"/>}{has('FARM','RETAILER')&&<path d="M44 34Q150 76 256 34m-5 0 5 0-2 5"/>}</g></svg>
    {stages.map((kind,i)=>{const stage=journey.stages.find(x=>x.kind===kind);return <span key={kind} className={!stage?'journey-stage absent':'journey-stage'} title={stage?.names.join(', ')}><strong>{stage?.count||'—'}</strong><small>{labels[i]}</small></span>;})}
  </div>;
}
export function BatchCard({batch}: {batch: Batch}) {
  return <article className="batch-card"><div className="card-top"><span className="eyebrow">{batch.kind==='RAW'?'Raw material':'Manufactured'}</span><span className="status-label">{batch.stock_status}</span></div><h2><RecordLink to={`/batches/${batch.id}`}>{batch.product_name}</RecordLink></h2><div className="record-code"><RecordLink to={`/batches/${batch.id}`}>{batch.code}</RecordLink><CopyId value={batch.code}/></div><div className="batch-facts"><span><strong>{qty(batch.initial_quantity)}</strong> {batch.unit}</span><span>{day(batch.produced_at)}</span></div><span className={batch.risk_status!=='No reported risk'?'risk-badge':'risk-neutral'}>{batch.risk_status}</span><JourneyMini journey={batch.journey}/><div className="card-bottom"><small>Recorded journey</small><RecordLink to={`/batches/${batch.id}`}>Open batch</RecordLink></div></article>;
}

export function ActivityList({participantId,batchId,section='transfers'}: {participantId?:number;batchId?:number;section?:'transfers'|'manufacturing'|'offers'}) {
  const [params]=useSearchParams();const p=new URLSearchParams({section,page:params.get('history_page')||'1'});if(participantId)p.set('participant_id',String(participantId));if(batchId)p.set('batch_id',String(batchId));
  const resource=useApi<Page<Activity>>('/api/ui/activity?'+p);
  return <Status resource={resource}>{data=><>{data.items.length ? <div className="table-scroll"><table><thead><tr><th>Record</th><th>Product / batch</th><th>{section==='manufacturing'?'Inputs':'Participant'}</th><th>{section==='offers'?'Offer price':'Quantity'}</th>{section==='transfers'&&<th>Total amount</th>}<th>Date (IST)</th></tr></thead><tbody>{data.items.map(r=><tr key={r.id}><td><RecordLink to={`/records/${section==='manufacturing'?'production_events':section==='offers'?'price_observations':'transfers'}/${r.id}`}>{r.code||`${section==='offers'?'Offer':'Production'} #${r.id}`}</RecordLink></td><td>{r.product_name}{(r.batch_id||r.output_batch_id)&&<small><RecordLink to={`/batches/${r.batch_id||r.output_batch_id}`}>{r.batch_code}</RecordLink></small>}</td><td>{section==='manufacturing'?<div className="input-links">{r.inputs?.map(i=><small key={i.id}><RecordLink to={`/batches/${i.id}`}>{i.code}</RecordLink> · {qty(i.quantity)} {i.unit}</small>)}</div>:section==='offers'?<RecordLink to={`/participants/${r.participant_id}`}>{r.participant_name}</RecordLink>:<><RecordLink to={`/participants/${r.source_id}`}>{r.source_name}</RecordLink><small>to <RecordLink to={`/participants/${r.destination_id}`}>{r.destination_name}</RecordLink></small></>}</td><td>{section==='offers'?`${money(r.unit_price!)} / ${r.unit}`:`${qty(r.quantity!)} ${r.unit}`}</td>{section==='transfers'&&<td className="numeric">{money(r.total_amount!)}</td>}<td>{timestamp(r.transferred_at||r.observed_at||r.produced_at||null)}</td></tr>)}</tbody></table></div>:<Empty>No {section==='offers'?'retail offer observations':section} recorded.</Empty>}{section==='offers'&&<p className="note">Retail offers are listing observations, not completed consumer sales.</p>}<Pagination data={data} param="history_page"/></>}</Status>;
}

type SearchRow={group:string;label:string;description:string;href:string};
export function GlobalSearch() {
  const ref=useRef<HTMLDialogElement>(null);const input=useRef<HTMLInputElement>(null);const [q,setQ]=useState('');const [term,setTerm]=useState('');const navigate=useNavigate();
  const resource=useApi<SearchRow[]>(term.length>=2?'/api/ui/search?q='+encodeURIComponent(term):null);
  const open=()=>{ref.current?.showModal();setTimeout(()=>input.current?.focus(),0);};
  useEffect(()=>{const handler=(e:KeyboardEvent)=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();open();}};window.addEventListener('keydown',handler);return()=>window.removeEventListener('keydown',handler);},[]);
  useEffect(()=>{const id=setTimeout(()=>setTerm(q.trim()),250);return()=>clearTimeout(id);},[q]);
  const choose=(href:string)=>{ref.current?.close();setQ('');navigate(href);};
  return <><button className="global-search" onClick={open}><Icon name="search"/><span>Search batches, products, participants…</span><kbd>Ctrl K</kbd></button><dialog ref={ref} className="search-dialog" aria-label="Search TraceFood" onClick={e=>{if(e.target===ref.current)ref.current?.close();}}><div className="dialog-heading"><h2>Search TraceFood</h2><button type="button" onClick={()=>ref.current?.close()}>Close</button></div><label className="search-input"><span className="sr-only">Global search</span><Icon name="search"/><input ref={input} value={q} onChange={e=>setQ(e.target.value)} placeholder="Name, ID or location" onKeyDown={e=>{if(e.key==='ArrowDown'){e.preventDefault();ref.current?.querySelector<HTMLButtonElement>('.search-result')?.focus();}}}/></label><p className="note">Products, participants, locations, batch, transfer and report IDs</p>{term.length<2?<Empty>Enter at least two characters.</Empty>:<Status resource={resource}>{data=>data.length?<div className="search-results">{[...new Set(data.map(x=>x.group))].map(group=><section key={group}><h3>{group}</h3>{data.filter(x=>x.group===group).map(x=><button className="search-result" key={x.href} onClick={()=>choose(x.href)} onKeyDown={e=>{const buttons=Array.from(ref.current!.querySelectorAll<HTMLButtonElement>('.search-result'));const index=buttons.indexOf(e.currentTarget);if(e.key==='ArrowDown'){e.preventDefault();buttons[index+1]?.focus();}if(e.key==='ArrowUp'){e.preventDefault();if(index===0)input.current?.focus();else buttons[index-1]?.focus();}}}><strong>{x.label}</strong><small>{x.description}</small></button>)}</section>)}</div>:<Empty>No matching database records.</Empty>}</Status>}</dialog></>;
}
