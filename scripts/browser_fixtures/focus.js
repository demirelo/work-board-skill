const callbacks={};
window.claude={async use(k){
 if(k==='db')return {collection(n){return {onSnapshot(f){callbacks[n]=f;return ()=>{}}}},doc(){return {onSnapshot(){return ()=>{}}}}};
 if(k==='user')return {canEdit(){return true}};
 return null;
}};
setTimeout(()=>{
 const docs=arr=>({docs:arr.map(({id,...fields})=>({id,data:()=>({...fields})}))});
 const t=new Date().toISOString();
 const jobs=[{id:'acme-j',project:'acme',title:'Draft',stage:'working',updatedAt:t}];
 const card={id:'acme-n',project:'acme',question:'Choose',options:['A','B'],askedAt:t,status:'open'};
 callbacks.needs(docs([card])); callbacks.jobs(docs(jobs));
 const outside=document.createElement('button'); outside.textContent='outside'; document.body.append(outside);
 const other=()=>document.querySelector('#card-acme-n .opt.other');
 const textbox=()=>document.querySelector('#card-acme-n textarea');
 other().click();
 setTimeout(()=>{
  const first=textbox(), auto=document.activeElement===first;
  first.value='A synthetic answer';first.setSelectionRange(2,8,'backward');
  first.dispatchEvent(new Event('input'));
  callbacks.jobs(docs([{...jobs[0],title:'Changed'}]));
  setTimeout(()=>{
   const second=textbox(), retained=second===document.activeElement,
         range=second.value==='A synthetic answer'&&second.selectionStart===2&&second.selectionEnd===8&&second.selectionDirection==='backward';
   outside.focus(); callbacks.jobs(docs([{...jobs[0],title:'Changed again'}]));
   setTimeout(()=>{
    const noSteal=outside===document.activeElement;
    callbacks.needs(docs([{...card,status:'answered',answer:'A'}]));
    const removed=!textbox(), output=document.createElement('output');
    output.id='focus-output';output.textContent=JSON.stringify({auto,retained,range,noSteal,removed});document.body.append(output);
   },10);
  },10);
 },10);
},10);
