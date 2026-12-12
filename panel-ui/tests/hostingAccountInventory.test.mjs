import test from 'node:test';
import assert from 'node:assert/strict';
import {accountInventoryPage} from '../src/hostingAccountInventory.ts';
const accounts=Array.from({length:25},(_,i)=>({user_id:i+1,login:`qa-${i+1}`,enabled:i%2===0,package_name:i===24?'Special-Package':'basic'}));
test('account inventory filters full data before pagination',()=>{
 const result=accountInventoryPage(accounts,' SPECIAL-package ','all',1);
 assert.deepEqual(result.items,[accounts[24]]);
 assert.equal(result.total,1);
 assert.deepEqual(accountInventoryPage(accounts,'25','all',1).items,[accounts[24]]);
 assert.deepEqual(accountInventoryPage(accounts,'QA-25','all',1).items,[accounts[24]]);
});
test('account inventory paginates without altering source',()=>{
 const second=accountInventoryPage(accounts,'','all',2);
 assert.deepEqual(second.items,accounts.slice(10,20));
 assert.deepEqual([second.first,second.last,second.pages,second.total],[11,20,3,25]);
 assert.deepEqual(accountInventoryPage(accounts,'','all',3).items,accounts.slice(20));
 assert.equal(accounts.length,25);
});
test('account inventory combines login state and search',()=>{
 const result=accountInventoryPage(accounts,'qa-','disabled',1);
 assert.equal(result.total,12);
 assert.ok(result.items.every(a=>!a.enabled));
 assert.equal(accountInventoryPage(accounts,'special-package','disabled',1).total,0);
});
test('account inventory clamps stale and invalid page after refresh',()=>{
 assert.equal(accountInventoryPage(accounts.slice(0,12),'','all',3).page,2);
 assert.equal(accountInventoryPage(accounts,'','all',-1).page,1);
 assert.equal(accountInventoryPage(accounts,'','all',NaN).page,1);
 assert.deepEqual(accountInventoryPage(accounts,'not-found','all',3),{items:[],total:0,pages:1,page:1,first:0,last:0});
});
