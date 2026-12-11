import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validPath,hiddenPath,canTransfer,isText} from '../src/fileManagerPaths.ts';
test('safe dotfiles and hidden directories are valid',()=>{
 for(const path of ['.env','.env.local','.htaccess','.htpasswd','.git/config','assets/.hidden/settings','assets/.env.production']){
  assert.equal(validPath(path),true,path);assert.equal(hiddenPath(path),true,path);assert.equal(isText(path),true,path);
 }
 assert.equal(validPath('.git',true),true);assert.equal(validPath('assets/.config',true),true);
});
test('reject traversal, malformed names, and unsupported public files',()=>{
 for(const path of ['.','..','..env','../x.txt','/x.txt','a//x.txt','a\\x.txt','a/../x.txt','.env\n','secret.php','.php','.git/secret.PHP','config.json','README','a.zip','a/.x/../../x.txt']) assert.equal(validPath(path),false,path);
 assert.equal(validPath('assets/a.php.txt'),true);assert.equal(validPath('index.html'),true);
});
test('private content cannot be moved into a public path',()=>{
 assert.equal(canTransfer('.env','config.txt'),false);assert.equal(canTransfer('.config/settings','settings.txt'),false);assert.equal(canTransfer('.env','.env.local'),true);assert.equal(canTransfer('config.txt','.env'),true);
});
