"use strict";
const {chromium}=require(process.env.SCORING_BROWSER_PLAYWRIGHT),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.SCORING_BROWSER_EXECUTABLE});
 const base=process.env.SCORING_TEST_URL,set=process.env.SCORING_TEST_SET,ids=JSON.parse(process.env.SCORING_TEST_IDS),out=process.env.SCORING_TEST_OUT;
 fs.mkdirSync(out,{recursive:true});const errors=[];
 async function open(id){const context=await browser.newContext({viewport:{width:1560,height:1050}}),p=await context.newPage();p.on('pageerror',e=>errors.push(e.message));await p.goto(base+'/score/login');await p.locator('[name=username]').fill('hau');await p.locator('[name=password]').fill('test-hau');await p.locator('button[type=submit]').click();await p.waitForURL(base+'/score/');await p.goto(`${base}/score/${set}/${id}`);await p.waitForFunction(()=>document.querySelector('#checklist-json').value.includes('schema_version'));return {p,context};}
 const {p,context}=await open(ids[0]);
 assert.equal(await p.locator('#code-view .template-band.candidate').getByText('Nghi template',{exact:false}).count(),1);
 const original=await p.locator('#source-code').textContent();
 await p.screenshot({path:path.join(out,'java-before.png')});
 // Evidence conflict leaves both condition and mask intact.
 await p.locator('[data-step=B3]').click();await p.locator('#B3-M4').check();await p.locator('[data-target="B3-M4"]').click();await p.locator('.line-number[data-line="2"]:visible').click();
 await p.getByRole('button',{name:'Xác nhận template',exact:true}).click();await assert.match(await p.locator('#template-notice').textContent(),/Xung đột.*2/);
 assert.equal(JSON.parse(await p.locator('#checklist-json').inputValue()).template_mask.confirmed.length,0);
 await p.locator('.line-number[data-line="2"]:visible').click();
 await Promise.all([p.waitForResponse(r=>r.url().endsWith('/aids')),p.getByRole('button',{name:'Xác nhận template',exact:true}).click()]);
 assert.equal(await p.locator('.line-number[data-line="2"]:visible').isVisible(),false);
 assert.equal(await p.locator('#source-code').textContent(),original);
 await p.screenshot({path:path.join(out,'java-after.png')});
 await p.getByRole('button',{name:'Mở xem',exact:true}).click();assert.equal(await p.locator('.line-number[data-line="2"]:visible').isVisible(),true);
 await p.locator('.line-number[data-line="2"]:visible').click();assert.match(await p.locator('#conditions-notice').textContent(),/Không gắn/);
 // One shortcut expands/collapses without losing original source or numbering.
 await p.getByRole('button',{name:'Thu gọn',exact:true}).click();
 await p.locator('#B3-M4').uncheck();
 // Tab from the names field must stay in B2 and move to the next input.
 await p.locator('[data-step=B2]').click();await p.locator('#B2-L2-0').check();await p.locator('[data-target="B2-L2-0"]').click();const names=p.locator('[data-condition="B2-L2-0"] [data-extra]');await names.fill('n');await names.focus();await p.keyboard.press('Tab');assert.equal(await p.locator('.criterion.active').getAttribute('data-criterion'),'B2');assert.equal(await names.evaluate(el=>el===document.activeElement),false);
 await p.locator('[data-step=B2]').click();await p.keyboard.press('ArrowRight');assert.equal(await p.locator('.criterion.active').getAttribute('data-criterion'),'B3');
 // Inline loss protection, including cancel and confirm, preserves actual state.
 await p.locator('[data-step=B2]').click();await p.locator('.line-number[data-line="6"]:visible').click();if(!await p.locator('#B2-L3-0').isVisible())await p.locator('[data-criterion=B2] [data-show-clean]').click();await p.locator('#B2-L3-0').click();await assert.match(await p.locator('#condition-loss').textContent(),/B2 không thông tin: 1 dòng.*trường phụ/);await p.getByRole('button',{name:'Hủy',exact:true}).click();assert.equal(await names.inputValue(),'n');assert.equal(await p.locator('#B2-L2-0').isChecked(),true);
 if(!await p.locator('#B2-L3-0').isVisible())await p.locator('[data-criterion=B2] [data-show-clean]').click();await p.locator('#B2-L3-0').click();await p.getByRole('button',{name:'Đồng ý bỏ',exact:true}).click();assert.equal(await p.locator('#B2-L2-0').isChecked(),false);
 await p.locator('[data-step=B1]').click();await p.locator('#B1-L3-0').check();await p.locator('[data-step=B3]').click();await p.locator('#B3-M9').check();
 // Save through the real UI; the mask must survive a fresh GET.
 await p.getByRole('button',{name:'Lưu',exact:true}).click();await p.waitForLoadState('networkidle');assert.equal(JSON.parse(await p.locator('#checklist-json').inputValue()).template_mask.confirmed.length,1);
 await context.close();
 const cpp=await open(ids[1]);await cpp.p.screenshot({path:path.join(out,'cpp-template.png')});assert.ok(await cpp.p.getByText('Nghi template',{exact:false}).count());
 await cpp.p.getByRole('button',{name:'Sửa biên',exact:true}).click();for(const n of [2,5])await cpp.p.locator(`.line-number[data-line="${n}"]:visible`).click();
 assert.deepEqual(JSON.parse(await cpp.p.locator('#checklist-json').inputValue()).criteria.B1.evidence,{});
 await cpp.p.getByRole('button',{name:'Giữ để chấm',exact:true}).click();assert.equal(JSON.parse(await cpp.p.locator('#checklist-json').inputValue()).template_mask.kept.length,1);
 await cpp.p.getByRole('button',{name:'Khoanh template',exact:true}).click();for(const n of [2,5])await cpp.p.locator(`.line-number[data-line="${n}"]:visible`).click();
 await Promise.all([cpp.p.waitForResponse(r=>r.url().endsWith('/aids')),cpp.p.getByRole('button',{name:'Xác nhận template',exact:true}).click()]);
 assert.equal(JSON.parse(await cpp.p.locator('#checklist-json').inputValue()).template_mask.confirmed[0].source,'manual');
 await cpp.context.close();
 const dead=await open(ids[2]);await dead.p.locator('[data-step=B3]').click();await dead.p.locator('#B3-M2').check();await dead.p.locator('[data-target="B3-M2"]').click();for(const n of [1,3,5])await dead.p.locator(`.line-number[data-line="${n}"]:visible`).click();assert.match(await dead.p.locator('[data-condition="B3-M2"] .condition-lines').textContent(),/2 chỗ/);await dead.p.screenshot({path:path.join(out,'dead-sites.png')});
 assert.equal(await dead.p.locator('#B3-M4').isChecked(),false);await dead.context.close();assert.deepEqual(errors,[]);await browser.close();console.log('V14_BROWSER_PASS: mask, conflict, Tab, tabs, loss protection, save/reopen, D10, screenshots');
})().catch(e=>{console.error(e);process.exit(1);});
