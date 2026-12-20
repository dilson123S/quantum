"""Read-only browser acceptance and evidence capture against the running local web app."""
import json,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright

HOME="http://127.0.0.1:8765"
ROOT=Path(__file__).resolve().parent
VIEWS="overview terminal activity radar market strategies brain decisions memory autopsy assistant risk performance research reports health settings presentation".split()
def probe(name):
    start=time.perf_counter()
    with urlopen(HOME+"/api/"+name,timeout=30) as response:
        d=json.load(response)
    return dict(module=name,ms=round(1000*(time.perf_counter()-start)),rows=len(d.get("rows",[])),source=d.get("source"))

def interactions(page):
    import csv, io
    def route(name):
        page.evaluate("(n)=>location.hash=n",name)
        page.locator("main .panel").first.wait_for(timeout=15000)
        page.wait_for_load_state("networkidle")
    route("brain")
    page.locator("svg.network g[role=button]").first.press("Enter")
    page.locator("#case-dialog[open] dl").wait_for()
    page.keyboard.press("Escape")
    route("decisions")
    page.locator("main tr[data-row]").first.click()
    page.get_by_role("heading",name="Predicción original sellada").wait_for()
    page.get_by_role("heading",name="Resultado posterior").wait_for()
    page.keyboard.press("Escape")
    page.locator("#topbar [data-action=global]").click()
    page.locator("form[data-form=global] [name=symbol]").fill("instrumento-sin-registros")
    page.locator("form[data-form=global] .primary").click()
    page.get_by_text("Sin registros en esta consulta",exact=True).wait_for()
    page.locator("main [data-action=clear]").click()
    route("reports")
    page.locator("main tr[data-row]").first.click()
    page.locator("form[data-form=compare] button").click()
    page.get_by_role("heading",name="Comparación",exact=True).wait_for()
    for fmt in ("json","csv"):
        with page.expect_download() as download:
            page.locator(f"#case-dialog [data-action={fmt}]").click()
        doc=Path(download.value.path()).read_text(encoding="utf-8-sig")
        if fmt=="json":
            assert len(json.loads(doc)["sections"]["comparación"])==2
        else:
            assert sum(r["section"]=="comparación" for r in csv.DictReader(io.StringIO(doc)))==2
    assert page.pdf()[:4]==b"%PDF"
    page.keyboard.press("Escape")
    route("presentation")
    for _ in range(8):
        page.locator("[data-action=next-slide]").click()
        page.locator("main .presentation-bar").wait_for(timeout=15000)
        assert not page.locator("#controls-root").count()
    page.get_by_role("heading",name="Próximos hitos").wait_for()
    route("settings")
    page.locator("[data-pref=lang]").select_option("en")
    page.get_by_role("heading",name="Administration",exact=True).wait_for()
    page.locator("[data-pref=lang]").select_option("es")
    page.route("**/api/market?*",lambda r:r.abort())
    route_link=page.locator('a[href="#market"]').first
    route_link.click()
    page.locator("main .error").wait_for()
    page.unroute("**/api/market?*")
    page.locator("main .error button").click()
    page.locator("main canvas").first.wait_for()
    return ["Nodo Brain por teclado","Predicción y desenlace","Filtro sin coincidencias","Comparación de informes",
            "Descargas JSON y CSV contrastadas","Render PDF","Nueve diapositivas públicas","Cambio de idioma","Recuperación de fuente"]

def run():
    dest=ROOT/"screenshots";dest.mkdir(exist_ok=True)
    api=[n for n in VIEWS if n not in ("settings","presentation","autopsy","decisions")]+["experiences"]
    with ThreadPoolExecutor(4) as pool:results=list(pool.map(probe,api))
    errors=[];views=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel="msedge",headless=True)
        page=browser.new_page(viewport={"width":1500,"height":980},device_scale_factor=1)
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.goto(HOME,wait_until="networkidle")
        for name in VIEWS:
            page.evaluate("(x)=>location.hash=x",name)
            page.wait_for_timeout(300)
            page.wait_for_function("document.querySelector('main h1') && document.querySelector('main').innerText.length>100",timeout=12000)
            page.wait_for_load_state("networkidle")
            if page.locator("main .error[role=alert]").count():raise AssertionError(name+" error")
            heading=page.locator("main h1").first.inner_text()
            views.append(dict(view=name,heading=heading))
            if name in {"overview","market","brain","memory","reports"}:page.screenshot(path=dest/(name+".png"))
        checks=interactions(page)
        page.set_viewport_size({"width":390,"height":844})
        page.evaluate("location.hash='overview'");page.wait_for_timeout(500)
        page.wait_for_load_state("networkidle")
        overflow=page.evaluate("document.documentElement.scrollWidth - innerWidth")
        page.screenshot(path=dest/"mobile.png")
        browser.close()
    if errors or overflow>2:raise AssertionError((errors,overflow))
    (ROOT/"validation.json").write_text(json.dumps(dict(epoch=time.time(),api=results,views=views,javascript_errors=errors,
           interactions=checks,mobile_horizontal_overflow_px=overflow),indent=2,ensure_ascii=False),encoding="utf8")
    print(len(results),"API views;",len(views),"browser routes; screenshots saved")

if __name__=="__main__":run()
