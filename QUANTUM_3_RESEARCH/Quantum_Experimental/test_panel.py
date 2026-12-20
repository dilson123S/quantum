from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parent
with sync_playwright() as p:
 browser=p.chromium.launch(executable_path='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless=True,args=['--disable-background-networking','--disable-gpu'])
 for w in (1320,390):
  page=browser.new_page(viewport={'width':w,'height':890})
  errors=[]
  page.on("pageerror",lambda err:errors.append(str(err)))
  page.goto((root/'results'/'Quantum_Experimental.html').as_uri())
  assert not errors,errors
  print(w,page.locator('#detail').inner_text(),page.evaluate('document.documentElement.scrollWidth'))
  assert page.evaluate('document.documentElement.scrollWidth')<=w
  assert page.locator('#curve polyline,#curve path').count()>=4
  for m in ('all','all_cap','weights1_reset'):
   page.select_option('#period',m)
   for v in ['A','B','C','D','Flexible']:
    page.locator(f'button[data-p="{v}"]').click()
    assert not errors,errors
    assert v in page.locator('#detail').inner_text()
    s=page.locator('body').inner_text()
    assert all(x not in s for x in ['undefined','NaN','Infinity']),[l for l in s.splitlines() if any(x in l for x in ['undefined','NaN','Infinity'])]
  page.locator('#day').press('Home')
  print(page.locator('#read').inner_text())
  assert not errors,errors
  page.close()
 browser.close()



