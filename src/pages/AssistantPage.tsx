import {useCallback,useEffect,useMemo,useRef,useState,type KeyboardEvent} from 'react';
import {Bot,ChevronRight,MessageSquarePlus,RefreshCw,Send,ShieldCheck,Trash2} from 'lucide-react';
import {useAuth} from '../auth/AuthContext';
import {assistantApi,AssistantRequestError,type AssistantConversation,type AssistantDetection,type AssistantMessage} from '../lib/assistant';
import './assistant.css';

const suggestions=['How should I respond to a fire alarm?','Explain the latest detection','How can I reduce smoke and fire risks?'];
const titleFrom=(text:string)=>text.trim().replace(/\s+/g,' ').slice(0,72)||'New conversation';
const labelFor=(type:AssistantConversation['incident_type'])=>type==='smoking'?'Smoking activity':type==='general'?'General safety':`${type[0].toUpperCase()}${type.slice(1)} detection`;

function AssistantBody({text}:{text:string}){
 return <div className="assistant-text">{text.split('\n').map((line,index)=><p key={`${index}-${line.slice(0,10)}`}>{line||'\u00a0'}</p>)}</div>;
}

export default function AssistantPage(){
 const{session,user}=useAuth();
 const token=session?.access_token||'';
 const[conversations,setConversations]=useState<AssistantConversation[]>([]);
 const[detections,setDetections]=useState<AssistantDetection[]>([]);
 const[selectedId,setSelectedId]=useState<string|null>(null);
 const[messages,setMessages]=useState<AssistantMessage[]>([]);
 const[detectionId,setDetectionId]=useState('');
 const[draft,setDraft]=useState('');
 const[loading,setLoading]=useState(true);
 const[detectionWarning,setDetectionWarning]=useState('');
 const[sending,setSending]=useState(false);
 const[error,setError]=useState('');
 const[retryId,setRetryId]=useState<string|null>(null);
 const endRef=useRef<HTMLDivElement>(null);
 const inputRef=useRef<HTMLTextAreaElement>(null);

 const selected=useMemo(()=>conversations.find(item=>item.id===selectedId)||null,[conversations,selectedId]);
 const reload=useCallback(async()=>{
  if(!token){setLoading(false);return}
  setLoading(true);setError('');
  try{
   const[itemsResult,recordsResult]=await Promise.allSettled([assistantApi.conversations(token),assistantApi.detections(token)]);
   if(itemsResult.status==='rejected')throw itemsResult.reason;
   const items=itemsResult.value;
   setConversations(items);
   if(recordsResult.status==='fulfilled'){
    setDetections(recordsResult.value);setDetectionWarning('');
   }else{
    setDetections([]);setDetectionWarning('Saved detection history is temporarily unavailable. Your conversations are still available.');
   }
   setSelectedId(current=>current&&items.some(item=>item.id===current)?current:(items[0]?.id||null));
  }catch(cause){setError(cause instanceof Error?cause.message:'Could not load assistant history.');}
  finally{setLoading(false)}
 },[token]);

 useEffect(()=>{setConversations([]);setDetections([]);setSelectedId(null);setMessages([]);setRetryId(null);void reload()},[user?.id,reload]);
 useEffect(()=>{
  if(!token||!selectedId){setMessages([]);return}
  let active=true;
  setError('');setRetryId(null);
  void assistantApi.conversation(token,selectedId).then(result=>{if(active)setMessages(result.messages)}).catch(cause=>{if(active)setError(cause instanceof Error?cause.message:'Could not load this conversation.')});
  return()=>{active=false};
 },[token,selectedId]);
 useEffect(()=>{endRef.current?.scrollIntoView({behavior:'smooth',block:'end'})},[messages,sending,endRef]);

 const startNew=()=>{setSelectedId(null);setMessages([]);setRetryId(null);setError('');setDraft('');inputRef.current?.focus()};
 const selectConversation=(id:string)=>{setSelectedId(id);setRetryId(null)};
 const removeConversation=async(item:AssistantConversation)=>{
  if(!token)return;
  setError('');
  try{
   await assistantApi.remove(token,item.id);
   const remaining=conversations.filter(entry=>entry.id!==item.id);
   setConversations(remaining);
   if(selectedId===item.id){setSelectedId(remaining[0]?.id||null);setMessages([])}
  }catch(cause){setError(cause instanceof Error?cause.message:'Could not delete this conversation.')}
 };

 const submit=async(text=draft)=>{
  const content=text.trim();
  if(!content||sending||!token)return;
  setDraft('');setSending(true);setError('');setRetryId(null);
  let conversationId=selectedId;
  try{
   if(!conversationId){
    const picked=detections.find(record=>record.id===detectionId);
    const conversation=await assistantApi.create(token,{
     title:titleFrom(content),incident_type:picked?.type||'general',...(picked?{detection_id:picked.id}:{}),
    });
    conversationId=conversation.id;
    setConversations(current=>[conversation,...current]);setSelectedId(conversationId);
   }
   const result=await assistantApi.send(token,conversationId,content);
   const refreshed=await assistantApi.conversation(token,conversationId);
   setMessages(refreshed.messages);
   setConversations(current=>current.map(item=>item.id===conversationId?refreshed.conversation:item).sort((a,b)=>b.updated_at.localeCompare(a.updated_at)));
   if(!result.usage_recorded)setError('Reply saved, but usage tracking could not be recorded.');
  }catch(cause){
   if(conversationId){
    try{
     const refreshed=await assistantApi.conversation(token,conversationId);
     setMessages(refreshed.messages);
     if(refreshed.messages.at(-1)?.role==='user')setRetryId(conversationId);
    }catch{
     if(!(cause instanceof AssistantRequestError)||![401,403,404].includes(cause.status))setRetryId(conversationId);
    }
   }
   setError(cause instanceof Error?cause.message:'The assistant could not reply. Try again.');
  }finally{setSending(false);inputRef.current?.focus()}
 };

 const retry=async()=>{
  if(!retryId||!token||sending)return;
  setSending(true);setError('');
  try{
   await assistantApi.retry(token,retryId);
   const refreshed=await assistantApi.conversation(token,retryId);
   setMessages(refreshed.messages);setRetryId(null);
  }catch(cause){setError(cause instanceof Error?cause.message:'Retry failed. Please try again.')}
  finally{setSending(false)}
 };

 const onKeyDown=(event:KeyboardEvent<HTMLTextAreaElement>)=>{
  if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();void submit()}
 };

 return <div className="assistant-page">
  <div className="assistant-heading"><div><div className="assistant-eyebrow">FIRE SAFETY / AI ASSISTANT</div><h1>Ask FireGuard AI</h1><p>Get practical safety guidance with your saved detection records when you choose to include one.</p></div><div className="assistant-secure"><ShieldCheck size={17}/>Private to your account</div></div>
  <div className="assistant-layout">
   <aside className="assistant-sidebar panel">
    <button className="assistant-new" onClick={startNew}><MessageSquarePlus size={17}/>New conversation</button>
    <div className="assistant-history-label">YOUR CONVERSATIONS</div>
    {loading?<div className="assistant-muted">Loading history…</div>:conversations.length?conversations.map(item=><div className={`assistant-history-item ${item.id===selectedId?'selected':''}`} key={item.id}>
     <button className="assistant-history-select" onClick={()=>selectConversation(item.id)}><span>{item.title}</span><small>{labelFor(item.incident_type)}</small></button>
     <button className="assistant-delete" title="Delete conversation" aria-label={`Delete ${item.title}`} onClick={()=>void removeConversation(item)}><Trash2 size={14}/></button>
    </div>):<div className="assistant-muted">Your saved conversations will appear here.</div>}
    {detectionWarning&&<div className="assistant-muted" role="status">{detectionWarning}</div>}
    <div className="assistant-sidebar-note"><ShieldCheck size={15}/>Conversation history is linked to your signed-in account.</div>
   </aside>
   <section className="assistant-chat panel" aria-label="FireGuard AI chat">
    <div className="assistant-chat-top"><div className="assistant-avatar"><Bot size={19}/></div><div><b>FireGuard AI</b><small>Gemini safety assistant</small></div><button className="assistant-refresh" onClick={()=>void reload()} title="Refresh history"><RefreshCw size={15}/></button></div>
    <div className="assistant-messages">
     {!messages.length&&!loading&&<div className="assistant-welcome"><div className="assistant-welcome-icon"><Bot size={24}/></div><h2>{selected?'Continue your conversation':'How can I help you stay safer?'}</h2><p>Ask about fire prevention, smoke hazards, evacuation basics, or what a recorded model detection means.</p>
      {!selected&&detections.length>0&&<label className="assistant-detection-picker">Include a saved detection (optional)<select value={detectionId} onChange={event=>setDetectionId(event.target.value)}><option value="">No detection context</option>{detections.slice(0,30).map(item=><option key={item.id} value={item.id}>{item.type} · {new Date(item.latest_confirmed_at).toLocaleString()} · {Math.round(item.confidence*100)}%</option>)}</select></label>}
      <div className="assistant-suggestions">{suggestions.map(item=><button key={item} onClick={()=>void submit(item)} disabled={sending}>{item}<ChevronRight size={14}/></button>)}</div>
     </div>}
     {messages.map(message=><div className={`assistant-message ${message.role}`} key={message.id}><div className="assistant-message-label">{message.role==='assistant'?'FIREGUARD AI':'YOU'}</div><AssistantBody text={message.content}/></div>)}
     {sending&&<div className="assistant-message assistant"><div className="assistant-message-label">FIREGUARD AI</div><div className="assistant-thinking"><i/><i/><i/>Thinking through your question…</div></div>}
     {error&&<div className="assistant-error" role="alert"><span>{error}</span>{retryId&&<button onClick={()=>void retry()} disabled={sending}>Retry answer</button>}</div>}
     <div ref={node=>{endRef.current=node}}/>
    </div>
    <form className="assistant-composer" onSubmit={event=>{event.preventDefault();void submit()}}><textarea ref={inputRef} value={draft} onChange={event=>setDraft(event.target.value)} onKeyDown={onKeyDown} placeholder="Ask a fire safety question…" maxLength={6000} rows={2} aria-label="Message FireGuard AI"/><button type="submit" disabled={!draft.trim()||sending} aria-label="Send message"><Send size={17}/></button><small>Enter to send · Shift + Enter for a new line</small></form>
    <div className="assistant-disclaimer">AI guidance can be wrong. Computer vision detections are uncertain signals and do not replace alarms, emergency services, or trained responders.</div>
   </section>
  </div>
 </div>;
}
