// Run with Node.js. Mock DOM controls, synthetic requests and a manual clock.
// No browser, network access, installation or live job is needed.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm=require('node:vm');
const read = f=>fs.readFileSync(path.join(__dirname,'..','app','static',f),'utf8');
const defer=()=>{let resolve,reject; const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}};
const turn=()=>new Promise(resolve=>setImmediate(resolve));

async function testMonitor(){
  const streams=[],events=[],calls=[],mode=[],batches=[],timers=new Map();
  let clock=42, id=0, completed=0, missing=0;
  class ES {constructor(url){this.url=url;streams.push(this)} close(){this.closed=true} emit(obj){this.onmessage({data:JSON.stringify(obj)})}}
  const ctx={window:{},console,Date:{now:()=>clock},EventSource:ES,
    setTimeout(fn,ms){timers.set(++id,[fn,ms]);return id},clearTimeout(i){timers.delete(i)}};
  vm.runInNewContext(read('monitor.js'),ctx);
  const tick=async()=>{assert.equal(timers.size,1);let [[k,[f,ms]]]=timers;timers.delete(k);clock+=ms;await f();await turn()};
  const opts={url:'/jobs/1',request:async url=>{calls.push(url);return events.shift()()},
    onState:(job,lines,reset)=>batches.push([job.status,[...lines],reset]),onStatus:m=>mode.push(m),
    onEnd:()=>completed++,onMissing:()=>missing++};
  const running={status:'running'};
  events.push(()=>({job:running,log_cursor:2,logs:['a','b'],log_reset:true}));
  const handle=ctx.window.watchPhenoJob(opts);
  await turn();
  assert.equal(streams[0].url,'/jobs/1/stream?after=2');
  streams[0].emit({job:running,log_cursor:3,new_logs:['b','c']});
  assert.deepEqual(batches.at(-1),['running',['c'],false]);
  await tick(); // no heartbeat for twelve seconds
  assert.ok(streams[0].closed);
  assert.equal(mode.at(-1),'poll');
  streams[0].emit({job:{status:"completed"}});
  assert.equal(completed,0);
  events.push(()=>{throw new Error("offline")},()=>({job:running,logs:['d'],log_cursor:4}));
  await tick();
  assert.equal(mode.at(-1),'offline');
  clock+=31000;
  await tick();
  assert.equal(calls.at(-1),'/jobs/1?after=3');
  assert.equal(streams.at(-1).url,'/jobs/1/stream?after=4');
  streams[1].onerror();
  events.push(()=>({job:{status:'completed'},logs:['e'],log_cursor:5}));
  await tick();
  assert.equal(completed,1);
  handle.refresh();assert.equal(timers.size,0);
  const slow=defer();
  events.push(()=>slow.promise);
  const old=ctx.window.watchPhenoJob(opts);
  old.close();
  slow.resolve({job:{status:'completed'}});
  await turn();assert.equal(completed,1);
  events.push(()=>{throw Object.assign(new Error("removed"),{status:404})});
  ctx.window.watchPhenoJob(opts);await turn();
  assert.equal(missing,1);assert.equal(timers.size,0);
  console.log("OK monitor, heartbeat timeout, cursor replay, reconnect, stale response, deleted task");
}

async function testForm(){
  const controls=new Map(), errors=[],jobs=[],responses=[],restarts=[];
  let preflight=null,holdRestart;
  const html=read('index.html');
  const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(ids.length,new Set(ids).size);
  class El {
    constructor(){
      this.handlers={};this.value="";this.dataset={};this.style={};
      const c=new Set();
      this.classList={toggle(k,b){if(b)c.add(k);else c.delete(k)},add:k=>c.add(k),remove:k=>c.delete(k),contains:k=>c.has(k)};
      this.parentElement={classList:this.classList};
    }
    addEventListener(k,f){this.handlers[k]=f}
    setAttribute(k,v){this[k]=v}
    querySelectorAll(){return []}
    checkValidity(){const n=Number(this.value);return Number.isInteger(n)&&n>=1&&n<=5000}
  }
  for (const id of ids) controls.set(id,new El());
  const el=k=>controls.get(k)||null;
  const document={getElementById:el,querySelectorAll:()=>[],querySelector:()=>null,addEventListener:()=>{}};
  const window={confirm:()=>true,createStartGuide:()=>({}),PhenoI18n:{t:z=>z,isEn:()=>false,message:s=>s}};
  const ctx={document,window,console,URLSearchParams,localStorage:{getItem:()=>null},fail:s=>errors.push(s),
    fetchFake:async(url,body)=>{
      if(url==='/api/jobs/j')return {job:preflight};
      if(url.startsWith('/api/jobs/j/resume?')){
        restarts.push([url,body.method]);
        return new Promise(resolve=>{holdRestart=resolve});
      }
      if(url==='/api/express/analyze')return responses.shift();
      if(['/api/jobs','/api/upstream/run-wsl'].includes(url)){
        jobs.push(JSON.parse(body.body));return {job:{id:'id'}}
      }
      throw new Error(url);
    }};
  const raw=read('app.js');
  const source=raw.replace('document.addEventListener("DOMContentLoaded", init);',
    'apiFetch=fetchFake;toast=(s,k)=>{if(k==="error")fail(s)}; selectJob=refreshJobList=async()=>{};window.test={state,resumeJob,cleanWorkDriveCache,bindExpressEvents,sendExpressJob,analyzeExpressAttachmentsUI,renderExpressAnalysisUI,updateMonitorUI,syncExpressSendButton,showConnection,addExpressPaths,addExpressGroupPaths,applyGenomeToTarget,resetExpressDraft};');
  vm.runInNewContext(source,ctx);
  const ui=window.test, st=ui.state, e=st.express;
  ui.bindExpressEvents();
  window.confirm=()=>false;
  await ui.cleanWorkDriveCache();
  assert.deepEqual(errors,[]);
  assert.equal(jobs.length,0);
  window.confirm=()=>true;
  el('express-n-bulk').value='38';el('express-n-wt-bulk').value='17';
  const data={ready:true,attachments:[],input_kind:'vcf',vcf_inspect:{samples:['WT','M'],n_samples:2},
    recommendation:{mode:'mutmap_plus',vcf_path:'test.vcf',sample1_index:0,sample2_index:1}};
  const before=defer(),after=defer();
  responses.push(before.promise,after.promise);
  e.paths=['first.vcf'];let p1=ui.analyzeExpressAttachmentsUI();
  assert.equal(el('btn-express-send').disabled,true);
  e.paths=['test.vcf'];let p2=ui.analyzeExpressAttachmentsUI();
  after.resolve(data);assert.equal(await p2,true);
  before.resolve({...data,ready:false});assert.equal(await p1,false);assert.equal(e.analysis,data);
  assert.equal(el('express-bulk-sizes').classList.contains('hidden'),false);
  await Promise.all([ui.sendExpressJob(),ui.sendExpressJob()]);
  assert.equal(jobs.length,1);
  assert.equal(jobs[0].n_wt_bulk,17);assert.equal(jobs[0].n_bulk,38);
  assert.equal(e.analysis,null);assert.equal(e.paths.length,0);assert.equal(e.wtPaths.length,0);assert.equal(e.mutPaths.length,0);assert.equal(e.selectedGenomeId,null);
  e.analysis=data;e.paths=['test.vcf'];e.sample1Index=0;e.sample2Index=1;
  el('express-n-bulk').value='38';el('express-n-wt-bulk').value='17';
  ui.renderExpressAnalysisUI();
  el('btn-express-swap').handlers.click();
  await ui.sendExpressJob();
  assert.deepEqual([jobs[1].sample1_name,jobs[1].sample2_name,jobs[1].n_wt_bulk,jobs[1].n_bulk],['M','WT',38,17]);
  e.analysis=data;e.paths=['test.vcf'];e.sample1Index=0;e.sample2Index=1;
  for (const bad of ['0','0.5','5001','']) {
    el('express-n-bulk').value=bad;await ui.sendExpressJob();assert.equal(jobs.length,2);
  }
  el('express-n-bulk').value='23';
  e.sample1Index=e.sample2Index;await ui.sendExpressJob();assert.equal(jobs.length,2);
  const clear=defer();responses.push(clear.promise);
  const pending=ui.analyzeExpressAttachmentsUI();
  el('btn-express-clear').handlers.click();
  clear.resolve(data);assert.equal(await pending,false);
  assert.equal(e.analysis,null);assert.equal(el('btn-express-send').disabled,true);
  e.paths=['a.vcf','b.vcf'];e.sample1Index=1;e.sample2Index=0;
  e.analysis={...data,vcf_inspect:{samples:['T1','T2'],wt_samples:['W1','W2'],n_samples:2},
    recommendation:{mode:'compare',compare_input_mode:'two_vcf',vcf_path:'b.vcf',wt_vcf_path:'a.vcf'}};
  ui.renderExpressAnalysisUI();assert.ok(el('btn-express-swap').classList.contains('hidden'));
  await ui.sendExpressJob();assert.deepEqual([jobs[2].sample1_name,jobs[2].sample2_name],['W2','T1']);
  const fq={...data,input_kind:'fastq',attachments:[{role:'fasta',path:'reference.fa',name:'reference.fa'}],
    fastq_analysis:{pairs:[{sample:'W',r1:'w_1',r2:'w_2'},{sample:'M',r1:'m_1',r2:'m_2'}]}};
  e.analysis=fq;st.upstreamEnv={can_run_wsl:true,tools:{fastp:true}};e.skipFastp=true;
  el('express-n-bulk').value='29';el('express-n-wt-bulk').value='11';
  await ui.sendExpressJob();
  assert.deepEqual([jobs[3].sample1_r1,jobs[3].sample2_r1,jobs[3].n_bulk,jobs[3].n_wt_bulk],['m_1','w_1',29,11]);
  e.analysis={...fq,attachments:[],ready_genomes:[{id:'unselected',ref_path:'other.fa'}]};
  await ui.sendExpressJob();assert.equal(jobs.length,4);
  ui.resetExpressDraft({silent:true});
  ui.addExpressPaths(['Arabidopsis_TAIR10.fa','Arabidopsis_TAIR10.gff3']);
  ui.addExpressPaths(['Zm-B73.fa']);
  assert.deepEqual(e.paths,['Zm-B73.fa']);
  ui.applyGenomeToTarget({id:'maize_b73',short_name:'Maize B73',is_ready:true,fasta_path:'hub_b73.fa',chrom_style:'1..10'},'express');
  assert.equal(e.paths.length,0);assert.equal(e.selectedGenomeId,'maize_b73');
  ui.addExpressGroupPaths('wt',['arab_wt_1.fq.gz','arab_wt_2.fq.gz']);
  ui.addExpressGroupPaths('wt',['maize_wt_1.fq.gz','maize_wt_2.fq.gz']);
  assert.deepEqual(e.wtPaths,['maize_wt_1.fq.gz','maize_wt_2.fq.gz']);
  ui.resetExpressDraft({silent:true});
  const job={id:'j',name:'N',progress:92,status:'running',elapsed_sec:710,worker_alive:true,idle_sec:599};
  ui.updateMonitorUI(job);assert.ok(!el("btn-resume-job").classList.contains('hidden'));
  assert.ok(el("mon-stall-banner").classList.contains("hidden"));
  assert.equal(el("btn-resume-job").textContent,"热重启");
  job.idle_sec=600;ui.updateMonitorUI(job);assert.ok(!el("btn-resume-job").classList.contains('hidden'));
  job.finalizing=true;ui.updateMonitorUI(job);assert.ok(el("btn-resume-job").classList.contains('hidden'));
  const failed={id:'j', name:'old run', status:'failed',progress:4,
    stage:'failed',stage_label:'运行失败',failed_stage:'upstream',failed_stage_label:'启动 WSL2',
    duration_sec:0.27,error:'WSL2 退出码 74',legacy_wsl_launch:true,
    stage_states:{upstream:'failed',prepare:'pending'},
    stages:[{id:'upstream',label:'FASTQ → VCF'},{id:'prepare',label:'VCF 预处理'}]};
  ui.updateMonitorUI(failed);
  ui.showConnection("finished");
  assert.equal(el("mon-connection").dataset.mode,"failed");
  assert.equal(el("mon-stage-text").textContent,'启动 WSL2');
  assert.equal(el("btn-resume-job").textContent,"用原参数重试");
  assert.equal(el("btn-resume-job").disabled,false);
  assert.equal(el("mon-error-box").textContent,'WSL2 退出码 74');
  assert.ok(el("mon-progress-fill").classList.contains("failed"));
  assert.match(el("mon-duration").textContent,/不到 1 秒/);
  assert.match(el("mon-activity").textContent,/尚未开始比对/);
  assert.match(el("stage-stepper").innerHTML,/stage-node failed[\s\S]*FASTQ → VCF[\s\S]*stage-node pending[\s\S]*VCF 预处理/);
  window.PhenoI18n.t=(z,en)=>en;
  window.PhenoI18n.isEn=()=>true;
  ui.updateMonitorUI(failed);
  assert.equal(el("btn-resume-job").textContent,"Retry with same settings");
  window.PhenoI18n.t=z=>z;
  window.PhenoI18n.isEn=()=>false;
  const early={id:'j',status:'running',stage:'upstream',stage_label:'启动 WSL2',progress:4,idle_sec:91,worker_alive:true};
  ui.updateMonitorUI(early);
  assert.match(el("mon-stall-banner").textContent,/90 秒/);
  assert.ok(!el("btn-resume-job").classList.contains('hidden'));
  const live={...early,name:"SC247_CleanData_MutMap",stage_label:'上游基因组比对与去重',progress:14,
              idle_sec:32,elapsed_sec:37,run_no:0,eta_sec:117};
  st.activeJobId="j";
  ui.updateMonitorUI(live);
  const resume=el("btn-resume-job"), cancel=el("btn-cancel-job"), dialog=el("restart-dialog");
  assert.ok(!resume.classList.contains('hidden'));
  assert.ok(!cancel.classList.contains('hidden'));
  assert.match(html,/id="btn-resume-job"[^>]*>热重启<\/button>\s*<button id="btn-cancel-job"/);
  assert.ok(el("mon-stall-banner").classList.contains("hidden"));
  assert.match(el("mon-duration").textContent,/暂无法估算/);
  window.confirm=()=>false;
  await ui.resumeJob('j',true);
  assert.equal(restarts.length,0);
  dialog.showModal=()=>{dialog.open=true};
  const answer=value=>{dialog.open=false;dialog.returnValue=value;dialog.handlers.close()};
  const keep=ui.resumeJob('j',true);
  assert.equal(dialog.open,true);
  assert.match(el("restart-tip").textContent,/从头比对/);
  assert.match(el("restart-job").textContent,/SC247/);
  answer("cancel"); await keep;
  assert.equal(restarts.length,0);
  for(const changed of [{...live,status:"completed"},{...live,run_no:1},{...live,finalizing:true}]){
    preflight=changed;
    const attempt=ui.resumeJob('j',true);
    answer("restart");await attempt;
    assert.equal(restarts.length,0);
  }
  preflight=live;
  const action=ui.resumeJob("j",true);
  await ui.resumeJob("j",true);
  answer("restart");
  await new Promise(r=>setImmediate(r));
  assert.equal(restarts.length,1);
  assert.equal(restarts[0][1],"POST");
  assert.equal(restarts[0][0],"/api/jobs/j/resume?expected_run=0&expected_status=running");
  assert.ok(resume.disabled && cancel.disabled);
  ui.updateMonitorUI(live);
  await ui.resumeJob("j",true);
  assert.ok(resume.disabled && cancel.disabled);
  assert.equal(restarts.length,1);
  holdRestart({recovered_instantly:false});
  await action;
  assert.ok(!resume.disabled && !cancel.disabled);
  const again={...live,run_no:1,reused_steps:{ref:1,bam:1,chunks:3},aligned_samples:1};
  ui.updateMonitorUI(again);
  assert.match(el("mon-restart-note").textContent,/第 1 次续跑.*参考索引.*1 个样本.*3 个变异分块/);
  assert.match(el("mon-activity").textContent,/已完成 1 个样本/);
  window.PhenoI18n.t=(z,en)=>en;
  ui.updateMonitorUI(live);
  assert.equal(resume.textContent,"Restart");
  window.PhenoI18n.t=z=>z;
  ui.updateMonitorUI({...live,status:"queued"}); assert.ok(resume.classList.contains("hidden"));
  ui.updateMonitorUI({...live,stage:"finalize"}); assert.ok(resume.classList.contains("hidden"));
  ui.updateMonitorUI({...live,status:"cancelled"}); assert.equal(resume.textContent,"从断点继续");
  ui.updateMonitorUI({...live,status:"completed"}); assert.ok(resume.classList.contains("hidden"));
  console.log("OK monitor at 14%, dialog, cancel, duplicate click, stale run, transition, reuse summary, language");
  ui.updateMonitorUI({...early,status:'completed',progress:100,duration_sec:7320});
  assert.ok(el("mon-error-box").classList.contains('hidden'));
  assert.ok(!el("mon-progress-fill").classList.contains("failed"));
  assert.match(el("mon-duration").textContent,/2 小时 2 分/);
  console.log('OK FASTQ startup failure, retry, language, idle threshold, stage and duration controls');
  assert.deepEqual(errors,[]);
  console.log('OK form, duplicate IDs, races, clear, swap, validation, VCF/FASTQ payloads, two VCFs, reference choice, idle status');
}
(async()=>{await testMonitor();await testForm()})().catch(e=>{console.error(e);process.exitCode=1});
