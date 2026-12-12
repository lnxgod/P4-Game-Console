export class BrowserSerialBridge {
  constructor(onStatus){this.onStatus=onStatus;this.port=null;this.ws=null;this.reader=null;this.pump=null;this.queue=Promise.resolve();this.closing=false;this.options=null;this.signals={dataTerminalReady:false,requestToSend:false};}
  async map(port){
    this.port=port;
    await this.configure({baudRate:115200,dataBits:8,stopBits:1,parity:'none',flowControl:'none'});
    const ws=this.ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/flash/serial/ws`);
    ws.binaryType='arraybuffer';
    await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('Docker serial bridge did not respond.')),10000);
      ws.onopen=()=>{clearTimeout(timer);resolve();};
      ws.onerror=()=>{clearTimeout(timer);reject(Error('Cannot connect to the Docker serial bridge.'));};
    });
    ws.onmessage=event=>{
      this.queue=this.queue.then(async()=>{
        const message=JSON.parse(event.data);
        if(message.type==='mapped'){this.onStatus('mapped');return;}
        if(!message.id)return;
        try{const result=await this.command(message);if(ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify({id:message.id,ok:true,result}));}
        catch(error){if(ws.readyState===WebSocket.OPEN)ws.send(JSON.stringify({id:message.id,ok:false,error:error.message}));}
      }).catch(error=>{this.onStatus('error',error.message);this.disconnect();});
    };
    ws.onclose=()=>{if(!this.closing){this.onStatus('disconnected');this.disconnect();}};
    ws.send(JSON.stringify({type:'hello',usb:port.getInfo()}));
  }
  async stopReader(){
    this.reading=false;
    if(this.reader)await this.reader.cancel().catch(()=>{});
    if(this.pump)await this.pump;
    this.reader=null;this.pump=null;
  }
  startReader(){
    this.reading=true;
    this.pump=(async()=>{
      while(this.reading && this.port?.readable){
        const reader=this.reader=this.port.readable.getReader();
        try{while(this.reading){const {value,done}=await reader.read();if(done)break;if(value?.length && this.ws?.readyState===WebSocket.OPEN){if(this.ws.bufferedAmount>1024*1024)throw Error('Serial network buffer full. Reconnect the board.');this.ws.send(value);}}}
        catch(error){if(this.reading){this.onStatus('error',error.message);this.ws?.close();this.reading=false;}}
        finally{reader.releaseLock();if(this.reader===reader)this.reader=null;}
      }
    })();
  }
  async configure(options){
    const value={baudRate:Number(options.baudRate),dataBits:Number(options.dataBits??8),stopBits:Number(options.stopBits??1),parity:options.parity??'none',flowControl:options.flowControl??'none'};
    if(!Number.isInteger(value.baudRate)||value.baudRate<300||value.baudRate>3000000||![7,8].includes(value.dataBits)||![1,2].includes(value.stopBits)||!['none','even','odd'].includes(value.parity)||!['none','hardware'].includes(value.flowControl))throw Error('Unsupported serial configuration.');
    if(JSON.stringify(value)===JSON.stringify(this.options))return;
    await this.stopReader();
    if(this.port.readable)await this.port.close();
    this.options=null;
    await this.port.open({...value,bufferSize:65536});
    this.options=value;await this.port.setSignals(this.signals);this.startReader();
  }
  async command(message){
    switch(message.op){
      case 'configure':await this.configure(message.options);return {};
      case 'signals':{
        const signals={};for(const key of ['dataTerminalReady','requestToSend','break'])if(key in message.signals){if(typeof message.signals[key]!=='boolean')throw Error('Invalid control signal');signals[key]=message.signals[key];}
        await this.port.setSignals(signals);Object.assign(this.signals,signals);return {};
      }
      case 'get-signals':return this.port.getSignals();
      case 'write':{
        const data=Uint8Array.from(atob(message.data),c=>c.charCodeAt(0));
        const writer=this.port.writable.getWriter();try{await writer.write(data);}finally{writer.releaseLock();}return {};
      }
      case 'purge':await this.stopReader();this.startReader();return {};
      default:throw Error('Unknown serial command');
    }
  }
  async disconnect(){
    if(this.closing)return;this.closing=true;
    this.ws?.close();await this.stopReader();
    if(this.port?.readable)await this.port.close().catch(()=>{});
    this.port=null;this.ws=null;this.options=null;this.onStatus('disconnected');
  }
}
