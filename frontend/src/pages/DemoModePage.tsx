import { useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, Check, Clipboard, Radio, Waves } from "lucide-react";

type TelemetryEvent = {
  id:string; event_id:string; equipment_name:string; sensor_code:string;
  measurement_type:string; recorded_at:string; ingested_at:string;
  value:number; unit:string; source:string;
};
const scenarios = [
  {id:"normal",title:"Normal operation",description:"Small variations around each configured sensor baseline.",duration:300,command:"docker compose --profile demo run --rm factory-simulator --scenario normal --duration-seconds 300"},
  {id:"degradation",title:"Gradual degradation",description:"A configurable upward drift to demonstrate changing sensor behaviour.",duration:600,command:"docker compose --profile demo run --rm factory-simulator --scenario degradation --duration-seconds 600"},
  {id:"spikes",title:"Abnormal spikes",description:"Occasional positive spikes for anomaly-screening demonstrations.",duration:300,command:"docker compose --profile demo run --rm factory-simulator --scenario spikes --duration-seconds 300"},
] as const;
export function DemoModePage(){
 const [events,setEvents]=useState<TelemetryEvent[]>([]);
 const [copied,setCopied]=useState("");
 const [stream,setStream]=useState<"waiting"|"receiving">("waiting");
 const [filter,setFilter]=useState("all");
 useEffect(()=>{
  const onTelemetry=(event:Event)=>{
   const detail=(event as CustomEvent<TelemetryEvent>).detail;
   if(!detail?.event_id)return;
   setStream("receiving");
   setEvents(current=>[detail,...current.filter(x=>x.id!==detail.id)].slice(0,100));
  };
  window.addEventListener("plantpulse:telemetry",onTelemetry);
  return()=>window.removeEventListener("plantpulse:telemetry",onTelemetry);
 },[]);
 const visible=useMemo(()=>filter==="all"?events:events.filter(e=>e.source===filter),[events,filter]);
 async function copy(command:string,id:string){
  try{await navigator.clipboard.writeText(command);setCopied(id);window.setTimeout(()=>setCopied(""),1800);}
  catch{setCopied("error");}
 }
 return <section>
  <div className="flex flex-wrap justify-between items-end gap-3"><div><div className="text-[10px] tracking-[.2em] text-teal-300 mb-2">GUIDED PRODUCT DEMONSTRATION</div><h2 className="text-2xl font-extrabold">Factory demo mode</h2><p className="text-sm muted mt-1">Generate signed synthetic telemetry and watch it arrive through the normal ingestion pipeline.</p></div><span className={`pill ${stream==="receiving"?"bg-emerald-400/10 text-emerald-300":"bg-slate-700/60 text-slate-300"}`}><span className="inline-flex items-center gap-2"><span className={`w-2 h-2 rounded-full ${stream==="receiving"?"bg-emerald-400":"bg-slate-500"}`}/>{stream==="receiving"?"Telemetry received":"Waiting for telemetry"}</span></span></div>
  <div className="panel p-4 mt-5 border border-amber-400/20 bg-amber-400/[0.04]"><div className="flex gap-3"><AlertTriangle className="text-amber-300 shrink-0" size={18}/><div><b className="text-sm">Simulation only</b><p className="text-xs muted mt-1">All generated readings are synthetic. They are not physical measurements, OEM limits, validated failure predictions or safety instructions. This page cannot start containers or control machinery.</p></div></div></div>
  <div className="grid xl:grid-cols-3 gap-3 mt-4">{scenarios.map(s=><article key={s.id} className="panel p-4 flex flex-col"><div className="text-[10px] text-teal-300 tracking-wider font-bold">SCENARIO · {s.id.toUpperCase()}</div><h3 className="font-bold mt-2">{s.title}</h3><p className="text-xs muted mt-2 flex-1">{s.description}</p><div className="text-[10px] muted mt-3">Suggested run: {Math.round(s.duration/60)} min</div><div className="rounded-lg bg-[#07111d] border border-slate-700/70 p-3 mt-3 text-[11px] text-slate-300 font-mono break-all">{s.command}</div><button className="btn-primary mt-3 flex items-center justify-center gap-2" onClick={()=>void copy(s.command,s.id)}>{copied===s.id?<Check size={14}/>:<Clipboard size={14}/ >}{copied===s.id?"Copied command":copied==="error"?"Clipboard unavailable":"Copy run command"}</button></article>)}</div>
  <div className="panel p-4 mt-5"><div className="flex flex-wrap justify-between items-center gap-3"><div><h3 className="font-bold flex items-center gap-2"><Radio size={16} className="text-teal-300"/>Incoming telemetry</h3><p className="text-xs muted mt-1">Events received by this browser over the authenticated telemetry stream.</p></div><div className="flex items-center gap-2"><span className="pill bg-slate-700/60 text-slate-300">{events.length} recent events</span><select className="field text-xs" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">All sources</option><option value="mqtt">MQTT</option><option value="opcua">OPC UA</option><option value="csv">CSV</option></select></div></div>
   {visible.length===0?<div className="py-12 text-center"><Waves className="mx-auto text-slate-600 mb-3" size={26}/><p className="text-sm font-semibold">No telemetry received in this session</p><p className="text-xs muted mt-1">Provision device credentials, start the telemetry ingestor, then run one of the copied commands in your project terminal.</p></div>:<div className="overflow-x-auto mt-4"><table className="w-full min-w-[700px] text-sm text-left"><thead className="text-[10px] text-slate-500 uppercase"><tr><th className="pb-2">Received</th><th className="pb-2">Equipment</th><th className="pb-2">Sensor</th><th className="pb-2">Reading</th><th className="pb-2">Source</th><th className="pb-2">Event ID</th></tr></thead><tbody>{visible.slice(0,30).map(e=><tr key={e.id} className="border-t border-slate-800"><td className="py-3 text-xs text-slate-400 whitespace-nowrap">{new Date(e.ingested_at).toLocaleTimeString()}</td><td className="py-3 text-xs">{e.equipment_name}</td><td className="py-3 text-xs">{e.sensor_code}</td><td className="py-3 font-semibold">{Number(e.value).toLocaleString()} <span className="text-xs muted">{e.unit}</span></td><td className="py-3 text-xs muted">{e.source}</td><td className="py-3 text-[10px] muted font-mono">{e.event_id.slice(0,12)}…</td></tr>)}</tbody></table></div>}
  </div>
  <div className="panel p-4 mt-4"><h3 className="font-bold text-sm">Demonstration sequence</h3><ol className="list-decimal pl-5 mt-3 space-y-2 text-xs text-slate-400"><li>Register a motor/pump and sensors matching the simulator config.</li><li>Provision one device credential per sensor and save the one-time private key/password securely in your local ignored secrets folder.</li><li>Start the API, database, MQTT broker and telemetry-ingestor services.</li><li>Copy a scenario command above and run it from the repository root in a terminal.</li><li>Wait for readings here, then open Equipment Health and run manual anomaly analysis on the equipment.</li><li>Review any statistical anomalies and use the human-approved triage flow if appropriate.</li></ol></div>
 </section>;
}
