for(const button of document.querySelectorAll('[data-copy]')){
 const original=button.textContent;let timer;
 button.addEventListener('click',async()=>{clearTimeout(timer);const source=document.getElementById(button.dataset.copy);try{await navigator.clipboard.writeText(source.textContent);button.textContent='Copied. Ready to paste.'}catch(error){const selection=getSelection(),range=document.createRange();range.selectNodeContents(source);selection.removeAllRanges();selection.addRange(range);button.textContent='Copy the highlighted text.'}timer=setTimeout(()=>button.textContent=original,3000)});
}
