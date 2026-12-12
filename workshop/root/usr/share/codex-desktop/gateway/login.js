const form=document.getElementById('login'),submit=document.getElementById('submit'),status=document.getElementById('status');
form.onsubmit=async event=>{
  event.preventDefault();submit.disabled=true;status.textContent='';
  try{
    const response=await fetch('/_workshop/login-action',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Workshop-Action':'1'},body:JSON.stringify({username:form.username.value.trim(),password:form.password.value})});
    const value=await response.json();
    if(!response.ok)throw Error(value.error||'Could not sign in. Please try again.');
    form.password.value='';
    for(const key of ['quick-voice','quick-build-request:voice','quick-build-request:text'])sessionStorage.removeItem(key);
    const channel=new BroadcastChannel('workshop-account');channel.postMessage('changed');channel.close();
    window.location.replace('/');
  }catch(error){status.textContent=error.message;form.password.value='';form.password.focus();}
  finally{submit.disabled=false;}
};
