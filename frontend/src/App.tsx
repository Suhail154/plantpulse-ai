import { useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, Bell, BookOpen, Boxes, CheckCircle2, ChevronDown, CircleHelp, ClipboardList, Cpu, Factory, Gauge, LayoutDashboard, LogOut, Menu, Plus, Search, Settings, ShieldCheck, Wrench, X, Zap } from "lucide-react";
import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, getToken, setToken, type Equipment, type Notification, type User, type WorkOrder } from "./lib/api";
import { FactoryTeamPage, GatewaysPage, AuditPage, SLAPoliciesPage } from "./pages/AdminPages";
import { InventoryPage } from "./pages/InventoryPage";
import { WorkOrderCosts } from "./pages/WorkOrderCosts";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { EquipmentHealthPage } from "./pages/EquipmentHealthPage";
import { DemoModePage } from "./pages/DemoModePage";

type Overview = { downtime_hours: number; downtime_events: number; open_downtime_events: number; mttr_hours: number | null; mtbf_hours: number | null; work_orders_created: number; work_orders_completed: number; anomaly_events: number };
type NavKey = "overview" | "equipment" | "anomalies" | "preventive" | "work-orders" | "knowledge" | "notifications" | "team" | "gateways" | "audit" | "sla" | "inventory" | "analytics" | "equipment-health" | "demo";
const nav = [
  { key: "overview" as NavKey, label: "Overview", icon: LayoutDashboard },
  { key: "demo" as NavKey, label: "Factory demo", icon: Zap },
  { key: "analytics" as NavKey, label: "Analytics & reports", icon: Activity },
  { key: "equipment" as NavKey, label: "Equipment", icon: Cpu },
  { key: "equipment-health" as NavKey, label: "Equipment health", icon: Gauge },
  { key: "anomalies" as NavKey, label: "Anomaly alerts", icon: AlertTriangle },
  { key: "preventive" as NavKey, label: "Preventive maintenance", icon: Wrench },
  { key: "work-orders" as NavKey, label: "Work orders", icon: ClipboardList },
  { key: "knowledge" as NavKey, label: "Knowledge base", icon: BookOpen },
  { key: "notifications" as NavKey, label: "Notifications", icon: Bell },
  { key: "team" as NavKey, label: "Factory team", icon: Boxes },
  { key: "gateways" as NavKey, label: "Gateways", icon: Activity },
  { key: "audit" as NavKey, label: "Audit trail", icon: ShieldCheck },
  { key: "sla" as NavKey, label: "SLA policies", icon: Settings },
  { key: "inventory" as NavKey, label: "Inventory & purchasing", icon: Boxes },
];
const fmt = (value?: string | null) => value ? new Date(value).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—";
const titleCase = (value: string) => value.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());

function AuthScreen({ onAuth }: { onAuth: () => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState(""); const [password, setPassword] = useState("");
  const [name, setName] = useState(""); const [factory, setFactory] = useState("");
  const [error, setError] = useState(""); const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(""); setBusy(true);
    try {
      if (mode === "register") {
        const result = await api<{access_token:string}>("/auth/register", { method:"POST", body:JSON.stringify({factory_name:factory,full_name:name,email,password}) });
        setToken(result.access_token);
      } else {
        const body = new URLSearchParams({username:email,password});
        const result = await api<{access_token:string}>("/auth/token", { method:"POST", headers:{"Content-Type":"application/x-www-form-urlencoded"}, body });
        setToken(result.access_token);
      }
      onAuth();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to authenticate."); } finally { setBusy(false); }
  }
  return <div className="min-h-screen grid lg:grid-cols-2">
    <div className="hidden lg:flex flex-col justify-between p-14 relative overflow-hidden" style={{background:"radial-gradient(circle at 20% 30%,#124b4a 0,transparent 38%),linear-gradient(145deg,#0c1c2a,#08111d)"}}>
      <div className="flex items-center gap-3"><div className="rounded-xl bg-teal-400/10 p-3 text-teal-300"><Activity size={25}/></div><span className="font-bold text-xl tracking-tight">PlantPulse <span className="text-teal-300">AI</span></span></div>
      <div className="max-w-xl"><div className="text-teal-300 text-sm font-bold tracking-[.22em] mb-5">INDUSTRIAL INTELLIGENCE</div><h1 className="text-5xl font-extrabold leading-tight" style={{fontFamily:"Manrope"}}>Know your machines.<br/><span className="text-teal-300">Before they stop.</span></h1><p className="text-slate-400 text-lg mt-6 leading-8">One workspace for equipment health, maintenance intelligence and operational reliability.</p><div className="grid grid-cols-3 gap-3 mt-12">{[["01","Monitor"],["02","Understand"],["03","Maintain"]].map(([n,t])=><div key={n} className="border-t border-slate-700 pt-3"><div className="text-teal-300 text-xs">{n}</div><div className="mt-1 font-semibold">{t}</div></div>)}</div></div>
      <div className="text-slate-600 text-xs">DETECT PROBLEMS EARLY · UNDERSTAND FAILURES · REDUCE DOWNTIME</div>
      <div className="absolute -right-24 top-1/3 w-80 h-80 rounded-full border border-teal-400/10"/><div className="absolute -right-10 top-[38%] w-52 h-52 rounded-full border border-teal-400/10"/>
    </div>
    <div className="flex items-center justify-center p-6 bg-[#080e18]"><form onSubmit={submit} className="w-full max-w-md">
      <div className="flex items-center gap-3 mb-10 lg:hidden"><Activity className="text-teal-300"/><b className="text-xl">PlantPulse AI</b></div>
      <div className="text-3xl font-bold mb-2" style={{fontFamily:"Manrope"}}>{mode === "login" ? "Welcome back" : "Create your factory"}</div><p className="text-slate-400 mb-8">{mode === "login" ? "Sign in to your operations workspace." : "Set up your PlantPulse workspace and admin account."}</p>
      {mode === "register" && <><label className="block text-sm text-slate-300 mb-2">Factory name</label><input className="field mb-4" required minLength={2} value={factory} onChange={e=>setFactory(e.target.value)} placeholder="e.g. Acme Manufacturing"/><label className="block text-sm text-slate-300 mb-2">Your full name</label><input className="field mb-4" required value={name} onChange={e=>setName(e.target.value)} placeholder="Full name"/></>}
      <label className="block text-sm text-slate-300 mb-2">Work email</label><input className="field mb-4" type="email" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@company.com"/>
      <label className="block text-sm text-slate-300 mb-2">Password</label><input className="field mb-3" type="password" required minLength={mode==="register"?12:1} value={password} onChange={e=>setPassword(e.target.value)} placeholder={mode==="register"?"At least 12 characters":"Your password"}/>
      {error && <div className="text-rose-300 bg-rose-400/10 border border-rose-400/20 rounded-lg p-3 text-sm my-3">{error}</div>}
      <button className="btn-primary w-full mt-4 py-3 disabled:opacity-50" disabled={busy}>{busy?"Please wait…":mode==="login"?"Sign in":"Create workspace"}</button>
      <p className="text-center text-sm text-slate-500 mt-6">{mode==="login"?"New to PlantPulse?":"Already have a workspace?"} <button type="button" className="text-teal-300 font-semibold ml-1" onClick={()=>{setMode(mode==="login"?"register":"login");setError("");}}>{mode==="login"?"Create an account":"Sign in"}</button></p>
      <p className="text-xs text-slate-600 mt-8 text-center">Secure access · Factory-scoped data · Role-based permissions</p>
    </form></div>
  </div>;
}

function App() {
  const [user,setUser]=useState<User|null>(null); const [page,setPage]=useState<NavKey>("overview");
  const [equipment,setEquipment]=useState<Equipment[]>([]); const [orders,setOrders]=useState<WorkOrder[]>([]);
  const [overview,setOverview]=useState<Overview|null>(null); const [notifications,setNotifications]=useState<Notification[]>([]);
  const [anomalies,setAnomalies]=useState<any[]>([]); const [plans,setPlans]=useState<any[]>([]); const [selectedEquipment,setSelectedEquipment]=useState<Equipment|null>(null); const [selectedOrder,setSelectedOrder]=useState<WorkOrder|null>(null);
  const [unread,setUnread]=useState(0); const [streamStatus,setStreamStatus]=useState<"connecting"|"connected"|"reconnecting"|"offline">("offline"); const [loading,setLoading]=useState(true); const [error,setError]=useState("");
  const [modal,setModal]=useState<"equipment"|"work-order"|null>(null); const [search,setSearch]=useState("");
  const [mobileMenu,setMobileMenu]=useState(false);
  async function load() {
    setError("");
    try {
      const [me,eq,wo,ov,no,pm]=await Promise.all([
        api<User>("/auth/me"),api<Equipment[]>("/equipment"),api<WorkOrder[]>("/work-orders?limit=100"),
        api<Overview>("/analytics/overview"),api<{items:Notification[];unread_count:number}>("/notifications?limit=30"),api<any[]>("/maintenance-plans")
      ]);
      const anomalyLists = await Promise.all(eq.map(async item => (await api<any[]>("/equipment/"+item.id+"/anomalies?limit=100")).map(a=>({...a,equipment_id:item.id,equipment_name:item.name}))));
      setUser(me);setEquipment(eq);setOrders(wo);setOverview(ov);setNotifications(no.items);setUnread(no.unread_count);setPlans(pm);setAnomalies(anomalyLists.flat());
    } catch(err) { setError(err instanceof Error?err.message:"Unable to load workspace."); if ((err instanceof Error && /token|401|expired/i.test(err.message))) {setToken(null);setUser(null);} }
    finally {setLoading(false);}
  }
  useEffect(()=>{ if(getToken()) load(); else setLoading(false); },[]);

  useEffect(()=>{
    if(!user?.user_id) { setStreamStatus("offline"); return; }
    let stopped=false;
    let socket:WebSocket|null=null;
    let retryTimer:number|undefined;
    let retryDelay=1000;
    let lastEventAt=new Date(Date.now()-30000).toISOString();
    const apiBase=(import.meta.env.VITE_API_URL||"http://localhost:8000/api/v1").replace(/\/$/,"");
    const streamUrl=apiBase.replace(/^http:/,"ws:").replace(/^https:/,"wss:")+"/notifications/stream";
    const connect=()=>{
      if(stopped||!getToken()) return;
      setStreamStatus(retryDelay===1000?"connecting":"reconnecting");
      socket=new WebSocket(streamUrl);
      socket.onopen=()=>{
        const token=getToken();
        if(!token){socket?.close(4401,"Signed out");return;}
        socket?.send(JSON.stringify({access_token:token,since:lastEventAt}));
      };
      socket.onmessage=(event)=>{
        try{
          const message=JSON.parse(event.data);
          if(message.type==="ready"){setStreamStatus("connected");retryDelay=1000;return;}
          if(message.type==="notification"&&message.data){
            const item=message.data as Notification;
            lastEventAt=item.created_at;
            setNotifications(current=>[item,...current.filter(existing=>existing.id!==item.id)].slice(0,100));
            if(!item.is_read) setUnread(count=>count+1);
            if(window.Notification&&window.Notification.permission==="granted"){
              new window.Notification(item.title,{body:item.message});
            }
          }
        }catch{/* Ignore malformed frames and keep the stream alive. */}
      };
      socket.onerror=()=>socket?.close();
      socket.onclose=()=>{
        if(stopped)return;
        setStreamStatus("reconnecting");
        retryTimer=window.setTimeout(connect,retryDelay);
        retryDelay=Math.min(retryDelay*2,30000);
      };
    };
    connect();
    return ()=>{
      stopped=true;
      if(retryTimer!==undefined)window.clearTimeout(retryTimer);
      socket?.close(1000,"Workspace closed");
    };
  },[user?.user_id]);


  useEffect(()=>{
    if(!user?.user_id)return;
    let stopped=false;let socket:WebSocket|null=null;let timer:number|undefined;let delay=1000;
    let since=new Date(Date.now()-30000).toISOString();let sinceId:string|undefined;
    const base=(import.meta.env.VITE_API_URL||"http://localhost:8000/api/v1").replace(/\/$/,"");
    const url=base.replace(/^http:/,"ws:").replace(/^https:/,"wss:")+"/notifications/telemetry-stream";
    const connect=()=>{
      if(stopped||!getToken())return;
      socket=new WebSocket(url);
      socket.onopen=()=>{const token=getToken();if(token)socket?.send(JSON.stringify({access_token:token,since,since_id:sinceId}));else socket?.close(4401);};
      socket.onmessage=(event)=>{
        try{const frame=JSON.parse(event.data);if(frame.type==="ready"){delay=1000;return;}if(frame.type==="telemetry"&&frame.data){since=frame.data.ingested_at;sinceId=frame.data.id;window.dispatchEvent(new CustomEvent("plantpulse:telemetry",{detail:frame.data}));}}
        catch{/* Ignore malformed telemetry frames. */}
      };
      socket.onerror=()=>socket?.close();
      socket.onclose=()=>{if(stopped)return;timer=window.setTimeout(connect,delay);delay=Math.min(delay*2,30000);};
    };
    connect();
    return()=>{stopped=true;if(timer!==undefined)window.clearTimeout(timer);socket?.close(1000,"Workspace closed");};
  },[user?.user_id]);

  async function refresh(){await load();}
  async function markRead(id:string){try{await api(`/notifications/${id}/read`,{method:"POST"});await refresh();}catch(e){setError(e instanceof Error?e.message:"Unable to update notification.");}}
  async function markAll(){try{await api("/notifications/read-all",{method:"POST"});await refresh();}catch(e){setError(e instanceof Error?e.message:"Unable to update notifications.");}}
  const filteredEquipment=useMemo(()=>equipment.filter(e=>[e.name,e.equipment_code,e.location||"",e.equipment_type].join(" ").toLowerCase().includes(search.toLowerCase())),[equipment,search]);
  if(!getToken()) return <AuthScreen onAuth={refresh}/>;
  if(loading) return <div className="min-h-screen grid place-items-center text-teal-300"><div className="text-center"><Activity className="mx-auto animate-pulse mb-3" size={34}/><p className="text-slate-400">Loading your factory workspace…</p></div></div>;
  const openOrders=orders.filter(o=>!["completed","cancelled"].includes(o.status));
  const activeNav=nav.find(n=>n.key===page);
  return <div className="app-shell min-h-screen flex">
    <aside className="sidebar w-64 shrink-0 min-h-screen p-5 flex flex-col">
      <div className="flex items-center gap-3 px-2 py-3 mb-9"><div className="bg-teal-400/10 text-teal-300 p-2.5 rounded-xl"><Activity size={22}/></div><div><div className="font-extrabold tracking-tight">PlantPulse <span className="text-teal-300">AI</span></div><div className="text-[10px] text-slate-500 tracking-[.2em]">OPERATIONS PLATFORM</div></div></div>
      <div className="text-[10px] tracking-[.18em] text-slate-600 font-bold px-3 mb-3">WORKSPACE</div>
      <nav className="space-y-1">{nav.filter(item=>!["team","audit","sla"].includes(item.key)||user?.role==="factory_admin").map(item=><button key={item.key} onClick={()=>setPage(item.key)} className={`nav-item ${page===item.key?"active":""}`}><item.icon size={17}/>{item.label}{item.key==="notifications"&&unread>0&&<span className="ml-auto text-[10px] bg-teal-400/15 text-teal-300 rounded-full px-2 py-0.5">{unread}</span>}</button>)}</nav>
      <div className="mt-9 text-[10px] tracking-[.18em] text-slate-600 font-bold px-3 mb-3">SYSTEM</div>
      <div className="nav-item"><ShieldCheck size={17}/>Factory security</div><div className="nav-item"><Settings size={17}/>Settings</div>
      <div className="mt-auto panel p-3"><div className="flex items-center gap-2"><div className="w-8 h-8 rounded-full bg-teal-400/15 text-teal-300 grid place-items-center font-bold">{user?.full_name?.[0]?.toUpperCase()||"U"}</div><div className="min-w-0"><div className="text-sm font-semibold truncate">{user?.full_name}</div><div className="text-[11px] muted">{titleCase(user?.role||"")}</div></div></div><button onClick={()=>{setToken(null);setUser(null);}} className="text-xs text-slate-500 hover:text-rose-300 flex items-center gap-2 mt-4"><LogOut size={14}/>Sign out</button></div>
    </aside>
    <main className="flex-1 min-w-0">
      <header className="h-[76px] border-b border-[#1d2a3b] flex items-center justify-between px-8 content-wrap">
        <div className="flex items-center gap-3"><div className="hidden mobile-nav"><button className="btn-ghost" onClick={()=>setMobileMenu(!mobileMenu)}><Menu size={18}/></button></div><div><div className="text-xs muted">Factory workspace / <span className="text-slate-300">{activeNav?.label}</span></div><h1 className="font-bold text-xl mt-0.5" style={{fontFamily:"Manrope"}}>{page==="overview"?"Operations overview":activeNav?.label}</h1></div></div>
        <div className="flex items-center gap-3"><div className="hidden md:flex items-center gap-2 text-xs text-slate-500 border border-[#26364a] rounded-lg px-3 py-2"><span className={`w-2 h-2 rounded-full ${streamStatus==="connected"?"bg-emerald-400":streamStatus==="reconnecting"||streamStatus==="connecting"?"bg-amber-400":"bg-slate-500"}`}/>{user?.email}<span className="text-slate-600">· {streamStatus}</span></div><button className="relative btn-ghost" onClick={()=>setPage("notifications")}><Bell size={17}/>{unread>0&&<span className="absolute -top-1 -right-1 w-4 h-4 rounded-full bg-teal-400 text-[#06201e] text-[10px] grid place-items-center">{unread>9?"9+":unread}</span>}</button><div className="w-9 h-9 rounded-full bg-[#19374a] border border-[#2a5360] text-teal-200 grid place-items-center font-bold">{user?.full_name?.[0]?.toUpperCase()}</div></div>
      </header>
      {mobileMenu&&<div className="mobile-nav p-3 border-b border-slate-800 gap-2 flex-wrap">{nav.filter(item=>!["team","audit","sla"].includes(item.key)||user?.role==="factory_admin").map(n=><button key={n.key} onClick={()=>{setPage(n.key);setMobileMenu(false)}} className="btn-ghost text-xs">{n.label}</button>)}</div>}
      <div className="p-8 content-wrap max-w-[1600px] mx-auto">
        {error&&<div className="mb-5 p-3 rounded-lg border border-rose-400/20 bg-rose-400/10 text-rose-200 text-sm flex justify-between">{error}<button onClick={()=>setError("")}><X size={16}/></button></div>}
        {page==="demo"&&<DemoModePage/>}
        {page==="overview"&&<OverviewPage overview={overview} equipment={equipment} orders={orders} notifications={notifications} setPage={setPage} refresh={refresh}/>}
        {page==="analytics"&&<AnalyticsPage/>}
        {page==="equipment-health"&&<EquipmentHealthPage onOpenEquipment={(id)=>{const item=equipment.find(x=>x.id===id);if(item){setSelectedEquipment(item);setPage("equipment");}}}/>}
        {page==="equipment"&&(selectedEquipment?<EquipmentDetailPage equipment={selectedEquipment} onBack={()=>setSelectedEquipment(null)}/>:<section><PageHeading eyebrow="ASSET REGISTER" title="Equipment" description="Monitor the assets registered to your factory." action={<button className="btn-primary flex items-center gap-2" onClick={()=>setModal("equipment")}><Plus size={16}/>Add equipment</button>}/><div className="panel p-4 mt-6"><div className="relative max-w-sm mb-4"><Search className="absolute left-3 top-3 text-slate-500" size={16}/><input className="field pl-9" placeholder="Search equipment…" value={search} onChange={e=>setSearch(e.target.value)}/></div><EquipmentTable items={filteredEquipment} onSelect={setSelectedEquipment}/></div></section>)}
        {page==="anomalies"&&<AnomaliesPage equipment={equipment} anomalies={anomalies} refresh={refresh} canManage={["factory_admin","maintenance_engineer"].includes(user?.role??"")}/>}
        {page==="preventive"&&<PreventivePage equipment={equipment} plans={plans} refresh={refresh}/>}
        {page==="work-orders"&&(selectedOrder?<WorkOrderDetailPage order={selectedOrder} equipment={equipment} refresh={refresh} onBack={()=>setSelectedOrder(null)} user={user}/>:<section><PageHeading eyebrow="MAINTENANCE OPERATIONS" title="Work orders" description="Track assignments, priorities and maintenance progress." action={<button className="btn-primary flex items-center gap-2" onClick={()=>setModal("work-order")}><Plus size={16}/>Create work order</button>}/><div className="grid md:grid-cols-3 gap-4 mt-6"><MiniStat label="Open" value={openOrders.length} icon={<ClipboardList size={17}/>} /><MiniStat label="High / critical" value={openOrders.filter(o=>["high","critical"].includes(o.priority)).length} icon={<AlertTriangle size={17}/>} /><MiniStat label="Completed" value={orders.filter(o=>o.status==="completed").length} icon={<CheckCircle2 size={17}/>} /></div><div className="panel p-4 mt-5"><WorkOrderTable orders={orders} onSelect={setSelectedOrder}/></div></section>)}
        {page==="team"&&user?.role==="factory_admin"&&<FactoryTeamPage/>}
        {page==="inventory"&&<InventoryPage canManage={user?.role==="factory_admin"||user?.role==="maintenance_engineer"}/>}
        {page==="gateways"&&<GatewaysPage/>}
        {page==="audit"&&user?.role==="factory_admin"&&<AuditPage/>}
        {page==="sla"&&user?.role==="factory_admin"&&<SLAPoliciesPage/>}
        {page==="knowledge"&&<KnowledgePage refresh={refresh} canManage={["factory_admin","maintenance_engineer"].includes(user?.role??"")}/>}
        {page==="notifications"&&<section><PageHeading eyebrow="ACTIVITY CENTER" title="Notifications" description={`Maintenance events and updates for your account · live stream ${streamStatus}.`} action={<div className="flex gap-2">{typeof window!=="undefined"&&"Notification" in window&&window.Notification.permission==="default"&&<button className="btn-ghost" onClick={()=>window.Notification.requestPermission()}>Enable browser alerts</button>}{unread>0&&<button className="btn-ghost" onClick={markAll}>Mark all as read</button>}</div>}/><div className="panel mt-6 divide-y divide-slate-800">{notifications.length===0?<Empty icon={<Bell/>} title="You're all caught up" text="New maintenance updates will appear here."/>:notifications.map(n=><div key={n.id} className={`p-4 flex gap-3 ${n.is_read?"opacity-60":""}`}><div className="w-9 h-9 shrink-0 rounded-xl bg-teal-400/10 text-teal-300 grid place-items-center"><Bell size={17}/></div><div className="flex-1 min-w-0"><div className="flex justify-between gap-3"><b className="text-sm">{n.title}</b><span className="text-[11px] muted whitespace-nowrap">{fmt(n.created_at)}</span></div><p className="text-sm text-slate-400 mt-1">{n.message}</p><div className="text-[10px] text-slate-600 mt-2">{n.event_type}</div></div>{!n.is_read&&<button className="text-xs text-teal-300" onClick={()=>markRead(n.id)}>Mark read</button>}</div>)}</div></section>}
      </div>
    </main>
    {modal&&<CreateModal kind={modal} equipment={equipment} onClose={()=>setModal(null)} onCreated={refresh}/>}
  </div>;
}

function WorkOrderDetailPage({order,equipment,refresh,onBack,user}:{order:WorkOrder;equipment:Equipment[];refresh:()=>void;onBack:()=>void;user:User|null}) {
 const [detail,setDetail]=useState<any>(order);const [assignee,setAssignee]=useState(order.assigned_to_user_id||"");const [dueDate,setDueDate]=useState(order.due_at?new Date(order.due_at).toISOString().slice(0,16):"");const [notes,setNotes]=useState("");const [completed,setCompleted]=useState<string[]>([]);const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [message,setMessage]=useState("");
 async function load(){try{const data=await api<any>("/work-orders/"+order.id);setDetail(data);setAssignee(data.assigned_to_user_id||"");setDueDate(data.due_at?new Date(data.due_at).toISOString().slice(0,16):"");setCompleted(data.maintenance_checklist_completed_items||[]);setNotes(data.maintenance_checklist_notes||"");}catch(e){setError(e instanceof Error?e.message:"Unable to load work order.");}}
 useEffect(()=>{load();},[order.id]);
 async function update(patch:any){setBusy(true);setError("");setMessage("");try{await api("/work-orders/"+order.id,{method:"PATCH",body:JSON.stringify(patch)});await load();await refresh();setMessage("Work order updated.");}catch(e){setError(e instanceof Error?e.message:"Update failed.");}finally{setBusy(false);}}
 async function saveChecklist(){setBusy(true);setError("");try{await api("/work-orders/"+order.id+"/maintenance-checklist",{method:"PUT",body:JSON.stringify({completed_items:completed,notes:notes||null})});await load();setMessage("Checklist saved.");}catch(e){setError(e instanceof Error?e.message:"Checklist update failed.");}finally{setBusy(false);}}
 const statuses:Record<string,string[]>={open:["assigned","cancelled"],assigned:["in_progress","on_hold","cancelled"],in_progress:["on_hold","completed","cancelled"],on_hold:["in_progress","cancelled"],completed:[],cancelled:[]};
 const equipmentName=equipment.find(x=>x.id===detail.equipment_id)?.name||detail.equipment_id;
 const checklist:string[]=detail.maintenance_checklist||[];
 return <section><button className="text-sm text-teal-300 mb-5" onClick={onBack}>← Back to work orders</button><PageHeading eyebrow={"WORK ORDER · "+detail.id.slice(0,8).toUpperCase()} title={detail.title} description={equipmentName} action={<Status value={detail.status}/>}/>{message&&<p className="text-sm text-teal-300 mt-3">{message}</p>}{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}<div className="grid md:grid-cols-3 gap-4 mt-5"><MiniStat label="Priority" value={titleCase(detail.priority)} icon={<AlertTriangle/>}/><MiniStat label="Response SLA" value={titleCase(detail.response_sla_status||"pending")} icon={<Activity/>}/><MiniStat label="Resolution SLA" value={titleCase(detail.resolution_sla_status||"pending")} icon={<Gauge/>}/></div><div className="grid xl:grid-cols-[1.2fr_1fr] gap-4 mt-5"><div className="panel p-5"><h3 className="font-bold mb-4">Work order actions</h3><div className="grid sm:grid-cols-2 gap-3"><label className="text-xs text-slate-400">Priority<select className="field mt-2" value={detail.priority} disabled={busy||["completed","cancelled"].includes(detail.status)} onChange={e=>update({priority:e.target.value})}>{["low","medium","high","critical"].map(x=><option key={x}>{x}</option>)}</select></label><label className="text-xs text-slate-400">Due date<input className="field mt-2" type="datetime-local" disabled={busy||["completed","cancelled"].includes(detail.status)} value={dueDate} onChange={e=>setDueDate(e.target.value)}/><button className="text-xs text-teal-300 mt-2" disabled={busy||!dueDate} onClick={()=>update({due_at:new Date(dueDate).toISOString()})}>Save due date</button></label><label className="text-xs text-slate-400 sm:col-span-2">Assignee user ID<input className="field mt-2" placeholder="Paste active user UUID from this factory" value={assignee} disabled={busy||["completed","cancelled"].includes(detail.status)} onChange={e=>setAssignee(e.target.value)}/><button className="text-xs text-teal-300 mt-2" disabled={busy} onClick={()=>update({assigned_to_user_id:assignee||null})}>Save assignment</button></label></div><div className="border-t border-slate-800 mt-5 pt-4"><div className="text-xs muted mb-3">Allowed next status transitions</div><div className="flex flex-wrap gap-2">{(statuses[detail.status]||[]).map(status=><button key={status} className="btn-ghost text-xs" disabled={busy} onClick={()=>update({status})}>{titleCase(status)}</button>)}{!statuses[detail.status]?.length&&<span className="text-xs muted">This work order is closed.</span>}</div></div><div className="text-xs muted mt-5 space-y-1"><p>Created: {fmt(detail.created_at)}</p><p>Started: {fmt(detail.started_at)}</p><p>First response: {fmt(detail.first_response_at)}</p><p>Completed: {fmt(detail.completed_at)}</p><p>Response due: {fmt(detail.sla_response_due_at)}</p><p>Resolution due: {fmt(detail.sla_resolution_due_at)}</p></div></div><div className="panel p-5"><h3 className="font-bold">Maintenance checklist</h3><p className="text-xs muted mt-1">Complete only the checks actually performed and verified.</p>{checklist.length? <><div className="space-y-3 mt-4">{checklist.map(item=><label key={item} className="flex items-start gap-3 text-sm"><input type="checkbox" className="mt-1 accent-teal-400" checked={completed.includes(item)} disabled={busy||["completed","cancelled"].includes(detail.status)} onChange={e=>setCompleted(old=>e.target.checked?[...old,item]:old.filter(x=>x!==item))}/><span className={completed.includes(item)?"text-slate-500 line-through":"text-slate-200"}>{item}</span></label>)}</div><label className="block text-xs text-slate-400 mt-5">Technician notes<textarea className="field mt-2" rows={4} maxLength={1000} value={notes} onChange={e=>setNotes(e.target.value)} disabled={busy||["completed","cancelled"].includes(detail.status)}/></label><button className="btn-primary w-full mt-3" disabled={busy||["completed","cancelled"].includes(detail.status)} onClick={saveChecklist}>{busy?"Saving…":"Save checklist"}</button></>:<p className="text-sm muted mt-4">No checklist was attached to this work order.</p>}</div></div><WorkOrderCosts workOrderId={order.id} status={detail.status} role={user?.role||""} userId={user?.user_id||""}/></section>;
}
function EquipmentDetailPage({equipment,onBack}:{equipment:Equipment;onBack:()=>void}) {
 const [sensors,setSensors]=useState<any[]>([]);const [readings,setReadings]=useState<any[]>([]);const [downtime,setDowntime]=useState<any[]>([]);const [maintenanceContext,setMaintenanceContext]=useState<any|null>(null);const [downtimeCategory,setDowntimeCategory]=useState("unplanned maintenance");const [downtimeDescription,setDowntimeDescription]=useState("");const [selectedSensor,setSelectedSensor]=useState("");const [trendWindow,setTrendWindow]=useState("24h");const [sensorForm,setSensorForm]=useState({sensor_code:"",measurement_type:"vibration",unit:"mm/s",description:""});const [showSensor,setShowSensor]=useState(false);const [file,setFile]=useState<File|null>(null);const [busy,setBusy]=useState(false);const [message,setMessage]=useState("");const [error,setError]=useState("");
 async function load(){try{const [ss,rr,dd,context]=await Promise.all([api<any[]>("/equipment/"+equipment.id+"/sensors"),api<any[]>("/equipment/"+equipment.id+"/readings?limit=500"),api<any[]>("/equipment/"+equipment.id+"/downtime?limit=100"),api<any>("/knowledge/equipment/"+equipment.id+"/context")]);setSensors(ss);setReadings(rr);setDowntime(dd);setMaintenanceContext(context);}catch(e){setError(e instanceof Error?e.message:"Unable to load equipment telemetry and maintenance context.");}}
 async function downloadContextManual(doc:any){
  setBusy(true);setError("");
  try{
   const base=(import.meta.env.VITE_API_URL||"http://localhost:8000/api/v1").replace(/\\/$/,"");
   const response=await fetch(base+"/knowledge/documents/"+doc.document_id+"/download",{headers:{Authorization:"Bearer "+(getToken()||"")}});
   if(!response.ok){const payload=await response.json().catch(()=>({}));throw new Error(payload.detail||"Unable to download approved manual.");}
   const blob=await response.blob();const url=URL.createObjectURL(blob);const anchor=document.createElement("a");
   anchor.href=url;anchor.download=doc.filename||"approved-maintenance-manual";document.body.appendChild(anchor);anchor.click();anchor.remove();
   window.setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){setError(e instanceof Error?e.message:"Manual download failed.");}
  finally{setBusy(false);}
 }

 useEffect(()=>{load();},[equipment.id]);
 const visibleReadings=useMemo(()=>selectedSensor?readings.filter(r=>r.sensor_id===selectedSensor):readings,[readings,selectedSensor]);
 const chartData=useMemo(()=>{const durations:Record<string,number>={"1h":3600000,"6h":21600000,"24h":86400000,"7d":604800000};const cutoff=Date.now()-(durations[trendWindow]||86400000);return [...visibleReadings].filter(r=>new Date(r.recorded_at).getTime()>=cutoff).reverse().map(r=>({time:new Date(r.recorded_at).toLocaleString([], {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}),value:r.value,source:r.source}));},[visibleReadings,trendWindow]);
 async function addSensor(e:React.FormEvent){e.preventDefault();setBusy(true);setError("");try{await api("/equipment/"+equipment.id+"/sensors",{method:"POST",body:JSON.stringify(sensorForm)});setShowSensor(false);setSensorForm({sensor_code:"",measurement_type:"vibration",unit:"mm/s",description:""});await load();}catch(e){setError(e instanceof Error?e.message:"Unable to create sensor.");}finally{setBusy(false);}}
 async function startDowntime(){setBusy(true);setError("");try{await api("/equipment/"+equipment.id+"/downtime",{method:"POST",body:JSON.stringify({started_at:new Date().toISOString(),category:downtimeCategory,description:downtimeDescription||null})});setDowntimeDescription("");await load();}catch(e){setError(e instanceof Error?e.message:"Unable to record downtime.");}finally{setBusy(false);}}
 async function restoreDowntime(id:string){setBusy(true);setError("");try{await api("/downtime/"+id+"/restore",{method:"POST",body:JSON.stringify({restored_at:new Date().toISOString()})});await load();}catch(e){setError(e instanceof Error?e.message:"Unable to restore equipment.");}finally{setBusy(false);}}
 async function upload(){if(!file)return;setBusy(true);setError("");try{const body=new FormData();body.append("file",file);const result=await api<any>("/telemetry/upload-csv",{method:"POST",body});setMessage("CSV processed: "+result.accepted+" accepted, "+result.duplicates+" duplicates, "+result.rejected+" rejected.");setFile(null);await load();}catch(e){setError(e instanceof Error?e.message:"CSV upload failed.");}finally{setBusy(false);}}
 return <section><button className="text-sm text-teal-300 mb-5" onClick={onBack}>← Back to equipment</button><PageHeading eyebrow={equipment.equipment_code+" · "+titleCase(equipment.equipment_type)} title={equipment.name} description={[equipment.manufacturer,equipment.model_number,equipment.location].filter(Boolean).join(" · ")||"Equipment details"} action={<button className="btn-ghost" onClick={()=>setShowSensor(!showSensor)}><Plus size={15} className="inline mr-1"/>Add sensor</button>}/>{showSensor&&<form onSubmit={addSensor} className="panel p-4 mt-5 grid md:grid-cols-4 gap-3"><label className="text-xs text-slate-400">Sensor code<input className="field mt-2" required value={sensorForm.sensor_code} onChange={e=>setSensorForm({...sensorForm,sensor_code:e.target.value})}/></label><label className="text-xs text-slate-400">Measurement type<input className="field mt-2" required value={sensorForm.measurement_type} onChange={e=>setSensorForm({...sensorForm,measurement_type:e.target.value})}/></label><label className="text-xs text-slate-400">Unit<input className="field mt-2" required value={sensorForm.unit} onChange={e=>setSensorForm({...sensorForm,unit:e.target.value})}/></label><label className="text-xs text-slate-400">Description<input className="field mt-2" value={sensorForm.description} onChange={e=>setSensorForm({...sensorForm,description:e.target.value})}/></label><div className="md:col-span-4 flex justify-end"><button className="btn-primary" disabled={busy}>{busy?"Saving…":"Save sensor"}</button></div></form>}<div className="grid md:grid-cols-3 gap-4 mt-5"><MiniStat label="Registered sensors" value={sensors.length} icon={<Activity/>}/><MiniStat label="Readings loaded" value={readings.length} icon={<Gauge/>}/><MiniStat label="Latest reading" value={readings[0]?new Date(readings[0].recorded_at).toLocaleString():"—"} icon={<Zap/>}/></div><div className="grid xl:grid-cols-[1.5fr_1fr] gap-4 mt-5"><div className="panel p-5"><div className="flex flex-wrap justify-between gap-3 items-start"><div><h3 className="font-bold">Recorded sensor readings</h3><p className="text-xs muted mt-1">Most recent 500 stored readings. Select one sensor to avoid mixing measurement units.</p></div><div className="flex gap-2"><select className="field max-w-[220px] text-xs" value={selectedSensor} onChange={e=>setSelectedSensor(e.target.value)}><option value="">All sensors (table only)</option>{sensors.map(sensor=><option key={sensor.id} value={sensor.id}>{sensor.sensor_code} · {sensor.unit}</option>)}</select><select className="field text-xs" value={trendWindow} onChange={e=>setTrendWindow(e.target.value)}><option value="1h">1 hour</option><option value="6h">6 hours</option><option value="24h">24 hours</option><option value="7d">7 days</option></select></div></div><div className="h-64 mt-4">{selectedSensor&&chartData.length?<ResponsiveContainer width="100%" height="100%"><LineChart data={chartData}><CartesianGrid stroke="#243447" strokeDasharray="3 3"/><XAxis dataKey="time" stroke="#64748b"/><YAxis stroke="#64748b"/><Tooltip contentStyle={{background:"#0b1523",border:"1px solid #294057",borderRadius:10}}/><Line type="monotone" dataKey="value" stroke="#2dd4bf" dot={false} name="Sensor value"/></LineChart></ResponsiveContainer>:<Empty icon={<Activity/>} title={selectedSensor?"No readings for this sensor":"Select a sensor to plot a trend"} text="Connect a gateway or upload a CSV to see sensor trends."/>}</div><div className="mt-4 max-h-48 overflow-auto"><table className="w-full text-xs"><thead className="text-slate-500"><tr><th className="text-left py-2">Sensor</th><th className="text-left">Value</th><th className="text-left">Source</th><th className="text-left">Recorded</th></tr></thead><tbody>{visibleReadings.slice(0,12).map(r=><tr className="border-t border-slate-800" key={r.id}><td className="py-2">{sensors.find(x=>x.id===r.sensor_id)?.sensor_code||r.sensor_id.slice(0,8)}</td><td>{r.value} {r.unit}</td><td>{r.source}</td><td>{fmt(r.recorded_at)}</td></tr>)}</tbody></table></div></div><div className="panel p-5"><h3 className="font-bold">Sensors</h3>{sensors.length?sensors.map(sensor=><div className="py-3 border-b border-slate-800" key={sensor.id}><div className="font-semibold text-sm">{sensor.sensor_code}</div><div className="text-xs muted">{titleCase(sensor.measurement_type)} · {sensor.unit}</div></div>):<Empty icon={<Cpu/>} title="No sensors registered" text="Add a sensor definition before ingesting readings."/>}<div className="border-t border-slate-800 mt-4 pt-4"><h4 className="text-sm font-semibold">Import telemetry CSV</h4><p className="text-xs muted mt-1">CSV must include event_id, sensor_code, timestamp, value and unit.</p><input type="file" accept=".csv" className="field text-xs mt-3" onChange={e=>setFile(e.target.files?.[0]||null)}/><button className="btn-primary w-full mt-2" disabled={!file||busy} onClick={upload}>{busy?"Uploading…":"Upload readings"}</button>{message&&<p className="text-xs text-teal-300 mt-2">{message}</p>}</div></div></div><div className="panel p-5 mt-5"><div className="flex flex-wrap items-center justify-between gap-3"><div><h3 className="font-bold">Maintenance intelligence context</h3><p className="text-xs muted mt-1">Read-only summary combining telemetry, open alerts, work orders and approved manuals</p></div><button className="btn-ghost text-xs" disabled={busy} onClick={load}>Refresh context</button></div>{maintenanceContext?<><div className="grid sm:grid-cols-3 gap-3 mt-4"><MiniStat label="Latest sensor values" value={maintenanceContext.latest_readings?.filter((x:any)=>x.value!==null).length||0} icon={<Activity/>}/><MiniStat label="Open anomaly alerts" value={maintenanceContext.open_anomalies?.length||0} icon={<AlertTriangle/>}/><MiniStat label="Approved manuals" value={maintenanceContext.approved_manuals?.length||0} icon={<BookOpen/>}/></div><div className="grid lg:grid-cols-2 gap-4 mt-4"><div><h4 className="text-xs font-semibold text-slate-300 mb-2">Latest readings</h4>{maintenanceContext.latest_readings?.length?maintenanceContext.latest_readings.map((item:any)=><div key={item.sensor_code} className="flex justify-between gap-3 py-2 border-b border-slate-800 text-xs"><span>{item.sensor_code} · {titleCase(item.measurement_type)}</span><span className="text-slate-300">{item.value===null?"No reading":item.value+" "+item.unit}<span className="block text-[10px] muted">{item.recorded_at?fmt(item.recorded_at):"—"} · source: {item.source||"—"}</span></span></div>):<p className="text-xs muted">No sensor readings available.</p>}<h4 className="text-xs font-semibold text-slate-300 mt-4 mb-2">Open anomaly alerts</h4>{maintenanceContext.open_anomalies?.length?maintenanceContext.open_anomalies.map((item:any)=><div key={item.id} className="py-2 border-b border-slate-800 text-xs"><div className="flex justify-between gap-2"><b>{item.sensor_code} · {titleCase(item.severity)}</b><Status value={item.status}/></div><p className="muted mt-1">Observed {item.observed_value} {item.unit} · {fmt(item.detected_at)} · triage: {item.triage_status||"not reviewed"}</p>{item.triage_recommendation&&<details className="mt-2"><summary className="cursor-pointer text-teal-300">View review recommendation</summary><p className="text-xs muted mt-2 whitespace-pre-wrap">{item.triage_recommendation}</p></details>}</div>):<p className="text-xs muted">No unresolved anomaly alerts.</p>}</div><div><h4 className="text-xs font-semibold text-slate-300 mb-2">Recent work orders</h4>{maintenanceContext.recent_work_orders?.length?maintenanceContext.recent_work_orders.map((item:any)=><div key={item.id} className="py-2 border-b border-slate-800 text-xs"><b>{item.title}</b><div className="flex gap-2 mt-1"><Status value={item.priority}/><Status value={item.status}/></div>{item.due_at&&<div className="text-[10px] muted mt-1">Due {fmt(item.due_at)}</div>}</div>):<p className="text-xs muted">No work orders recorded.</p>}<h4 className="text-xs font-semibold text-slate-300 mt-4 mb-2">Approved maintenance manuals</h4>{maintenanceContext.approved_manuals?.length?maintenanceContext.approved_manuals.map((item:any)=><div key={item.document_id} className="py-2 border-b border-slate-800 text-xs"><b>{item.title||item.filename}</b><div className="muted mt-1">v{item.version} · {item.source_authority} · {item.equipment_code||"Factory-wide"}</div><button className="btn-ghost text-xs mt-2" disabled={busy} onClick={()=>downloadContextManual(item)}>Download approved original</button></div>):<p className="text-xs muted">No approved manuals in scope.</p>}</div></div><p className="text-[10px] text-amber-300/80 mt-4">{maintenanceContext.note}</p></>:<p className="text-xs muted mt-3">Maintenance context is not available yet.</p>}</div><div className="panel p-5 mt-5"><div className="flex flex-wrap justify-between gap-3 items-start"><div><h3 className="font-bold">Downtime log</h3><p className="text-xs muted mt-1">Record confirmed downtime and close the event when the asset is restored.</p></div><div className="flex flex-wrap gap-2"><select className="field text-xs" value={downtimeCategory} onChange={e=>setDowntimeCategory(e.target.value)}><option value="unplanned maintenance">Unplanned maintenance</option><option value="mechanical failure">Mechanical failure</option><option value="electrical failure">Electrical failure</option><option value="inspection">Inspection</option><option value="planned maintenance">Planned maintenance</option><option value="other">Other</option></select><button className="btn-primary text-xs" disabled={busy||downtime.some(d=>d.status==="open")} onClick={startDowntime}>Start downtime now</button></div></div><input className="field mt-3 text-sm" placeholder="Optional reason / notes" value={downtimeDescription} onChange={e=>setDowntimeDescription(e.target.value)}/><div className="mt-4 divide-y divide-slate-800">{downtime.map(d=><div key={d.id} className="py-3 flex flex-wrap items-center justify-between gap-3"><div><div className="font-semibold text-sm">{titleCase(d.category)}</div><div className="text-xs muted">{fmt(d.started_at)} → {d.restored_at?fmt(d.restored_at):"Still open"}</div>{d.description&&<p className="text-xs text-slate-400 mt-1">{d.description}</p>}</div><div className="flex items-center gap-3"><Status value={d.status}/>{d.status==="open"&&<button className="text-xs text-teal-300" disabled={busy} onClick={()=>restoreDowntime(d.id)}>Mark restored</button>}</div></div>)}{downtime.length===0&&<p className="text-sm muted py-4">No downtime events recorded for this asset.</p>}</div></div>{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}</section>;
}
function AnomaliesPage({equipment,anomalies,refresh,canManage}:{equipment:Equipment[];anomalies:any[];refresh:()=>void;canManage:boolean}) {
 const [busy,setBusy]=useState<string|null>(null); const [message,setMessage]=useState("");
 async function run(id:string,action:"analyze"|"triage"|"approve"|"dismiss"){
  setBusy(id);setMessage("");
  const urls={analyze:"/equipment/"+id+"/anomalies/analyze",triage:"/anomalies/"+id+"/triage",approve:"/anomalies/"+id+"/create-work-order",dismiss:"/anomalies/"+id+"/dismiss-triage"};
  try{
   const result=await api<any>(urls[action],{method:"POST",...(action==="approve"?{body:JSON.stringify({})}:{})});
   if(action==="analyze")setMessage("Analysis complete: "+result.readings_examined+" readings checked, "+result.new_anomalies+" new anomaly events.");
   if(action==="triage")setMessage("Recommendation drafted. Review it before approving a work order.");
   if(action==="approve")setMessage(result.created===false?"This anomaly already has a linked work order.":"Work order created: "+result.work_order_id);
   if(action==="dismiss")setMessage("Triage dismissed.");
   await refresh();
  }catch(e){setMessage(e instanceof Error?e.message:"Action failed.");}
  finally{setBusy(null);}
 }
 return <section><PageHeading eyebrow="CONDITION MONITORING" title="Anomaly alerts" description="Review statistical outliers and route verified maintenance concerns into the work-order process."/><div className="panel p-4 mt-5"><div className="flex flex-wrap gap-3 items-center justify-between"><p className="text-sm muted">Run a rolling-baseline analysis for an asset. Analysis requires enough historical readings.</p><div className="flex flex-wrap gap-2">{equipment.map(e=><button key={e.id} className="btn-ghost text-xs" disabled={!!busy} onClick={()=>run(e.id,"analyze")}>{busy===e.id?"Analyzing…":"Analyze "+e.equipment_code}</button>)}</div></div>{message&&<p className="text-xs text-teal-300 mt-3">{message}</p>}</div>
 <div className="panel p-4 mt-5 overflow-x-auto"><table className="w-full min-w-[1040px] text-sm text-left"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Detected</th><th className="pb-3">Equipment / Sensor</th><th className="pb-3">Observed</th><th className="pb-3">Robust score</th><th className="pb-3">Severity</th><th className="pb-3">Alert</th><th className="pb-3">Triage</th><th>Review actions</th></tr></thead><tbody>{anomalies.map(a=><tr className="table-row" key={a.id}><td className="py-4 text-xs text-slate-400">{fmt(a.detected_at)}</td><td><b>{a.equipment_name}</b><div className="text-xs muted">{a.sensor_code} · {titleCase(a.measurement_type)}</div></td><td>{Number(a.observed_value).toFixed(2)}</td><td>{Number(a.robust_z_score).toFixed(2)}</td><td><Status value={a.severity}/></td><td><Status value={a.status}/></td><td><Status value={a.triage_status||"not_reviewed"}/>{a.triage_priority&&<div className="text-xs muted mt-1">Suggested: {a.triage_priority}</div>}</td><td className="min-w-[270px]"><div className="flex flex-wrap gap-2">{canManage&&a.triage_status!=="work_order_created"&&a.triage_status!=="dismissed"&&<button className="text-xs text-teal-300" disabled={!!busy} onClick={()=>run(a.id,"triage")}>{a.triage_status==="pending_review"?"Refresh draft":"Draft recommendation"}</button>}{canManage&&a.triage_status==="pending_review"&&<><button className="text-xs text-emerald-300" disabled={!!busy} onClick={()=>run(a.id,"approve")}>Approve work order</button><button className="text-xs text-rose-300" disabled={!!busy} onClick={()=>run(a.id,"dismiss")}>Dismiss</button></>}</div>{a.work_order_id&&<div className="text-xs muted mt-1">Work order: {a.work_order_id.slice(0,8)}</div>}{a.triage_recommendation&&<details className="mt-2 max-w-sm"><summary className="text-xs text-slate-400 cursor-pointer">View review recommendation</summary><p className="text-xs muted mt-2 whitespace-normal">{a.triage_recommendation}</p></details>}</td></tr>)}</tbody></table>{anomalies.length===0&&<Empty icon={<AlertTriangle/>} title="No anomaly events yet" text="Upload sensor readings and run an analysis to review outliers."/>}</div><p className="text-xs muted mt-3">Anomaly events are statistical outliers, not confirmed equipment failures. Recommendations require human review; approving one creates a maintenance record only and never controls machinery.</p></section>;
}
function PreventivePage({equipment,plans,refresh}:{equipment:Equipment[];plans:any[];refresh:()=>void}) {
 const [show,setShow]=useState(false);const [busy,setBusy]=useState(false);const [error,setError]=useState("");
 const [form,setForm]=useState({equipment_id:"",name:"",priority:"medium",interval_days:"30",next_due_at:"",checklist:"Inspect guards\nCheck vibration\nCheck lubrication"});
 async function create(e:React.FormEvent){e.preventDefault();setBusy(true);setError("");try{await api("/maintenance-plans",{method:"POST",body:JSON.stringify({equipment_id:form.equipment_id,name:form.name,priority:form.priority,interval_days:Number(form.interval_days),next_due_at:new Date(form.next_due_at).toISOString(),checklist:form.checklist.split("\n").map(x=>x.trim()).filter(Boolean)})});setShow(false);await refresh();}catch(e){setError(e instanceof Error?e.message:"Unable to create plan.");}finally{setBusy(false);}}
 async function toggle(plan:any){setBusy(true);setError("");try{await api("/maintenance-plans/"+plan.id,{method:"PATCH",body:JSON.stringify({is_active:!plan.is_active})});await refresh();}catch(e){setError(e instanceof Error?e.message:"Unable to update plan.");}finally{setBusy(false);}}
 return <section><PageHeading eyebrow="RELIABILITY PROGRAM" title="Preventive maintenance" description="Schedule recurring calendar or runtime-based maintenance." action={<button className="btn-primary flex items-center gap-2" onClick={()=>setShow(!show)}><Plus size={16}/>New plan</button>}/>{show&&<form onSubmit={create} className="panel p-5 mt-5 grid md:grid-cols-2 gap-3"><label className="text-xs text-slate-400">Equipment<select className="field mt-2" required value={form.equipment_id} onChange={e=>setForm({...form,equipment_id:e.target.value})}><option value="">Select asset</option>{equipment.map(e=><option key={e.id} value={e.id}>{e.equipment_code} — {e.name}</option>)}</select></label><label className="text-xs text-slate-400">Plan name<input className="field mt-2" required minLength={3} value={form.name} onChange={e=>setForm({...form,name:e.target.value})} placeholder="Monthly motor inspection"/></label><label className="text-xs text-slate-400">Interval (days)<input className="field mt-2" type="number" min="1" max="3650" required value={form.interval_days} onChange={e=>setForm({...form,interval_days:e.target.value})}/></label><label className="text-xs text-slate-400">First due date and time<input className="field mt-2" type="datetime-local" required value={form.next_due_at} onChange={e=>setForm({...form,next_due_at:e.target.value})}/></label><label className="text-xs text-slate-400">Priority<select className="field mt-2" value={form.priority} onChange={e=>setForm({...form,priority:e.target.value})}>{["low","medium","high","critical"].map(x=><option key={x}>{x}</option>)}</select></label><label className="text-xs text-slate-400 md:col-span-2">Checklist · one item per line<textarea className="field mt-2" rows={4} value={form.checklist} onChange={e=>setForm({...form,checklist:e.target.value})}/></label><div className="md:col-span-2 flex justify-end gap-2"><button type="button" className="btn-ghost" onClick={()=>setShow(false)}>Cancel</button><button className="btn-primary" disabled={busy}>{busy?"Saving…":"Create plan"}</button></div></form>}{error&&<p className="text-sm text-rose-300 mt-3">{error}</p>}<div className="grid md:grid-cols-3 gap-4 mt-5"><MiniStat label="Total plans" value={plans.length} icon={<ClipboardList/>}/><MiniStat label="Active plans" value={plans.filter(p=>p.is_active).length} icon={<CheckCircle2/>}/><MiniStat label="Inactive plans" value={plans.filter(p=>!p.is_active).length} icon={<Settings/>}/></div><div className="panel p-4 mt-5 overflow-x-auto"><table className="w-full min-w-[700px] text-sm text-left"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Plan</th><th className="pb-3">Asset</th><th className="pb-3">Schedule</th><th className="pb-3">Priority</th><th className="pb-3">Status</th><th/></tr></thead><tbody>{plans.map(p=><tr className="table-row" key={p.id}><td className="py-4"><b>{p.name}</b><div className="text-xs muted">{p.checklist?.length||0} checklist items</div></td><td>{equipment.find(e=>e.id===p.equipment_id)?.name||p.equipment_id.slice(0,8)}</td><td className="text-xs text-slate-400">{p.interval_days?"Every "+p.interval_days+" days":"Every "+p.interval_runtime_hours+" runtime hours"}<div>Next: {fmt(p.next_due_at)}</div></td><td><Status value={p.priority}/></td><td><Status value={p.is_active?"active":"inactive"}/></td><td><button className="text-xs text-teal-300" disabled={busy} onClick={()=>toggle(p)}>{p.is_active?"Pause":"Activate"}</button></td></tr>)}</tbody></table>{plans.length===0&&<Empty icon={<Wrench/>} title="No preventive plans" text="Create a recurring inspection or maintenance schedule."/>}</div></section>;
}
function PageHeading({eyebrow,title,description,action}:{eyebrow:string;title:string;description:string;action?:React.ReactNode}){return <div className="flex flex-wrap items-end justify-between gap-4"><div><div className="text-[10px] font-bold tracking-[.2em] text-teal-300 mb-2">{eyebrow}</div><h2 className="text-2xl font-extrabold" style={{fontFamily:"Manrope"}}>{title}</h2><p className="text-sm muted mt-1">{description}</p></div>{action}</div>}
function MiniStat({label,value,icon}:{label:string;value:string|number;icon:React.ReactNode}){return <div className="panel p-4"><div className="flex justify-between text-slate-500">{label}<span className="text-teal-300">{icon}</span></div><div className="text-2xl font-bold mt-3">{value}</div></div>}
function OverviewPage({overview,equipment,orders,notifications,setPage,refresh}:{overview:Overview|null;equipment:Equipment[];orders:WorkOrder[];notifications:Notification[];setPage:(p:NavKey)=>void;refresh:()=>void}){
 const stats=[{label:"Registered assets",value:equipment.length,sub:"Motors & pumps",icon:<Cpu/>,color:"text-sky-300"},{label:"Open work orders",value:orders.filter(o=>!["completed","cancelled"].includes(o.status)).length,sub:"Awaiting maintenance",icon:<Wrench/>,color:"text-amber-300"},{label:"Anomaly events",value:overview?.anomaly_events??0,sub:"Statistical outliers",icon:<Activity/>,color:"text-rose-300"},{label:"Downtime (30d)",value:`${overview?.downtime_hours??0}h`,sub:`${overview?.downtime_events??0} recorded events`,icon:<Zap/>,color:"text-teal-300"}];
 const chart=useMemo(()=>[{day:"Mon",v:18},{day:"Tue",v:24},{day:"Wed",v:17},{day:"Thu",v:31},{day:"Fri",v:22},{day:"Sat",v:28},{day:"Sun",v:20}],[]);
 return <><div className="flex flex-wrap justify-between items-end gap-3 mb-6"><div><div className="text-[10px] font-bold tracking-[.2em] text-teal-300 mb-2">LIVE FACTORY PULSE</div><h2 className="text-2xl font-extrabold" style={{fontFamily:"Manrope"}}>Good to see you.</h2><p className="text-sm muted mt-1">Here’s what’s happening across your equipment today.</p></div><button className="btn-ghost text-sm flex items-center gap-2" onClick={refresh}><Activity size={15}/>Refresh data</button></div>
 <div className="grid sm:grid-cols-2 xl:grid-cols-4 gap-4">{stats.map(s=><div className="panel p-5" key={s.label}><div className="flex items-center justify-between"><span className="text-sm muted">{s.label}</span><span className={s.color}>{s.icon}</span></div><div className="text-3xl font-extrabold mt-4" style={{fontFamily:"Manrope"}}>{s.value}</div><div className="text-xs text-slate-500 mt-2">{s.sub}</div></div>)}</div>
 <div className="grid xl:grid-cols-[1.6fr_1fr] gap-4 mt-5"><div className="panel p-5"><div className="flex justify-between items-center"><div><h3 className="font-bold">Equipment activity</h3><p className="text-xs muted mt-1">Illustrative weekly activity · not live sensor data</p></div><span className="pill bg-slate-700/60 text-slate-300">SAMPLE VIEW</span></div><div className="h-64 mt-4"><ResponsiveContainer width="100%" height="100%"><AreaChart data={chart}><defs><linearGradient id="activityFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#2dd4bf" stopOpacity={.3}/><stop offset="100%" stopColor="#2dd4bf" stopOpacity={0}/></linearGradient></defs><CartesianGrid stroke="#243447" strokeDasharray="3 3" vertical={false}/><XAxis dataKey="day" stroke="#64748b" tickLine={false} axisLine={false}/><YAxis stroke="#64748b" tickLine={false} axisLine={false}/><Tooltip contentStyle={{background:"#0b1523",border:"1px solid #294057",borderRadius:10}}/><Area type="monotone" dataKey="v" name="Activity index" stroke="#2dd4bf" strokeWidth={2} fill="url(#activityFill)"/></AreaChart></ResponsiveContainer></div></div>
 <div className="panel p-5"><div className="flex justify-between items-center mb-4"><h3 className="font-bold">Asset health snapshot</h3><button className="text-xs text-teal-300" onClick={()=>setPage("equipment")}>View all</button></div>{equipment.length===0?<Empty icon={<Boxes/>} title="No equipment yet" text="Register your first motor or pump to get started."/>:<div className="space-y-4">{equipment.slice(0,5).map(e=><div key={e.id} className="flex items-center gap-3"><div className="w-9 h-9 rounded-lg bg-sky-400/10 text-sky-300 grid place-items-center"><Gauge size={17}/></div><div className="flex-1 min-w-0"><div className="text-sm font-semibold truncate">{e.name}</div><div className="text-xs muted">{e.equipment_code} · {titleCase(e.equipment_type)}</div></div><span className="pill bg-emerald-400/10 text-emerald-300">{titleCase(e.status)}</span></div>)}</div>}</div></div>
 <div className="grid xl:grid-cols-2 gap-4 mt-5"><div className="panel p-5"><div className="flex justify-between items-center mb-4"><h3 className="font-bold">Recent work orders</h3><button className="text-xs text-teal-300" onClick={()=>setPage("work-orders")}>View all</button></div><WorkOrderTable orders={orders.slice(0,5)}/></div><div className="panel p-5"><div className="flex justify-between items-center mb-4"><h3 className="font-bold">Recent notifications</h3><button className="text-xs text-teal-300" onClick={()=>setPage("notifications")}>View all</button></div>{notifications.slice(0,4).map(n=><div className="py-3 border-b border-slate-800 last:border-0" key={n.id}><div className="text-sm font-semibold">{n.title}</div><div className="text-xs muted mt-1 line-clamp-2">{n.message}</div></div>)}{notifications.length===0&&<p className="muted text-sm">No notifications yet.</p>}</div></div>
 <p className="text-[11px] text-slate-600 mt-5">Anomaly events are statistical outliers, not confirmed failures. The activity chart is sample UI data; metrics above are loaded from your API.</p></>;
}
function Empty({icon,title,text}:{icon:React.ReactNode;title:string;text:string}){return <div className="py-10 text-center"><div className="text-slate-600 flex justify-center mb-3">{icon}</div><div className="font-semibold text-sm">{title}</div><p className="muted text-xs mt-1">{text}</p></div>}
function Status({value}:{value:string}){const cls=value==="critical"||value==="high"||value==="open"?"bg-rose-400/10 text-rose-300":value==="completed"||value==="active"?"bg-emerald-400/10 text-emerald-300":value==="in_progress"?"bg-sky-400/10 text-sky-300":"bg-amber-400/10 text-amber-300";return <span className={`pill ${cls}`}>{titleCase(value)}</span>}
function EquipmentTable({items,onSelect}:{items:Equipment[];onSelect?:(item:Equipment)=>void}){return <div className="overflow-x-auto"><table className="w-full text-sm text-left min-w-[650px]"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Asset</th><th className="pb-3">Type</th><th className="pb-3">Manufacturer</th><th className="pb-3">Location</th><th className="pb-3">Status</th></tr></thead><tbody>{items.map(e=><tr className="table-row" key={e.id}><td className="py-4"><button className="font-semibold text-left hover:text-teal-300" onClick={()=>onSelect?.(e)}>{e.name}</button><div className="text-xs muted">{e.equipment_code}</div></td><td>{titleCase(e.equipment_type)}</td><td className="text-slate-400">{e.manufacturer||"—"}</td><td className="text-slate-400">{e.location||"—"}</td><td><Status value={e.status}/></td></tr>)}</tbody></table>{items.length===0&&<Empty icon={<Cpu/>} title="No matching equipment" text="Try another search or add an asset."/>}</div>}
function WorkOrderTable({orders,onSelect}:{orders:WorkOrder[];onSelect?:(order:WorkOrder)=>void}){return <div className="overflow-x-auto"><table className="w-full text-sm text-left min-w-[720px]"><thead className="text-[11px] text-slate-500 uppercase"><tr><th className="pb-3">Work order</th><th className="pb-3">Priority</th><th className="pb-3">Status</th><th className="pb-3">Due date</th><th className="pb-3">SLA</th><th/></tr></thead><tbody>{orders.map(o=><tr className="table-row" key={o.id}><td className="py-4"><button className="font-semibold text-left hover:text-teal-300" onClick={()=>onSelect?.(o)}>{o.title}</button><div className="text-[11px] muted">{o.id.slice(0,8).toUpperCase()}</div></td><td><Status value={o.priority}/></td><td><Status value={o.status}/></td><td className="text-xs text-slate-400">{fmt(o.due_at)}</td><td><Status value={o.resolution_sla_status||"pending"}/></td><td><button className="text-xs text-teal-300" onClick={()=>onSelect?.(o)}>Open →</button></td></tr>)}</tbody></table>{orders.length===0&&<Empty icon={<ClipboardList/>} title="No work orders" text="Create a work order when maintenance is needed."/>}</div>}
function CreateModal({kind,equipment,onClose,onCreated}:{kind:"equipment"|"work-order";equipment:Equipment[];onClose:()=>void;onCreated:()=>void}){
 const [form,setForm]=useState({equipment_code:"",name:"",equipment_type:"electric_motor",manufacturer:"",model_number:"",location:"",title:"",description:"",priority:"medium",equipment_id:""});
 const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 const change=(key:string,value:string)=>setForm(f=>({...f,[key]:value}));
 async function submit(e:React.FormEvent){e.preventDefault();setBusy(true);setError("");try{if(kind==="equipment")await api("/equipment",{method:"POST",body:JSON.stringify({equipment_code:form.equipment_code,name:form.name,equipment_type:form.equipment_type,manufacturer:form.manufacturer||null,model_number:form.model_number||null,location:form.location||null})});else await api("/work-orders",{method:"POST",body:JSON.stringify({equipment_id:form.equipment_id,title:form.title,description:form.description||null,priority:form.priority})});onClose();onCreated();}catch(err){setError(err instanceof Error?err.message:"Unable to save.");}finally{setBusy(false);}}
 return <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm grid place-items-center p-4"><form onSubmit={submit} className="panel w-full max-w-lg p-6 max-h-[90vh] overflow-y-auto scrollbar"><div className="flex justify-between items-center mb-5"><div><div className="text-[10px] text-teal-300 tracking-[.2em] font-bold">{kind==="equipment"?"ASSET REGISTER":"MAINTENANCE"}</div><h3 className="text-xl font-bold mt-1">{kind==="equipment"?"Add equipment":"Create work order"}</h3></div><button type="button" className="btn-ghost p-2" onClick={onClose}><X size={17}/></button></div>
 {kind==="equipment"?<div className="grid sm:grid-cols-2 gap-3">{[["equipment_code","Equipment code"],["name","Equipment name"],["manufacturer","Manufacturer"],["model_number","Model number"],["location","Location"]].map(([k,l])=><label key={k} className="text-xs text-slate-400">{l}<input className="field mt-2" required={["equipment_code","name"].includes(k)} value={(form as any)[k]} onChange={e=>change(k,e.target.value)}/></label>)}<label className="text-xs text-slate-400">Equipment type<select className="field mt-2" value={form.equipment_type} onChange={e=>change("equipment_type",e.target.value)}><option value="electric_motor">Electric motor</option><option value="pump">Pump</option></select></label></div>:<div className="space-y-3"><label className="block text-xs text-slate-400">Equipment<select className="field mt-2" required value={form.equipment_id} onChange={e=>change("equipment_id",e.target.value)}><option value="">Select equipment</option>{equipment.map(x=><option key={x.id} value={x.id}>{x.equipment_code} — {x.name}</option>)}</select></label><label className="block text-xs text-slate-400">Title<input className="field mt-2" required minLength={3} value={form.title} onChange={e=>change("title",e.target.value)}/></label><label className="block text-xs text-slate-400">Description<textarea className="field mt-2" rows={3} value={form.description} onChange={e=>change("description",e.target.value)}/></label><label className="block text-xs text-slate-400">Priority<select className="field mt-2" value={form.priority} onChange={e=>change("priority",e.target.value)}>{["low","medium","high","critical"].map(x=><option key={x}>{x}</option>)}</select></label></div>}
 {error&&<p className="text-sm text-rose-300 mt-4">{error}</p>}<div className="flex justify-end gap-2 mt-6"><button type="button" className="btn-ghost" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy}>{busy?"Saving…":"Save"}</button></div></form></div>;
}
function KnowledgePage({refresh,canManage}:{refresh:()=>void;canManage:boolean}){
 const [docs,setDocs]=useState<any[]>([]);
 const [isFactoryAdmin,setIsFactoryAdmin]=useState(false);
 const [equipment,setEquipment]=useState<Equipment[]>([]);
 const [selectedEquipmentId,setSelectedEquipmentId]=useState("");
 const [question,setQuestion]=useState("");
 const [includeUnapproved,setIncludeUnapproved]=useState(false);
 const [answer,setAnswer]=useState<any>(null);
 const [file,setFile]=useState<File|null>(null);
 const [documentTitle,setDocumentTitle]=useState("");
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState("");
 const [notice,setNotice]=useState("");
 const [pendingJobs,setPendingJobs]=useState<string[]>([]);
 const [jobStatus,setJobStatus]=useState<Record<string,any>>({});
 const [versions,setVersions]=useState<Record<string,any[]>>({});
 const [expandedVersions,setExpandedVersions]=useState<string[]>([]);
 const [revisionFiles,setRevisionFiles]=useState<Record<string,File|null>>({});
 const [evaluation,setEvaluation]=useState<any>(null);
 const [evaluationBusy,setEvaluationBusy]=useState(false);
 const [evaluationError,setEvaluationError]=useState("");
 const [governance,setGovernance]=useState<any>(null);
 const [governanceError,setGovernanceError]=useState("");
 async function loadGovernance(){
  setGovernanceError("");
  try{setGovernance(await api<any>("/knowledge/governance/summary"));}
  catch(e){setGovernanceError(e instanceof Error?e.message:"Unable to load governance summary.");}
 }
 async function load(){try{setDocs(await api<any[]>("/knowledge/documents"));await loadGovernance();}catch(e){setError(e instanceof Error?e.message:"Unable to load documents.");}}
 useEffect(()=>{load();api<Equipment[]>("/equipment").then(setEquipment).catch(()=>setEquipment([]));api<any>("/auth/me").then(me=>setIsFactoryAdmin(me.role==="factory_admin")).catch(()=>setIsFactoryAdmin(false));},[]);
 const selectedEquipment=equipment.find(item=>item.id===selectedEquipmentId);
 async function runEvaluation(){
  setEvaluationBusy(true);setEvaluationError("");
  try{setEvaluation(await api<any>("/knowledge/evaluation/local"));}
  catch(e){setEvaluationError(e instanceof Error?e.message:"Unable to run local retrieval evaluation.");}
  finally{setEvaluationBusy(false);}
 }
 async function checkJobs(){
  if(!pendingJobs.length)return;
  setBusy(true);setError("");
  try{
   const results=await Promise.all(pendingJobs.map(async id=>({id,...await api<any>("/knowledge/ingestion-jobs/"+id)})));
   const updates:Record<string,any>={...jobStatus};
   for(const item of results)updates[item.id]=item;
   setJobStatus(updates);
   const remaining=results.filter(x=>["queued","processing"].includes(x.status)).map(x=>x.id);
   setPendingJobs(remaining);
   if(results.some(x=>x.status==="succeeded")){setNotice("Document processing completed. Your manual is available in the library.");await load();refresh();}
   const failed=results.filter(x=>x.status==="failed");
   if(failed.length)setError(failed.map(x=>x.error||"Document processing failed.").join(" · "));
  }catch(e){setError(e instanceof Error?e.message:"Unable to check ingestion status.");}
  finally{setBusy(false);}
 }
 async function upload(){
  if(!file)return;
  const extension=file.name.split(".").pop()?.toLowerCase();
  if(!["pdf","txt","md"].includes(extension||"")){setError("Choose a PDF, TXT, or Markdown file.");return;}
  if(file.size===0){setError("The selected file is empty.");return;}
  setBusy(true);setError("");setNotice("");
  try{
   const data=new FormData();data.append("file",file);
   if(documentTitle.trim())data.append("title",documentTitle.trim());
   if(selectedEquipment){data.append("equipment_type",selectedEquipment.equipment_type);data.append("equipment_code",selectedEquipment.equipment_code);}
   const result=await api<any>("/knowledge/documents",{method:"POST",body:data});
   setFile(null);setDocumentTitle("");
   if(result.job_id){
    setPendingJobs(current=>current.includes(result.job_id)?current:[...current,result.job_id]);
    setJobStatus(current=>({...current,[result.job_id]:{status:result.status,document_id:result.document_id}}));
    setNotice(result.duplicate?"This file is already queued or processing. Its existing job has been added to the status tracker.":"Upload accepted. Check processing status to see when it becomes available.");
   }else{
    setNotice(result.duplicate?"This exact file is already in your library; no duplicate was created.":"Document is already processed.");
    await load();
   }
  }catch(e){setError(e instanceof Error?e.message:"Upload failed.");}
  finally{setBusy(false);}
 }
 async function toggleVersions(doc:any){
  const open=expandedVersions.includes(doc.id);
  if(open){setExpandedVersions(current=>current.filter(id=>id!==doc.id));return;}
  setBusy(true);setError("");
  try{
   const result=await api<any[]>("/knowledge/documents/"+doc.id+"/versions");
   setVersions(current=>({...current,[doc.id]:result}));
   setExpandedVersions(current=>[...current,doc.id]);
  }catch(e){setError(e instanceof Error?e.message:"Unable to load document versions.");}
  finally{setBusy(false);}
 }
 async function reviewDocument(doc:any,status:"approved"|"archived"){
  const note=window.prompt(status==="approved"?"Optional approval note:":"Optional archive reason:");
  if(note===null)return;
  setBusy(true);setError("");setNotice("");
  try{
   const data=new FormData();data.append("status",status);if(note.trim())data.append("note",note.trim());
   await api<any>("/knowledge/documents/"+doc.id+"/review",{method:"POST",body:data});
   setNotice(status==="approved"?"Manual approved for factory knowledge use.":"Manual archived.");
   await load();refresh();
  }catch(e){setError(e instanceof Error?e.message:"Unable to update document review status.");}
  finally{setBusy(false);}
 }

 async function classifySource(doc:any){
  const allowed="manufacturer, site_approved, internal_reference, unknown";
  const authority=window.prompt("Set human-verified source classification:\\n"+allowed,doc.source_authority||"unknown");
  if(authority===null)return;
  const normalized=authority.trim();
  if(!["manufacturer","site_approved","internal_reference","unknown"].includes(normalized)){setError("Choose one of: "+allowed);return;}
  const note=window.prompt("Record why this classification is appropriate (required except for unknown):",doc.authority_note||"");
  if(note===null)return;
  setBusy(true);setError("");setNotice("");
  try{
   const data=new FormData();data.append("source_authority",normalized);if(note.trim())data.append("note",note.trim());
   await api<any>("/knowledge/documents/"+doc.id+"/authority",{method:"POST",body:data});
   setNotice("Source classification updated and recorded in the audit log. This label does not establish technical correctness.");
   await load();
  }catch(e){setError(e instanceof Error?e.message:"Unable to update source classification.");}
  finally{setBusy(false);}
 }
 async function uploadRevision(doc:any){
  const revision=revisionFiles[doc.id];
  if(!revision)return;
  const extension=revision.name.split(".").pop()?.toLowerCase();
  if(!["pdf","txt","md"].includes(extension||"")){setError("Choose a PDF, TXT, or Markdown revision.");return;}
  if(revision.size===0){setError("The selected revision file is empty.");return;}
  setBusy(true);setError("");setNotice("");
  try{
   const data=new FormData();data.append("file",revision);data.append("title",doc.title||"");
   const result=await api<any>("/knowledge/documents/"+doc.id+"/versions",{method:"POST",body:data});
   setRevisionFiles(current=>({...current,[doc.id]:null}));
   if(result.job_id){
    setPendingJobs(current=>current.includes(result.job_id)?current:[...current,result.job_id]);
    setJobStatus(current=>({...current,[result.job_id]:{status:result.status,document_id:result.document_id}}));
    setNotice("New revision accepted. The current manual remains available until processing finishes.");
   }else{setNotice("Revision upload completed.");await load();}
   const history=await api<any[]>("/knowledge/documents/"+doc.id+"/versions");
   setVersions(current=>({...current,[doc.id]:history}));
   setExpandedVersions(current=>current.includes(doc.id)?current:[...current,doc.id]);
  }catch(e){setError(e instanceof Error?e.message:"Unable to upload document revision.");}
  finally{setBusy(false);}
 }
 async function download(doc:any){
  setBusy(true);setError("");
  try{
   const base=(import.meta.env.VITE_API_URL||"http://localhost:8000/api/v1").replace(/\/$/,"");
   const response=await fetch(base+"/knowledge/documents/"+doc.id+"/download",{headers:{Authorization:"Bearer "+(getToken()||"")}});
   if(!response.ok){const payload=await response.json().catch(()=>({}));throw new Error(payload.detail||"Unable to download document.");}
   const blob=await response.blob();const url=URL.createObjectURL(blob);const anchor=document.createElement("a");
   anchor.href=url;anchor.download=doc.filename||"maintenance-document";document.body.appendChild(anchor);anchor.click();anchor.remove();URL.revokeObjectURL(url);
  }catch(e){setError(e instanceof Error?e.message:"Download failed.");}
  finally{setBusy(false);}
 }
 async function purgeVersion(parent:any,version:any){
  if(!window.confirm("Permanently delete archived/superseded version v"+version.version_number+" and its stored original? The audit event will remain. This cannot be undone."))return;
  setBusy(true);setError("");setNotice("");
  try{
   await api("/knowledge/documents/"+version.id,{method:"DELETE"});
   const history=await api<any[]>("/knowledge/documents/"+parent.id+"/versions");
   setVersions(current=>({...current,[parent.id]:history}));
   setNotice("Archived version permanently deleted; its audit record was retained.");
   await load();
  }catch(e){setError(e instanceof Error?e.message:"Unable to permanently delete this version.");}
  finally{setBusy(false);}
 }
 async function ask(){
  if(!question.trim())return;
  setBusy(true);setError("");setNotice("");setAnswer(null);
  try{const data=new FormData();data.append("question",question);data.append("include_unapproved",String(includeUnapproved));if(selectedEquipment){data.append("equipment_type",selectedEquipment.equipment_type);data.append("equipment_code",selectedEquipment.equipment_code);}const result=await api<any>("/knowledge/ask",{method:"POST",body:data});setAnswer(result);}
  catch(e){setError(e instanceof Error?e.message:"Unable to ask the assistant.");}
  finally{setBusy(false);}
 }
 return <section>
  <PageHeading eyebrow="MAINTENANCE INTELLIGENCE" title="Knowledge base" description="Manage factory manuals stored locally and ask questions grounded in their contents."/>
  <div className="panel p-5 mt-6">
   <div className="flex flex-wrap items-center justify-between gap-3">
    <div><h3 className="font-bold">Knowledge governance</h3><p className="text-xs muted mt-1">Factory-scoped document lifecycle overview. Counts include all versions unless labelled current.</p></div>
    <button className="btn-ghost text-xs" onClick={loadGovernance} disabled={busy}>Refresh overview</button>
   </div>
   {governanceError&&<p className="text-xs text-rose-300 mt-3">{governanceError}</p>}
   {governance&&<div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-5 gap-3 mt-4">
    {[
     ["Current manuals",governance.current_documents],
     ["Pending review",governance.pending_review],
     ["Approved versions",governance.approved],
     ["Archived versions",governance.archived],
     ["Superseded versions",governance.superseded],
    ].map(([label,value]:any)=><div key={label} className="rounded-lg bg-[#0b1523] p-3"><div className="text-[11px] muted">{label}</div><div className="text-xl font-bold mt-1">{value??0}</div></div>)}
   </div>}
   {governance?.review_required&&<p className="text-xs text-amber-300 mt-3">Review queue: {governance.pending_review} current document(s) need a factory administrator decision before standard RAG can use them.</p>}
   {governance&&!governance.review_required&&<p className="text-xs text-teal-300 mt-3">No current documents are waiting for approval.</p>}
   <p className="text-[10px] muted mt-2">These are workflow counts, not a measure of manual authenticity, technical correctness, or maintenance safety.</p>
  </div>

  <div className="panel p-5 mt-6">
   <div className="flex flex-wrap items-center justify-between gap-3">
    <div><h3 className="font-bold">Offline RAG quality check</h3><p className="text-xs muted mt-1">Runs a small, checked-in synthetic motor and pump benchmark. It does not evaluate your factory manuals.</p></div>
    <button className="btn-ghost text-xs" onClick={runEvaluation} disabled={evaluationBusy}>{evaluationBusy?"Evaluating…":evaluation?"Run again":"Run evaluation"}</button>
   </div>
   {evaluationError&&<p className="text-sm text-rose-300 mt-3">{evaluationError}</p>}
   {evaluation&&<div className="mt-4">
    <div className="text-xs text-slate-400 mb-3">{evaluation.benchmark} · top {evaluation.metrics.k} results · {evaluation.metrics.evaluated_queries} answerable queries · {evaluation.metrics.unanswerable_queries} unanswerable queries</div>
    <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">
     {[
      ["Precision@k",evaluation.metrics.precision_at_k,true],
      ["Recall@k",evaluation.metrics.recall_at_k,true],
      ["Mean reciprocal rank",evaluation.metrics.mean_reciprocal_rank,true],
      ["False-positive rate",evaluation.metrics.false_positive_rate_on_unanswerable,true],
      ["Correct abstention",evaluation.metrics.correct_abstention_rate,true],
      ["Unanswerable tests",evaluation.metrics.unanswerable_queries,false],
     ].map(([label,value,percent]:any)=><div key={label} className="rounded-lg bg-[#0b1523] p-3"><div className="text-[11px] muted">{label}</div><div className="text-xl font-bold text-teal-300 mt-1">{value===null||value===undefined?"—":percent?(Number(value)*100).toFixed(1)+"%":value}</div></div>)}
    </div>
    <p className="text-[11px] text-amber-300/80 mt-3">{evaluation.metrics.note} These scores are fixture checks, not validated industrial accuracy or a guarantee that the assistant will detect every irrelevant query.</p>
   </div>}
  </div>
  <div className="grid xl:grid-cols-2 gap-5 mt-6">
   <div className="panel p-5">
    <div className="flex items-center justify-between gap-3"><h3 className="font-bold flex gap-2 items-center"><BookOpen size={17} className="text-teal-300"/>Equipment documents</h3><button className="btn-ghost text-xs" onClick={load} disabled={busy}>Refresh library</button></div>
    <p className="text-xs muted mt-1">PDF, TXT or Markdown · stored in your local persistent volume · no cloud storage charges</p>
    {canManage&&<div className="mt-4 space-y-2">
     <input type="file" accept=".pdf,.txt,.md" className="field w-full text-xs" onChange={e=>{const chosen=e.target.files?.[0]||null;setFile(chosen);if(chosen)setDocumentTitle(chosen.name.split(".").slice(0,-1).join(".")||chosen.name);}}/>
     <input type="text" maxLength={240} className="field w-full text-sm" placeholder="Document title (optional)" value={documentTitle} onChange={e=>setDocumentTitle(e.target.value)}/>
     <div className="flex justify-end"><button className="btn-primary" disabled={!file||busy} onClick={upload}>Upload manual</button></div>
    </div>}
    {pendingJobs.length>0&&<div className="mt-4 rounded-lg border border-amber-400/20 bg-amber-400/5 p-3"><div className="text-sm font-semibold">Documents processing</div><p className="text-xs muted mt-1">{pendingJobs.length} ingestion job(s) are still queued or running.</p><button className="btn-ghost text-xs mt-2" disabled={busy} onClick={checkJobs}>{busy?"Checking…":"Check processing status"}</button>{Object.entries(jobStatus).map(([id,status]:[string,any])=><div key={id} className="text-xs muted mt-2">{id.slice(0,8)} · {status.status}{status.attempts!==undefined?" · attempts "+status.attempts:""}{status.error?" · "+status.error:""}</div>)}</div>}
    {docs.length===0?<Empty icon={<BookOpen/>} title="No manuals uploaded" text="Upload OEM manuals and maintenance procedures to build your factory knowledge base."/>:<div className="mt-5 space-y-3">{docs.map(d=><div key={d.id} className="flex flex-wrap items-center gap-3 border-b border-slate-800 pb-3"><div className="bg-sky-400/10 text-sky-300 p-2 rounded-lg"><BookOpen size={16}/></div><div className="min-w-0 flex-1"><div className="text-sm font-semibold truncate">{d.title}</div><div className="text-xs muted">{d.filename} · v{d.version_number} · {d.chunks_created} chunks</div><div className="text-[11px] text-slate-500 mt-1">{d.equipment_code||d.equipment_type||"Factory-wide"} · {fmt(d.uploaded_at)}</div><div className="text-[11px] text-slate-400 mt-1">Source classification: {d.source_authority||"unknown"}{d.authority_note?" · "+d.authority_note:""}</div>{d.extraction_diagnostics&&<details className="mt-2 text-[11px] text-slate-400"><summary className="cursor-pointer">Extraction report · {d.extraction_diagnostics.text_pages||0} text · {d.extraction_diagnostics.ocr_pages||0} OCR · {d.extraction_diagnostics.empty_pages||0} empty</summary><div className="mt-2"><div className={d.extraction_diagnostics.quality_status==="review_recommended"?"text-amber-300":"text-emerald-300"}>Quality check: {(d.extraction_diagnostics.quality_status||"not assessed").replaceAll("_"," ")}</div><div className="mt-1 space-y-1">{(d.extraction_diagnostics.quality_checks||[]).map((check:any)=><div key={check.code} className="text-amber-200/90">• {check.message}{check.page_numbers?.length?` (pages ${check.page_numbers.join(", ")})`:""}</div>)}</div><div className="mt-2 space-y-1">{(d.extraction_diagnostics.pages||[]).map((page:any)=><div key={page.page_number??"text"}>Page {page.page_number??"Text"}: {page.method} · {page.characters} characters{page.ocr_attempted?" · OCR attempted":""}</div>)}</div></div><p className="mt-2 text-amber-300/80">Extraction diagnostics indicate how text was obtained, not whether it is accurate. Check the original manual, especially tables and diagrams.</p></details>}</div><Status value={d.lifecycle_status||"pending_review"}/><button className="btn-ghost text-xs" disabled={busy} onClick={()=>toggleVersions(d)}>{expandedVersions.includes(d.id)?"Hide versions":"Version history"}</button>{isFactoryAdmin&&d.is_current&&d.lifecycle_status!=="archived"&&<button className="btn-ghost text-xs" disabled={busy} onClick={()=>classifySource(d)}>Source authority</button>}{isFactoryAdmin&&d.is_current&&d.lifecycle_status!=="archived"&&<><button className="btn-ghost text-xs" disabled={busy||d.lifecycle_status==="approved"} onClick={()=>reviewDocument(d,"approved")}>Approve</button><button className="btn-ghost text-xs" disabled={busy} onClick={()=>reviewDocument(d,"archived")}>Archive</button></>}{canManage&&<><input type="file" accept=".pdf,.txt,.md" className="field max-w-[170px] text-[10px]" disabled={busy} onChange={e=>setRevisionFiles(current=>({...current,[d.id]:e.target.files?.[0]||null}))}/><button className="btn-ghost text-xs" disabled={busy||!revisionFiles[d.id]} onClick={()=>uploadRevision(d)}>Upload revision</button></>}<button className="btn-ghost text-xs" disabled={busy} onClick={()=>download(d)}>Download</button>{expandedVersions.includes(d.id)&&<div className="w-full ml-12 rounded-lg bg-[#0b1523] p-3 space-y-2">{(versions[d.id]||[]).map((v:any)=><div key={v.id} className="rounded-md border border-slate-700/70 p-3 text-xs"><div className="flex flex-wrap justify-between gap-2"><span className="text-slate-200 font-semibold">v{v.version_number} · {v.filename} · {v.lifecycle_status||"pending_review"} {v.is_current?"· Current":""}</span><span className="muted">Uploaded {fmt(v.uploaded_at)}</span></div>{v.reviewed_at&&<div className="mt-2 text-slate-400">Reviewed {fmt(v.reviewed_at)} by {v.reviewed_by_name||v.reviewed_by_email||"former user"}</div>}{v.review_note&&<p className="mt-1 text-slate-400 whitespace-pre-wrap">Review note: {v.review_note}</p>}{isFactoryAdmin&&!v.is_current&&["archived","superseded"].includes(v.lifecycle_status)&&<button className="mt-2 text-rose-300 hover:text-rose-200" disabled={busy} onClick={()=>purgeVersion(d,v)}>Permanently delete version</button>}</div>)}</div>}</div>)}</div>}
   </div>
   <div className="panel p-5">
    <h3 className="font-bold flex gap-2 items-center"><CircleHelp size={17} className="text-teal-300"/>Ask PlantPulse</h3>
    <p className="text-xs muted mt-1">Local mode retrieves cited excerpts; it does not generate a confirmed diagnosis. Verify every maintenance action with qualified personnel.</p>
    <label className="block text-xs text-slate-400 mt-4">Equipment scope (search and uploads)
     <select className="field mt-2" value={selectedEquipmentId} onChange={e=>setSelectedEquipmentId(e.target.value)}>
      <option value="">All factory documents</option>
      {equipment.map(item=><option key={item.id} value={item.id}>{item.equipment_code} — {item.name}</option>)}
     </select>
    </label>
    <p className="text-[11px] muted mt-2">{selectedEquipment?"New uploads will be tagged to this asset; searches prioritize its current manual and compatible factory-wide documents.":"Uploads without an asset selection remain factory-wide; searches cover current factory documents."}</p>
    <textarea className="field mt-3" rows={4} maxLength={2000} placeholder="Ask about a maintenance procedure, component, or symptom…" value={question} onChange={e=>setQuestion(e.target.value)}/>
    {canManage&&<label className="flex items-center gap-2 text-xs muted mt-3"><input type="checkbox" checked={includeUnapproved} onChange={e=>setIncludeUnapproved(e.target.checked)}/> Include pending manuals for review only (not approved procedures)</label>}
    <p className="text-[11px] muted mt-2">{includeUnapproved?"Review mode includes approved and pending manuals; archived manuals remain excluded.":"Standard mode searches approved manuals only."}</p>
    <button className="btn-primary mt-3 w-full" disabled={busy||!question.trim()} onClick={ask}>{busy?"Working…":"Search maintenance documents"}</button>
    {answer&&<div className="mt-5 bg-[#0b1523] rounded-xl p-4 border border-[#29394e]"><div className="flex justify-between"><b className="text-sm">Retrieved response</b><Status value={answer.grounded?"active":"open"}/></div><p className="text-sm text-slate-300 whitespace-pre-wrap mt-3">{answer.answer}</p>{answer.evidence_summary&&<div className="mt-3 rounded-lg border border-slate-700 bg-slate-900/50 p-3"><div className="text-xs font-semibold text-slate-200">Evidence summary</div><div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mt-2 text-[11px] text-slate-400"><div>{answer.evidence_summary.source_count} source documents</div><div>{answer.evidence_summary.citation_count} cited passages</div><div>{answer.evidence_summary.potential_discrepancy_count} possible discrepancies</div></div><p className="text-[10px] text-amber-300/80 mt-2">{answer.evidence_summary.note}</p></div>}{answer.citations?.length>0&&<div className="mt-4 border-t border-slate-700 pt-3"><div className="text-xs font-bold text-teal-300 mb-2">SOURCES</div>{answer.citations.map((c:any,i:number)=><div className="text-xs text-slate-400 mb-3 rounded-lg border border-slate-700 p-3" key={i}>
      <div className="font-semibold text-slate-200">[{c.citation||"S"+(i+1)}] {c.document_title||c.filename}</div>
      <div className="mt-1">v{c.document_version??"—"} · {c.document_status||"status unknown"} · {c.equipment_code||c.equipment_type||"Factory-wide"} · page {c.page_number??"—"}</div><div className="mt-1">Source classification: {c.source_authority||"unknown"}{c.authority_note?" · "+c.authority_note:""}</div>
      <details className="mt-2"><summary className="cursor-pointer text-teal-300">View retrieved excerpt</summary><p className="mt-2 whitespace-pre-wrap text-slate-300">{c.excerpt||"No excerpt returned."}</p></details>
      <button className="btn-ghost mt-2 text-[11px]" disabled={busy||!c.document_id} onClick={()=>download({id:c.document_id,filename:c.filename||"maintenance-document"})}>Download original manual</button>
      <div className="mt-1 text-[10px] muted">{c.score_type||"retrieval score"}: {c.retrieval_score}</div>
     </div>)}</div>}</div>}
   </div>
  </div>
  {notice&&<p className="text-sm text-teal-300 mt-4">{notice}</p>}
  {error&&<p className="text-sm text-rose-300 mt-4">{error}</p>}
 </section>;
}
export default App;
