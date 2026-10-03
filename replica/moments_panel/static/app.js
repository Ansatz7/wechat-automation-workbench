const token = document.body.dataset.token;
const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const statusNames = {immediate:'即将发送',queued:'待发送',draft:'待完善',paused:'已暂停',running:'发送中',posted:'已执行',needs_review:'需核对'};
const visibilityNames = {public:'公开',private:'仅自己',include:'指定可见',exclude:'不给谁看'};
const state = {posts:[],counts:{},filter:'all',editingId:null,confirmingId:null,confirmingSendId:null,pendingImport:null,schedulerEnabled:false,manageMode:false,selectedIds:new Set(),confirmingBulk:false};
let toastTimer;

async function api(path, options={}) {
  const response = await fetch(path, {method:options.method||'GET', headers:{'X-Panel-Token':token,...(options.body?{'Content-Type':'application/json'}:{})}, body:options.body?JSON.stringify(options.body):undefined, cache:'no-store'});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `请求失败 (${response.status})`);
  return result;
}
function toast(message, error=false) {
  const element = $('#toast'); element.textContent=message; element.classList.toggle('error',error); element.classList.add('visible');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>element.classList.remove('visible'),3700);
}
function dateLabel(post) {
  if (!post.scheduled_ts) return '时间未定';
  return new Date(post.scheduled_ts*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
}
function updateHeader(data) {
  state.counts=data.counts;state.schedulerEnabled=data.scheduler_enabled;
  $('#metricQueued').textContent=(data.counts.queued||0)+(data.counts.immediate||0);
  $('#metricDraft').textContent=(data.counts.draft||0)+(data.counts.paused||0);
  $('#metricReview').textContent=data.counts.needs_review||0;
  $('#metricPosted').textContent=data.counts.posted||0;
  const connection=$('#wechatState'); connection.textContent=data.wechat_running?'检测到微信进程':'未检测到微信进程';connection.classList.toggle('online',data.wechat_running);
  const toggle=$('#schedulerToggle');toggle.textContent=data.scheduler_enabled?'暂停定时发送':'启动定时发送';toggle.classList.toggle('active',data.scheduler_enabled);
  $('#clock').textContent=new Date(data.server_time*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',hour12:false})+' 北京时间';
  $('#queueSubtitle').textContent=data.scheduler_enabled?'定时发送已开启，按北京时间依次处理队列。':'定时发送已暂停；「立即发送」仍可单独使用。';
}
function visiblePosts() {
  if (state.filter==='all') return state.posts;
  if (state.filter==='queued') return state.posts.filter((p)=>['queued','immediate'].includes(p.status));
  if (state.filter==='draft') return state.posts.filter((p)=>['draft','paused'].includes(p.status));
  return state.posts.filter((p)=>p.status===state.filter);
}
const canManage = (post) => ['queued','draft','paused','needs_review'].includes(post.status);
function renderSelectionBar() {
  const bar=$('#selectionBar');bar.hidden=!state.manageMode;
  if(!state.manageMode)return;
  const count=state.selectedIds.size;
  const available=visiblePosts().filter(canManage).length;
  bar.innerHTML=`<strong>已选 ${count} 篇</strong><span class="selection-hint">当前列表可选 ${available} 篇</span><button class="mini-button" data-action="select-all" ${available?'':'disabled'}>全选当前列表</button><button class="mini-button" data-action="invert-selection" ${available?'':'disabled'}>反选</button><button class="mini-button" data-action="clear-selection" ${count?'':'disabled'}>清空</button><button class="mini-button danger" data-action="bulk-remove" ${count?'':'disabled'}>批量移除</button>${state.confirmingBulk?`<div class="bulk-confirm"><span>确定移除选中的 ${count} 篇？只删除发布台任务，不删除素材文件。</span><button class="mini-button danger" data-action="confirm-bulk-remove">确认移除</button><button class="mini-button" data-action="cancel-bulk-remove">取消</button></div>`:''}`;
}
function card(post) {
  const issue=(post.issues||[]).join('；') || post.error;
  const image=post.media.length?`<img class="thumb" src="/api/media/${post.id}/0?t=${encodeURIComponent(token)}" alt="首张配图">`:'<div class="thumb thumb-fallback">＋</div>';
  const sendIssues=(post.issues||[]).filter((item)=>!['尚未设置发送时间','发送时间已过'].includes(item));
  const canSendNow=['queued','paused','draft','needs_review'].includes(post.status)&&sendIssues.length===0;
  let actions='';
  if (!['immediate','posted','running'].includes(post.status)) actions+=`<button class="mini-button" data-action="edit" data-id="${post.id}">编辑</button>`;
  if (post.status==='queued') actions+=`<button class="mini-button" data-action="pause" data-id="${post.id}">暂停</button>`;
  if (['paused','draft','needs_review'].includes(post.status)) actions+=`<button class="mini-button" data-action="resume" data-id="${post.id}">排队</button>`;
  if (canSendNow) actions+=`<button class="mini-button send-now" data-action="send-now" data-id="${post.id}">立即发送</button>`;
  if (!['immediate','running'].includes(post.status)) actions+=`<button class="mini-button danger" data-action="remove" data-id="${post.id}">${post.status==='posted'?'删除':'移除队列'}</button>`;
  if (post.status==='immediate') actions+='<span class="item-meta">等待本机微信…</span>';
  if (post.status==='running') actions+='<span class="item-meta">正在发送…</span>';
  const mark=state.manageMode?(canManage(post)?`<button class="select-dot ${state.selectedIds.has(post.id)?'checked':''}" type="button" role="checkbox" aria-checked="${state.selectedIds.has(post.id)}" aria-label="选择${escapeHtml(post.title)}" data-action="select-post" data-id="${post.id}">${state.selectedIds.has(post.id)?'✓':''}</button>`:'<span class="select-placeholder" aria-hidden="true"></span>'):'';
  const quickTime=state.manageMode&&canManage(post)?`<form class="quick-time" data-id="${post.id}"><label>发送时间 · 北京时间 <input name="scheduled_at" type="datetime-local" value="${escapeHtml(post.scheduled_at)}"></label><button class="mini-button" type="submit">保存时间</button><span>填写未来时间后，内容检查通过的任务会入队；留空为草稿</span></form>`:'';
  return `<article class="queue-item ${state.manageMode?'is-managing':''} ${state.selectedIds.has(post.id)?'is-selected':''}" data-post-id="${post.id}">${mark}${image}<div class="item-body"><div class="item-top"><span class="item-title" title="${escapeHtml(post.title)}">${escapeHtml(post.title)}</span><span class="status ${post.status}">${statusNames[post.status]||escapeHtml(post.status)}</span></div><p class="item-excerpt">${escapeHtml(post.body.replace(/\s+/g,' ').slice(0,105))||'正文尚未填写'}</p><div class="item-meta"><span>◷ <strong>${escapeHtml(dateLabel(post))}</strong></span><span>▣ ${post.media.length} 张图片</span><span>◎ ${visibilityNames[post.visibility]||escapeHtml(post.visibility)}</span></div>${issue?`<p class="issue-line ${post.error?'server-error':''}">${escapeHtml(issue)}</p>`:''}</div><div class="item-actions">${actions}</div>${quickTime}${state.editingId===post.id?editor(post):''}${state.confirmingId===post.id?`<div class="confirm-remove"><span>${post.status==='posted'?'删除这条执行记录？微信中已发表的朋友圈会保留。':'确定从队列移除这篇图文？'}</span><button class="mini-button danger" data-action="confirm-remove" data-id="${post.id}">${post.status==='posted'?'确认删除':'确认移除'}</button><button class="mini-button" data-action="cancel-remove" data-id="${post.id}">保留</button></div>`:''}${state.confirmingSendId===post.id?`<div class="confirm-send"><strong>现在真实发表到朋友圈？</strong><span>「${escapeHtml(post.title)}」· ${post.media.length} 张图片 · ${visibilityNames[post.visibility]||escapeHtml(post.visibility)}。不受定时开关影响。${post.status==='needs_review'?'请先确认上一次没有发出，避免重复。':''}</span><button class="mini-button send-now" data-action="confirm-send" data-id="${post.id}">确认立即发表</button><button class="mini-button" data-action="cancel-send" data-id="${post.id}">再检查</button></div>`:''}</article>`;
}
function editor(post, isNew=false) {
  const data=post||{title:'',body:'',media:[],scheduled_at:'',visibility:'public',targets:[]};
  const targetLines=(data.targets||[]).map((item)=>`${item.type}:${item.name}`).join('\n');
  const showTargets=['include','exclude'].includes(data.visibility);
  return `<form class="${isNew?'new-post':'inline-editor'} editor" data-id="${post?.id||'new'}"><div class="editor-head"><h3>${isNew?'新建一篇图文':'编辑图文与发送设置'}</h3><button class="mini-button" type="button" data-action="close-editor" data-id="${post?.id||'new'}">收起</button></div><div class="editor-grid"><label class="field full">内部标题<input name="title" maxlength="100" value="${escapeHtml(data.title)}" placeholder="只在面板中显示，不会发到朋友圈"></label><label class="field full">朋友圈正文<textarea name="body" rows="5" placeholder="填写最终文案">${escapeHtml(data.body)}</textarea><span class="field-hint">保存后定时发送读取发布台正文；本机素材库的 TXT 不会自动改动。</span></label><label class="field full">图片绝对路径，一行一张<textarea class="media-input" name="media" rows="3" placeholder="C:\\图片\\01.png">${escapeHtml((data.media||[]).join('\n'))}</textarea><span class="field-hint">支持 PNG / JPG / BMP，最多 9 张；保存时会检查文件是否存在。</span></label><label class="field">发送时间 · 北京时间<input name="scheduled_at" type="datetime-local" value="${escapeHtml(data.scheduled_at)}"></label><label class="field">谁可以看<select name="visibility"><option value="public" ${data.visibility==='public'?'selected':''}>公开 · 所有朋友</option><option value="private" ${data.visibility==='private'?'selected':''}>私密 · 仅自己</option><option value="include" ${data.visibility==='include'?'selected':''}>指定可见</option><option value="exclude" ${data.visibility==='exclude'?'selected':''}>不给谁看</option></select></label><label class="field full target-field" ${showTargets?'':'hidden'}>朋友或标签，一行一个<textarea name="targets" rows="3" placeholder="friend:张三&#10;tag:同学">${escapeHtml(targetLines)}</textarea><span class="field-hint">名称需和微信中显示的朋友或标签完全一致；匹配失败会停在「需核对」。</span></label></div><div class="editor-actions"><button class="button button-primary" type="submit">${isNew?'创建图文':'保存修改'}</button><button class="button button-soft" type="button" data-action="close-editor" data-id="${post?.id||'new'}">取消编辑</button></div></form>`;
}
function renderQueue() {
  const valid=new Set(state.posts.filter(canManage).map((post)=>post.id));
  state.selectedIds=new Set([...state.selectedIds].filter((id)=>valid.has(id)));
  if(!state.selectedIds.size)state.confirmingBulk=false;
  const posts=visiblePosts();
  $('#queueList').innerHTML=posts.length?posts.map(card).join(''):`<div class="empty-state"><span>◎</span><h3>${state.filter==='all'?'队列还是空的':'这里还没有图文'}</h3><p>${state.filter==='all'?'导入第一批图文，或从右上角新建一篇。':'切换上方筛选，查看其他状态。'}</p></div>`;
  renderSelectionBar();
}
async function loadState(quiet=false) {
  try {
    const data=await api('/api/state');state.posts=data.posts;updateHeader(data);
    if (!state.editingId && !state.confirmingId && !state.confirmingSendId && $('#newPostArea').hidden && !document.activeElement.closest('.quick-time')) renderQueue();
  } catch (error) {if(!quiet)toast(error.message,true);}
}
function formData(form) {
  const get=(name)=>form.elements.namedItem(name).value.trim();
  const visibility=get('visibility');
  const targets=get('targets').split(/\r?\n/).map((line)=>line.trim()).filter(Boolean).map((line)=>{
    const pos=line.indexOf(':');if(pos<0)throw new Error(`可见对象格式错误：${line}`);
    return {type:line.slice(0,pos).trim(),name:line.slice(pos+1).trim()};
  });
  return {title:get('title'),body:form.elements.namedItem('body').value.trim(),media:get('media').split(/\r?\n/).map((line)=>line.trim()).filter(Boolean),scheduled_at:get('scheduled_at'),visibility,targets:visibility==='public'||visibility==='private'?[]:targets};
}
async function handleImportFile(file) {
  if(!file)return;
  if(!/\.(json|md)$/i.test(file.name)){toast('请选择 .json 或 .md 文件',true);return;}
  try {
    const content=await file.text();const preview=await api('/api/preview-import',{method:'POST',body:{filename:file.name,content}});
    state.pendingImport={filename:file.name,content};
    const draftCount=preview.posts.filter((post)=>post.status==='draft').length;
    $('#importPreview').innerHTML=`<h3>${escapeHtml(file.name)} · ${preview.posts.length} 篇</h3><ul class="import-preview-list">${preview.posts.map((post)=>`<li><strong>${escapeHtml(post.title)}</strong><span>${post.status==='queued'?'待发送':'待完善'}</span></li>`).join('')}</ul>${draftCount?`<p class="warning">${draftCount} 篇需补图片或发送时间，导入后保留为草稿。</p>`:''}`;
    $('#importPreview').hidden=false;$('#importConfirm').hidden=false;$('#importConfirm').textContent=`加入队列 · ${preview.posts.length} 篇`;
  }catch(error){state.pendingImport=null;$('#importPreview').hidden=true;$('#importConfirm').hidden=true;toast(error.message,true);}
}

$('#importFile').addEventListener('change',(event)=>handleImportFile(event.target.files[0]));
const dropZone=$('#dropZone');
for(const eventName of ['dragenter','dragover'])dropZone.addEventListener(eventName,(event)=>{event.preventDefault();dropZone.classList.add('dragging');});
for(const eventName of ['dragleave','drop'])dropZone.addEventListener(eventName,(event)=>{event.preventDefault();dropZone.classList.remove('dragging');});
dropZone.addEventListener('drop',(event)=>handleImportFile(event.dataTransfer.files[0]));
$('#importConfirm').addEventListener('click',async()=>{
  if(!state.pendingImport)return;
  try{const result=await api('/api/import',{method:'POST',body:state.pendingImport});toast(`已导入 ${result.created.length} 篇${result.skipped_duplicates?`，跳过 ${result.skipped_duplicates} 篇重复内容`:''}`);state.pendingImport=null;$('#importPreview').hidden=true;$('#importConfirm').hidden=true;$('#importFile').value='';await loadState();}
  catch(error){toast(error.message,true);}
});
$('#copyPrompt').addEventListener('click',async()=>{try{await navigator.clipboard.writeText($('#promptText').textContent);toast('格式说明已复制');}catch{toast('复制失败，请手动选取文字',true);}});
$('#schedulerToggle').addEventListener('click',async()=>{try{const next=!state.schedulerEnabled;await api('/api/scheduler',{method:'POST',body:{enabled:next}});toast(next?'定时发送已启动':'定时发送已暂停');await loadState();}catch(error){toast(error.message,true);}});
$('#refreshQueue').addEventListener('click',()=>loadState());
$('#manageQueue').addEventListener('click',()=>{state.manageMode=!state.manageMode;state.selectedIds.clear();state.confirmingBulk=false;const button=$('#manageQueue');button.textContent=state.manageMode?'完成管理':'管理队列';button.setAttribute('aria-pressed',String(state.manageMode));button.classList.toggle('active',state.manageMode);renderQueue();});
document.querySelectorAll('.filter').forEach((button)=>button.addEventListener('click',()=>{state.filter=button.dataset.filter;state.selectedIds.clear();state.confirmingBulk=false;document.querySelectorAll('.filter').forEach((x)=>x.classList.toggle('active',x===button));state.editingId=null;state.confirmingId=null;state.confirmingSendId=null;renderQueue();}));
$('#newPost').addEventListener('click',()=>{const area=$('#newPostArea');area.hidden=!area.hidden;area.innerHTML=area.hidden?'':editor(null,true);if(!area.hidden)area.scrollIntoView({behavior:'smooth',block:'center'});});

document.addEventListener('change',(event)=>{if(event.target.matches('select[name="visibility"]')){const form=event.target.closest('.editor');form.querySelector('.target-field').hidden=!['include','exclude'].includes(event.target.value);}});
document.addEventListener('submit',async(event)=>{
  const quick=event.target.closest('.quick-time');
  if(quick){event.preventDefault();try{const scheduled_at=quick.elements.namedItem('scheduled_at').value;const openEditor=document.querySelector(`.inline-editor[data-id="${quick.dataset.id}"]`);const changes=openEditor?{...formData(openEditor),scheduled_at}:{scheduled_at};const saved=await api(`/api/posts/${quick.dataset.id}`,{method:'PATCH',body:changes});if(openEditor&&saved.body!==changes.body)throw new Error('正文保存校验失败，请重新打开检查');state.editingId=null;toast(openEditor?'文案与时间已保存':scheduled_at?'发送时间已保存':'已改为未排期草稿');quick.querySelector('button').blur();await loadState();renderQueue();}catch(error){toast(error.message,true);}return;}
  const form=event.target.closest('.editor');if(!form)return;event.preventDefault();
  try{const body=formData(form);if(form.dataset.id==='new'){await api('/api/posts',{method:'POST',body});$('#newPostArea').hidden=true;$('#newPostArea').innerHTML='';toast('图文已创建');}
    else{const saved=await api(`/api/posts/${form.dataset.id}`,{method:'PATCH',body});if(saved.body!==body.body)throw new Error('正文保存校验失败，请重新打开检查');state.editingId=null;toast('修改已保存，定时发送将使用此正文');}
    await loadState();
  }catch(error){toast(error.message,true);}
});
document.addEventListener('click',async(event)=>{
  const button=event.target.closest('[data-action]');if(!button)return;
  const {action,id}=button.dataset;
  if(action==='select-post'){
    if(state.selectedIds.has(id))state.selectedIds.delete(id);else state.selectedIds.add(id);
    state.confirmingBulk=false;renderQueue();return;
  }
  if(action==='select-all'||action==='invert-selection'||action==='clear-selection'){
    const ids=visiblePosts().filter(canManage).map((post)=>post.id);
    if(action==='select-all')ids.forEach((postId)=>state.selectedIds.add(postId));
    if(action==='invert-selection')ids.forEach((postId)=>state.selectedIds.has(postId)?state.selectedIds.delete(postId):state.selectedIds.add(postId));
    if(action==='clear-selection')state.selectedIds.clear();
    state.confirmingBulk=false;renderQueue();return;
  }
  if(action==='bulk-remove'){state.confirmingBulk=true;renderSelectionBar();return;}
  if(action==='cancel-bulk-remove'){state.confirmingBulk=false;renderSelectionBar();return;}
  if(action==='confirm-bulk-remove'){
    button.disabled=true;
    try{const result=await api('/api/posts/bulk-remove',{method:'POST',body:{ids:[...state.selectedIds]}});state.selectedIds.clear();state.confirmingBulk=false;toast(`已移除 ${result.removed} 篇任务`);await loadState();}
    catch(error){button.disabled=false;state.confirmingBulk=false;renderSelectionBar();toast(error.message,true);}return;
  }
  if(action==='edit'){state.editingId=state.editingId===id?null:id;state.confirmingId=null;state.confirmingSendId=null;renderQueue();return;}
  if(action==='close-editor'){if(id==='new'){$('#newPostArea').hidden=true;$('#newPostArea').innerHTML='';}else{state.editingId=null;renderQueue();}return;}
  if(action==='remove'){state.confirmingId=id;state.confirmingSendId=null;renderQueue();return;}
  if(action==='cancel-remove'){state.confirmingId=null;renderQueue();return;}
  if(action==='send-now'){if(state.editingId===id){toast('请先保存或取消编辑，再立即发送',true);return;}state.confirmingSendId=id;state.confirmingId=null;renderQueue();return;}
  if(action==='cancel-send'){state.confirmingSendId=null;renderQueue();return;}
  try{
    if(action==='confirm-remove'){await api(`/api/posts/${id}`,{method:'DELETE'});state.confirmingId=null;state.editingId=null;toast('记录已移除');}
    else if(action==='confirm-send'){button.disabled=true;await api(`/api/posts/${id}/action`,{method:'POST',body:{action:'send_now'}});state.confirmingSendId=null;toast('已提交立即发送，请查看执行状态');}
    else if(action==='pause'||action==='resume'){await api(`/api/posts/${id}/action`,{method:'POST',body:{action}});toast(action==='pause'?'任务已暂停':'任务已排队');}
    await loadState();
  }catch(error){button.disabled=false;toast(error.message,true);}
});
loadState();setInterval(()=>loadState(true),4000);
