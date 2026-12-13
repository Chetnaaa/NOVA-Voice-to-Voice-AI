const $=id=>document.getElementById(id), synth=window.speechSynthesis
let ws,live=false,rec,stream,ctx,out,node,next=0,playing=new Set(),last='',line
const statusText=s=>$('status').textContent=s
function add(who,text,merge=false){
 if(!line)$('log').replaceChildren()
 if(!merge||who!==last){
  line=document.createElement('p')
  const title=document.createElement('b')
  title.textContent=who+' · '
  line.append(title);$('log').append(line)
 }
 line.append(text);last=who;$('log').scrollTop=$('log').scrollHeight
}
function interrupt(){
 synth?.cancel();for(const s of playing)s.stop();playing.clear();next=0
}
function release(){
 rec?.abort();rec=null;stream?.getTracks().forEach(t=>t.stop());stream=null
 node?.disconnect();ctx?.close();ctx=null;node=null
 $('mic').textContent='Use mic'
}
function reset(message){
 const old=ws;ws=null;old?.close();interrupt();release();out?.close();out=null
 $('start').disabled=false;$('start').textContent='▶ Start session'
 for(const k of ['mic','stop','q','send'])$(k).disabled=true
 statusText(message)
}
function play(buf){
 const pcm=new Int16Array(buf),audio=out.createBuffer(1,pcm.length,24000)
 audio.getChannelData(0).set(Float32Array.from(pcm,x=>x/32768))
 const s=out.createBufferSource();s.buffer=audio;s.connect(out.destination)
 next=Math.max(out.currentTime,next);playing.add(s);s.onended=()=>playing.delete(s)
 s.start(next);next+=audio.duration
}
function speak(text){
 if(!synth)return
 const u=new SpeechSynthesisUtterance(text)
 u.lang=$('lang').value==='hi'?'hi-IN':'en-IN'
 const voice=synth.getVoices().find(v=>v.lang===u.lang&&/\b(male|rishi|aarav|hemant)\b/i.test(v.name))
 if(voice)u.voice=voice
 synth.speak(u)
}
function submit(q){
 if(!q.trim()||live||ws?.readyState!==1)return
 interrupt();add('You',q);ws.send(JSON.stringify({text:q,lang:$('lang').value}))
}
document.querySelector('form').onsubmit=e=>{e.preventDefault();submit($('q').value);$('q').value=''}
$('stop').onclick=interrupt
$('start').onclick=async()=>{
 if(ws)return reset('Session ended')
 $('start').disabled=true;statusText('Connecting…');line=null;last='';$('log').replaceChildren()
 try{
 out=new AudioContext();await out.resume()
 const r=await fetch('/session',{method:'POST',headers:{'X-Access-Code':$('code').value}})
 if(!r.ok)throw Error('Check access code or server')
 const data=await r.json();live=data.live
 $('mode').textContent=live?'GEMINI LIVE':'BROWSER DEMO'
 const socket=ws=new WebSocket(location.origin.replace(/^http/,'ws')+'/voice')
 socket.binaryType='arraybuffer'
 socket.onopen=()=>socket.send(data.token)
 socket.onclose=e=>{if(ws===socket)reset(({4429:'Two sessions already active',4408:'Session expired',4401:'Token rejected',1011:'Service unavailable. Check server settings.'})[e.code]||'Disconnected')}
 socket.onmessage=e=>{
  if(ws!==socket)return
  if(typeof e.data!=='string')return play(e.data)
  const m=JSON.parse(e.data)
  if(m.type==='ready'){
   $('start').disabled=false;$('start').textContent='End session'
   $('stop').disabled=$('mic').disabled=false
   $('q').disabled=$('send').disabled=live
   $('lang').disabled=live
   $('lang').options[0].textContent=live?'Auto language':'English · IN'
   if(live)$('lang').value='en'
   statusText(live?'Enable mic to speak':'Use mic or type a question')
  }
  if(m.type==='reply'){add('NOVA',m.text);speak(m.text)}
  if(m.type==='stop')interrupt()
  if(m.type==='end')last=''
  if(m.type==='caption')add(m.who,m.text,true)
  if(m.type==='tool')add('Tool',m.text)
 }
 }catch(e){reset(e.message)}
}
$('mic').onclick=async()=>{
 if(stream||rec){release();return statusText('Mic off')}
 interrupt()
 const current=ws
 try{
 if(!live){
  const SR=window.SpeechRecognition||window.webkitSpeechRecognition
  if(!SR)return statusText('Speech recognition unavailable. Type below.')
  const r=rec=new SR()
  r.lang=$('lang').value==='en'?'en-IN':'hi-IN'
  r.onresult=e=>{if(rec===r)submit(e.results[0][0].transcript)}
  r.onend=()=>{if(rec===r){rec=null;$('mic').textContent='Use mic';statusText('Tap mic for another turn')}}
  r.onerror=()=>{if(rec===r){rec=null;$('mic').textContent='Use mic';statusText('Speech unavailable. Try typing.')}}
  r.start()
 }else{
  $('mic').disabled=true
  const audio=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}})
  if(ws!==current){audio.getTracks().forEach(t=>t.stop());return}
  stream=audio;ctx=new AudioContext({sampleRate:16000})
  await ctx.resume();await ctx.audioWorklet.addModule('/capture.js')
  if(ws!==current)return
  node=new AudioWorkletNode(ctx,'pcm')
  node.port.onmessage=e=>{if(ws===current&&current.readyState===1&&current.bufferedAmount<64000)current.send(e.data)}
  ctx.createMediaStreamSource(stream).connect(node).connect(ctx.destination)
 }
 $('mic').textContent='Mute mic';statusText('Listening…')
 }catch{release();statusText('Check microphone permission and browser support')}
 finally{if(ws===current)$('mic').disabled=false}
}
const c=document.querySelector('canvas').getContext('2d')
function draw(t){
 c.clearRect(0,0,310,120);c.fillStyle='#fff'
 for(let i=0;i<47;i++){
 const a=playing.size||synth?.speaking||stream||rec?1:.28
 const h=3+a*88*Math.sin(i*Math.PI/46)**2*(.55+.45*Math.sin(i*.85+t/170))
 c.fillRect(16+i*6,60-h/2,3,h)
 }
 requestAnimationFrame(draw)
}
draw(0)
