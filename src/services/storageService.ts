import type {Detection,EventRecord} from '../types';
import {supabase} from '../lib/supabase';
import {sendFireDetectionAlert} from '../ai/inference/backend';

const LEGACY_KEY='fireguard.events';
const KEY_PREFIX='fireguard.events.v1:';
let activeUserId:string|null=null;
let cloudWarningShown=false;

function reportCloudError(error:unknown){
 if(cloudWarningShown)return;
 cloudWarningShown=true;
 console.warn('Detection history is still available in this browser, but cloud sync is unavailable.',error);
}

function syncInsert(events:EventRecord[],userId:string){
 if(!events.length)return;
 void supabase.from('detection_events').insert(events.map(event=>({
  id:event.id,user_id:userId,type:event.type,detected_at:event.firstDetectedAt||event.timestamp,
  latest_confirmed_at:event.latestConfirmedAt||event.timestamp,confidence:event.confidence,
  source:event.source,acknowledged:event.acknowledged,
 }))).select('id').then(({error})=>{
  if(error){
   reportCloudError(error);
   for(const event of events){
    if(event.type==='fire')window.dispatchEvent(new CustomEvent('fireguard-email-result',{detail:{eventId:event.id,status:'failed',message:'The fire detection could not be saved to the signed-in account, so email delivery was skipped.'}}));
   }
   return;
  }
  for(const event of events){
   if(event.type!=='fire')continue;
   void sendFireDetectionAlert(event.id).then(result=>{
    if(result==='sent'||result==='duplicate'){
     window.dispatchEvent(new CustomEvent('fireguard-email-result',{detail:{eventId:event.id,status:'sent'}}));
     return;
    }
    const message=result==='cooldown'?'Email was suppressed by the fire-alert cooldown.':'An email for this fire event is already being processed.';
    window.dispatchEvent(new CustomEvent('fireguard-email-result',{detail:{eventId:event.id,status:'failed',message}}));
   }).catch(alertError=>{
    const message=alertError instanceof Error?alertError.message:'Email service could not send this alert.';
    window.dispatchEvent(new CustomEvent('fireguard-email-result',{detail:{eventId:event.id,status:'failed',message}}));
   });
  }
 });
}

function syncUpdates(events:EventRecord[],userId:string){
 for(const event of events){
  void supabase.from('detection_events').update({
   latest_confirmed_at:event.latestConfirmedAt||event.timestamp,confidence:event.confidence,
  }).eq('id',event.id).eq('user_id',userId).then(({error})=>{if(error)reportCloudError(error)});
 }
}

/**
 * Keep browser detection history in a separate namespace for each signed-in
 * account. This service remains a local cache and does not replace cloud data.
 */
export function setEventStorageUser(userId:string|null){
 activeUserId=userId;
}

function storageKey(){
 return `${KEY_PREFIX}${activeUserId??'anonymous'}`;
}

function validEvent(value:unknown):value is EventRecord{
 if(!value||typeof value!=='object')return false;
 const event=value as Partial<EventRecord>;
 return typeof event.id==='string'
  &&(event.type==='fire'||event.type==='smoke'||event.type==='smoking')
  &&typeof event.timestamp==='string'
  &&typeof event.confidence==='number'&&Number.isFinite(event.confidence)
  &&typeof event.source==='string'
  &&typeof event.acknowledged==='boolean'
  &&(event.firstDetectedAt===undefined||typeof event.firstDetectedAt==='string')
  &&(event.latestConfirmedAt===undefined||typeof event.latestConfirmedAt==='string');
}

function read(key:string):EventRecord[]{
 try{
  const raw=localStorage.getItem(key);
  if(!raw)return[];
  const parsed:unknown=JSON.parse(raw);
  return Array.isArray(parsed)?parsed.filter(validEvent):[];
 }catch{return[]}
}

export function getEvents():EventRecord[]{
 const key=storageKey();
 const existing=read(key);
 // Preserve older unscoped histories only in the anonymous namespace; never
 // attach potentially shared legacy records to a signed-in account.
 if(activeUserId===null&&existing.length===0){
  const legacy=read(LEGACY_KEY);
  if(legacy.length){
   try{localStorage.setItem(key,JSON.stringify(legacy));localStorage.removeItem(LEGACY_KEY)}catch{}
   return legacy;
  }
 }
 return existing;
}

export function addDetections(detections:Detection[],source:string){
 if(detections.length===0)return;
 const events=getEvents(),now=Date.now();
 const updates:EventRecord[]=[],inserts:EventRecord[]=[];
 let cooldown=30;
 try{cooldown=Math.max(5,Number(localStorage.getItem('cooldown')||30))}catch{}
 const cooldownMs=cooldown*1000;
 let fresh:EventRecord|undefined;
 for(const detection of detections){
  const index=events.findIndex(event=>event.type===detection.type&&event.source===source&&now-Date.parse(event.latestConfirmedAt||event.timestamp)<cooldownMs);
  if(index>=0){
   events[index]={
    ...events[index],
    firstDetectedAt:events[index].firstDetectedAt||events[index].timestamp,
    latestConfirmedAt:detection.timestamp,
    confidence:detection.confidence,
   };
   updates.push(events[index]);
   continue;
  }
  const event:EventRecord={
   id:crypto.randomUUID(),
   type:detection.type,
   timestamp:detection.timestamp,
   firstDetectedAt:detection.timestamp,
   latestConfirmedAt:detection.timestamp,
   confidence:detection.confidence,
   source,
   acknowledged:false,
  };
  events.unshift(event);
  inserts.push(event);
  fresh??=event;
 }
 try{localStorage.setItem(storageKey(),JSON.stringify(events.slice(0,500)))}catch(error){
  console.error('Could not save local detection history.',error);
 }
 if(fresh)window.dispatchEvent(new CustomEvent<EventRecord>('fireguard-alert',{detail:fresh}));
 if(activeUserId){syncInsert(inserts,activeUserId);syncUpdates(updates,activeUserId)}
}

export function updateEvent(id:string){
 const events=getEvents().map(event=>event.id===id?{...event,acknowledged:true}:event);
 try{localStorage.setItem(storageKey(),JSON.stringify(events))}catch(error){
  console.error('Could not update local detection history.',error);
 }
 if(activeUserId){
  void supabase.from('detection_events').update({acknowledged:true}).eq('id',id).eq('user_id',activeUserId)
   .then(({error})=>{if(error)reportCloudError(error)});
 }
}

export function clearEvents(){
 try{localStorage.removeItem(storageKey())}catch(error){
  console.error('Could not clear local detection history.',error);
 }
 if(activeUserId){
  void supabase.from('detection_events').delete().eq('user_id',activeUserId)
   .then(({error})=>{if(error)reportCloudError(error)});
 }
}
