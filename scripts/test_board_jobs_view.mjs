import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';

// Runs the page's own code, from its state up to renderLists() plus start(). The DOM, db, timers and renderLists() are fakes.
const page=readFileSync(process.env.BOARD_FILE||new URL('../assets/board.html',import.meta.url),'utf8');
const cut=(from,to)=>{
  const a=page.indexOf(from),b=page.indexOf(to,a);
  assert.ok(a>=0&&b>a,'page code not found: '+from);
  return page.slice(a,b);
};
const code=`
  let db,comments=null,canAnswer=false,pending=null;
  const BEAT_LATE_MS=3600e3,when=Number,ago=()=>'now',fill=()=>{};
  ${cut('let needs=[],jobs=[]','function renderLists(')}
  ${cut('async function start(){','\n  start();')}
  return {start,setProj,jobs:()=>jobs,hold:p=>{pending=p}};
`;

const node=(tag,className,text)=>({
  tag,className:className||'',textContent:text||'',kids:[],
  replaceChildren(){this.kids=[]},append(...k){this.kids.push(...k)},setAttribute(){}
});
const snap=rows=>({metadata:{fromCache:false},docs:rows.map(({id,...data})=>({id,data:()=>structuredClone(data)}))});
const NEEDS=[{id:'acme-n1',status:'open'}];
const JOBS=[{id:'acme-1',title:'A'},{id:'beta-1',title:'B1'},{id:'beta-2',title:'B2'},{id:'core-1',title:'C'}];
const edit=(id,change)=>JOBS.map(j=>j.id===id?{...j,...change}:j);

async function open(project='acme'){
  const nodes={},subs={},on={},timers=[],draws=[],serialized=[];
  let box=null,held=null;
  const $=id=>nodes[id]||(nodes[id]=node('div'));
  const listen=(type,fn)=>{(on[type]||(on[type]=[])).push(fn)};
  const document={visibilityState:'visible',activeElement:null,addEventListener:listen,getElementById:()=>box};
  const location={hash:''};
  const localStorage={getItem:k=>k==='wb-project'?project:null,setItem(){}};
  const source=name=>({onSnapshot(ok,err){subs[name]={ok,err};return()=>{}},get:async()=>snap([])});
  const services={db:{collection:source,doc:source},user:{canEdit:()=>true},comments:null};
  const window={claude:{use:async name=>services[name]},addEventListener:listen};
  const renderLists=(needs,jobs)=>{
    draws.push(jobs);
    if(!held)return;
    document.activeElement=null;
    box={owner:held,selectionStart:0,selectionEnd:0,selectionDirection:'none',scrollTop:0,
      focus(){document.activeElement=this},
      setSelectionRange(s,e,d){this.selectionStart=s;this.selectionEnd=e;this.selectionDirection=d}};
  };
  const spy={stringify:v=>{serialized.push(v);return JSON.stringify(v)}};
  const names=['window','document','localStorage','location','$','el','renderLists','JSON','setTimeout','clearTimeout','setInterval'];
  const app=new Function(...names,code)(window,document,localStorage,location,$,node,renderLists,spy,()=>0,()=>{},(fn,ms)=>timers.push({fn,ms}));
  await app.start();
  subs.needs.ok(snap(NEEDS));subs.jobs.ok(snap(JOBS));
  assert.equal(draws.length,1);
  const count=fn=>{draws.length=serialized.length=0;fn();return draws.length};
  return {
    app,draws,serialized,document,box:()=>box,
    jobs:rows=>count(()=>subs.jobs.ok(snap(rows))),
    tick:()=>count(()=>timers.find(t=>t.ms===60e3).fn()),
    fail:()=>subs.jobs.err({code:'unavailable'}),
    go:hash=>{location.hash=hash;on.hashchange.forEach(f=>f())},
    draft:()=>{held={autofocus:true};app.hold(held);count(()=>app.setProj(project))},
    buttons:()=>$('proj').kids.filter(k=>k.tag==='button').map(k=>k.textContent)
  };
}

test('an edit in another project is kept in memory without a rebuild',async()=>{
  const p=await open();
  assert.equal(p.jobs(edit('beta-1',{title:'B1 new'})),0);
  assert.deepEqual(p.app.jobs().map(j=>j.title),['A','B1 new','B2','C']);
});

test('jobs outside the selected project are not serialized',async()=>{
  const p=await open();
  p.jobs(edit('beta-1',{title:'B1 new'}));
  const ids=p.serialized.flat().filter(x=>x.id).map(x=>x.id);
  assert.deepEqual([...new Set(ids)],['acme-1']);
});

test('adding or removing a job in another listed project does not rebuild',async()=>{
  const p=await open();
  assert.equal(p.jobs([...JOBS,{id:'beta-3',title:'B3'}]),0);
  assert.equal(p.app.jobs().length,5);
  assert.equal(p.jobs(JOBS),0);
  assert.equal(p.app.jobs().length,4);
});

test('switching project after a skipped rebuild shows the latest rows',async()=>{
  const p=await open();
  p.jobs(edit('beta-1',{title:'B1 new'}));
  p.go('#project=beta');
  assert.deepEqual(p.draws.at(-1).map(j=>j.title),['B1 new','B2']);
  p.app.setProj('all');
  assert.deepEqual(p.draws.at(-1).map(j=>j.title),['A','B1 new','B2','C']);
});

test('edits, additions, removals and moves in the selected project rebuild',async()=>{
  const moved=[edit('acme-1',{project:'beta'}),edit('beta-1',{project:'acme'})];
  const own=[edit('acme-1',{title:'A new'}),[...JOBS,{id:'acme-2',title:'A2'}],JOBS.slice(1)];
  for(const rows of [...own,...moved]){
    const p=await open();
    assert.equal(p.jobs(rows),1);
  }
});

test('a project appearing or disappearing rebuilds the project buttons',async()=>{
  const p=await open();
  assert.equal(p.jobs([...JOBS,{id:'delta-1',title:'D'}]),1);
  assert.deepEqual(p.buttons(),['All projects','acme','beta','core','delta']);
  assert.equal(p.jobs(JOBS.slice(0,3)),1);
  assert.deepEqual(p.buttons(),['All projects','acme','beta']);
});

test('the first snapshot after an error rebuilds even with nothing new in view',async()=>{
  const p=await open();
  p.fail();
  assert.equal(p.jobs(edit('beta-1',{title:'B1 new'})),1);
  assert.equal(p.jobs(JOBS),0);
});

test('the one-minute timer still rebuilds after a skipped rebuild',async()=>{
  const p=await open();
  assert.equal(p.jobs(edit('beta-1',{title:'B1 new'})),0);
  assert.equal(p.tick(),1);
  assert.equal(p.tick(),1);
});

test('a focused draft survives a skipped rebuild and is restored by a real one',async()=>{
  const p=await open();
  p.draft();
  const before=p.box();
  before.setSelectionRange(3,7,'forward');before.scrollTop=12;
  p.jobs(edit('beta-1',{title:'B1 new'}));
  assert.equal(p.box(),before);
  assert.equal(p.document.activeElement,before);
  p.jobs(edit('acme-1',{title:'A new'}));
  const after=p.box();
  assert.notEqual(after,before);
  assert.equal(p.document.activeElement,after);
  assert.deepEqual([after.selectionStart,after.selectionEnd,after.scrollTop],[3,7,12]);
});

test('with all projects shown, any change rebuilds and a repeat does not',async()=>{
  const p=await open('all');
  assert.equal(p.jobs(JOBS),0);
  assert.equal(p.jobs(edit('beta-1',{title:'B1 new'})),1);
});
