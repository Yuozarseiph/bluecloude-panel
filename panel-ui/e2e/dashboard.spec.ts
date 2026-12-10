import {test,expect} from '@playwright/test';
test('dashboard uses real health endpoints and supports search and theme',async({page})=>{
 await page.goto('/');
 await expect(page.getByRole('heading',{name:'Overview'})).toBeVisible();
 await expect(page.getByText('Connected',{exact:true})).toHaveCount(2);
 await page.getByRole('textbox',{name:'Find a feature…'}).fill('database');
 await expect(page.getByRole('heading',{name:'Databases',exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Email',exact:true})).toHaveCount(0);
 const initial=await page.locator('html').getAttribute('data-theme');
 await page.getByRole('button',{name:initial==='dark'?'Switch to light mode':'Switch to dark mode'}).click();
 await expect(page.locator('html')).toHaveAttribute('data-theme',initial==='dark'?'light':'dark');
});
