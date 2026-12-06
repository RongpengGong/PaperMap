(() => {
  const styles = [['highlight','高亮'],['bold','加粗'],['italic','斜体'],['underline','下划线'],
    ['ink:red','红色'],['ink:blue','蓝色'],['ink:green','绿色'],['ink:purple','紫色'],['ink:default','默认字色']];
  const ink = {red:'light-dark(#9c2d32,#ffa9a5)',blue:'light-dark(#174f9a,#9ec7ff)',green:'light-dark(#17623c,#91dab0)',purple:'light-dark(#723999,#d6b4ff)'};
  const tr = window.pmT || (value => value);
  function node(tag, label) { const el=document.createElement(tag); if(label) el.textContent=label; return el; }
  function styleAt(base, saved, at, name) {
    const active = s => s.start<=at && at<s.end;
    const override=saved.find(s=>active(s) && (s.style===name || s.style==='off:'+name));
    return override ? override.style===name : base.some(s=>active(s) && s.style===name);
  }
  async function attach(panel, rel) {
    if(panel.dataset.busy) return;
    panel.dataset.busy='1';
    const old=panel.querySelector('[data-mark-body]'); if(old) old.remove();
    const area=node('div'); area.dataset.markBody=''; panel.append(area);
    const status=node('small'); area.append(status);
    try {
      let doc={scope:panel.dataset.markScope}, title=panel.querySelector('summary').textContent;
      if(rel) {
        const response=await fetch('/api/reading-marks/document?rel='+encodeURIComponent(rel));
        if(!response.ok) throw Error(tr('正文读取失败'));
        doc=await response.json(); title=rel;
      }
      const exchange=async ops=>{
        const reply=await window.pmApi('/api/reading-marks',{scope:doc.scope,title,ops});
        if(!reply.ok) throw Error(reply.detail || tr('同步失败'));
        return reply.blocks;
      };
      let saved=await exchange([]), blocks=doc.blocks || saved.map(b=>({...b,spans:[]}));
      const bar=node('div'); bar.className='chips-row'; area.append(bar);
      const text=node('div');text.className='md';area.append(text);
      let selection=[], writing=false;
      function paint(){
        text.replaceChildren();
        blocks.forEach((b,index)=>{
          const line=node(/^h[1-6]$/.test(b.kind)?b.kind:b.kind==='pre'?'pre':'p');
          line.dataset.markIndex=index;text.append(line);
          const base=b.spans||[], layers=saved.find(s=>s.key===b.key)?.spans||[];
          const cuts=[...new Set([0,b.value.length,...base.concat(layers).flatMap(s=>[s.start,s.end])])].sort((a,b)=>a-b);
          for(let i=1;i<cuts.length;i++){
            const start=cuts[i-1], span=node('span',b.value.slice(start,cuts[i]));
            const active=k=>styleAt(base,layers,start,k);
            if(active('bold'))span.style.fontWeight='bold';
            if(active('italic'))span.style.fontStyle='italic';
            if(active('underline'))span.style.textDecoration='underline';
            if(active('highlight')){span.style.background='#ffdf80';span.style.color='#513900';}
            const color=layers.find(s=>s.start<=start && start<s.end && s.style.startsWith('ink:'));
            if(color)span.style.color=ink[color.style.slice(4)];
            line.append(span);
          }
        });
      }
      function selected(){
        const sel=window.getSelection();
        if(!sel.rangeCount || sel.isCollapsed)return [];
        const range=sel.getRangeAt(0);if(!text.contains(range.startContainer)||!text.contains(range.endContainer))return [];
        return Array.from(text.children).flatMap(line=>{
          if(!range.intersectsNode(line))return [];
          const b=blocks[Number(line.dataset.markIndex)];
          function offset(n,i,fallback){
            if(!line.contains(n))return fallback;
            const r=document.createRange();r.selectNodeContents(line);r.setEnd(n,i);return r.toString().length;
          }
          const start=offset(range.startContainer,range.startOffset,0),end=offset(range.endContainer,range.endOffset,b.value.length);
          return start<end?[{key:b.key,value:b.value,start,end,base:b.spans||[]}]:[];
        });
      }
      text.addEventListener('pointerup',()=>{selection=selected()});
      text.addEventListener('keyup',()=>{selection=selected()});
      for(const [style,label] of styles){
        const button=node('button',tr(label));button.type='button';bar.append(button);
        button.onmousedown=e=>e.preventDefault();
        button.onclick=async()=>{
          if(writing)return;
          if(!selection.length){status.textContent=tr('请先选中正文。');return;}
          writing=true;
          try{
            const on=style.startsWith('ink:') || !selection.every(p=>{
              const spans=saved.find(b=>b.key===p.key)?.spans||[];
              const positions=[p.start,...p.base.concat(spans).flatMap(s=>[s.start,s.end]).filter(x=>x>p.start && x<p.end)];
              return positions.every(at=>styleAt(p.base,spans,at,style));
            });
            saved=await exchange(selection.map(({base,...p})=>({...p,style,on,uid:crypto.randomUUID()})));
            selection=[];paint();status.textContent=tr('已同步');
          }catch(e){status.textContent=e.message;}finally{writing=false;}
        };
      }
      paint();
    }catch(error){status.textContent=error.message;}finally{delete panel.dataset.busy;}
  }
  for(const body of document.querySelectorAll('[data-kb-notes]')){
    const panel=node('details'), summary=node('summary',tr('阅读标记'));panel.append(summary);
    body.before(panel);panel.ontoggle=()=>{if(panel.open)attach(panel,body.dataset.kbNotes);};
  }
  for(const panel of document.querySelectorAll('[data-mark-scope]'))panel.ontoggle=()=>{if(panel.open)attach(panel);};
})();
