import { test, expect } from '@playwright/test';

test('directories, persistent filters, linked records and real keyboard search',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  await page.goto('/batches?page_size=1');
  await page.getByRole('button',{name:'Next',exact:true}).click();
  await expect(page).toHaveURL(/page=2/);
  await page.locator('.batch-card').first().getByRole('link',{name:'Open batch'}).click();
  await page.getByRole('link',{name:'Back to Batch Explorer'}).click();
  await expect(page).toHaveURL(/page=2/);
  await page.goto('/farms?q='+encodeURIComponent('Synthetic Browser'));
  await expect(page.getByRole('heading',{name:'Farms',exact:true})).toBeVisible();
  await page.locator('.participant-card').first().getByText('View details').click();
  await page.getByRole('link',{name:'Back to directory'}).click();
  await expect(page).toHaveURL(/q=Synthetic/);
  await page.keyboard.press('Control+k');
  await page.getByRole('textbox',{name:'Global search'}).fill(ctx.raw.code);
  await expect(page.locator('.search-result').first()).toContainText(ctx.raw.code);
  await page.getByRole('textbox',{name:'Global search'}).press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL('/batches/'+ctx.raw.id);
  await expect(page.locator('.graph-stage')).toBeVisible();
  await page.keyboard.press('Control+k');await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await page.goto('/participants/'+ctx.actors.warehouse);
  await expect(page.getByRole('button',{name:'Manufacturing',exact:true})).toHaveCount(0);
});

test('participant and raw batch registration persist and refresh',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  await page.goto('/registration');
  const name='Browser registered farm '+Date.now();
  await page.getByLabel('Business name').fill(name);
  await page.getByLabel('Business name').press('Tab');
  await expect(page.getByLabel('City / town')).toBeFocused();
  await page.getByLabel('City / town').fill('Mysuru');
  await page.getByLabel('Postal code').fill('570001');
  await page.getByLabel('Contact',{exact:true}).fill('browser@example.invalid');
  await page.getByRole('button',{name:'Review participant',exact:true}).click();
  await expect(page.getByRole('dialog')).toContainText(name);
  await page.getByRole('button',{name:'Confirm and save'}).click();
  await page.getByRole('link',{name:'Open '+name}).click();
  await page.reload();await expect(page.getByRole('heading',{name,exact:true})).toBeVisible();
  await page.getByRole('link',{name:'Register raw batch',exact:true}).click();
  await page.getByRole('combobox',{name:'Product',exact:true}).selectOption(String(ctx.products.Tomato));
  await page.getByLabel('Initial quantity').fill('25');
  await page.getByRole('button',{name:'Review raw batch'}).click();
  await page.getByRole('button',{name:'Confirm and save'}).click();
  await page.getByRole('link',{name:/Open B[0-9]/}).click();
  const id=page.url().split('/').pop();
  await page.reload();
  const stock=await (await request.get('/api/ui/stock?batch_id='+id)).json();
  expect(Number(stock.items[0].quantity)).toBe(25);
});

test('transfer calculates exact amount, commits stock and exposes transaction links',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  await page.goto(`/registration?op=transfer&participant_id=${ctx.actors.farm}&batch_id=${ctx.raw.id}`);
  await page.getByLabel('Destination participant').selectOption(String(ctx.actors.retailer2));
  await expect(page.getByRole('combobox',{name:/^Available batch/})).toContainText(ctx.raw.code);
  await page.getByLabel('Transfer quantity').fill('2');
  await page.getByLabel('Price per unit').fill('12.34');
  await expect(page.locator('.amount-preview strong')).toContainText('24.68');
  await page.getByRole('button',{name:'Review transaction'}).click();
  await page.getByRole('button',{name:'Confirm and save'}).click();
  await page.getByRole('link',{name:/Open T[0-9]/}).click();
  await page.reload();
  await expect(page.getByRole('heading',{name:/Transaction T[0-9]/})).toBeVisible();
  const stock=await (await request.get(`/api/ui/stock?participant_id=${ctx.actors.farm}&batch_id=${ctx.raw.id}`)).json();
  expect(Number(stock.items[0].quantity)).toBe(8);
});

test('manufacture commits output, input consumption and lineage atomically',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  await page.goto(`/registration?op=manufacture&participant_id=${ctx.actors.factory}`);
  await page.getByLabel('Recipe / output product').selectOption(String(ctx.recipe));
  await expect(page.getByLabel('Input batch ·').first()).toBeVisible();
  await page.getByLabel(/Input batch ·.*Tomato/).selectOption(String(ctx.raw.id));
  await page.getByLabel(/Input batch ·.*Sugar/).selectOption(String(ctx.sugar.id));
  await page.getByRole('button',{name:'Review manufacturing'}).click();
  await page.getByRole('button',{name:'Confirm and save'}).click();
  await page.getByRole('link',{name:/Open finished batch/}).click();
  const id=page.url().split('/').pop();await page.reload();
  const detail=await (await request.get('/api/ui/batches/'+id)).json();
  expect(detail.related.map((r:any)=>r.id)).toEqual(expect.arrayContaining([ctx.raw.id,ctx.sugar.id]));
  const stock=await (await request.get(`/api/ui/stock?participant_id=${ctx.actors.factory}&batch_id=${ctx.raw.id}`)).json();
  expect(Number(stock.items[0].quantity)).toBe(40);
});

test('empty, server error, retry and loading states are visible',async({page})=>{
  await page.goto('/batches?q=no-such-batch-zzzz');
  await expect(page.getByText('No records match these filters.')).toBeVisible();
  let fail=true;
  await page.route('**/api/ui/participants?**',async route=>{
    if(fail)await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Database temporarily unavailable'})});
    else {await new Promise(r=>setTimeout(r,400));await route.continue();}
  });
  await page.goto('/farms');
  await expect(page.getByRole('alert')).toContainText('Database temporarily unavailable');
  fail=false;await page.getByRole('button',{name:'Retry',exact:true}).click();
  await expect(page.locator('main').getByText('Loading records…')).toBeVisible();
  await expect(page.locator('.participant-card').first()).toBeVisible();
});

test('stale availability is rejected without a partial write',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  const url=`/api/ui/stock?participant_id=${ctx.actors.farm}&batch_id=${ctx.raw.id}`;
  const before=Number((await (await request.get(url)).json()).items[0].quantity);
  await page.goto(`/registration?op=transfer&participant_id=${ctx.actors.farm}&batch_id=${ctx.raw.id}`);
  await page.getByLabel('Destination participant').selectOption(String(ctx.actors.retailer));
  await expect(page.getByRole('combobox',{name:/^Available batch/})).toContainText(ctx.raw.code);
  await page.getByLabel('Transfer quantity').fill(String(before+1));
  expect(await page.getByLabel('Transfer quantity').evaluate((el:HTMLInputElement)=>el.validity.rangeOverflow)).toBe(true);
  await page.getByLabel('Transfer quantity').fill(String(before));
  await page.getByLabel('Price per unit').fill('10');
  await expect(page.locator('.amount-preview strong')).toContainText(String(before*10));
  const competing=await request.post('/api/transfers',{data:{batch_id:ctx.raw.id,source_id:ctx.actors.farm,destination_id:ctx.actors.retailer2,quantity:'1',unit_price:'10',transferred_at:new Date().toISOString()}});
  expect(competing.status()).toBe(201);
  const committed=await competing.json();
  // The form records whole seconds. Advance beyond the committed event's exact
  // timestamp so this case reaches stock validation rather than chronology.
  await expect.poll(()=>Math.floor(Date.now()/1000)*1000-new Date(committed.transferred_at).getTime()).toBeGreaterThan(0);
  const ist=new Date().toLocaleString('sv-SE',{timeZone:'Asia/Kolkata'}).replace(' ','T');
  await page.getByLabel('Transaction time (IST)').fill(ist);
  await page.getByRole('button',{name:'Review transaction'}).click();
  await page.getByRole('button',{name:'Confirm and save'}).click();
  await expect(page.getByRole('alert')).toContainText('Insufficient stock');
  await expect(page.getByText('Operation recorded',{exact:true})).toHaveCount(0);
  expect(Number((await (await request.get(url)).json()).items[0].quantity)).toBe(before-1);
});

test('expired stock and invalid routes are rejected, retail offers persist separately',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  const expired=await request.post('/api/batches/raw',{data:{product_id:ctx.products.Tomato,created_by_participant_id:ctx.actors.farm,initial_quantity:'5',produced_at:new Date(Date.now()-172800000).toISOString(),expires_at:new Date(Date.now()-86400000).toISOString()}});
  expect(expired.status()).toBe(201);const b=await expired.json();
  await page.goto(`/registration?op=transfer&participant_id=${ctx.actors.farm}&batch_id=${b.id}`);
  await expect(page.getByText('No eligible stock. Choose another source.')).toBeVisible();
  const payload={batch_id:b.id,source_id:ctx.actors.farm,destination_id:ctx.actors.retailer,quantity:'1',unit_price:'10',transferred_at:new Date().toISOString()};
  expect((await request.post('/api/transfers',{data:payload})).status()).toBe(422);
  expect((await request.post('/api/transfers',{data:{...payload,batch_id:ctx.raw.id,source_id:ctx.actors.retailer,destination_id:ctx.actors.farm}})).status()).toBe(422);
  expect((await request.post('/api/transfers',{data:{...payload,quantity:'0'}})).status()).toBe(422);
  const balances=await (await request.get(`/api/ui/stock?batch_id=${b.id}&eligible=false`)).json();
  expect(Number(balances.items[0].quantity)).toBe(5);
  await page.goto(`/participants/${ctx.actors.retailer}?tab=offers`);
  await page.getByRole('button',{name:'Record retail offer',exact:true}).click();
  await page.getByRole('combobox',{name:'Product',exact:true}).selectOption(String(ctx.products.Tomato));
  await page.getByLabel('Offer price per canonical unit').fill('19.50');
  await page.getByRole('button',{name:'Review offer',exact:true}).click();
  await page.getByRole('button',{name:'Confirm and save'}).click();
  await page.getByRole('link',{name:'Open retail offer',exact:true}).click();await page.reload();
  await expect(page.getByText('RETAIL_OFFER',{exact:true})).toBeVisible();
});

test('desktop and narrow layouts remain navigable',async({page})=>{
  const errors:string[]=[];page.on('pageerror',e=>errors.push(e.message));
  for(const [width,height] of [[1366,768],[1920,1080],[390,844]]){
    await page.setViewportSize({width,height});await page.goto('/');
    await expect(page.locator('.overview-counts')).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
    await page.screenshot({path:`test-results/overview-${width}.png`,fullPage:true});
  }
  await expect(page.getByRole('navigation',{name:'Main navigation'})).toBeVisible();
  await page.getByRole('navigation',{name:'Main navigation'}).getByRole('link',{name:'Batch Explorer'}).click();
  await expect(page.getByRole('heading',{name:'Batch Explorer',exact:true})).toBeVisible();
  expect(errors).toEqual([]);
});
