import { useEffect, useState } from "react";
import { Activity, AlertTriangle, Boxes, CheckCircle2, Plus, ShieldCheck, Wrench } from "lucide-react";
import { api, getToken } from "../lib/api";

const fmt = (v?: string | null) => v ? new Date(v).toLocaleString() : "—";
const pretty = (v: string) => v.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
function Heading({title,description,action}:{title:string;description:string;action?:React.ReactNode}) {
 return <div className="flex flex-wrap justify-between items-end gap-3"><div><div className="text-[10px] tracking-[.2em] text-teal-300 mb-2">FACTORY OPERATIONS</div><h2 className="text-2xl font-extrabold">{title}</h2><p className="text-sm muted mt-1">{description}</p></div>{action}</div>;
}
function Empty({text}:{text:string}) { return <p className="text-sm muted py-6 text-center">{text}</p>; }
function Status({value}:{value:string}) { return <span className="pill bg-slate-700/60 text-slate-300">{pretty(value)}</span>; }

export function FactoryTeamPage() {
 const [users,setUsers]=useState<any[]>([]),[show,setShow]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const [form,setForm]=useState({full_name:"",email:"",password:"",role:"technician"});
 async function load(){try{setUsers(await api<any[]>("/auth/users"));}catch(e){setError(e instanceof Error?e.message:"Unable to load team.");}}
 useEffect(()=>{void load();},[]);
 async function create(e:React.FormEvent){e.preventDefault();setBusy(true);setError("");try{await api("/auth/users",{method:"POST",body:JSON.stringify(form)});setForm({full_name:"",email:"",password:"",role:"technician"});setShow(false);await load();}catch(e){setError(e instanceof Error?e.message:"Unable to create user.");}finally{setBusy(false);}}
 return <section><Heading title="Factory team" description="Manage engineers and technicians in this factory." action={<button className="btn-primary" onClick={()=>setShow(!show)}><Plus size={15} className="inline mr-1"/>Add member</button>}/>{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}
 {show&&<form onSubmit={create} className="panel p-5 mt-5 grid md:grid-cols-2 gap-3">
 <label className="text-xs muted">Full name<input className="field mt-2" required minLength={2} value={form.full_name} onChange={e=>setForm({...form,full_name:e.target.value})}/></label>
 <label className="text-xs muted">Email<input className="field mt-2" type="email" required value={form.email} onChange={e=>setForm({...form,email:e.target.value})}/></label>
 <label className="text-xs muted">Temporary password<input className="field mt-2" type="password" required minLength={12} maxLength={128} value={form.password} onChange={e=>setForm({...form,password:e.target.value})}/><span className="block mt-1">At least 12 characters. Share securely.</span></label>
 <label className="text-xs muted">Role<select className="field mt-2" value={form.role} onChange={e=>setForm({...form,role:e.target.value})}><option value="technician">Technician</option><option value="maintenance_engineer">Maintenance engineer</option></select></label>
 <div className="md:col-span-2 flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={()=>setShow(false)}>Cancel</button><button className="btn-primary" disabled={busy}>{busy?"Creating…":"Create member"}</button></div></form>}
 <div className="panel p-4 mt-5 overflow-x-auto"><table className="w-full min-w-[600px] text-sm text-left"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Name</th><th>Email</th><th>Role</th><th>Status</th></tr></thead><tbody>{users.map(u=><tr className="table-row" key={u.user_id}><td className="py-4 font-semibold">{u.full_name}</td><td>{u.email}</td><td><Status value={u.role}/></td><td><Status value={u.is_active?"active":"inactive"}/></td></tr>)}</tbody></table>{users.length===0&&<Empty text="No team members found."/ >}</div></section>;
}

export function GatewaysPage() {
 const [items,setItems]=useState<any[]>([]),[error,setError]=useState("");
 async function load(){try{setItems(await api<any[]>("/gateways/status"));}catch(e){setError(e instanceof Error?e.message:"Unable to load gateway status.");}}
 useEffect(()=>{void load();},[]);
 return <section><Heading title="Gateways" description="Last-known status reported by industrial ingestion workers." action={<button className="btn-ghost" onClick={load}>Refresh</button>}/>{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}
 <div className="grid md:grid-cols-3 gap-4 mt-5">{[["Gateway records",items.length],["Connected",items.filter(x=>x.status==="connected").length],["Not connected",items.filter(x=>x.status!=="connected").length]].map(([label,value])=><div className="panel p-4" key={String(label)}><div className="text-sm muted">{label}</div><div className="text-2xl font-bold mt-2">{value}</div></div>)}</div>
 <div className="panel p-4 mt-5 overflow-x-auto"><table className="w-full min-w-[760px] text-sm text-left"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Gateway</th><th>Protocol</th><th>Status</th><th>Last connected</th><th>Last reading</th><th>Last error</th></tr></thead><tbody>{items.map(g=><tr className="table-row" key={g.gateway_id}><td className="py-4 font-semibold">{g.gateway_id}</td><td>{g.protocol}</td><td><Status value={g.status}/></td><td>{fmt(g.last_connected_at)}</td><td>{fmt(g.last_read_at)}</td><td className="max-w-[220px] truncate text-rose-300" title={g.last_error||""}>{g.last_error||"—"}</td></tr>)}</tbody></table>{items.length===0&&<Empty text="No gateway status records yet. MQTT status is currently available in worker logs; OPC UA status appears after the gateway reports to the API."/ >}</div>
 <div className="panel p-5 mt-5"><h3 className="font-bold">Read-only OT connectivity</h3><p className="text-sm muted mt-2">PlantPulse does not issue PLC writes or machine-control commands. Production deployment requires certificate management, network segmentation, unique credentials and OT approval.</p></div></section>;
}

export function AuditPage() {
 const [rows,setRows]=useState<any[]>([]),[action,setAction]=useState(""),[resource,setResource]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState("");
 async function load(){setBusy(true);setError("");try{const q=new URLSearchParams({limit:"200"});if(action)q.set("action",action);if(resource)q.set("resource_type",resource);setRows(await api<any[]>("/audit-logs?"+q));}catch(e){setError(e instanceof Error?e.message:"Unable to load audit events.");}finally{setBusy(false);}}
 useEffect(()=>{void load();},[]);
 async function exportCsv(){try{const base=(import.meta.env.VITE_API_URL||"http://localhost:8000/api/v1").replace(/\/$/,"");const q=new URLSearchParams({limit:"10000"});if(action)q.set("action",action);if(resource)q.set("resource_type",resource);const response=await fetch(base+"/audit-logs/export?"+q,{headers:{Authorization:"Bearer "+getToken()}});if(!response.ok)throw new Error("Export failed ("+response.status+").");const blob=await response.blob();const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;a.download="plantpulse-audit.csv";a.click();URL.revokeObjectURL(url);}catch(e){setError(e instanceof Error?e.message:"Unable to export audit events.");}}
 return <section><Heading title="Audit trail" description="Review factory-scoped administrative and operational events." action={<button className="btn-ghost" onClick={exportCsv}>Export CSV</button>}/>{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}
 <div className="panel p-4 mt-5 flex flex-wrap gap-3"><input className="field max-w-xs" placeholder="Action filter" value={action} onChange={e=>setAction(e.target.value)}/><input className="field max-w-xs" placeholder="Resource type" value={resource} onChange={e=>setResource(e.target.value)}/><button className="btn-primary" disabled={busy} onClick={load}>{busy?"Loading…":"Apply filters"}</button></div>
 <div className="panel p-4 mt-4 overflow-x-auto"><table className="w-full min-w-[780px] text-sm text-left"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Time</th><th>Action</th><th>Resource</th><th>Resource ID</th><th>Actor</th><th>Details</th></tr></thead><tbody>{rows.map(r=><tr className="table-row" key={r.id}><td className="py-4 text-xs muted">{fmt(r.created_at)}</td><td className="font-semibold">{r.action}</td><td>{r.resource_type}</td><td className="text-xs muted">{r.resource_id||"—"}</td><td className="text-xs muted">{r.actor_user_id||"System"}</td><td className="text-xs muted max-w-[220px] truncate" title={JSON.stringify(r.details)}>{JSON.stringify(r.details||{})}</td></tr>)}</tbody></table>{rows.length===0&&<Empty text="No matching audit events."/ >}</div></section>;
}

export function SLAPoliciesPage() {
 const [items,setItems]=useState<any[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(""),[message,setMessage]=useState("");
 async function load(){try{setItems(await api<any[]>("/work-orders/sla-policies"));}catch(e){setError(e instanceof Error?e.message:"Unable to load SLA policies.");}}
 useEffect(()=>{void load();},[]);
 async function save(item:any){setBusy(true);setError("");setMessage("");try{await api("/work-orders/sla-policies/"+item.priority,{method:"PUT",body:JSON.stringify({response_minutes:Number(item.response_minutes),resolution_minutes:Number(item.resolution_minutes),escalation_minutes:Number(item.escalation_minutes)})});setMessage("Saved "+item.priority+" policy.");await load();}catch(e){setError(e instanceof Error?e.message:"Unable to save policy.");}finally{setBusy(false);}}
 return <section><Heading title="SLA policies" description="Configure response, resolution and escalation targets for new work orders."/><p className="text-xs muted mt-3">These are operational targets, not guaranteed commitments. Existing work orders retain their original deadline snapshots.</p>{message&&<p className="text-sm text-teal-300 mt-3">{message}</p>}{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}<div className="grid xl:grid-cols-2 gap-4 mt-5">{items.map(item=><SLACard key={item.priority} item={item} busy={busy} save={save}/>)}</div></section>;
}
function SLACard({item,busy,save}:{item:any;busy:boolean;save:(item:any)=>void}){
 const [draft,setDraft]=useState(item);useEffect(()=>setDraft(item),[item]);
 return <div className="panel p-5"><div className="flex justify-between items-center mb-4"><h3 className="font-bold">{pretty(item.priority)} priority</h3><Status value={item.is_custom?"custom":"default"}/></div><div className="grid sm:grid-cols-3 gap-3">{[["response_minutes","Response"],["resolution_minutes","Resolution"],["escalation_minutes","Escalation"]].map(([key,label])=><label key={key} className="text-xs muted">{label} · minutes<input className="field mt-2" type="number" min="1" max="43200" value={draft[key]} onChange={e=>setDraft({...draft,[key]:e.target.value})}/></label>)}</div><button className="btn-primary mt-4 w-full" disabled={busy} onClick={()=>save(draft)}>Save policy</button></div>;
}
