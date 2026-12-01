const $=selector=>document.querySelector(selector);
const timers=new WeakMap();
function feedback(button,message,kind='success',pause=false){
  clearTimeout(timers.get(button));
  if(!button.dataset.originalLabel)button.dataset.originalLabel=button.textContent;
  button.textContent=message;button.dataset.feedback=kind;button.disabled=pause;
  timers.set(button,setTimeout(()=>{button.textContent=button.dataset.originalLabel;delete button.dataset.feedback;button.disabled=false},3000));
}
const copyPrompt=$('#copy-prompt');
copyPrompt.onclick=async()=>{try{await navigator.clipboard.writeText($('#cordium-prompt').value);feedback(copyPrompt,'Copied. Paste it into your AI assistant.')}catch(error){$('#cordium-prompt').focus();$('#cordium-prompt').select();feedback(copyPrompt,'Select the highlighted prompt to copy.','error')}};
$('#file').onchange=async event=>{const file=event.target.files[0];if(file)try{$('#html').value=await file.text()}catch(error){feedback($('#submit'),'Could not read this HTML file.','error')}};
$('#copy-link').onclick=async()=>{try{await navigator.clipboard.writeText($('#latest-preview').href);feedback($('#copy-link'),'Link copied')}catch(error){feedback($('#copy-link'),'Open the preview to copy its link.','error')}};
$('#upload').onsubmit=async event=>{
 event.preventDefault();const button=$('#submit');
 if(!$('#html').value.trim()){feedback(button,'HTML is required. Paste code or choose a file.','error');$('#html').focus();return}
 clearTimeout(timers.get(button));if(!button.dataset.originalLabel)button.dataset.originalLabel=button.textContent;
 button.disabled=true;button.textContent='Publishing…';delete button.dataset.feedback;
 try{
  const response=await fetch('/api/projects',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:$('#title').value,html:$('#html').value})});
  let data;try{data=await response.json()}catch(error){throw Error('Could not publish. Please try again.')}
  if(!response.ok)throw Error(data.error||'Upload failed. Please try again.');
  if(!/^[a-z0-9]{12}$/.test(data.id))throw Error('Could not verify the preview link.');
  const url=new URL(data.url);if(url.origin!==location.origin||url.pathname!=='/'+data.id)throw Error('Could not verify the preview link.');
  $('#latest-preview').href=url.href;$('#latest-project').hidden=false;
  feedback(button,'Your page is live: '+url.host+url.pathname,'success',true);
 }catch(error){feedback(button,error.message.slice(0,220),'error')}
};
const policyDialog=$('#policy-dialog');
$('#policy-link').addEventListener('click',event=>{if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey||!policyDialog.showModal)return;event.preventDefault();policyDialog.showModal();document.body.classList.add('policy-open')});
policyDialog.addEventListener('close',()=>document.body.classList.remove('policy-open'));
policyDialog.addEventListener('click',event=>{if(event.target===policyDialog){const box=policyDialog.getBoundingClientRect();if(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom)policyDialog.close()}});
