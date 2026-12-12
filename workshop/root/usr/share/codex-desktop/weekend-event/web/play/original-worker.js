import {createOriginalVM} from './original-vm.mjs';
let vm, busy=false;
self.onmessage=async ({data})=>{
  if(busy)return;
  busy=true;
  try{
    if(data.op==='init'){
      vm?.close();vm=await createOriginalVM(data.source);
      self.postMessage({op:'ready'});
    } else if(data.op==='step' && vm){
      self.postMessage({op:'frame', frame:vm.frame(data.keys)});
    } else throw Error('Unknown game request.');
  } catch{
    self.postMessage({op:'error'});
    self.close();
  } finally{busy=false;}
};
