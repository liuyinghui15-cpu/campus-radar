import {letters,mobilePositions} from './gallery-data.js';
export function initGallery(onOpen){
 const container=document.querySelector('.gallery');
 const scene=document.querySelector('.home-scene');
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');
 let frame=0,disposed=false,visible=true,paused=false,elapsed=0,lastTime=0;
 const nodes=letters.map((letter,index)=>{
  const anchor=document.createElement('div');anchor.className='envelope-anchor';
  anchor.style.setProperty('--depth',letter.z);anchor.style.setProperty('--brightness',letter.light);
  if(letter.asset.startsWith('archive'))anchor.style.aspectRatio='1.52';
  const button=document.createElement('button');button.className='envelope';button.type='button';
  button.dataset.face=letter.asset.startsWith('wax')?'front':'back';button.dataset.index=index;
  button.setAttribute('aria-label',`${button.dataset.face==='front'?'火漆正面':'地址背面'}演示来信 ${index+1}，点击查看内容`);button.setAttribute('aria-haspopup','dialog');
  const image=document.createElement('img');image.src=`assets/${letter.asset}`;image.alt='';image.draggable=false;button.append(image);
  const activate=()=>{if(visible&&!document.hidden&&!document.querySelector('dialog[open]'))onOpen(button,index);};
  button.addEventListener('click',activate);
  anchor.append(button);container.append(anchor);return {anchor,button,letter};
 });
 function layout(){
  const mobile=matchMedia('(max-width:700px)').matches,width=scene.clientWidth,points=[];
  nodes.forEach(({anchor,letter},index)=>{
   const p=mobile?mobilePositions.get(index):letter;anchor.hidden=!p;if(!p)return;
   const bw=mobile?390:1440,bh=mobile?844:1000;
   anchor.style.left=`${p.x/bw*100}%`;anchor.style.top=`${p.y/bh*100}%`;anchor.style.setProperty('--size',`${p.w*width/bw}px`);
   points.push({x:p.x/bw*1440,y:p.y/bh*1000});
  });
  let path=`M ${points[0].x} ${points[0].y}`;
  for(let i=0;i<points.length-1;i++){const p0=points[Math.max(0,i-1)],p1=points[i],p2=points[i+1],p3=points[Math.min(points.length-1,i+2)];path+=` C ${p1.x+(p2.x-p0.x)/6} ${p1.y+(p2.y-p0.y)/6},${p2.x-(p3.x-p1.x)/6} ${p2.y-(p3.y-p1.y)/6},${p2.x} ${p2.y}`;}
  scene.querySelector('.thread path').setAttribute('d',path);
 }
 function draw(time){
  nodes.forEach(({button,anchor,letter},index)=>{
   if(anchor.hidden)return;
   const phase=index*1.73;
   // A gust travels across the gallery; each suspended letter catches it at
   // a different angle. Layered waves keep the motion continuous and bounded.
   const windTime=time-letter.x/1440*.9;
   const gust=reduced.matches?0:Math.pow((Math.sin(windTime*.85)+1)/2,2);
   const sway=reduced.matches?0:Math.sin(time*1.25+phase);
   const flutter=reduced.matches?0:Math.sin(time*3.1+phase*.7)*gust;
   const horizontal=sway*(3+gust*3)+flutter*.8;
   const vertical=reduced.matches?0:Math.sin(time*1.6+phase*.9)*(1.8+gust*1.8);
   button.style.transform=`translate3d(${horizontal}px,${vertical}px,0) rotateX(${letter.pitch+sway*.65+flutter*.5}deg) rotateY(${letter.yaw+sway*1.2+flutter*.6}deg) rotateZ(${letter.roll+sway*(.7+gust*.65)+flutter*.3}deg)`;
  });
 }
 function animate(ms){
  frame=0;
  if(disposed||document.hidden||!visible||paused||reduced.matches)return;
  if(lastTime)elapsed+=Math.min(ms-lastTime,50)/1000;
  lastTime=ms;draw(elapsed);frame=requestAnimationFrame(animate);
 }
 function resume(){
  cancelAnimationFrame(frame);frame=0;lastTime=0;
  if(reduced.matches)draw(elapsed);
  if(!disposed&&!document.hidden&&visible&&!paused&&!reduced.matches)frame=requestAnimationFrame(animate);
 }
 const observer=new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;resume();});
 observer.observe(scene);
 const dialogs=new MutationObserver(()=>{paused=Boolean(document.querySelector('dialog[open]'));resume();});
 document.querySelectorAll('dialog').forEach(dialog=>dialogs.observe(dialog,{attributes:true,attributeFilter:['open']}));
 layout();draw(0);window.addEventListener('resize',layout);document.addEventListener('visibilitychange',resume);reduced.addEventListener('change',resume);resume();
 return ()=>{disposed=true;cancelAnimationFrame(frame);observer.disconnect();dialogs.disconnect();window.removeEventListener('resize',layout);document.removeEventListener('visibilitychange',resume);reduced.removeEventListener('change',resume);};
}
