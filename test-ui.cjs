'use strict';
const fs=require('node:fs/promises'),path=require('node:path'),{spawn}=require('node:child_process'),{chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{
 const out=process.argv[2]||path.join(require('node:os').tmpdir(),'upload-budget-test');
 await fs.mkdir(out,{recursive:true});
 const srv=spawn('python',['-I','-B','start.py','--shared','--no-open'],{cwd:__dirname,stdio:['ignore','pipe','pipe']});let browser;
 try{
 const url=await new Promise((res,rej)=>{let t=setTimeout(()=>rej(Error('launcher timed out')),6000);
  srv.once('exit',c=>{clearTimeout(t);rej(Error('launcher exited '+c))});
  const lines=require('node:readline').createInterface({input:srv.stdout}); lines.on('line',v=>{if(v.startsWith('http://127.0.0.1:')){clearTimeout(t);res(v.trim())}});});
 browser=await chromium.launch({headless:true,...(process.env.BUDGET_CHROMIUM?{executablePath:process.env.BUDGET_CHROMIUM}:{})});
 const ctx=await browser.newContext({acceptDownloads:true,viewport:{width:900,height:860}});
 const p=await ctx.newPage(),err=[],net=[];
 p.on('pageerror',e=>err.push(e.message));p.on('request',r=>{if(/https?:/.test(r.url())&&!r.url().startsWith(url))net.push(r.url())});
 await p.goto(url);
 await p.screenshot({path:path.join(out,'home.png')});
 await p.locator('#limitOne').fill('1.001'); await p.locator('#limitAll').fill('1.001');
 // Valid extension only; these fixtures check byte counting, not image decoding.
 for(const n of [1000999,1001000,1001001]){
  await p.locator('#in').setInputFiles({name:'length.jpg',mimeType:'image/jpeg',buffer:Buffer.alloc(n)});
  assert.equal(await p.locator('#compress').isVisible(),n>1001000);
 }
 await p.locator('#limitOne').fill('2');
 await p.locator('#limitAll').fill('3');
 const samples=(await fs.readdir(path.join(__dirname,'qa/samples'))).filter(x=>/\.(pdf|jpe?g|png)$/i.test(x)).sort();
 assert.equal(samples.length,3);
 await p.locator('#in').setInputFiles(samples.map(x=>path.join(__dirname,'qa/samples',x)));
 await p.getByText('单份超限',{exact:false}).waitFor();
 await p.locator('#compress').click();
 await p.getByRole('heading',{name:'实际复核：大小达标',exact:true}).waitFor({timeout:120000});
 assert((await p.locator('#result').innerText()).includes('改动 1 份'));
 const details=p.locator('#result details').first();
 if(await details.count()){
 await details.locator('summary').click();
 await details.getByRole('button',{name:'放大原件',exact:true}).click();await p.locator('#zoom').waitFor();
 await p.locator('#close').click();console.log('Verified PDF zoom');
 }else{assert((await p.locator('#result').innerText()).includes('本机无法生成对照图'));console.log('Preview fallback; PDF zoom not tested');}
 await p.screenshot({path:path.join(out,'result.png'),fullPage:true});
 p.on("response",r=>{if(r.url().includes("/zip/")) console.log("ZipHTTP",r.url(),r.status());});const zx=p.getByRole("link",{name:"下载全部材料 ZIP",exact:true});const addr=await zx.getAttribute("href");console.log("ZIP href",addr);const pre=await ctx.request.get(new URL(addr,url).href);console.log("ZIP status",pre.status(),pre.headers()["content-disposition"]);
 const [dl]=await Promise.all([p.waitForEvent('download'),p.getByRole('link',{name:'下载全部材料 ZIP',exact:true}).click()]);
 assert(dl.suggestedFilename().endsWith('.zip'));await dl.saveAs(path.join(out,'实际下载.zip'));
 await p.locator('#limitOne').fill('0.001');await p.locator('#limitAll').fill('0.002');
 await p.locator('#compress').click();
 await p.getByRole('heading',{name:'没有在保守范围内找到达标副本',exact:true}).waitFor({timeout:120000});
 assert.equal(await p.locator('#result [href^="/zip/"]').count(),0);
 const x=await ctx.request.post(new URL('compress',url).href,{data:'x'});assert.equal(x.status(),403);
 const m=await browser.newPage({viewport:{width:360,height:640},isMobile:true,hasTouch:true});
 await m.goto(url);assert(await m.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 assert.deepEqual(err,[]);assert.deepEqual(net,[]);
 console.log('PASS under-size vs over-size; actual local candidate generation, decimal MB edge, ZIP download, impossible budget rejected, 360px, no external network.');
 }finally{if(browser)await browser.close();srv.kill()}
})().catch(e=>{console.error(e);process.exitCode=1});

