import {test,expect} from '@playwright/test';

test('assistant returns database facts, SQL and contextual batch links',async({page,request})=>{
 const ctx=await (await request.get('/api/test-context')).json();
 await page.goto('/assistant');
 await page.getByLabel('Interpretation mode').selectOption('built-in');
 await page.getByLabel('Your question or request').fill('How many farms are there in Mysuru?');
 await page.getByRole('button',{name:'Send request'}).click();
 await expect(page.locator('.assistant-answer table')).toBeVisible();
 await page.getByText('View executed SQL').click();
 await expect(page.locator('.assistant-answer pre').first()).toContainText('COUNT(*)');
 await expect(page.locator('.assistant-answer pre').last()).toContainText('Mysuru');
 await page.goto('/assistant?batch_id='+ctx.raw.id);
 await page.getByLabel('Your question or request').fill('Where did this batch originate?');
 await page.getByRole('button',{name:'Send request'}).click();
 await expect(page.locator('.assistant-answer table a').first()).toBeVisible();
 await page.locator('.assistant-answer table a').first().click();
 await expect(page).toHaveURL('/batches/'+ctx.raw.id);
 await expect(page.getByRole('link',{name:'Ask AI about this batch'})).toBeVisible();
});

test('voice transcript is editable; transfer preview makes no write and confirmed stock persists',async({page,request})=>{
 const ctx=await (await request.get('/api/test-context')).json();
 const created=await request.post('/api/batches/raw',{data:{product_id:ctx.products.Tomato,created_by_participant_id:ctx.actors.farm,initial_quantity:'5',produced_at:new Date(Date.now()-86400000).toISOString(),expires_at:new Date(Date.now()+86400000).toISOString()}});
 expect(created.status()).toBe(201);const batch=await created.json();
 await page.addInitScript(()=>{
  class Recognition {
   onresult:((e:unknown)=>void)|null=null;onend:(()=>void)|null=null;
   start(){setTimeout(()=>{this.onresult?.({results:[[{transcript:'Transfer 1 kg from this factory to this shop'}]]});this.onend?.();},20);}
   stop(){this.onend?.();}abort(){}
  }
  Object.assign(window,{SpeechRecognition:Recognition});
 });
 const stockUrl=`/api/ui/stock?participant_id=${ctx.actors.farm}&batch_id=${batch.id}`;
 const before=Number((await (await request.get(stockUrl)).json()).items[0].quantity);
 await page.goto('/assistant');
 await page.getByRole('button',{name:'Voice to text'}).click();
 await expect(page.getByLabel('Your question or request')).toHaveValue('Transfer 1 kg from this factory to this shop');
 await expect(page.locator('.assistant-answer')).toHaveCount(0);
 await page.getByLabel('Your question or request').fill('Transfer 1 kg tomato from this farm to this shop');
 await page.getByRole('button',{name:'Send request'}).click();
 await expect(page.getByRole('heading',{name:'Prepare a transfer'})).toBeVisible();
 await page.getByLabel('Source participant').selectOption(String(ctx.actors.farm));
 await page.getByLabel('Destination participant').selectOption(String(ctx.actors.retailer));
 await page.getByRole('combobox',{name:'Product',exact:true}).selectOption(String(ctx.products.Tomato));
 await expect(page.getByRole('combobox',{name:/^Available batch/})).toContainText(batch.code);
 await page.getByRole('combobox',{name:/^Available batch/}).selectOption(String(batch.id));
 await page.getByLabel('Price per kg (INR)').fill('12.34');
 await page.getByRole('button',{name:'Review transfer'}).click();
 await expect(page.getByRole('dialog')).toContainText('12.34');
 expect(Number((await (await request.get(stockUrl)).json()).items[0].quantity)).toBe(before);
 await page.getByRole('button',{name:'Confirm and record transfer'}).click();
 await expect(page.getByRole('heading',{name:/Transfer T\d+ recorded/})).toBeVisible();
 expect(Number((await (await request.get(stockUrl)).json()).items[0].quantity)).toBe(before-1);
 await page.getByRole('link',{name:'Open source inventory'}).click();await page.reload();
 await expect(page.locator('main')).toContainText(batch.code);
});

test('permanent sidebar, assistant layouts and honest recognition/provider errors',async({page})=>{
 const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
 for(const [width,height] of [[1366,768],[1920,1080],[390,844]]){
  await page.setViewportSize({width,height});await page.goto('/assistant');
  await expect(page.getByRole('heading',{name:'Ask your database'})).toBeVisible();
  const nav=page.getByRole('navigation',{name:'Main navigation'});
  await expect(nav).toBeVisible();await expect(nav.getByRole('link')).toHaveCount(8);
  await expect(page.getByRole('button',{name:'Toggle navigation'})).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  await page.screenshot({path:`test-results/assistant-${width}.png`,fullPage:true});
 }
 await page.route('**/api/assistant/ask',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'The configured provider is unavailable. Select Built-in examples.'})}));
 await page.getByLabel('Your question or request').fill('Compare recent movements');
 await page.getByRole('button',{name:'Send request'}).click();
 await expect(page.getByRole('alert')).toContainText('unavailable');
 expect(errors).toEqual([]);
});
