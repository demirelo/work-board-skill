const callbacks={}, intervals={};
let clock=Date.now();
Date.now=()=>clock;
window.setInterval=(run,delay)=>{intervals[delay]=run;return 1};
window.claude={async use(k){
 if(k==='db')return {collection(n){return {onSnapshot(f){callbacks[n]=f;return ()=>{}}}},doc(){return {onSnapshot(){return ()=>{}}}}};
 if(k==='user')return {canEdit(){return true}};
 return null;
}};
setTimeout(()=>{
 const docs=arr=>({docs:arr.map(({id,...fields})=>({id,data:()=>({...fields})}))});
 const old=new Date(clock-(7*24*3600e3-2000)).toISOString();
 const updatedAt=new Date(clock-10*60e3).toISOString();
 const jobs=Array.from({length:2000},(_,i)=>({id:'project'+(i%10)+'-'+i,project:'project'+(i%10),title:'Task '+i,stage:'working',updatedAt:i===0?old:updatedAt}));
 const needs=[{id:'project7-n',project:'project7',question:'A decision',options:['A','B'],askedAt:updatedAt,status:'open'}];
 callbacks.needs(docs(needs)); callbacks.jobs(docs(jobs));
 const count=(where)=>document.querySelectorAll('#'+where+' .card').length;
 const initiallyWorking=count('working')===2000&&count('stalelist')===0;
 const firstAge=document.querySelector('#working .card:nth-child(1) .meta').textContent;
 document.querySelector('#card-project7-n .opt.other').click();
 const box=document.querySelector('#card-project7-n textarea');
 box.value='A draft decision';box.dispatchEvent(new Event('input'));box.setSelectionRange(2,7,'backward');
 clock+=120e3;
 callbacks.needs(docs(needs));callbacks.jobs(docs(jobs));
 intervals[60000]();
 const retained=document.querySelector('#card-project7-n textarea');
 const output=document.createElement('output');output.id='stale_scale-output';
 output.textContent=JSON.stringify({
   initiallyWorking,
   onlyOldStale:count('working')===1999&&count('stalelist')===1&&document.querySelector('#stalelist .title').textContent==='Task 0',
   ageAdvanced:document.querySelector('#working .card:nth-child(1) .meta').textContent!==firstAge,
   draftRetained:retained===document.activeElement&&retained.value==='A draft decision'&&retained.selectionStart===2&&retained.selectionEnd===7&&retained.selectionDirection==='backward',
 });
 document.body.append(output);
},10);
