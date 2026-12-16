(() => {
  const box=document.querySelector('#meeting');
  const current=box.dataset.id;
  function attachHandoff(article) {
    if (!article.matches('.them') || !document.querySelector('#work-question') || !document.querySelector('[data-work=child]')) return;
    const button=document.createElement('button');button.type='button';button.className='ghost-btn mr-hand';
    button.textContent=window.t('交给子会议');
    button.onclick=()=>{
      const question=document.querySelector('#work-question');
      window.pmMeetingInfo?.(true);question.closest('details').open=true;question.value=(article.querySelector('.mr-text')?.textContent || '').trim().slice(0,500);question.focus();
    };
    article.querySelector('.mr-who')?.append(button);
  }
  const log=box.querySelector('#meeting-log');
  if(log){
    log.querySelectorAll('article').forEach(attachHandoff);
    new MutationObserver(records=>records.forEach(r=>r.addedNodes.forEach(n=>{if(n.tagName==='ARTICLE')attachHandoff(n)}))).observe(log,{childList:true});
  }
  box.addEventListener('click',async event=>{
    const btn=event.target.closest('[data-work]'); if(!btn) return;
    const rid=btn.dataset.room || current, action=btn.dataset.work;
    const data={csrf:document.body.dataset.csrf};
    if(action==='delete'){
      const r=await fetch('/api/meetings/'+rid+'/children'); if(!r.ok) return;
      const dialog=document.createElement('dialog'), title=document.createElement('h3');
      dialog.className='meeting-delete-dialog';
      const actions=document.createElement('div');
      actions.className='meeting-delete-actions';
      title.textContent=window.t('将会议移入最近删除？');
      dialog.setAttribute('aria-label',title.textContent);
      dialog.append(title,actions);
      const options=(await r.json()).children ? [['keep','保留子会议为独立会议'],['tree','一起删除子会议']] : [['tree','停止并删除']];
      for(const [key,label] of [...options,['cancel','取消']]){
        const b=document.createElement('button');b.type='button';b.textContent=window.t(label);b.onclick=()=>dialog.close(key);actions.append(b);
      }
      const choice=new Promise(resolve=>dialog.onclose=()=>resolve(dialog.returnValue));
      document.body.append(dialog);dialog.showModal();
      const value=await choice;dialog.remove();
      if(!['keep','tree'].includes(value))return;data.keep=value==='keep';
    }
    if(action==='policy') for(const input of box.querySelectorAll('[data-limit]')) data[input.dataset.limit]=Number(input.value);
    if(action==='member') data.member=box.querySelector('#join-member').value;
    if(btn.dataset.task) data.task=Number(btn.dataset.task);
    if(action==='submit') data.index=Number(btn.dataset.index);
    if(action==='child' || action==='task'){
      data.text=data.task?box.querySelector('[data-followup="'+data.task+'"]').value:box.querySelector('#work-question').value;
      data.members=[...box.querySelectorAll('[data-child-member]:checked')].map(el=>el.value);
      data.member=box.querySelector('#task-member')?.value;
    }
    btn.disabled=true;
    try{
      const response=await fetch('/api/meetings/'+rid+'/work/'+action,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
      const result=await response.json(); if(!response.ok) throw Error(result.detail || '操作失败');
      if(result.url) location.assign(result.url);
      else if(action==='delete' && current) location.assign(box.querySelector('a[href^="/meetings?space="]').href);
      else location.reload();
    }catch(error){window.pmToast(error.message)}finally{btn.disabled=false}
  });
})();
