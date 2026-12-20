"""Prueba local sin red con navegador efímero."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import csv
root=Path(__file__).parent.resolve()
fail=[];count=0
with (root/'results/economic_results.csv').open() as f:
 e=[x for x in csv.DictReader(f) if x['arm']=='base']
with sync_playwright() as p:
 browser=p.chromium.launch(channel='chrome',headless=True,args=['--disable-background-networking'])
 ctx=browser.new_context(offline=True)
 page=ctx.new_page();page.on('pageerror',lambda e:fail.append(str(e)))
 page.goto((root/'INFORME.html').as_uri())
 assert not fail,fail
 for w in [1280,390]:
  page.set_viewport_size({'width':w,'height':900})
  page.locator('details').evaluate_all('els=>els.forEach(e=>e.open=true)')
  for h in ['30','60','90']:
   page.select_option('#h',h)
   assert page.locator('#path tbody tr').count()==10
   if h=='90':assert page.locator('#path tbody tr').filter(has_text='Horario').locator('td').nth(7).inner_text()=='—'
  for b in ['AB','S']:
   page.select_option('#bp',b)
   assert page.locator('#book tbody tr').count()==5
  for s in ['US Tech 100','US SP 500']:
   page.select_option('#s',s)
   for period in ['A','B','AB','S']:
    page.select_option('#p',period)
    assert page.locator('#curve path').count()==7
    assert page.locator('#pairs tbody tr').count()==3
    for i,v in enumerate(['V0','V1','V2','V3']):
     page.select_option('#v',v)
     r=next(r for r in e if r['instrument']==s and r['period']==period and r['version']==v)
     assert page.locator('#trades tbody tr').count()==int(r['n'])
     value=page.locator('#econ tbody tr').nth(i).locator('td').nth(6).inner_text()
     assert abs(float(value.replace(',','.'))-float(r['net_r']))<=.0051,value
     count+=1
    assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth+1'),w
    assert not page.locator('body').inner_text().count('NaN')
  if w==1280:page.screenshot(path=str(root/'cache/ui.png'))
 browser.close()
assert not fail,fail
print('OK',count,'comprobaciones de vista y libro, desktop + mobile. Sin red.')
