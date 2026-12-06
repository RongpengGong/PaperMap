(() => {
  const root = document.querySelector('#meeting');
  const status = document.querySelector('#meeting-status');
  const form = document.querySelector('#create-meeting');
  async function post(url, body) {
    const response = await fetch(url, {method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({...body, csrf:document.body.dataset.csrf})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || data.message || '操作失败，请重试。');
    return data;
  }
  for (const button of root.querySelectorAll('[data-account]')) button.onclick = async () => {
    const state = root.querySelector('#account-state');
    button.disabled = true;
    try {
      const data = await post('/api/meeting-account/'+button.dataset.account,{});
      state.textContent = data.computer+' · '+(data.ready ? '已连接' : data.message);
    } catch (error) { state.textContent=error.message; }
    finally { button.disabled=false; }
  };
  function showAssignments(list, members) {
    list.replaceChildren(...members.map(member => {
      const li = document.createElement('li');
      const name = document.createElement('strong');
      const task = document.createElement('p');
      name.textContent = member.name;
      task.textContent = member.task;
      li.append(name);
      if (member.id === '') {
        const tag = document.createElement('small');
        tag.textContent = window.t('临时角色');
        li.append(tag);
      }
      li.append(task);
      return li;
    }));
  }
  if (form) {
    const planner = form.hasAttribute('data-desktop-planner');
    const preview = form.querySelector('#meeting-preview');
    const feedback = form.querySelector('#plan-status') || status;
    const submit = form.querySelector('button[type=submit]');
    const again = form.querySelector('#plan-again');
    const fields = form.elements;
    let plan = null, busy = false, revision = 0;
    let roster = [], populated = false;
    const draftKey='pm-meeting-draft:'+location.pathname+location.search;
    let draft={};
    if(planner){try{draft=JSON.parse(localStorage.getItem(draftKey)||'{}')}catch{}}
    let conversation=draft.conversation || [];
    const note=form.querySelector('#prep-note');
    const history=form.querySelector('#prep-history');
    function restoreChoice(select,value){if([...select.options].some(o=>o.value===value))select.value=value}
    function drawPlan(){
      if(!plan) return;
      const list=preview.querySelector('ol');list.replaceChildren();
      for(const row of plan){
        const li=document.createElement('li'), name=document.createElement('strong'), task=document.createElement('textarea'), remove=document.createElement('button');
        name.textContent=row.name;task.value=row.task;task.setAttribute('aria-label',row.name+' · 分工');
        task.oninput=()=>{row.task=task.value;saveDraft()};
        remove.type='button';remove.textContent='移除';remove.onclick=()=>{plan=plan.filter(m=>m!==row);drawPlan();saveDraft()};
        li.append(name,task,remove);list.append(li);
      }
    }
    function saveDraft(){
      if(!planner)return;
      const picks=[...form.querySelectorAll('.meeting-member')].map(el=>({key:el.querySelector('input').dataset.key,checked:el.querySelector('input').checked,model:el.querySelector('select').value || draft.picks?.find(p=>p.key===el.querySelector('input').dataset.key)?.model}));
      draft={title:fields.title.value,mode:fields.mode.value,chair:fields.chair.value || draft.chair,
        effort:fields.chair.disabled?draft.effort:fields.chair_effort.value,plan,conversation,note:note.value,picks,
        limits:Object.fromEntries([...form.querySelectorAll('[data-limit]')].map(el=>[el.dataset.limit,+el.value])),
        materials:form.querySelector('#meeting-materials')?.selectedRefs || []};
      localStorage.setItem(draftKey,JSON.stringify(draft));
    }
    if(planner){
      if(draft.title!==undefined)fields.title.value=draft.title;
      if(draft.mode)fields.mode.value=draft.mode;
      note.value=draft.note||'';history.textContent=conversation.join('\n');
      plan=draft.plan || null;drawPlan();
      for(const el of form.querySelectorAll('[data-limit]')) if(draft.limits?.[el.dataset.limit]!==undefined) el.value=draft.limits[el.dataset.limit];
      for(const p of draft.picks||[]){const el=form.querySelector('input[data-key="'+CSS.escape(p.key)+'"]');if(el)el.checked=p.checked}
      form.querySelector('#add-plan-member').onclick=()=>{
        const select=form.querySelector('#extra-member'), opt=select.selectedOptions[0];
        if(!opt || plan?.some(m=>m.id===opt.value)) return;
        (plan ||= []).push({id:opt.value,name:opt.text,task:opt.dataset.duty||opt.text});drawPlan();saveDraft();
      };
      form.querySelector('#discuss-plan').onclick=()=>{if(!note.value.trim()){note.focus();return} requestDiscussion()};
      for(const link of form.querySelectorAll('[data-prep-exit]'))link.onclick=()=>{saveDraft();sessionStorage.setItem('pm-prep-return',location.pathname+location.search+'#create-meeting')};
    }
    let revise=false;
    function requestDiscussion(){revise=true;form.requestSubmit()}
    const automatic = () => planner && fields.mode.value === 'auto';
    function renderForm() {
      if (!planner) return;
      const auto = automatic();
      form.querySelector('#manual-members').hidden = auto;
      form.querySelector('.meeting-chair-controls').hidden = !auto;
      if (!auto && roster.length && !populated) {
        const labels = roster.map(model => {
          const plan = ['subscription','plan'].includes(model.billing) || ['antigravity_acp','minimax_mplan','chatgpt_plan','ollama_cloud'].includes(model.provider);
          return model.label+' · '+window.t('电脑')+' · '+(plan ? window.t('订阅') : 'API');
        });
        for (const select of form.querySelectorAll('.meeting-member select')) {
          select.replaceChildren(...roster.map((model,i) => new Option(labels[i],model.key,false,model.key===select.dataset.preferred)));
        }
        for(const p of draft.picks||[]){const el=form.querySelector('input[data-key="'+CSS.escape(p.key)+'"]');if(el && p.model) restoreChoice(el.closest('.meeting-member').querySelector('select'),p.model)}
        populated = true;
      }
      form.querySelector('#plan-hint').hidden = !auto;
      preview.hidden = again.hidden = !auto || !plan;
      again.disabled = busy;
      submit.disabled = busy || !fields.chair.options.length;
      submit.textContent = window.t(auto ? (plan ? '按此名单开始会议' : '按议题推荐成员') : '开始会议');
    }
    function invalidate() {
      revision++;
      plan = null;
      feedback.textContent = '';
      renderForm();
    }
    if (planner) {
      const notice = form.querySelector('#roster-status'), retry = form.querySelector('#roster-retry');
      function updateEffort() {
        const levels = roster.find(model => model.key === fields.chair.value)?.efforts || [];
        fields.chair_effort.replaceChildren(new Option(window.t('默认强度'),''), ...levels.map(level => new Option(level,level)));
        form.querySelector('#chair-effort-field').hidden = !levels.length;
      }
      async function loadModels() {
        retry.hidden = true;
        notice.textContent = window.t('正在加载可用模型…');
        try {
          const res = await fetch('/api/meetings/models');
          if (!res.ok) throw new Error();
          roster = await res.json();
          fields.chair.replaceChildren(...roster.map(model => new Option(model.label,model.key)));
          fields.chair.disabled = !roster.length;
          restoreChoice(fields.chair,draft.chair);
          updateEffort();restoreChoice(fields.chair_effort,draft.effort);
          notice.textContent = roster.length ? '' : window.t('请先在电脑配置一个可用模型。');
          retry.hidden = !!roster.length;
          renderForm();
        } catch {
          notice.textContent = window.t('模型列表加载失败。');
          retry.hidden = false;
        }
      }
      retry.onclick = loadModels;
      fields.chair.addEventListener('change', updateEffort);
      loadModels();
      form.addEventListener('input', e=>{
        if(e.target===form || [fields.title,fields.chair].includes(e.target))invalidate();
        saveDraft();
      });
      again.onclick = requestDiscussion;
      renderForm();
    }
    form.onsubmit = async event => {
      event.preventDefault();
      if (busy || (planner && !roster.length)) return;
      const auto = automatic(), version = revision;
      const chair = auto || !planner ? fields.chair.value : '';
      const members = {};
      if (!auto) form.querySelectorAll('input[data-key]:checked').forEach(input => {
        members[input.dataset.key] = input.closest('.meeting-member').querySelector('select').value;
      });
      if ((!chair && !Object.keys(members).length)) {
        feedback.textContent = window.t('请选择参会成员。'); return;
      }
      const body = {space:fields.space.value, title:fields.title.value, chair, members};
      if (planner) body.materials = [...form.querySelectorAll('[data-selected-material]')].map(el => ({kind:el.dataset.kind,id:el.dataset.id}));
      else body.paper = fields.paper.value;
      if (auto) body.chair_effort = fields.chair_effort.value;
      if (planner) body.policy=Object.fromEntries([...form.querySelectorAll('[data-limit]')].map(el=>[el.dataset.limit,+el.value]));
      busy = true;
      submit.disabled = true;
      if (again) again.disabled = true;
      try {
        if (auto && (!plan || revise)) {
          revise=false;
          body.discussion='会前筹备\n'+conversation.join('\n')+'\n当前名单：'+JSON.stringify(plan||[])+'\n用户：'+(note.value.trim()||'请说明人数和分工的理由。');
          feedback.textContent = window.t('主持正在根据议题选择成员…');
          const data = await post('/api/meetings/recommend', body);
          if (version !== revision) return;
          plan = data.plan;
          conversation.push('你：'+(note.value.trim()||'推荐名单与分工'),'队长：'+(data.reply||plan.map(m=>m.name+' · '+m.task).join('\n')));
          note.value='';history.textContent=conversation.join('\n');drawPlan();saveDraft();
          feedback.textContent = '';
          preview.hidden = false;
          preview.scrollIntoView({block:'nearest'});
        } else {
          if (auto) body.plan = plan;
          const meeting = await post('/api/meetings', body);
          if(planner){localStorage.removeItem(draftKey);sessionStorage.removeItem("pm-prep-return")}
          location.assign(meeting.url);
        }
      } catch (error) { if (revision === version) feedback.textContent = error.message; }
      finally { busy = false; submit.disabled = false; renderForm(); }
    };
  }
  function localTime(value) {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString(document.documentElement.lang || undefined,
      {year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
  }
  root.querySelectorAll('time[datetime]').forEach(el=>{el.textContent=localTime(el.dateTime)});
  const log = root.querySelector('#meeting-log');
  const finish = root.querySelector('[data-op=finish]');
  let hasSummary = Boolean(root.querySelector('#manual-summary')?.value);
  const sources = [...root.querySelectorAll('#meeting-sources a[data-source-index]')];
  function linkSources(el) {
    if (!sources.length) return;
    const parts = el.textContent.split(/(〔资料\d+〕)/);
    if (parts.length === 1) return;
    el.replaceChildren(...parts.map((text,i) => {
      const ref = i % 2 && sources[Number(text.slice(3,-1))-1];
      if (!ref) return text;
      const link = document.createElement('a');
      link.href = ref.href; link.textContent = text; link.title = ref.textContent;
      return link;
    }));
  }
  root.querySelectorAll('#meeting-log article p,#summary-text').forEach(linkSources);
  function display(turns) {
    for (const turn of turns) {
      if (turn.id <= Number(root.dataset.after)) continue;
      root.dataset.after = turn.id;
      if (turn.kind === 'summary') {
        root.querySelector('#summary-text').textContent = turn.text;
        linkSources(root.querySelector('#summary-text'));
        if (!root.querySelector('#summary-editor').open) root.querySelector('#manual-summary').value = turn.text;
        hasSummary = true;
        if (finish) finish.hidden = true;
        continue;
      }
      const row = document.createElement('article');
      row.className = 'card';
      for (const [tag, value] of [['strong',turn.speaker], ['small',' '+turn.model+' · '+localTime(turn.created)], ['p',turn.text]]) {
        const el = document.createElement(tag); el.textContent = value; if (tag === 'p') linkSources(el); row.append(el);
      }
      log.append(row);
      if (finish && !hasSummary) finish.hidden = false;
    }
  }
  if(root.dataset.id){
    let updating=false, historyCursor=0;
    const versions=root.querySelector('#summary-history'), list=versions.querySelector('div');
    const saved=new Map();
    async function refresh(){
      if(updating || document.hidden)return;
      updating=true;
      try {
        const after=historyCursor;
        const response=await fetch('/api/meetings/'+root.dataset.id+'/updates?after='+after);
        if(!response.ok)return;
        const data=await response.json();
        if(data.closed && root.dataset.closed==='0' && !root.querySelector('#summary-editor').open && !root.querySelector('#host-note')?.value){location.reload();return}
        for(const t of data.turns){
          historyCursor=t.id;
          if(t.kind==='summary')saved.set(t.id,t);
        }
        if(saved.size>1){
          versions.hidden=false;list.replaceChildren();
          for(const t of saved.values()){
            const b=document.createElement('button');b.type='button';b.textContent=localTime(t.created)+' · '+t.text;
            b.onclick=()=>{root.querySelector('#manual-summary').value=t.text;root.querySelector('#summary-editor').open=true};
            list.append(b);
          }
        }
        const selector=root.querySelector('#speaker');
        if(selector && Array.isArray(data.members)){
          const before=selector.value;
          if(JSON.stringify([...selector.options].map(o=>[o.value,o.text]))!==JSON.stringify(data.members)){
            selector.replaceChildren(...data.members.map(([key,name])=>new Option(name,key)));
            if(data.members.some(([key])=>key===before))selector.value=before;
          }
        }
        if (Array.isArray(data.assignments)) {
          const list = root.querySelector('#room-assignments');
          const signature = JSON.stringify(data.assignments);
          if (list && list.dataset.entries !== signature) {
            showAssignments(list, data.assignments);
            list.dataset.entries = signature;
            root.querySelector('#attendees').textContent = data.assignments.map(m => m.name).join(' · ');
          }
          const start = root.querySelector('[data-op=chair]'), pause = root.querySelector('[data-op=pause]');
          if (start && pause) { start.hidden = data.chairActive; pause.hidden = !data.chairActive; }
        }
        const tree=root.querySelector('#meeting-branches'), signature=JSON.stringify(data.branches);
        if(tree && Array.isArray(data.branches) && tree.dataset.version!==signature){
          tree.dataset.version=signature;
          tree.replaceChildren(...data.branches.map(child=>{
            const p=document.createElement('p'), a=document.createElement('a');
            a.href='/meetings/'+child.id;a.textContent=child.title;
            p.style.paddingLeft=(child.depth-1)*12+'px';
            p.append(a,' · '+window.t(child.closed?'已结束':'进行中'));return p;
          }));
        }
        display(data.turns);
        if(data.processing || status.textContent.startsWith('等待承办手机'))status.textContent=data.processing || '';
      } finally {updating=false;}
    }
    refresh().catch(()=>{});setInterval(()=>refresh().catch(()=>{}),4000);
  }
  const saveSummary = root.querySelector('#save-summary');
  if (saveSummary) saveSummary.onclick = async () => {
    saveSummary.disabled = true;
    try {
      const text = root.querySelector('#manual-summary').value;
      const result = await post('/api/meetings/'+root.dataset.id+'/turn',{action:'summary',text,after:Number(root.dataset.after)});
      display(result.turns);root.querySelector('#summary-editor').open=false;status.textContent='';
    } catch(error){status.textContent=error.message}
    finally{saveSummary.disabled=false}
  };
  const buttons = [...root.querySelectorAll('[data-op]')];
  for (const btn of buttons) btn.onclick = async () => {
    const action = btn.dataset.op, host = action === 'host';
    const speaker = root.querySelector('#speaker'), note = root.querySelector('#host-note');
    if (action === 'close' && !await window.pmConfirm('结束本次会议并保留全部发言？')) return;
    if (action === 'finish' && !await window.pmConfirm('请点名的成员生成总结，成功后结束会议？')) return;
    const keys = action === 'round' ? [...speaker.options].map(o=>o.value) : [speaker.value];
    const affected = host ? [btn] : action === 'finish' ? buttons : buttons.filter(b=>b.dataset.op !== 'host');
    affected.forEach(b=>b.disabled=true);
    try {
      for (const key of keys) {
        status.textContent = host || ['close','chair','pause'].includes(action) ? '' : speaker.querySelector('option[value="'+CSS.escape(key)+'"]').textContent+' 正在发言…';
        const result = await post('/api/meetings/'+root.dataset.id+'/turn', {
          action:action === 'round' ? 'speak' : action, key, text:note.value, after:Number(root.dataset.after)
        });
        if (result.queued) status.textContent='等待承办手机打开会议室处理';
        if (result.closed) { location.reload(); return; }
        display(result.turns);
        if (host) note.value='';
      }
      if (!status.textContent.startsWith('等待')) status.textContent='';
    } catch (error) { status.textContent=error.message; }
    finally { affected.forEach(b=>b.disabled=false); }
  };
})();
