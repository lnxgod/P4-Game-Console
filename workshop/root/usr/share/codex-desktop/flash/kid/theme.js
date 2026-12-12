// Apply before paint. Theme changes affect the wrapper, never the live desktop iframe.
(()=>{
 const key='gamechangers.workshop.theme';
 const media=window.matchMedia('(prefers-color-scheme: dark)');
 const valid=value=>value==='light'||value==='dark';
 let chosen=null;
 try{const value=localStorage.getItem(key);if(valid(value))chosen=value;}catch{}
 function apply(){
  const theme=chosen||(media.matches?'dark':'light');
  document.documentElement.dataset.workshopTheme=theme;
  for(const button of document.querySelectorAll('[data-set-theme]'))button.setAttribute('aria-pressed',String(button.dataset.setTheme===theme));
 }
 apply();
 document.addEventListener('DOMContentLoaded',apply);
 document.addEventListener('click',event=>{
  const button=event.target.closest?.('[data-set-theme]');if(!button||!valid(button.dataset.setTheme))return;
  chosen=button.dataset.setTheme;try{localStorage.setItem(key,chosen);}catch{}apply();
 });
 media.addEventListener('change',()=>{if(!chosen)apply();});
 window.addEventListener('storage',event=>{if(event.key===key){chosen=valid(event.newValue)?event.newValue:null;apply();}});
})();
