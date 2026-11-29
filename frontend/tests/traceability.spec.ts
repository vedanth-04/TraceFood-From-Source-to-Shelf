import {test,expect} from '@playwright/test';

test('finished batches of one product open separate readable batch journeys',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  const batches=(await (await request.get('/api/ui/batches?product_id='+ctx.products.Sauce)).json()).items;
  for(const batch of batches.slice(0,2)){
    await page.goto('/batches/'+batch.id);
    await expect(page.getByRole('heading',{level:1})).toContainText(batch.code);
    await expect(page.locator('.material-node').first()).toBeVisible();
    for(const card of await page.locator('.material-node').all())await expect(card).toContainText(batch.code);
    await expect.poll(()=>page.evaluate(()=>{
      const bounds=document.querySelector('.graph-stage')!.getBoundingClientRect();
      return [...document.querySelectorAll('.material-node')].every(el=>{const r=el.getBoundingClientRect();return r.left>=bounds.left&&r.right<=bounds.right&&r.top>=bounds.top&&r.bottom<=bounds.bottom;});
    })).toBe(true);
  }
});

test('graph modes, edge drawer, simulation, saved reports and terminal resolution',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  const factory=(await (await request.get('/api/ui/participants/'+ctx.actors.factory)).json()).participant;
  const url='/batches/'+ctx.raw.id;
  await page.goto(url);
  await expect(page.locator('.material-node').first()).toBeVisible();
  const beforeZoom=await page.locator('.react-flow__viewport').getAttribute('style');
  await page.getByRole('button',{name:/Zoom in/i}).click();
  await expect.poll(()=>page.locator('.react-flow__viewport').getAttribute('style')).not.toBe(beforeZoom);
  await page.getByRole('button',{name:'Fit to view',exact:true}).click();
  await page.getByRole('button',{name:'Fullscreen',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>!!document.fullscreenElement)).toBe(true);
  await page.getByRole('button',{name:'Exit fullscreen',exact:true}).click();
  await expect.poll(()=>page.evaluate(()=>!!document.fullscreenElement)).toBe(false);
  await page.getByRole('button',{name:'Upstream',exact:true}).click();
  await expect(page).toHaveURL(/mode=upstream/);
  await page.getByRole('button',{name:'Complete',exact:true}).click();
  await page.locator('.trace-edge-label').first().click();
  await expect(page.getByRole('complementary',{name:'Graph details'})).toContainText(/Transfer details|Manufacturing input/);
  await page.getByRole('button',{name:`Actions ${ctx.raw.code} at ${factory.name}`,exact:true}).click();
  await page.getByRole('button',{name:'Simulate defect',exact:true}).click();
  await page.getByRole('button',{name:'Run simulation',exact:true}).click();
  await expect(page.getByRole('region',{name:'Hypothetical simulation — no report saved'})).toBeVisible();
  await expect(page.locator('.simulated').first()).toBeVisible();
  await page.getByRole('button',{name:'Reset view & simulation'}).click();
  await expect(page.getByRole('region',{name:'Hypothetical simulation — no report saved'})).toHaveCount(0);
  await page.getByRole('button',{name:`Actions ${ctx.raw.code} at ${factory.name}`,exact:true}).focus();
  await page.keyboard.press('Enter');
  await page.getByRole('button',{name:'Report defect',exact:true}).click();
  await page.getByLabel('Defect type',{exact:true}).fill('Packaging concern');
  await page.getByLabel('Description',{exact:true}).fill('Isolated browser report; not a real finding.');
  const saved=page.waitForResponse(r=>r.url().endsWith('/api/trace/reports')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Confirm and save report',exact:true}).click();
  const response=await saved;expect(response.status()).toBe(201);const result=await response.json();const rid=result.report.id;
  await expect(page.locator('.material-node.source')).toBeVisible();
  await page.getByRole('button',{name:'Reset view & simulation'}).click();
  await expect(page.locator('.material-node.source')).toBeVisible();
  await page.reload();await expect(page.locator('.material-node.source')).toBeVisible();
  await page.getByText('Defect history for this batch',{exact:true}).click();
  await page.getByRole('button',{name:'Resolve D'+rid,exact:true}).click();
  await page.getByRole('button',{name:'Confirm resolution',exact:true}).click();
  await expect(page.getByRole('button',{name:'Resolve D'+rid,exact:true})).toHaveCount(0);
  await page.reload();
  const history=await (await request.get('/api/trace/reports?batch_id='+ctx.raw.id)).json();
  expect(history.items.find((r:any)=>r.id===rid).status).toBe('RESOLVED');
  await page.getByRole('button',{name:/Notifications:/}).click();
  await expect(page.getByRole('dialog',{name:'Notifications',exact:true})).toBeVisible();
  await page.getByRole('dialog',{name:'Notifications',exact:true}).getByRole('button',{name:'Close',exact:true}).click();
  await page.setViewportSize({width:1920,height:1080});
  await page.screenshot({path:'test-results/traceability-1920.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
});
