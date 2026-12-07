document.addEventListener('DOMContentLoaded',()=>{
  document.querySelectorAll('input,select,textarea').forEach(el=>{
    el.addEventListener('input',()=>el.setCustomValidity(''));
    el.addEventListener('change',()=>el.setCustomValidity(''));
    el.addEventListener('invalid',()=>{
      if(el.validity.valueMissing)el.setCustomValidity('请填写或选择此项。');
      else if(el.validity.typeMismatch)el.setCustomValidity('请输入正确的格式。');
      else if(el.validity.patternMismatch)el.setCustomValidity('输入内容不符合要求，请核对后重试。');
      else if(el.validity.rangeUnderflow||el.validity.rangeOverflow)el.setCustomValidity('输入值超出允许范围。');
    });
  });
  document.querySelectorAll('[data-back]').forEach(b=>b.addEventListener('click',()=>history.length>1?history.back():location.assign('/')));
  document.querySelectorAll('[data-print]').forEach(b=>b.addEventListener('click',()=>window.print()));
  document.querySelectorAll('form[data-confirm]').forEach(f=>f.addEventListener('submit',e=>{if(!confirm(f.dataset.confirm))e.preventDefault()}));
  const params=new URLSearchParams(location.search);
  for(const field of ['household','site','profile','case','due','insurance']){let el=document.querySelector(`[name="${field}"]`);if(el&&params.get(field))el.value=params.get(field)}
  const siteSelect=document.querySelector('[name="site"][data-site-kinds]');
  if(siteSelect){
    const kinds=JSON.parse(siteSelect.dataset.siteKinds||'{}');
    const syncChecklist=()=>{
      const kind=kinds[siteSelect.value]||'';
      document.querySelectorAll('[data-check-kind]').forEach(el=>{
        const match=!kind||el.dataset.checkKind===kind;
        el.disabled=!match;
        const field=el.closest('.form-field');
        if(field)field.style.display=match?'':'none';
      });
    };
    siteSelect.addEventListener('change',syncChecklist);
    syncChecklist();
  }
  const identity=document.querySelector('[name="identity"]'),birth=document.querySelector('[name="birth_date"]'),sex=document.querySelector('[name="sex"]');
  if(identity)identity.addEventListener('change',()=>{identity.value=identity.value.trim().toUpperCase();if(/^\d{17}[\dX]$/.test(identity.value)){if(birth&&!birth.value)birth.value=identity.value.slice(6,10)+'-'+identity.value.slice(10,12)+'-'+identity.value.slice(12,14);if(sex)sex.value=Number(identity.value[16])%2?'M':'F'}});
});
