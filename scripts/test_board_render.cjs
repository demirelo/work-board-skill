const vm=require('node:vm'), fs=require('node:fs'), assert=require('node:assert/strict');
async function main(){
 const candidate=process.argv[3]!=="baseline";
 const code=fs.readFileSync(process.argv[2]??require('node:path').resolve(__dirname,'../assets/board.html'),'utf8').split('<script>')[1].split('</script>')[0];
 const callbacks={}, elems={}, intervals=[];
 let rebuild=0;
 const element=(tag)=>({tag,children:[], replaceChildren(){this.children=[];rebuild++},append(...c){this.children.push(...c)},setAttribute(k,v){this[k]=v},addEventListener(){},querySelector(){return null}});
 const host={claude:{async use(k){if(k==='db') return {collection(n){return {onSnapshot(cb,err){callbacks[n]=cb;callbacks[n+"Error"]=err;return ()=>{} }}},doc(){return {onSnapshot(){return ()=>{}}}}}; return null}},addEventListener(){}};
 const context={window:host,URL,document:{title:'',baseURI:'https://example.org/',visibilityState:'visible',addEventListener(){},createElement:element,getElementById(id){return elems[id]??=element()}},localStorage:{getItem(){return null},setItem(){}},location:{hash:''},setInterval(f){intervals.push(f)},setTimeout(){},clearTimeout(){}};
 vm.runInNewContext(code,context); await new Promise(setImmediate);
 const docs=records=>({docs:records.map(({id,...rest})=>({id,data:()=>({...rest})}))});
 const now=new Date().toISOString();
 const jobs=Array.from({length:500},(_,i)=>({id:'acme-'+i,title:'Task '+i,project:'acme',stage:i%3?'working':'review',updatedAt:now,url:'https://example.org/job/'+i}));
 callbacks.needs(docs([])); callbacks.jobs(docs(jobs));
 assert.match(elems.stamp.textContent,/333 working/);
 const start=rebuild;const t=performance.now();
 for(let i=0;i<60;i++) { callbacks.needs(docs([])); callbacks.jobs(docs(jobs)); }
 const took=performance.now()-t, redraws=rebuild-start;
 callbacks.jobs(docs(jobs.map((j,i)=>i===3?{...j,stage:'done'}:j)));
 assert.equal(elems.done.children.length,1);
 if(candidate) {
  assert.equal(redraws,0);
  callbacks.jobsError({code:'offline'});
  assert.match(elems.stamp.textContent,/offline/);
  callbacks.jobs(docs(jobs.map((j,i)=>i===3?{...j,stage:'done'}:j)));
  assert.doesNotMatch(elems.stamp.textContent,/offline/);
  callbacks.jobs(docs([{...jobs[0],stage:'done',link:'data:text/plain,non-network'},{...jobs[1],stage:'done',link:'https://example.org/task'}]));
  const walk=e=>[e,...(e.children??[]).filter(c=>typeof c==='object').flatMap(walk)];
  const anchors=walk(elems.done).filter(e=>e.tag==='a');
  assert.deepEqual(anchors.map(a=>a.href),['https://example.org/task']);
 }
 assert.ok(rebuild>start+redraws,'changed update was dropped');
 const before=rebuild;intervals.at(-1)();assert.ok(rebuild>before);
 console.log(JSON.stringify({took,redraws}));
}
main().catch(e=>{console.error(e);process.exitCode=1});
