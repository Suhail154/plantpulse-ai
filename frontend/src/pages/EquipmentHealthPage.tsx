import { useEffect, useState } from "react";
import { Activity, AlertTriangle, CalendarClock, CheckCircle2, Clock3, RefreshCw, Wrench, Zap } from "lucide-react";
import { api } from "../lib/api";

type HealthItem = {
  equipment_id:string; equipment_code:string; name:string; equipment_type:string; location?:string|null;
  condition_status:"attention"|"monitoring"|"no_telemetry"|"normal"; reason_codes:string[];
  sensor_count:number; sensors_with_readings:number; latest_reading_at:string|null; latest_reading_source:string|null;
  latest_sensors:{sensor_code:string;measurement_type:string;value:number;unit:string;recorded_at:string;source:string}[];
  open_anomalies:{total:number;critical:number;high:number;medium:number;low:number};
  open_downtime_events:number; work_orders:{open:number;overdue:number;high_priority:number};
  preventive_maintenance:{active:number;calendar_due:number;next_due_at:string|null};
};
type HealthResponse={generated_at:string;items:HealthItem[];summary:{total:number;attention:number;monitoring:number;no_telemetry:number;normal:number;open_anomalies:number;open_downtime:number;open_work_orders:number;overdue_work_orders:number;preventive_due:number};interpretation:string};
const dateTime=(value:string|null)=>value?new Date(value).toLocaleString([],{dateStyle:"medium",timeStyle:"short"}):"—";
const label=(value:string)=>value.replaceAll("_"," ").replace(/\b\w/g,c=>c.toUpperCase());
const statusClass=(value:string)=>value==="attention"?"bg-rose-400/10 text-rose-300":value==="monitoring"?"bg-amber-400/10 text-amber-300":value==="normal"?"bg-emerald-400/10 text-emerald-300":"bg-slate-700/70 text-slate-300";
export function EquipmentHealthPage({onOpenEquipment}:{onOpenEquipment:(id:string)=>void}) {
 const [data,setData]=useState<HealthResponse|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState("");
 async function load(){setBusy(true);setError("");try{setData(await api<HealthResponse>("/analytics/equipment-health"));}catch(e){setError(e instanceof Error?e.message:"Unable to load equipment health.");}finally{setBusy(false);}}
 useEffect(()=>{void load();},[]);
 const summary=data?.summary;
 return <section>
  <div className="flex flex-wrap justify-between items-end gap-3"><div><div className="text-[10px] tracking-[.2em] text-teal-300 mb-2">ASSET CONDITION OVERVIEW</div><h2 className="text-2xl font-extrabold">Equipment health</h2><p className="text-sm muted mt-1">A factory-wide view of sensor freshness, anomalies and maintenance workload.</p></div><button className="btn-ghost flex items-center gap-2" onClick={()=>void load()} disabled={busy}><RefreshCw size={15} className={busy?"animate-spin":""}/>{busy?"Refreshing…":"Refresh"}</button></div>
  {error&&<p className="text-sm text-rose-300 mt-4">{error}</p>}
  {summary&&<><div className="grid sm:grid-cols-2 xl:grid-cols-5 gap-3 mt-5">
   {[["Assets",summary.total,Activity],["Needs attention",summary.attention,AlertTriangle],["Monitoring",summary.monitoring,Clock3],["No telemetry",summary.no_telemetry,Zap],["Normal",summary.normal,CheckCircle2]].map(([name,value,Icon]:any)=><div className="panel p-4" key={name}><div className="flex justify-between text-sm muted"><span>{name}</span><Icon size={17}/></div><div className="text-2xl font-extrabold mt-3">{value}</div></div>)}
  </div>
  <div className="grid sm:grid-cols-2 xl:grid-cols-5 gap-3 mt-3">
   {[["Open anomalies",summary.open_anomalies],["Open downtime",summary.open_downtime],["Open work orders",summary.open_work_orders],["Overdue work orders",summary.overdue_work_orders],["Calendar PM due",summary.preventive_due]].map(([name,value]:any)=><div className="panel p-3" key={name}><div className="text-xs muted">{name}</div><div className="text-xl font-bold mt-1">{value}</div></div>)}
  </div>
  <div className="flex flex-wrap justify-between items-center gap-2 mt-6"><div><h3 className="font-bold">Asset condition register</h3><p className="text-xs muted mt-1">Sorted by operational attention, then asset code.</p></div><span className="text-xs muted">Updated {dateTime(data.generated_at)}</span></div>
  <div className="grid xl:grid-cols-2 gap-4 mt-3">{[...data.items].sort((a,b)=>["attention","monitoring","no_telemetry","normal"].indexOf(a.condition_status)-["attention","monitoring","no_telemetry","normal"].indexOf(b.condition_status)||a.equipment_code.localeCompare(b.equipment_code)).map(item=><article className="panel p-5" key={item.equipment_id}>
   <div className="flex flex-wrap justify-between gap-3"><div className="min-w-0"><div className="text-[10px] tracking-wider text-teal-300">{item.equipment_code} · {label(item.equipment_type)}</div><h4 className="font-bold text-lg mt-1">{item.name}</h4><p className="text-xs muted mt-1">{item.location||"Location not specified"}</p></div><span className={`pill h-fit ${statusClass(item.condition_status)}`}>{label(item.condition_status)}</span></div>
   {item.reason_codes.length>0&&<div className="flex flex-wrap gap-2 mt-4">{item.reason_codes.map(reason=><span className="pill bg-slate-700/60 text-slate-300" key={reason}>{label(reason)}</span>)}</div>}
   <div className="grid grid-cols-3 gap-2 mt-4"><div className="rounded-lg bg-slate-800/50 p-3"><div className="text-[10px] muted">Anomalies</div><div className="font-bold mt-1">{item.open_anomalies.total}</div><div className="text-[10px] text-rose-300">{item.open_anomalies.critical} critical · {item.open_anomalies.high} high</div></div><div className="rounded-lg bg-slate-800/50 p-3"><div className="text-[10px] muted">Work orders</div><div className="font-bold mt-1">{item.work_orders.open}</div><div className="text-[10px] text-amber-300">{item.work_orders.overdue} overdue</div></div><div className="rounded-lg bg-slate-800/50 p-3"><div className="text-[10px] muted">Downtime</div><div className="font-bold mt-1">{item.open_downtime_events}</div><div className="text-[10px] muted">Currently open</div></div></div>
   <div className="mt-4"><div className="flex items-center justify-between gap-2"><b className="text-xs">Latest sensor values</b><span className="text-[10px] muted">{item.sensors_with_readings}/{item.sensor_count} sensors reporting</span></div>
    {item.latest_sensors.length?<div className="grid sm:grid-cols-2 gap-2 mt-2">{item.latest_sensors.slice(0,4).map(sensor=><div className="flex justify-between gap-2 border border-slate-700/70 rounded-lg p-2" key={sensor.sensor_code}><div className="min-w-0"><div className="text-xs font-semibold truncate">{sensor.sensor_code}</div><div className="text-[10px] muted">{label(sensor.measurement_type)} · {dateTime(sensor.recorded_at)}</div></div><div className="text-sm font-bold whitespace-nowrap">{Number(sensor.value).toLocaleString()} <span className="text-[10px] muted">{sensor.unit}</span></div></div>)}</div>:<p className="text-xs muted mt-2">No sensor readings recorded yet.</p>}
   </div>
   <div className="flex flex-wrap justify-between items-center gap-3 mt-4 pt-3 border-t border-slate-700/70"><div className="text-[10px] muted"><span className="inline-flex items-center gap-1"><CalendarClock size={12}/>Next calendar PM: {item.preventive_maintenance.next_due_at?dateTime(item.preventive_maintenance.next_due_at):"Not scheduled"}</span><div className="mt-1">Latest telemetry: {dateTime(item.latest_reading_at)}</div></div><button className="text-xs text-teal-300 font-semibold" onClick={()=>onOpenEquipment(item.equipment_id)}>Open asset details →</button></div>
  </article>)}</div>
  {data.items.length===0&&<div className="panel p-8 mt-4 text-center"><Wrench className="mx-auto text-slate-500 mb-2"/><p className="font-semibold">No equipment registered</p><p className="text-xs muted mt-1">Register a motor or pump to start tracking its condition.</p></div>}
  <p className="text-xs muted mt-4">{data.interpretation}</p>
  </>}
  {!data&&!busy&&!error&&<div className="panel p-8 mt-5 text-center text-sm muted">Loading equipment condition summary…</div>}
 </section>;
}
