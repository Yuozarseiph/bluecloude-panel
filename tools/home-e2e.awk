# Update only the navigation assertions in the known v0.5.9 live browser test.
index($0,"await expect(page.getByRole('heading',{name:'Static website files',exact:true})).toBeVisible();") {
 print " await expect(page.getByRole('region',{name:'Account home'})).toBeVisible();";
 print " await expect(page.getByRole('button',{name:'Website to publish Choose a website',exact:true})).toHaveCount(0);";
 a++; next
}
index($0,"await page.getByRole('button',{name:'Website to publish Choose a website',exact:true}).click();") {
 print " await page.getByRole('region',{name:'Account home'}).getByRole('button',{name:'Administrator websites',exact:true}).click();"; b++; next
}
b==1 && c==0 && index($0,"await page.getByRole('option',{name:qaDomain,exact:true}).click();") {
 print " await page.getByRole('region',{name:'Account home'}).getByRole('button',{name:qaDomain,exact:true}).click();";
 print " await expect(page.getByRole('region',{name:'Website files'})).toBeVisible();";
 print " await expect(page.getByRole('complementary',{name:'Folders'})).toHaveCount(0);";
 print " await page.getByRole('button',{name:'Website tools',exact:true}).click();"; c++; next
}
index($0,"await page.getByLabel('Folder path',{exact:true}).fill('/');") {print " await page.getByRole('button',{name:'Parent folder',exact:true}).click();"; d++;next}
index($0,"await page.getByLabel('Folder path',{exact:true}).press('Enter');") {e++;next}
index($0,"await tenant.getByRole('button',{name:'Website to publish Choose a website',exact:true}).click();") {
 print "  const home=tenant.getByRole('region',{name:'Account home'});";
 print "  await expect(home.getByRole('button',{name:qaDomain,exact:true})).toBeVisible();";
 print "  await expect(home.getByRole('row')).toHaveCount(2);";
 print "  await expect(tenant.getByRole('button',{name:'Parent account folder'})).toHaveCount(0);";
 print "  await expect(tenant.getByRole('button',{name:'Administrator websites',exact:true})).toHaveCount(0);";
 f++;next
}
index($0,"await expect(tenant.getByRole('option',{name:qaDomain,exact:true})).toBeVisible();") {g++;next}
index($0,"await expect(tenant.getByRole('listbox').getByRole('option')).toHaveCount(2);") {h++;next}
index($0,"await tenant.getByRole('option',{name:qaDomain,exact:true}).click();") {
 print "  await home.getByRole('button',{name:qaDomain,exact:true}).click();";
 print "  await tenant.getByRole('button',{name:'Website tools',exact:true}).click();";i++;next
}
{print}
END {if(a!=1||b!=1||c!=1||d!=1||e!=1||f!=1||g!=1||h!=1||i!=1){print "Unexpected browser test source; no release preparation performed." > "/dev/stderr";exit 1}}
