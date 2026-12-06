(() => {
  try {
    const key='papermap.phoneTheme', value=new URLSearchParams(location.search).get('phoneTheme') || sessionStorage.getItem(key) || '';
    if (!/^[a-z]{1,16}\.(system|light|dark|black|white)\.(mist|balanced|clear|crystal|off)$/.test(value)) return;
    const [palette,appearance,glass]=value.split('.');
    Object.assign(document.documentElement.dataset,{palette,appearance,glass});
    document.documentElement.toggleAttribute('data-reduce-glass',glass==='off');
    sessionStorage.setItem(key,value);
  } catch { /* The computer's selected palette is also usable without web storage. */ }
})();
