import {createServer} from 'vite';
const v=await createServer({appType:'custom',server:{middlewareMode:true},optimizeDeps:{noDiscovery:true}});
const load=x=>v.ssrLoadModule('/src/features/chat/'+x+'.ts');
const c=await load('model-catalog'),p=await load('provider-capabilities'),s=await load('served-model-catalog');
c.setModelsDevCatalog({fetched_at:Date.now()/1000,providers:{}});
const a={providerType:'llama_cpp',id:'A',baseUrl:'http://localhost:8080/v1'}, b={...a,id:'B'};
const levels=x=>p.getExternalReasoningCapabilities('llama_cpp','my-tune',x).reasoningEffortLevels;
globalThis.fetch=async (_,o)=>Response.json([{id:'my-tune',reasoning:{supported_efforts:JSON.parse(o.body).provider_id==='A'?['high']:['low']}}]);
console.log('initial',levels(a));await s.refreshServedModelCatalog(a); console.log('A refreshed',levels(a),levels(b));await s.refreshServedModelCatalog(b);console.log('B refreshed',levels(a),levels(b));
await v.close(); if(levels(a).join()!=="none,high"||levels(b).join()!=="none,low") throw Error("Connection A and B share effort levels");process.exit()
