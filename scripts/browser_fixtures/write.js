const callbacks={}, writes=[];
let settle,reject;
window.claude={async use(k){
 if(k==='db')return {collection(n){return {onSnapshot(f){callbacks[n]=f;return ()=>{}},doc(id){return {update(fields){writes.push({id,fields});return new Promise((ok,no)=>{settle=ok;reject=no})}}}}},doc(){return {onSnapshot(){return ()=>{}}}}};
 if(k==='user')return {canEdit(){return true}};
 return null;
}};
setTimeout(async()=>{
 const docs=arr=>({docs:arr.map(([id,record])=>({id,data:()=>({...record})}))});
 const card=(q)=>({project:'acme',question:q,options:['Yes','No'],status:'open'});
 callbacks.needs(docs([['acme-a',card('First')],['acme-b',card('Second')]])); callbacks.jobs(docs([]));
 const q=(id,sub)=>document.querySelector('#card-'+id+' '+sub);
 function setUp(){q('acme-a','.opt').click();q('acme-a','.btnrow button').click();q('acme-b','.opt.other').click();const b=q('acme-b','textarea');b.value='Keep me';b.dispatchEvent(new Event('input'));}
 function preserved(){const b=q('acme-b','textarea');return b?.value==='Keep me'&&!q('acme-b','.err')}
 setUp();
 settle();await new Promise(ok=>setTimeout(ok,10));
 const preservedOnSuccess=preserved();
 setUp();
 reject({code:'offline'});await new Promise(ok=>setTimeout(ok,10));
 const preservedOnError=preserved();
 const writeShape=writes.length===2&&writes.every(x=>x.id==='acme-a'&&Object.keys(x.fields).sort().join(',')==='answer,answeredAt,answeredVia,pickedUp,status');
 const output=document.createElement('output');output.id='write-output';output.textContent=JSON.stringify({preservedOnSuccess,preservedOnError,writeShape});document.body.append(output);
},10);
