import {letters,mobilePositions} from './gallery-data.js';
export function initGallery(onOpen){
 const container=document.querySelector('.gallery');
 const scene=document.querySelector('.home-scene');
 const reduced=matchMedia('(prefers-reduced-motion: reduce)');
 let frame=0,disposed=false,hoverTimer=0;
 const nodes=letters.map((letter,index)=>{
  const anchor=document.createElement('div');anchor.className='envelope-anchor';
  anchor.style.setProperty('--depth',letter.z);anchor.style.setProperty('--brightness',letter.light);
  if(letter.asset.startsWith('archive'))anchor.style.aspectRatio='1.52';
  const button=document.createElement('button');button.className='envelope';button.type='button';
  button.dataset.face=letter.asset.startsWith('wax')?'front':'back';button.dataset.index=index;
  button.setAttribute('aria-label',`${button.dataset.face==='front'?'火漆正面':'地址背面'}演示来信 ${index+1}，打开查看关键词`);button.setAttribute('aria-haspopup','dialog');
  const image=document.createElement('img');image.src=`assets/${letter.asset}`;image.alt='';image.draggable=false;button.append(image);
  const activate=()=>{clearTimeout(hoverTimer);if(!document.querySelector('dialog[open]'))onOpen(button,index,button.dataset.face);};
  button.addEventListener('pointerenter',event=>{if(event.pointerType==='mouse'&&!reduced.matches){clearTimeout(hoverTimer);hoverTimer=setTimeout(activate,350);}});
  button.addEventListener('pointerleave',()=>clearTimeout(hoverTimer));button.addEventListener('click',activate);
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
 function animate(ms){
  if(disposed)return;const time=ms/1000;
  if(!document.hidden&&!document.querySelector('dialog[open]'))nodes.forEach(({button,anchor,letter},index)=>{
   if(anchor.hidden)return;
   const t=time-index*.28,phase=index*1.73;
   const gust=Math.pow(Math.max(0,Math.sin(t*.23)),4);
   const breeze=reduced.matches?0:Math.sin(t*.71+phase)*.6+Math.sin(t*1.13+phase*.7)*.3+gust*Math.sin(t*1.8+phase)*1.4;
   const lift=reduced.matches?0:Math.sin(t*.47+phase)*2+gust*3;
   button.style.transform=`rotateX(${letter.pitch+breeze*.35}deg) rotateY(${letter.yaw+breeze*1.6}deg) rotateZ(${letter.roll+breeze}deg) translateY(${lift}px)`;
  });
  frame=requestAnimationFrame(animate);
 }
 layout();window.addEventListener('resize',layout);frame=requestAnimationFrame(animate);
 return ()=>{disposed=true;clearTimeout(hoverTimer);cancelAnimationFrame(frame);window.removeEventListener('resize',layout);};
}
