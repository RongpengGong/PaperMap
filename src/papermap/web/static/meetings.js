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
        const model=document.createElement('select');model.setAttribute('aria-label',row.name+' · '+window.t('模型'));
        model.replaceChildren(...roster.map(m=>new Option(m.label,m.key)));if(row.model)restoreChoice(model,row.model);
        model.hidden=!roster.length;model.onchange=()=>{row.model=model.value;row.effort='';saveDraft()};
        li.append(name,model,task,remove);list.append(li);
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
        (plan ||= []).push({id:opt.value,name:opt.text,task:opt.dataset.duty||opt.text,model:opt.dataset.model});drawPlan();saveDraft();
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
      form.querySelector('#plan-hint').hidden = note.closest('label').hidden = !auto;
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
          drawPlan();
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
      const chair = fields.chair.value;
      const members = {};
      if (!auto) form.querySelectorAll('input[data-key]:checked').forEach(input => {
        members[input.dataset.key] = input.closest('.meeting-member').querySelector('select').value;
      });
      if (!auto && !Object.keys(members).length) {
        feedback.textContent = window.t('请选择参会成员。'); return;
      }
      // flow "chat": stays open as a group chat in which the AI host picks who answers
      const body = {space:fields.space.value, title:fields.title.value, chair, members, flow:'chat'};
      if (planner) body.materials = [...form.querySelectorAll('[data-selected-material]')].map(el => ({kind:el.dataset.kind,id:el.dataset.id}));
      else body.paper = fields.paper.value;
      if (planner) body.chair_effort = fields.chair_effort.value;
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
  root.querySelectorAll('time[datetime]:not([data-short])').forEach(el=>{el.textContent=localTime(el.dateTime)});
  window.pmMeeting={post,localTime};
})();
