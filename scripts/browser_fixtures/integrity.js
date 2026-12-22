const callbacks={}, writes=[];
window.claude={async use(k){
 if(k==='db')return {collection(n){return {onSnapshot(f){callbacks[n]=f;return ()=>{}},doc(id){return {async update(fields){writes.push({id,fields})}}}}},doc(){return {onSnapshot(){return ()=>{}}}}};
 if(k==='user')return {canEdit(){return true}};
 return null;
}};
setTimeout(()=>{
 const docs=arr=>({docs:arr.map(([id,record])=>({id,data:()=>({...record})}))});
 const t=new Date().toISOString();
 const jobs=docs([['acme-j',{title:'Odd stage',id:'display-only-id',project:'acme',stage:'constructor',updatedAt:t}]]);
 const needs=docs([['acme-n',{id:'outdated-import-id',project:'acme',question:'Choose',options:['A','B'],askedAt:t,status:'open'}]]);
 let unexpectedError=false;
 try{callbacks.needs(needs); callbacks.jobs(jobs)}catch(e){unexpectedError=true}
 const card=document.querySelector('#card-acme-n');
 if(card){card.querySelector('button.opt').click(); document.querySelector('#card-acme-n .btnrow button').click()}
 setTimeout(()=>{
   const output=document.createElement('output');
   output.id='integrity-output';output.textContent=JSON.stringify({
      unknownStageShown:!!document.querySelector('#waiting .card'),unexpectedError,
      wroteActualId:writes.length===1&&writes[0].id==='acme-n'
   });
   document.body.append(output);
 },10);
},10);
