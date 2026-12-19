/** Run repository-owned synthetic browser checks with an isolated Vite process. */
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { existsSync } from 'node:fs';
import { mkdir, writeFile } from 'node:fs/promises';
import { createServer } from 'node:net';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { chromium } from 'playwright';

const frontend=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const fixture=process.argv.includes('--fixture');
if(process.argv.slice(2).some(arg=>arg!=='--fixture'))throw new Error('Only --fixture is supported');
const suites=fixture?['preview']:['items-reader','source-provenance','source-response-identity','personal-time-errors','connections','connection-sync','muse','user-status','today','messages-schedule','schedule-mutations','reminder-settings','web-push','account-groups','local-sources','auto-sources'];
const probe=createServer();
probe.listen(0,'127.0.0.1');
await once(probe,'listening');
const port=probe.address().port;
await new Promise((resolve,reject)=>probe.close(error=>error?reject(error):resolve()));
const url=`http://127.0.0.1:${port}/`;
const localChrome='C:/Program Files/Google/Chrome/Application/chrome.exe';
const chrome=process.env.CHROME_PATH||(existsSync(localChrome)?localChrome:chromium.executablePath());
if(!existsSync(chrome))throw new Error('Browser missing. Run pnpm exec playwright install chromium, or set CHROME_PATH.');
const env={...process.env,VITE_DATA_MODE:fixture?'fixture':'api',VITE_API_URL:'http://127.0.0.1:9',CHROME_PATH:chrome};
for(const key of ['BAYMUSE_APP_URL','BAYMUSE_API_APP_URL','BAYMUSE_PERSONAL_APP_URL','BAYMUSE_CONNECTION_APP_URL','BAYMUSE_MUSE_APP_URL','BAYMUSE_STATUS_APP_URL','BAYMUSE_TODAY_APP_URL','BAYMUSE_MESSAGES_APP_URL','BAYMUSE_SCHEDULE_APP_URL','BAYMUSE_REMINDERS_APP_URL','BAYMUSE_AUTO_SOURCES_APP_URL'])env[key]=url;

const server=spawn(process.execPath,[resolve(frontend,'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port',String(port),'--strictPort'],{cwd:frontend,env,stdio:'inherit',windowsHide:true});
let startupError;
server.on('error',error=>{startupError=error;});
const serverStopped=once(server,'close').catch(()=>{});
const completed=[];
let activeCheck;
const stop=()=>{activeCheck?.kill();server.kill();};
const interrupt=()=>{stop();process.exitCode=130;};
process.once('SIGINT',interrupt);
process.once('SIGTERM',interrupt);
try{
  const deadline=Date.now()+30000;
  while(true){
    if(startupError)throw startupError;
    if(server.exitCode!==null||server.signalCode!==null)throw new Error('Vite exited before checks started');
    if(process.exitCode===130)throw new Error('Checks interrupted');
    try{if((await fetch(url,{signal:AbortSignal.timeout(1000)})).ok)break;}catch{}
    if(Date.now()>deadline)throw new Error('Timed out starting the isolated frontend');
    await delay(100);
  }
  for(const suite of suites){
    console.log(`\nChecking ${suite} (${fixture?'fixture preview':'controlled synthetic API'})`);
    activeCheck=spawn(process.execPath,[resolve(frontend,`checks/${suite}.mjs`)],{cwd:frontend,env,stdio:'inherit',windowsHide:true});
    const timeout=setTimeout(()=>activeCheck?.kill(),120000);
    try{
      const [code,signal]=await once(activeCheck,'exit');
      if(code!==0||signal)throw new Error(`${suite} failed (${signal||code})`);
    }finally{clearTimeout(timeout);activeCheck=undefined;}
    completed.push(suite);
  }
}finally{
  stop();
  await Promise.race([serverStopped,delay(5000)]);
  process.removeListener('SIGINT',interrupt);
  process.removeListener('SIGTERM',interrupt);
  await mkdir(resolve(frontend,'checks/artifacts'),{recursive:true});
  await writeFile(resolve(frontend,`checks/artifacts/${fixture?'fixture':'controlled'}-runner.json`),JSON.stringify({mode:fixture?'fixture':'controlled-synthetic',completed,expected:suites,passed:completed.length===suites.length,scope:'No backend, credentials, real messages, model or sending'},null,2));
}
