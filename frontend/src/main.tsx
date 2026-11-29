import { StrictMode, Suspense, lazy, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Link, NavLink, Route, Routes, useLocation } from 'react-router-dom';
import { CatalogContext, DataProvider, useApi, type Options } from './api';
import { GlobalSearch, Icon } from './components';
import { BatchDetail, BatchExplorer, Directory, Overview, ParticipantDetail, RecordDetail } from './pages';
import { Registration } from './registration';
import { Notifications } from './defects';
const Market=lazy(()=>import('./market').then(m=>({default:m.Market})));
const Assistant=lazy(()=>import('./assistant').then(m=>({default:m.Assistant})));
import './styles.css';
import './assistant.css';
import './market.css';
import './traceability.css';

function App() {
  const options=useApi<Options>('/api/ui/options');const location=useLocation();
  const links=[['/','Overview','overview'],['/farms','Farms','farm'],['/facilities','Factories & Warehouses','facility'],['/retailers','Retailers','retailer'],['/batches','Batch Explorer','batch'],['/registration','Registration','registration'],['/market','Market','market'],['/assistant','AI Assistant','assistant']];
  const current=links.find(([path])=>path==='/'?location.pathname==='/':location.pathname.startsWith(path))?.[1]||(location.pathname.startsWith('/participants')?'Participant record':'Record details');
  useEffect(()=>{document.title=current+' · TraceFood';window.scrollTo({top:0});},[location.pathname,current]);
  return <CatalogContext.Provider value={options}><div className="app"><a className="skip-link" href="#main">Skip to content</a><aside className="sidebar"><Link className="brand" to="/" aria-label="TraceFood overview"><svg viewBox="0 0 34 48" aria-hidden="true"><path d="M5 44 28 5M12 32Q1 27 9 20M17 24Q6 19 14 12M22 16Q14 9 23 3M11 34Q23 39 24 27M16 26Q29 30 28 19M21 17Q33 19 31 8" fill="none" stroke="currentColor" strokeWidth="2"/></svg><span><strong>TraceFood</strong><small>FROM SOURCE TO SHELF</small></span></Link><nav aria-label="Main navigation">{links.map(([to,label,icon])=><NavLink title={label} key={to} end={to==='/'} to={to}><Icon name={icon}/><span>{label}</span></NavLink>)}</nav><div className="sidebar-footer"><span>Local food traceability</span><small>INR · India Standard Time</small></div></aside><div className="workspace"><header className="topbar"><div className="topbar-location"><div className="breadcrumbs"><Link to="/">TraceFood</Link><span>/</span><span>{current}</span></div></div><GlobalSearch/><Notifications/><span className="disclosure">Demonstration dataset</span></header><main id="main"><Routes><Route path="/" element={<Overview/>}/><Route path="/farms" element={<Directory kind="FARM" title="Farms"/>}/><Route path="/facilities" element={<Directory kind="FACILITY" title="Factories & Warehouses"/>}/><Route path="/retailers" element={<Directory kind="RETAILER" title="Retailers"/>}/><Route path="/participants/:id" element={<ParticipantDetail/>}/><Route path="/batches" element={<BatchExplorer/>}/><Route path="/batches/:id" element={<BatchDetail/>}/><Route path="/registration" element={<Registration/>}/><Route path="/market" element={<Suspense fallback={<p role="status">Loading Market…</p>}><Market/></Suspense>}/><Route path="/assistant" element={<Suspense fallback={<p role="status">Loading assistant…</p>}><Assistant/></Suspense>}/><Route path="/records/:entity/:id" element={<RecordDetail/>}/><Route path="*" element={<div className="state"><h1>Page not found</h1><Link to="/">Return to Overview</Link></div>}/></Routes></main></div></div></CatalogContext.Provider>;
}

createRoot(document.getElementById('root')!).render(<StrictMode><DataProvider><BrowserRouter><App/></BrowserRouter></DataProvider></StrictMode>);
