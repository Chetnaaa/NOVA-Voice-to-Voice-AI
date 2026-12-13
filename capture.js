class PCM extends AudioWorkletProcessor {
 constructor(){super();this.buf=new Int16Array(1024);this.i=0}
 process(inputs){
  for(const x of inputs[0][0]||[]){
   this.buf[this.i++]=Math.max(-32768,Math.min(32767,x*32768))
   if(this.i===1024){this.port.postMessage(this.buf.buffer);this.i=0}
  }
  return true
 }
}
registerProcessor('pcm',PCM)
