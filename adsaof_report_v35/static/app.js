'use strict';
const $=id=>document.getElementById(id), $$=s=>Array.from(document.querySelectorAll(s));
const TODAY=document.querySelector('meta[name="app-today"]').content;
const APP_MODE=document.querySelector('meta[name="app-mode"]').content;
let csrf=document.querySelector('meta[name="csrf"]').content,boot=null,data=null,visibleSub2=[],busyCount=0,toastTimer,refreshing=false,historyPage=1,historySearch="",rangeTimer,rangeRequest=0,lastReportRange=null;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const n=v=>v===null||v===undefined?'—':Number(v).toLocaleString('th-TH',{maximumFractionDigits:0});
const money=v=>v===null||v===undefined?'—':(Number(v)<0?'−':'')+'฿'+Math.abs(Number(v)).toLocaleString('th-TH',{minimumFractionDigits:2,maximumFractionDigits:2});
const money0=v=>v==null?'—':(Number(v)<0?'−':'')+'฿'+Math.abs(Number(v)).toLocaleString('th-TH',{maximumFractionDigits:0});
const signedMoney0=v=>v==null?'—':(Number(v)>0?'+':'')+money0(v);
const pct=v=>v===null||v===undefined?'—':Number(v).toFixed(2)+'%';
const color=v=>v===null||v===undefined?'':Number(v)<0?'negative':'positive';
const statusClass=v=>v==='กำไร / ติดตาม'?'positive':v==='ดี'?'good':v==='เฝ้าระวัง'?'watch':v==='ควรพิจารณาหยุด'?'negative':'';
const labelKind={orders:'คำสั่งซื้อ',clicks:'คลิก Shopee',ads:'Facebook Ads'};
const show=(id,yes=true)=>$(id).hidden=!yes;
function toast(msg,error=false){const t=$('toast');t.textContent=msg;t.className=error?'error':'';t.style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.style.display='none',5500)}
function loading(on,text='กำลังโหลดข้อมูล…'){busyCount=Math.max(0,busyCount+(on?1:-1));$('loadingText').textContent=text;show('loading',busyCount>0)}
async function api(path,body,quiet=false){
 const options={credentials:'same-origin',headers:{'X-CSRF-Token':csrf}};
 if(body!==undefined){options.method='POST';if(body instanceof FormData)options.body=body;else{options.headers['Content-Type']='application/json';options.body=JSON.stringify(body)}}
 const res=await fetch('/api/'+path,options);const j=await res.json();
 if(!res.ok){if(res.status===401&&path!=='login'){showLogin();}const err=new Error(j.error||'เกิดข้อผิดพลาด');err.status=res.status;throw err}return j;
}
function updateHeaderOffset(){const header=$('reportHeader');if(header&&header.offsetHeight)document.documentElement.style.setProperty('--report-offset',(header.offsetHeight+15)+'px')}
function goTo(id){updateHeaderOffset();const target=$(id);if(!target)return;$$('#nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+id));document.querySelector('.sidebar').classList.remove('open');$('menuToggle').setAttribute('aria-expanded','false');const header=$('reportHeader');const top=window.scrollY+target.getBoundingClientRect().top-header.offsetHeight-15;window.scrollTo({top:Math.max(0,top),behavior:'instant'});}
function showLogin(){const hadSession=!!boot;show('workspace',false);show('login');boot=null;data=null;visibleSub2=[];if(hadSession)location.reload()}
function obj(form){return Object.fromEntries(new FormData(form).entries())}
function selectedAccount(){const v=$('accountFilter').value;return v==='all'?(scopedAccounts().find(a=>a.active||boot.member.role==='admin')?.id||''):v}
function setRangeError(message=''){
 const error=$('rangeError');error.textContent=message;error.hidden=!message;
 for(const id of ['dateFrom','dateTo'])$(id).setAttribute('aria-invalid',String(Boolean(message)));
}
function setReportRange(start,end,syncDraft=true){
 $('start').value=start;$('end').value=end;$('goalMonth').value=end.slice(0,7);
 if(syncDraft){$('dateFrom').value=start;$('dateTo').value=end;setRangeError()}
}
function setupDate(){setReportRange(TODAY.slice(0,7)+'-01',TODAY);$$('input[name=day]').forEach(x=>x.value=TODAY)}
function validDraft(){
 const start=$('dateFrom').value,end=$('dateTo').value;
 if(!start||!end){setRangeError('เลือกวันที่เริ่มต้นและสิ้นสุด');return false}
 const days=(Date.parse(end+'T00:00:00Z')-Date.parse(start+'T00:00:00Z'))/86400000;
 if(!Number.isFinite(days)||days<0){setRangeError('วันที่เริ่มต้นต้องไม่เกินวันที่สิ้นสุด');return false}
 if(days>365){setRangeError('เลือกช่วงวันที่ไม่เกิน 366 วัน');return false}
 setRangeError();return true;
}
async function applyReportRange(){
 clearTimeout(rangeTimer);const request=++rangeRequest;if(!boot||!validDraft())return;
 const start=$('dateFrom').value,end=$('dateTo').value;
 setReportRange(start,end,false);
 const loaded=await load(false,true);
 if(request!==rangeRequest)return;
 if(loaded){setRangeError();goTo('performance')}
 else if(boot&&lastReportRange){
  const {start,end,month}=lastReportRange;$('start').value=start;$('end').value=end;$('goalMonth').value=month;
  setRangeError('ยังแสดงผลช่วงเดิม · กดดูผลเพื่อลองใหม่');
 }
}
function queueRangeChange(){
 clearTimeout(rangeTimer);++rangeRequest;
 if(validDraft())rangeTimer=setTimeout(applyReportRange,260);
}
function accountLabel(a){return a.name+(boot.member.role==='admin'?' · '+a.owner_name:'')+(a.active?'':' (ระงับ)')}
function scopedAccounts(){const owner=$('ownerFilter').value;return boot.accounts.filter(a=>boot.member.role!=='admin'||owner==='all'||a.owner_id===owner)}
function accountChoices(){
 const admin=boot.member.role==='admin',owner=$('ownerFilter').value;
 $('ownerFilterLabel').hidden=!admin;
 $('ownerFilter').innerHTML='<option value="all">ทุกผู้ใช้</option>'+boot.owners.map(a=>'<option value="'+esc(a.id)+'">'+esc(a.display_name+' · '+a.email+(a.active?'':' (ระงับ)'))+'</option>').join('');
 if(admin&&boot.owners.some(x=>x.id===owner))$('ownerFilter').value=owner;
 const old=$('accountFilter').value,active=scopedAccounts().filter(a=>a.active||admin);
 $('accountFilter').innerHTML='<option value="all">'+(admin?'ทุกบัญชีที่เลือก':'ทุกบัญชีของฉัน')+'</option>'+active.map(a=>'<option value="'+esc(a.id)+'">'+esc(accountLabel(a))+'</option>').join('');
 if(active.some(a=>a.id===old))$('accountFilter').value=old;
 $$('.account-choice').forEach(el=>{
  const prev=el.value,available=active.some(a=>a.id===prev);
  // Never silently reassign a draft or selected upload to another account when one disappears.
  if(prev&&!available&&el.form){
   const f=el.form;f.reset();if(f.elements.id)f.elements.id.value='';
   if(f.elements.day)f.elements.day.value=TODAY;
   if(f.id==='uploadForm'){$('uploadResults').innerHTML='';show('viewUploadResults',false)}
  }
  el.innerHTML=active.map(a=>'<option value="'+esc(a.id)+'">'+esc(accountLabel(a))+'</option>').join('');
  el.value=available?prev:selectedAccount();
 });
 const editor=$('accountForm');if(editor.elements.id.value&&!boot.accounts.some(a=>a.id===editor.elements.id.value)){editor.reset();editor.elements.id.value='';show('accountEditor',false)}
 const mf=$('memberForm');if(mf.elements.id.value&&!boot.members.some(m=>m.id===mf.elements.id.value)){mf.reset();mf.elements.id.value='';mf.elements.email.readOnly=false}
 $('accountOwnerLabel').hidden=!admin;$('accountOwner').disabled=!admin;
 $('transferHint').hidden=!admin;
 renderAccounts();
}
function syncForms(){if($('accountFilter').value!=='all')$$('.account-choice').forEach(x=>x.value=$('accountFilter').value)}
function renderAccounts(){
 $('accountCards').innerHTML=scopedAccounts().map(a=>'<div class="account-card '+(a.id===$('accountFilter').value?'active':'')+'" data-account="'+esc(a.id)+'"><span class="avatar">'+esc(a.name.slice(0,2).toUpperCase())+'</span><div class="account-name"><strong>'+esc(a.name)+'</strong><small>'+(a.active?'พร้อมนำเข้า':'ระงับ')+'</small>'+(boot.member.role==='admin'?'<small>เจ้าของ: '+esc(a.owner_name)+'</small>':'')+'</div>'+'<div class="account-actions"><button type="button" class="ghost compact-action" data-edit-account="'+esc(a.id)+'" title="แก้ไขบัญชี" aria-label="แก้ไขบัญชี '+esc(a.name)+'">แก้ไข</button><button type="button" class="delete-action" data-delete-account="'+esc(a.id)+'" title="ลบบัญชี" aria-label="ลบบัญชี '+esc(a.name)+'">ลบ</button></div>'+'</div>').join('')||'<p class="empty">ยังไม่มีบัญชีในขอบเขตนี้'+' · กดเพิ่มบัญชีเพื่อเริ่มต้น'+'</p>';
}
function editAccount(r=null){
 const f=$('accountForm');f.reset();f.elements.id.value=r?.id||'';f.elements.name.value=r?.name||'';f.elements.active.value=String(r?!!r.active:true);
 const owners=boot.owners.filter(x=>x.active||x.id===r?.owner_id);
 $('accountOwner').innerHTML=owners.map(x=>'<option value="'+esc(x.id)+'">'+esc(x.display_name+' · '+x.email+(x.active?'':' (ระงับ)'))+'</option>').join('');
 if(r?.owner_id&&!owners.some(x=>x.id===r.owner_id))$('accountOwner').insertAdjacentHTML('afterbegin','<option value="'+esc(r.owner_id)+'">เจ้าของเดิม (ไม่พบสมาชิก)</option>');
 if(boot.member.role==='admin')$('accountOwner').value=r?.owner_id||($('ownerFilter').value!=='all'&&owners.some(x=>x.id===$('ownerFilter').value&&x.active)?$('ownerFilter').value:boot.member.id);
 $('accountEditorTitle').textContent=r?'แก้ไขบัญชี Shopee':'เพิ่มบัญชี Shopee';show('accountEditor');$('accountEditor').scrollIntoView({block:'center'});f.elements.name.focus();
}
async function bootstrap(initial=false){
 boot=await api('bootstrap');show('login',false);show('workspace');$('profileName').textContent=boot.member.display_name;$('profileRole').textContent=(boot.member.role==='admin'?'ผู้ดูแลระบบ':'สมาชิก · ข้อมูลส่วนตัว')+(APP_MODE==='cloud'?' · ออนไลน์':'');$('avatar').textContent=boot.member.display_name.slice(0,2).toUpperCase();
 $$('[data-admin]').forEach(el=>el.hidden=boot.member.role!=='admin');$('modeLabel').textContent=APP_MODE==='cloud'?'Cloud · บันทึกออนไลน์':'SQLite · คอมหลัก';renderSync(boot.sync);accountChoices();
 if(initial){setupDate();if(boot.latest)setReportRange(boot.latest.slice(0,7)+'-01',boot.latest)}
 for(const [k,v] of Object.entries(boot.rates))$('settingsForm').elements[k].value=v;
 if(boot.member.role==='admin')renderMembers();
 await load();
 if(initial)goTo("uploads");
}
async function load(background=false,keepRange=false){
 if(!boot)return false;
 if(refreshing&&background)return false;
 while(refreshing&&boot)await new Promise(resolve=>setTimeout(resolve,40));
 if(!boot)return false;refreshing=true;if(!background)loading(true);
 try{
  const next=await api('bootstrap');if(!boot)return false;
  boot=next;accountChoices();renderSync(boot.sync);$$('[data-admin]').forEach(el=>el.hidden=boot.member.role!=='admin');if(boot.member.role==='admin')renderMembers();
  const start=$('start').value,end=$('end').value,month=$('goalMonth').value;
  if(!start||!end||!month)throw new Error('กรุณาเลือกวันที่และเดือน');
  const scope={start,end,month,account:$('accountFilter').value,owner:$('ownerFilter').value,history_page:historyPage,history_search:historySearch};
  const result=await api('dashboard?'+new URLSearchParams(scope));if(!boot)return false;
  if(scope.owner!==$('ownerFilter').value||scope.account!==$('accountFilter').value||scope.start!==$('start').value||scope.end!==$('end').value||scope.month!==$('goalMonth').value||scope.history_page!==historyPage||scope.history_search!==historySearch)return false;
  data=result;historyPage=result.history_page;lastReportRange={start,end,month};render();if(boot)refreshSync();$('updated').textContent='อัปเดต '+new Date().toLocaleString('th-TH',{hour:'2-digit',minute:'2-digit'});return true;
 }catch(e){if(!background)toast(e.message,true);return false}
 finally{refreshing=false;if(!background)loading(false)}
}

function kpi(title,val,detail,icon,cls='',exact=''){return '<article class="kpi" title="'+esc(exact||title)+'"><span class="kpi-icon">'+icon+'</span><small>'+title+'</small><b class="'+cls+'">'+val+'</b><p>'+detail+'</p></article>'}
function netRow(k,v){return '<div class="net-row"><span>'+k+'</span><strong>'+v+'</strong></div>'}
function detail(k,v,right='',highlight=false,kind=''){return '<div class="detail-row '+(highlight?'highlight ':'')+kind+'"><div class="detail-key"><i class="detail-dot" aria-hidden="true"></i><div><small>'+k+'</small><b>'+v+'</b></div></div><strong>'+right+'</strong></div>'}
function render(){
 const t=data.total;
 const range=$('start').value+' ถึง '+$('end').value;
 const label=$('accountFilter').selectedOptions[0]?.textContent||'บัญชีที่เลือก';
 $('netRange').textContent=label+' · '+range;$('commissionRange').textContent=label+' · '+range;
 $('sub2Range').textContent='ข้อมูลจากรายงานจริง · '+range;
 $('coverage').innerHTML='<span class="chip">ออเดอร์ '+n(data.coverage.orders)+' บัญชี-วัน</span><span class="chip">Facebook '+n(data.coverage.ads)+' บัญชี-วัน</span><span class="chip">คลิก Shopee '+n(data.coverage.clicks)+' บัญชี-วัน</span>'+(data.aligned?'<span class="pill positive">วันที่รายงานตรงกัน</span>':'<span class="pill watch">แหล่งข้อมูลไม่ครบบางวัน · กำไรเป็นผลจากข้อมูลที่มี</span>');
 $('kpis').innerHTML=kpi('ค่าโฆษณา Facebook',money0(t.spend),'รวม VAT '+money(t.cost),'฿','',money(t.spend))+kpi('ยอด Visitor',t.vst_entries?n(t.vst):'—',t.vst_entries?'% Visitor / คลิก FB '+pct(t.vst_fb):'ยังไม่บันทึก VST','V')+kpi('รายได้ทั้งหมด',money0(t.income),'ค่าคอม '+money(t.commission)+' · รายได้เพิ่ม '+money(t.extra),'C','',money(t.income))+kpi('กำไร / ขาดทุน (รวมรายได้เพิ่ม)',signedMoney0(t.profit),'ROI '+pct(t.roi)+' · ก่อนค่าบริการ/หัก ณ ที่จ่าย','±',color(t.profit),money(t.profit));
 $('netTotal').textContent=signedMoney0(t.net);$('netTotal').title=money(t.net);$('netTotal').className='net-number '+color(t.net);$('netTotal').closest('.net-card').classList.toggle('gain',t.net>0);$('netTotal').closest('.net-card').classList.toggle('loss',t.net<0);
 $('netList').innerHTML=netRow('รายได้รวม',money(t.income))+netRow('ค่าแอดรวม VAT',money(-t.cost))+netRow('ค่าบริการประมาณการ',money(-t.fee))+netRow('หัก ณ ที่จ่ายประมาณการ',money(-t.withholding));
 $('donutValue').textContent=money(t.commission);let base=Math.max(0,t.shopee)+Math.max(0,t.seller),part=base?Math.max(0,t.shopee)/base*100:0;
 $('donut').style.background=base?'conic-gradient(#246ed4 0 '+part+'%, #42b4de '+part+'% 100%)':'#e3edf6';
 $('commissionDetail').innerHTML=detail('ยอดขายรวม (GMV)',money(t.gmv),n(t.orders)+' ออเดอร์',true)+detail('ค่าคอม Shopee (AC)',money(t.shopee),base?pct(part):'—')+detail('ค่าคอมผู้ขาย (AD)',money(t.seller),base?pct(100-part):'—',false,'seller')+detail('ค่าคอมที่ยืนยันแล้ว',money(t.confirmed_commission),'',false,'confirmed');
 const dmap={};data.daily.forEach(r=>{const d=dmap[r.day]||{cost:0,commission:0};d.cost+=r.cost;d.commission+=r.commission;dmap[r.day]=d});const dr=Object.entries(dmap).sort(([a],[b])=>a.localeCompare(b));const max=Math.max(1,...dr.flatMap(([k,v])=>[v.cost,v.commission]));
 $('trend').innerHTML=dr.length?dr.map(([k,v])=>'<div class="bar-group" title="'+esc(k+' · ค่าแอด '+money(v.cost)+' · ค่าคอม '+money(v.commission))+'"><i style="height:'+Math.max(0,v.cost/max*100)+'%"></i><i style="height:'+Math.max(0,v.commission/max*100)+'%"></i><span>'+esc(k.slice(5))+'</span></div>').join(''):'<div class="empty">ยังไม่มีข้อมูลช่วงนี้</div>';
 renderTables();renderVisitors();renderIncome();renderNotes();renderGoals();renderHistory();
 $('sub1Options').innerHTML=[...new Set(data.sub1.map(r=>r.sub1))].map(v=>'<option value="'+esc(v)+'"></option>').join('');
}
function colGroup(k){return ['fb_clicks','clicks','shopee_fb','vst','vst_fb','cost_vst'].includes(k)?'group-traffic':['orders','order_cost_pct','commission','spend','cost'].includes(k)?'group-money':['profit','roi','recommendation'].includes(k)?'group-result':''}
function colClass(c){return (c.left?'text ':'')+'col-'+(c.k||'action')+' '+colGroup(c.k)}
function table(id,cols,rows){$(id).innerHTML=rows.length?'<table><thead><tr>'+cols.map(c=>'<th scope="col" class="'+colClass(c)+'">'+esc(c.h)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr class="'+(id==='sub2Table'?'row-'+statusClass(r.recommendation):'')+'">'+cols.map(c=>'<td class="'+colClass(c)+' '+(c.cls?c.cls(r):'')+'">'+(c.html?c.html(r):esc(c.f?c.f(r[c.k],r):r[c.k]??'—'))+'</td>').join('')+'</tr>').join('')+'</tbody></table>':'<div class="empty">ไม่พบข้อมูลในช่วงวันที่ที่เลือก</div>'}
const C=(h,k,f,left=false,cls)=>({h,k,f,left,cls});
const numericCols=[C('ค่าแอด','spend',(v,r)=>r.sources&&!r.sources.includes('ads')?'—':money(v)),C('ค่าแอด + VAT','cost',(v,r)=>r.sources&&!r.sources.includes('ads')?'—':money(v)),C('คลิก FB','fb_clicks',(v,r)=>r.sources&&!r.sources.includes('ads')?'—':n(v)),C('คลิก Shopee','clicks',(v,r)=>r.sources&&!r.sources.includes('clicks')?'—':n(v)),C('% Shopee / FB','shopee_fb',pct)];
const conversionCols=[C('ออเดอร์','orders',(v,r)=>r.sources&&!r.sources.includes('orders')?'—':n(v)),C('%ออเดอร์/ค่าแอดรวม VAT','order_cost_pct',pct),C('ค่าคอม','commission',(v,r)=>r.sources&&!r.sources.includes('orders')?'—':money(v)),C('กำไร/ขาดทุน','profit',money,false,r=>color(r.profit)),C('ROI','roi',pct,false,r=>color(r.roi))];
const vstCols=[C('VST','vst',(v,r)=>r.vst_entries?n(v):'ยังไม่กรอก'),C('%VST/FB','vst_fb',pct),C('Cost/VST','cost_vst',money)];
const acctCol=C('บัญชี','account_name',null,true);
function renderTables(){
 table('dailyTable',[C('วันที่','day',null,true),acctCol,...numericCols,...vstCols,...conversionCols,C('แหล่งข้อมูล','sources',v=>v.map(k=>labelKind[k]).join(' · '),true)],data.daily);
 const t=data.total;$('dailySummary').innerHTML='รวมช่วงที่เลือก <b>'+money(t.spend)+'</b><span>ค่าแอดรวม VAT '+money(t.cost)+'</span><span>คลิก FB '+n(t.fb_clicks)+'</span><span>ออเดอร์ '+n(t.orders)+'</span><span>ค่าคอม '+money(t.commission)+'</span>';
 table('sub1Table',[C('Sub ID 1','sub1',null,true),acctCol,...numericCols,...vstCols,...conversionCols],data.sub1);renderSub2();
}
function renderSub2(){if(!data)return;const s1=$('search1').value.trim().toUpperCase(),s2=$('search2').value.trim().toUpperCase(),sort=$('sortSub').value;
 visibleSub2=data.sub2.filter(r=>r.sub1.toUpperCase().includes(s1)&&r.sub2.toUpperCase().includes(s2)).sort((a,b)=>(b[sort]??-Infinity)-(a[sort]??-Infinity));$('subCount').textContent=visibleSub2.length+' รายการ';
 const rateCol={k:'order_cost_pct',h:'ออเดอร์ / ค่าแอด+VAT',html:r=>'<span class="ratio-badge '+(r.order_cost_pct==null?'':r.order_cost_pct>=10?'high':'low')+'" title="ออเดอร์ต่อค่าแอดรวม VAT">'+esc(pct(r.order_cost_pct))+'</span>'};
 table('sub2Table',[C('Sub ID 2','sub2',null,true),C('Sub ID 1','sub1',null,true),acctCol,...numericCols.slice(2),conversionCols[0],rateCol,conversionCols[2],numericCols[0],numericCols[1],conversionCols[3],conversionCols[4],{k:'recommendation',h:'คำแนะนำ',html:r=>'<span class="pill '+statusClass(r.recommendation)+'">'+esc(r.recommendation)+'</span>'},{h:'หมายเหตุ',html:r=>'<button type="button" class="outline" data-note-index="'+visibleSub2.indexOf(r)+'">เปิด'+(r.note_count?' ('+r.note_count+')':'')+'</button>'}],visibleSub2);
}
function renderVisitors(){table('visitorTable',[C('วันที่','day',null,true),acctCol,C('Sub ID 1','sub1',null,true),C('VST','vst',n),{h:'จัดการ',html:r=>'<button class="outline" data-visitor-edit="'+data.visitors.indexOf(r)+'">แก้ไข</button>'+(boot.member.role==='admin'?' <button class="ghost negative" data-visitor-delete="'+data.visitors.indexOf(r)+'">ลบ</button>':'')}],data.visitors||[])}
function renderIncome(){$('incomeTotal').innerHTML='<span>รวมรายได้เพิ่มเติมตามช่วงวันที่</span><strong>'+money(data.total.extra)+'</strong>';table('incomeTable',[C('วันที่','day',null,true),acctCol,C('รายได้','name',null,true),C('จำนวน','amount',money),C('สถานะ','status',v=>v==='paid'?'จ่ายแล้ว':'ยังไม่จ่าย',true),C('หมายเหตุ','note',null,true),{h:'จัดการ',html:r=>'<button class="outline" data-income-edit="'+esc(r.id)+'">แก้ไข</button> <button class="ghost negative" data-income-delete="'+esc(r.id)+'">ลบ</button>'}],data.incomes)}
function renderNotes(){table('notesTable',[C('วันที่','day',null,true),acctCol,C('Sub ID 1','sub1',null,true),C('Sub ID 2','sub2',null,true),C('หมายเหตุ','note',null,true),{h:'แก้ไข',html:r=>'<button class="outline" data-note-edit="'+data.notes.indexOf(r)+'">แก้ไข</button>'}],data.notes)}
function renderGoals(){for(const half of [1,2]){const rows=data.goals.filter(x=>x.half===half);$('goal'+half).innerHTML=rows.length?rows.map(x=>'<div class="goal-card"><div class="goal-head"><div><b>'+esc(x.sub1)+'</b><small class="muted"> · '+esc(x.account_name)+'</small></div><div class="goal-actions"><button class="outline" data-goal="'+data.goals.indexOf(x)+'">แก้เป้า</button>'+(x.saved&&boot.member.role==='admin'?' <button class="ghost negative" data-goal-delete="'+data.goals.indexOf(x)+'">ลบเป้า</button>':'')+'</div></div><div class="goal-metrics">'+[['spend','ค่าแอด',money],['orders','ออเดอร์',n],['vst','VST',n]].map(([k,h,f])=>{const a=x.actual[k],t=x.target[k],p=t?Math.max(0,Math.min(100,a/t*100)):0;return '<div class="goal-metric">'+h+'<b>'+f(a)+'</b><small>เป้า '+f(t)+'</small><div class="progress"><span style="width:'+p+'%"></span></div><small class="'+(t&&a>=t?'positive':'muted')+'">'+(t?(a>=t?'เกินเป้า '+f(a-t):'เหลือ '+f(t-a)):'ยังไม่ได้ตั้งเป้า')+'</small></div>'}).join('')+'</div></div>').join(''):'<p class="empty">ไม่พบข้อมูลในรอบนี้</p>'}}
function renderHistory(){
 $('historyCount').textContent=n(data.history_total)+' ไฟล์';
 $('historyPage').textContent='หน้า '+data.history_page+' / '+data.history_pages;
 $('historyPrev').disabled=data.history_page<=1;$('historyNext').disabled=data.history_page>=data.history_pages;
 table('historyTable',[
  {h:'จัดการ',html:r=>'<div class="file-actions">'+(r.archived?'<a class="outline" title="ดาวน์โหลดต้นฉบับ" href="/api/archive/'+encodeURIComponent(r.id)+'">ดาวน์โหลด</a>':'')+'<button type="button" class="file-delete" data-import-delete="'+esc(r.id)+'" title="ลบไฟล์และข้อมูลที่ยังใช้งาน">ลบ</button>'+(r.archived&&boot.member.role==='admin'?'<button type="button" class="ghost" data-reprocess="'+esc(r.id)+'">นำเข้าใหม่</button>':'')+'</div>'},
  C('ชื่อไฟล์','filename',null,true),acctCol,C('ประเภท','kind',v=>labelKind[v],true),C('ช่อง','slot',n),
  C('วันที่รายงาน','dates',v=>v.join(', '),true),
  {h:'สถานะ',html:r=>r.active_rows?'<span class="pill positive">'+n(r.active_rows)+' แถวที่ใช้งาน</span>':'<span class="pill">ถูกแทนที่ / ไม่มีข้อมูลใช้งาน</span>'},
  C('เวลาอัปโหลด','created_at',null,true)
 ],data.history)
}

function renderMembers(){
 $('memberCount').textContent=boot.members.length+' สมาชิก';
 table('membersTable',[C('ชื่อ','display_name',null,true),C('อีเมล','email',null,true),{h:'สิทธิ์',html:r=>'<span class="pill '+(r.role==='admin'?'good':'')+'">'+esc(r.role==='admin'?'Admin':'User')+'</span>'},{h:'สถานะ',html:r=>'<span class="pill '+(r.active?'positive':'watch')+'">'+(r.active?'ใช้งาน':'ระงับ')+'</span>'},C('บัญชี Shopee','id',(id)=>n(boot.accounts.filter(a=>a.owner_id===id).length)),{h:'จัดการ',html:r=>'<div class="member-actions"><button class="outline" data-view-member="'+esc(r.id)+'">ดูข้อมูล</button><button class="ghost" data-member="'+esc(r.id)+'">แก้ไข</button>'+(r.role==='user'?'<button class="delete-action" data-delete-member="'+esc(r.id)+'" aria-label="ลบสมาชิก '+esc(r.display_name)+'">ลบ</button>':'')+'</div>'}],boot.members)
}
function changeOwner(id){historyPage=1;$('ownerFilter').value=id;$('accountFilter').value='all';accountChoices();syncForms();show('accountEditor',false);$('incomeForm').elements.id.value='';load();goTo('performance')}
function fill(form,values){for(const [k,v] of Object.entries(values)){if(form.elements[k])form.elements[k].value=v??''}}
async function action(path,body,success,reboot=false){loading(true,'กำลังบันทึก…');try{await api(path,body);toast(success);if(reboot)await bootstrap();else await load();return true}catch(e){toast(e.message,true);return false}finally{loading(false)}}
function bindForm(id,path,transform=x=>x,after=null,reboot=false){$(id).addEventListener('submit',async e=>{e.preventDefault();try{const form=e.currentTarget,b=transform(obj(form));if(await action(path,b,'บันทึกสำเร็จ',reboot)&&after)after(form)}catch(x){toast(x.message,true)}})}
$('loginForm').addEventListener('submit',async e=>{e.preventDefault();loading(true,'กำลังเข้าสู่ระบบ…');try{const form=e.currentTarget;const r=await api('login',obj(form));csrf=r.csrf;form.reset();await bootstrap(true);toast('เข้าสู่ระบบสำเร็จ')}catch(err){toast(err.message,true)}finally{loading(false)}});
$('showPassword').addEventListener('click',()=>{const x=$('loginForm').elements.password;x.type=x.type==='password'?'text':'password';$('showPassword').textContent=x.type==='password'?'แสดง':'ซ่อน'});
$('logout').addEventListener('click',async()=>{try{const r=await api('logout',{});csrf=r.csrf;showLogin();window.scrollTo(0,0)}catch(e){toast(e.message,true)}});
$('reportFilters').addEventListener('submit',e=>{e.preventDefault();applyReportRange()});
for(const id of ['dateFrom','dateTo'])$(id).addEventListener('change',queueRangeChange);
$('refreshTop').addEventListener('click',()=>load());
$('thisMonth').addEventListener('click',()=>{$('dateFrom').value=TODAY.slice(0,7)+'-01';$('dateTo').value=TODAY;applyReportRange()});
$('ownerFilter').addEventListener('change',()=>{historyPage=1;$('accountFilter').value='all';accountChoices();syncForms();show('accountEditor',false);$('incomeForm').elements.id.value='';load()});
$('accountFilter').addEventListener('change',()=>{historyPage=1;syncForms();renderAccounts();load()});
$('goalMonth').addEventListener('change',()=>load());
$('searchSub').addEventListener('click',renderSub2);
['search1','search2'].forEach(k=>$(k).addEventListener('input',renderSub2));$('sortSub').addEventListener('change',renderSub2);
$('uploadForm').addEventListener('submit',async e=>{
 e.preventDefault();const f=e.currentTarget,ac=f.elements.account.value;if(!ac){toast('เลือกบัญชี',true);return}
 const types=[['orders','orders',1],['ads1','ads',1],['ads2','ads',2],['ads3','ads',3],['clicks','clicks',1]],files=types.filter(([k])=>f.elements[k].files.length);
 if(!files.length){toast('เลือกไฟล์อย่างน้อย 1 ประเภท',true);return}

 clearTimeout(rangeTimer);++rangeRequest;
 loading(true,'กำลังนำเข้าไฟล์…');$('uploadResults').innerHTML='';show('viewUploadResults',false);let days=[],ok=0;
 try{for(const [name,kind,slot] of files){const file=f.elements[name].files[0],fd=new FormData();fd.set('file',file);fd.set('account',ac);fd.set('kind',kind);fd.set('slot',slot);fd.set('confirmed','yes');$('loadingText').textContent='กำลังประมวลผล '+file.name;
  try{const r=await api('upload',fd);ok++;days.push(...r.dates);f.elements[name].value='';$('uploadResults').insertAdjacentHTML('beforeend','<p class="positive">✓ '+esc(file.name)+' · '+n(r.rows)+' แถว · '+esc(r.dates.join(', '))+'</p>')}
  catch(err){$('uploadResults').insertAdjacentHTML('beforeend','<p class="negative">✕ '+esc(file.name)+' · '+esc(err.message)+'</p>');if(err.status===401)break}
 }
 if(ok&&boot){
  days.sort();const a=days[0],b=days.at(-1);
  const maxStart=new Date(b+'T00:00:00Z');maxStart.setUTCDate(maxStart.getUTCDate()-365);
  const rangeStart=a<maxStart.toISOString().slice(0,10)?maxStart.toISOString().slice(0,10):a;
  clearTimeout(rangeTimer);++rangeRequest;setReportRange(rangeStart,b);
  $('accountFilter').value=ac;historyPage=1;historySearch='';$('historySearch').value='';
  syncForms();renderAccounts();
  const loaded=await load(false,true);
  show('viewUploadResults',true);
  if(!loaded){toast('บันทึกไฟล์แล้ว แต่ยังโหลดผลประกอบการไม่สำเร็จ กรุณากดดูผลประกอบการอีกครั้ง',true)}
  else if(ok!==files.length){toast('นำเข้าสำเร็จ '+ok+'/'+files.length+' ไฟล์ · ตรวจสอบไฟล์ที่ไม่สำเร็จ',true)}
  else{
    $('uploadResults').innerHTML='';show('viewUploadResults',false);
    toast('นำเข้าสำเร็จ '+ok+' ไฟล์'+(rangeStart!==a?' · แสดง 366 วันล่าสุดในไฟล์':''));
    goTo('performance');
  }
 }

 }finally{loading(false)}
});
bindForm('visitorForm','visitor');bindForm('incomeForm','income',x=>x,f=>{f.elements.id.value='';f.elements.name.value='';f.elements.amount.value='';f.elements.note.value=''});bindForm('goalForm','goal',x=>({...x,month:$('goalMonth').value}));bindForm('noteForm','note');bindForm('settingsForm','settings',x=>x,null,true);bindForm('memberForm','member',x=>({...x,active:x.active==='true'}),f=>{f.reset();f.elements.id.value='';f.elements.email.readOnly=false;},true);
$('newMember').addEventListener('click',()=>{$('memberForm').reset();$('memberForm').elements.id.value='';$('memberForm').elements.email.readOnly=false;});
$('clearIncome').addEventListener('click',()=>{const f=$('incomeForm');f.reset();f.elements.id.value='';f.elements.day.value=TODAY;f.elements.account.value=selectedAccount()});
$('deleteForm').addEventListener('submit',async e=>{e.preventDefault();const b=obj(e.currentTarget);if(b.kind!=='ads')b.slot=1;if(confirm('ลบข้อมูลวัน '+b.day+' เฉพาะประเภทและบัญชีที่เลือก? ไฟล์เดิมจะยังคงอยู่'))await action('delete-day',{...b,confirm:'DELETE'},'ลบข้อมูลรายวันแล้ว')});
$('viewUploadResults').addEventListener('click',async()=>{if(await load(false,true))goTo('performance')});
$('quickAddAccount').addEventListener('click',()=>editAccount());
$('historySearchForm').addEventListener('submit',e=>{e.preventDefault();historySearch=$('historySearch').value.trim();historyPage=1;load(false,true)});
$('clearHistorySearch').addEventListener('click',()=>{$('historySearch').value='';historySearch='';historyPage=1;load(false,true)});
$('historyPrev').addEventListener('click',()=>{historyPage=Math.max(1,historyPage-1);load(false,true)});
$('historyNext').addEventListener('click',()=>{historyPage++;load(false,true)});
$('addAccount').addEventListener('click',()=>editAccount());
$('cancelAccount').addEventListener('click',()=>show('accountEditor',false));
$('accountForm').addEventListener('submit',async e=>{
 e.preventDefault();const b=obj(e.currentTarget),old=boot.accounts.find(x=>x.id===b.id);b.active=b.active==='true';
 if(old&&boot.member.role==='admin'&&b.owner_id!==old.owner_id){
   if(!confirm('ยืนยันการย้ายบัญชี '+old.name+' พร้อมข้อมูลทั้งหมดไปยังเจ้าของใหม่? เจ้าของเดิมจะสูญเสียสิทธิ์เข้าถึง'))return;
   b.transfer_confirm='TRANSFER';
 }
 if(await action('account',b,'บันทึกบัญชีสำเร็จ',true))show('accountEditor',false);
});
async function deleteAccountOrMember(path,body,success){
 loading(true,'กำลังลบบัญชี…');
 try{
  await api(path,body);historyPage=1;
  const loaded=await load(false,true);
  toast(success+(loaded?'':' · กรุณาโหลดข้อมูลใหม่'),!loaded);
 }catch(err){toast(err.message,true);if(err.status===409)await load(false,true)}
 finally{loading(false)}
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button,a');
 if(b?.dataset.deleteAccount&&boot){
  const r=boot.accounts.find(x=>x.id===b.dataset.deleteAccount);
  if(r&&confirm('ลบบัญชี Shopee "'+r.name+'"?\nข้อมูลรายงาน, ประวัติไฟล์, VST, รายได้, เป้าหมาย และหมายเหตุของบัญชีนี้จะถูกลบจากระบบ ไม่สามารถย้อนกลับในเว็บได้ แต่ยังเก็บไฟล์ต้นฉบับและสำเนาสำรองไว้')){
   await deleteAccountOrMember('account-delete',{id:r.id,confirm:'DELETE_ACCOUNT'},'ลบบัญชี Shopee แล้ว');
  }
  return;
 }
 if(b?.dataset.deleteMember&&boot?.member.role==='admin'){
  const r=boot.members.find(x=>x.id===b.dataset.deleteMember&&x.role==='user');
  if(!r)return;
  const ids=boot.accounts.filter(a=>a.owner_id===r.id).map(a=>a.id);
  if(confirm('ลบสมาชิก "'+r.display_name+'" ('+r.email+')?\nสมาชิกจะเข้าสู่ระบบไม่ได้ และบัญชี Shopee '+n(ids.length)+' บัญชีพร้อมข้อมูลทั้งหมดจะถูกลบจากระบบทั้งออนไลน์และออฟไลน์หลังซิงก์\nหากต้องการเก็บข้อมูล ให้ยกเลิกและย้ายบัญชี Shopee ไปยังเจ้าของใหม่ก่อน')){
   await deleteAccountOrMember('member-delete',{id:r.id,account_ids:ids,confirm:'DELETE_USER_WITH_ACCOUNTS'},'ลบสมาชิกและข้อมูลของสมาชิกแล้ว');
  }
  return;
 }
 if(b?.dataset.viewMember&&boot?.member.role==='admin'){changeOwner(b.dataset.viewMember);return}if(b?.dataset.editAccount){const r=boot.accounts.find(x=>x.id===b.dataset.editAccount);if(r)editAccount(r);return}
 const card=e.target.closest('[data-account]');if(card&&!b){const ac=boot.accounts.find(a=>a.id===card.dataset.account);if(ac.active||boot.member.role==='admin'){historyPage=1;$('accountFilter').value=ac.id;syncForms();renderAccounts();load()}return}
 if(!b||!data)return;const d=b.dataset;
 if(d.visitorEdit!==undefined){fill($('visitorForm'),data.visitors[+d.visitorEdit]);$('visitorForm').scrollIntoView({block:'center'})}
 if(d.visitorDelete!==undefined&&confirm('ลบข้อมูล VST รายการนี้?')){const r=data.visitors[+d.visitorDelete];await action('visitor-delete',{account:r.account,day:r.day,sub1:r.sub1,confirm:'DELETE'},'ลบข้อมูล VST แล้ว')}
 if(d.goalDelete!==undefined&&confirm('ลบเป้าที่บันทึกไว้? ยอดที่ทำได้จริงไม่ถูกลบ')){const r=data.goals[+d.goalDelete];await action('goal-delete',{account:r.account,month:data.month,half:r.half,sub1:r.sub1,confirm:'DELETE'},'ลบเป้าหมายแล้ว')}
 if(d.incomeEdit){fill($('incomeForm'),data.incomes.find(x=>x.id===d.incomeEdit));$('incomeForm').scrollIntoView({block:'center'});}
 if(d.incomeDelete&&confirm('ลบรายได้รายการนี้?'))await action('income-delete',{id:d.incomeDelete},'ลบรายได้แล้ว');
 if(d.noteIndex!==undefined){const r=visibleSub2[+d.noteIndex];fill($('noteForm'),{account:r.account,sub1:r.sub1,sub2:r.sub2,day:$('end').value,note:''});$('noteForm').scrollIntoView({block:'center'});}
 if(d.noteEdit!==undefined){fill($('noteForm'),data.notes[+d.noteEdit]);$('noteForm').scrollIntoView({block:'center'})}
 if(d.goal!==undefined){const r=data.goals[+d.goal];fill($('goalForm'),{account:r.account,sub1:r.sub1,half:r.half,...r.target});$('goalForm').scrollIntoView({block:'center'})}
 if(d.member){const r=boot.members.find(x=>x.id===d.member);fill($('memberForm'),{...r,active:String(Boolean(r.active)),password:''});$('memberForm').elements.email.readOnly=true;$('memberForm').scrollIntoView({block:'center'})}
 if(d.importDelete){
  const r=data.history.find(x=>x.id===d.importDelete);
  if(r&&confirm('ลบไฟล์ "'+r.filename+'"?\nระบบจะนำข้อมูล '+n(r.active_rows)+' แถวที่ยังมาจากไฟล์นี้ออกจากรายงาน ไม่ลบไฟล์ที่นำเข้าแทนภายหลัง และยังเก็บสำเนาสำรองไว้')){
   loading(true,'กำลังลบไฟล์…');
   try{const result=await api('import-delete',{id:r.id,confirm:'DELETE'});const loaded=await load(false,true);toast('ลบไฟล์แล้ว · นำข้อมูลออก '+n(result.rows)+' แถว'+(loaded?'':' · กรุณาโหลดข้อมูลใหม่'),!loaded)}
   catch(err){toast(err.message,true)}finally{loading(false)}
  }
 }
 if(d.reprocess&&confirm('นำไฟล์เก่ากลับมาประมวลผลใหม่? จะทับข้อมูลปัจจุบันของวันในไฟล์นั้น'))await action('reprocess',{id:d.reprocess,confirm:'REPLACE'},'ประมวลผลใหม่แล้ว');
 if(d.export)exportCSV(d.export);
});
function csvCell(v){let s=String(v??'');if(/^[=+\-@\t\r]/.test(s)&&typeof v!=='number')s="'"+s;return '"'+s.replaceAll('"','""')+'"'}
function exportCSV(which){const rs=which==='sub2'?visibleSub2:data[which];if(!rs.length){toast('ไม่มีข้อมูลส่งออก',true);return}
 const cols=[['account_name','บัญชี'],...(which==='daily'?[['day','วันที่']]:[['sub1','Sub ID 1'],...(which==='sub2'?[['sub2','Sub ID 2']]:[])]),['spend','ค่าแอด'],['cost','ค่าแอดรวม VAT'],['fb_clicks','คลิก FB'],['clicks','คลิก Shopee'],['vst','VST'],['orders','ออเดอร์'],['commission','ค่าคอม'],['profit','กำไร'],['roi','ROI (%)']];
 const csv='\ufeff'+[cols.map(x=>csvCell(x[1])).join(','),...rs.map(r=>cols.map(([k])=>csvCell(k==='vst'&&!r.vst_entries?'':r[k])).join(','))].join('\r\n');
 const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='adsaof_'+which+'_'+$('start').value+'_'+$('end').value+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$('collapseSidebar').addEventListener('click',()=>{const collapsed=document.body.classList.toggle('nav-collapsed');$('collapseSidebar').setAttribute('aria-expanded',String(!collapsed));$('collapseSidebar').setAttribute('aria-label',collapsed?'ขยายแถบเมนู':'ย่อแถบเมนู');$('collapseSidebar').title=collapsed?'ขยายแถบเมนู':'ย่อแถบเมนู'});
$$('#nav a').forEach(a=>{a.title=a.textContent.replace(a.querySelector('span')?.textContent||'','').trim()});
$('menuToggle').addEventListener('click',()=>{$('menuToggle').setAttribute('aria-expanded',String(document.querySelector('.sidebar').classList.toggle('open')))});$$('#nav a').forEach(a=>a.addEventListener('click',()=>{$$('#nav a').forEach(x=>x.classList.remove('active'));a.classList.add('active');document.querySelector('.sidebar').classList.remove('open');$('menuToggle').setAttribute('aria-expanded','false')}));
const observer=new IntersectionObserver(entries=>{for(const x of entries)if(x.isIntersecting&&$$('#nav a').some(a=>a.hash==='#'+x.target.id)){$$('#nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+x.target.id))}},{rootMargin:'-15% 0px -65% 0px'});$$('main .section').forEach(x=>observer.observe(x));
function renderSync(s){
 if(!s)return;
 const labels={synced:'ซิงก์สำเร็จ',syncing:'กำลังซิงก์',pending:'รอซิงก์ / ออฟไลน์',disabled:'ออฟไลน์ในเครื่อง',conflict:'หยุดซิงก์',stale:'สำเนาเดิม'};
 const tone=s.status==='synced'?'positive':s.status==='conflict'?'negative':'watch';
 $('syncPill').className='pill '+tone;$('syncPill').textContent=labels[s.status]||s.status;
 $('syncTitle').textContent=s.mode==='cloud'?'ข้อมูลออนไลน์ · บันทึกได้':'ข้อมูลหลักในคอม · SQLite';
 $('syncMessage').textContent=s.message||'';
 $('syncVersion').hidden=boot?.member.role!=='admin';$('syncVersion').textContent=(s.mode==='local'?'ในเครื่อง v'+(s.local_revision??'—')+' / ':'')+'ออนไลน์ v'+(s.remote_revision??'—')+(s.pending&&s.mode==='local'?' · มีข้อมูลรอซิงก์':'');
 $('syncTime').textContent='ซิงก์ล่าสุด: '+(s.last_sync?new Date(s.last_sync).toLocaleString('th-TH'):'ยังไม่ซิงก์')+(s.last_backup?' · สำรองในเครื่อง '+s.last_backup:'');
 $('connectionText').textContent=s.mode==='cloud'?'Supabase · ออนไลน์':s.status==='synced'?'เชื่อมต่อ Supabase':'SQLite · ใช้งานในเครื่อง';
 $('topDot').style.background=s.status==='synced'?'#249a6c':'#d39a3d';
 $('syncNow').hidden=!(boot?.member.role==='admin'&&s.mode==='local'&&s.configured);
}
async function refreshSync(){if(!boot)return;try{renderSync(await api('sync-status'))}catch(e){}}
$('syncNow').addEventListener('click',async()=>{try{await api('sync-now',{});toast('ส่งคำขอซิงก์แล้ว ระบบจะลองส่งข้อมูลเบื้องหลัง');await refreshSync()}catch(e){toast(e.message,true)}});
setInterval(()=>{if(boot&&!document.hidden)refreshSync()},5000);
new ResizeObserver(updateHeaderOffset).observe($('reportHeader'));
setupDate();bootstrap(true).catch(e=>{if(e.status!==401&&e.status!==503)toast(e.message,true);showLogin()});
setInterval(()=>{if(boot&&!document.hidden&&!busyCount)load(true)},120000);
