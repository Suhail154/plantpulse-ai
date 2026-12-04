import { useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, Download, RefreshCw } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";

type Overview = {
  downtime_hours: number; downtime_events: number; open_downtime_events: number;
  mttr_hours: number | null; mtbf_hours: number | null; mtbf_status: string;
  work_orders_created: number; work_orders_completed: number;
  work_order_completion_rate: number | null; anomaly_events: number; note: string;
};
type EquipmentRow = { equipment_id: string; equipment_code: string; name: string; downtime_hours: number; downtime_events: number; open_downtime_events: number; mttr_hours: number | null; mtbf_hours: number | null };
type FailureRow = { equipment_code: string; equipment_name: string; sensor_code: string; severity: string; anomaly_count: number };
const localDate = (d: Date) => {
  const year=d.getFullYear(), month=String(d.getMonth()+1).padStart(2,"0"), day=String(d.getDate()).padStart(2,"0");
  return year+"-"+month+"-"+day;
};
const number = (v:number|null|undefined, digits=1) => v == null ? "—" : v.toFixed(digits);
const csvCell = (value:unknown) => {
  let text=String(value ?? "");
  if (/^[=+@\\-]/.test(text)) text="'"+text;
  return '"'+text.replaceAll('"','""')+'"';
};

export function AnalyticsPage() {
  const today=new Date();
  const monthAgo=new Date(today); monthAgo.setDate(monthAgo.getDate()-29);
  const [start,setStart]=useState(localDate(monthAgo));
  const [end,setEnd]=useState(localDate(today));
  const [overview,setOverview]=useState<Overview|null>(null);
  const [equipment,setEquipment]=useState<EquipmentRow[]>([]);
  const [failures,setFailures]=useState<FailureRow[]>([]);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [loaded,setLoaded]=useState(false);
  const params=useMemo(()=>{
    const from=new Date(start+"T00:00:00");
    const until=new Date(end+"T00:00:00"); until.setDate(until.getDate()+1);
    return new URLSearchParams({start:from.toISOString(),end:until.toISOString()}).toString();
  },[start,end]);
  async function load() {
    if (!start || !end || start>end) { setError("Choose a valid date range."); return; }
    setBusy(true); setError("");
    try {
      const [o,e,f]=await Promise.all([
        api<Overview>("/analytics/overview?"+params),
        api<{equipment:EquipmentRow[]}>("/analytics/equipment?"+params),
        api<{items:FailureRow[]}>("/analytics/failures?"+params)
      ]);
      setOverview(o); setEquipment(e.equipment); setFailures(f.items); setLoaded(true);
    } catch (err) { setError(err instanceof Error?err.message:"Unable to load analytics."); }
    finally { setBusy(false); }
  }
  useEffect(()=>{ void load(); },[]);
  const severity=useMemo(()=>["critical","high","medium","low"].map(level=>({
    severity:level[0].toUpperCase()+level.slice(1),
    count:failures.filter(row=>row.severity===level).reduce((sum,row)=>sum+row.anomaly_count,0)
  })),[failures]);
  function exportCsv() {
    if (!overview) return;
    const rows:unknown[][]=[
      ["PlantPulse AI operational report"],["Period",start,end],
      ["Metric","Value"],["Downtime hours",overview.downtime_hours],["Downtime events",overview.downtime_events],
      ["Open downtime events",overview.open_downtime_events],["MTTR hours",overview.mttr_hours??"Insufficient data"],
      ["MTBF hours",overview.mtbf_hours??"Insufficient data"],["Work orders created",overview.work_orders_created],
      ["Work orders completed",overview.work_orders_completed],["Completion rate",overview.work_order_completion_rate??"Insufficient data"],
      ["Anomaly detections (not confirmed failures)",overview.anomaly_events],[],
      ["Equipment","Code","Downtime hours","Downtime events","Open events","MTTR hours","MTBF hours"],
      ...equipment.map(x=>[x.name,x.equipment_code,x.downtime_hours,x.downtime_events,x.open_downtime_events,x.mttr_hours??"",x.mtbf_hours??""]),[],
      ["Anomaly detections by equipment","Equipment code","Sensor","Severity","Count"],
      ...failures.map(x=>[x.equipment_name,x.equipment_code,x.sensor_code,x.severity,x.anomaly_count])
    ];
    const csv=rows.map(row=>row.map(csvCell).join(",")).join("\r\n");
    const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
    const link=document.createElement("a"); link.href=url; link.download="plantpulse-analytics-"+start+"-to-"+end+".csv";
    document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
  }
  const stats=[
    {label:"Downtime",value:number(overview?.downtime_hours)+" h",sub:(overview?.downtime_events??0)+" events recorded"},
    {label:"Open downtime",value:String(overview?.open_downtime_events??0),sub:"Events not yet restored"},
    {label:"Mean time to repair",value:overview?.mttr_hours==null?"—":number(overview.mttr_hours)+" h",sub:"Closed events started in range"},
    {label:"Mean time between failures",value:overview?.mtbf_hours==null?"—":number(overview.mtbf_hours)+" h",sub:"Recorded restoration intervals only"}
  ];
  return <section>
    <div className="flex flex-wrap justify-between items-end gap-3">
      <div><div className="text-[10px] tracking-[.2em] text-teal-300 mb-2">RELIABILITY & PERFORMANCE</div><h2 className="text-2xl font-extrabold">Analytics & reports</h2><p className="text-sm muted mt-1">Factory-scoped operational metrics from recorded maintenance data.</p></div>
      <div className="flex flex-wrap gap-2"><button className="btn-ghost flex items-center gap-2" onClick={exportCsv} disabled={!overview}><Download size={15}/>Export CSV</button><button className="btn-primary flex items-center gap-2" onClick={()=>void load()} disabled={busy}><RefreshCw size={15} className={busy?"animate-spin":""}/>{busy?"Loading…":"Apply filters"}</button></div>
    </div>
    <div className="panel p-4 mt-5 flex flex-wrap items-end gap-3">
      <label className="text-xs muted">From<input className="field mt-2" type="date" value={start} max={end||undefined} onChange={e=>setStart(e.target.value)}/></label>
      <label className="text-xs muted">To<input className="field mt-2" type="date" value={end} min={start||undefined} onChange={e=>setEnd(e.target.value)}/></label>
      <p className="text-xs muted">Maximum reporting window: 366 days. Dates use your browser's local timezone.</p>
    </div>
    {error&&<p className="text-sm text-rose-300 mt-4">{error}</p>}
    {overview&&<>
      <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-4 mt-5">{stats.map(s=><div className="panel p-4" key={s.label}><div className="text-sm muted">{s.label}</div><div className="text-2xl font-extrabold mt-3">{s.value}</div><div className="text-xs muted mt-2">{s.sub}</div></div>)}</div>
      <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-4 mt-4">
        <div className="panel p-4"><div className="text-sm muted">Work orders created</div><div className="text-2xl font-bold mt-2">{overview.work_orders_created}</div></div>
        <div className="panel p-4"><div className="text-sm muted">Work orders completed</div><div className="text-2xl font-bold mt-2">{overview.work_orders_completed}</div></div>
        <div className="panel p-4"><div className="text-sm muted">Completion rate</div><div className="text-2xl font-bold mt-2">{overview.work_order_completion_rate==null?"—":(overview.work_order_completion_rate*100).toFixed(1)+"%"}</div><div className="text-xs muted mt-1">Completed ÷ completed and cancelled in range</div></div>
        <div className="panel p-4"><div className="text-sm muted">Anomaly detections</div><div className="text-2xl font-bold mt-2">{overview.anomaly_events}</div><div className="text-xs muted mt-1">Statistical outliers, not confirmed failures</div></div>
      </div>
      <div className="grid xl:grid-cols-2 gap-4 mt-5">
        <div className="panel p-5"><h3 className="font-bold">Downtime by equipment</h3><p className="text-xs muted mt-1">Hours overlapping the selected period; open events accrue through the end date.</p><div className="h-72 mt-4">{equipment.length?<ResponsiveContainer width="100%" height="100%"><BarChart data={equipment} margin={{top:8,right:12,bottom:35,left:0}}><CartesianGrid stroke="#243447" strokeDasharray="3 3" vertical={false}/><XAxis dataKey="equipment_code" stroke="#64748b" angle={-25} textAnchor="end" interval={0} height={55}/><YAxis stroke="#64748b"/><Tooltip contentStyle={{background:"#0b1523",border:"1px solid #294057",borderRadius:10}}/><Bar dataKey="downtime_hours" name="Downtime hours" fill="#2dd4bf" radius={[5,5,0,0]}/></BarChart></ResponsiveContainer>:<div className="h-full grid place-items-center text-sm muted">No equipment downtime data in this period.</div>}</div></div>
        <div className="panel p-5"><h3 className="font-bold">Anomaly detections by severity</h3><p className="text-xs muted mt-1">Counts are detections from the anomaly log, not confirmed equipment failures.</p><div className="h-72 mt-4">{failures.length?<ResponsiveContainer width="100%" height="100%"><BarChart data={severity} margin={{top:8,right:12,bottom:8,left:0}}><CartesianGrid stroke="#243447" strokeDasharray="3 3" vertical={false}/><XAxis dataKey="severity" stroke="#64748b"/><YAxis allowDecimals={false} stroke="#64748b"/><Tooltip contentStyle={{background:"#0b1523",border:"1px solid #294057",borderRadius:10}}/><Bar dataKey="count" name="Detections" fill="#f59e0b" radius={[5,5,0,0]}/></BarChart></ResponsiveContainer>:<div className="h-full grid place-items-center text-sm muted">No anomaly detections in this period.</div>}</div></div>
      </div>
      <div className="panel p-5 mt-5 overflow-x-auto"><h3 className="font-bold">Equipment reliability table</h3><p className="text-xs muted mt-1">MTTR and MTBF are omitted where recorded history is insufficient.</p><table className="w-full min-w-[760px] text-sm text-left mt-4"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Equipment</th><th>Downtime (h)</th><th>Events</th><th>Open</th><th>MTTR (h)</th><th>MTBF (h)</th></tr></thead><tbody>{equipment.map(row=><tr className="table-row" key={row.equipment_id}><td className="py-3"><b>{row.name}</b><div className="text-xs muted">{row.equipment_code}</div></td><td>{number(row.downtime_hours)}</td><td>{row.downtime_events}</td><td>{row.open_downtime_events}</td><td>{number(row.mttr_hours)}</td><td>{number(row.mtbf_hours)}</td></tr>)}</tbody></table>{equipment.length===0&&<p className="muted text-sm py-5">No equipment registered.</p>}</div>
      <div className="panel p-5 mt-5 overflow-x-auto"><h3 className="font-bold">Anomaly breakdown</h3><p className="text-xs muted mt-1">Review these detections in Anomaly alerts; they do not prove a component failure.</p><table className="w-full min-w-[600px] text-sm text-left mt-4"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Equipment</th><th>Sensor</th><th>Severity</th><th>Detections</th></tr></thead><tbody>{failures.map((row,i)=><tr className="table-row" key={row.equipment_code+row.sensor_code+row.severity+i}><td className="py-3"><b>{row.equipment_name}</b><div className="text-xs muted">{row.equipment_code}</div></td><td>{row.sensor_code}</td><td><span className="pill bg-slate-700/60 text-slate-300">{row.severity}</span></td><td>{row.anomaly_count}</td></tr>)}</tbody></table>{failures.length===0&&<p className="muted text-sm py-5">No anomaly detections in this period.</p>}</div>
      <p className="text-xs muted mt-4">{overview.note}</p>
    </>}
    {!loaded&&!busy&&!error&&<div className="panel p-8 mt-5 text-center"><Activity className="mx-auto text-teal-300 mb-3"/><p className="text-sm muted">Choose a reporting period to load factory analytics.</p></div>}
  </section>;
}
