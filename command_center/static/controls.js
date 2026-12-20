window.renderControls = async function (container) {
  const node = (tag, text) => { const el = document.createElement(tag); el.textContent = text; return el; };
  const send = async (path, body) => {
    const res = await fetch('/api/' + path, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const json = await res.json(); if (!res.ok) throw new Error(json.error); return json;
  };
  const form = node('section',''); form.className='cc-controls'; container.append(form);
  const status=node('p',''); status.setAttribute('role','status');
  const button=(label,fn)=>{const b=node('button',label); b.type='button';b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){status.textContent=e.message;}finally{b.disabled=false;}};form.append(b);};
  const refresh=async()=>{
    form.replaceChildren(node('h3','Controles de emergencia'),status);
    const {role}=await (await fetch('/api/session')).json();
    if(role==='viewer'){
      form.append(node('p','Acceso de lectura. Para administrar, genera un código de un solo uso en la consola de Windows.'),
        node('code','python -m command_center.access owner'));
      const code=node('input','');code.type='password';code.placeholder='Código local';code.autocomplete='off';code.setAttribute('aria-label','Código local');form.append(code);
      button('Autenticar',async()=>{await send('login',{code:code.value.trim()});code.value='';status.textContent='Sesión autorizada';await refresh();});return;
    }
    form.append(node('p','Sesión local · '+role));
    for(const [key,label] of Object.entries({reconcile:'Consultar reconciliación',block:'Bloquear entradas',shutdown:'Detención segura',flatten:'Cierre de emergencia demo'})){
      if(role!=='owner'&&['shutdown','flatten'].includes(key)) continue;
      button(label,async()=>{
        const challenge=await send('prepare',{action:key});
        const phrase=window.prompt('Para confirmar, escribe exactamente: '+challenge.phrase);
        if(phrase===null)return;
        const result=await send('execute',{action:key,nonce:challenge.nonce,phrase});status.textContent=result.result;
      });
    }
    button('Ver auditoría',async()=>{const log=await(await fetch('/api/control-log')).json();form.append(node('pre',log.rows.map(r=>new Date(r[0]*1000).toLocaleString()+' · '+r.slice(1).join(' · ')).join('\n')));});
    button('Cerrar sesión',async()=>{await send('logout',{});status.textContent='Sesión cerrada';await refresh();});
  }; await refresh();
};
