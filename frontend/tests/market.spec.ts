import {test,expect} from '@playwright/test';

test('market keeps product units, trade and offer bases separate with persistent filters',async({page,request})=>{
  const ctx=await (await request.get('/api/test-context')).json();
  const start=new Date(Date.parse(ctx.t)-86400000).toISOString().slice(0,10);
  const end=new Date(Date.now()+86400000).toISOString().slice(0,10);
  await page.goto(`/market?product_id=${ctx.products.Tomato}&from_date=${start}&to_date=${end}`);
  await expect(page.getByRole('heading',{name:'Market',exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Stage and price-basis comparison',exact:true})).toBeVisible();
  await expect(page.locator('.price-chart')).toBeVisible();
  await expect(page.locator('.recharts-dot').first()).toBeVisible();
  await expect(page.getByRole('link',{name:'Export filtered CSV'})).toHaveAttribute('href',/product_id=/);
  await page.getByText('Underlying price records',{exact:true}).click();
  await page.getByRole('combobox',{name:'Price basis',exact:true}).selectOption('RETAIL_OFFER');
  await page.locator('a[href^="/records/price_observations/"]').first().click();
  await expect(page.getByRole('heading',{name:/Retail offer/})).toBeVisible();
  await page.getByRole('link',{name:'Back to records'}).click();
  await expect(page).toHaveURL(/basis=RETAIL_OFFER/);
  await expect(page.getByRole('combobox',{name:'Product',exact:true})).toHaveValue(String(ctx.products.Tomato));
  await page.getByRole('combobox',{name:'Seller / observer stage'}).selectOption('RETAILER');
  await expect(page.getByText('No trade data',{exact:true})).toBeVisible();
  await page.getByRole('combobox',{name:'Canonical unit'}).selectOption('litre');
  await expect(page.getByText('No observations match these filters.',{exact:true})).toBeVisible();
  await page.getByRole('combobox',{name:'Canonical unit'}).selectOption('kg');
  await page.reload();await expect(page.getByRole('combobox',{name:'Seller / observer stage'})).toHaveValue('RETAILER');
  await page.getByText('Model basis and synthetic holdout results',{exact:true}).click();
  await expect(page.getByText('No evaluated local model artifacts are available for this database.')).toBeVisible();
});
