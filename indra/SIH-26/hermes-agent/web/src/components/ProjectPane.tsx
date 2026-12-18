import { useEffect,useMemo,useRef,useState } from "react";
import { BookOpen,Check,ChevronDown,Folder,FolderOpen,Plus,RefreshCw,Search,X } from "lucide-react";
import { workspaceApi,type Project,type Job } from "@/lib/workspace-api";
import {canPickFolder,pickProjectFolder} from "@/lib/desktop-workspace";

export function ProjectPane({selected,onSelect}:{selected:string;onSelect:(project:Project|null)=>void}) {
 const [files,setFiles]=useState<{name:string;relative:string;size:number;indexable:boolean}[]>([]),[preview,setPreview]=useState("");
 const [projects,setProjects]=useState<Project[]>([]),[path,setPath]=useState(""),[adding,setAdding]=useState(false),[error,setError]=useState(""),[job,setJob]=useState<Job|null>(null);
 const [menuOpen,setMenuOpen]=useState(false),[query,setQuery]=useState("");
 const rootRef=useRef<HTMLDivElement>(null),searchRef=useRef<HTMLInputElement>(null);

 const load=()=>workspaceApi.projects().then(r=>setProjects(r.projects)).catch(e=>setError(String(e)));
 useEffect(()=>{
  void load();
  const refresh=()=>void load();
  window.addEventListener("indra:projects-changed",refresh);
  return()=>window.removeEventListener("indra:projects-changed",refresh);
 },[]);
 useEffect(()=>{setPreview("");if(selected==="library"||!selected){setFiles([]);return;}workspaceApi.files(selected).then(r=>setFiles(r.files)).catch(e=>setError(String(e)));},[selected,job?.state]);
 useEffect(()=>{if(selected==="library"||!selected)return;const timer=setInterval(()=>{workspaceApi.index(selected).then(setJob).catch(e=>setError(String(e)));},60000);return()=>clearInterval(timer);},[selected]);
 useEffect(()=>{if(!job||!["queued","indexing"].includes(job.state))return;const timer=setInterval(()=>{workspaceApi.job(job.id).then(setJob).catch(e=>setError(String(e)));},1500);return()=>clearInterval(timer);},[job]);

 useEffect(()=>{
  if(!menuOpen)return;
  if(projects.length>3)requestAnimationFrame(()=>searchRef.current?.focus());
  const onDown=(e:MouseEvent)=>{if(rootRef.current&&!rootRef.current.contains(e.target as Node))setMenuOpen(false);};
  const onKey=(e:KeyboardEvent)=>{if(e.key==="Escape")setMenuOpen(false);};
  document.addEventListener("mousedown",onDown);
  document.addEventListener("keydown",onKey);
  return()=>{document.removeEventListener("mousedown",onDown);document.removeEventListener("keydown",onKey);};
 },[menuOpen,projects.length]);

 const activeProject=useMemo(()=>selected&&selected!=="library"?projects.find(p=>p.id===selected)??null:null,[projects,selected]);
 const filteredProjects=useMemo(()=>{
  const q=query.trim().toLowerCase();
  if(!q)return projects;
  return projects.filter(p=>p.name.toLowerCase().includes(q)||p.root.toLowerCase().includes(q));
 },[projects,query]);
 const isIndexing=Boolean(job&&["queued","indexing"].includes(job.state));
 const showJobStatus=Boolean(job&&(isIndexing||job.errors>0));
 const indexSummary=job?`${job.state} · ${job.done} indexed · ${job.skipped} unchanged · ${job.errors} errors`:"Index new and changed documents";

 function openAddProject(){
  setMenuOpen(false);
  setAdding(v=>!v);
  if(!adding&&canPickFolder()){
   void pickProjectFolder().then(value=>{if(value)setPath(value);}).catch(e=>setError(String(e)));
  }
 }
 function chooseProject(project:Project|null){
  setMenuOpen(false);
  setQuery("");
  onSelect(project);
 }
 async function grant(){
  try{
   setError("");
   const value=await workspaceApi.grant("",path);
   await load();
   setAdding(false);
   setPath("");
   setJob(await workspaceApi.index(value.id));
  }catch(e){setError(String(e));}
 }

 return <section className="indra-project-pane" ref={rootRef}>
  <div className="indra-panel-title" title="Choose a project for folder context and local knowledge. Switching starts a new chat.">
   <strong>Projects{projects.length>0?<span className="indra-sb-count">{projects.length}</span>:null}</strong>
   <button type="button" className="indra-sb-icon-btn" aria-label="Grant project folder access" title="Add project folder" onClick={openAddProject}><Plus size={14}/></button>
  </div>

  <div className="indra-project-switcher-wrap">
   <button
    type="button"
    className={`indra-project-trigger ${menuOpen?"is-open":""}`}
    aria-haspopup="listbox"
    aria-expanded={menuOpen}
    title={activeProject?activeProject.root:"Personal library"}
    onClick={()=>setMenuOpen(v=>!v)}
   >
    {activeProject
     ?<FolderOpen size={14} aria-hidden="true" className="shrink-0 opacity-90"/>
     :<BookOpen size={14} aria-hidden="true" className="shrink-0 opacity-80"/>}
    <span className="min-w-0 flex-1 truncate">{activeProject?activeProject.name:"Personal library"}</span>
    <ChevronDown size={14} aria-hidden="true" className={`shrink-0 opacity-70 transition-transform ${menuOpen?"rotate-180":""}`}/>
   </button>

   {menuOpen&&<div className="indra-project-popover" role="listbox" aria-label="Switch project">
    {projects.length>3&&<label className="indra-project-search">
     <Search size={12} aria-hidden="true" className="shrink-0 opacity-60"/>
     <input ref={searchRef} type="text" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Filter projects…" aria-label="Filter projects"/>
    </label>}
    <div className="indra-project-popover-list indra-sidebar-scroll">
     {(!query.trim()||"personal library".includes(query.trim().toLowerCase()))&&(
      <button type="button" role="option" aria-selected={!activeProject} className={`indra-project-opt ${!activeProject?"selected":""}`} onClick={()=>chooseProject(null)}>
       <BookOpen size={13} aria-hidden="true" className="shrink-0 opacity-75"/>
       <span className="min-w-0 flex-1 truncate">Personal library</span>
       {!activeProject&&<Check size={13} aria-hidden="true" className="shrink-0 opacity-85"/>}
      </button>
     )}
     {filteredProjects.map(p=><div key={p.id} className={`indra-project-opt-row ${selected===p.id?"selected":""}`}>
      <button type="button" role="option" aria-selected={selected===p.id} className="indra-project-opt" title={p.root} onClick={()=>chooseProject(p)}>
       {selected===p.id?<FolderOpen size={13} aria-hidden="true" className="shrink-0 opacity-90"/>:<Folder size={13} aria-hidden="true" className="shrink-0 opacity-70"/>}
       <span className="min-w-0 flex-1 truncate">{p.name}</span>
       {selected===p.id&&<Check size={13} aria-hidden="true" className="shrink-0 opacity-85"/>}
      </button>
      <div className="indra-project-row-actions">
       <button type="button" className="indra-sb-icon-btn" title="Index new and changed documents" aria-label={`Index ${p.name}`} onClick={()=>workspaceApi.index(p.id).then(setJob).catch(e=>setError(String(e)))}><RefreshCw size={11}/></button>
       <button type="button" className="indra-sb-icon-btn is-danger" title={`Remove ${p.name}`} aria-label={`Revoke ${p.name}`} onClick={()=>{workspaceApi.revoke(p.id).then(()=>{void load();if(selected===p.id)onSelect(null);}).catch(e=>setError(String(e)));}}><X size={11}/></button>
      </div>
     </div>)}
     {filteredProjects.length===0&&query.trim()&&<p className="indra-project-empty">No matching projects</p>}
    </div>
    <button type="button" className="indra-project-popover-add" onClick={openAddProject}>
     <Plus size={13} aria-hidden="true"/>
     <span>Add project folder…</span>
    </button>
   </div>}
  </div>

  {activeProject&&<div className="indra-project-meta-row">
   <span className="indra-project-meta-text" title={indexSummary}>
    {isIndexing?`Indexing… ${job?.done??0} done`:`${files.length}${files.length===2000?"+":""} files`}
   </span>
   <div className="indra-project-meta-actions">
    <button type="button" className="indra-sb-icon-btn" title={indexSummary} aria-label={`Index ${activeProject.name}`} onClick={()=>workspaceApi.index(activeProject.id).then(setJob).catch(e=>setError(String(e)))}><RefreshCw size={11} className={isIndexing?"animate-spin":""}/></button>
    <button type="button" className="indra-sb-icon-btn is-danger" title={`Remove ${activeProject.name}`} aria-label={`Revoke ${activeProject.name}`} onClick={()=>{workspaceApi.revoke(activeProject.id).then(()=>{void load();if(selected===activeProject.id)onSelect(null);}).catch(e=>setError(String(e)));}}><X size={11}/></button>
   </div>
  </div>}

  {adding&&<div className="indra-project-grant">
   {canPickFolder()&&<button type="button" className="indra-project-pick" onClick={()=>pickProjectFolder().then(value=>{if(value)setPath(value);}).catch(e=>setError(String(e)))}><FolderOpen size={14}/> Choose folder…</button>}
   <label>Folder path<input aria-label="Project folder path" value={path} onChange={e=>setPath(e.target.value)} placeholder="Select or enter a folder path"/></label>
   <p>Grants read access for indexing and sets the working folder for new chats. Credentials and build folders are excluded.</p>
   <div className="indra-project-grant-actions">
    <button type="button" className="indra-project-submit" disabled={!path.trim()} onClick={()=>void grant()}>Grant & index</button>
    <button type="button" onClick={()=>{setAdding(false);setPath("");}}>Cancel</button>
   </div>
  </div>}
  {showJobStatus&&job&&<p className="indra-project-status" role="status">{job.state} · {job.done} indexed · {job.skipped} unchanged · {job.errors} errors</p>}
  {activeProject&&files.length>0&&<details className="indra-project-files"><summary>Browse project files</summary><div>{files.map(f=><button type="button" key={f.relative} title={f.relative} onClick={()=>workspaceApi.preview(selected,f.relative).then(r=>setPreview(r.text)).catch(e=>setError(String(e)))}><span className="truncate">{f.relative}</span><small>{f.indexable?"Docs":"File"}</small></button>)}</div></details>}
  {preview&&<details open className="indra-project-preview"><summary><span>File preview</span><button type="button" onClick={()=>setPreview("")}>Close</button></summary><pre>{preview}</pre></details>}
  {error&&<p className="indra-project-error" role="alert">{error}</p>}
 </section>;
}
