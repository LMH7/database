document.addEventListener('DOMContentLoaded',()=>{
  document.querySelectorAll('[data-back]').forEach(b=>b.addEventListener('click',()=>history.length>1?history.back():location.assign('/')));
  document.querySelectorAll('[data-print]').forEach(b=>b.addEventListener('click',()=>window.print()));
  document.querySelectorAll('form[data-confirm]').forEach(f=>f.addEventListener('submit',e=>{if(!confirm(f.dataset.confirm))e.preventDefault()}));
  const params=new URLSearchParams(location.search);
  for(const field of ['household','site','profile','case','due','insurance']){let el=document.querySelector(`[name="${field}"]`);if(el&&params.get(field))el.value=params.get(field)}
  const identity=document.querySelector('[name="identity"]'),birth=document.querySelector('[name="birth_date"]'),sex=document.querySelector('[name="sex"]');
  if(identity)identity.addEventListener('change',()=>{identity.value=identity.value.trim().toUpperCase();if(/^\d{17}[\dX]$/.test(identity.value)){if(birth&&!birth.value)birth.value=identity.value.slice(6,10)+'-'+identity.value.slice(10,12)+'-'+identity.value.slice(12,14);if(sex)sex.value=Number(identity.value[16])%2?'M':'F'}});
});
