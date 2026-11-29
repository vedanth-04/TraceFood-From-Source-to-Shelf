import { Link } from 'react-router-dom';
import { money,qty,useApi } from './api';
import { Empty,Status } from './components';
export type Stats={average_price:string;minimum:string;maximum:string;median:string;observations:number;transfer_volume:string|null;transfer_amount:string|null;change_percent:string|null;stage?:string;city?:string;basis:string};
type ProductPrice={product_id:number;product_name:string;unit:string;trade:Stats|null;offer:Stats|null};
export type Summary={items:ProductPrice[];from_date:string;to_date:string};
export const change=(value:string|null|undefined)=>value===null||value===undefined?'No prior data':`${Number(value)>0?'+':''}${Number(value).toFixed(1)}%`;

export function MarketSnapshot(){
  const r=useApi<Summary>('/api/market/snapshot');
  return <section className="surface market-snapshot"><div className="section-heading"><h2>Recent Market Prices</h2><Link to="/market">Open Market</Link></div><Status resource={r}>{d=><>{d.items.length?<div className="table-scroll"><table><thead><tr><th>Product</th><th>Trade average</th><th>Transfer volume</th><th>Change</th></tr></thead><tbody>{d.items.map(p=><tr key={p.product_id}><td><Link to={'/market?product_id='+p.product_id}>{p.product_name}</Link></td><td>{money(p.trade!.average_price)} / {p.unit}</td><td>{qty(p.trade!.transfer_volume!)} {p.unit}</td><td>{change(p.trade!.change_percent)}</td></tr>)}</tbody></table></div>:<Empty>No comparable trade observations.</Empty>}<p className="note">Quantity-weighted transaction prices · {d.from_date} to {d.to_date} · compared with the preceding equal-length period.</p></>}</Status></section>;
}
