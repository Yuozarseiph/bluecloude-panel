import {test,expect} from '@playwright/test';
import {readFileSync} from 'node:fs';

test('real administrator signs in, uses dashboard and signs out',async({page})=>{
 const fixture=process.env.PANEL_E2E_CREDENTIAL_FILE;
 if(!fixture)throw new Error('Use tests/test-auth-live.sh to supply interactive credentials.');
 const {login,password}=JSON.parse(readFileSync(fixture,'utf8')) as {login:string,password:string};
 await page.goto('/');
 await expect(page.getByRole('heading',{name:'Sign in'})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Overview'})).toHaveCount(0);
 await page.getByLabel('Username',{exact:true}).fill(login);
 try { await page.getByLabel('Password',{exact:true}).fill(password); } catch { throw new Error('Could not fill password field'); }
 await page.getByRole('button',{name:'Sign in',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Overview'})).toBeVisible();
 await expect(page.getByText('Connected',{exact:true})).toHaveCount(2);
 await page.reload();
 await expect(page.getByRole('heading',{name:'Overview'})).toBeVisible();
 await page.getByRole('textbox',{name:'Find a feature…'}).fill('database');
 await expect(page.getByRole('heading',{name:'Databases',exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Email',exact:true})).toHaveCount(0);
 const initial=await page.locator('html').getAttribute('data-theme');
 await page.getByRole('button',{name:initial==='dark'?'Switch to light mode':'Switch to dark mode'}).click();
 await expect(page.locator('html')).toHaveAttribute('data-theme',initial==='dark'?'light':'dark');
 await page.getByRole('button',{name:'Sign out',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Sign in'})).toBeVisible();
 await page.reload();
 await expect(page.getByRole('heading',{name:'Sign in'})).toBeVisible();
 expect(await page.evaluate(async()=> (await fetch('/api/v1/agent/ping')).status)).toBe(401);
});
