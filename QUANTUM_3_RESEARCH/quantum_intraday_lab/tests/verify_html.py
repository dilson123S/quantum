"""Comprobación opcional de presentación local, fuera del motor y sin red."""
from pathlib import Path
from playwright.sync_api import sync_playwright
R=Path(__file__).resolve().parents[1]
with sync_playwright() as w:
 b=w.chromium.launch(channel='msedge',headless=True,args=['--disable-background-networking'])
 page=b.new_page(viewport={'width':1320,'height':830})
 errors=[]
 page.on('pageerror',lambda e:errors.append(str(e)))
 page.route('**/*',lambda r:r.continue_() if r.request.url.startswith('file:') else r.abort())
 page.goto((R/'results/Quantum_Intraday.html').as_uri())
 assert not errors,errors
 assert page.locator('[data-p]').count()==12
 assert page.locator('[data-id]').count()==52
 page.locator('#next').click()
 assert '2 / 52' in page.locator('#tt').inner_text()
 print('Inicial',page.locator('#metrics').inner_text())
 page.evaluate("scrollTo(0,0)")
 page.screenshot(path=str(R/'results/vista.png'))
 print('Vistas verificadas',page.evaluate("""()=>{let n=0; for(let s of $('s').options)for(let k of $('k').options)for(let p of $('p').options)for(let m of $('m').options){
 s.selected=k.selected=p.selected=m.selected=true;render()
 if(!document.querySelector('#days svg')||document.querySelectorAll('#matrix [data-p]').length!==12||document.querySelector('main').innerHTML.includes('NaN'))throw Error('datos')
 n++}return n}"""))
 page.set_viewport_size({'width':390,'height':840})
 assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
 assert not errors,errors
 print('Móvil correcto y sin errores')
 b.close()
