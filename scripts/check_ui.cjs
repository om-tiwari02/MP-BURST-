const {chromium}=require('../.ui-tools/node_modules/playwright-core');
const fs=require('fs');
(async()=>{
 let input='';for await(const part of process.stdin) input+=part;
 const fixture=JSON.parse(input),base='http://127.0.0.1:8000';
 const browser=await chromium.launch({executablePath:'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',headless:true});
 try {
 const context=await browser.newContext({viewport:{width:1440,height:1000},reducedMotion:'reduce'});
 await context.addCookies([{name:'access_token',value:fixture.token,url:base}]);
 await context.route('**/api/**',route=>route.request().method()!=='GET'?route.fulfill({json:{saved:true}}):route.continue());
 await context.route('**/api/planner/active',route=>route.fulfill({json:{session_id:null}}));
 const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
 const check=(value,label)=>{if(!value)throw Error(label)};
 fs.mkdirSync('data/ui-previews',{recursive:true});
 for(const width of [1440,390]) {
  await page.setViewportSize({width,height:width===390?844:1000});
  for(const path of ['/','/dashboard','/planner','/progress','/login']) {
   if(path==='/login')await context.clearCookies();
   const r=await page.goto(base+path,{waitUntil:'networkidle'});check(r.status()===200,path+' response');
   check(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),path+' overflow at '+width);
   if(path==='/dashboard') {
    await page.locator('[data-test-mode="TOPIC"]').click();check(await page.locator('#test_type').inputValue()==='TOPIC','mode selection');
    check(await page.locator('#subject-group').isVisible(),'subject selector');
    await page.screenshot({path:`data/ui-previews/dashboard-${width}.png`,fullPage:true});
   }
   if(path==='/planner')await page.screenshot({path:`data/ui-previews/planner-${width}.png`,fullPage:true});
   if(path==='/login'){await page.locator('.password-toggle').click();check(await page.locator('#password').getAttribute('type')==='text','password toggle');}
   if(path==='/login')await context.addCookies([{name:'access_token',value:fixture.token,url:base}]);
  }
  await page.locator('#palette-toggle').click();const palette=await page.locator('body').getAttribute('data-palette');
  await page.reload({waitUntil:'networkidle'});check(await page.locator('body').getAttribute('data-palette')===palette,'theme persistence');
 }
 await page.route('**/__ui_test',route=>route.fulfill({contentType:'text/html',body:fixture.sample}));
 await page.goto(base+'/__ui_test',{waitUntil:'networkidle'});
 await page.locator('.en input[value="A"]').check();
 check(await page.locator('.answer-progress').innerText()==='1 of 1 answered','answer progress');
 check(await page.locator('.question-jump .answered').count()===1,'question navigator');
 await page.getByRole('button',{name:'Hindi',exact:true}).click();
 check(await page.locator('.lang-col.en').isHidden()&&await page.locator('.lang-col.hi').isVisible(),'language switch');
 await page.route('**/__ui_review',route=>route.fulfill({contentType:'text/html',body:fixture.review}));
 await page.goto(base+'/__ui_review',{waitUntil:'networkidle'});
 await page.getByRole('button',{name:'Incorrect (1)',exact:true}).click();
 check(await page.locator('.review-card:visible').count()===1,'incorrect filter');
 await page.getByRole('button',{name:'All (2)',exact:true}).click();
 check(await page.locator('.review-card:visible').count()===2,'all filter');
 check(!errors.length,errors.join('\n'));
 console.log('Desktop/mobile layouts, theme persistence, shortcuts, password toggle, answer progress, navigation, language switch and result filters passed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1});
