const el = id => document.getElementById(id);
let plans = [], options = {}, starting = false, autoPaused = false;
const picks = () => [...document.querySelectorAll('.topic-check:checked')].map(c=>c.value);
function localDate(date) { return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16); }
el('exam').min=localDate(new Date());
async function api(url, method='GET', body) {
    const r = await fetch(url,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
    if(r.status===401) { location.assign('/login'); throw Error('Sign in first'); }
    const data=await r.json();
    if(!r.ok) throw Error(typeof data.detail==='string'?data.detail:'Check the selected dates and question count.');
    return data;
}
function message(error) { el('plan-message').textContent=error.message || error; }
function selectionChanged() {
    const count=picks().length;
    const chosen=[...document.querySelectorAll('.topic-check:checked')];
    const available=(options.counts||[]).filter(r=>chosen.some(c=>c.value===r.topic&&c.dataset.subject===r.subject)).reduce((sum,r)=>sum+r.total,0);
    el('selection-count').textContent=`${count} topics selected | ${available} questions available, including attempted questions`;
    el('preview').disabled=!count;
    document.querySelectorAll('.topic-group').forEach(group=>{
        const boxes=[...group.querySelectorAll('.topic-check')];
        const all=group.querySelector('.subject-check');
        all.checked=boxes.every(c=>c.checked); all.indeterminate=boxes.some(c=>c.checked)&&!all.checked;
    });
}
async function loadOptions() {
    el('preview').disabled=true;
    const paper=el('paper').value;
    const data=await api('/api/tests/options?paper='+paper);
    if(el('paper').value!==paper)return;
    options=data;el('topic-list').replaceChildren();
    for(const [subject,topics] of Object.entries(options.topics_by_subject)) {
        const group=document.createElement('details');group.className='topic-group';group.open=true;
        const summary=document.createElement('summary');summary.textContent=subject;group.append(summary);
        const whole=document.createElement('label');whole.className='topic-option';
        const check=document.createElement('input');check.type='checkbox';check.className='subject-check';
        whole.append(check,document.createTextNode('All topics in '+subject));group.append(whole);
        const grid=document.createElement('div');grid.className='topic-grid';
        for(const topic of topics) {
            const label=document.createElement('label');label.className='topic-option';
            const c=document.createElement('input');c.type='checkbox';c.className='topic-check';c.value=topic;c.dataset.subject=subject;c.onchange=selectionChanged;
            label.append(c,document.createTextNode(topic));grid.append(label);
        }
        check.onchange=()=>{grid.querySelectorAll('input').forEach(c=>c.checked=check.checked);selectionChanged();};
        group.append(grid);el('topic-list').append(group);
    }
    selectionChanged();
}
el('select-all').onclick=()=>{document.querySelectorAll('.topic-check').forEach(c=>c.checked=true);selectionChanged();};
el('clear-all').onclick=()=>{document.querySelectorAll('.topic-check').forEach(c=>c.checked=false);selectionChanged();};
el('topic-search').oninput=()=>{const term=el('topic-search').value.toLowerCase();document.querySelectorAll('.topic-group').forEach(g=>g.hidden=!g.textContent.toLowerCase().includes(term));};
async function start(p) {
    if(starting) return;
    starting=true;
    try { const r=await api(`/api/planner/${p.id}/start`,'POST'); location.assign('/test/'+r.session_id); }
    catch(e) { message(e); autoPaused=true; starting=false; }
}
async function refresh() {
    plans=await api('/api/planner');
    el('confirm').hidden=!plans.some(p=>!p.confirmed);
    el('schedule').replaceChildren();
    el('plan-review').hidden=!plans.length;
    const pending=plans.filter(p=>!p.session_id);
    el('balance').hidden=pending.length<2;
    el('plan-summary').textContent=`${plans.length} tests in your schedule | ${plans.reduce((sum,p)=>sum+p.count,0)} questions. Review each test below before confirming.`;
    for(const [index,p] of plans.entries()) {
        const row=document.createElement('div');row.className='schedule-row';
        const info=document.createElement('div');const title=document.createElement('strong');title.textContent=`Test ${index+1} | ${p.paper}`;
        const meta=document.createElement('small');meta.textContent=`${p.count} questions | ${Math.floor(p.count*72/60)}m ${p.count*72%60}s | ${p.session_id?'Started':p.confirmed?'Confirmed':'Draft'}`;info.append(title,meta);row.append(info);
        const date=document.createElement('input');date.type='datetime-local';date.value=localDate(new Date(p.due_at));date.setAttribute('aria-label',`Test ${index+1} date and time`);date.disabled=!!p.session_id;row.append(date);
        const actions=document.createElement('div');actions.className='schedule-actions';
        if(p.session_id) {
            const a=document.createElement('a');a.href='/test/'+p.session_id;a.textContent='View test';actions.append(a);
        } else {
            date.onchange=async()=>{try{await api('/api/planner/'+p.id,'PATCH',{due_at:new Date(date.value).toISOString()});await refresh();message('Time updated. Confirm the schedule to activate your changes.');}catch(e){message(e);date.value=localDate(new Date(p.due_at));}};
            if(p.confirmed && new Date(p.due_at)<=new Date()) {const b=document.createElement('button');b.className='btn btn-primary';b.textContent='Start';b.onclick=()=>start(p);actions.append(b);}
            const cancel=document.createElement('button');cancel.className='btn btn-outline';cancel.textContent='Remove';cancel.onclick=async()=>{try{await api('/api/planner/'+p.id,'DELETE');await refresh();}catch(e){message(e);}};actions.append(cancel);
        }
        row.append(actions);el('schedule').append(row);
    }
}
el('paper').onchange=()=>loadOptions().catch(message);
el('plan-form').onsubmit=async e=>{
    e.preventDefault();
    try {
        const exam=new Date(el('exam').value);
        let first=new Date();first.setDate(first.getDate()+1);first.setHours(19,0,0,0);
        if(first>=exam)first=new Date(Date.now()+30*60000);
        const checked=[...document.querySelectorAll('.topic-check:checked')];
        if(!checked.length)throw Error('Select at least one topic.');
        el('preview').disabled=true;
        const numberOfTests=Number(el('number-of-tests').value);
        const draft=await api('/api/planner/preview','POST',{first:first.toISOString(),exam:exam.toISOString(),paper:el('paper').value,number_of_tests:numberOfTests,count:Number(el('questions-per-test').value),subjects:[...new Set(checked.map(c=>c.dataset.subject))],topics:[...new Set(picks())]});
        await refresh(); message(`${draft.length} tests prepared with ${draft[0].count} questions each. Adjust any times below, then confirm.`);el('plan-review').scrollIntoView({behavior:'smooth'});
    } catch(e) {message(e);} finally {selectionChanged();}
};
el('confirm').onclick=async()=>{try{await api('/api/planner/confirm','POST');autoPaused=false;await refresh();message('Schedule confirmed. Tests will start at their scheduled times, even when you are away.');}catch(e){message(e);}};
el('balance').onclick=async()=>{
    autoPaused=true;el('balance').disabled=true;
    try{const rows=await api('/api/planner/balance','POST');await refresh();message(`${rows.length} tests now have ${rows[0].count} questions each. Review the times, then confirm the updated schedule.`);}
    catch(e){message(e);}finally{el('balance').disabled=false;}
};
loadOptions().catch(message);
refresh().catch(message);
setInterval(()=>{
    if(!starting && !document.hidden && !['INPUT','SELECT'].includes(document.activeElement.tagName)) refresh().catch(message);
},15000);
