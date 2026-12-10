(()=>{
  const dialog=document.getElementById('fontDialog');
  const tabs=[...dialog.querySelectorAll('[role="tab"]')];
  function select(index,focus=false){
    tabs.forEach((tab,i)=>{
      const active=i===index;
      tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;
      document.getElementById(tab.getAttribute('aria-controls')).hidden=!active;
    });
    document.getElementById('fontApply').hidden=tabs[index].id!=='generalSettingsTab';
    if(focus)tabs[index].focus();
  }
  tabs.forEach((tab,index)=>{
    tab.addEventListener('click',()=>select(index));
    tab.addEventListener('keydown',event=>{
      const next=event.key==='ArrowRight'?(index+1)%tabs.length:event.key==='ArrowLeft'?(index+tabs.length-1)%tabs.length:event.key==='Home'?0:event.key==='End'?tabs.length-1:null;
      if(next===null)return;
      event.preventDefault();select(next,true);
    });
  });
  dialog.addEventListener('radio-admin-open',()=>select(0));
  select(0);
})();
