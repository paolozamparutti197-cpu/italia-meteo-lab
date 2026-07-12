from __future__ import annotations

import html
import json
import logging
from datetime import date, datetime, timedelta

import pandas as pd
from plotly.offline import get_plotlyjs

from ..config import Settings
from ..database import Database


def build_dashboard(settings: Settings, database: Database, logger: logging.Logger) -> str:
    with database.connect(read_only=True) as connection:
        stations = connection.execute("""
            SELECT s.*,
              r.first_observation, r.last_observation, r.raw_count, r.variable_count
            FROM stations s
            LEFT JOIN (
              SELECT station_id, min(observed_at) AS first_observation,
                max(observed_at) AS last_observation, count(*) AS raw_count,
                count(DISTINCT variable) AS variable_count
              FROM observations_raw GROUP BY station_id
            ) r USING(station_id)
            WHERE s.active ORDER BY s.name
        """).fetchdf()
        daily = connection.execute("""
            SELECT station_id, day, variable,
              CASE WHEN variable='precipitation' THEN sum_value
                   WHEN variable='temperature_min' THEN min_value
                   WHEN variable='temperature_max' THEN max_value ELSE mean_value END AS value
            FROM daily_summary ORDER BY station_id, variable, day
        """).fetchdf()
        events = connection.execute("""
            SELECT e.*, s.name AS station_name, s.network AS station_network
            FROM detected_events e LEFT JOIN stations s USING(station_id)
            ORDER BY e.start_date DESC, e.level
        """).fetchdf()
        climatology = connection.execute(
            "SELECT * FROM climatologies ORDER BY station_id,variable,calendar_month"
        ).fetchdf()
        sources = connection.execute(
            "SELECT * FROM source_metadata ORDER BY source_id"
        ).fetchdf()
        recent = connection.execute("""
            SELECT count(DISTINCT station_id) AS station_count,
              max(observed_at) AS last_observation,
              count(*) AS observation_count
            FROM observations_raw
            WHERE source_id='arpav_veneto'
        """).fetchone()

    output_value = settings.section("dashboard").get(
        "output", "data/exports/dashboard.html"
    )
    output = settings.root / str(output_value)
    output.parent.mkdir(parents=True, exist_ok=True)
    baseline = settings.section("climatology")
    payload = {
        "stations": _records(stations),
        "series": _series_index(daily),
        "events": _records(events),
        "climatology": _climatology_index(climatology),
        "sources": _records(sources),
        "meta": {
            "baseline_start": int(baseline.get("start_year", 1991)),
            "baseline_end": int(baseline.get("end_year", 2020)),
            "summary_count": len(daily),
            "climatology_count": len(climatology),
            "coverage_start": _date_value(daily["day"].min()) if not daily.empty else None,
            "coverage_end": _date_value(daily["day"].max()) if not daily.empty else None,
            "mapped_station_count": int(
                stations[["latitude", "longitude"]].notna().all(axis=1).sum()
            ),
            "arpav_station_count": int(recent[0] or 0),
            "arpav_last_observation": str(recent[1]) if recent[1] else None,
            "arpav_observation_count": int(recent[2] or 0),
            "live_cutoff": (datetime.now().astimezone() - timedelta(days=7)).isoformat(),
        },
    }
    plotly_js = (
        get_plotlyjs()
        if settings.section("dashboard").get("embed_plotly", True)
        else ""
    )
    title = str(settings.section("dashboard").get("title", "Italia Meteo Lab"))
    output.write_text(_template(title, plotly_js, payload), encoding="utf-8")
    logger.info("Dashboard offline: %s", output)
    return str(output)


def _records(frame: pd.DataFrame) -> list[dict[str, object]]:
    if frame.empty:
        return []
    clean = frame.copy()
    for column in clean.columns:
        if pd.api.types.is_datetime64_any_dtype(clean[column]):
            clean[column] = clean[column].astype(str)
    return json.loads(clean.to_json(orient="records", date_format="iso"))


def _series_index(frame: pd.DataFrame) -> dict[str, dict[str, list[list[object]]]]:
    result: dict[str, dict[str, list[list[object]]]] = {}
    for row in frame.itertuples(index=False):
        day = row.day.isoformat() if isinstance(row.day, (date, datetime)) else str(row.day)
        value = None if pd.isna(row.value) else round(float(row.value), 4)
        result.setdefault(str(row.station_id), {}).setdefault(
            str(row.variable), []
        ).append([day, value])
    return result


def _climatology_index(frame: pd.DataFrame) -> dict[str, dict[str, dict[str, object]]]:
    result: dict[str, dict[str, dict[str, object]]] = {}
    fields = (
        "mean", "median", "stddev", "p01", "p02", "p05", "p10",
        "p90", "p95", "p98", "p99", "trend_per_year", "mann_kendall_p",
        "sens_slope", "sample_count",
    )
    for (station, variable), group in frame.groupby(["station_id", "variable"]):
        months: dict[str, dict[str, object]] = {}
        for row in group.itertuples(index=False):
            months[str(int(row.calendar_month))] = {
                field: _json_value(getattr(row, field)) for field in fields
            }
        result.setdefault(str(station), {})[str(variable)] = {"months": months}
    return result


def _json_value(value: object) -> object:
    if value is None or pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    return round(float(value), 6) if isinstance(value, float) else value


def _date_value(value: object) -> str:
    return value.isoformat() if isinstance(value, (date, datetime)) else str(value)


def _template(title: str, plotly_js: str, payload: dict[str, object]) -> str:
    generated = datetime.now().astimezone().strftime("%d/%m/%Y %H:%M ora locale")
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    template = r"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><style>
:root{--night:#071b2b;--navy:#0d3048;--blue:#087fac;--cyan:#18a8b8;--ice:#e8f4f7;--paper:#f2f6f8;--ink:#122b3a;--muted:#607785;--card:#fff;--line:#d9e5ea;--red:#b92e46;--orange:#c97018;--gold:#b78a16;--green:#278267;--shadow:0 10px 30px rgba(7,35,52,.08)}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;font:15px/1.5 Inter,Segoe UI,Arial,sans-serif;background:var(--paper);color:var(--ink)}
header{background:radial-gradient(circle at 82% 5%,#1a7194 0,transparent 32%),linear-gradient(125deg,var(--night),var(--navy));color:#fff;padding:28px 4vw 54px;position:relative;overflow:hidden}header:after{content:"";position:absolute;width:360px;height:360px;border:1px solid #ffffff1a;border-radius:50%;right:-80px;top:-180px;box-shadow:0 0 0 55px #ffffff08,0 0 0 110px #ffffff08}header h1{margin:0;font-size:clamp(2rem,4vw,3.5rem);letter-spacing:-.04em}header p{margin:.4rem 0 0;color:#c8e7f1;font-size:1.03rem}.eyebrow{text-transform:uppercase;letter-spacing:.15em;font-size:.72rem;color:#7ed8e4;font-weight:750}.header-meta{display:flex;gap:16px;flex-wrap:wrap;margin-top:18px;color:#d8edf3;font-size:.82rem}
main{width:min(1580px,95vw);margin:-28px auto 50px}.grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:15px}.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:17px;box-shadow:var(--shadow);min-width:0}.span3{grid-column:span 3}.span4{grid-column:span 4}.span5{grid-column:span 5}.span7{grid-column:span 7}.span8{grid-column:span 8}.span12{grid-column:span 12}
.metric-card{position:relative;overflow:hidden}.metric-card:after{content:"";position:absolute;width:80px;height:80px;border-radius:50%;background:var(--ice);right:-25px;top:-25px}.metric{font-size:clamp(1.65rem,3vw,2.35rem);font-weight:800;color:var(--blue);line-height:1.05;letter-spacing:-.04em}.metric-label{color:var(--muted);margin-top:5px}.metric-note{font-size:.76rem;color:#78909c;margin-top:9px}
h2{font-size:1.08rem;margin:0 0 13px;letter-spacing:-.01em}.section-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;margin-bottom:12px}.section-head h2{margin:0}.subtle{color:var(--muted);font-size:.8rem}.filters{display:flex;gap:8px;flex-wrap:wrap;align-items:end;margin-bottom:13px}.field{display:flex;flex-direction:column;gap:4px;color:var(--muted);font-size:.75rem}.field.grow{flex:1;min-width:190px}select,input{font:inherit;padding:8px 10px;border:1px solid #bcd0da;border-radius:9px;background:#fff;color:var(--ink);min-height:38px}select:focus,input:focus{outline:3px solid #18a8b829;border-color:var(--cyan)}button{font:inherit;border:0;border-radius:8px;padding:7px 10px;background:#e3f1f5;color:#075e7c;cursor:pointer;font-weight:650}button:hover{background:#d2eaf0}
.plot{width:100%}.meta-panel{background:#f5f9fa;border:1px solid var(--line);border-radius:11px;padding:12px;margin-top:8px}.station-title{font-size:1.15rem;font-weight:750}.meta-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin-top:10px}.meta-item{font-size:.76rem;color:var(--muted)}.meta-item b{display:block;color:var(--ink);font-size:.88rem}.empty{display:grid;place-items:center;height:100%;min-height:180px;color:var(--muted);text-align:center;padding:20px}.badge{display:inline-flex;padding:3px 8px;border-radius:99px;background:#e5f2f5;white-space:nowrap;font-size:.76rem}.badge.ok,.badge.alta{background:#dff3eb;color:#17674f}.badge.error,.badge.bassa{background:#fde5e8;color:#96243a}.badge.media{background:#fff0d8;color:#8e590f}
.table-wrap{max-height:490px;overflow:auto;border:1px solid var(--line);border-radius:11px}table{width:100%;border-collapse:collapse;font-size:.82rem}th,td{padding:9px 10px;border-bottom:1px solid #e4ecef;text-align:left;vertical-align:top}th{color:#5f7785;position:sticky;top:0;background:#f8fbfc;z-index:2;font-weight:700}tbody tr:hover{background:#f4f9fa}.event-station{background:none;padding:0;color:#08769f;text-align:left}.event-station:hover{text-decoration:underline;background:none}.level-potenzialmente-record,.level-eccezionale{color:var(--red);font-weight:750}.level-raro{color:var(--orange);font-weight:750}.level-notevole{color:#8b6a10;font-weight:700}.caution{color:#9b5a12;font-size:.75rem}.result-count{font-weight:750;color:var(--blue)}
.legend-note{padding:9px 11px;background:#fff8e8;border-left:3px solid #d5a62d;border-radius:7px;font-size:.78rem;color:#705817;margin-top:10px}.source-list{display:grid;gap:8px}.source-row{display:grid;grid-template-columns:1fr auto;gap:3px 10px;padding:9px 0;border-bottom:1px solid var(--line)}.source-row:last-child{border:0}.source-id{font-weight:700}.source-date{font-size:.76rem;color:var(--muted)}
footer{text-align:center;color:var(--muted);padding:8px 20px 32px;font-size:.8rem}@media(max-width:1100px){.span3{grid-column:span 6}.span4,.span5,.span7,.span8{grid-column:span 12}}@media(max-width:650px){main{width:96vw}.span3{grid-column:span 12}.meta-grid{grid-template-columns:repeat(2,1fr)}header{padding-left:5vw}.card{padding:13px}.table-wrap{max-height:600px}}
</style><script>__PLOTLY__</script></head><body>
<header><div class="eyebrow">Osservatorio climatico nazionale offline</div><h1>__TITLE__</h1><p>Dati reali, climatologie e segnalazioni spiegabili in un'unica vista.</p><div class="header-meta"><span>Generata __GENERATED__</span><span>Normale climatica <b id="headerBaseline"></b></span><span>Non è un servizio di allerta</span></div></header>
<main><div class="grid">
<section class="card span12" id="recentDataNotice"><div class="section-head"><div><h2>Dati recenti ARPAV Veneto</h2><div class="subtle">Valori giornalieri automatici degli ultimi giorni: sono provvisori e possono essere corretti o invalidati da ARPAV.</div></div><span class="badge media" id="arpavRecentBadge"></span></div></section>
<section class="card span3 metric-card"><div class="metric" id="stationCount">0</div><div class="metric-label">stazioni archiviate</div><div class="metric-note" id="mappedCount"></div></section>
<section class="card span3 metric-card"><div class="metric" id="summaryCount">0</div><div class="metric-label">valori temporali</div><div class="metric-note" id="coverageText"></div></section>
<section class="card span3 metric-card"><div class="metric" id="climateCount">0</div><div class="metric-label">riferimenti climatici</div><div class="metric-note">media, percentili e trend mensili</div></section>
<section class="card span3 metric-card"><div class="metric" id="eventCount">0</div><div class="metric-label">eventi rilevati</div><div class="metric-note" id="recordCount"></div></section>

<section class="card span7"><div class="section-head"><div><h2>Mappa nazionale</h2><div class="subtle">Clicca una stazione per aprirne la scheda</div></div><span class="badge" id="mapBadge"></span></div><div id="map" class="plot" style="height:480px"></div></section>
<section class="card span5"><div class="section-head"><div><h2>Esplora una stazione</h2><div class="subtle">Ricerca per nome o filtra per regione e attività</div></div><span class="badge" id="stationResultCount"></span></div><div class="filters"><label class="field grow">Cerca stazione<input id="stationSearch" type="search" placeholder="es. Milano, Udine, Verona"></label><label class="field">Regione<select id="stationRegion"><option value="">Tutte</option></select></label><label class="field">Stato rilevazioni<select id="stationActivity"><option value="all">Tutte le stazioni</option><option value="live">Solo attive negli ultimi 7 giorni</option></select></label></div><label class="field">Stazione<select id="stationSelect" style="width:100%"></select></label><div id="stationMeta" class="meta-panel"></div><div class="legend-note">Una stazione è considerata attiva se possiede almeno una rilevazione nei 7 giorni precedenti la generazione della dashboard. Le stazioni SCIA prive di coordinate restano consultabili nelle serie, ma non vengono posizionate artificialmente sulla mappa.</div></section>

<section class="card span12"><div class="section-head"><div><h2>Serie, normale e anomalie</h2><div class="subtle">Confronto puntuale con la climatologia mensile configurata</div></div></div><div class="filters"><label class="field grow">Variabile<select id="variableSelect"></select></label><label class="field">Periodo<select id="periodSelect"><option value="all">Tutta la serie</option><option value="1">Ultimo anno disponibile</option><option value="5">Ultimi 5 anni</option><option value="30">Ultimi 30 anni</option><option value="baseline">Periodo normale</option></select></label></div><div id="series" class="plot" style="height:390px"></div><div id="anomaly" class="plot" style="height:230px"></div></section>

<section class="card span8"><div class="section-head"><div><h2>Climate Detective · classifica nazionale</h2><div class="subtle">Eventi ordinati per eccezionalità e data</div></div><div><span class="result-count" id="eventResultCount">0</span> risultati</div></div><div class="filters"><label class="field">Regione<select id="regionFilter"><option value="">Tutte</option></select></label><label class="field">Variabile<select id="eventVariableFilter"><option value="">Tutte</option></select></label><label class="field">Livello<select id="levelFilter"><option value="">Tutti</option></select></label><label class="field">Dal<input id="dateFrom" type="date"></label><label class="field">Al<input id="dateTo" type="date"></label><button id="resetEvents">Azzera filtri</button></div><div class="table-wrap"><table><thead><tr><th>Periodo</th><th>Stazione</th><th>Regione</th><th>Evento</th><th>Valore</th><th>Livello</th><th>Spiegazione</th><th>Qualità</th></tr></thead><tbody id="eventsBody"></tbody></table></div></section>
<section class="card span4"><div class="section-head"><div><h2>Distribuzione eventi</h2><div class="subtle">Aggiornata con i filtri della classifica</div></div></div><div id="eventLevels" class="plot" style="height:260px"></div><h2 style="margin-top:8px">Stato delle fonti</h2><div id="sourceList" class="source-list"></div></section>
</div></main><footer>Dati e risultati richiedono verifica presso la fonte titolare. Italia Meteo Lab non sostituisce allerte meteo o servizi di protezione civile.</footer>
<script>
const APP_DATA=__DATA__;
const D=APP_DATA,S=D.series,C=D.climatology,stationById=Object.fromEntries(D.stations.map(s=>[s.station_id,s]));
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const unique=a=>[...new Set(a.filter(v=>v!==null&&v!==undefined&&v!==''))].sort((a,b)=>String(a).localeCompare(String(b),'it'));
const fmt=n=>Number(n||0).toLocaleString('it-IT');
const shortDate=v=>String(v||'n.d.').slice(0,10);
const labels={temperature_min:'Temperatura minima',temperature_max:'Temperatura massima',temperature_mean:'Temperatura media',temperature_mean_monthly:'Temperatura media mensile',temperature_max_monthly_mean:'Media mensile delle massime',temperature_min_monthly_mean:'Media mensile delle minime',precipitation:'Precipitazione',humidity:'Umidità',humidity_min:'Umidità minima',humidity_max:'Umidità massima',pressure:'Pressione',wind_mean:'Vento medio',wind_gust:'Raffica',wind_direction:'Direzione vento',solar_radiation:'Radiazione solare'};
const variableLabel=v=>labels[v]||v.replaceAll('_',' ');
const severity={"potenzialmente record":6,"eccezionale":5,"raro":4,"notevole":3,"interessante":2,"normale":1};
document.getElementById('headerBaseline').textContent=`${D.meta.baseline_start}–${D.meta.baseline_end}`;
document.getElementById('stationCount').textContent=fmt(D.stations.length);document.getElementById('summaryCount').textContent=fmt(D.meta.summary_count);document.getElementById('climateCount').textContent=fmt(D.meta.climatology_count);document.getElementById('eventCount').textContent=fmt(D.events.length);
document.getElementById('mappedCount').textContent=`${fmt(D.meta.mapped_station_count)} con coordinate sulla mappa`;document.getElementById('recordCount').textContent=`${fmt(D.events.filter(e=>e.level==='potenzialmente record').length)} potenziali record`;
document.getElementById('coverageText').textContent=D.meta.coverage_start?`${shortDate(D.meta.coverage_start)} → ${shortDate(D.meta.coverage_end)}`:'copertura non disponibile';
document.getElementById('arpavRecentBadge').textContent=D.meta.arpav_station_count?`${fmt(D.meta.arpav_station_count)} stazioni · ultimo dato ${shortDate(D.meta.arpav_last_observation)}`:'in attesa di acquisizione';

function addOptions(id,values,labeler=v=>v){const el=document.getElementById(id);unique(values).forEach(v=>el.add(new Option(labeler(v),v)))}
addOptions('stationRegion',D.stations.map(s=>s.region));addOptions('regionFilter',D.events.map(e=>e.region));addOptions('eventVariableFilter',D.events.map(e=>e.variable),variableLabel);addOptions('levelFilter',D.events.map(e=>e.level));
const stSel=document.getElementById('stationSelect'),varSel=document.getElementById('variableSelect');
const liveCutoff=Date.parse(D.meta.live_cutoff);const isLiveStation=s=>s.last_observation&&Date.parse(s.last_observation)>=liveCutoff;
function stationCandidates(){const q=document.getElementById('stationSearch').value.trim().toLocaleLowerCase('it'),region=document.getElementById('stationRegion').value,activity=document.getElementById('stationActivity').value;return D.stations.filter(s=>S[s.station_id]&&(!region||s.region===region)&&(activity!=='live'||isLiveStation(s))&&(!q||`${s.name} ${s.network} ${s.station_id}`.toLocaleLowerCase('it').includes(q)))}
function renderStationOptions(preferred){const rows=stationCandidates();document.getElementById('stationResultCount').textContent=`${fmt(rows.length)} disponibili`;let current=preferred||stSel.value;if(!rows.some(s=>s.station_id===current)&&rows.length){current=[...rows].sort((a,b)=>((C[b.station_id]&&Object.keys(C[b.station_id]).length)?1:0)-((C[a.station_id]&&Object.keys(C[a.station_id]).length)?1:0)||(b.raw_count||0)-(a.raw_count||0))[0].station_id}stSel.innerHTML='';rows.forEach(s=>stSel.add(new Option(`${s.name} · ${s.region||'regione n.d.'}`,s.station_id)));if(rows.some(s=>s.station_id===current))stSel.value=current;refreshVariables();}
function refreshVariables(){const sid=stSel.value,current=varSel.value,variables=Object.keys(S[sid]||{}).sort((a,b)=>variableLabel(a).localeCompare(variableLabel(b),'it'));varSel.innerHTML='';variables.forEach(v=>varSel.add(new Option(variableLabel(v),v)));if(variables.includes(current))varSel.value=current;drawStation();}
function periodRows(points){const mode=document.getElementById('periodSelect').value;if(mode==='all'||!points.length)return points;if(mode==='baseline')return points.filter(p=>{const y=Number(p[0].slice(0,4));return y>=D.meta.baseline_start&&y<=D.meta.baseline_end});const years=Number(mode),latest=new Date(points.at(-1)[0]),cut=new Date(latest);cut.setUTCFullYear(cut.getUTCFullYear()-years);return points.filter(p=>new Date(p[0])>=cut)}
function drawStation(){const sid=stSel.value,v=varSel.value,s=stationById[sid]||{},all=(S[sid]||{})[v]||[],rows=periodRows(all),clim=((C[sid]||{})[v]||{}).months||{};const x=rows.map(p=>p[0]),y=rows.map(p=>p[1]),means=x.map(d=>(clim[String(new Date(d).getUTCMonth()+1)]||{}).mean),p10=x.map(d=>(clim[String(new Date(d).getUTCMonth()+1)]||{}).p10),p90=x.map(d=>(clim[String(new Date(d).getUTCMonth()+1)]||{}).p90);const traces=[{x,y,type:'scattergl',mode:rows.length>1500?'lines':'lines+markers',name:'Osservato',line:{color:'#087fac',width:1.8},marker:{size:5}}];if(Object.keys(clim).length){traces.push({x,y:p90,type:'scatter',mode:'lines',line:{width:0},hoverinfo:'skip',showlegend:false},{x,y:p10,type:'scatter',mode:'lines',fill:'tonexty',fillcolor:'rgba(24,168,184,.13)',line:{width:0},name:'Fascia p10–p90',hoverinfo:'skip'},{x,y:means,type:'scatter',mode:'lines',line:{color:'#b78a16',dash:'dash',width:2},name:`Media ${D.meta.baseline_start}–${D.meta.baseline_end}`});}Plotly.react('series',traces,{margin:{t:15,r:20,b:42,l:58},hovermode:'x unified',xaxis:{title:'Data',gridcolor:'#e6eef1'},yaxis:{title:variableLabel(v),gridcolor:'#e6eef1'},paper_bgcolor:'white',plot_bgcolor:'white',legend:{orientation:'h',y:1.12}},{responsive:true,displaylogo:false});const anomalies=y.map((value,i)=>value==null||means[i]==null?null:value-means[i]);Plotly.react('anomaly',[{x,y:anomalies,type:'bar',marker:{color:anomalies.map(a=>a==null?'#aab9c0':a>=0?'#c97018':'#1684a8')},hovertemplate:'%{x}<br>Anomalia %{y:.2f}<extra></extra>'}],{margin:{t:12,r:20,b:40,l:58},xaxis:{title:'Data',gridcolor:'#edf2f4'},yaxis:{title:'Anomalia',zerolinecolor:'#516b79'},paper_bgcolor:'white',plot_bgcolor:'white'},{responsive:true,displaylogo:false});const vals=y.filter(Number.isFinite),stationEvents=D.events.filter(e=>e.station_id===sid).length,latest=all.length?shortDate(all.at(-1)[0]):'n.d.';document.getElementById('stationMeta').innerHTML=`<div class="station-title">${esc(s.name||'Nessuna stazione')}</div><div class="subtle">${esc(s.network||'')} · ${esc(s.region||'')}</div><div class="meta-grid"><div class="meta-item">Quota<b>${s.elevation_m==null?'n.d.':esc(s.elevation_m)+' m'}</b></div><div class="meta-item">Variabili<b>${fmt(s.variable_count||Object.keys(S[sid]||{}).length)}</b></div><div class="meta-item">Ultimo valore<b>${esc(latest)}</b></div><div class="meta-item">Eventi<b>${fmt(stationEvents)}</b></div><div class="meta-item">Min periodo<b>${vals.length?Math.min(...vals).toFixed(1):'n.d.'}</b></div><div class="meta-item">Media periodo<b>${vals.length?(vals.reduce((a,b)=>a+b,0)/vals.length).toFixed(1):'n.d.'}</b></div><div class="meta-item">Max periodo<b>${vals.length?Math.max(...vals).toFixed(1):'n.d.'}</b></div><div class="meta-item">Campioni<b>${fmt(vals.length)}</b></div></div>`;}

const mapped=D.stations.filter(s=>Number.isFinite(s.latitude)&&Number.isFinite(s.longitude)&&S[s.station_id]);document.getElementById('mapBadge').textContent=`${fmt(mapped.length)} stazioni visibili`;if(mapped.length){Plotly.newPlot('map',[{type:'scattergeo',lat:mapped.map(s=>s.latitude),lon:mapped.map(s=>s.longitude),text:mapped.map(s=>s.name),customdata:mapped.map(s=>s.station_id),mode:'markers',marker:{size:7,color:mapped.map(s=>(S[s.station_id]&&Object.keys(S[s.station_id]).length)||1),colorscale:[[0,'#86cbd4'],[1,'#075f87']],showscale:false,line:{color:'white',width:.7}},hovertemplate:'<b>%{text}</b><extra></extra>'}],{margin:{t:0,b:0,l:0,r:0},geo:{projection:{type:'mercator'},showland:true,landcolor:'#eaf1f3',showocean:true,oceancolor:'#f8fbfc',showcountries:true,countrycolor:'#94aab5',showsubunits:true,subunitcolor:'#c0ced5',lataxis:{range:[35,48]},lonaxis:{range:[5,20]}}},{responsive:true,displaylogo:false});document.getElementById('map').on('plotly_click',e=>{const sid=e.points[0].customdata;document.getElementById('stationSearch').value='';document.getElementById('stationRegion').value='';document.getElementById('stationActivity').value='all';renderStationOptions(sid);document.getElementById('stationSelect').scrollIntoView({behavior:'smooth',block:'center'})});}else document.getElementById('map').innerHTML='<div class="empty">Nessuna stazione con coordinate disponibili.</div>';

let filteredEvents=[];function drawEvents(){const region=document.getElementById('regionFilter').value,v=document.getElementById('eventVariableFilter').value,level=document.getElementById('levelFilter').value,from=document.getElementById('dateFrom').value,to=document.getElementById('dateTo').value;filteredEvents=D.events.filter(e=>(!region||e.region===region)&&(!v||e.variable===v)&&(!level||e.level===level)&&(!from||e.end_date>=from)&&(!to||e.start_date<=to)).sort((a,b)=>(severity[b.level]||0)-(severity[a.level]||0)||String(b.start_date).localeCompare(String(a.start_date)));document.getElementById('eventResultCount').textContent=fmt(filteredEvents.length);document.getElementById('eventsBody').innerHTML=filteredEvents.slice(0,500).map(e=>`<tr><td>${esc(shortDate(e.start_date))}${e.end_date!==e.start_date?' – '+esc(shortDate(e.end_date)):''}</td><td><button class="event-station" data-station="${esc(e.station_id)}">${esc(e.station_name||e.station_id)}</button></td><td>${esc(e.region)}</td><td>${esc(e.event_type).replaceAll('_',' ')}</td><td>${e.observed_value==null?'':Number(e.observed_value).toFixed(1)}</td><td class="level-${esc(e.level).replaceAll(' ','-')}"><span class="badge">${esc(e.level)}</span></td><td>${esc(e.explanation)}${e.cautions?`<div class="caution">${esc(e.cautions)}</div>`:''}</td><td><span class="badge ${esc(e.data_reliability)}">${esc(e.data_reliability)}</span></td></tr>`).join('')||'<tr><td colspan="8">Nessun evento per i filtri scelti.</td></tr>';document.querySelectorAll('.event-station').forEach(b=>b.addEventListener('click',()=>{document.getElementById('stationSearch').value='';document.getElementById('stationRegion').value='';renderStationOptions(b.dataset.station);window.scrollTo({top:document.getElementById('stationSelect').getBoundingClientRect().top+window.scrollY-120,behavior:'smooth'})}));const levels=unique(filteredEvents.map(e=>e.level)).sort((a,b)=>(severity[b]||0)-(severity[a]||0));Plotly.react('eventLevels',[{x:levels.map(l=>filteredEvents.filter(e=>e.level===l).length),y:levels,type:'bar',orientation:'h',marker:{color:levels.map(l=>l==='potenzialmente record'?'#b92e46':l==='eccezionale'?'#d64d33':l==='raro'?'#c97018':'#b78a16')},texttemplate:'%{x}',textposition:'outside',hovertemplate:'%{y}: %{x}<extra></extra>'}],{margin:{t:10,r:35,b:35,l:125},xaxis:{title:'Eventi',gridcolor:'#e8eef1'},paper_bgcolor:'white',plot_bgcolor:'white'},{responsive:true,displaylogo:false});}
function drawSources(){document.getElementById('sourceList').innerHTML=D.sources.map(s=>`<div class="source-row"><div><div class="source-id">${esc(s.source_id)}</div><div class="source-date">ultimo dato ${esc((s.last_observation_at||'n.d.').slice(0,16).replace('T',' '))}</div></div><span class="badge ${esc(s.status)}">${esc(s.status)}</span></div>`).join('')||'<div class="subtle">Nessuna fonte registrata.</div>'}
document.getElementById('stationSearch').addEventListener('input',()=>renderStationOptions());document.getElementById('stationRegion').addEventListener('change',()=>renderStationOptions());document.getElementById('stationActivity').addEventListener('change',()=>renderStationOptions());stSel.addEventListener('change',refreshVariables);varSel.addEventListener('change',drawStation);document.getElementById('periodSelect').addEventListener('change',drawStation);['regionFilter','eventVariableFilter','levelFilter','dateFrom','dateTo'].forEach(id=>document.getElementById(id).addEventListener('change',drawEvents));document.getElementById('resetEvents').addEventListener('click',()=>{['regionFilter','eventVariableFilter','levelFilter','dateFrom','dateTo'].forEach(id=>document.getElementById(id).value='');drawEvents()});
renderStationOptions();drawEvents();drawSources();
</script></body></html>"""
    return (
        template.replace("__TITLE__", html.escape(title))
        .replace("__GENERATED__", generated)
        .replace("__PLOTLY__", plotly_js)
        .replace("__DATA__", data)
    )
