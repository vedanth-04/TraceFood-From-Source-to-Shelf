import { createContext, useContext, useEffect, useReducer, useRef, useState, type ReactNode } from 'react';

export type Participant = { id: number; code: string; kind: 'FARM'|'FACILITY'|'RETAILER'; facility_type: 'FACTORY'|'WAREHOUSE'|'BOTH'|null; name: string; city: string; state: string; postal_code: string; contact: string; product_names?: string[]; batch_count?: number };
export type Product = { id: number; name: string; kind: 'RAW'|'FINISHED'; category: string; canonical_unit: string; net_weight_kg_per_unit: string|null };
export type Ingredient = { product_id: number; product_name: string; unit: string; reference_quantity: string; quantity?: string };
export type Recipe = { id: number; code: string; product_name: string; output_product_id: number; unit: string; reference_output_quantity: string; shelf_life_hours: number; ingredients: Ingredient[] };
export type Options = { participants: Participant[]; products: Product[]; recipes: Recipe[]; cities: string[] };
export type Journey = { stages: {kind: string; count: number; names: string[]}[]; routes: string[][] };
export type Batch = { id: number; code: string; product_id: number; product_name: string; kind: 'RAW'|'FINISHED'; unit: string; created_by_participant_id: number; creator_name: string; initial_quantity: string; produced_at: string; expires_at: string|null; stock_quantity: string; eligible_quantity: string; stock_status: string; risk_status: string; journey: Journey };
export type Stock = { batch_id: number; participant_id: number; code: string; product_id: number; product_name: string; kind: string; unit: string; quantity: string; eligible_quantity: string; produced_at: string; expires_at: string|null };
export type Page<T> = { items: T[]; total: number; page: number; page_size: number };
export type Activity = { id: number; code?: string; batch_id?: number; output_batch_id?: number; batch_code: string; product_name: string; unit: string; quantity?: string; unit_price?: string; total_amount?: string; source_id?: number; source_name?: string; destination_id?: number; destination_name?: string; facility_id?: number; facility_name?: string; participant_id?: number; participant_name?: string; transferred_at?: string; produced_at?: string; observed_at?: string; price_basis?: string; recipe_code?: string; inputs?: {id: number; code: string; quantity: string; unit: string; product_name: string}[] };
export type Resource<T> = {data: T|undefined; error: string; loading: boolean; retry: () => void};

const RefreshContext = createContext({version: 0, refresh: () => {}});
export function DataProvider({children}: {children: ReactNode}) {
  const [version, refresh] = useReducer(x => x + 1, 0);
  return <RefreshContext.Provider value={{version,refresh}}>{children}</RefreshContext.Provider>;
}
export const useRefresh = () => useContext(RefreshContext).refresh;
export const CatalogContext = createContext<Resource<Options>>({data: undefined, error: '', loading: true, retry: () => {}});
export const useCatalog = () => useContext(CatalogContext);

export async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({detail: 'The server returned an unreadable response.'}));
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(Array.isArray(detail) ? detail.map((x: {loc: string[]; msg: string}) => `${x.loc.slice(1).join(' · ')}: ${x.msg}`).join('\n') : typeof detail === 'string' ? detail : 'Unable to load records. Please retry.');
  }
  return body;
}

export function useApi<T>(url: string|null): Resource<T> {
  const {version} = useContext(RefreshContext);
  const [attempt, retry] = useReducer(x => x + 1, 0);
  const [state, setState] = useState<{data: T|undefined; error: string; loading: boolean}>({data: undefined,error: '',loading: !!url});
  const previousUrl=useRef(url);
  useEffect(() => {
    const controller = new AbortController();
    const same=previousUrl.current===url;previousUrl.current=url;
    setState(old=>({data:same?old.data:undefined,error:'',loading:!!url}));
    if (url) request<T>(url, {signal: controller.signal}).then(data => {if (!controller.signal.aborted) setState({data,error: '',loading: false});}).catch(error => {if (!controller.signal.aborted) setState({data: undefined,error: error.message,loading: false});});
    return () => controller.abort();
  }, [url,version,attempt]);
  return {...state, retry};
}

export function query(path: string, values: Record<string, string|number|boolean|null|undefined>) {
  const params = new URLSearchParams();
  for (const [key,value] of Object.entries(values)) if (value !== null && value !== undefined && value !== '') params.set(key,String(value));
  return path + '?' + params;
}
export const qty = (value: string|number) => new Intl.NumberFormat('en-IN',{maximumFractionDigits: 6}).format(Number(value));
export const money = (value: string|number) => new Intl.NumberFormat('en-IN',{style: 'currency',currency: 'INR',maximumFractionDigits: 2}).format(Number(value));
export const day = (value: string|null) => value ? new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',year:'numeric'}).format(new Date(value)) : 'Not recorded';
export const timestamp = (value: string|null) => value ? new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'}).format(new Date(value)) + ' IST' : 'Not recorded';
export function localTime(offset = 0) {return new Date(Date.now()+offset).toLocaleString('sv-SE',{timeZone:'Asia/Kolkata'}).replace(' ','T');}
export function localDate(offset = 0) {return localTime(offset).slice(0,10);}
export const utcTime = (value: string) => new Date(value+'+05:30').toISOString();
export const expiryTime = (value: string) => value ? new Date(new Date(value+'T00:00:00+05:30').getTime()+86400000).toISOString() : null;
