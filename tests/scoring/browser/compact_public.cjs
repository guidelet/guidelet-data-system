"use strict";
const {chromium}=require(process.env.SCORING_BROWSER_PLAYWRIGHT),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.SCORING_BROWSER_EXECUTABLE}),context=await browser.newContext({viewport:{width:1366,height:768}}),p=await context.newPage(),errors=[],base=process.env.SCORING_TEST_URL,out=process.env.SCORING_TEST_OUT,metadata=JSON.parse(process.env.SCORING_PUBLIC_METADATA);
 fs.mkdirSync(out,{recursive:true});p.on('pageerror',e=>errors.push(e.message));
 await p.goto(base+'/score/login');await p.locator('[name=username]').fill('hau');await p.locator('[name=password]').fill('test-hau');await p.locator('button[type=submit]').click();await p.waitForURL(base+'/score/');
 const java=metadata[0],cpp=metadata[1],gutter=n=>p.locator(`.line-number[data-line="${n}"]:visible`),sourceHashes=[];
 await p.goto(`${base}/score/${process.env.SCORING_TEST_SET}/${java.id}`);await p.waitForFunction(()=>document.querySelector('#checklist-json').value.includes('schema_version'));
 const original=await p.locator('#source-code').textContent();
 sourceHashes.push({public_source:java.public_source,sha256:crypto.createHash('sha256').update(original).digest('hex')});
 assert.equal(sourceHashes.at(-1).sha256,java.sha256);
 if(!await p.getByRole('button',{name:'Xác nhận template',exact:true}).count()){
  await p.locator('#manual-template').click();await gutter(java.template.start).click();await Promise.all([p.waitForResponse(r=>r.url().includes('/template-explanation')),gutter(java.template.end).click()]);
 }
 const band=p.locator('.template-band.candidate').filter({hasText:`dòng ${java.template.start}–${java.template.end}`});
 await p.waitForFunction(()=>!document.getElementById('template-notice').textContent&&!document.querySelector('.template-explanation')?.textContent.includes('Đang đọc'));
 await band.evaluate(el=>el.scrollIntoView({block:'start'}));
 assert.ok(await band.locator('.template-explanation').count());await p.screenshot({path:path.join(out,'java-why-1366.png')});
 await band.locator('.template-explanation').evaluate(el=>el.scrollTop=el.scrollHeight);await p.screenshot({path:path.join(out,'java-why-bottom-1366.png')});
 await band.getByRole('button',{name:'Vì sao nghi?',exact:true}).click();await band.evaluate(el=>el.scrollIntoView({block:'start'}));
 await p.screenshot({path:path.join(out,'java-before-1366.png')});
 await Promise.all([p.waitForResponse(r=>r.url().endsWith('/aids')),band.getByRole('button',{name:'Xác nhận template',exact:true}).click()]);await p.waitForTimeout(120);
 await p.locator('.template-band.confirmed').evaluate(el=>el.scrollIntoView({block:'start'}));
 await p.screenshot({path:path.join(out,'java-after-1366.png')});
 assert.equal(await p.locator('#source-code').textContent(),original);
 const other=await context.newPage();await other.goto(`${base}/score/${process.env.SCORING_TEST_SET}/${cpp.id}`);await other.waitForFunction(()=>document.querySelector('#checklist-json').value.includes('schema_version'));
 sourceHashes.push({public_source:cpp.public_source,sha256:crypto.createHash('sha256').update(await other.locator('#source-code').textContent()).digest('hex')});
 assert.equal(sourceHashes.at(-1).sha256,cpp.sha256);
 await other.locator('[data-step=B3]').click();await other.locator('#B3-M2').check();await other.locator('[data-target="B3-M2"]').click();
 const available=cpp.dead_lines.filter(n=>n>0);assert.ok(available.length>=2);
 for(const n of available.slice(0,6))await other.locator(`.line-number[data-line="${n}"]:visible`).click();
 await other.locator('#B3-M4').check();await other.locator('[data-target="B3-M4"]').click();await other.locator(`.line-number[data-line="${available[0]}"]:visible`).click();
 await other.locator('.code-row').filter({has:other.locator(`.line-number[data-line="${available[0]}"]`)}).evaluate(el=>el.scrollIntoView({block:'center'}));
 await other.screenshot({path:path.join(out,'cpp-dead-1366.png')});
 const prototype=await browser.newPage({viewport:{width:1366,height:768}});await prototype.goto('file:///'+process.env.SCORING_PROTOTYPE.replace(/\\/g,'/'),{waitUntil:'domcontentloaded'});await prototype.screenshot({path:path.join(out,'prototype-1366.png')});
 fs.writeFileSync(path.join(out,'public-source-integrity.json'),JSON.stringify({sourceHashes,codeUnchanged:true,errors},null,2));assert.deepEqual(errors,[]);await browser.close();console.log('PUBLIC_CODE_SCREENSHOTS_PASS');
})().catch(e=>{console.error(e);process.exit(1);});
