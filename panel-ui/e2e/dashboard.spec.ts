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
 await expect(page.getByText('CPU usage',{exact:true})).toBeVisible();
 await expect(page.getByText('Memory usage',{exact:true})).toBeVisible();
 for (const viewport of [{width:1920,height:600},{width:1280,height:600},{width:390,height:600}]) {
  await page.setViewportSize(viewport);
  // The main area spans its flex parent at every size, without a desktop max-width.
  await expect.poll(()=>page.locator('main').evaluate(el=>Math.abs(el.getBoundingClientRect().width-el.parentElement!.getBoundingClientRect().width))).toBeLessThan(2);
  await expect.poll(()=>page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThan(2);
  await page.evaluate(()=>window.scrollTo(0,document.documentElement.scrollHeight));
  await expect.poll(()=>page.evaluate(()=>window.scrollY)).toBeGreaterThan(0);
  await expect.poll(()=>page.locator('header').evaluate(el=>Math.round(el.getBoundingClientRect().top))).toBe(0);
 }
 await page.setViewportSize({width:1280,height:720});
 await page.getByRole('navigation').getByRole('button',{name:'Domains',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Domains',exact:true})).toBeVisible();
 await expect(page.getByText('Local HTTP preview only.',{exact:false})).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Users',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Create user'})).toBeVisible();
 await expect(page.getByRole('cell',{name:login.toLowerCase()+' (you)',exact:true})).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Audit log',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Audit log',exact:true})).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Account settings',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Change password',exact:true})).toBeVisible();
 await page.getByRole('navigation').getByRole('button',{name:'Dashboard',exact:true}).click();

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
