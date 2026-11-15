"use strict";
const {chromium}=require(process.env.SCORING_BROWSER_PLAYWRIGHT),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.SCORING_BROWSER_EXECUTABLE});
 const context=await browser.newContext({viewport:{width:1366,height:768},deviceScaleFactor:2}),p=await context.newPage();
 const base=process.env.SCORING_TEST_URL,set=process.env.SCORING_TEST_SET,ids=JSON.parse(process.env.SCORING_FIX_IDS),region=JSON.parse(process.env.SCORING_FIX_REGION),out=process.env.SCORING_TEST_OUT;
 fs.mkdirSync(out,{recursive:true});const errors=[],gradePosts=[],colors=[];
 context.on('page',page=>page.on('pageerror',e=>errors.push(e.message)));p.on('pageerror',e=>errors.push(e.message));
 context.on('request',request=>{if(request.method()==='POST'){const params=new URLSearchParams(request.postData()||'');if(['save','next'].includes(params.get('action')))gradePosts.push({url:request.url(),action:params.get('action')});}});
 const url=id=>`${base}/score/${set}/${id}`,gutter=(page,n)=>page.locator(`.line-number[data-line="${n}"]:visible`);
 async function ready(page){await page.waitForFunction(()=>document.querySelector('#checklist-json')?.value.includes('schema_version'));}
 async function audit(page,stage){
  const result=await page.evaluate(()=>{
   const view=document.getElementById('code-view'),original=document.getElementById('source-code');
   const selectors={keyword:'.k,.kd,.kn,.kp,.kr,.kt,.kc',string:'.s,.s1,.s2,.sc',comment:'.c,.c1,.cm,.ch,.cp,.cs'},result={dpr:devicePixelRatio,palette:{},overlays:0};
   for(const [category,selector] of Object.entries(selectors)){
    const token=view.querySelector('.code-cell '+selector.split(',').join(',.code-cell '));if(!token)throw new Error('No '+category+' token');
    const cls=token.className.split(' ').find(c=>original.querySelector('span.'+CSS.escape(c))),reference=original.querySelector('span.'+CSS.escape(cls));
    const actual=getComputedStyle(token).color,expected=getComputedStyle(reference).color;
    if(actual!==expected||actual===getComputedStyle(view).color)throw new Error(category+' color lost: '+actual+' / '+expected);
    result.palette[category]={className:cls,color:actual,line:+token.closest('.code-row').dataset.line};
   }
   for(const row of view.querySelectorAll('.has-evidence,.suggestion-flash,.template-signal,.confirmed-template')){
    result.overlays++;
    if(getComputedStyle(row).opacity!=='1')throw new Error('Token opacity altered by row overlay');
    for(const selector of Object.values(selectors))for(const token of row.querySelectorAll(selector)){
      const cls=token.className.split(' ').find(c=>original.querySelector('span.'+CSS.escape(c)));
      if(cls&&getComputedStyle(token).color!==getComputedStyle(original.querySelector('span.'+CSS.escape(cls))).color)throw new Error('Overlay changed '+cls);
    }
   }
   return result;
  });assert.equal(result.dpr,2);colors.push({stage,...result});return result;
 }
 await p.goto(base+'/score/login');await p.locator('[name=username]').fill('hau');await p.locator('[name=password]').fill('test-hau');await p.locator('button[type=submit]').click();await p.waitForURL(base+'/score/');
 await p.goto(url(ids[0]));await ready(p);const original=await p.locator('#source-code').textContent();
 const initial=await audit(p,'initial');
 for(const category of ['keyword','string','comment']){
  const n=initial.palette[category].line;await p.locator(`.code-row[data-line="${n}"]`).evaluate(el=>el.scrollIntoView({block:'center'}));await p.screenshot({path:path.join(out,`syntax-${category}-2x.png`)});
 }
 await p.locator('[data-step=B1]').click();await p.locator('#B1-L2-0').check();await p.locator('[data-target="B1-L2-0"]').click();await gutter(p,initial.palette.keyword.line).click();await audit(p,'evidence-yellow');
 await p.locator('#whitespace-toggle').click();await audit(p,'whitespace-on');await p.locator('#whitespace-toggle').click();await audit(p,'whitespace-off');
 await p.locator('#blank-toggle').click();await audit(p,'blank-fold-on');await p.locator('#blank-toggle').click();await audit(p,'blank-fold-off');
 await p.locator('#manual-template').click();await gutter(p,region.start).click();await Promise.all([p.waitForResponse(r=>r.url().includes('/template-explanation')),gutter(p,region.end).click()]);
 await p.waitForFunction(()=>!document.getElementById('template-notice').textContent&&!document.querySelector('.template-explanation')?.textContent.includes('Đang đọc'));
 const band=p.locator('.template-band.candidate').filter({hasText:`dòng ${region.start}–${region.end}`});
 await band.locator('.template-explanation button').first().click();assert.ok(await p.locator('.suggestion-flash').count());await audit(p,'purple-and-template-signals');
 await p.screenshot({path:path.join(out,'syntax-overlays-2x.png')});
 await Promise.all([p.waitForResponse(r=>r.url().endsWith('/aids')),band.getByRole('button',{name:'Xác nhận template',exact:true}).click()]);
 await p.waitForFunction(()=>!document.getElementById('template-notice').textContent);
 await p.getByRole('button',{name:'Mở xem',exact:true}).click();await audit(p,'template-open');
 await p.locator('.template-band.confirmed').evaluate(el=>el.scrollIntoView({block:'start'}));await p.screenshot({path:path.join(out,'template-open-2x.png')});
 assert.equal(await p.locator('#source-code').textContent(),original);assert.equal(gradePosts.length,0);
 // All keyboard saves below use synthetic submissions in this isolated test DB.
 const test=await context.newPage();await test.goto(url(ids[1]));await ready(test);
 await test.locator('#B1-L2-0').check();await test.locator('[data-target="B1-L2-0"]').click();await gutter(test,7).click();await test.locator('#blank-toggle').click();
 assert.equal(await gutter(test,7).count(),1);await test.locator('[data-step=B2]').click();assert.equal(await gutter(test,7).count(),1);
 await test.locator('[data-step=B1]').click();await gutter(test,7).click();assert.equal(await gutter(test,7).count(),0);
 await test.locator('[data-step=B3]').click();await test.locator('#B3-M7').check();await test.locator('[data-target="B3-M7"]').click();
 assert.equal(await test.locator('#blank-toggle').getAttribute('aria-pressed'),'false');assert.match(await test.locator('#blank-toggle').getAttribute('title'),/Tạm bỏ gộp/);
 assert.equal(await gutter(test,8).count(),1);await gutter(test,8).click();await test.locator('[data-step=B2]').click();
 assert.equal(await test.locator('#blank-toggle').getAttribute('aria-pressed'),'true');assert.equal(await gutter(test,8).count(),1);assert.equal(await gutter(test,7).count(),0);
 await test.locator('#B2-L3-0').check();await test.locator('[data-step=B1]').click();await test.locator('[data-show-clean]').first().click();await test.locator('#B1-L3-0').check();
 assert.equal(await test.getByRole('button',{name:'Lưu',exact:true}).isEnabled(),true);
 await test.locator('.source-scroll').focus();const before=test.url();await test.keyboard.press('Enter');await test.waitForTimeout(150);
 assert.equal(test.url(),before);assert.equal(gradePosts.length,0);
 // Repeat with dirty form contents so the Enter check cannot pass on a clean form alone.
 await test.locator('[data-note=questionsAsked]').click();await test.locator('[name=questionsAsked]').fill('synthetic keyboard test');await test.locator('.source-scroll').focus();await test.keyboard.press('Enter');assert.equal(gradePosts.length,0);
 await gutter(test,8).focus();await Promise.all([test.waitForURL(url(ids[2])),test.keyboard.press('Control+Enter')]);assert.equal(gradePosts.length,1);assert.equal(gradePosts[0].action,'next');
 await ready(test);for(const k of ['B1','B2','B3']){await test.locator(`[data-step=${k}]`).click();await test.locator(k==='B3'?'#B3-M9':`#${k}-L3-0`).check();}
 await test.locator('.source-scroll').focus();await Promise.all([test.waitForURL(`${base}/score/${set}/`),test.keyboard.press('Meta+Enter')]);assert.equal(gradePosts.length,2);
 assert.ok(gradePosts.every(post=>!post.url.includes(ids[0])));assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify({colors,plainEnterNoSubmit:true,ctrlEnterSavesSyntheticOnly:true,cmdEnterSavesSyntheticOnly:true,blankEvidenceAlwaysVisible:true,b3TemporaryUnfold:true,errors},null,2));
 await browser.close();console.log('WORKBENCH_FIXES_RETINA_PASS');
})().catch(e=>{console.error(e);process.exit(1);});
