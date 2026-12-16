/* global self, clients */
const inboxFallback='/#settings/notifications';

function destination(payload){
 const id=payload?.data?.item_id;
 if(payload?.data?.kind!=='reminder'||typeof id!=='string'||!id)return {url:inboxFallback};
 try{
  const encodedId=encodeURIComponent(id);
  const url='/#inbox/'+encodedId;
  if(payload.url===url)return {url,encodedId};
 }catch{/* An invalid item identifier has no detail route. */}
 return {url:inboxFallback};
}

self.addEventListener('push',event=>{
 let payload;
 try{payload=event.data?.json();}catch{return;}
 if(typeof payload?.title!=='string'||typeof payload?.body!=='string')return;
 const id=payload.data?.reminder_id;
 const tag=typeof id==='string'&&payload.tag==='reminder-'+id?payload.tag:undefined;
 event.waitUntil(self.registration.showNotification(payload.title,{
  body:payload.body,tag,data:destination(payload),
 }));
});

self.addEventListener('notificationclick',event=>{
 event.notification.close();
 event.waitUntil((async()=>{
  const data=event.notification.data;
  let url=inboxFallback;
  if(typeof data?.encodedId==='string'&&data.url==='/#inbox/'+data.encodedId){
   try{
    if(encodeURIComponent(decodeURIComponent(data.encodedId))===data.encodedId){
     url=data.url;
     const item=await fetch('/api/items/'+data.encodedId,{signal:AbortSignal.timeout(2500)});
     if(item.status===404)url=inboxFallback;
    }
   }catch{/* The app can display a transient load error on the detail route. */}
  }
  const target=new URL(url,self.location.origin).href;
  const windows=await clients.matchAll({type:'window',includeUncontrolled:true});
  for(const client of windows){
   const current=new URL(client.url);
   if(current.origin!==self.location.origin||current.pathname!=='/')continue;
   try{
    const page=client.url===target?client:await client.navigate(target);
    if(page){await page.focus();return;}
   }catch{/* Try the next app window or open one. */}
  }
  await clients.openWindow(target);
 })());
});
