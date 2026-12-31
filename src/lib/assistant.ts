import {fetchBackend,FIREGUARD_API_URL} from '../ai/inference/backend';

export type AssistantConversation={
 id:string;user_id:string;title:string;incident_type:'fire'|'smoke'|'smoking'|'general';
 incident_context:unknown;created_at:string;updated_at:string;
};
export type AssistantMessage={
 id:string;conversation_id:string;user_id:string;role:'user'|'assistant';content:string;created_at:string;
 answer_source?:'recorded_data'|'general_knowledge'|'mixed'|'assistant_guidance'|'gemini';
};
export type AssistantDetection={
 id:string;type:'fire'|'smoke'|'smoking';detected_at:string;latest_confirmed_at:string;
 confidence:number;source:string;acknowledged:boolean;created_at:string;
};

export class AssistantRequestError extends Error{
 constructor(message:string,readonly status:number){super(message);this.name='AssistantRequestError'}
}

async function request<T>(path:string,token:string,init:RequestInit={}):Promise<T>{
 if(!FIREGUARD_API_URL)throw new AssistantRequestError('The FireGuard API URL is not configured for this deployment.',0);
 let response:Response;
 try{
  response=await fetchBackend(`${FIREGUARD_API_URL}${path}`,{
   ...init,headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json',...init.headers},
  },60000);
 }catch(error){
  if(error instanceof Error)throw new AssistantRequestError(error.message,0);
  throw new AssistantRequestError('Can’t reach the FireGuard API. Check the backend address and try again.',0);
 }
 if(response.status===204)return undefined as T;
 let body:unknown;
 try{body=await response.json()}catch{body=null}
 if(!response.ok){
  const serverDetail=body&&typeof body==='object'&&'detail' in body&&typeof body.detail==='string'?body.detail:null;
  const detail=response.status===404&&serverDetail==='Not Found'
   ?'The configured FireGuard API does not expose the assistant endpoint. Start or deploy the backend using fireguard_api:app, then try again.'
   :serverDetail??`Assistant request failed (HTTP ${response.status}).`;
  throw new AssistantRequestError(detail,response.status);
 }
 return body as T;
}

export const assistantApi={
 conversations:(token:string)=>request<AssistantConversation[]>('/api/assistant/conversations',token),
 conversation:(token:string,id:string)=>request<{conversation:AssistantConversation;messages:AssistantMessage[]}>(`/api/assistant/conversations/${id}`,token),
 detections:(token:string)=>request<AssistantDetection[]>('/api/assistant/detections',token),
 create:(token:string,input:{title:string;incident_type:AssistantConversation['incident_type'];detection_id?:string})=>request<AssistantConversation>('/api/assistant/conversations',token,{method:'POST',body:JSON.stringify(input)}),
 send:(token:string,id:string,content:string)=>request<{message:AssistantMessage;usage_recorded:boolean;answer_source:NonNullable<AssistantMessage['answer_source']>}>(`/api/assistant/conversations/${id}/messages`,token,{method:'POST',body:JSON.stringify({content,time_zone:Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Kolkata'})}),
 retry:(token:string,id:string)=>request<{message:AssistantMessage;usage_recorded:boolean;answer_source:NonNullable<AssistantMessage['answer_source']>}>(`/api/assistant/conversations/${id}/retry`,token,{method:'POST',body:JSON.stringify({time_zone:Intl.DateTimeFormat().resolvedOptions().timeZone||'Asia/Kolkata'})}),
 remove:(token:string,id:string)=>request<void>(`/api/assistant/conversations/${id}`,token,{method:'DELETE'}),
};
