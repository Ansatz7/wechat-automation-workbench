'use strict';
const $ = id => document.getElementById(id);
const names = {draft:'草稿', preview_pending:'等待预览', previewing:'正在预览', ready:'已预览', immediate:'等待发送', running:'发送中', queued:'待发送', paused:'已暂停', sent:'已读回', needs_review:'需核对', closed:'已核对归档'};
let selected = {username:'filehelper',name:'文件传输助手'}, editing=null, state={messages:[],scheduler_enabled:false}, filter='all', confirmAction=null, busy=false, lastRender='';
async function api(path, data) {
  const response = await fetch(path, {method:data===undefined?'GET':'POST',headers:{'X-Panel-Token':document.body.dataset.token,'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});
  const result = await response.json();
  if(!response.ok) throw Error(result.error || '请求失败');
  return result;
}
function toast(message, error=false){$('toast').textContent=message;$('toast').className='toast visible'+(error?' error':'');clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('toast').className='toast',5000);}
async function task(fn){if(busy)return;busy=true;try{await fn();await refresh();}catch(e){toast(e.message,true);}finally{busy=false;}}
function element(tag, cls, text){const el=document.createElement(tag);if(cls)el.className=cls;if(text!==undefined)el.textContent=text;return el;}
function recipient(value){selected=value;$('recipientName').textContent=value.name;$('recipientId').textContent=value.username;}
function reset(){editing=null;recipient({username:'filehelper',name:'文件传输助手'});$('compose').reset();$('contactResults').replaceChildren();$('composeTitle').textContent='新建消息';$('charCount').textContent='0 / 2000 字';}
function edit(item){editing=item.id;recipient({username:item.username,name:item.name});$('messageText').value=item.text;$('scheduleTime').value=item.scheduled_at;$('composeTitle').textContent='编辑消息';$('charCount').textContent=`${item.text.length} / 2000 字`;$('messageText').focus();}
function ask(item, action){confirmAction={id:item.id,action,expected_updated:item.updated};$('confirmTitle').textContent=action==='schedule'?'确认定时发送':action==='reviewed'?'核对并归档':'确认立即发送';$('confirmRecipient').textContent=`接收人：${item.name}（${item.username}）`;$('confirmText').textContent=item.text;$('confirmTime').textContent=action==='schedule'?`北京时间 ${item.scheduled_at.replace('T',' ')}。定时开关开启后执行。`:action==='reviewed'?'请先在微信核对实际结果。归档只结束此任务，不会再次发送。':'确认后将真实发送这条消息。';$('confirmGo').textContent=action==='reviewed'?'已核对，归档':'确认发送';$('confirmation').returnValue='';$('confirmation').showModal();}
function render(){
  $('scheduler').textContent=state.scheduler_enabled?'暂停定时发送':'启动定时发送';
  for(const [id,status] of [['countQueued','queued'],['countReady','ready'],['countReview','needs_review'],['countSent','sent']]) $(id).textContent=state.messages.filter(x=>x.status===status).length;
  $('queueSubtitle').textContent='正文、接收人和时间都会保存在本机。';
  const signature=JSON.stringify([state.messages,filter]);if(signature===lastRender)return;lastRender=signature;
  $('queue').replaceChildren();const items=state.messages.filter(x=>filter==='all'||x.status===filter);
  if(!items.length){const box=element('div','empty-state');box.append(element('span','', '◎'),element('h3','',filter==='all'?'从一条消息开始':'这里暂时没有消息'),element('p','','在左侧保存草稿，再核对微信会话。'));$('queue').append(box);}
  for(const item of items){
    const row=element('article','message-card');const top=element('div','item-top');top.append(element('strong','item-title',item.name),element('span','status '+item.status,names[item.status]));
    const body=element('pre','message-body',item.text);const meta=element('div','item-meta',`${item.username} · ${item.scheduled_at?'北京时间 '+item.scheduled_at.replace('T',' '):'未设置定时'}`);const actions=element('div','editor-actions');
    const add=(label,fn,cls='')=>{const b=element('button','mini-button '+cls,label);b.type='button';b.onclick=fn;actions.append(b);};
    if(['draft','ready','paused'].includes(item.status)){add('编辑',()=>edit(item));add('预览并核对',()=>task(async()=>{await api('/api/action',{id:item.id,action:'preview'});toast('正在微信中核对会话，请暂时不要操作微信');}));}
    if(item.status==='ready'){add('立即发送',()=>ask(item,'send'),'send-now');if(item.scheduled_at)add('加入定时队列',()=>ask(item,'schedule'));}
    if(['draft','ready','paused'].includes(item.status))add('归档',()=>task(()=>api('/api/action',{id:item.id,action:'archive'})));
    if(item.status==='queued')add('暂停',()=>task(()=>api('/api/action',{id:item.id,action:'pause'})));
    if(item.status==='needs_review')add('已核对，归档',()=>ask(item,'reviewed'));
    row.append(top,body,meta);if(item.detail)row.append(element('p','issue-line '+(item.status==='needs_review'?'server-error':''),item.detail));row.append(actions);$('queue').append(row);
  }
}
async function refresh(){state=await api('/api/state');render();}
$('compose').onsubmit=e=>{e.preventDefault();task(async()=>{await api('/api/save',{id:editing,...selected,text:$('messageText').value,scheduled_at:$('scheduleTime').value});reset();toast('草稿已保存。点击预览并核对后即可发送。');});};
$('search').onclick=()=>task(async()=>{const button=$('search');button.disabled=true;button.textContent='搜索中';try{const result=await api('/api/contacts',{keyword:$('keyword').value});$('contactResults').replaceChildren();for(const c of result.contacts){const name=c.remark||c.nick_name||c.username;const b=element('button','contact-result');b.type='button';b.append(element('strong','',name),element('small','',c.username));b.onclick=()=>{recipient({username:c.username,name});$('contactResults').replaceChildren();};$('contactResults').append(b);}if(!result.contacts.length)$('contactResults').append(element('p','','没有找到联系人。'));}finally{button.disabled=false;button.textContent='搜索';}});
$('helper').onclick=()=>recipient({username:'filehelper',name:'文件传输助手'});
$('keyword').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();$('search').click();}};
$('messageText').oninput=()=>$('charCount').textContent=`${$('messageText').value.length} / 2000 字`;
$('newMessage').onclick=reset;
$('refresh').onclick=()=>task(refresh);
$('scheduler').onclick=()=>task(async()=>{await api('/api/scheduler',{enabled:!state.scheduler_enabled});});
$('confirmation').addEventListener('close',()=>{if($('confirmation').returnValue==='confirm'&&confirmAction){const action=confirmAction;task(async()=>{await api('/api/action',action);toast(action.action==='reviewed'?'记录已归档':'发送安排已提交');});}confirmAction=null;});
document.querySelectorAll('[data-filter]').forEach(b=>b.onclick=()=>{filter=b.dataset.filter;document.querySelectorAll('[data-filter]').forEach(x=>x.classList.toggle('active',x===b));render();});
refresh().catch(e=>toast(e.message,true));setInterval(()=>refresh().catch(()=>{$('queueSubtitle').textContent='连接中断，请检查工作台服务后刷新。';}),2500);
